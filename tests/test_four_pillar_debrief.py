import datetime
import json
import os
import unittest
from unittest.mock import MagicMock, patch

from app.database import (
    get_athlete_date,
    get_db_connection,
    init_db,
    reset_current_user_context,
    set_current_user_context,
    set_setting,
)
from app.services.debrief_analytics import compute_stream_analytics
from app.services.forecast_service import (
    clear_athlete_planned_session,
    save_athlete_planned_session,
)
from app.services.review_coach import (
    build_daily_review_and_outlook_local,
    call_gemini_coach_review,
    generate_ai_review_and_outlook,
)


class TestFourPillarDebrief(unittest.TestCase):
    def setUp(self):
        init_db()
        self.user_a = "test_four_pillar_a"
        self.user_b = "test_four_pillar_b"
        self._cleanup(self.user_a)
        self._cleanup(self.user_b)
        self.token = set_current_user_context(self.user_a)
        set_setting("athlete_ftp", 250, user_id=self.user_a)
        set_setting("athlete_timezone", "America/New_York", user_id=self.user_a)
        set_setting("athlete_ftp", 250, user_id=self.user_b)
        set_setting("athlete_timezone", "America/New_York", user_id=self.user_b)

    def tearDown(self):
        reset_current_user_context(self.token)
        self._cleanup(self.user_a)
        self._cleanup(self.user_b)

    def _cleanup(self, uid: str):
        clear_athlete_planned_session(user_id=uid)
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

    def test_erg_workout_on_low_readiness_breaks_circularity(self):
        """
        Even when the athlete edits/pushes a hard Threshold workout to Zwift and hits
        99% ERG NP fidelity (VI ~1.01), the debrief must independently flag that the
        effort exceeded Red/low Yellow readiness rather than rubber-stamping it.
        """
        today = get_athlete_date(self.user_a)
        today_iso = today.isoformat()

        # Athlete explicitly pushed a 60m Threshold workout to Zwift today
        save_athlete_planned_session(
            today_iso,
            {
                "title": "60-Min Threshold Intervals",
                "focus_area": "Threshold",
                "duration_minutes": 60,
                "estimated_tss": 85,
                "intervals": [
                    {"type": "Warmup", "duration_sec": 300, "power_low_pct": 50, "power_high_pct": 75},
                    {"type": "SteadyState", "duration_sec": 3000, "power_pct": 95},
                    {"type": "Cooldown", "duration_sec": 300, "power_low_pct": 60, "power_high_pct": 45},
                ],
            },
            user_id=self.user_a,
        )

        # Seed 5 days of higher HRV baseline (~65ms) so today's 45ms is deeply depressed
        conn = get_db_connection()
        c = conn.cursor()
        for d_off in range(1, 7):
            d_str = (today - datetime.timedelta(days=d_off)).isoformat()
            c.execute(
                """
                INSERT INTO whoop_metrics (user_id, date, recovery_score, hrv_rmssd, day_strain)
                VALUES (?, ?, ?, ?, ?)
                """,
                (self.user_a, d_str, 75, 66.0, 10.5),
            )
        conn.commit()
        conn.close()

        # Zwift ERG ride matches planned NP (~233W NP, VI = 1.01) on 28% Red recovery!
        act = {
            "id": "erg_test_101",
            "name": "Zwift - 60-Min Threshold Intervals",
            "sport_type": "VirtualRide",
            "start_date": f"{today_iso}T07:30:00",
            "moving_time_sec": 3600,
            "average_watts": 231.0,
            "weighted_average_watts": 233.0,
            "average_heartrate": 166.0,
            "max_heartrate": 180.0,
            "suffer_score": 92,
            "distance_meters": 38000.0,
        }

        review = build_daily_review_and_outlook_local(
            whoop_data={"recovery_score": 28, "hrv_rmssd": 45.0, "day_strain": 16.4, "sleep_performance": 62},
            trailing_strava={"total_tss": 260, "acute_weighted_tss": 260},
            today_acts=[act],
            latest_act=act,
            program={
                "goal_title": "FTP Booster",
                "phase": "Build Phase",
                "current_week": 4,
                "total_weeks": 8,
                "target_ftp": 265,
                "weekly_tss_target": 360,
                "weekly_tss_actual": 260,
            },
            ftp=250,
            max_hr=185,
            day_acts=[act],
        )

        assessment = review["today_assessment"]
        pillars = assessment["debrief_pillars"]

        # Plan compliance is high (ERG mode worked), YET readiness fit & takeaway flag overreach
        self.assertGreaterEqual(assessment["compliance_score"], 90)
        self.assertTrue(pillars["is_erg_like"])
        self.assertEqual(pillars["execution_nuances"]["status"], "ERG-Locked Structure")
        self.assertEqual(pillars["readiness_fit"]["status"], "Overreached Readiness")
        self.assertEqual(pillars["readiness_fit"]["color"], "rose")
        self.assertEqual(pillars["takeaway_color"], "rose")
        self.assertIn("Overreached Readiness", pillars["takeaway_badge"])
        self.assertLess(pillars["readiness_fit"]["hrv_delta_pct"], -20.0)

    def test_physiological_ef_baseline_and_stream_decoupling_and_interval_fade(self):
        """
        Verifies:
          1. Personal EF baseline is scoped strictly by user_id.
          2. Real stream analytics compute Pw:Hr aerobic decoupling, cadence fade,
             and discrete work-interval fade.
        """
        today = get_athlete_date(self.user_a)
        today_iso = today.isoformat()

        # Seed 4 historical rides for user_a with EF ~1.30 (182W / 140 bpm)
        # and 4 rides for user_b with EF ~2.00 (to ensure zero cross-user leakage)
        conn = get_db_connection()
        c = conn.cursor()
        for i in range(1, 5):
            d_str = (today - datetime.timedelta(days=i * 3)).isoformat()
            c.execute(
                """
                INSERT INTO strava_activities (
                    user_id, id, name, sport_type, start_date, moving_time_sec,
                    average_watts, weighted_average_watts, average_heartrate, max_heartrate
                ) VALUES (?, ?, ?, 'Ride', ?, 3600, 178, 182, 140, 162)
                """,
                (self.user_a, f"hist_a_{i}", f"Base Ride {i}", f"{d_str}T08:00:00"),
            )
            c.execute(
                """
                INSERT INTO strava_activities (
                    user_id, id, name, sport_type, start_date, moving_time_sec,
                    average_watts, weighted_average_watts, average_heartrate, max_heartrate
                ) VALUES (?, ?, ?, 'Ride', ?, 3600, 260, 270, 135, 155)
                """,
                (self.user_b, f"hist_b_{i}", f"Other User Ride {i}", f"{d_str}T08:00:00"),
            )
        conn.commit()
        conn.close()

        # Build a 40-minute (2400s) synthetic stream with steady ~185W but HR drifting 132 -> 152 bpm
        # and cadence fading 92 -> 84 rpm -> clear cardiac decoupling (> 10%) & muscular cadence fade
        n = 2400
        watts = [185.0] * n
        hr = [132.0 + (20.0 * (i / n)) for i in range(n)]
        cadence = [92.0 - (8.0 * (i / n)) for i in range(n)]
        time_arr = list(range(n))

        act = {
            "id": "stream_test_202",
            "name": "Endurance Ride",
            "sport_type": "Ride",
            "start_date": f"{today_iso}T09:00:00",
            "moving_time_sec": n,
            "average_watts": 185.0,
            "weighted_average_watts": 185.0,
            "average_heartrate": 142.0,
            "max_heartrate": 154.0,
            "suffer_score": 45,
            "streams": {"time": time_arr, "watts": watts, "heartrate": hr, "cadence": cadence},
        }

        review = build_daily_review_and_outlook_local(
            whoop_data={"recovery_score": 76, "hrv_rmssd": 55.0, "day_strain": 10.2},
            trailing_strava={"total_tss": 190, "acute_weighted_tss": 190},
            today_acts=[act],
            latest_act=act,
            program={
                "goal_title": "Century Endurance",
                "phase": "Base Phase",
                "current_week": 2,
                "total_weeks": 8,
                "target_ftp": 265,
                "weekly_tss_target": 320,
                "weekly_tss_actual": 190,
            },
            ftp=250,
            max_hr=185,
            day_acts=[act],
        )

        pillars = review["today_assessment"]["debrief_pillars"]
        phys = pillars["physiological_response"]
        exec_p = pillars["execution_nuances"]
        goal_p = pillars["goal_progress"]

        # EF baseline must come from user_a (~1.30), never contaminated by user_b (~2.00)
        self.assertAlmostEqual(phys["ef_baseline"], 1.30, places=2)
        self.assertTrue(pillars["has_stream_telemetry"])
        self.assertIsNotNone(phys["decoupling_pct"])
        self.assertGreater(phys["decoupling_pct"], 5.0)
        self.assertIsNotNone(exec_p["cadence_fade_rpm"])
        self.assertLess(exec_p["cadence_fade_rpm"], -2.0)

        # Goal progress populated cleanly
        self.assertEqual(goal_p["goal_title"], "Century Endurance")
        self.assertEqual(goal_p["ftp_gap_w"], 15)
        self.assertEqual(goal_p["weekly_tss_target"], 320)
        self.assertGreater(goal_p["this_ride_weekly_share_pct"], 0)

        # Also test discrete work-interval fade detection directly
        interval_watts = (
            [130.0] * 300
            + [250.0] * 180 + [120.0] * 120
            + [240.0] * 180 + [120.0] * 120
            + [220.0] * 180 + [120.0] * 120
        )
        interval_hr = (
            [120.0] * 300
            + [160.0] * 180 + [130.0] * 120
            + [166.0] * 180 + [132.0] * 120
            + [172.0] * 180 + [135.0] * 120
        )
        interval_cad = (
            [88.0] * 300
            + [94.0] * 180 + [85.0] * 120
            + [90.0] * 180 + [85.0] * 120
            + [84.0] * 180 + [82.0] * 120
        )
        s_metrics = compute_stream_analytics(
            {"watts": interval_watts, "heartrate": interval_hr, "cadence": interval_cad},
            ftp=250,
        )
        self.assertIsNotNone(s_metrics["interval_fade"])
        self.assertEqual(s_metrics["interval_fade"]["interval_count"], 3)
        self.assertLess(s_metrics["interval_fade"]["interval_power_fade_pct"], -10.0)
        self.assertGreater(s_metrics["interval_fade"]["interval_hr_drift_bpm"], 8.0)
        self.assertLess(s_metrics["interval_fade"]["interval_cadence_fade_rpm"], -5.0)

    def test_gemini_prompt_includes_four_pillars_and_applies_pillar_notes(self):
        captured = []

        def fake_create(**kwargs):
            captured.append(kwargs["input"])
            interaction = MagicMock()
            interaction.output_text = (
                '{"insights": "Your 195W NP ride showed solid aerobic efficiency (+4% EF vs baseline) '
                'while staying aligned with your 78% recovery and Build Phase weekly pace.", '
                '"tomorrow_guidance": "Follow with a 45m Zone 2 flush tomorrow.", '
                '"pillar_notes": {'
                '"physiological": "EF climbed 4% above baseline with tight cardiac coupling.", '
                '"readiness": "Well-matched to 78% Green recovery and steady HRV.", '
                '"execution": "ERG held power flat; steady 90 rpm cadence confirms low muscular fade.", '
                '"goal": "Moves you to 62% of weekly Build Phase TSS toward 265W FTP."}}'
            )
            return interaction

        fake_client = MagicMock()
        fake_client.interactions.create.side_effect = fake_create

        today_iso = get_athlete_date(self.user_a).isoformat()
        set_setting("strava_tokens", {"access_token": "tok"}, user_id=self.user_a)
        set_setting("gemini_api_key", "fake-gemini-key", user_id=self.user_a)

        conn = get_db_connection()
        c = conn.cursor()
        c.execute(
            """
            INSERT INTO strava_activities (
                user_id, id, name, sport_type, start_date, moving_time_sec,
                distance_meters, total_elevation_gain, average_watts,
                weighted_average_watts, average_heartrate, max_heartrate,
                suffer_score, kilojoules, raw_json
            ) VALUES (?, '9901', 'Zwift - Tempo Cruise', 'VirtualRide', ?, 3600, 32000, 150, 193, 195, 140, 162, 58, 690, ?)
            """,
            (self.user_a, f"{today_iso}T08:00:00", json.dumps({"id": 9901, "start_date_local": f"{today_iso}T08:00:00"})),
        )
        conn.commit()
        conn.close()

        with patch("app.services.gemini_client.create_genai_client", return_value=fake_client):
            res = generate_ai_review_and_outlook(force_refresh=True)

        self.assertEqual(len(captured), 1)
        prompt = captured[0]
        self.assertIn("4-PILLAR TELEMETRY", prompt)
        self.assertIn("CRITICAL ANTI-CIRCULARITY RULE", prompt)
        self.assertIn("Long-Term Goal Progress", prompt)

        pillars = res["today_assessment"]["debrief_pillars"]
        self.assertIn("EF climbed 4%", pillars["physiological_response"]["ai_note"])
        self.assertIn("Well-matched", pillars["readiness_fit"]["ai_note"])
        self.assertIn("ERG held power flat", pillars["execution_nuances"]["ai_note"])
        self.assertIn("Build Phase TSS", pillars["goal_progress"]["ai_note"])

    def test_frontend_four_pillar_ui_hooks_exist(self):
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(repo_root, "app", "static", "index.html"), "r", encoding="utf-8") as f:
            html_src = f.read()
        with open(os.path.join(repo_root, "app", "static", "js", "app.js"), "r", encoding="utf-8") as f:
            js_src = f.read()

        for elem_id in (
            "debriefPillarsGrid",
            "pillarPhysStatus",
            "pillarReadinessStatus",
            "pillarFuelingStatus",
            "pillarGoalStatus",
            "pillarGoalBarFill",
        ):
            self.assertIn(elem_id, html_src)
            self.assertIn(elem_id, js_src)

    def test_structured_erg_intervals_with_vi_above_105_detected_as_erg_locked(self):
        """
        A structured Zwift ERG interval workout (e.g. 3 work blocks + recoveries) naturally
        produces whole-ride VI > 1.05 (such as 1.08). Stream steadiness within blocks must
        detect ERG-mode lock so it is never mislabeled as a non-ERG stochastic ride or power fade.
        """
        today = get_athlete_date(self.user_a)
        today_iso = today.isoformat()

        # Build a 45-min (2700s) structured ERG stream:
        # 5m warmup @ 140W, then 3x (6m work @ 240W/235W/229W + 3m recovery @ 125W), 5m cooldown @ 120W
        def _erg_seg(watts_target: float, secs: int) -> list[float]:
            # Realistic smart-trainer +/- 3W micro-oscillation
            return [watts_target + ((i % 5) - 2) * 1.5 for i in range(secs)]

        watts = (
            _erg_seg(140.0, 300)
            + _erg_seg(240.0, 360) + _erg_seg(125.0, 180)
            + _erg_seg(235.0, 360) + _erg_seg(125.0, 180)
            + _erg_seg(229.0, 360) + _erg_seg(125.0, 180)
            + _erg_seg(120.0, 600)
        )
        n = len(watts)
        hr = [125.0 + (22.0 * (i / n)) for i in range(n)]
        cadence = [90.0 - (4.0 * (i / n)) for i in range(n)]

        act = {
            "id": "erg_structured_108",
            "name": "Zwift - Structured Base Intervals",
            "sport_type": "VirtualRide",
            "start_date": f"{today_iso}T08:00:00",
            "moving_time_sec": n,
            "average_watts": 186.0,
            "weighted_average_watts": 201.0,  # VI = 201 / 186 = 1.08
            "average_heartrate": 141.0,
            "max_heartrate": 162.0,
            "suffer_score": 65,
            "streams": {"time": list(range(n)), "watts": watts, "heartrate": hr, "cadence": cadence},
        }

        review = build_daily_review_and_outlook_local(
            whoop_data={"recovery_score": 91, "hrv_rmssd": 72.0, "day_strain": 13.6},
            trailing_strava={"total_tss": 242, "acute_weighted_tss": 242},
            today_acts=[act],
            latest_act=act,
            program={
                "goal_title": "Base Fitness",
                "phase": "Base Phase",
                "current_week": 2,
                "total_weeks": 8,
                "target_ftp": 265,
                "weekly_tss_target": 400,
                "weekly_tss_actual": 242,
            },
            ftp=250,
            max_hr=185,
            day_acts=[act],
        )

        pillars = review["today_assessment"]["debrief_pillars"]
        exec_p = pillars["execution_nuances"]
        self.assertTrue(pillars["is_erg_like"])
        self.assertTrue(exec_p["is_erg_like"])
        self.assertEqual(exec_p["vi"], 1.08)
        self.assertEqual(exec_p["status"], "ERG-Locked Structure")
        self.assertIn("VI 1.08 (ERG Structured)", exec_p["chips"])
        self.assertNotIn("faded", exec_p["summary"].lower())

        # Conversely, a non-ERG Zwift free-ride with continuous surges within 20s windows
        # must NOT be flagged as ERG-locked.
        free_ride_watts = [185.0 + ((i * 17) % 90) - 45.0 for i in range(1800)]
        free_metrics = compute_stream_analytics({"watts": free_ride_watts}, ftp=250)
        self.assertFalse(free_metrics["erg_stream_detected"])

    def test_non_erg_indoor_steady_ride_with_low_vi_not_mislabeled_as_erg(self):
        """
        A self-paced indoor Zwift free ride / SIM-mode climb can easily have VI <= 1.05
        (e.g. 1.03), yet 1-Hz power naturally fluctuates with cadence and virtual terrain.
        Stream telemetry must override VI so it is analyzed as Self-Paced (Non-ERG),
        never as ERG-Locked.
        """
        import math

        today = get_athlete_date(self.user_a)
        today_iso = today.isoformat()

        # 40-min (2400s) steady SIM-mode indoor ride:
        # Cadence varies naturally 84..94 rpm and power tracks cadence + terrain undulations (~4.8% CV),
        # with a negative split (stronger second half) while whole-ride VI stays 1.03.
        n = 2400
        cadence = [89.0 + 4.5 * math.sin(i / 6.0) + 1.5 * math.cos(i / 17.0) for i in range(n)]
        watts = [
            (205.0 if i < n // 2 else 222.0)
            + 2.4 * (cadence[i] - 89.0)
            + 6.0 * math.sin(i / 35.0)
            for i in range(n)
        ]
        hr = [142.0 + (12.0 * (i / n)) for i in range(n)]

        act = {
            "id": "sim_steady_low_vi_301",
            "name": "Zwift - Tempus Fugit Tempo",
            "sport_type": "VirtualRide",
            "start_date": f"{today_iso}T07:45:00",
            "moving_time_sec": n,
            "average_watts": 214.0,
            "weighted_average_watts": 220.0,  # VI = 1.03 (previously falsely tripped VI <= 1.05!)
            "average_heartrate": 148.0,
            "max_heartrate": 166.0,
            "suffer_score": 68,
            "streams": {"time": list(range(n)), "watts": watts, "heartrate": hr, "cadence": cadence},
        }

        review = build_daily_review_and_outlook_local(
            whoop_data={"recovery_score": 82, "hrv_rmssd": 64.0, "day_strain": 13.2},
            trailing_strava={"total_tss": 210, "acute_weighted_tss": 210},
            today_acts=[act],
            latest_act=act,
            program={
                "goal_title": "FTP Booster",
                "phase": "Build Phase",
                "current_week": 3,
                "total_weeks": 8,
                "target_ftp": 265,
                "weekly_tss_target": 360,
                "weekly_tss_actual": 210,
            },
            ftp=250,
            max_hr=185,
            day_acts=[act],
        )

        pillars = review["today_assessment"]["debrief_pillars"]
        exec_p = pillars["execution_nuances"]
        self.assertFalse(pillars["is_erg_like"])
        self.assertFalse(exec_p["is_erg_like"])
        self.assertEqual(exec_p["pacing_mode"], "self_paced_indoor")
        self.assertEqual(exec_p["status"], "Strong Negative Split")
        self.assertIn("Self-Paced (Non-ERG)", exec_p["chips"])
        self.assertIn("non-erg", exec_p["summary"].lower())
        self.assertIn("negative split", exec_p["summary"].lower())
        self.assertNotIn("erg-locked", exec_p["status"].lower())

        # Even tighter CV (~0.030) where power is strongly coupled to cadence (SIM/resistance physics)
        # must also be vetoed as non-ERG.
        sim_cad = [88.0 + 3.0 * math.sin(i / 4.0) for i in range(1800)]
        sim_watts = [220.0 + 2.8 * (sim_cad[i] - 88.0) for i in range(1800)]
        sim_metrics = compute_stream_analytics({"watts": sim_watts, "cadence": sim_cad}, ftp=250)
        self.assertFalse(sim_metrics["erg_stream_detected"])
        self.assertTrue(sim_metrics["erg_diagnostics"]["cadence_coupled_sim"])

        # Explicit non-ERG signals (Race workout_type=11, RoboPacer title, or athlete note)
        # must force is_erg_like=False even without streams and VI=1.01.
        race_act = {
            "id": "zwift_race_302",
            "name": "Zwift - Watopia Flat",
            "sport_type": "VirtualRide",
            "start_date": f"{today_iso}T08:00:00",
            "moving_time_sec": 2400,
            "average_watts": 240.0,
            "weighted_average_watts": 242.0,
            "average_heartrate": 168.0,
            "raw_json": json.dumps({"workout_type": 11}),
        }
        race_review = build_daily_review_and_outlook_local(
            whoop_data={"recovery_score": 80, "hrv_rmssd": 62.0, "day_strain": 14.0},
            trailing_strava={"total_tss": 200, "acute_weighted_tss": 200},
            today_acts=[race_act],
            latest_act=race_act,
            program={"goal_title": "FTP Booster", "phase": "Build Phase", "weekly_tss_target": 360},
            ftp=250,
            max_hr=185,
            day_acts=[race_act],
        )
        self.assertFalse(race_review["today_assessment"]["debrief_pillars"]["is_erg_like"])

    def test_session_spiderweb_power_prs_reflected_in_debrief_and_gemini_prompt(self):
        """
        When today's non-ERG ride sets new Spiderweb Power PRs (e.g. 15s, 1m, 5m, 20m),
        the debrief must detect them strictly per user_id, reflect them in Pillar 4,
        session_power_prs, takeaway badge, assessment text, and pass both PRs and
        the Non-ERG coaching rule into the Gemini prompt.
        """
        import math
        from app.services.strava_service import save_activity_mmp_peaks

        today = get_athlete_date(self.user_a)
        today_iso = today.isoformat()
        prior_d1 = (today - datetime.timedelta(days=10)).isoformat()
        prior_d2 = (today - datetime.timedelta(days=20)).isoformat()

        conn = get_db_connection()
        c = conn.cursor()
        # Seed prior cycling history for user_a with lower peaks
        for aid, d_iso, avg_w, np_w in (
            ("hist_pr_a1", f"{prior_d1}T08:00:00", 200.0, 210.0),
            ("hist_pr_a2", f"{prior_d2}T08:00:00", 195.0, 205.0),
        ):
            c.execute(
                """
                INSERT INTO strava_activities (
                    user_id, id, name, sport_type, start_date, moving_time_sec,
                    average_watts, weighted_average_watts, average_heartrate, max_heartrate
                ) VALUES (?, ?, 'Prior Ride', 'VirtualRide', ?, 3600, ?, ?, 145, 168)
                """,
                (self.user_a, aid, d_iso, avg_w, np_w),
            )

        # Seed MUCH higher peaks for user_b to ensure strict multi-user isolation
        c.execute(
            """
            INSERT INTO strava_activities (
                user_id, id, name, sport_type, start_date, moving_time_sec,
                average_watts, weighted_average_watts, average_heartrate, max_heartrate
            ) VALUES (?, 'hist_pr_b1', 'Pro Ride B', 'Ride', ?, 3600, 340, 360, 150, 180)
            """,
            (self.user_b, f"{prior_d1}T08:00:00"),
        )
        conn.commit()
        conn.close()

        for aid in ("hist_pr_a1", "hist_pr_a2"):
            save_activity_mmp_peaks(
                self.user_a,
                aid,
                {
                    "5s": 620, "15s": 500, "30s": 430, "1m": 340,
                    "2m": 300, "3m": 285, "5m": 270, "10m": 250,
                    "15m": 240, "20m": 235, "30m": 225, "45m": 215, "60m": 205,
                    "sample_count": 3600,
                },
            )
        save_activity_mmp_peaks(
            self.user_b,
            "hist_pr_b1",
            {
                "5s": 1300, "15s": 1100, "30s": 900, "1m": 700,
                "2m": 550, "3m": 500, "5m": 460, "10m": 420,
                "15m": 400, "20m": 390, "30m": 370, "45m": 355, "60m": 340,
                "sample_count": 3600,
            },
        )

        # Active Spiderweb goal for user_a: 5m target 290W (today's ride will beat it!)
        set_setting(
            "spiderweb_goal",
            {
                "goal_type": "duration",
                "target_key": "5m",
                "target_watts": 290,
                "target_title": "5m VO2 Max @ 290W",
                "target_envelope": {"15s": 550, "1m": 380, "5m": 290, "20m": 260, "60m": 230},
            },
            user_id=self.user_a,
        )

        # Today's non-ERG Zwift ride: 30-min (1800s) progressive negative-split PR finish:
        # 3m warmup -> 15m steady 252W -> 5m PR @ 305W -> 1m PR @ 405W -> 15s PR @ 610W -> cooldown
        watts = (
            [175.0 + 18.0 * math.sin(i / 5.0) for i in range(180)]          # 3m warmup
            + [252.0 + 16.0 * math.sin(i / 9.0) for i in range(900)]        # 15m sustained threshold build
            + [305.0 + 18.0 * math.sin(i / 7.0) for i in range(300)]        # 5m PR (unlocks 290W goal!)
            + [405.0 + 20.0 * math.sin(i / 4.0) for i in range(60)]         # 1m PR!
            + [610.0 + 15.0 * math.sin(i) for i in range(15)]               # 15s PR!
            + [150.0 + 12.0 * math.sin(i / 6.0) for i in range(345)]        # cooldown
        )
        n = len(watts)
        cadence = [88.0 + 5.0 * math.sin(i / 7.0) for i in range(n)]
        hr = [148.0 + (10.0 * (i / n)) for i in range(n)]

        act = {
            "id": "today_pr_non_erg_401",
            "name": "Zwift - Watopia Hard Free Ride",
            "sport_type": "VirtualRide",
            "start_date": f"{today_iso}T08:30:00",
            "moving_time_sec": n,
            "average_watts": 248.0,
            "weighted_average_watts": 268.0,
            "average_heartrate": 153.0,
            "max_heartrate": 176.0,
            "suffer_score": 78,
            "distance_meters": 22500.0,
            "streams": {"time": list(range(n)), "watts": watts, "heartrate": hr, "cadence": cadence},
        }

        review = build_daily_review_and_outlook_local(
            whoop_data={"recovery_score": 84, "hrv_rmssd": 68.0, "day_strain": 14.1},
            trailing_strava={"total_tss": 240, "acute_weighted_tss": 240},
            today_acts=[act],
            latest_act=act,
            program={
                "goal_title": "VO2 Max Expansion",
                "phase": "Build Phase",
                "current_week": 4,
                "total_weeks": 8,
                "target_ftp": 265,
                "weekly_tss_target": 360,
                "weekly_tss_actual": 240,
            },
            ftp=250,
            max_hr=185,
            day_acts=[act],
        )

        assessment = review["today_assessment"]
        pillars = assessment["debrief_pillars"]
        exec_p = pillars["execution_nuances"]
        goal_p = pillars["goal_progress"]
        sess_prs = pillars["session_power_prs"]

        # 1. Correctly detected as Non-ERG self-paced indoor ride
        self.assertFalse(pillars["is_erg_like"])
        self.assertEqual(exec_p["pacing_mode"], "self_paced_indoor")

        # 2. Spiderweb Power PRs detected accurately across multiple axes (isolated from user_b)
        self.assertTrue(sess_prs["has_prs"])
        self.assertTrue(sess_prs["has_all_time_prs"])
        all_keys = {p["key"] for p in sess_prs["all_time_prs"]}
        self.assertTrue({"15s", "1m", "5m", "20m"}.issubset(all_keys))
        goal_hit_keys = {g["key"] for g in sess_prs["goal_axes_achieved"]}
        self.assertIn("5m", goal_hit_keys)

        # 3. Reflected in Pillar 4, assessment text, and takeaway badge with explicit All-Time PR labels
        self.assertIn("All-Time PR", goal_p["status"])
        self.assertTrue(any("All-Time PR" in ch for ch in goal_p["chips"]))
        self.assertIn("All-Time Spiderweb Power PR", goal_p["summary"])
        self.assertIn("All-Time Spiderweb Power PR", assessment["assessment_text"])
        self.assertIn("All-Time Power PR", pillars["takeaway_badge"])

        # 4. Verify Gemini prompt receives BOTH the Non-ERG rule AND explicit ALL-TIME POWER PRs
        captured_prompts = []

        def fake_create(**kwargs):
            captured_prompts.append(kwargs["input"])
            interaction = MagicMock()
            interaction.output_text = '{"insights": "Great self-paced session with new All-Time PRs across 15s, 1m, 5m, and 20m.", "tomorrow_guidance": "Spin easy Zone 2 tomorrow."}'
            return interaction

        fake_client = MagicMock()
        fake_client.interactions.create.side_effect = fake_create

        with patch("app.services.gemini_client.create_genai_client", return_value=fake_client):
            call_gemini_coach_review("fake-key", review, {"recovery_score": 84})

        self.assertEqual(len(captured_prompts), 1)
        prompt = captured_prompts[0]
        self.assertIn("CRITICAL SELF-PACED (NON-ERG) RULE", prompt)
        self.assertNotIn("CRITICAL ERG-MODE RULE", prompt)
        self.assertIn("ALL-TIME POWER PRs", prompt)
        self.assertIn("CRITICAL POWER PR RULE", prompt)
        self.assertIn("5m:", prompt)

        # 5. Verify frontend Power PR banner UI hooks exist
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(repo_root, "app", "static", "index.html"), "r", encoding="utf-8") as f:
            html_src = f.read()
        with open(os.path.join(repo_root, "app", "static", "js", "app.js"), "r", encoding="utf-8") as f:
            js_src = f.read()
        for elem_id in ("debriefPowerPrsBanner", "debriefPowerPrsChips", "btnDebriefViewSpiderweb"):
            self.assertIn(elem_id, html_src)
            self.assertIn(elem_id, js_src)

    def test_all_time_pr_skips_no_stream_estimates_and_detects_ties_and_5s(self):
        """
        Verifies:
          1. Historical rides explicitly verified as having no power stream (has_power_stream=0)
             never block real stream-backed All-Time PRs.
          2. All-Time 5s Sprint PRs and tied All-Time PRs from an earlier block are noted.
          3. 30-day Bests below All-Time PR carry gap_to_all_time_watts.
        """
        from app.services.power_profile_service import detect_session_spiderweb_prs
        from app.services.strava_service import save_activity_mmp_peaks

        today = get_athlete_date(self.user_a)
        today_iso = today.isoformat()
        old_d = (today - datetime.timedelta(days=45)).isoformat()
        recent_d = (today - datetime.timedelta(days=7)).isoformat()

        conn = get_db_connection()
        c = conn.cursor()
        # Confirmed power-meterless outdoor ride with wildly inflated Strava estimate
        c.execute(
            """
            INSERT INTO strava_activities (
                user_id, id, name, sport_type, start_date, moving_time_sec,
                average_watts, weighted_average_watts, average_heartrate, max_heartrate
            ) VALUES (?, 'est_only_ride', 'Outdoor Estimated Ride', 'Ride', ?, 3600, 340, 360, 150, 175)
            """,
            (self.user_a, f"{old_d}T09:00:00"),
        )
        # Real older ride setting All-Time PR baseline (45d ago)
        c.execute(
            """
            INSERT INTO strava_activities (
                user_id, id, name, sport_type, start_date, moving_time_sec,
                average_watts, weighted_average_watts, average_heartrate, max_heartrate
            ) VALUES (?, 'real_old_ride', 'Old Hard Ride', 'VirtualRide', ?, 3600, 210, 220, 150, 175)
            """,
            (self.user_a, f"{old_d}T11:00:00"),
        )
        # Recent 30d ride with lower peaks
        c.execute(
            """
            INSERT INTO strava_activities (
                user_id, id, name, sport_type, start_date, moving_time_sec,
                average_watts, weighted_average_watts, average_heartrate, max_heartrate
            ) VALUES (?, 'real_recent_ride', 'Recent Ride', 'VirtualRide', ?, 3600, 195, 205, 145, 168)
            """,
            (self.user_a, f"{recent_d}T08:00:00"),
        )
        conn.commit()
        conn.close()

        save_activity_mmp_peaks(self.user_a, "est_only_ride", None)  # has_power_stream = 0
        save_activity_mmp_peaks(
            self.user_a,
            "real_old_ride",
            {
                "5s": 700, "15s": 550, "30s": 460, "1m": 380,
                "2m": 320, "3m": 300, "5m": 290, "10m": 270,
                "15m": 260, "20m": 255, "30m": 240, "45m": 225, "60m": 215,
                "sample_count": 3600,
            },
        )
        save_activity_mmp_peaks(
            self.user_a,
            "real_recent_ride",
            {
                "5s": 600, "15s": 500, "30s": 420, "1m": 340,
                "2m": 290, "3m": 275, "5m": 265, "10m": 250,
                "15m": 240, "20m": 235, "30m": 220, "45m": 210, "60m": 200,
                "sample_count": 3600,
            },
        )

        # Today's ride beats 5s (750W > 700W All-Time PR), ties 1m (380W == 380W All-Time PR from 45d ago),
        # and sets a 30d Best on 5m (284W > 265W 30d, 6W shy of 290W All-Time PR)
        save_activity_mmp_peaks(
            self.user_a,
            "today_all_time_501",
            {
                "5s": 750, "15s": 540, "30s": 440, "1m": 380,
                "2m": 300, "3m": 288, "5m": 284, "10m": 255,
                "15m": 245, "20m": 240, "30m": 225, "45m": 0, "60m": 0,
                "sample_count": 1800,
            },
        )
        today_act = {
            "id": "today_all_time_501",
            "name": "Zwift - Sprint & Threshold Free Ride",
            "sport_type": "VirtualRide",
            "start_date": f"{today_iso}T08:00:00",
            "moving_time_sec": 1800,
            "average_watts": 230.0,
            "weighted_average_watts": 248.0,
        }

        prs = detect_session_spiderweb_prs([today_act], today_iso, user_id=self.user_a, primary_act=today_act)
        self.assertTrue(prs["has_all_time_prs"])
        at_map = {p["key"]: p for p in prs["all_time_prs"]}
        r30_map = {p["key"]: p for p in prs["recent_30d_bests"]}

        self.assertIn("5s", at_map)
        self.assertEqual(at_map["5s"]["watts"], 750)
        self.assertEqual(at_map["5s"]["delta_watts"], 50)
        self.assertIn("All-Time PR", at_map["5s"]["badge"])

        self.assertIn("1m", at_map)
        self.assertTrue(at_map["1m"]["is_tie"])
        self.assertIn("Tied All-Time PR", at_map["1m"]["badge"])

        self.assertIn("5m", r30_map)
        self.assertEqual(r30_map["5m"]["all_time_pr_watts"], 290)
        self.assertEqual(r30_map["5m"]["gap_to_all_time_watts"], 6)

    def test_post_ride_fueling_pillar_and_ui_replacement(self):
        from app.services.debrief_analytics import analyze_post_ride_fueling, build_four_pillar_debrief

        today = get_athlete_date(self.user_a)
        today_iso = today.isoformat()

        fuel_high = analyze_post_ride_fueling(
            has_cycling=True,
            primary_act={"average_watts": 220, "kilojoules": 1190},
            primary_watts=235,
            primary_pct_ftp=90,
            act_min=90,
            calculated_tss=120,
            low_xss=70.0,
            high_xss=28.0,
            peak_xss=6.0,
            total_xss=104.0,
            workout_strain=15.4,
            workout_recovery=68,
            today_recovery=68,
            user_id=self.user_a,
        )
        self.assertEqual(fuel_high["status"], "Rapid Glycogen Refill")
        self.assertGreaterEqual(fuel_high["target_carbs_g"], 70)
        self.assertGreaterEqual(fuel_high["target_protein_g"], 20)
        self.assertGreater(fuel_high["target_fluid_l"], 0.8)
        self.assertIn("1190 kJ", " ".join(fuel_high["chips"]))

        fuel_rest = analyze_post_ride_fueling(has_cycling=False, today_recovery=72, user_id=self.user_a)
        self.assertEqual(fuel_rest["status"], "Baseline Nutrition")
        self.assertEqual(fuel_rest["est_kj"], 0)

        bundle = build_four_pillar_debrief(
            has_cycling=True,
            primary_act={"average_watts": 195, "kilojoules": 700, "moving_time_sec": 3600},
            primary_watts=205,
            primary_pct_ftp=79,
            act_min=60,
            act_hr=148,
            act_max_hr=168,
            max_hr=185,
            calculated_tss=62,
            low_xss=48.0,
            high_xss=12.0,
            peak_xss=2.0,
            total_xss=62.0,
            battery_depleted_pct=18.0,
            workout_strain=12.1,
            workout_recovery=72,
            workout_hrv=60.0,
            today_recovery=72,
            today_hrv=60.0,
            sleep_score=86,
            acute_tss=240,
            program={"title": "Build", "weekly_tss_target": 360},
            active_plan=None,
            day_cfg=None,
            prescribed_info={},
            is_today=True,
            is_yesterday=False,
            act_date_str=today_iso,
            today=today,
            ftp=260,
            user_id=self.user_a,
        )
        self.assertIn("post_ride_fueling", bundle)
        self.assertEqual(bundle["post_ride_fueling"]["status"], "3:1 Carb-Protein Window")

        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(repo_root, "app", "static", "index.html"), "r", encoding="utf-8") as f:
            html_src = f.read()
        with open(os.path.join(repo_root, "app", "static", "js", "app.js"), "r", encoding="utf-8") as f:
            js_src = f.read()
        self.assertNotIn("Execution Nuances", html_src)
        self.assertIn("Post-Ride Fueling Guidance", html_src)
        for elem_id in ("debriefPillarFueling", "pillarFuelingStatus", "pillarFuelingChips", "pillarFuelingSummary"):
            self.assertIn(elem_id, html_src)
        self.assertIn("post_ride_fueling", js_src)
        self.assertIn("pillarFuelingStatus", js_src)


if __name__ == "__main__":
    unittest.main()
