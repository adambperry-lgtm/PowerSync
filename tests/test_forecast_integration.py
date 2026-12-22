import unittest
import datetime
from app.database import init_db, set_setting, get_setting, set_current_user_context
from app.services.forecast_service import (
    save_coach_forecast_plan,
    get_forecast_for_date,
    is_forecast_valid_for_recovery
)
from app.services.review_coach import build_preference_aligned_outlook_days
from app.services.ai_coach import build_adaptive_workout_local

class TestForecastIntegration(unittest.TestCase):
    def setUp(self):
        init_db()
        self.user_a = "user_forecast_test_a"
        self.user_b = "user_forecast_test_b"
        set_current_user_context(self.user_a)
        self._cleanup()

    def tearDown(self):
        self._cleanup()

    def _cleanup(self):
        from app.database import get_db_connection
        conn = get_db_connection()
        c = conn.cursor()
        test_users = (self.user_a, self.user_b)
        c.execute("DELETE FROM strava_activities WHERE user_id IN (?, ?)", test_users)
        c.execute("DELETE FROM whoop_metrics WHERE user_id IN (?, ?)", test_users)
        c.execute("DELETE FROM workouts WHERE user_id IN (?, ?)", test_users)
        c.execute("DELETE FROM settings WHERE user_id IN (?, ?)", test_users)
        conn.commit()
        conn.close()

    def test_forecast_persisted_and_retrieved(self):
        """Verify that build_preference_aligned_outlook_days persists forecast with intervals."""
        today = datetime.date(2026, 10, 20)  # Tuesday
        outlook = build_preference_aligned_outlook_days(
            today=today,
            today_recovery=75,
            today_strain=10.0,
            workout_strain=10.0,
            is_today=True,
            is_yesterday=False,
            has_trained_today=False,
            session_summary={},
            ftp=250,
            program={"phase": "Build Phase"}
        )
        self.assertEqual(len(outlook), 3)
        
        # Verify Day +1 (Wednesday, Oct 21)
        wed_iso = (today + datetime.timedelta(days=1)).isoformat()
        saved = get_forecast_for_date(wed_iso, user_id=self.user_a)
        self.assertIsNotNone(saved)
        self.assertEqual(saved["date"], wed_iso)
        self.assertEqual(saved["duration_min"], 60)  # Wednesday 60m preference
        self.assertTrue(len(saved["intervals"]) > 0)
        self.assertEqual(saved["title"], outlook[0]["title"])

    def test_forecast_confirmed_when_assumptions_valid(self):
        """When actual morning recovery matches forecast assumptions, workout selector returns the exact forecast."""
        today = datetime.date(2026, 10, 20)
        outlook = build_preference_aligned_outlook_days(
            today=today,
            today_recovery=75,
            today_strain=10.0,
            workout_strain=10.0,
            is_today=True,
            is_yesterday=False,
            has_trained_today=False,
            session_summary={},
            ftp=250,
            program={"phase": "Build Phase"}
        )
        wed_iso = (today + datetime.timedelta(days=1)).isoformat()
        saved_forecast = get_forecast_for_date(wed_iso, user_id=self.user_a)
        self.assertIsNotNone(saved_forecast)

        # On Wednesday morning, athlete wakes up with 78% recovery (Green, matches projected ~87%)
        wed_date = today + datetime.timedelta(days=1)
        workout = build_adaptive_workout_local(
            recovery_score=78,
            hrv_rmssd=65.0,
            sleep_score=85,
            recent_volume_hours=5.0,
            recent_high_intensity=False,
            ftp=250,
            target_date=wed_date
        )

        self.assertEqual(workout["title"], saved_forecast["title"])
        self.assertEqual(workout["duration_minutes"], saved_forecast["duration_min"])
        self.assertIn("Forecast Confirmed", workout["badge"])
        self.assertIn("Forecast Confirmed", workout["ai_rationale"])
        self.assertEqual(len(workout["intervals"]), len(saved_forecast["intervals"]))

    def test_forecast_adapts_when_recovery_diverges(self):
        """When actual recovery drops into Red (25%), workout selector adapts away from forecast."""
        today = datetime.date(2026, 10, 20)
        build_preference_aligned_outlook_days(
            today=today,
            today_recovery=75,
            today_strain=10.0,
            workout_strain=10.0,
            is_today=True,
            is_yesterday=False,
            has_trained_today=False,
            session_summary={},
            ftp=250,
            program={"phase": "Build Phase"}
        )
        wed_date = today + datetime.timedelta(days=1)

        # Athlete wakes up in the RED at 25% (diverges from projected Green)
        workout = build_adaptive_workout_local(
            recovery_score=25,
            hrv_rmssd=28.0,
            sleep_score=45,
            recent_volume_hours=5.0,
            recent_high_intensity=False,
            ftp=250,
            target_date=wed_date
        )

        self.assertIn("Adapted from Forecast", workout["badge"])
        self.assertIn("Forecast Adapted", workout["ai_rationale"])
        self.assertEqual(workout["focus_area"], "Active Recovery")
        # Must be capped in Zone 1 active recovery
        for interval in workout["intervals"]:
            if "power_pct" in interval:
                self.assertLessEqual(interval["power_pct"], 55)

    def test_user_note_override_takes_precedence(self):
        """Explicit athlete note on the day overrides the confirmed forecast."""
        today = datetime.date(2026, 10, 20)
        build_preference_aligned_outlook_days(
            today=today,
            today_recovery=75,
            today_strain=10.0,
            workout_strain=10.0,
            is_today=True,
            is_yesterday=False,
            has_trained_today=False,
            session_summary={},
            ftp=250,
            program={"phase": "Build Phase"}
        )
        wed_date = today + datetime.timedelta(days=1)

        # Athlete explicitly requests VO2 microbursts despite forecast
        workout = build_adaptive_workout_local(
            recovery_score=78,
            hrv_rmssd=65.0,
            sleep_score=85,
            recent_volume_hours=5.0,
            recent_high_intensity=False,
            ftp=250,
            user_note="Want high-cadence 30/30 microbursts",
            target_date=wed_date
        )

        self.assertIn("Microbursts", workout["title"])
        self.assertIn("Adapted to Your Note", workout["badge"])

    def test_generate_workout_endpoint_confirms_forecast(self):
        """Workout /generate endpoint automatically retrieves and confirms forecast for target_date."""
        from app.routers.workouts import generate_workout, WorkoutGenerateRequest
        today = datetime.date(2026, 10, 20)
        build_preference_aligned_outlook_days(
            today=today,
            today_recovery=75,
            today_strain=10.0,
            workout_strain=10.0,
            is_today=True,
            is_yesterday=False,
            has_trained_today=False,
            session_summary={},
            ftp=250,
            program={"phase": "Build Phase"}
        )
        wed_iso = (today + datetime.timedelta(days=1)).isoformat()
        saved_forecast = get_forecast_for_date(wed_iso, user_id=self.user_a)
        self.assertIsNotNone(saved_forecast)

        res = generate_workout(WorkoutGenerateRequest(target_date=wed_iso))
        primary = res.get("active_workout", {})
        self.assertEqual(primary.get("title"), saved_forecast["title"])
        self.assertEqual(primary.get("duration_minutes"), saved_forecast["duration_min"])
        self.assertIn("Forecast Confirmed", primary.get("badge", ""))

    def test_forecast_diversity_across_wednesday_and_friday(self):
        """Forecast produces distinct, diverse archetypes for Wednesday and Friday."""
        today = datetime.date(2026, 10, 20)  # Tuesday
        outlook = build_preference_aligned_outlook_days(
            today=today,
            today_recovery=75,
            today_strain=10.0,
            workout_strain=10.0,
            is_today=True,
            is_yesterday=False,
            has_trained_today=False,
            session_summary={},
            ftp=250,
            program={"phase": "Build Phase"}
        )
        wed_title = outlook[0]["title"]
        fri_title = outlook[2]["title"]
        self.assertNotEqual(wed_title, fri_title, f"Wednesday ({wed_title}) and Friday ({fri_title}) should not be identical")

    def test_completed_workout_today_not_overwritten_by_scheduled_target(self):
        """When an athlete completes a workout today, Today's Training marks target achieved and is not overwritten by scheduled target."""
        from app.routers.workouts import generate_workout, WorkoutGenerateRequest
        from app.database import save_scheduled_workout, get_db_connection

        today_iso = datetime.date.today().isoformat()
        # 1. Workout was previously scheduled
        save_scheduled_workout({
            "title": "45-Min Sweet Spot Over-Unders",
            "duration_minutes": 45,
            "estimated_tss": 48,
            "intervals": []
        }, today_iso, user_id=self.user_a)

        # 2. Athlete completed the ride on Strava today
        conn = get_db_connection()
        c = conn.cursor()
        c.execute("""
            INSERT OR REPLACE INTO strava_activities (user_id, id, name, sport_type, start_date, moving_time_sec, suffer_score, weighted_average_watts)
            VALUES (?, 'test_act_done_today', 'Zwift - Intervals icu: PowerSync: 45-Min Sweet Spot Over-Unders', 'Ride', ?, 2750, 48, 222)
        """, (self.user_a, f"{today_iso}T10:10:00Z"))
        conn.commit()
        conn.close()

        # 3. Requesting today's workout
        res = generate_workout(WorkoutGenerateRequest())
        active = res.get("active_workout", {})
        self.assertIn("Daily Target Achieved", active.get("title", ""))
        self.assertEqual(active.get("option_type"), "recovery")
        self.assertIn("Strain Met", active.get("badge", ""))

    def test_multi_user_forecast_isolation(self):
        """User A's forecast plan is strictly isolated from User B's."""
        set_current_user_context(self.user_a)
        save_coach_forecast_plan(self.user_a, [{
            "date_iso": "2026-10-21",
            "title": "User A 60m Over-Unders",
            "duration_min": 60,
            "projected_recovery": 80,
            "intervals": []
        }])

        set_current_user_context(self.user_b)
        plan_b = get_forecast_for_date("2026-10-21", user_id=self.user_b)
        self.assertIsNone(plan_b)

        plan_a = get_forecast_for_date("2026-10-21", user_id=self.user_a)
        self.assertIsNotNone(plan_a)
        self.assertEqual(plan_a["title"], "User A 60m Over-Unders")

    def test_corrupted_rest_rationale_on_active_forecast_is_sanitized_and_self_healed(self):
        """
        If coach_forecast_plan has an active workout (e.g. 45-Min Sweet Spot Sustained Blocks)
        paired with a stale rest-day ai_rationale, build_adaptive_workout_local must sanitize
        the Ride Briefing and focus_area using the catalog archetype rationale and self-heal storage.
        """
        from app.database import get_athlete_date
        set_current_user_context(self.user_a)
        today_dt = get_athlete_date()
        today_iso = today_dt.isoformat()

        save_coach_forecast_plan(self.user_a, [{
            "date_iso": today_iso,
            "title": "45-Min Sweet Spot Sustained Blocks",
            "duration_min": 45,
            "estimated_tss": 35,
            "projected_recovery": 78,
            "projected_zone": "green",
            "focus": "Rest & Recovery",
            "intervals": [
                {"name": "Warmup", "duration_sec": 420, "power_low_pct": 50, "power_high_pct": 75, "type": "warmup"},
                {"name": "Sweet Spot 1", "duration_sec": 900, "power_pct": 88, "type": "steady"},
                {"name": "Recovery", "duration_sec": 180, "power_pct": 55, "type": "recovery"},
                {"name": "Sweet Spot 2", "duration_sec": 900, "power_pct": 92, "type": "steady"},
                {"name": "Cooldown", "duration_sec": 300, "power_low_pct": 65, "power_high_pct": 45, "type": "cooldown"},
            ],
            "ai_rationale": (
                "Expected Recovery: ~78% (Supercompensation). Per your forward directive, Tuesday is recommended "
                "as a full rest day or gentle active recovery spin (<55% FTP, <142W, ~15 Low XSS) to satisfy "
                "your weekly rest-day directive and support cellular supercompensation for the rest of the week."
            ),
            "is_directive_rest": False,
            "is_default_rest": False,
        }])

        workout = build_adaptive_workout_local(
            recovery_score=84,
            hrv_rmssd=70.0,
            sleep_score=88,
            recent_volume_hours=3.0,
            recent_high_intensity=False,
            target_duration_min=45,
            ftp=259,
            yesterday_tss=45,
            target_date=today_dt,
        )
        self.assertEqual(workout["title"], "45-Min Sweet Spot Sustained Blocks")
        self.assertEqual(workout["focus_area"], "Sweet Spot Aerobic Density")
        rationale_low = workout["ai_rationale"].lower()
        self.assertNotIn("full rest day", rationale_low)
        self.assertNotIn("weekly rest-day directive", rationale_low)
        self.assertNotIn("gentle active recovery spin", rationale_low)
        self.assertNotIn("expected recovery:", rationale_low)
        self.assertIn("sustained aerobic density at 89–91% ftp", rationale_low)

        healed = get_forecast_for_date(today_iso, user_id=self.user_a)
        self.assertEqual(healed["focus_area"], "Sweet Spot Aerobic Density")
        self.assertNotIn("full rest day", healed["ai_rationale"].lower())
        self.assertNotIn("forecast confirmed:", healed["ai_rationale"].lower())

    def test_explicit_duration_override_of_rest_forecast_preserves_original_rest_forecast(self):
        """
        Overriding a rest-day forecast with an explicit duration (45m) must NOT overwrite
        coach_forecast_plan to falsely claim the active ride was 'Forecast Confirmed', and
        must keep 'Original Forecast (Rest)' available as an alternative option.
        """
        from app.database import get_athlete_date
        from app.routers.workouts import generate_workout, WorkoutGenerateRequest

        set_current_user_context(self.user_a)
        today_dt = get_athlete_date()
        today_iso = today_dt.isoformat()

        save_coach_forecast_plan(self.user_a, [{
            "date_iso": today_iso,
            "title": "Rest Day or Easy Spin",
            "duration_min": 0,
            "estimated_tss": 0,
            "projected_recovery": 78,
            "projected_zone": "green",
            "focus": "Rest & Recovery",
            "intervals": [],
            "ai_rationale": (
                "Expected Recovery: ~78% (Supercompensation). Per your forward directive, Tuesday is recommended "
                "as a full rest day or gentle active recovery spin (<55% FTP, <142W, ~15 Low XSS)."
            ),
            "is_directive_rest": True,
            "is_default_rest": False,
        }])

        res = generate_workout(WorkoutGenerateRequest(duration_min=45))
        active = res["active_workout"]
        self.assertEqual(active["duration_minutes"], 45)
        self.assertNotIn("full rest day", active["ai_rationale"].lower())
        self.assertNotIn("Forecast Confirmed", active.get("badge", ""))

        alt_ids = [o["id"] for o in res.get("options", [])]
        self.assertIn("workout_alt_forecast", alt_ids)

        stored = get_forecast_for_date(today_iso, user_id=self.user_a)
        self.assertEqual(stored["duration_min"], 0)
        self.assertEqual(stored["title"], "Rest Day or Easy Spin")
        self.assertTrue(stored["is_directive_rest"])

    def test_confirmed_active_forecast_duration_changes_never_duplicate_prefixes(self):
        """
        Adjusting duration on a confirmed active forecast multiple times (60m -> 45m -> 60m)
        and reloading must never nest or repeat 'Forecast Confirmed:' or 'Expected Recovery:'.
        """
        from app.database import get_athlete_date, get_db_connection
        from app.routers.workouts import generate_workout, WorkoutGenerateRequest

        set_current_user_context(self.user_a)
        today_dt = get_athlete_date()
        today_iso = today_dt.isoformat()

        conn = get_db_connection()
        c = conn.cursor()
        c.execute(
            "INSERT OR REPLACE INTO whoop_metrics (user_id, date, recovery_score, hrv_rmssd, sleep_performance, day_strain) VALUES (?, ?, ?, ?, ?, ?)",
            (self.user_a, today_iso, 82, 68.0, 88, 0.0),
        )
        conn.commit()
        conn.close()

        save_coach_forecast_plan(self.user_a, [{
            "date_iso": today_iso,
            "title": "60-Min Sweet Spot Sustained Blocks",
            "duration_min": 60,
            "estimated_tss": 47,
            "projected_recovery": 78,
            "projected_zone": "green",
            "focus": "Sweet Spot Aerobic Density",
            "intervals": [
                {"name": "Warmup", "duration_sec": 480, "power_low_pct": 45, "power_high_pct": 75, "type": "Warmup"},
                {"name": "Sweet Spot 1", "duration_sec": 1200, "power_pct": 89, "type": "SteadyState"},
                {"name": "Recovery", "duration_sec": 180, "power_pct": 55, "type": "SteadyState"},
                {"name": "Sweet Spot 2", "duration_sec": 1440, "power_pct": 91, "type": "SteadyState"},
                {"name": "Cooldown", "duration_sec": 300, "power_low_pct": 65, "power_high_pct": 40, "type": "Cooldown"},
            ],
            "ai_rationale": (
                "Expected Recovery: ~78% (Green). Focuses on sustained aerobic density at 89–91% FTP "
                "to expand mitochondrial density and glycogen efficiency."
            ),
            "is_directive_rest": False,
            "is_default_rest": False,
        }])

        res1 = generate_workout(WorkoutGenerateRequest(duration_min=45))
        res2 = generate_workout(WorkoutGenerateRequest(duration_min=60))
        res3 = generate_workout(WorkoutGenerateRequest())
        rat = res3["active_workout"]["ai_rationale"]

        self.assertEqual(rat.count("Forecast Confirmed:"), 1, f"Unexpected duplicate prefix in: {rat}")
        self.assertEqual(rat.count("Executing the planned session from your forward forecast:"), 1, f"Unexpected duplicate clause in: {rat}")
        self.assertNotIn("Expected Recovery:", rat)

        stored = get_forecast_for_date(today_iso, user_id=self.user_a)
        self.assertNotIn("Forecast Confirmed:", stored["ai_rationale"])
        self.assertNotIn("Expected Recovery:", stored["ai_rationale"])

    def test_corrupted_scheduled_workout_briefing_is_sanitized(self):
        """
        If an active workout with a stale rest-day rationale was already saved to scheduled workouts,
        generate_workout() and get_current_workout() sanitize and persist the clean rationale.
        """
        from app.database import get_athlete_date, save_scheduled_workout, get_scheduled_workout_for_date
        from app.routers.workouts import generate_workout, WorkoutGenerateRequest

        set_current_user_context(self.user_a)
        today_iso = get_athlete_date().isoformat()
        save_scheduled_workout({
            "id": "workout_primary",
            "title": "45-Min Sweet Spot Sustained Blocks",
            "focus_area": "Rest & Recovery",
            "duration_minutes": 45,
            "estimated_tss": 35,
            "ai_rationale": (
                "Forecast Confirmed: Projected recovery was ~78%, and actual Whoop recovery is 84% (Both in GREEN zone). "
                "Executing the planned session from your forward forecast: Expected Recovery: ~78% (Supercompensation). "
                "Per your forward directive, Tuesday is recommended as a full rest day or gentle active recovery spin (<55% FTP)."
            ),
            "intervals": [
                {"name": "Warmup", "duration_sec": 360, "power_low_pct": 45, "power_high_pct": 75, "type": "Warmup"},
                {"name": "Sweet Spot 1", "duration_sec": 960, "power_pct": 89, "type": "SteadyState"},
                {"name": "Valley", "duration_sec": 180, "power_pct": 55, "type": "SteadyState"},
                {"name": "Sweet Spot 2", "duration_sec": 960, "power_pct": 91, "type": "SteadyState"},
                {"name": "Cooldown", "duration_sec": 240, "power_low_pct": 65, "power_high_pct": 40, "type": "Cooldown"},
            ],
        }, today_iso, user_id=self.user_a)

        res = generate_workout(WorkoutGenerateRequest())
        active = res["active_workout"]
        self.assertEqual(active["focus_area"], "Sweet Spot Aerobic Density")
        self.assertNotIn("full rest day", active["ai_rationale"].lower())
        self.assertNotIn("expected recovery:", active["ai_rationale"].lower())
        self.assertIn("sustained aerobic density at 89–91% ftp", active["ai_rationale"].lower())

        reloaded = get_scheduled_workout_for_date(today_iso, user_id=self.user_a)
        self.assertNotIn("full rest day", reloaded["ai_rationale"].lower())

if __name__ == "__main__":
    unittest.main()

