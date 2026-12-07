import datetime
import unittest
from unittest.mock import patch, MagicMock

from app.database import (
    init_db,
    get_db_connection,
    set_setting,
    set_current_user_context,
    reset_current_user_context,
    get_athlete_date,
)
from app.services.forecast_service import (
    save_coach_forecast_plan,
    did_miss_prior_scheduled_workout,
)
from app.services.ai_coach import build_adaptive_workout_local
from app.services.preferences_service import (
    get_weekday_rest_quota_and_status,
    get_day_target_config,
)
from app.services.whoop_service import fetch_latest_whoop_metrics
from app.routers.workouts import (
    generate_workout,
    WorkoutGenerateRequest,
    USER_WORKOUT_CACHE,
    USER_WORKOUT_CACHE_DATE,
    USER_OPTIONS_CACHE,
)


class TestMissedWorkoutRestDayFix(unittest.TestCase):
    def setUp(self):
        init_db()
        self.user_id = "usr_missed_sun_test"
        conn = get_db_connection()
        c = conn.cursor()
        c.execute("""
            INSERT OR IGNORE INTO users (id, email, name, picture)
            VALUES (?, 'missed_sun@powersync.local', 'Missed Sunday Tester', '')
        """, (self.user_id,))
        conn.commit()
        conn.close()

        self.ctx_token = set_current_user_context(self.user_id)
        self._cleanup()
        set_setting("athlete_ftp", 250, user_id=self.user_id)
        set_setting("athlete_timezone", "America/New_York", user_id=self.user_id)
        set_setting("travel_recovery_week_active", False, user_id=self.user_id)
        # Mark Strava connected so empty strava_activities reflects real missed rides (not mock data)
        set_setting("strava_tokens", {"access_token": "tok_test"}, user_id=self.user_id)

    def tearDown(self):
        self._cleanup()
        reset_current_user_context(self.ctx_token)

    def _cleanup(self):
        conn = get_db_connection()
        c = conn.cursor()
        c.execute("DELETE FROM strava_activities WHERE user_id = ?", (self.user_id,))
        c.execute("DELETE FROM whoop_metrics WHERE user_id = ?", (self.user_id,))
        c.execute("DELETE FROM workouts WHERE user_id = ?", (self.user_id,))
        c.execute("DELETE FROM settings WHERE user_id = ?", (self.user_id,))
        conn.commit()
        conn.close()
        USER_WORKOUT_CACHE.pop(self.user_id, None)
        USER_WORKOUT_CACHE_DATE.pop(self.user_id, None)
        USER_OPTIONS_CACHE.pop(self.user_id, None)

    def test_monday_pivots_from_zero_min_rest_forecast_when_sunday_missed(self):
        """
        Regression: If coach_forecast_plan[Monday] had duration_min=0 (rest day),
        and the athlete missed Sunday's workout (0 TSS), POST /api/workouts/generate
        must NOT short-circuit to a Scheduled Rest Day; it must adapt into an active workout.
        """
        monday = datetime.date(2026, 12, 7)  # Monday
        sunday = monday - datetime.timedelta(days=1)  # Sunday Dec 6

        # Forecast had Sunday long ride + Monday rest day
        save_coach_forecast_plan(self.user_id, [
            {
                "date_iso": sunday.isoformat(),
                "title": "75-Min Zone 2 Endurance",
                "duration_min": 75,
                "estimated_tss": 60,
                "projected_recovery": 76,
                "projected_zone": "green",
                "is_default_rest": False,
                "is_directive_rest": False,
            },
            {
                "date_iso": monday.isoformat(),
                "title": "Rest & Recovery",
                "duration_min": 0,
                "estimated_tss": 0,
                "projected_recovery": 72,
                "projected_zone": "green",
                "focus_area": "Rest & Recovery",
                "is_default_rest": True,
                "is_directive_rest": False,
                "intervals": [],
            },
        ])

        # Athlete woke up Monday with 78% Green recovery, 0.0 strain today; NO Strava ride on Sunday
        conn = get_db_connection()
        c = conn.cursor()
        c.execute("""
            INSERT INTO whoop_metrics (user_id, date, recovery_score, hrv_rmssd, resting_heart_rate, sleep_performance, day_strain)
            VALUES (?, ?, 78, 65.0, 48, 88, 0.0)
        """, (self.user_id, monday.isoformat()))
        conn.commit()
        conn.close()

        with patch("app.routers.workouts.get_athlete_date", return_value=monday), \
             patch("app.services.ai_coach.get_athlete_date", return_value=monday), \
             patch("app.services.preferences_service.get_athlete_date", return_value=monday), \
             patch("app.services.strava_service.get_athlete_date", return_value=monday), \
             patch("app.services.strava_service.fetch_recent_strava_activities", return_value=[]):
            res = generate_workout(WorkoutGenerateRequest(target_date=monday.isoformat()))

        active = res["active_workout"]
        self.assertNotEqual(active["option_type"], "rest")
        self.assertGreaterEqual(active["duration_minutes"], 35)
        self.assertTrue(len(active.get("intervals", [])) > 0)
        self.assertIn("Forecast Adapted", active["ai_rationale"])
        self.assertIn("Sunday", active["ai_rationale"])

    def test_monday_pivots_from_active_recovery_or_rest_forecast_when_sunday_missed(self):
        """
        If coach_forecast_plan[Monday] was 'Active Recovery or Rest (35m)' assuming Sunday's
        long ride occurred, and Sunday was missed, Monday must adapt away from that rest/flush
        forecast even when morning recovery falls in the same Yellow zone.
        """
        monday = datetime.date(2026, 12, 7)
        save_coach_forecast_plan(self.user_id, [
            {
                "date_iso": monday.isoformat(),
                "title": "Active Recovery or Rest (35m)",
                "duration_min": 35,
                "estimated_tss": 18,
                "projected_recovery": 48,
                "projected_zone": "yellow",
                "focus_area": "Active Recovery",
                "intervals": [
                    {"type": "SteadyState", "duration_sec": 2100, "power_pct": 48, "cadence": 88, "name": "Zone 1 Active Flush"}
                ],
            }
        ])

        workout = build_adaptive_workout_local(
            recovery_score=58,  # Same Yellow zone as projected 48%
            hrv_rmssd=52.0,
            sleep_score=84,
            recent_volume_hours=3.0,
            recent_high_intensity=False,
            target_duration_min=45,
            ftp=250,
            yesterday_tss=0,
            yesterday_strain=5.2,
            target_date=monday,
        )

        self.assertNotEqual(workout["option_type"], "rest")
        self.assertNotIn("Active Recovery or Rest", workout["title"])
        self.assertEqual(workout["duration_minutes"], 45)
        self.assertIn("Forecast Adapted", workout["ai_rationale"])

    def test_confirmed_rest_forecast_still_honored_when_sunday_was_completed(self):
        """
        Regression guard: If the athlete actually completed Sunday's workout (yesterday_tss > 0),
        a valid forecasted rest day on Monday is still honored.
        """
        monday = datetime.date(2026, 12, 7)
        sunday = monday - datetime.timedelta(days=1)

        save_coach_forecast_plan(self.user_id, [
            {
                "date_iso": monday.isoformat(),
                "title": "Rest & Recovery",
                "duration_min": 0,
                "estimated_tss": 0,
                "projected_recovery": 62,
                "projected_zone": "yellow",
                "focus_area": "Rest & Recovery",
                "is_default_rest": True,
                "intervals": [],
            }
        ])

        # Athlete DID complete Sunday's ride
        conn = get_db_connection()
        c = conn.cursor()
        c.execute("""
            INSERT INTO strava_activities (user_id, id, name, sport_type, start_date, moving_time_sec, suffer_score, weighted_average_watts)
            VALUES (?, 'sun_ride_completed', 'Sunday Long Ride', 'Ride', ?, 5400, 95, 215)
        """, (self.user_id, f"{sunday.isoformat()}T14:00:00Z"))
        conn.commit()
        conn.close()

        workout = build_adaptive_workout_local(
            recovery_score=60,
            hrv_rmssd=48.0,
            sleep_score=80,
            recent_volume_hours=6.0,
            recent_high_intensity=True,
            target_duration_min=45,
            ftp=250,
            yesterday_tss=92,
            yesterday_strain=15.1,
            target_date=monday,
        )

        self.assertEqual(workout["option_type"], "rest")
        self.assertEqual(workout["duration_minutes"], 0)
        self.assertIn("Forecast Confirmed", workout["badge"])

    def test_stale_prior_day_whoop_strain_does_not_trigger_rest_day_today(self):
        """
        If whoop_metrics only has a prior day's row (e.g. Friday with 15.8 strain) and no row for
        today yet, generate_workout must treat today_strain as 0.0 and NOT prescribe
        'Daily Target Achieved — Rest & Recovery'.
        """
        monday = datetime.date(2026, 12, 7)
        friday = monday - datetime.timedelta(days=3)

        conn = get_db_connection()
        c = conn.cursor()
        c.execute("""
            INSERT INTO whoop_metrics (user_id, date, recovery_score, hrv_rmssd, resting_heart_rate, sleep_performance, day_strain)
            VALUES (?, ?, 74, 60.0, 50, 86, 15.8)
        """, (self.user_id, friday.isoformat()))
        conn.commit()
        conn.close()

        with patch("app.routers.workouts.get_athlete_date", return_value=monday), \
             patch("app.services.ai_coach.get_athlete_date", return_value=monday), \
             patch("app.services.preferences_service.get_athlete_date", return_value=monday), \
             patch("app.services.strava_service.get_athlete_date", return_value=monday), \
             patch("app.services.strava_service.fetch_recent_strava_activities", return_value=[]):
            res = generate_workout(WorkoutGenerateRequest(target_date=monday.isoformat()))

        active = res["active_workout"]
        self.assertNotIn("Daily Target Achieved", active["title"])
        self.assertNotEqual(active["option_type"], "rest")
        self.assertGreaterEqual(active["duration_minutes"], 35)

    def test_directive_rest_not_mandated_on_zero_day_streak_after_missed_sunday(self):
        """
        Even if a custom directive lists Monday as the sole weekday rest candidate,
        missing prior Sunday (0-day workout streak) must not force Monday into a directive rest day.
        """
        monday = datetime.date(2026, 12, 7)
        set_setting("coaching_preferences", {
            "directives": ["Saturday is a dedicated rest day; plus one of Mon as an additional rest day."]
        }, user_id=self.user_id)

        status = get_weekday_rest_quota_and_status(ref_date=monday)
        self.assertEqual(status["must_rest_days"], [])
        cfg = get_day_target_config(target_date=monday, ref_date=monday)
        self.assertFalse(cfg["is_directive_rest"])
        self.assertGreater(cfg["preferred_duration_min"], 0)

    def test_directive_rest_does_not_leak_across_iso_weeks(self):
        """
        A mandated rest day in Week N (e.g., Thursday after riding Mon+Tue) must not leak
        onto Week N+1's Thursday when evaluating future dates.
        """
        thu_week1 = datetime.date(2026, 12, 3)  # Thursday
        mon_week1 = datetime.date(2026, 11, 30)
        tue_week1 = datetime.date(2026, 12, 1)
        thu_week2 = datetime.date(2026, 12, 10)  # Next Thursday

        conn = get_db_connection()
        c = conn.cursor()
        for idx, d in enumerate([mon_week1, tue_week1]):
            c.execute("""
                INSERT INTO strava_activities (user_id, id, name, sport_type, start_date, moving_time_sec, suffer_score)
                VALUES (?, ?, 'Weekday Ride', 'VirtualRide', ?, 2700, 55)
            """, (self.user_id, f"wk1_ride_{idx}", f"{d.isoformat()}T14:00:00Z"))
        conn.commit()
        conn.close()

        # On Wednesday Dec 2 (evaluating Week 1), Thursday Dec 3 IS mandated rest,
        # but next week's Thursday Dec 10 must NOT inherit Week 1's must_rest_days.
        wed_week1 = datetime.date(2026, 12, 2)
        cfg_w1 = get_day_target_config(target_date=thu_week1, ref_date=wed_week1)
        cfg_w2 = get_day_target_config(target_date=thu_week2, ref_date=wed_week1)
        self.assertTrue(cfg_w1["is_directive_rest"])
        self.assertFalse(cfg_w2["is_directive_rest"])

    def test_completed_prior_whoop_cycle_not_attributed_to_today(self):
        """
        If WHOOP API's latest cycle record (idx=0) already has an 'end' timestamp from yesterday
        (today's new cycle hasn't started yet), its strain must NOT overwrite today's day_strain.
        """
        today = get_athlete_date(self.user_id)
        today_iso = today.isoformat()
        yesterday_iso = (today - datetime.timedelta(days=1)).isoformat()

        set_setting("whoop_tokens", {
            "access_token": "tok_whoop_test",
            "refresh_token": "ref_whoop_test",
        }, user_id=self.user_id)

        mock_rec = MagicMock(status_code=200)
        mock_rec.json.return_value = {
            "records": [{
                "cycle_id": 5001,
                "sleep_id": 6001,
                "created_at": f"{yesterday_iso}T12:00:00.000Z",
                "score": {"recovery_score": 76, "resting_heart_rate": 50, "hrv_rmssd_milli": 62.0},
            }]
        }
        mock_sleep = MagicMock(status_code=200)
        mock_sleep.json.return_value = {"records": []}
        mock_cycle = MagicMock(status_code=200)
        mock_cycle.json.return_value = {
            "records": [{
                "id": 5001,
                "start": f"{yesterday_iso}T07:00:00.000Z",
                "end": f"{today_iso}T04:00:00.000Z",  # Completed prior cycle!
                "score": {"strain": 16.4},
            }]
        }

        def fake_get(url, headers=None, timeout=10):
            if "/recovery" in url:
                return mock_rec
            if "/activity/sleep" in url:
                return mock_sleep
            if "/cycle" in url:
                return mock_cycle
            return MagicMock(status_code=404)

        with patch("requests.get", side_effect=fake_get):
            fetch_latest_whoop_metrics(user_id=self.user_id)

        conn = get_db_connection()
        c = conn.cursor()
        c.execute("SELECT day_strain FROM whoop_metrics WHERE user_id = ? AND date = ?", (self.user_id, today_iso))
        row_today = c.fetchone()
        c.execute("SELECT day_strain FROM whoop_metrics WHERE user_id = ? AND date = ?", (self.user_id, yesterday_iso))
        row_yest = c.fetchone()
        conn.close()

        self.assertIsNotNone(row_yest)
        self.assertAlmostEqual(float(row_yest["day_strain"]), 16.4, places=1)
        # Today's row must NOT inherit yesterday's 16.4 strain
        self.assertTrue(row_today is None or row_today["day_strain"] is None or float(row_today["day_strain"]) == 0.0)

    def test_directive_parser_supports_one_rest_day_out_of_mon_tue_wed_thu(self):
        """Directive phrasing 'one rest day out of Monday, Tuesday, Wednesday, Thursday' parses all 4 days."""
        monday = datetime.date(2026, 12, 7)
        set_setting("coaching_preferences", {
            "directives": ["Have one rest day out of Monday, Tuesday, Wednesday, Thursday."]
        }, user_id=self.user_id)
        status = get_weekday_rest_quota_and_status(ref_date=monday)
        self.assertEqual(status["candidate_days"], ["monday", "tuesday", "wednesday", "thursday"])

    def test_monday_3day_outlook_schedules_directive_rest_day_within_tue_wed_thu(self):
        """
        On Monday (when athlete missed Sunday and is training Monday), the 3-day outlook
        (Tue, Wed, Thu) MUST schedule 1 directive rest day per the Mon/Tue/Wed/Thu directive
        rather than scheduling workouts on all 4 days Mon-Thu.
        """
        from app.services.review_coach import build_preference_aligned_outlook_days
        monday = datetime.date(2026, 12, 7)
        set_setting("coaching_preferences", {
            "directives": ["Have one rest day out of Monday, Tuesday, Wednesday, Thursday."]
        }, user_id=self.user_id)

        outlook = build_preference_aligned_outlook_days(
            today=monday,
            today_recovery=76,
            today_strain=4.0,
            workout_strain=0.0,
            is_today=False,
            is_yesterday=False,
            has_trained_today=False,
            session_summary={},
            ftp=250,
            program={"phase": "Build Phase"},
        )
        self.assertEqual(len(outlook), 3)
        tue, wed, thu = outlook[0], outlook[1], outlook[2]
        rest_days = [d for d in outlook if d.get("is_directive_rest") or d.get("duration_min") == 0]
        self.assertEqual(len(rest_days), 1, f"Expected exactly 1 directive rest day in Tue-Thu outlook, got {outlook}")
        # Default placement preserves Wed 60m ride and places supercompensation rest on Thu before Fri
        self.assertTrue(thu.get("is_directive_rest"))
        self.assertEqual(thu["duration_min"], 0)
        self.assertGreaterEqual(tue["duration_min"], 35)
        self.assertGreaterEqual(wed["duration_min"], 60)

    def test_tuesday_3day_outlook_honors_rest_only_when_monday_was_worked_out(self):
        """
        On Tuesday:
        - If Monday had a workout, Thu must be scheduled as the directive rest day.
        - If Monday was already a rest day, Thu must NOT be forced into a second rest day.
        """
        from app.services.review_coach import build_preference_aligned_outlook_days
        monday = datetime.date(2026, 12, 7)
        tuesday = datetime.date(2026, 12, 8)
        set_setting("coaching_preferences", {
            "directives": ["Have one rest day out of Monday, Tuesday, Wednesday, Thursday."]
        }, user_id=self.user_id)

        # Case 1: Rested Monday (no Strava ride Monday) -> quota already satisfied!
        outlook_after_rest = build_preference_aligned_outlook_days(
            today=tuesday,
            today_recovery=80,
            today_strain=4.0,
            workout_strain=0.0,
            is_today=False,
            is_yesterday=False,
            has_trained_today=False,
            session_summary={},
            ftp=250,
            program={"phase": "Build Phase"},
        )
        thu_after_rest = outlook_after_rest[1]  # Day +2 = Thursday
        self.assertFalse(thu_after_rest.get("is_directive_rest"))
        self.assertGreaterEqual(thu_after_rest["duration_min"], 35)

        # Case 2: Completed workout on Monday -> Thu becomes directive rest day!
        conn = get_db_connection()
        c = conn.cursor()
        c.execute("""
            INSERT INTO strava_activities (user_id, id, name, sport_type, start_date, moving_time_sec, suffer_score)
            VALUES (?, 'mon_ride_done', 'Monday Sweet Spot', 'VirtualRide', ?, 2700, 58)
        """, (self.user_id, f"{monday.isoformat()}T14:00:00Z"))
        conn.commit()
        conn.close()

        outlook_after_ride = build_preference_aligned_outlook_days(
            today=tuesday,
            today_recovery=74,
            today_strain=4.0,
            workout_strain=0.0,
            is_today=False,
            is_yesterday=True,
            has_trained_today=False,
            session_summary={},
            ftp=250,
            program={"phase": "Build Phase"},
        )
        thu_after_ride = outlook_after_ride[1]
        self.assertTrue(thu_after_ride.get("is_directive_rest"))
        self.assertEqual(thu_after_ride["duration_min"], 0)

    def test_monday_outlook_shifts_directive_rest_to_tuesday_if_thursday_has_planned_ride(self):
        """
        If the athlete explicitly scheduled a workout on Thursday in Coach Chat,
        the Monday 3-day outlook places the Mon-Thu directive rest day on Tuesday instead.
        """
        from app.services.review_coach import build_preference_aligned_outlook_days
        from app.services.forecast_service import save_athlete_planned_session
        monday = datetime.date(2026, 12, 7)
        thursday_iso = datetime.date(2026, 12, 10).isoformat()
        set_setting("coaching_preferences", {
            "directives": ["Have one rest day out of Monday, Tuesday, Wednesday, Thursday."]
        }, user_id=self.user_id)

        save_athlete_planned_session(thursday_iso, {
            "title": "45-Min Threshold Intervals",
            "duration_min": 45,
            "estimated_tss": 55,
            "is_rest": False,
        }, user_id=self.user_id)

        outlook = build_preference_aligned_outlook_days(
            today=monday,
            today_recovery=78,
            today_strain=4.0,
            workout_strain=0.0,
            is_today=False,
            is_yesterday=False,
            has_trained_today=False,
            session_summary={},
            ftp=250,
            program={"phase": "Build Phase"},
        )
        tue, thu = outlook[0], outlook[2]
        self.assertTrue(tue.get("is_directive_rest"))
        self.assertEqual(tue["duration_min"], 0)
        self.assertFalse(thu.get("is_directive_rest"))
        self.assertEqual(thu["duration_min"], 45)

    def test_stale_thursday_directive_rest_forecast_pivots_when_tuesday_rest_was_taken(self):
        """
        If Monday's forecast saved Thursday as is_directive_rest=True, and the athlete ended up
        taking Tuesday off and riding Wednesday, Thursday morning must pivot away from the stale
        directive-rest forecast into a normal active workout.
        """
        monday = datetime.date(2026, 12, 7)
        wednesday = datetime.date(2026, 12, 9)
        thursday = datetime.date(2026, 12, 10)
        set_setting("coaching_preferences", {
            "directives": ["Have one rest day out of Monday, Tuesday, Wednesday, Thursday."]
        }, user_id=self.user_id)

        # Monday and Wednesday had rides; Tuesday was rested!
        conn = get_db_connection()
        c = conn.cursor()
        c.execute("""
            INSERT INTO strava_activities (user_id, id, name, sport_type, start_date, moving_time_sec, suffer_score)
            VALUES (?, 'mon_r', 'Mon Ride', 'VirtualRide', ?, 2700, 55),
                   (?, 'wed_r', 'Wed Ride', 'VirtualRide', ?, 3600, 72)
        """, (self.user_id, f"{monday.isoformat()}T14:00:00Z", self.user_id, f"{wednesday.isoformat()}T14:00:00Z"))
        conn.commit()
        conn.close()

        # Stale Thursday forecast saved back on Monday
        save_coach_forecast_plan(self.user_id, [{
            "date_iso": thursday.isoformat(),
            "title": "Rest Day or Easy Spin",
            "duration_min": 0,
            "estimated_tss": 0,
            "projected_recovery": 78,
            "projected_zone": "green",
            "focus_area": "Rest & Recovery",
            "is_directive_rest": True,
            "intervals": [],
        }])

        workout = build_adaptive_workout_local(
            recovery_score=76,
            hrv_rmssd=62.0,
            sleep_score=86,
            recent_volume_hours=4.0,
            recent_high_intensity=False,
            target_duration_min=45,
            ftp=250,
            yesterday_tss=70,
            yesterday_strain=12.0,
            target_date=thursday,
        )
        self.assertNotEqual(workout["option_type"], "rest")
        self.assertEqual(workout["duration_minutes"], 45)
        self.assertIn("weekly rest-day directive was already satisfied", workout["ai_rationale"])


if __name__ == "__main__":
    unittest.main()

