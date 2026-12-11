import datetime
import os
import tempfile
import unittest

_TMP_DB = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_TMP_DB.close()
os.environ["DATABASE_PATH"] = _TMP_DB.name

from app.database import (
    get_athlete_date,
    init_db,
    reset_current_user_context,
    set_current_user_context,
    set_setting,
)
from app.services.ai_coach import build_workout_bundle


class TestForecastAlternativeOption(unittest.TestCase):
    def setUp(self):
        init_db()
        self.user_id = "test_forecast_alt_user"
        self.token = set_current_user_context(self.user_id)
        self.today = get_athlete_date()
        self.today_iso = self.today.isoformat()

    def tearDown(self):
        reset_current_user_context(self.token)

    def test_recovery_divergence_keeps_original_forecast_as_alternative(self):
        forecasted_intervals = [
            {"type": "Warmup", "duration_sec": 600, "power_low_pct": 50, "power_high_pct": 70, "cadence": 88, "name": "Warmup"},
            {"type": "SteadyState", "duration_sec": 2400, "power_pct": 95, "cadence": 92, "name": "Threshold Block"},
            {"type": "Cooldown", "duration_sec": 600, "power_low_pct": 65, "power_high_pct": 45, "cadence": 85, "name": "Cooldown"},
        ]
        set_setting(
            "coach_forecast_plan",
            {
                self.today_iso: {
                    "date": self.today_iso,
                    "title": "60-Min Threshold Over-Under",
                    "duration_min": 60,
                    "focus_area": "Lactate Threshold",
                    "estimated_tss": 68,
                    "projected_recovery": 78,
                    "projected_zone": "green",
                    "ai_rationale": "Scheduled threshold progression.",
                    "intervals": forecasted_intervals,
                }
            },
            user_id=self.user_id,
        )

        # Actual recovery dropped to Yellow (46%) -> forecast is adapted
        bundle = build_workout_bundle(
            recovery_score=46,
            hrv_rmssd=48.0,
            sleep_score=74,
            recent_volume_hours=4.0,
            recent_high_intensity=False,
            target_duration_min=60,
            ftp=259,
            target_date=self.today,
        )

        primary = bundle["primary"]
        self.assertIn("Forecast Adapted", primary["ai_rationale"])
        self.assertNotEqual(primary["title"], "60-Min Threshold Over-Under")

        alt_ids = [o["id"] for o in bundle["alternatives"]]
        self.assertIn("workout_alt_forecast", alt_ids)
        orig_opt = next(o for o in bundle["all_options"] if o["id"] == "workout_alt_forecast")
        self.assertEqual(orig_opt["title"], "60-Min Threshold Over-Under")
        self.assertEqual(orig_opt["duration_minutes"], 60)
        self.assertEqual(orig_opt["estimated_tss"], 68)
        self.assertTrue(orig_opt.get("is_original_forecast"))
        self.assertTrue(orig_opt.get("zwo_content"))
        self.assertEqual(len(orig_opt["intervals"]), 3)

    def test_confirmed_forecast_does_not_duplicate_forecast_alternative(self):
        forecasted_intervals = [
            {"type": "Warmup", "duration_sec": 300, "power_low_pct": 50, "power_high_pct": 65, "cadence": 88, "name": "Warmup"},
            {"type": "SteadyState", "duration_sec": 1800, "power_pct": 88, "cadence": 90, "name": "Sweet Spot"},
            {"type": "Cooldown", "duration_sec": 300, "power_low_pct": 60, "power_high_pct": 45, "cadence": 85, "name": "Cooldown"},
        ]
        set_setting(
            "coach_forecast_plan",
            {
                self.today_iso: {
                    "date": self.today_iso,
                    "title": "40-Min Sweet Spot Cruise",
                    "duration_min": 40,
                    "focus_area": "Sweet Spot",
                    "estimated_tss": 45,
                    "projected_recovery": 76,
                    "projected_zone": "green",
                    "ai_rationale": "Target sweet spot block.",
                    "intervals": forecasted_intervals,
                }
            },
            user_id=self.user_id,
        )

        bundle = build_workout_bundle(
            recovery_score=74,
            hrv_rmssd=65.0,
            sleep_score=85,
            recent_volume_hours=4.0,
            recent_high_intensity=False,
            target_duration_min=40,
            ftp=259,
            target_date=self.today,
        )

        self.assertEqual(bundle["primary"]["title"], "40-Min Sweet Spot Cruise")
        alt_ids = [o["id"] for o in bundle["alternatives"]]
        self.assertNotIn("workout_alt_forecast", alt_ids)

    def test_adapted_from_rest_forecast_keeps_rest_as_alternative(self):
        set_setting(
            "coach_forecast_plan",
            {
                self.today_iso: {
                    "date": self.today_iso,
                    "title": "Rest & Recovery",
                    "duration_min": 0,
                    "focus_area": "Passive Recovery",
                    "estimated_tss": 0,
                    "projected_recovery": 26,
                    "projected_zone": "red",
                    "is_default_rest": True,
                    "ai_rationale": "Projected red recovery.",
                    "intervals": [],
                }
            },
            user_id=self.user_id,
        )

        # Actual recovery rebounded to Green (82%) -> adapts to active workout, keeps Rest as alternative
        bundle = build_workout_bundle(
            recovery_score=82,
            hrv_rmssd=75.0,
            sleep_score=90,
            recent_volume_hours=4.0,
            recent_high_intensity=False,
            target_duration_min=45,
            ftp=259,
            target_date=self.today,
        )

        self.assertGreater(bundle["primary"]["duration_minutes"], 0)
        orig_opt = next((o for o in bundle["alternatives"] if o["id"] == "workout_alt_forecast"), None)
        self.assertIsNotNone(orig_opt)
        self.assertEqual(orig_opt["title"], "Rest & Recovery")
        self.assertEqual(orig_opt["duration_minutes"], 0)
        self.assertEqual(orig_opt["option_type"], "rest")

    def test_time_crunched_option_stays_short_when_explicit_duration_is_60_or_75(self):
        for explicit_dur, expected_express in [(60, 35), (75, 35), (45, 30)]:
            bundle = build_workout_bundle(
                recovery_score=75,
                hrv_rmssd=65.0,
                sleep_score=85,
                recent_volume_hours=4.0,
                recent_high_intensity=False,
                target_duration_min=explicit_dur,
                ftp=259,
                target_date=self.today,
                has_explicit_duration=True,
            )
            express = next((o for o in bundle["all_options"] if o["id"] == "workout_alt_express"), None)
            self.assertIsNotNone(express, f"Missing workout_alt_express for {explicit_dur}m")
            self.assertEqual(
                express["duration_minutes"],
                expected_express,
                f"Expected Time-Crunched to be {expected_express}m when primary is {explicit_dur}m",
            )
            self.assertIn(f"({expected_express}m)", express["badge"])

    def test_tweaking_prescribed_then_adjusting_original_forecast_does_not_copy_prescribed(self):
        from app.database import get_scheduled_workout_for_date, get_setting, save_scheduled_workout
        from app.routers.workouts import WorkoutGenerateRequest, generate_workout
        from app.services.forecast_service import get_forecast_for_date

        forecasted_intervals = [
            {"type": "Warmup", "duration_sec": 600, "power_low_pct": 50, "power_high_pct": 70, "cadence": 88, "name": "Warmup"},
            {"type": "SteadyState", "duration_sec": 2400, "power_pct": 95, "cadence": 92, "name": "Threshold Block"},
            {"type": "Cooldown", "duration_sec": 600, "power_low_pct": 65, "power_high_pct": 45, "cadence": 85, "name": "Cooldown"},
        ]
        set_setting("athlete_ftp", 259, user_id=self.user_id)
        set_setting(
            "coach_forecast_plan",
            {
                self.today_iso: {
                    "date": self.today_iso,
                    "title": "60-Min Threshold Over-Under",
                    "duration_min": 60,
                    "focus_area": "Lactate Threshold",
                    "estimated_tss": 68,
                    "projected_recovery": 78,
                    "projected_zone": "green",
                    "ai_rationale": "Scheduled threshold progression.",
                    "intervals": forecasted_intervals,
                }
            },
            user_id=self.user_id,
        )

        # Seed a Yellow (46%) recovery metric so today's prescription adapts away from the forecast
        from app.database import get_db_connection
        conn = get_db_connection()
        c = conn.cursor()
        c.execute(
            "INSERT OR REPLACE INTO whoop_metrics (user_id, date, recovery_score, hrv_rmssd, sleep_performance, day_strain) VALUES (?, ?, ?, ?, ?, ?)",
            (self.user_id, self.today_iso, 46, 48.0, 74, 0.0),
        )
        conn.commit()
        conn.close()

        # 1. User tweaks prescribed ride to 75m and sends to Zwift
        res1 = generate_workout(WorkoutGenerateRequest(duration_min=75, selected_option_id="workout_primary"))
        prescribed_75 = res1["active_workout"]
        self.assertEqual(prescribed_75["duration_minutes"], 75)
        self.assertNotIn("Threshold Over-Under", prescribed_75["title"])
        prescribed_75["pushed_to_zwift"] = True
        prescribed_75["synced_to_zwift"] = True
        save_scheduled_workout(prescribed_75, self.today_iso, user_id=self.user_id)

        # Original forecast in coach_forecast_plan must remain untouched
        stored_fc = get_forecast_for_date(self.today_iso, user_id=self.user_id)
        self.assertEqual(stored_fc["title"], "60-Min Threshold Over-Under")
        self.assertEqual(stored_fc["duration_min"], 60)

        # 2. User selects Original Forecast and adjusts it to 75m
        res2 = generate_workout(WorkoutGenerateRequest(duration_min=75, selected_option_id="workout_alt_forecast"))
        active_orig_75 = res2["active_workout"]
        self.assertEqual(active_orig_75["id"], "workout_alt_forecast")
        self.assertEqual(active_orig_75["duration_minutes"], 75)
        self.assertIn("Threshold Over-Under", active_orig_75["title"])
        self.assertNotEqual(active_orig_75["title"], prescribed_75["title"])

        # Scheduled Zwift ride must still be the user's prescribed ride, not overwritten by Original Forecast
        sched = get_scheduled_workout_for_date(self.today_iso, user_id=self.user_id)
        self.assertEqual(sched["title"], prescribed_75["title"])
        self.assertEqual(sched["duration_minutes"], 75)


if __name__ == "__main__":
    unittest.main()
