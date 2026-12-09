"""
Unified Google Gemini Interactions API client for PowerSync.

Uses the official ``google-genai`` SDK (>= 3.5.0) targeting the stable ``v1``
Interactions API with current Gemini 4 / 3.5 models:
  - Primary: ``gemini-4-hydrogen`` (fast, balanced agentic & multimodal coach)
  - Fast fallback: ``gemini-3.5-flash-lite`` (high-throughput, lowest latency)
  - Reasoning fallback: ``gemini-4-neon`` (frontier reasoning)

All requests run stateless (``store=False``) so athlete telemetry and multi-user
conversations remain strictly isolated inside PowerSync's per-user database.
"""

from __future__ import annotations

import json
import re
import time
from typing import Any, Callable, Dict, Generator, Iterable, List, Optional, Tuple

from google import genai

from app.database import get_current_user_id

PRIMARY_GEMINI_MODEL = "gemini-4-hydrogen"
FALLBACK_GEMINI_MODELS: Tuple[str, ...] = (
    "gemini-4-hydrogen",
    "gemini-3.5-flash-lite",
    "gemini-4-neon",
)

# Gemini 4 models share a unified 1M token window for input + thinking + output;
# keep max_output_tokens >= 32768 per Gemini 4 migration guidelines.
DEFAULT_MAX_OUTPUT_TOKENS = 32768

_ACTIVE_WORKING_MODEL: str = PRIMARY_GEMINI_MODEL
_LAST_GEMINI_ERROR_BY_USER: Dict[str, str] = {}

_SCHEMA_TYPE_MAP = {
    "OBJECT": "object",
    "STRING": "string",
    "INTEGER": "integer",
    "NUMBER": "number",
    "BOOLEAN": "boolean",
    "ARRAY": "array",
    "NULL": "null",
}


def get_active_gemini_model() -> str:
    """Return the most recently confirmed working Gemini model name."""
    return _ACTIVE_WORKING_MODEL or PRIMARY_GEMINI_MODEL


def set_active_gemini_model(model: str) -> None:
    """Update the cached active model name."""
    global _ACTIVE_WORKING_MODEL
    if model:
        _ACTIVE_WORKING_MODEL = model


def get_last_gemini_error(user_id: Optional[str] = None) -> str:
    """Return the last recorded Gemini API error for a specific user."""
    uid = user_id or get_current_user_id()
    return _LAST_GEMINI_ERROR_BY_USER.get(uid, "")


def clear_last_gemini_error(user_id: Optional[str] = None) -> None:
    """Clear the last recorded Gemini API error for a specific user."""
    uid = user_id or get_current_user_id()
    _LAST_GEMINI_ERROR_BY_USER.pop(uid, None)


def record_last_gemini_error(error_msg: str, user_id: Optional[str] = None) -> None:
    """Record a per-user Gemini API error string for diagnostics."""
    uid = user_id or get_current_user_id()
    if error_msg:
        _LAST_GEMINI_ERROR_BY_USER[uid] = error_msg


def create_genai_client(api_key: str) -> genai.Client:
    """Construct a Google GenAI client targeting the stable v1 Interactions API."""
    return genai.Client(api_key=api_key)


def get_ordered_models(preferred_models: Optional[Iterable[str]] = None) -> List[str]:
    """Return the model fallback chain prioritized with the cached working model first."""
    base = list(preferred_models) if preferred_models else list(FALLBACK_GEMINI_MODELS)
    active = get_active_gemini_model()
    if active in base:
        base.remove(active)
        base.insert(0, active)
    return base


def normalize_json_schema(node: Any) -> Any:
    """Recursively convert uppercase OpenAPI types (e.g. OBJECT/STRING) to JSON Schema."""
    if isinstance(node, dict):
        out: Dict[str, Any] = {}
        for k, v in node.items():
            if k == "type" and isinstance(v, str):
                out[k] = _SCHEMA_TYPE_MAP.get(v.upper(), v.lower())
            else:
                out[k] = normalize_json_schema(v)
        return out
    if isinstance(node, list):
        return [normalize_json_schema(item) for item in node]
    return node


def build_interactions_tools(declarations: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Convert PowerSync coach tool declarations to Interactions API function tool dicts."""
    tools: List[Dict[str, Any]] = []
    for decl in declarations:
        if not isinstance(decl, dict) or not decl.get("name"):
            continue
        params = normalize_json_schema(decl.get("parameters") or {"type": "object", "properties": {}})
        tools.append(
            {
                "type": "function",
                "name": decl["name"],
                "description": decl.get("description", ""),
                "parameters": params,
            }
        )
    return tools


def build_generation_config(
    model: str,
    *,
    thinking_level: str = "low",
    max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS,
) -> Dict[str, Any]:
    """
    Build an Interactions API generation_config dict compliant with Gemini 4 / 3.5 models.

    Note: ``temperature``, ``top_p``, and ``top_k`` are intentionally omitted because
    they are deprecated/unsupported on Gemini 4 Hydrogen, Gemini 4 Argon, and
    Gemini 3.5 Flash-Lite.
    """
    level = thinking_level
    # Gemini 4 models reject "minimal"; map to "low" safely.
    if model.startswith("gemini-4-") and level == "minimal":
        level = "low"
    safe_tokens = max(int(max_output_tokens or DEFAULT_MAX_OUTPUT_TOKENS), DEFAULT_MAX_OUTPUT_TOKENS)
    return {
        "thinking_level": level,
        "max_output_tokens": safe_tokens,
    }


def build_stateless_history(
    history: List[Dict[str, str]],
    user_message: str,
    max_turns: int = 10,
) -> List[Dict[str, Any]]:
    """
    Convert persisted chat messages into stateless Interactions API ``steps``
    (strictly alternating ``user_input`` and ``model_output`` steps).
    """
    clean_history: List[Dict[str, str]] = []
    for msg in history or []:
        text = (msg.get("text") or msg.get("content") or "").strip()
        role = "user_input" if msg.get("role") in ("user", "athlete") else "model_output"
        if text and text != user_message:
            if len(text) > 1200:
                text = text[:1197] + "..."
            clean_history.append({"type": role, "text": text})

    steps: List[Dict[str, Any]] = []
    for msg in clean_history[-max_turns:]:
        step_type = msg["type"]
        text = msg["text"]
        if steps and steps[-1]["type"] == step_type:
            steps[-1]["content"][0]["text"] += f"\n\n{text}"
        else:
            steps.append({"type": step_type, "content": [{"type": "text", "text": text}]})

    # Ensure conversation doesn't end with a dangling prior user message before current turn
    if steps and steps[-1]["type"] == "user_input":
        steps.pop()

    steps.append({"type": "user_input", "content": [{"type": "text", "text": user_message}]})
    return steps


def _step_to_dict(step: Any) -> Dict[str, Any]:
    """Serialize an SDK Step object (or plain dict) for stateless history continuation."""
    if isinstance(step, dict):
        return step
    if hasattr(step, "model_dump"):
        return step.model_dump(by_alias=True, exclude_none=True)
    if hasattr(step, "__dict__"):
        return {k: v for k, v in vars(step).items() if v is not None}
    return dict(step)


def _step_attr(step: Any, key: str, default: Any = None) -> Any:
    if isinstance(step, dict):
        return step.get(key, default)
    return getattr(step, key, default)


def extract_output_text(interaction: Any) -> str:
    """Extract final model text from an Interactions API response object or dict."""
    if interaction is None:
        return ""
    output_text = getattr(interaction, "output_text", None)
    if isinstance(output_text, str) and output_text.strip():
        return output_text.strip()

    steps = _step_attr(interaction, "steps") or []
    parts: List[str] = []
    for step in steps:
        if _step_attr(step, "type") == "model_output":
            content = _step_attr(step, "content") or []
            for block in content:
                if _step_attr(block, "type") == "text":
                    txt = _step_attr(block, "text") or ""
                    if txt:
                        parts.append(txt)
    return "\n".join(parts).strip()


def _extract_function_calls(interaction: Any) -> List[Dict[str, Any]]:
    steps = _step_attr(interaction, "steps") or []
    calls: List[Dict[str, Any]] = []
    for step in steps:
        if _step_attr(step, "type") == "function_call":
            args = _step_attr(step, "arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except Exception:
                    args = {}
            calls.append(
                {
                    "id": _step_attr(step, "id") or "",
                    "name": _step_attr(step, "name") or "",
                    "arguments": args if isinstance(args, dict) else {},
                }
            )
    return calls


def _format_error(exc: Exception) -> str:
    msg = str(exc).replace("\n", " ").strip()
    if len(msg) > 140:
        msg = msg[:137] + "..."
    return f"{type(exc).__name__} ({msg})" if msg else type(exc).__name__


def generate_structured_json(
    api_key: str,
    prompt: str,
    schema: Dict[str, Any],
    *,
    system_instruction: Optional[str] = None,
    models: Optional[Iterable[str]] = None,
    timeout: float = 22.0,
    thinking_level: str = "low",
    user_id: Optional[str] = None,
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """
    Generate a strict JSON object conforming to ``schema`` via the Interactions API
    ``response_format`` parameter.

    Returns ``(parsed_dict, model_used)`` on success or ``(None, None)`` on failure.
    """
    uid = user_id or get_current_user_id()
    client = create_genai_client(api_key)
    response_format = {
        "type": "text",
        "mime_type": "application/json",
        "schema": normalize_json_schema(schema),
    }

    errors: List[str] = []
    for model in get_ordered_models(models):
        try:
            req_kwargs: Dict[str, Any] = {
                "model": model,
                "input": prompt,
                "store": False,
                "response_format": response_format,
                "generation_config": build_generation_config(
                    model, thinking_level=thinking_level
                ),
                "timeout": timeout,
            }
            if system_instruction:
                req_kwargs["system_instruction"] = system_instruction

            interaction = client.interactions.create(**req_kwargs)
            raw_text = extract_output_text(interaction)
            if not raw_text:
                errors.append(f"{model}: empty output")
                continue

            cleaned = re.sub(r"^```(?:json)?\s*", "", raw_text.strip())
            cleaned = re.sub(r"\s*```$", "", cleaned).strip()
            parsed = json.loads(cleaned)
            if isinstance(parsed, dict):
                set_active_gemini_model(model)
                clear_last_gemini_error(uid)
                return parsed, model
            errors.append(f"{model}: non-object JSON")
        except Exception as exc:
            errors.append(f"{model}: {_format_error(exc)}")
            print(f"Gemini Interactions structured output error ({model}): {exc}")

    if errors:
        record_last_gemini_error(" | ".join(errors[-3:]), user_id=uid)
    return None, None


def run_coach_interaction(
    api_key: str,
    system_instruction: str,
    history: List[Dict[str, str]],
    user_message: str,
    tool_declarations: List[Dict[str, Any]],
    tool_executor: Callable[[str, Dict[str, Any], str], Dict[str, Any]],
    output_cleaner: Callable[[str], str],
    *,
    user_id: Optional[str] = None,
    max_tool_turns: int = 4,
    deadline_seconds: float = 38.0,
) -> Tuple[Optional[str], List[Dict[str, Any]], Optional[str]]:
    """
    Execute a multi-turn stateless coach chat turn with function calling using
    the official ``google-genai`` Interactions API.

    Returns ``(clean_reply, executed_tools, model_used)``.
    """
    uid = user_id or get_current_user_id()
    clear_last_gemini_error(uid)

    client = create_genai_client(api_key)
    base_steps = build_stateless_history(history, user_message)
    tools = build_interactions_tools(tool_declarations)
    deadline = time.monotonic() + deadline_seconds
    model_errors: List[str] = []

    for model in get_ordered_models():
        remaining = deadline - time.monotonic()
        if remaining <= 4.0:
            model_errors.append(f"deadline exceeded ({int(deadline_seconds)}s)")
            break

        cur_steps = [dict(s) for s in base_steps]
        executed_tools: List[Dict[str, Any]] = []
        gen_config = build_generation_config(model, thinking_level="low")

        try:
            for turn_idx in range(max_tool_turns):
                remaining = deadline - time.monotonic()
                if remaining <= 4.0:
                    break
                is_final_turn = turn_idx == max_tool_turns - 1
                req_timeout = min(18.0, max(4.0, remaining))

                req_kwargs: Dict[str, Any] = {
                    "model": model,
                    "store": False,
                    "system_instruction": system_instruction,
                    "input": cur_steps,
                    "generation_config": gen_config,
                    "timeout": req_timeout,
                }
                if tools and not is_final_turn:
                    req_kwargs["tools"] = tools

                interaction = client.interactions.create(**req_kwargs)
                fn_calls = _extract_function_calls(interaction)

                if not fn_calls or is_final_turn:
                    raw_text = extract_output_text(interaction)
                    clean_text = output_cleaner(raw_text)
                    if clean_text:
                        set_active_gemini_model(model)
                        clear_last_gemini_error(uid)
                        print(
                            f"Gemini Interactions API success using {model} "
                            f"with {len(executed_tools)} tool call(s)"
                        )
                        return clean_text, executed_tools, model
                    if not fn_calls:
                        model_errors.append(f"{model}: empty text")
                        break

                # Preserve model steps (including thoughts and function_call steps)
                for step in _step_attr(interaction, "steps") or []:
                    cur_steps.append(_step_to_dict(step))

                # Execute each requested tool and append function_result steps
                for fc in fn_calls:
                    fn_name = fc["name"]
                    fn_args = fc["arguments"]
                    call_id = fc["id"]
                    tool_result = tool_executor(fn_name, fn_args, uid)
                    executed_tools.append(
                        {
                            "name": fn_name,
                            "args": fn_args,
                            "summary": tool_result.get("tool_summary", f"Executed {fn_name}"),
                        }
                    )
                    cur_steps.append(
                        {
                            "type": "function_result",
                            "name": fn_name,
                            "call_id": call_id,
                            "result": [{"type": "text", "text": json.dumps(tool_result)}],
                        }
                    )

        except Exception as exc:
            model_errors.append(f"{model}: {_format_error(exc)}")
            print(f"Gemini Interactions API error with {model}: {exc}")

    if model_errors:
        record_last_gemini_error(" | ".join(model_errors[-3:]), user_id=uid)
    return None, [], None


def stream_coach_interaction(
    api_key: str,
    system_instruction: str,
    history: List[Dict[str, str]],
    user_message: str,
    tool_declarations: List[Dict[str, Any]],
    tool_executor: Callable[[str, Dict[str, Any], str], Dict[str, Any]],
    output_cleaner: Callable[[str], str],
    *,
    user_id: Optional[str] = None,
    max_tool_turns: int = 4,
    deadline_seconds: float = 45.0,
) -> Generator[Dict[str, Any], None, None]:
    """
    Stream a multi-turn stateless coach chat turn with function calling via
    ``client.interactions.create(..., stream=True)``.

    Yields structured event dicts:
      - ``{"type": "tool_start", "name": str, "args": dict}``
      - ``{"type": "tool_done", "name": str, "summary": str}``
      - ``{"type": "delta", "text": str}``
      - ``{"type": "complete", "text": str, "executed_tools": list, "model": str}``
      - ``{"type": "error", "detail": str}``
    """
    uid = user_id or get_current_user_id()
    clear_last_gemini_error(uid)

    client = create_genai_client(api_key)
    base_steps = build_stateless_history(history, user_message)
    tools = build_interactions_tools(tool_declarations)
    deadline = time.monotonic() + deadline_seconds
    model_errors: List[str] = []

    for model in get_ordered_models():
        remaining = deadline - time.monotonic()
        if remaining <= 4.0:
            model_errors.append(f"deadline exceeded ({int(deadline_seconds)}s)")
            break

        cur_steps = [dict(s) for s in base_steps]
        executed_tools: List[Dict[str, Any]] = []
        gen_config = build_generation_config(model, thinking_level="low")
        emitted_any_text = False

        try:
            for turn_idx in range(max_tool_turns):
                remaining = deadline - time.monotonic()
                if remaining <= 4.0:
                    break
                is_final_turn = turn_idx == max_tool_turns - 1
                req_timeout = min(22.0, max(5.0, remaining))

                req_kwargs: Dict[str, Any] = {
                    "model": model,
                    "store": False,
                    "system_instruction": system_instruction,
                    "input": cur_steps,
                    "generation_config": gen_config,
                    "stream": True,
                    "timeout": req_timeout,
                }
                if tools and not is_final_turn:
                    req_kwargs["tools"] = tools

                stream = client.interactions.create(**req_kwargs)

                turn_text_chunks: List[str] = []
                active_fn_calls: Dict[int, Dict[str, Any]] = {}
                streamed_steps: Dict[int, Dict[str, Any]] = {}
                completed_interaction = None

                for event in stream:
                    ev_type = _step_attr(event, "event_type") or ""
                    if ev_type == "step.start":
                        step = _step_attr(event, "step")
                        idx = _step_attr(event, "index", 0)
                        step_type = _step_attr(step, "type") if step else ""
                        if step_type == "function_call":
                            active_fn_calls[idx] = {
                                "id": _step_attr(step, "id") or "",
                                "name": _step_attr(step, "name") or "",
                                "arguments_raw": "",
                                "arguments": _step_attr(step, "arguments") or {},
                            }
                        elif step_type == "thought":
                            raw_summary = _step_attr(step, "summary") or []
                            streamed_steps[idx] = {
                                "type": "thought",
                                "signature": _step_attr(step, "signature") or "",
                                "summary": [_step_to_dict(s) for s in raw_summary],
                            }
                        elif step_type == "model_output":
                            streamed_steps[idx] = {
                                "type": "model_output",
                                "text": "",
                            }
                        elif step_type:
                            streamed_steps[idx] = _step_to_dict(step)
                    elif ev_type == "step.delta":
                        delta = _step_attr(event, "delta")
                        idx = _step_attr(event, "index", 0)
                        delta_type = _step_attr(delta, "type") if delta else ""
                        if delta_type == "text":
                            chunk = _step_attr(delta, "text") or ""
                            if chunk:
                                turn_text_chunks.append(chunk)
                                emitted_any_text = True
                                yield {"type": "delta", "text": chunk}
                                if idx in streamed_steps and streamed_steps[idx].get("type") == "model_output":
                                    streamed_steps[idx]["text"] = (
                                        streamed_steps[idx].get("text") or ""
                                    ) + chunk
                        elif delta_type == "arguments_delta" and idx in active_fn_calls:
                            arg_chunk = _step_attr(delta, "arguments") or ""
                            if isinstance(arg_chunk, str):
                                active_fn_calls[idx]["arguments_raw"] += arg_chunk
                        elif delta_type == "thought_signature":
                            sig = _step_attr(delta, "signature") or ""
                            if sig:
                                if idx not in streamed_steps:
                                    streamed_steps[idx] = {
                                        "type": "thought",
                                        "signature": "",
                                        "summary": [],
                                    }
                                streamed_steps[idx]["signature"] = (
                                    streamed_steps[idx].get("signature") or ""
                                ) + sig
                        elif delta_type == "thought_summary":
                            if idx not in streamed_steps:
                                streamed_steps[idx] = {
                                    "type": "thought",
                                    "signature": "",
                                    "summary": [],
                                }
                            content = _step_attr(delta, "content")
                            if content is not None:
                                streamed_steps[idx]["summary"].append(_step_to_dict(content))
                            else:
                                summary_txt = _step_attr(delta, "text") or ""
                                if summary_txt:
                                    streamed_steps[idx]["summary"].append(
                                        {"type": "text", "text": summary_txt}
                                    )
                    elif ev_type == "interaction.completed":
                        completed_interaction = _step_attr(event, "interaction")

                # Collect function calls either from the completed interaction or streamed steps
                fn_calls: List[Dict[str, Any]] = []
                if completed_interaction is not None:
                    fn_calls = _extract_function_calls(completed_interaction)

                if not fn_calls and active_fn_calls:
                    for idx in sorted(active_fn_calls.keys()):
                        entry = active_fn_calls[idx]
                        parsed_args = entry.get("arguments") or {}
                        if entry.get("arguments_raw"):
                            try:
                                parsed_args = json.loads(entry["arguments_raw"])
                            except Exception:
                                pass
                        fn_calls.append(
                            {
                                "id": entry["id"],
                                "name": entry["name"],
                                "arguments": parsed_args if isinstance(parsed_args, dict) else {},
                            }
                        )

                if not fn_calls or is_final_turn:
                    full_raw = "".join(turn_text_chunks).strip()
                    if not full_raw and completed_interaction is not None:
                        full_raw = extract_output_text(completed_interaction)
                    clean_text = output_cleaner(full_raw)
                    if clean_text:
                        set_active_gemini_model(model)
                        clear_last_gemini_error(uid)
                        yield {
                            "type": "complete",
                            "text": clean_text,
                            "executed_tools": executed_tools,
                            "model": model,
                        }
                        return
                    if not fn_calls:
                        model_errors.append(f"{model}: empty streamed text")
                        break

                # Append model steps from this turn to stateless history
                if completed_interaction is not None and (_step_attr(completed_interaction, "steps") or []):
                    for step in _step_attr(completed_interaction, "steps") or []:
                        cur_steps.append(_step_to_dict(step))
                else:
                    for idx in sorted(set(streamed_steps.keys()) | set(active_fn_calls.keys())):
                        if idx in active_fn_calls:
                            entry = active_fn_calls[idx]
                            parsed_args = entry.get("arguments") or {}
                            if entry.get("arguments_raw"):
                                try:
                                    parsed_args = json.loads(entry["arguments_raw"])
                                except Exception:
                                    pass
                            cur_steps.append(
                                {
                                    "type": "function_call",
                                    "id": entry["id"],
                                    "name": entry["name"],
                                    "arguments": parsed_args if isinstance(parsed_args, dict) else {},
                                }
                            )
                        elif idx in streamed_steps:
                            s = streamed_steps[idx]
                            s_type = s.get("type")
                            if s_type == "thought":
                                thought_step: Dict[str, Any] = {"type": "thought"}
                                if s.get("signature"):
                                    thought_step["signature"] = s["signature"]
                                if s.get("summary"):
                                    thought_step["summary"] = s["summary"]
                                if thought_step.get("signature") or thought_step.get("summary"):
                                    cur_steps.append(thought_step)
                            elif s_type == "model_output":
                                if s.get("text"):
                                    cur_steps.append(
                                        {
                                            "type": "model_output",
                                            "content": [{"type": "text", "text": s["text"]}],
                                        }
                                    )
                            else:
                                cur_steps.append(dict(s))

                # Execute tools and notify the stream client in real time
                for fc in fn_calls:
                    fn_name = fc["name"]
                    fn_args = fc["arguments"]
                    call_id = fc["id"]
                    yield {"type": "tool_start", "name": fn_name, "args": fn_args}
                    tool_result = tool_executor(fn_name, fn_args, uid)
                    summary = tool_result.get("tool_summary", f"Executed {fn_name}")
                    executed_tools.append(
                        {"name": fn_name, "args": fn_args, "summary": summary}
                    )
                    yield {"type": "tool_done", "name": fn_name, "summary": summary}
                    cur_steps.append(
                        {
                            "type": "function_result",
                            "name": fn_name,
                            "call_id": call_id,
                            "result": [{"type": "text", "text": json.dumps(tool_result)}],
                        }
                    )

        except Exception as exc:
            model_errors.append(f"{model}: {_format_error(exc)}")
            print(f"Gemini Interactions streaming error with {model}: {exc}")
            # If we already streamed partial tokens to the UI, don't silently concatenate a second model
            if emitted_any_text:
                break

    err_summary = " | ".join(model_errors[-3:]) if model_errors else "No response from Gemini"
    record_last_gemini_error(err_summary, user_id=uid)
    yield {"type": "error", "detail": err_summary}
