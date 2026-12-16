from concurrent.futures import ThreadPoolExecutor
from fastapi import APIRouter, Request
import datetime
from app.database import (
    get_setting, set_setting, get_db_connection, get_current_user_id,
    get_athlete_timezone_name, set_current_user_context, reset_current_user_context,
    set_current_timezone_context, reset_current_timezone_context,
    get_user_by_id, get_athlete_date, get_athlete_weight_kg, get_athlete_weight_lbs,
    get_enabled_connections
)
from app.services.mock_data import get_mock_whoop_data, get_mock_strava_activities, get_mock_weekly_stats
from app.services.program_service import get_current_program
from app.services.strain_model_service import get_coggan_power_zones

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])

@router.get("")
def get_dashboard_data(request: Request = None, fast: bool = False):
    uid = get_current_user_id()
    tz_name = get_athlete_timezone_name(uid)
    current_user = None
    if request and hasattr(request, "state"):
        current_user = getattr(request.state, "user", None)
    if not current_user:
        current_user = get_user_by_id(uid) or {}
    
    is_guest = (uid == "usr_guest" or current_user.get("is_guest", False))
    if is_guest:
        return {
            "authenticated": False,
            "user": {
                "id": "usr_guest",
                "email": "",
                "name": "Guest",
                "picture": "",
                "is_guest": True,
                "google_linked": False
            },
            "demo_mode": False,
            "athlete": {
                "ftp": 250,
                "max_hr": 185,
                "w_prime_kj": 20.0,
                "peak_power_watts": 1050,
                "weight_kg": 70.0,
                "weight_lbs": 154.3,
                "ftp_w_kg": 3.57,
                "power_zones": get_coggan_power_zones(250, 1050)
            },
            "integrations": {
                "whoop": {"connected": False, "auth_expired": False, "enabled": True},
                "strava": {"connected": False, "enabled": True},
                "wyze": {"connected": False, "auth_expired": False, "enabled": True},
                "apple_health": {"connected": False, "has_records": False, "enabled": True},
                "gemini": {"configured": False, "enabled": True},
                "intervals_icu": {"configured": False, "enabled": True}
            },
            "wyze_scale": None,
            "apple_health": None,
            "program": None,
            "whoop": None,
            "day_config": None,
            "coaching_preferences": None,
            "power_spiderweb": None,
            "strava": {
                "weekly_stats": {},
                "strain_systems": {},
                "recent_activities": []
            }
        }
    
    enabled_conns = get_enabled_connections(user_id=uid)
    whoop_tokens = get_setting("whoop_tokens", None, user_id=uid) if enabled_conns["whoop"] else None
    strava_tokens = get_setting("strava_tokens", None, user_id=uid) if enabled_conns["strava"] else None
    wyze_tokens = get_setting("wyze_tokens", None, user_id=uid) if enabled_conns["wyze"] else None

    if enabled_conns["apple_health"]:
        try:
            from app.services.apple_health_service import get_apple_health_summary, get_latest_apple_health_as_recovery
            apple_health_summary = get_apple_health_summary(user_id=uid, limit=14)
        except Exception as e:
            print(f"[PowerSync] Apple Health summary error in dashboard: {e}")
            apple_health_summary = {"connected": False, "has_token": False, "has_records": False, "latest": None, "history": []}
            get_latest_apple_health_as_recovery = None
    else:
        apple_health_summary = {"connected": False, "has_token": False, "has_records": False, "latest": None, "history": []}
        get_latest_apple_health_as_recovery = None

    apple_health_connected = bool(enabled_conns["apple_health"] and apple_health_summary.get("connected"))
    
    # If athlete has connected real tokens or Apple Health records, demo_mode is always False
    demo_mode_setting = get_setting("demo_mode", False, user_id=uid)
    demo_mode = False if (whoop_tokens or strava_tokens or wyze_tokens or apple_health_summary.get("has_records")) else bool(demo_mode_setting)
    
    ftp = get_setting("athlete_ftp", 250, user_id=uid)
    max_hr = get_setting("athlete_max_hr", 185, user_id=uid)
    gemini_key = get_setting("gemini_api_key", "", user_id=uid) if enabled_conns["gemini"] else ""
    intervals_icu_key = get_setting("intervals_icu_api_key", "", user_id=uid) if enabled_conns["zwift"] else ""
    intervals_athlete_id = get_setting("intervals_athlete_id", "", user_id=uid) if enabled_conns["zwift"] else ""

    has_wyze_creds = bool(
        enabled_conns["wyze"]
        and get_setting("wyze_email", "", user_id=uid)
        and get_setting("wyze_password", "", user_id=uid)
        and get_setting("wyze_key_id", "", user_id=uid)
        and get_setting("wyze_api_key", "", user_id=uid)
    )
    has_wyze_token = bool(enabled_conns["wyze"] and wyze_tokens and isinstance(wyze_tokens, dict) and wyze_tokens.get("access_token"))

    # Auto-sync Wyze Smart Scale if enabled & connected and >15 min elapsed (skipped in fast Daily Training boot)
    wyze_auth_expired = False
    now_ts = datetime.datetime.now().timestamp()
    if (not fast) and enabled_conns["wyze"] and (has_wyze_token or has_wyze_creds):
        last_wyze_sync = float(get_setting("last_wyze_sync_timestamp", 0.0, user_id=uid) or 0.0)
        if (now_ts - last_wyze_sync) > 900:
            try:
                from app.services.wyze_service import fetch_latest_wyze_scale_data
                set_setting("last_wyze_sync_timestamp", now_ts, user_id=uid)
                wyze_res = fetch_latest_wyze_scale_data(user_id=uid)
                if wyze_res.get("auth_expired"):
                    wyze_auth_expired = True
            except Exception as e:
                print(f"[PowerSync] Wyze auto-sync error in dashboard: {e}")

    if enabled_conns["wyze"]:
        try:
            from app.services.wyze_service import get_wyze_scale_summary
            wyze_summary = get_wyze_scale_summary(user_id=uid, limit=14)
        except Exception as e:
            print(f"[PowerSync] Wyze summary error in dashboard: {e}")
            wyze_summary = {"connected": bool(has_wyze_token or has_wyze_creds), "latest": None, "history": []}
        wyze_connected = bool(has_wyze_token or has_wyze_creds or wyze_summary.get("connected"))
    else:
        wyze_summary = {"connected": False, "latest": None, "history": []}
        wyze_connected = False

    weight_kg = get_athlete_weight_kg(user_id=uid)
    weight_lbs = get_athlete_weight_lbs(user_id=uid)
    ftp_w_kg = round(float(ftp) / max(30.0, weight_kg), 2)

    # Read local Whoop & Strava tables first to determine which live syncs are actually needed
    from app.services.strava_service import (
        get_strava_trailing_stats,
        get_current_week_load_stats,
        fetch_recent_strava_activities,
        resolve_strava_local_start,
    )
    today_iso = get_athlete_date().isoformat()
    whoop_auth_expired = False
    whoop_synced_live = False
    strava_synced_live = False
    row = None
    whoop_tokens = get_setting("whoop_tokens", {}, user_id=uid) if enabled_conns["whoop"] else {}
    strava_tokens = get_setting("strava_tokens", {}, user_id=uid) if enabled_conns["strava"] else {}

    conn = get_db_connection()
    c = conn.cursor()
    if enabled_conns["whoop"]:
        c.execute("SELECT * FROM whoop_metrics WHERE user_id = ? AND recovery_score IS NOT NULL ORDER BY date DESC LIMIT 1", (uid,))
        row = c.fetchone()
        if not row:
            c.execute("SELECT * FROM whoop_metrics WHERE user_id = ? ORDER BY date DESC LIMIT 1", (uid,))
            row = c.fetchone()
    c.execute("SELECT * FROM strava_activities WHERE user_id = ? ORDER BY start_date DESC LIMIT 60", (uid,))
    rows = c.fetchall()
    conn.close()

    last_whoop_sync_key = "last_whoop_sync_timestamp"
    last_whoop_sync_time = float(get_setting(last_whoop_sync_key, 0.0, user_id=uid) or 0.0)
    needs_whoop_sync = False
    if enabled_conns["whoop"] and whoop_tokens:
        if not row or row["date"] != today_iso:
            needs_whoop_sync = True
        elif row["recovery_score"] is None or row["recovery_score"] < 0:
            needs_whoop_sync = True
        elif (now_ts - last_whoop_sync_time) > 120:
            needs_whoop_sync = True

    last_strava_sync_key = "last_strava_sync_timestamp"
    last_strava_sync_time = float(get_setting(last_strava_sync_key, 0.0, user_id=uid) or 0.0)
    needs_strava_sync = False
    if enabled_conns["strava"] and strava_tokens:
        has_today = any(
            (resolve_strava_local_start(dict(r), user_id=uid) or dict(r).get("start_date", "")).startswith(today_iso)
            for r in rows
        )
        if (not has_today) or (now_ts - last_strava_sync_time > 60):
            needs_strava_sync = True

    def _run_whoop_sync():
        u_tok = set_current_user_context(uid)
        t_tok = set_current_timezone_context(tz_name)
        try:
            from app.services.whoop_service import fetch_latest_whoop_metrics
            return fetch_latest_whoop_metrics(user_id=uid)
        except Exception as e:
            print(f"[PowerSync] Whoop auto-sync error in dashboard: {e}")
            return {}
        finally:
            reset_current_user_context(u_tok)
            reset_current_timezone_context(t_tok)

    def _run_strava_sync():
        u_tok = set_current_user_context(uid)
        t_tok = set_current_timezone_context(tz_name)
        try:
            return fetch_recent_strava_activities(limit=15, user_id=uid)
        except Exception:
            return None
        finally:
            reset_current_user_context(u_tok)
            reset_current_timezone_context(t_tok)

    whoop_sync_res = {}
    strava_sync_res = None
    if needs_whoop_sync and needs_strava_sync:
        with ThreadPoolExecutor(max_workers=2) as pool:
            f_whoop = pool.submit(_run_whoop_sync)
            f_strava = pool.submit(_run_strava_sync)
            whoop_sync_res = f_whoop.result() or {}
            strava_sync_res = f_strava.result()
    elif needs_whoop_sync:
        whoop_sync_res = _run_whoop_sync() or {}
    elif needs_strava_sync:
        strava_sync_res = _run_strava_sync()

    if needs_whoop_sync:
        if whoop_sync_res.get("success"):
            set_setting(last_whoop_sync_key, now_ts, user_id=uid)
            whoop_synced_live = True
        elif whoop_sync_res.get("auth_expired"):
            whoop_auth_expired = True

    if needs_strava_sync and strava_sync_res:
        set_setting(last_strava_sync_key, now_ts, user_id=uid)
        strava_synced_live = True

    today_strain_override = None
    if whoop_synced_live or strava_synced_live:
        conn = get_db_connection()
        c = conn.cursor()
        if whoop_synced_live:
            c.execute("SELECT * FROM whoop_metrics WHERE user_id = ? AND recovery_score IS NOT NULL ORDER BY date DESC LIMIT 1", (uid,))
            row = c.fetchone()
            if not row:
                c.execute("SELECT * FROM whoop_metrics WHERE user_id = ? ORDER BY date DESC LIMIT 1", (uid,))
                row = c.fetchone()
            if row and row["date"] != today_iso:
                c.execute("SELECT day_strain FROM whoop_metrics WHERE user_id = ? AND date = ?", (uid, today_iso))
                ts_row = c.fetchone()
                if ts_row and ts_row["day_strain"] is not None:
                    today_strain_override = float(ts_row["day_strain"])
        if strava_synced_live:
            c.execute("SELECT * FROM strava_activities WHERE user_id = ? ORDER BY start_date DESC LIMIT 60", (uid,))
            rows = c.fetchall()
        conn.close()
    elif row and row["date"] != today_iso:
        conn = get_db_connection()
        c = conn.cursor()
        c.execute("SELECT day_strain FROM whoop_metrics WHERE user_id = ? AND date = ?", (uid, today_iso))
        ts_row = c.fetchone()
        conn.close()
        if ts_row and ts_row["day_strain"] is not None:
            today_strain_override = float(ts_row["day_strain"])

    if row:
        from app.services.whoop_service import get_trailing_whoop_stats
        trailing_stats = get_trailing_whoop_stats(days=7, user_id=uid)
        is_today = (row["date"] == today_iso)
        rec_val = int(row["recovery_score"]) if row["recovery_score"] is not None else 50
        effective_day_strain = today_strain_override if today_strain_override is not None else (
            float(row["day_strain"]) if row["day_strain"] is not None else 0.0
        )
        whoop_data = {
            "date": row["date"],
            "is_today": is_today,
            "auth_expired": whoop_auth_expired,
            "recovery_score": rec_val,
            "recovery_zone": "green" if rec_val > 66 else ("yellow" if rec_val >= 34 else "red"),
            "hrv_rmssd": round(float(row["hrv_rmssd"]), 1) if row["hrv_rmssd"] is not None else 40.0,
            "resting_heart_rate": int(row["resting_heart_rate"]) if row["resting_heart_rate"] is not None else 60,
            "sleep_performance": int(row["sleep_performance"]) if row["sleep_performance"] is not None else 85,
            "sleep_duration_hours": round(float(row["sleep_duration_hours"]), 1) if row["sleep_duration_hours"] is not None else 7.5,
            "day_strain": round(effective_day_strain, 1),
            "trailing_7d_strain_avg": trailing_stats.get("trailing_7d_strain_avg", 0.0),
            "recent_weighted_strain": trailing_stats.get("recent_weighted_strain", 0.0),
            "yesterday_strain": trailing_stats.get("yesterday_strain", 0.0),
            "strain_profile": trailing_stats.get("strain_profile", "Evenly Distributed"),
            "trailing_7d_high_strain_days": trailing_stats.get("trailing_7d_high_strain_count", 0),
            "trailing_strains": trailing_stats.get("trailing_strains", []),
            "trends": {
                "hrv_vs_baseline": f"{round(float(row['hrv_rmssd']), 1)} ms" if row["hrv_rmssd"] is not None else "--",
                "rhr_vs_baseline": f"{int(row['resting_heart_rate'])} bpm" if row["resting_heart_rate"] is not None else "--",
                "sleep_consistency": "Synced Today" if is_today else f"Last: {row['date']}"
            }
        }
        whoop_connected = bool(whoop_tokens)
    else:
        whoop_data = get_mock_whoop_data()
        whoop_data["auth_expired"] = whoop_auth_expired
        whoop_connected = bool(whoop_tokens)

    if rows:
        activities = [dict(r) for r in rows]
    else:
        activities = get_mock_strava_activities()
    weekly_stats = get_strava_trailing_stats(activities=activities, days=7, user_id=uid)
    current_week_stats = get_current_week_load_stats(activities=activities, ftp=ftp, user_id=uid)
    strava_connected = bool(strava_tokens)

    from app.services.strain_model_service import calculate_trailing_strain_systems, calculate_activity_strain
    w_prime_kj = float(get_setting("athlete_w_prime_kj", 20.0))
    peak_power = int(get_setting("athlete_peak_power_watts", 1050))
    strain_systems = calculate_trailing_strain_systems(activities=activities, days=7, ftp=ftp)

    # Enrich all activities with 3-tier physiological strain and battery depletion
    enriched_activities = []
    for act in activities:
        act_copy = dict(act)
        if act_copy.get("id_str") is not None or act_copy.get("id") is not None:
            act_copy["id"] = str(act_copy.get("id_str") or act_copy.get("id") or "")
        local_start = resolve_strava_local_start(act_copy, user_id=uid)
        if local_start:
            act_copy["start_date"] = local_start
        act_strain = calculate_activity_strain(act_copy, ftp=ftp)
        act_copy["total_xss"] = act_strain.get("total_xss", 0.0)
        act_copy["low_xss"] = act_strain.get("low_xss", 0.0)
        act_copy["high_xss"] = act_strain.get("high_xss", 0.0)
        act_copy["peak_xss"] = act_strain.get("peak_xss", 0.0)
        act_copy["focus_duration"] = act_strain.get("focus_duration", "Endurance / Century (>1h Focus)")
        act_copy["battery_depleted_pct"] = act_strain.get("battery_depleted_pct", 0.0)
        act_copy["min_w_bal_pct"] = act_strain.get("min_w_bal_pct", 100.0)
        act_copy["strain_data"] = act_strain
        enriched_activities.append(act_copy)

    # Rolling 7-day trailing load (for fatigue decay & 7D workload tile)
    rolling_7d_tss = int(weekly_stats.get("total_tss", 0))
    rolling_7d_xss = int(round(float(
        strain_systems.get("total_xss")
        or strain_systems.get("trailing_7d", {}).get("total_xss", 0.0)
        or 0.0
    )))

    # Actual current calendar-week (Mon–today, inclusive) load (for weekly compliance & Week N pace)
    current_week_tss = int(current_week_stats.get("total_tss", 0))
    current_week_xss = int(current_week_stats.get("total_xss", 0))

    # Mirror rolling 7D XSS and attach separate current-week stats on weekly_stats
    weekly_stats["total_xss"] = rolling_7d_xss
    weekly_stats["low_xss"] = int(strain_systems.get("low_xss") or strain_systems.get("trailing_7d", {}).get("low_xss", 0.0))
    weekly_stats["high_xss"] = int(strain_systems.get("high_xss") or strain_systems.get("trailing_7d", {}).get("high_xss", 0.0))
    weekly_stats["peak_xss"] = int(strain_systems.get("peak_xss") or strain_systems.get("trailing_7d", {}).get("peak_xss", 0.0))
    weekly_stats["week_start"] = current_week_stats.get("week_start")
    weekly_stats["week_end"] = current_week_stats.get("week_end")
    weekly_stats["current_week_tss"] = current_week_tss
    weekly_stats["current_week_xss"] = current_week_xss
    weekly_stats["current_week_hours"] = current_week_stats.get("total_hours", 0.0)
    weekly_stats["current_week_distance_miles"] = current_week_stats.get("total_distance_miles", 0.0)
    weekly_stats["current_week_rides"] = current_week_stats.get("ride_count", 0)

    program_data = get_current_program(
        strava_weekly_tss=current_week_tss,
        strava_weekly_xss=current_week_xss,
        strain_systems=strain_systems,
        user_id=uid,
        rolling_7d_tss=rolling_7d_tss,
        rolling_7d_xss=rolling_7d_xss,
        week_start=current_week_stats.get("week_start"),
        week_end=current_week_stats.get("week_end"),
        current_week_rides=current_week_stats.get("ride_count", 0),
        skip_spiderweb_sync=fast,
    )

    from app.services.preferences_service import get_coaching_preferences, get_day_target_config
    coaching_prefs = get_coaching_preferences()
    day_config = get_day_target_config()

    is_guest = (uid == "usr_guest" or current_user.get("is_guest", False))

    power_spiderweb = None
    ftp_test_readiness = None
    if not fast:
        from app.services.power_profile_service import get_power_spiderweb_profile
        try:
            power_spiderweb = get_power_spiderweb_profile(user_id=uid, timeframe="30d")
        except Exception:
            power_spiderweb = None

        from app.services.ftp_test_service import evaluate_ftp_test_readiness
        try:
            ftp_whoop_data = None
            if row:
                ftp_whoop_data = {**whoop_data, "source": "whoop"}
            elif enabled_conns["apple_health"] and apple_health_summary.get("has_records") and get_latest_apple_health_as_recovery:
                ftp_whoop_data = get_latest_apple_health_as_recovery(user_id=uid)
            elif demo_mode:
                ftp_whoop_data = {**whoop_data, "source": "demo"}

            ftp_activities = enriched_activities if (rows or demo_mode) else []
            ftp_test_readiness = evaluate_ftp_test_readiness(
                user_id=uid,
                activities=ftp_activities,
                whoop_data=ftp_whoop_data,
                program_data=program_data,
            )
        except Exception:
            ftp_test_readiness = None

    return {
        "user": {
            "id": uid,
            "email": current_user.get("email", "athlete@powersync.local"),
            "name": current_user.get("name", "Primary Athlete"),
            "picture": current_user.get("picture", ""),
            "is_guest": is_guest,
            "google_linked": bool(current_user.get("google_id"))
        },
        "demo_mode": demo_mode,
        "sync_meta": {
            "fast": bool(fast),
            "whoop_synced": bool(whoop_synced_live),
            "strava_synced": bool(strava_synced_live),
        },
        "athlete": {
            "ftp": ftp,
            "max_hr": max_hr,
            "w_prime_kj": w_prime_kj,
            "peak_power_watts": peak_power,
            "weight_kg": weight_kg,
            "weight_lbs": weight_lbs,
            "ftp_w_kg": ftp_w_kg,
            "power_zones": get_coggan_power_zones(ftp, peak_power)
        },
        "integrations": {
            "whoop": {"connected": whoop_connected, "auth_expired": whoop_auth_expired, "enabled": enabled_conns["whoop"]},
            "strava": {"connected": strava_connected, "enabled": enabled_conns["strava"]},
            "wyze": {"connected": wyze_connected, "auth_expired": wyze_auth_expired, "enabled": enabled_conns["wyze"]},
            "apple_health": {"connected": apple_health_connected, "has_records": bool(apple_health_summary.get("has_records")), "enabled": enabled_conns["apple_health"]},
            "gemini": {"configured": bool(enabled_conns["gemini"] and gemini_key and "•" not in gemini_key), "enabled": enabled_conns["gemini"]},
            "intervals_icu": {"configured": bool(enabled_conns["zwift"] and intervals_icu_key and "•" not in intervals_icu_key and intervals_athlete_id), "enabled": enabled_conns["zwift"]}
        },
        "wyze_scale": wyze_summary,
        "apple_health": apple_health_summary,
        "program": program_data,
        "whoop": whoop_data,
        "day_config": day_config,
        "coaching_preferences": coaching_prefs,
        "power_spiderweb": power_spiderweb,
        "ftp_test_readiness": ftp_test_readiness,
        "strava": {
            "weekly_stats": weekly_stats,
            "strain_systems": strain_systems,
            "recent_activities": enriched_activities[:15]
        }
    }
