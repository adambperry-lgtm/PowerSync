import json
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

_TMP_DB = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_TMP_DB.close()
os.environ["DATABASE_PATH"] = _TMP_DB.name

from fastapi.testclient import TestClient

from app.database import (
    init_db,
    reset_current_user_context,
    set_current_user_context,
    set_setting,
)
from app.main import app
from app.services.coach_chat_service import call_gemini_api, stream_coach_chat
from app.services.gemini_client import (
    FALLBACK_GEMINI_MODELS,
    PRIMARY_GEMINI_MODEL,
    build_generation_config,
    build_interactions_tools,
    generate_structured_json,
    get_active_gemini_model,
)
from app.services.coach_tools import COACH_TOOL_DECLARATIONS


class TestGeminiInteractionsStack(unittest.TestCase):
    def setUp(self):
        init_db()
        self.user_id = "test_gemini_interactions_user"
        self.token = set_current_user_context(self.user_id)
        set_setting("gemini_api_key", "AIzaSyTestFakeKeyForInteractions1234567", user_id=self.user_id)

    def tearDown(self):
        reset_current_user_context(self.token)

    def test_models_and_generation_config_use_gemini_4_without_deprecated_params(self):
        self.assertEqual(PRIMARY_GEMINI_MODEL, "gemini-4-hydrogen")
        for m in FALLBACK_GEMINI_MODELS:
            self.assertFalse(m.startswith("gemini-2."), f"Deprecated model found: {m}")
            self.assertFalse(m.startswith("gemini-1."), f"Deprecated model found: {m}")
            self.assertNotIn("preview", m)

        cfg = build_generation_config("gemini-4-hydrogen", thinking_level="minimal")
        # Gemini 4 Hydrogen rejects "minimal" -> coerced to "low", no temperature/top_p/top_k, >= 32768 tokens
        self.assertEqual(cfg["thinking_level"], "low")
        self.assertGreaterEqual(cfg["max_output_tokens"], 32768)
        self.assertNotIn("temperature", cfg)
        self.assertNotIn("top_p", cfg)
        self.assertNotIn("top_k", cfg)

    def test_tool_declarations_normalize_to_json_schema(self):
        tools = build_interactions_tools(COACH_TOOL_DECLARATIONS)
        self.assertGreater(len(tools), 0)
        first = tools[0]
        self.assertEqual(first["type"], "function")
        self.assertEqual(first["parameters"]["type"], "object")
        for prop in first["parameters"].get("properties", {}).values():
            self.assertEqual(prop["type"], prop["type"].lower())

    def test_structured_output_uses_response_format_schema(self):
        captured = []

        def fake_create(**kwargs):
            captured.append(kwargs)
            return SimpleNamespace(
                output_text='{"summary": "Targets 280W FTP.", "key_facts": ["Indoor Zwift weekdays"]}'
            )

        fake_client = MagicMock()
        fake_client.interactions.create.side_effect = fake_create

        schema = {
            "type": "object",
            "properties": {
                "summary": {"type": "string"},
                "key_facts": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["summary", "key_facts"],
        }

        with patch("app.services.gemini_client.create_genai_client", return_value=fake_client):
            parsed, model_used = generate_structured_json("fake-key", "Summarize", schema)

        self.assertEqual(model_used, PRIMARY_GEMINI_MODEL)
        self.assertEqual(parsed["summary"], "Targets 280W FTP.")
        self.assertEqual(len(captured), 1)
        req = captured[0]
        self.assertEqual(req["store"], False)
        self.assertEqual(req["response_format"]["type"], "text")
        self.assertEqual(req["response_format"]["mime_type"], "application/json")
        self.assertEqual(req["response_format"]["schema"]["type"], "object")

    def test_multi_turn_function_calling_loop(self):
        calls = []

        def fake_create(**kwargs):
            calls.append(kwargs)
            if len(calls) == 1:
                fc_step = SimpleNamespace(
                    type="function_call",
                    id="call_strava_1",
                    name="get_active_spiderweb_goal",
                    arguments={},
                    model_dump=lambda **kw: {
                        "type": "function_call",
                        "id": "call_strava_1",
                        "name": "get_active_spiderweb_goal",
                        "arguments": {},
                    },
                )
                return SimpleNamespace(steps=[fc_step], output_text=None)
            return SimpleNamespace(
                steps=[
                    SimpleNamespace(
                        type="model_output",
                        content=[SimpleNamespace(type="text", text="Your spiderweb goal is on track at 250W FTP.")],
                    )
                ],
                output_text="Your spiderweb goal is on track at 250W FTP.",
            )

        fake_client = MagicMock()
        fake_client.interactions.create.side_effect = fake_create

        with patch("app.services.gemini_client.create_genai_client", return_value=fake_client), \
             patch("app.services.coach_tools.execute_coach_tool", return_value={"tool_summary": "Loaded goal", "goal": "All-Rounder"}):
            reply, executed_tools = call_gemini_api(
                "fake-key", "You are a cycling coach.", [], "Check my spiderweb goal", user_id=self.user_id
            )

        self.assertIn("250W FTP", reply)
        self.assertEqual(len(executed_tools), 1)
        self.assertEqual(executed_tools[0]["name"], "get_active_spiderweb_goal")
        # Second turn input must include function_call and function_result steps
        turn2_steps = calls[1]["input"]
        step_types = [s["type"] for s in turn2_steps]
        self.assertIn("function_call", step_types)
        self.assertIn("function_result", step_types)

    def test_sse_streaming_endpoint_emits_deltas_and_done(self):
        def fake_stream_create(**kwargs):
            self.assertTrue(kwargs.get("stream"))
            return iter([
                SimpleNamespace(event_type="step.delta", index=0, delta=SimpleNamespace(type="text", text="Great aerobic ")),
                SimpleNamespace(event_type="step.delta", index=0, delta=SimpleNamespace(type="text", text="consistency today!")),
                SimpleNamespace(
                    event_type="interaction.completed",
                    interaction=SimpleNamespace(
                        steps=[
                            SimpleNamespace(
                                type="model_output",
                                content=[SimpleNamespace(type="text", text="Great aerobic consistency today!")],
                            )
                        ],
                        output_text="Great aerobic consistency today!",
                    ),
                ),
            ])

        fake_client = MagicMock()
        fake_client.interactions.create.side_effect = fake_stream_create

        with patch("app.services.gemini_client.create_genai_client", return_value=fake_client):
            events = list(stream_coach_chat("How is my training looking?"))

        event_names = [ev[0] for ev in events]
        self.assertIn("status", event_names)
        self.assertIn("delta", event_names)
        self.assertEqual(event_names[-1], "done")

        deltas = "".join(payload["text"] for name, payload in events if name == "delta")
        self.assertEqual(deltas, "Great aerobic consistency today!")
        done_payload = events[-1][1]
        self.assertTrue(done_payload["success"])
        self.assertEqual(done_payload["provider"], "gemini")
        self.assertEqual(done_payload["model"], get_active_gemini_model())

    def test_http_chat_stream_route_returns_event_stream(self):
        def fake_stream_events(msg, hist):
            yield ("status", {"message": "Consulting gemini-4-hydrogen..."})
            yield ("delta", {"text": "Steady Zone 2 spin."})
            yield ("done", {"success": True, "reply": "Steady Zone 2 spin.", "provider": "gemini", "model": "gemini-4-hydrogen"})

        from app.database import create_session, DEFAULT_USER_ID
        token = create_session(DEFAULT_USER_ID)
        client = TestClient(app)
        with patch("app.routers.chat.stream_coach_chat", side_effect=fake_stream_events):
            resp = client.post(
                "/api/chat/stream",
                json={"message": "What today?"},
                headers={"Authorization": f"Bearer {token}"},
            )

        self.assertEqual(resp.status_code, 200)
        self.assertIn("text/event-stream", resp.headers.get("content-type", ""))
        body = resp.text
        self.assertIn("event: status", body)
        self.assertIn("event: delta", body)
        self.assertIn("event: done", body)
        self.assertIn("Steady Zone 2 spin.", body)

    def test_sse_streaming_preserves_thought_signature_on_tool_calls(self):
        self.assertNotIn("gemini-4-argon", FALLBACK_GEMINI_MODELS)
        self.assertIn("gemini-4-neon", FALLBACK_GEMINI_MODELS)

        from app.services.gemini_client import stream_coach_interaction

        calls = []

        def fake_stream_create(**kwargs):
            calls.append(kwargs)
            if len(calls) == 1:
                return iter([
                    SimpleNamespace(
                        event_type="step.start",
                        index=0,
                        step=SimpleNamespace(type="thought"),
                    ),
                    SimpleNamespace(
                        event_type="step.delta",
                        index=0,
                        delta=SimpleNamespace(
                            type="thought_summary",
                            content=SimpleNamespace(type="text", text="Checking forecast."),
                        ),
                    ),
                    SimpleNamespace(
                        event_type="step.delta",
                        index=0,
                        delta=SimpleNamespace(
                            type="thought_signature",
                            signature="sig_encrypted_thought_123",
                        ),
                    ),
                    SimpleNamespace(
                        event_type="step.start",
                        index=1,
                        step=SimpleNamespace(
                            type="function_call",
                            id="fc_1",
                            name="get_active_spiderweb_goal",
                            arguments={},
                        ),
                    ),
                    SimpleNamespace(
                        event_type="step.delta",
                        index=1,
                        delta=SimpleNamespace(type="arguments_delta", arguments="{}"),
                    ),
                    SimpleNamespace(
                        event_type="interaction.completed",
                        interaction=SimpleNamespace(id="int_1", status="requires_action", steps=None),
                    ),
                ])
            return iter([
                SimpleNamespace(
                    event_type="step.delta",
                    index=0,
                    delta=SimpleNamespace(type="text", text="Your original forecast was 60-Min Endurance."),
                ),
                SimpleNamespace(
                    event_type="interaction.completed",
                    interaction=SimpleNamespace(id="int_2", status="completed", steps=None),
                ),
            ])

        fake_client = MagicMock()
        fake_client.interactions.create.side_effect = fake_stream_create

        with patch("app.services.gemini_client.create_genai_client", return_value=fake_client):
            events = list(
                stream_coach_interaction(
                    "fake-key",
                    "You are a cycling coach.",
                    [],
                    "What was the original workout forecasted for today?",
                    COACH_TOOL_DECLARATIONS,
                    lambda name, args, uid: {"tool_summary": "Checked goal"},
                    lambda txt: txt.strip(),
                    user_id=self.user_id,
                )
            )

        complete_events = [e for e in events if e["type"] == "complete"]
        self.assertEqual(len(complete_events), 1)
        self.assertIn("Your original forecast was 60-Min Endurance.", complete_events[0]["text"])
        self.assertEqual(len(calls), 2)

        turn2_steps = calls[1]["input"]
        thought_idx = next(i for i, s in enumerate(turn2_steps) if s.get("type") == "thought")
        fc_idx = next(i for i, s in enumerate(turn2_steps) if s.get("type") == "function_call")
        fr_idx = next(i for i, s in enumerate(turn2_steps) if s.get("type") == "function_result")
        self.assertLess(thought_idx, fc_idx)
        self.assertLess(fc_idx, fr_idx)
        self.assertEqual(turn2_steps[thought_idx]["signature"], "sig_encrypted_thought_123")


if __name__ == "__main__":
    unittest.main()
