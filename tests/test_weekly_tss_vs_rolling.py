import datetime
import json
import unittest
from unittest.mock import MagicMock, patch

from app.database import (
    get_db_connection,
    init_db,
    reset_current_user_context,
    set_current_user_context,
    set_setting,
)
from app.services.debrief_analytics import analyze_long_term_goal_progress
from app.services.program_service import get_current_program
from app.services.review_coach import (
    build_daily_review_and_outlook_local,
    call_gemini_coach_review,
)
from app.services.strava_service import (
    calculate_activity_tss,
    get_current_week_load_stats,
    get_strava_trailing_stats,
)


class TestWeeklyTssVsRolling(unittest.TestCase):
    def setUp(self):
        init_db()
        self.user_a = "test_wk_vs_roll_a"
        self.user_b = "test_wk_vs_roll_b"
        self._cleanup(self.user_a)
        self._cleanup(self.user_b)
        self.token = set_current_user_context(self.user_a)
        for uid in (self.user_a, self.user_b):
            set_setting("athlete_ftp", 250, user_id=uid)
            set_setting("athlete_timezone", "America/New_York", user_id=uid)
            set_setting("program_weekly_tss_target", 400, user_id=uid)
            set_setting("program_weekly_xss_target", 400, user_id=uid)

    def tearDown(self):
        reset_current_user_context(self.token)
        self._cleanup(self.user_a)
        self._cleanup(self.user_b)

    def _cleanup(self, uid: str):
        conn = get_db_connection()
        c = conn.cursor()
        for table in (
            "strava_activities",
            "strava_activity_streams",
            "strava_activity_mmp_peaks",
            "whoop_metrics",
            "workouts",
            "settings",
            "target_plans",
        ):
            c.execute(f"DELETE FROM {table} WHERE user_id = ?", (uid,))
        conn.commit()
        conn.close()

    def _insert_ride(self, uid: str, act_id: str, date_iso: str, sec: int, np_w: float, suffer: int = 50):
        conn = get_db_connection()
        c = conn.cursor()
        c.execute(
            """
            INSERT INTO strava_activities (
                user_id, id, name, sport_type, start_date, moving_time_sec,
                distance_meters, total_elevation_gain, average_watts,
                weighted_average_watts, average_heartrate, max_heartrate,
                suffer_score, kilojoules, raw_json
            ) VALUES (?, ?, ?, 'Ride', ?, ?, 30000, 200, ?, ?, 145, 168, ?, 650, ?)
            """,
            (
                uid,
                act_id,
                f"Ride {date_iso}",
                f"{date_iso}T08:00:00",
                sec,
                np_w - 5,
                np_w,
                suffer,
                json.dumps({"id": act_id, "start_date_local": f"{date_iso}T08:00:00"}),
            ),
        )
        conn.commit()
        conn.close()

    def test_current_week_load_excludes_prior_week_rolling_rides_and_includes_today(self):
        # Tuesday Dec 1, 2026 -> current ISO calendar week is Mon Nov 30 .. Sun Dec 6
        ref_tuesday = datetime.date(2026, 12, 1)

        # Prior week rides (within rolling 7d of Dec 1, but BEFORE Mon Nov 30)
        self._insert_ride(self.user_a, "prior_thu", "2026-11-26", 3600, 220.0)  # 77 TSS
        self._insert_ride(self.user_a, "prior_fri", "2026-11-27", 4500, 210.0)  # 88 TSS
        self._insert_ride(self.user_a, "prior_sun", "2026-11-29", 3600, 205.0)  # 67 TSS

        # Current week ride (TODAY, Tue Dec 1)
        self._insert_ride(self.user_a, "cur_tue", "2026-12-01", 2400, 200.0)  # 43 TSS

        cur_wk = get_current_week_load_stats(ftp=250, user_id=self.user_a, today=ref_tuesday)
        expected_tue_tss = calculate_activity_tss(
            {"sport_type": "Ride", "moving_time_sec": 2400, "weighted_average_watts": 200.0}, ftp=250
        )
        self.assertEqual(expected_tue_tss, 43)
        self.assertEqual(cur_wk["week_start"], "2026-11-30")
        self.assertEqual(cur_wk["week_end"], "2026-12-06")
        self.assertEqual(cur_wk["ride_count"], 1)
        self.assertEqual(cur_wk["total_tss"], 43)
        self.assertGreater(cur_wk["total_xss"], 0)
        self.assertLess(cur_wk["total_xss"], 100)

        # Rolling 7-day trailing stats include prior week's Thu/Fri/Sun = 77 + 88 + 67 = 232 TSS
        with patch("app.services.strava_service.get_athlete_date", return_value=ref_tuesday):
            set_setting("strava_tokens", {"access_token": "tok"}, user_id=self.user_a)
            rolling = get_strava_trailing_stats(days=7, user_id=self.user_a)
        self.assertEqual(rolling["total_tss"], 77 + 88 + 67)

    def test_program_zero_weekly_xss_not_overwritten_by_rolling_strain_systems(self):
        # Monday morning: 0 rides in current week, 240 XSS in rolling 7-day strain_systems
        prog = get_current_program(
            strava_weekly_tss=0,
            strava_weekly_xss=0,
            strain_systems={"total_xss": 240.0, "trailing_7d": {"total_xss": 240.0}},
            user_id=self.user_a,
            rolling_7d_tss=233,
            rolling_7d_xss=240,
        )
        self.assertEqual(prog["weekly_tss_actual"], 0)
        self.assertEqual(prog["weekly_xss_actual"], 0)
        self.assertEqual(prog["weekly_compliance_pct"], 0)
        self.assertEqual(prog["weekly_tss_compliance_pct"], 0)
        self.assertEqual(prog["rolling_7d_tss"], 233)
        self.assertEqual(prog["rolling_7d_xss"], 240)

    def test_debrief_week3_uses_actual_week_tss_not_rolling_and_not_false_ahead_of_pace(self):
        ref_tuesday = datetime.date(2026, 12, 1)
        tue_iso = ref_tuesday.isoformat()

        tue_act = {
            "id": "wk3_tue_ride",
            "name": "Zwift - Tempo 40m",
            "sport_type": "VirtualRide",
            "start_date": f"{tue_iso}T07:30:00",
            "moving_time_sec": 2400,
            "average_watts": 198.0,
            "weighted_average_watts": 200.0,
            "average_heartrate": 145.0,
            "max_heartrate": 162.0,
            "suffer_score": 40,
            "distance_meters": 22000.0,
        }

        program_week3 = {
            "goal_title": "Rouleur Transformation",
            "phase": "Build Phase",
            "current_week": 3,
            "total_weeks": 8,
            "week_start": "2026-11-30",
            "week_end": "2026-12-06",
            "target_ftp": 265,
            "weekly_tss_target": 400,
            "weekly_tss_actual": 43,
            "weekly_xss_target": 400,
            "weekly_xss_actual": 44,
            "rolling_7d_tss": 233,
            "rolling_7d_xss": 238,
        }

        with patch("app.services.review_coach.get_athlete_date", return_value=ref_tuesday):
            review = build_daily_review_and_outlook_local(
                whoop_data={"recovery_score": 78, "hrv_rmssd": 56.0, "day_strain": 10.5, "sleep_performance": 88},
                trailing_strava={"total_tss": 233, "acute_weighted_tss": 233},
                today_acts=[tue_act],
                latest_act=tue_act,
                program=program_week3,
                ftp=250,
                max_hr=185,
                day_acts=[tue_act],
            )

        goal_p = review["today_assessment"]["debrief_pillars"]["goal_progress"]
        macro = review["macrocycle_context"]

        # Debrief pillar and macrocycle context MUST report actual Week 3 TSS (43), NOT rolling 233
        self.assertEqual(goal_p["weekly_tss_actual"], 43)
        self.assertEqual(goal_p["weekly_tss_target"], 400)
        self.assertEqual(goal_p["weekly_tss_pct"], 11)
        self.assertNotEqual(goal_p["status"], "Ahead of Weekly Pace")
        self.assertEqual(goal_p["status"], "Behind Weekly Pace")
        self.assertEqual(macro["weekly_tss_actual"], 43)
        self.assertEqual(macro["rolling_7d_tss"], 233)
        self.assertIn("43/400 TSS", goal_p["summary"])
        self.assertNotIn("233/400", goal_p["summary"])

        # Verify Gemini prompt separates current-week actual (43/400) from rolling 7d (233)
        captured_prompts = []

        def fake_post(url, json=None, timeout=20):
            captured_prompts.append(json["contents"][0]["parts"][0]["text"])
            resp = MagicMock()
            resp.status_code = 200
            resp.json.return_value = {
                "candidates": [{
                    "content": {
                        "parts": [{
                            "text": '{"insights": "Controlled 200W NP tempo effort puts Week 3 at 43/400 TSS so far.", "tomorrow_guidance": "Spin easy Zone 2 tomorrow."}'
                        }]
                    }
                }]
            }
            return resp

        with patch("requests.post", side_effect=fake_post):
            call_gemini_coach_review("fake-key", review, {"recovery_score": 78})

        self.assertEqual(len(captured_prompts), 1)
        prompt = captured_prompts[0]
        self.assertIn("Current-Week Actual TSS 43/400 (11%)", prompt)
        self.assertIn("Separate Rolling 7-Day Trailing Load: 233 TSS", prompt)
        self.assertIn("NEVER quote Rolling 7-Day trailing TSS or XSS as the current week's total", prompt)

    def test_debrief_cross_week_sunday_ride_reviewed_on_monday(self):
        # Monday Nov 30, 2026: Week 3 starts fresh at 0 TSS; debrief reviews Sunday Nov 29 ride (Week 2)
        ref_monday = datetime.date(2026, 11, 30)
        goal_p = analyze_long_term_goal_progress(
            program={
                "goal_title": "All-Rounder",
                "phase": "Build Phase",
                "current_week": 3,
                "total_weeks": 8,
                "week_start": "2026-11-30",
                "week_end": "2026-12-06",
                "weekly_tss_target": 400,
                "weekly_tss_actual": 0,
                "weekly_xss_actual": 0,
                "rolling_7d_tss": 233,
                "rolling_7d_xss": 240,
            },
            active_plan=None,
            ftp=250,
            calculated_tss=90,
            low_xss=70.0,
            high_xss=18.0,
            peak_xss=2.0,
            total_xss=90.0,
            acute_tss=233,
            today=ref_monday,
            user_id=self.user_a,
            act_date_str="2026-11-29",
        )
        self.assertEqual(goal_p["weekly_tss_actual"], 0)
        self.assertEqual(goal_p["weekly_tss_pct"], 0)
        self.assertFalse(goal_p["this_ride_in_current_week"])
        self.assertEqual(goal_p["this_ride_weekly_share_pct"], 0)
        self.assertIn("prior week", goal_p["summary"])
        self.assertNotIn("Ahead of Weekly Pace", goal_p["status"])

    def test_current_week_load_multi_user_isolation(self):
        ref_tuesday = datetime.date(2026, 12, 1)
        self._insert_ride(self.user_a, "iso_a1", "2026-12-01", 2400, 200.0)  # 43 TSS
        self._insert_ride(self.user_b, "iso_b1", "2026-12-01", 7200, 250.0)  # 200 TSS

        wk_a = get_current_week_load_stats(ftp=250, user_id=self.user_a, today=ref_tuesday)
        wk_b = get_current_week_load_stats(ftp=250, user_id=self.user_b, today=ref_tuesday)

        self.assertEqual(wk_a["total_tss"], 43)
        self.assertEqual(wk_b["total_tss"], 200)

    def test_dashboard_separates_current_week_from_rolling_7d(self):
        from app.routers.dashboard import get_dashboard_data

        ref_tuesday = datetime.date(2026, 12, 1)
        # Program started Monday Nov 16 -> Tue Dec 1 is Week 3
        set_setting("program_start_date", "2026-11-16", user_id=self.user_a)
        set_setting("program_target_date", "2027-01-11", user_id=self.user_a)

        # Prior week rides (rolling 7d = 77 + 88 + 67 = 232 TSS)
        self._insert_ride(self.user_a, "dash_thu", "2026-11-26", 3600, 220.0)
        self._insert_ride(self.user_a, "dash_fri", "2026-11-27", 4500, 210.0)
        self._insert_ride(self.user_a, "dash_sun", "2026-11-29", 3600, 205.0)
        # Current Week 3 ride (today, Tue Dec 1 = 43 TSS)
        self._insert_ride(self.user_a, "dash_tue", "2026-12-01", 2400, 200.0)

        with (
            patch("app.routers.dashboard.get_athlete_date", return_value=ref_tuesday),
            patch("app.services.strava_service.get_athlete_date", return_value=ref_tuesday),
            patch("app.services.program_service.get_athlete_date", return_value=ref_tuesday),
            patch("app.services.strain_model_service.get_athlete_date", return_value=ref_tuesday),
        ):
            dash = get_dashboard_data()

        prog = dash["program"]
        ws = dash["strava"]["weekly_stats"]

        self.assertEqual(prog["current_week"], 3)
        self.assertEqual(prog["week_start"], "2026-11-30")
        self.assertEqual(prog["weekly_tss_actual"], 43)
        self.assertEqual(prog["weekly_tss_target"], 400)
        self.assertEqual(prog["weekly_tss_compliance_pct"], 10)
        self.assertEqual(prog["rolling_7d_tss"], 232)
        self.assertGreater(prog["rolling_7d_xss"], prog["weekly_xss_actual"])
        self.assertEqual(ws["total_tss"], 232)
        self.assertEqual(ws["current_week_tss"], 43)


if __name__ == "__main__":
    unittest.main()
