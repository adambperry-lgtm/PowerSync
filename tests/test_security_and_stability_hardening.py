import os
import sys
import unittest
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.database import (
    init_db,
    get_db_connection,
    set_setting,
    get_setting,
    create_session,
    create_or_get_google_user,
    save_oauth_state,
    set_current_user_context,
    DEFAULT_USER_ID,
    GUEST_USER_ID,
)
from app.main import app
from tests.test_multi_user_isolation import ASGIClient


class TestSecurityAndStabilityHardening(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        init_db()

    def test_01_x_user_id_header_impersonation_blocked(self):
        """Unauthenticated requests supplying X-User-Id / X-Athlete-Id must stay isolated as usr_guest."""
        client = ASGIClient(app)
        me = client.get("/api/auth/me", headers={"X-User-Id": DEFAULT_USER_ID}).json()
        self.assertTrue(me["is_guest"])
        self.assertEqual(me["id"], GUEST_USER_ID)

        settings_res = client.get("/api/settings", headers={"X-Athlete-Id": DEFAULT_USER_ID})
        self.assertEqual(settings_res.status_code, 401)

    def test_02_production_email_login_protects_owner_and_google_accounts(self):
        """In production, passwordless email-login cannot claim primary or hijack Google-linked/owner accounts."""
        prod_headers = {"Host": "powersync.up.railway.app", "X-Forwarded-Proto": "https"}

        # Ensure owner is locked and Google-linked
        create_or_get_google_user(
            email="protected.owner@example.com",
            name="Protected Owner",
            picture="https://example.com/p.png",
            google_id="gid_protected_owner_test",
        )
        set_setting("primary_owner_email", "protected.owner@example.com", user_id=DEFAULT_USER_ID)

        client = ASGIClient(app)
        # 1. Attempting to hijack owner via email-login in production -> 403
        r_hijack = client.post(
            "/api/auth/email-login",
            json={"email": "protected.owner@example.com"},
            headers=prod_headers,
        )
        self.assertEqual(r_hijack.status_code, 403)

        # 2. Attempting to claim_primary anonymously in production -> 403
        r_claim = client.post(
            "/api/auth/email-login",
            json={"email": "attacker@example.com", "claim_primary": True},
            headers=prod_headers,
        )
        self.assertEqual(r_claim.status_code, 403)

    def test_03_oauth_callbacks_require_valid_state_and_block_guests(self):
        """OAuth callbacks must reject missing/invalid state and never link tokens to usr_guest."""
        client = ASGIClient(app)

        r_google = client.get("/api/auth/google/callback?code=abc&state=forged_state")
        self.assertEqual(r_google.status_code, 302)
        self.assertIn("auth_error=", r_google.headers.get("location", ""))

        r_strava = client.get("/api/auth/strava/callback?code=abc&state=forged_state")
        self.assertEqual(r_strava.status_code, 302)
        self.assertIn("auth_error=", r_strava.headers.get("location", ""))

        r_whoop = client.get("/api/auth/whoop/callback?code=abc")
        self.assertEqual(r_whoop.status_code, 302)
        self.assertIn("auth_error=", r_whoop.headers.get("location", ""))

        # Guest attempting strava/login is redirected with auth_error
        r_strava_login = client.get("/api/auth/strava/login")
        self.assertEqual(r_strava_login.status_code, 302)
        self.assertIn("auth_error=", r_strava_login.headers.get("location", ""))

    def test_04_whoop_sync_does_not_mirror_into_guest(self):
        """Saving or syncing Whoop data for usr_default must never copy tokens or metrics to usr_guest."""
        from app.services.whoop_service import exchange_whoop_code, get_trailing_whoop_stats

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"access_token": "secret_owner_whoop", "refresh_token": "ref_123"}

        set_setting("whoop_client_id", "cid_123", user_id=DEFAULT_USER_ID)
        set_setting("whoop_client_secret", "csec_123", user_id=DEFAULT_USER_ID)

        with patch("app.services.whoop_service.requests.post", return_value=mock_resp):
            res = exchange_whoop_code("code_1", "https://example.com/cb", user_id=DEFAULT_USER_ID)
            self.assertTrue(res.get("success"))

        self.assertIsNone(get_setting("whoop_tokens", None, user_id=GUEST_USER_ID))
        guest_stats = get_trailing_whoop_stats(days=7, user_id=GUEST_USER_ID)
        self.assertEqual(guest_stats["days_analyzed"], 0)

    def test_05_spiderweb_streams_endpoints_no_typeerror(self):
        """GET /api/power/spiderweb/streams/status and POST /sync must not raise TypeError."""
        token = create_session(DEFAULT_USER_ID)
        client = ASGIClient(app)
        headers = {"Authorization": f"Bearer {token}"}

        r_status = client.get("/api/power/spiderweb/streams/status", headers=headers)
        self.assertEqual(r_status.status_code, 200)
        self.assertIn("pct_complete", r_status.json())

        r_sync = client.post("/api/power/spiderweb/streams/sync", headers=headers)
        self.assertEqual(r_sync.status_code, 200)
        self.assertIn("started", r_sync.json())

    def test_06_push_to_intervals_icu_preserves_next_day_workout(self):
        """Pushing today's workout to Intervals.icu must never delete a scheduled workout on tomorrow's date."""
        from app.services.zwift_service import push_to_intervals_icu

        calls = []

        def fake_get(url, **kwargs):
            calls.append(("GET", url))
            m = MagicMock()
            m.status_code = 200
            m.json.return_value = []
            return m

        def fake_post(url, **kwargs):
            calls.append(("POST", url))
            m = MagicMock()
            m.status_code = 201
            m.json.return_value = {"id": 98765}
            return m

        def fake_delete(url, **kwargs):
            calls.append(("DELETE", url))
            m = MagicMock()
            m.status_code = 200
            return m

        workout = {
            "title": "Sweet Spot 3x10",
            "duration_minutes": 45,
            "intervals": [
                {"type": "Warmup", "duration_sec": 600, "power_low_pct": 50, "power_high_pct": 70},
                {"type": "SteadyState", "duration_sec": 1800, "power_pct": 88},
                {"type": "Cooldown", "duration_sec": 300, "power_low_pct": 60, "power_high_pct": 45},
            ],
        }

        with patch("app.services.zwift_service.requests.get", side_effect=fake_get), \
             patch("app.services.zwift_service.requests.post", side_effect=fake_post), \
             patch("app.services.zwift_service.requests.delete", side_effect=fake_delete):
            res = push_to_intervals_icu("i12345", "valid_api_key_xyz", workout, target_date="2026-12-22", ftp=250)

        self.assertTrue(res["success"])
        self.assertFalse(any(method == "DELETE" for method, _ in calls))
        self.assertFalse(any("2026-12-23" in url for _, url in calls))

    def test_07_nullable_whoop_recovery_does_not_crash_workouts_or_fueling(self):
        """A pending Whoop row with recovery_score=NULL must not crash fueling/custom/outdoor endpoints."""
        uid = "usr_null_whoop_test"
        conn = get_db_connection()
        conn.execute(
            "INSERT OR IGNORE INTO users (id, email, name, picture) VALUES (?, ?, ?, '')",
            (uid, f"{uid}@powersync.test", "Null Whoop Rider"),
        )
        conn.execute("DELETE FROM whoop_metrics WHERE user_id = ?", (uid,))
        conn.execute(
            """
            INSERT INTO whoop_metrics (user_id, date, recovery_score, hrv_rmssd, day_strain)
            VALUES (?, '2026-12-22', NULL, NULL, 4.2)
            """,
            (uid,),
        )
        conn.commit()
        conn.close()

        token = create_session(uid)
        client = ASGIClient(app)
        headers = {"Authorization": f"Bearer {token}"}

        r_fuel = client.post("/api/workouts/fueling-plan", json={"duration_min": 60}, headers=headers)
        self.assertEqual(r_fuel.status_code, 200)
        self.assertIn("target_rates", r_fuel.json())

        r_custom = client.post(
            "/api/workouts/replace-custom",
            json={"title": "Test Ride", "distance_miles": 30, "duration_min": 90},
            headers=headers,
        )
        self.assertEqual(r_custom.status_code, 200)
        self.assertTrue(r_custom.json()["success"])

    def test_08_login_wyze_defaults_to_saved_settings(self):
        """Calling login_wyze(user_id=uid) with no credential args should read saved settings instead of raising TypeError."""
        from app.services.wyze_service import login_wyze

        uid = "usr_wyze_default_test"
        set_setting("wyze_email", "", user_id=uid)
        res = login_wyze(user_id=uid)
        self.assertFalse(res["success"])
        self.assertIn("required", res["error"].lower())

    def test_09_sqlite_wal_and_hot_indexes_present(self):
        """SQLite must run in WAL mode with composite indexes on strava_activities, workouts, and target_plans."""
        conn = get_db_connection()
        mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
        indexes = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()
        }
        conn.close()

        self.assertEqual(mode.lower(), "wal")
        self.assertIn("idx_strava_activities_user_start", indexes)
        self.assertIn("idx_workouts_user_date_status", indexes)
        self.assertIn("idx_target_plans_user_active_date", indexes)

    def test_10_guest_blocked_from_chat_plans_and_ai_generation(self):
        """Unauthenticated usr_guest must receive 401 on AI chat, plan mutations, and archive AI generation."""
        from fastapi.testclient import TestClient

        client = TestClient(app)

        self.assertEqual(client.post("/api/chat", json={"message": "Hi"}).status_code, 401)
        self.assertEqual(client.post("/api/chat/stream", json={"message": "Hi"}).status_code, 401)
        self.assertEqual(client.delete("/api/chat/history").status_code, 401)
        self.assertEqual(
            client.post("/api/plans", json={"title": "Test Ride", "target_date": "2026-12-25"}).status_code,
            401,
        )
        self.assertEqual(client.post("/api/plans/clear").status_code, 401)
        self.assertEqual(
            client.post("/api/workouts/archive/generate-ai", json={"prompt": "45m sweet spot"}).status_code,
            401,
        )

    def test_11_settings_bounds_and_zero_ftp_protection(self):
        """POST /api/settings must reject zero/invalid physiological values, and services must clamp FTP/CP."""
        from app.services.fueling_service import generate_fueling_plan
        from app.services.strain_model_service import calculate_intervals_strain

        token = create_session(DEFAULT_USER_ID)
        client = ASGIClient(app)
        headers = {"Authorization": f"Bearer {token}"}

        self.assertEqual(client.post("/api/settings", json={"athlete_ftp": 0}, headers=headers).status_code, 422)
        self.assertEqual(client.post("/api/settings", json={"athlete_w_prime_kj": 0}, headers=headers).status_code, 422)
        self.assertEqual(client.post("/api/settings", json={"athlete_max_hr": 50}, headers=headers).status_code, 422)

        # Direct service calls with invalid 0 inputs must not ZeroDivisionError
        fuel = generate_fueling_plan(duration_min=60, avg_power_watts=180, ftp=0)
        self.assertIn("target_rates", fuel)
        strain = calculate_intervals_strain(
            [{"type": "SteadyState", "duration_sec": 600, "power_pct": 85}],
            ftp=0,
            w_prime_kj=0,
            peak_power_watts=0,
        )
        self.assertGreaterEqual(strain["total_xss"], 0)

    def test_12_gpx_xxe_and_size_cap_and_apple_health_limit(self):
        """GPX parser must reject DOCTYPE/ENTITY declarations and >5MB files; Apple Health must reject >10MB."""
        from app.services.plan_service import parse_gpx_content

        xxe_res = parse_gpx_content('<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe "bad">]><gpx></gpx>')
        self.assertFalse(xxe_res["success"])
        self.assertIn("XML declaration", xxe_res["error"])

        big_res = parse_gpx_content("<gpx>" + "a" * (5 * 1024 * 1024 + 10) + "</gpx>")
        self.assertFalse(big_res["success"])
        self.assertIn("5 MB", big_res["error"])

        client = ASGIClient(app)
        r_big = client.post(
            "/api/apple-health/ingest",
            json={"data": {}},
            headers={"Content-Length": str(11 * 1024 * 1024)},
        )
        self.assertEqual(r_big.status_code, 413)

    def test_13_get_app_base_url_rejects_malformed_host(self):
        """get_app_base_url must sanitize/reject injected Host headers."""
        from types import SimpleNamespace
        from app.routers.auth import get_app_base_url

        req = SimpleNamespace(
            headers={"host": "evil.com/path?x=1, another.com", "x-forwarded-proto": "https"},
            base_url=SimpleNamespace(netloc="localhost:8000"),
        )
        with patch.dict(os.environ, {"APP_BASE_URL": "", "RAILWAY_PUBLIC_DOMAIN": "", "RENDER_EXTERNAL_HOSTNAME": ""}, clear=False):
            url = get_app_base_url(req)
        self.assertNotIn("evil.com", url)
        self.assertTrue(url.endswith("://localhost:8000"))

    def test_14_production_single_owner_lockdown(self):
        """In production, email-login/dev-login are disabled and Google OAuth rejects non-owner emails."""
        from fastapi.testclient import TestClient

        prod_headers = {"Host": "powersync.up.railway.app", "X-Forwarded-Proto": "https"}
        set_setting("primary_owner_email", "protected.owner@example.com", user_id=DEFAULT_USER_ID)
        set_setting("google_client_id", "gid_client", user_id=DEFAULT_USER_ID)
        set_setting("google_client_secret", "gsec_client", user_id=DEFAULT_USER_ID)

        client = TestClient(app)

        # Even a random non-owner email is blocked in production
        r_email = client.post(
            "/api/auth/email-login",
            json={"email": "random.stranger@example.com"},
            headers=prod_headers,
        )
        self.assertEqual(r_email.status_code, 403)

        r_dev = client.post(
            "/api/auth/dev-login",
            json={"email": "random.stranger@example.com"},
            headers=prod_headers,
        )
        self.assertEqual(r_dev.status_code, 403)

        # Google OAuth callback in production rejects a non-owner Google account
        state = "test_prod_google_state_stranger"
        save_oauth_state(state, GUEST_USER_ID, "google")

        mock_tok = MagicMock(status_code=200)
        mock_tok.json.return_value = {"access_token": "tok_stranger"}
        mock_info = MagicMock(status_code=200)
        mock_info.json.return_value = {
            "sub": "google_stranger_999",
            "email": "stranger@gmail.com",
            "name": "Stranger",
            "picture": "",
        }

        with patch("app.routers.auth.requests.post", return_value=mock_tok), \
             patch("app.routers.auth.requests.get", return_value=mock_info):
            r_cb = client.get(
                f"/api/auth/google/callback?code=xyz&state={state}",
                headers=prod_headers,
                follow_redirects=False,
            )
        self.assertEqual(r_cb.status_code, 302)
        self.assertIn("auth_error=", r_cb.headers.get("location", ""))
        self.assertNotIn("powersync_session", r_cb.headers.get("set-cookie", ""))

    def test_15_guest_blocked_from_power_and_workout_mutations(self):
        """Unauthenticated usr_guest must receive 401 on power goal/block resets and workout write routes."""
        from fastapi.testclient import TestClient

        client = TestClient(app)

        self.assertEqual(client.post("/api/power/spiderweb/goal", json={"target_title": "Test"}).status_code, 401)
        self.assertEqual(client.delete("/api/power/spiderweb/goal").status_code, 401)
        self.assertEqual(client.post("/api/power/program/reset-block", json={"block_weeks": 8}).status_code, 401)
        self.assertEqual(client.post("/api/program/reset-block", json={"block_weeks": 8}).status_code, 401)
        self.assertEqual(client.post("/api/workouts/select", json={"option_id": "workout_primary"}).status_code, 401)
        self.assertEqual(
            client.post("/api/workouts/replace-custom", json={"title": "Test", "duration_min": 60}).status_code,
            401,
        )
        self.assertEqual(client.post("/api/workouts/push-intervals-icu", json={}).status_code, 401)
        self.assertEqual(client.post("/api/workouts/select-outdoor", json={"ride_id": "123"}).status_code, 401)


if __name__ == "__main__":
    unittest.main()
