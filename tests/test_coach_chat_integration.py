import datetime
import json
from unittest.mock import patch

from app.database import (
    init_db,
    set_current_user_context,
    set_setting,
    save_scheduled_workout,
    save_coach_chat_message,
    get_db_connection,
    get_athlete_date,
)
from app.services.coach_chat_service import (
    compile_athlete_context,
    build_system_prompt,
    handle_coach_chat,
    distill_conversation_memory,
    generate_sports_science_fallback_response,
)


def _setup_test_user(uid: str = "usr_chat_integ_test"):
    init_db()
    set_current_user_context(uid)
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("DELETE FROM whoop_metrics WHERE user_id = ?", (uid,))
    c.execute("DELETE FROM workouts WHERE user_id = ?", (uid,))
    c.execute("DELETE FROM coach_chat_messages WHERE user_id = ?", (uid,))
    c.execute("DELETE FROM coach_conversation_memory WHERE user_id = ?", (uid,))
    conn.commit()
    conn.close()
    set_setting("travel_recovery_week_active", False, user_id=uid)
    set_setting("coach_forecast_plan", {}, user_id=uid)
    set_setting("coach_upcoming_plans", {}, user_id=uid)
    set_setting("gemini_api_key", "", user_id=uid)
    return uid


def test_compile_context_aligns_with_core_agent_and_live_recovery():
    uid = _setup_test_user()
    today_iso = get_athlete_date(uid).isoformat()
    tomorrow_iso = (get_athlete_date(uid) + datetime.timedelta(days=1)).isoformat()

    # Seed today's Whoop recovery = 68% (Green) and yesterday = 45% (Yellow)
    yesterday_iso = (get_athlete_date(uid) - datetime.timedelta(days=1)).isoformat()
    conn = get_db_connection()
    c = conn.cursor()
    c.execute(
        "INSERT INTO whoop_metrics (user_id, date, recovery_score, hrv_rmssd, resting_heart_rate, sleep_performance, sleep_duration_hours, day_strain) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (uid, yesterday_iso, 45, 42.0, 56, 72, 6.4, 14.2),
    )
    c.execute(
        "INSERT INTO whoop_metrics (user_id, date, recovery_score, hrv_rmssd, resting_heart_rate, sleep_performance, sleep_duration_hours, day_strain) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (uid, today_iso, 68, 61.5, 50, 88, 7.8, 3.1),
    )
    conn.commit()
    conn.close()

    # Seed today's core-prescribed workout in SQLite (simulating cold in-memory cache)
    save_scheduled_workout(
        {
            "id": "workout_primary",
            "title": "45-Min Threshold Over-Unders",
            "focus_area": "Threshold",
            "duration_minutes": 45,
            "estimated_tss": 58,
            "intervals": [],
        },
        today_iso,
        user_id=uid,
    )
    set_setting(
        "coach_forecast_plan",
        {
            today_iso: {
                "date": today_iso,
                "day_name": "Monday",
                "title": "45-Min Threshold Over-Unders",
                "focus": "Threshold",
                "duration_min": 45,
                "estimated_tss": 58,
                "is_default_rest": False,
                "is_travel_recovery": False,
                "projected_recovery": 68,
            },
            tomorrow_iso: {
                "date": tomorrow_iso,
                "day_name": "Tuesday",
                "title": "40-Min Tempo Cruise",
                "focus": "Tempo",
                "duration_min": 40,
                "estimated_tss": 44,
                "is_default_rest": False,
                "is_travel_recovery": False,
                "projected_recovery": 72,
            },
        },
        user_id=uid,
    )

    from app.routers.workouts import USER_WORKOUT_CACHE, USER_OPTIONS_CACHE
    USER_WORKOUT_CACHE.pop(uid, None)
    USER_OPTIONS_CACHE.pop(uid, None)

    with patch("app.services.whoop_service.fetch_latest_whoop_metrics", return_value={"success": False}):
        snapshot = compile_athlete_context()

    assert snapshot["athlete_today_date"] == today_iso
    assert snapshot["tomorrow_date"] == tomorrow_iso
    assert snapshot["travel_recovery_week_active"] is False
    assert snapshot["whoop_readiness_today"]["recovery_score_pct"] == 68
    assert snapshot["whoop_readiness_today"]["recovery_zone"] == "Green (Ready)"
    assert snapshot["today_prescribed_workout"]["title"] == "45-Min Threshold Over-Unders"
    assert snapshot["today_prescribed_workout"]["duration_minutes"] == 45
    assert len(snapshot["upcoming_3_day_forecast"]) == 2
    assert snapshot["upcoming_3_day_forecast"][1]["title"] == "40-Min Tempo Cruise"


def test_system_prompt_enforces_core_alignment_and_no_unsolicited_pitch():
    uid = _setup_test_user()
    today_iso = get_athlete_date(uid).isoformat()
    snapshot = {
        "athlete_today_date": today_iso,
        "tomorrow_date": (get_athlete_date(uid) + datetime.timedelta(days=1)).isoformat(),
        "travel_recovery_week_active": False,
        "whoop_readiness_today": {"recovery_score_pct": 68},
        "today_prescribed_workout": {"title": "45-Min Threshold Over-Unders", "duration_minutes": 45},
        "upcoming_3_day_forecast": [],
    }
    prompt = build_system_prompt(snapshot)
    assert "ONE INTEGRATED COACHING APP" in prompt
    assert "LIVE SNAPSHOT IS THE SINGLE SOURCE OF TRUTH" in prompt
    assert "do NOT tack on an unsolicited workout proposal" in prompt


def test_prior_day_chat_history_is_date_tagged_for_gemini():
    uid = _setup_test_user()
    today_iso = get_athlete_date(uid).isoformat()
    yesterday_iso = (get_athlete_date(uid) - datetime.timedelta(days=1)).isoformat()

    # Insert an old message from yesterday with stale 45% recovery & travel mention
    conn = get_db_connection()
    c = conn.cursor()
    c.execute(
        "INSERT INTO coach_chat_messages (user_id, role, content, created_at) VALUES (?, ?, ?, ?)",
        (uid, "user", "Tomorrow is a travel day and my recovery is 45%", f"{yesterday_iso} 09:00:00"),
    )
    conn.commit()
    conn.close()

    set_setting("gemini_api_key", "AIzaFakeKeyForUnitTest12345678901234567", user_id=uid)
    captured = {}

    def fake_gemini(api_key, system_instruction, history, user_message, user_id=None):
        captured["history"] = history
        return "Your week looks solid with 68% recovery today.", []

    with patch("app.services.coach_chat_service.call_gemini_api", side_effect=fake_gemini), \
         patch("app.services.coach_chat_service.compile_athlete_context", return_value={
             "athlete_today_date": today_iso,
             "tomorrow_date": (get_athlete_date(uid) + datetime.timedelta(days=1)).isoformat(),
             "travel_recovery_week_active": False,
             "athlete": {"ftp_watts": 250},
             "whoop_readiness_today": {"recovery_score_pct": 68, "hrv_rmssd_ms": 60, "day_strain_today": 2.0},
             "today_prescribed_workout": {"title": "45-Min Threshold Over-Unders", "duration_minutes": 45, "estimated_tss": 58},
             "training_load_strava": {"recent_rides": []},
         }):
        res = handle_coach_chat("Analyze my last week of riding")

    assert res["success"] is True
    assert captured["history"][0]["text"].startswith(f"[Message from {yesterday_iso}]:")


def test_memory_fallback_anchors_dates_and_skips_undated_travel_chatter():
    msgs = [
        {"role": "user", "content": "Tomorrow is a travel day and my recovery is 45%", "created_at": "2026-11-24 10:00:00"},
        {"role": "user", "content": "I prefer indoor trainer sessions on Tuesday mornings", "created_at": "2026-11-24 10:05:00"},
    ]
    mem = distill_conversation_memory(msgs, {"summary": "", "key_facts": []}, api_key="", today_iso="2026-11-30")
    assert all("Tomorrow is a travel day" not in f for f in mem["key_facts"])
    assert any("[2026-11-24]" in f and "indoor" in f for f in mem["key_facts"])


def test_fallback_analyze_week_uses_live_stats_and_no_unsolicited_workout():
    snapshot = {
        "athlete": {"ftp_watts": 250},
        "whoop_readiness_today": {
            "recovery_score_pct": 68,
            "recovery_zone": "Green (Ready)",
            "hrv_rmssd_ms": 61.5,
            "day_strain_today": 3.1,
            "resting_hr_bpm": 50,
            "sleep_duration_hours": 7.8,
            "sleep_performance_pct": 88,
        },
        "today_prescribed_workout": {
            "title": "45-Min Threshold Over-Unders",
            "duration_minutes": 45,
            "estimated_tss": 58,
        },
        "training_load_strava": {
            "trailing_7d_hours": 6.5,
            "trailing_7d_distance_miles": 112.4,
            "trailing_7d_tss": 340,
            "recent_rides": [
                {"date": "2026-11-29", "name": "Sunday Sweet Spot", "duration_min": 60, "distance_miles": 22.0, "normalized_power_watts": 218, "pct_ftp": 87, "tss": 75}
            ],
        },
    }
    reply = generate_sports_science_fallback_response("analyze my last week of riding", snapshot)
    assert "68%" in reply
    assert "6.5 hrs" in reply
    assert "112.4 mi" in reply
    assert "45-Min Threshold Over-Unders" in reply
    assert "Grease the Gears" not in reply
    assert "push" not in reply.lower()


def test_whoop_biometrics_timeline_labels_today_and_yesterday():
    uid = _setup_test_user()
    today_dt = get_athlete_date(uid)
    today_iso = today_dt.isoformat()
    yesterday_iso = (today_dt - datetime.timedelta(days=1)).isoformat()

    conn = get_db_connection()
    c = conn.cursor()
    c.execute(
        "INSERT INTO whoop_metrics (user_id, date, recovery_score, hrv_rmssd, resting_heart_rate, sleep_performance, sleep_duration_hours, day_strain) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (uid, yesterday_iso, 29, 32.0, 58, 65, 5.8, 15.4),
    )
    c.execute(
        "INSERT INTO whoop_metrics (user_id, date, recovery_score, hrv_rmssd, resting_heart_rate, sleep_performance, sleep_duration_hours, day_strain) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (uid, today_iso, 68, 61.5, 50, 88, 7.8, 3.1),
    )
    conn.commit()
    conn.close()

    from app.services.coach_tools import tool_get_whoop_biometrics_timeline
    res = tool_get_whoop_biometrics_timeline(days=7, user_id=uid)
    assert res["today_date"] == today_iso
    assert "ONE Whoop recovery score per calendar day" in res["timeline_semantics"]
    assert res["timeline"][0]["date"] == today_iso
    assert res["timeline"][0]["relative_day"] == "TODAY (this morning)"
    assert res["timeline"][0]["recovery_score_pct"] == 68
    assert res["timeline"][1]["date"] == yesterday_iso
    assert res["timeline"][1]["relative_day"] == "YESTERDAY (yesterday morning)"
    assert res["timeline"][1]["recovery_score_pct"] == 29

