import os
import tempfile
import unittest
from unittest.mock import patch

_TMP_DB = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_TMP_DB.close()
os.environ["DATABASE_PATH"] = _TMP_DB.name

from fastapi.testclient import TestClient

from app.database import (
    get_athlete_date,
    get_scheduled_workout_for_date,
    init_db,
    reset_current_user_context,
    set_current_user_context,
    set_setting,
)
from app.main import app


class TestWorkoutLibraryStudio(unittest.TestCase):
    def setUp(self):
        init_db()
        self.user_id = "test_library_studio_user"
        self.token = set_current_user_context(self.user_id)
        set_setting("athlete_ftp", 260, user_id=self.user_id)
        self.client = TestClient(app)

    def tearDown(self):
        reset_current_user_context(self.token)

    def test_zwo_download_endpoints_and_button_removed(self):
        with open("/home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html", "r", encoding="utf-8") as f:
            html = f.read()

        self.assertIn(">Workout Library<", html)
        self.assertNotIn("btnArchiveDownloadZwo", html)
        self.assertIn("archiveWorkspaceToggle", html)
        self.assertIn("btnArchivePaneLibrary", html)
        self.assertIn("btnArchivePaneCustomizer", html)
        self.assertIn("archiveAiGenForm", html)
        self.assertIn("btnArchiveRefreshNotes", html)
        self.assertIn("btnArchiveScheduleToday", html)

        res1 = self.client.get("/api/workouts/download-zwo")
        self.assertEqual(res1.status_code, 404)
        res2 = self.client.post("/api/workouts/archive/download-zwo", json={"title": "Test", "intervals": []})
        self.assertIn(res2.status_code, (404, 405))

    def test_generate_ai_workout_with_gemini_and_fallback(self):
        fake_ai = {
            "title": "AI 50m Threshold Over-Unders",
            "focus_area": "Lactate Threshold",
            "ai_rationale": "Alternating over-under threshold blocks to improve lactate clearance at 260W FTP.",
            "intervals": [
                {"type": "Warmup", "name": "Warmup", "duration_sec": 600, "power_low_pct": 45, "power_high_pct": 75, "cadence": 88},
                {"type": "Repeats", "name": "Over-Unders", "repeat": 3, "on_duration_sec": 180, "off_duration_sec": 120, "on_power_pct": 103, "off_power_pct": 92, "cadence": 92},
                {"type": "Cooldown", "name": "Cooldown", "duration_sec": 300, "power_low_pct": 65, "power_high_pct": 40, "cadence": 82},
            ],
        }
        set_setting("gemini_api_key", "AIzaSyTestKey1234567890", user_id=self.user_id)
        with patch("app.routers.workouts.get_current_user_id", return_value=self.user_id), \
             patch("app.services.coach_chat_service.get_gemini_api_key", return_value="AIzaSyTestKey1234567890"), \
             patch("app.services.gemini_client.generate_structured_json", return_value=(fake_ai, "gemini-4-hydrogen")):
            resp = self.client.post(
                "/api/workouts/archive/generate-ai",
                json={"prompt": "50m threshold over-unders"},
            )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["success"])
        self.assertEqual(data["provider"], "gemini")
        self.assertEqual(data["workout"]["title"], "AI 50m Threshold Over-Unders")
        self.assertGreater(data["workout"]["estimated_tss"], 0)
        self.assertEqual(len(data["workout"]["intervals"]), 3)

        # Fallback path when Gemini returns None
        with patch("app.routers.workouts.get_current_user_id", return_value=self.user_id), \
             patch("app.services.gemini_client.generate_structured_json", return_value=(None, None)):
            resp_fb = self.client.post(
                "/api/workouts/archive/generate-ai",
                json={"prompt": "45 min vo2 max intervals"},
            )
        self.assertEqual(resp_fb.status_code, 200)
        fb_data = resp_fb.json()
        self.assertTrue(fb_data["success"])
        self.assertEqual(fb_data["provider"], "fallback")
        self.assertGreater(len(fb_data["workout"]["intervals"]), 0)

    def test_generate_ai_notes_reflects_modified_intervals(self):
        modified_intervals = [
            {"type": "Warmup", "name": "Warmup", "duration_sec": 300, "power_low_pct": 45, "power_high_pct": 70, "cadence": 88},
            {"type": "SteadyState", "name": "Tempo Climb", "duration_sec": 1800, "power_pct": 82, "cadence": 78},
            {"type": "Cooldown", "name": "Cooldown", "duration_sec": 300, "power_low_pct": 60, "power_high_pct": 40, "cadence": 85},
        ]
        with patch("app.routers.workouts.get_current_user_id", return_value=self.user_id), \
             patch("app.services.coach_chat_service.get_gemini_api_key", return_value="AIzaSyTestKey1234567890"), \
             patch(
                 "app.services.gemini_client.generate_structured_json",
                 return_value=(
                     {
                         "notes": "40-minute muscular tempo session featuring a 30-minute steady climb at 82% FTP (213W).",
                         "focus_area": "Muscular Tempo",
                     },
                     "gemini-4-hydrogen",
                 ),
             ):
            resp = self.client.post(
                "/api/workouts/archive/generate-notes",
                json={"title": "Modified Climb", "intervals": modified_intervals},
            )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["success"])
        self.assertIn("213W", data["notes"])
        self.assertEqual(data["focus_area"], "Muscular Tempo")

    def test_schedule_library_workout_as_today(self):
        intervals = [
            {"type": "Warmup", "name": "Warmup", "duration_sec": 300, "power_low_pct": 45, "power_high_pct": 70, "cadence": 88},
            {"type": "SteadyState", "name": "Sweet Spot", "duration_sec": 1200, "power_pct": 88, "cadence": 90},
            {"type": "Cooldown", "name": "Cooldown", "duration_sec": 300, "power_low_pct": 60, "power_high_pct": 40, "cadence": 85},
        ]
        with patch("app.routers.workouts.get_current_user_id", return_value=self.user_id):
            resp = self.client.post(
                "/api/workouts/archive/schedule-today",
                json={
                    "title": "Custom Library Sweet Spot",
                    "ai_rationale": "Targeted 20m sweet spot block.",
                    "focus_area": "Sweet Spot",
                    "intervals": intervals,
                },
            )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["success"])
        today_iso = get_athlete_date(self.user_id).isoformat()
        self.assertEqual(data["target_date"], today_iso)

        scheduled = get_scheduled_workout_for_date(today_iso, user_id=self.user_id)
        self.assertIsNotNone(scheduled)
        self.assertEqual(scheduled["title"], "Custom Library Sweet Spot")


if __name__ == "__main__":
    unittest.main()
