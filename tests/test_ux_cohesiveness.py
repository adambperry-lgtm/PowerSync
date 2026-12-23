import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.database import init_db
from app.main import app
from tests.test_multi_user_isolation import ASGIClient


class TestUxCohesiveness(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        init_db()
        cls.base_dir = os.path.dirname(os.path.dirname(__file__))
        with open(os.path.join(cls.base_dir, "app", "static", "index.html"), encoding="utf-8") as f:
            cls.html = f.read()
        with open(os.path.join(cls.base_dir, "app", "static", "js", "app.js"), encoding="utf-8") as f:
            cls.js = f.read()
        with open(os.path.join(cls.base_dir, "app", "static", "css", "style.css"), encoding="utf-8") as f:
            cls.css = f.read()

    def test_01_auth_metadata_exposes_production_flags(self):
        """GET /api/auth/me and /api/auth/owner-status report is_production and email_login_enabled accurately."""
        client = ASGIClient(app)
        prod_headers = {"Host": "powersync.up.railway.app", "X-Forwarded-Proto": "https"}
        local_headers = {"Host": "localhost:8000"}

        me_prod = client.get("/api/auth/me", headers=prod_headers).json()
        self.assertTrue(me_prod["is_production"])
        self.assertFalse(me_prod["email_login_enabled"])

        owner_prod = client.get("/api/auth/owner-status", headers=prod_headers).json()
        self.assertTrue(owner_prod["is_production"])
        self.assertFalse(owner_prod["email_login_enabled"])

        me_local = client.get("/api/auth/me", headers=local_headers).json()
        self.assertFalse(me_local["is_production"])
        self.assertTrue(me_local["email_login_enabled"])

        owner_local = client.get("/api/auth/owner-status", headers=local_headers).json()
        self.assertFalse(owner_local["is_production"])
        self.assertTrue(owner_local["email_login_enabled"])

    def test_02_es_modules_exist_and_loaded_in_index(self):
        """All 5 zero-build ES modules exist under app/static/js/modules/ and bootstrap.js loads before app.js."""
        modules_dir = os.path.join(self.base_dir, "app", "static", "js", "modules")
        for fname in ("core.js", "modal-toast.js", "tab-state.js", "ui-cohesion.js", "bootstrap.js"):
            self.assertTrue(os.path.isfile(os.path.join(modules_dir, fname)), f"Missing {fname}")

        self.assertIn('type="module" src="/static/js/modules/bootstrap.js', self.html)
        boot_idx = self.html.index("/static/js/modules/bootstrap.js")
        app_idx = self.html.index("/static/js/app.js")
        self.assertLess(boot_idx, app_idx)

    def test_03_ux_cohesion_html_elements_and_no_hardcoded_360_prompt(self):
        """Verify Today at a Glance strip, Unified Sync pill, Contextual Ask Coach triggers, and auth IDs exist."""
        required_ids = [
            'id="todayGlanceStrip"',
            'id="glanceRecoveryBadge"',
            'id="glanceDurationSelect"',
            'id="btnGlanceModeToggle"',
            'id="btnGlancePushZwift"',
            'id="btnGlanceAskCoach"',
            'id="btnQuickSyncAll"',
            'id="btnDropdownSyncAll"',
            'id="connectionsSyncFreshnessHint"',
            'id="btnBriefingAskCoach"',
            'id="btnSpiderwebAskCoach"',
            'id="gateSandboxSection"',
            'id="authQuickAthletesCard"',
            'id="authGoogleOptionalLabel"',
        ]
        for marker in required_ids:
            self.assertIn(marker, self.html, f"Missing {marker} in index.html")

        self.assertNotIn("toward my 360 goal", self.html)

    def test_04_app_js_wires_cohesion_controllers_and_hash_history(self):
        """Verify app.js wires cross-tab invalidation, unified sync, contextual coach, auth surface, and #history."""
        for token in (
            "function invalidateCrossTabCaches",
            "function runUnifiedSyncAll",
            "function openCoachChatWithPrompt",
            "applyProductionAuthSurface",
            "resolveInitialMainView",
            "parseHashToMainView",
            "tabStateManager",
            "btnRideInspectorAskCoach",
            "btnSpiderwebAxisAskCoach",
            "popstate",
        ):
            self.assertIn(token, self.js, f"Missing {token} in app.js")

        # Ensure v3 palette invariants remain clean
        self.assertNotIn("#0052FF", self.css)
        self.assertNotIn("#FF5E00", self.css)
        self.assertNotIn('[data-theme="dark"] {', self.css)


if __name__ == "__main__":
    unittest.main()
