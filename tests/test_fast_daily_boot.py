import os
import sys
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.database import (
    init_db,
    create_session,
    get_current_user_id,
    get_db_connection,
    set_setting,
)
from app.main import app
from tests.test_multi_user_isolation import ASGIClient

TEST_UID = "usr_fast_boot_test"


class TestFastDailyTrainingBoot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        init_db()
        conn = get_db_connection()
        c = conn.cursor()
        c.execute(
            """
            INSERT OR IGNORE INTO users (id, email, name)
            VALUES (?, 'fastboot@example.com', 'Fast Boot Athlete')
            """,
            (TEST_UID,),
        )
        conn.commit()
        conn.close()
        cls.session_token = create_session(TEST_UID)

    def setUp(self):
        set_setting("athlete_ftp", 285, user_id=TEST_UID)
        set_setting("whoop_tokens", {"access_token": "tok_w"}, user_id=TEST_UID)
        set_setting("strava_tokens", {"access_token": "tok_s"}, user_id=TEST_UID)
        set_setting("wyze_tokens", {"access_token": "tok_wyze"}, user_id=TEST_UID)
        set_setting("last_whoop_sync_timestamp", 0.0, user_id=TEST_UID)
        set_setting("last_strava_sync_timestamp", 0.0, user_id=TEST_UID)
        set_setting("last_wyze_sync_timestamp", 0.0, user_id=TEST_UID)

        conn = get_db_connection()
        c = conn.cursor()
        c.execute("DELETE FROM whoop_metrics WHERE user_id = ?", (TEST_UID,))
        c.execute("DELETE FROM strava_activities WHERE user_id = ?", (TEST_UID,))
        c.execute(
            """
            INSERT INTO whoop_metrics (
                user_id, date, recovery_score, hrv_rmssd, resting_heart_rate,
                sleep_performance, sleep_duration_hours, day_strain
            ) VALUES (?, '2026-12-06', 84, 68.0, 49, 91, 7.8, 12.1)
            """,
            (TEST_UID,),
        )
        c.execute(
            """
            INSERT INTO strava_activities (
                user_id, id, name, sport_type, start_date, moving_time_sec, distance_meters,
                total_elevation_gain, average_watts, weighted_average_watts,
                average_heartrate, max_heartrate, suffer_score, kilojoules, raw_json
            ) VALUES (
                ?, 'act_fast_1', 'Tempo Base', 'Ride',
                '2026-12-06T12:00:00Z', 3600, 35000, 420, 215, 228, 142, 168, 72, 774, '{}'
            )
            """,
            (TEST_UID,),
        )
        conn.commit()
        conn.close()

    def _authed_client(self):
        client = ASGIClient(app)
        client.cookies["powersync_session"] = self.session_token
        return client

    def test_fast_mode_skips_long_term_analysis_and_wyze_and_parallelizes_syncs(self):
        """GET /api/dashboard?fast=1 skips Spiderweb, FTP readiness & Wyze live sync, and parallelizes Whoop+Strava."""
        seen_threads = {}
        seen_uids = {}
        barrier = threading.Barrier(2, timeout=2.0)

        def fake_whoop_sync(user_id=None):
            seen_threads["whoop"] = threading.get_ident()
            seen_uids["whoop"] = get_current_user_id()
            barrier.wait()
            return {"success": True}

        def fake_strava_sync(limit=15, user_id=None):
            seen_threads["strava"] = threading.get_ident()
            seen_uids["strava"] = get_current_user_id()
            barrier.wait()
            return [{"id": "act_fast_1"}]

        with (
            patch("app.services.whoop_service.fetch_latest_whoop_metrics", side_effect=fake_whoop_sync) as mock_whoop,
            patch("app.services.strava_service.fetch_recent_strava_activities", side_effect=fake_strava_sync) as mock_strava,
            patch("app.services.wyze_service.fetch_latest_wyze_scale_data") as mock_wyze,
            patch("app.services.power_profile_service.get_power_spiderweb_profile") as mock_spiderweb,
            patch("app.services.ftp_test_service.evaluate_ftp_test_readiness") as mock_ftp_readiness,
        ):
            client = self._authed_client()
            res = client.get("/api/dashboard?fast=1")
            self.assertEqual(res.status_code, 200)
            data = res.json()

            # Non-Daily-Training work must be skipped in fast mode
            mock_wyze.assert_not_called()
            mock_spiderweb.assert_not_called()
            mock_ftp_readiness.assert_not_called()
            self.assertIsNone(data["power_spiderweb"])
            self.assertIsNone(data["ftp_test_readiness"])

            # Whoop & Strava syncs both ran concurrently with isolated per-thread user context
            mock_whoop.assert_called_once()
            mock_strava.assert_called_once()
            self.assertNotEqual(seen_threads["whoop"], seen_threads["strava"])
            self.assertEqual(seen_uids["whoop"], TEST_UID)
            self.assertEqual(seen_uids["strava"], TEST_UID)

            # sync_meta informs frontend that fast boot ran and synced live telemetry
            self.assertEqual(
                data["sync_meta"],
                {"fast": True, "whoop_synced": True, "strava_synced": True},
            )

            # All Daily Training payload sections remain intact
            self.assertEqual(data["athlete"]["ftp"], 285)
            self.assertIsNotNone(data["whoop"])
            self.assertIsNotNone(data["strava"])
            self.assertIsNotNone(data["program"])
            self.assertIsNotNone(data["integrations"])
            self.assertIn("wyze_scale", data)

    def test_full_mode_computes_long_term_analysis_and_wyze(self):
        """Default GET /api/dashboard (fast=False) computes Power Spiderweb, FTP readiness, and Wyze cloud sync."""
        now_ts = time.time()
        set_setting("last_whoop_sync_timestamp", now_ts, user_id=TEST_UID)
        set_setting("last_strava_sync_timestamp", now_ts, user_id=TEST_UID)

        with (
            patch("app.services.whoop_service.fetch_latest_whoop_metrics", return_value={"success": True}),
            patch("app.services.strava_service.fetch_recent_strava_activities", return_value=[]),
            patch("app.services.wyze_service.fetch_latest_wyze_scale_data", return_value={"success": True}) as mock_wyze,
            patch(
                "app.services.power_profile_service.get_power_spiderweb_profile",
                return_value={"axes": [{"label": "FTP", "score": 80}]},
            ) as mock_spiderweb,
            patch(
                "app.services.ftp_test_service.evaluate_ftp_test_readiness",
                return_value={"should_recommend": False},
            ) as mock_ftp_readiness,
        ):
            client = self._authed_client()
            res = client.get("/api/dashboard")
            self.assertEqual(res.status_code, 200)
            data = res.json()

            mock_wyze.assert_called_once()
            self.assertGreaterEqual(mock_spiderweb.call_count, 1)
            mock_ftp_readiness.assert_called_once()
            self.assertFalse(data["sync_meta"]["fast"])
            self.assertEqual(data["power_spiderweb"], {"axes": [{"label": "FTP", "score": 80}]})
            self.assertEqual(data["ftp_test_readiness"], {"should_recommend": False})


if __name__ == "__main__":
    unittest.main()
