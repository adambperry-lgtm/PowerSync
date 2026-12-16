import requests
import datetime
import secrets
import zoneinfo
from typing import Dict, Any, Optional
from app.database import (
    get_setting,
    set_setting,
    get_db_connection,
    get_current_user_id,
    get_athlete_date,
    get_athlete_timezone,
    DEFAULT_USER_ID,
    GUEST_USER_ID
)

WHOOP_AUTH_URL = "https://api.prod.whoop.com/oauth/oauth2/auth"
WHOOP_TOKEN_URL = "https://api.prod.whoop.com/oauth/oauth2/token"
WHOOP_API_BASE = "https://api.prod.whoop.com/developer/v2"

def get_whoop_auth_url(redirect_uri: str, state: Optional[str] = None, user_id: Optional[str] = None) -> str:
    uid = user_id or get_current_user_id()
    client_id = get_setting("whoop_client_id", "", user_id=uid)
    scopes = "offline read:recovery read:cycles read:workout read:sleep read:profile"
    auth_state = state or secrets.token_urlsafe(16)
    return f"{WHOOP_AUTH_URL}?client_id={client_id}&redirect_uri={redirect_uri}&response_type=code&scope={scopes}&state={auth_state}"

def exchange_whoop_code(code: str, redirect_uri: str, user_id: Optional[str] = None) -> Dict[str, Any]:
    uid = user_id or get_current_user_id()
    client_id = str(get_setting("whoop_client_id", "", user_id=uid) or "").strip()
    client_secret = str(get_setting("whoop_client_secret", "", user_id=uid) or "").strip()
    
    if not client_id:
        return {"success": False, "error": "Missing Whoop Client ID. Please configure it in Settings."}
    if not client_secret:
        return {"success": False, "error": "Missing Whoop Client Secret. Please open Settings and paste your Client Secret from developer.whoop.com."}
    if client_secret.startswith("{") or "error" in client_secret:
        return {"success": False, "error": "Invalid Whoop Client Secret. An error message was accidentally saved as the secret. Please paste your actual Client Secret from developer.whoop.com."}
    
    data = {
        "grant_type": "authorization_code",
        "code": code,
        "client_id": client_id,
        "client_secret": client_secret,
        "redirect_uri": redirect_uri
    }
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    try:
        # Whoop OAuth client expects client_secret_post (credentials in POST body)
        res = requests.post(
            WHOOP_TOKEN_URL,
            data=data,
            headers=headers,
            timeout=10
        )
        if res.status_code == 200:
            token_info = res.json()
            target_users = {DEFAULT_USER_ID, GUEST_USER_ID} if uid in (DEFAULT_USER_ID, GUEST_USER_ID) else {uid}
            for u in target_users:
                set_setting("whoop_tokens", token_info, user_id=u)
            return {"success": True, "token_info": token_info}
        return {"success": False, "error": f"Whoop returned HTTP {res.status_code}: {res.text}"}
    except Exception as e:
        return {"success": False, "error": f"Network error connecting to Whoop: {str(e)}"}

def refresh_whoop_token(user_id: Optional[str] = None) -> Optional[str]:
    uid = user_id or get_current_user_id()
    tokens = get_setting("whoop_tokens", {}, user_id=uid)
    if not tokens and uid == GUEST_USER_ID:
        tokens = get_setting("whoop_tokens", {}, user_id=DEFAULT_USER_ID)
    refresh_token = tokens.get("refresh_token") if isinstance(tokens, dict) else None
    if not refresh_token:
        print("Whoop token refresh failed: No refresh_token found in stored tokens.")
        return None
        
    client_id = str(get_setting("whoop_client_id", "", user_id=uid) or "").strip()
    client_secret = str(get_setting("whoop_client_secret", "", user_id=uid) or "").strip()
    if not client_id or not client_secret or client_secret.startswith("{"):
        print("Whoop token refresh failed: Missing or invalid client_id/client_secret in settings.")
        return None

    data = {
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
        "client_id": client_id,
        "client_secret": client_secret,
        "scope": "offline"
    }
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    try:
        res = requests.post(
            WHOOP_TOKEN_URL,
            data=data,
            headers=headers,
            timeout=10
        )
        if res.status_code == 200:
            new_tokens = res.json()
            if "refresh_token" not in new_tokens and refresh_token:
                new_tokens["refresh_token"] = refresh_token
            target_users = {DEFAULT_USER_ID, GUEST_USER_ID} if uid in (DEFAULT_USER_ID, GUEST_USER_ID) else {uid}
            for u in target_users:
                set_setting("whoop_tokens", new_tokens, user_id=u)
            print("Successfully refreshed Whoop access token!")
            return new_tokens.get("access_token")
        else:
            print(f"Whoop token refresh returned HTTP {res.status_code}: {res.text}")
    except Exception as e:
        print(f"Error refreshing Whoop token: {e}")
    return None

def get_trailing_whoop_stats(days: int = 7, user_id: Optional[str] = None) -> Dict[str, Any]:
    """
    Computes trailing 7-day average daily strain and peak strain days from the database for user_id.
    Excludes today's incomplete/morning cycle to accurately measure trailing physiological load.
    """
    uid = user_id or get_current_user_id()
    today_iso = get_athlete_date().isoformat()
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("""
        SELECT date, day_strain, recovery_score, hrv_rmssd
        FROM whoop_metrics
        WHERE user_id = ?
        ORDER BY date DESC
        LIMIT ?
    """, (uid, days + 3))
    rows = c.fetchall()
    if not rows and uid == GUEST_USER_ID:
        c.execute("""
            SELECT date, day_strain, recovery_score, hrv_rmssd
            FROM whoop_metrics
            WHERE user_id = ?
            ORDER BY date DESC
            LIMIT ?
        """, (DEFAULT_USER_ID, days + 3))
        rows = c.fetchall()
    conn.close()

    if not rows:
        return {
            "trailing_7d_strain_avg": 0.0,
            "trailing_7d_hrv_avg": None,
            "trailing_7d_high_strain_count": 0,
            "trailing_strains": [],
            "days_analyzed": 0
        }

    all_records = [dict(r) for r in rows]
    # Filter for completed days prior to today
    completed_days = [r for r in all_records if r["date"] != today_iso and r["day_strain"] is not None]
    target_records = completed_days[:days]
    if not target_records:
        target_records = all_records[:days]

    hrv_values = [
        float(r["hrv_rmssd"])
        for r in target_records
        if r.get("hrv_rmssd") is not None and float(r["hrv_rmssd"]) > 0
    ]
    avg_hrv = round(sum(hrv_values) / len(hrv_values), 1) if hrv_values else None

    strains = [float(r["day_strain"] or 0.0) for r in target_records]
    if not strains:
        return {
            "trailing_7d_strain_avg": 0.0,
            "trailing_7d_hrv_avg": avg_hrv,
            "recent_weighted_strain": 0.0,
            "yesterday_strain": 0.0,
            "strain_profile": "No Data",
            "trailing_7d_high_strain_count": 0,
            "trailing_strains": [],
            "days_analyzed": 0
        }

    import math
    avg_strain = round(sum(strains) / len(strains), 1)
    high_strain_count = sum(1 for s in strains if s >= 14.0)

    # Exponential recency weighting with half-life decay tau = 3.0 days
    # target_records[0] is Day 1 ago (yesterday), decaying to Day 7
    weights = [math.exp(-i / 3.0) for i in range(len(strains))]
    w_sum = sum(weights)
    recent_weighted_strain = round(sum(s * w for s, w in zip(strains, weights)) / w_sum, 1)

    yesterday_iso = (get_athlete_date(uid) - datetime.timedelta(days=1)).isoformat()
    yest_rec = next((r for r in completed_days if str(r.get("date") or "")[:10] == yesterday_iso), None)
    yesterday_strain = round(float(yest_rec["day_strain"] or 0.0), 1) if yest_rec else 0.0

    # Analyze load concentration across the 7-day cycle
    if yesterday_strain >= 14.0 or (avg_strain > 0 and yesterday_strain >= avg_strain * 1.25):
        strain_profile = "Recent Surge (Yesterday Heavy)"
    elif yesterday_strain < 8.0 and recent_weighted_strain < avg_strain:
        strain_profile = "Front-Loaded (Fresh Today)"
    else:
        strain_profile = "Evenly Distributed"

    return {
        "trailing_7d_strain_avg": avg_strain,
        "trailing_7d_hrv_avg": avg_hrv,
        "recent_weighted_strain": recent_weighted_strain,
        "yesterday_strain": yesterday_strain,
        "strain_profile": strain_profile,
        "trailing_7d_high_strain_count": high_strain_count,
        "trailing_strains": strains,
        "days_analyzed": len(strains)
    }

def parse_whoop_iso_date(iso_str: Optional[str], tz: Any) -> Optional[str]:
    if not iso_str:
        return None
    try:
        cleaned = str(iso_str).replace("Z", "+00:00")
        dt = datetime.datetime.fromisoformat(cleaned)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(tz).date().isoformat()
    except Exception:
        return str(iso_str)[:10] if len(str(iso_str)) >= 10 else None

def fetch_latest_whoop_metrics(user_id: Optional[str] = None) -> Dict[str, Any]:
    uid = user_id or get_current_user_id()
    tokens = get_setting("whoop_tokens", {}, user_id=uid)
    if not tokens and uid == GUEST_USER_ID:
        tokens = get_setting("whoop_tokens", {}, user_id=DEFAULT_USER_ID)
    access_token = tokens.get("access_token") if isinstance(tokens, dict) else None
    if not access_token:
        return {"error": "Whoop not connected", "auth_expired": True}
        
    headers = {"Authorization": f"Bearer {access_token}"}
    
    # 1. Recovery (fetch last 10 records for trailing load)
    rec_res = None
    try:
        rec_res = requests.get(f"{WHOOP_API_BASE}/recovery?limit=10", headers=headers, timeout=10)
        if rec_res.status_code == 401:
            access_token = refresh_whoop_token(user_id=uid)
            if access_token:
                headers = {"Authorization": f"Bearer {access_token}"}
                rec_res = requests.get(f"{WHOOP_API_BASE}/recovery?limit=10", headers=headers, timeout=10)
            else:
                return {
                    "error": "Whoop session expired. Please re-authenticate Whoop in Settings or top navbar.",
                    "auth_expired": True
                }
    except Exception as e:
        return {"error": f"Network error fetching Whoop recovery: {str(e)}"}

    if not rec_res or rec_res.status_code != 200:
        return {
            "error": f"Whoop API returned error {rec_res.status_code if rec_res else 'timeout'}: {rec_res.text if rec_res else ''}",
            "auth_expired": (rec_res.status_code == 401) if rec_res else False
        }

    rec_records = rec_res.json().get("records", [])
    if not rec_records:
        return {"error": "No recovery records found from Whoop for this account."}

    # 2. Sleep (fetch last 10 records)
    sleep_records = []
    try:
        sleep_res = requests.get(f"{WHOOP_API_BASE}/activity/sleep?limit=10", headers=headers, timeout=10)
        if sleep_res.status_code == 200:
            sleep_records = sleep_res.json().get("records", [])
    except Exception as e:
        print(f"Error fetching Whoop sleep: {e}")

    # 3. Cycle / Strain (fetch last 10 records)
    cycle_records = []
    try:
        cycle_res = requests.get(f"{WHOOP_API_BASE}/cycle?limit=10", headers=headers, timeout=10)
        if cycle_res.status_code == 200:
            cycle_records = cycle_res.json().get("records", [])
    except Exception as e:
        print(f"Error fetching Whoop cycle strain: {e}")

    tz = get_athlete_timezone(user_id=uid)
    today_iso = get_athlete_date(user_id=uid).isoformat()

    # Build index mappings
    rec_by_cycle = {r.get("cycle_id"): r for r in rec_records if r.get("cycle_id")}
    sleep_by_id = {s.get("id"): s for s in sleep_records if s.get("id")}
    sleep_by_cycle = {s.get("cycle_id"): s for s in sleep_records if s.get("cycle_id") and not s.get("nap")}
    cycle_by_id = {c.get("id"): c for c in cycle_records if c.get("id")}

    # Assemble daily biometric records: { date_str: { recovery_score, hrv_rmssd, resting_heart_rate, sleep_performance, sleep_duration_hours, day_strain } }
    daily_records: Dict[str, Dict[str, Any]] = {}

    def get_or_create_day(d: str) -> Dict[str, Any]:
        if d not in daily_records:
            daily_records[d] = {
                "recovery_score": None,
                "hrv_rmssd": None,
                "resting_heart_rate": None,
                "sleep_performance": None,
                "sleep_duration_hours": None,
                "day_strain": None
            }
        return daily_records[d]

    # Map cycles (strain)
    # cycle_records is in descending order (index 0 is current day, index 1 is yesterday, etc.)
    active_cycle_id = None
    if cycle_records:
        first_cycle = cycle_records[0]
        if first_cycle.get("end") is None:
            active_cycle_id = first_cycle.get("id")

    cycle_to_date: Dict[Any, str] = {}
    for idx, cycle in enumerate(cycle_records):
        cid = cycle.get("id")
        cycle_score = cycle.get("score") or {}
        strain_raw = cycle_score.get("strain")
        strain = round(float(strain_raw or 0.0), 1) if strain_raw is not None else None
        is_completed_cycle = bool(cycle.get("end"))
        parsed_start_date = parse_whoop_iso_date(cycle.get("start"), tz)

        cycle_date = None
        if idx == 0 and not is_completed_cycle:
            cycle_date = today_iso
        else:
            rec = rec_by_cycle.get(cid)
            slp_for_cycle = sleep_by_cycle.get(cid)
            if slp_for_cycle and (slp_for_cycle.get("end") or slp_for_cycle.get("start")):
                cycle_date = parse_whoop_iso_date(slp_for_cycle.get("end") or slp_for_cycle.get("start"), tz)
            elif rec and rec.get("created_at"):
                cycle_date = parse_whoop_iso_date(rec.get("created_at"), tz)
            elif parsed_start_date:
                cycle_date = parsed_start_date
            else:
                cycle_date = (get_athlete_date(user_id=uid) - datetime.timedelta(days=idx)).isoformat()

        if cid is not None and cycle_date:
            cycle_to_date[cid] = cycle_date

        if cycle_date and strain is not None:
            day_entry = get_or_create_day(cycle_date)
            if (idx == 0 and cycle_date == today_iso) or day_entry["day_strain"] is None:
                day_entry["day_strain"] = strain

    # Map sleeps (non-nap) by wake date (or active cycle)
    for slp in sleep_records:
        if slp.get("nap"):
            continue
        slp_score = slp.get("score") or {}
        perf = slp_score.get("sleep_performance_percentage")
        milli = (slp_score.get("stage_summary") or {}).get("total_in_bed_time_milli", 0) or 0
        hrs = round(milli / (1000.0 * 3600.0), 1) if milli > 0 else None

        cid = slp.get("cycle_id")
        if active_cycle_id is not None and cid == active_cycle_id:
            wake_date = today_iso
        else:
            wake_date = parse_whoop_iso_date(slp.get("end") or slp.get("start"), tz)

        if wake_date:
            day_entry = get_or_create_day(wake_date)
            if day_entry["sleep_performance"] is None and perf is not None:
                day_entry["sleep_performance"] = int(round(float(perf)))
            if day_entry["sleep_duration_hours"] is None and hrs is not None:
                day_entry["sleep_duration_hours"] = hrs

    # Map recoveries by actual sleep wake date / active cycle / created_at (never copy yesterday onto today)
    for rec in rec_records:
        score_state = str(rec.get("score_state") or "").upper()
        rec_score_obj = rec.get("score") or {}
        if score_state and score_state != "SCORED" and not rec_score_obj:
            continue

        rec_score = rec_score_obj.get("recovery_score")
        hrv_val = rec_score_obj.get("hrv_rmssd_milli")
        rhr_val = rec_score_obj.get("resting_heart_rate")

        if rec_score is None and hrv_val is None and rhr_val is None:
            continue

        cid = rec.get("cycle_id")
        sid = rec.get("sleep_id")
        slp = sleep_by_id.get(sid) or sleep_by_cycle.get(cid)

        # Recovery date resolution: active in-progress cycle maps to today_iso; otherwise sleep wake date or created_at
        rec_date = None
        if active_cycle_id is not None and cid == active_cycle_id:
            rec_date = today_iso
        elif slp and slp.get("end"):
            rec_date = parse_whoop_iso_date(slp.get("end"), tz)
        if not rec_date and rec.get("created_at"):
            rec_date = parse_whoop_iso_date(rec.get("created_at"), tz)
        if not rec_date and cid in cycle_to_date:
            rec_date = cycle_to_date[cid]
        if not rec_date:
            continue

        day_entry = get_or_create_day(rec_date)
        if day_entry["recovery_score"] is None and rec_score is not None:
            day_entry["recovery_score"] = int(round(float(rec_score)))
        if day_entry["hrv_rmssd"] is None and hrv_val is not None:
            day_entry["hrv_rmssd"] = round(float(hrv_val), 1)
        if day_entry["resting_heart_rate"] is None and rhr_val is not None:
            day_entry["resting_heart_rate"] = int(round(float(rhr_val)))
        if slp:
            slp_score = slp.get("score") or {}
            s_perf = slp_score.get("sleep_performance_percentage")
            s_milli = (slp_score.get("stage_summary") or {}).get("total_in_bed_time_milli", 0) or 0
            if day_entry["sleep_performance"] is None and s_perf is not None:
                day_entry["sleep_performance"] = int(round(float(s_perf)))
            if day_entry["sleep_duration_hours"] is None and s_milli > 0:
                day_entry["sleep_duration_hours"] = round(s_milli / (1000.0 * 3600.0), 1)

    # Persist all assembled days to SQLite
    target_users = {DEFAULT_USER_ID, GUEST_USER_ID} if uid in (DEFAULT_USER_ID, GUEST_USER_ID) else {uid}
    conn = get_db_connection()
    c = conn.cursor()
    for d_str, d_val in daily_records.items():
        if not d_str:
            continue
        for u in target_users:
            c.execute("""
                INSERT INTO whoop_metrics (
                    user_id, date, recovery_score, hrv_rmssd, resting_heart_rate,
                    sleep_performance, sleep_duration_hours, day_strain, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(user_id, date) DO UPDATE SET
                    recovery_score = COALESCE(excluded.recovery_score, whoop_metrics.recovery_score),
                    hrv_rmssd = COALESCE(excluded.hrv_rmssd, whoop_metrics.hrv_rmssd),
                    resting_heart_rate = COALESCE(excluded.resting_heart_rate, whoop_metrics.resting_heart_rate),
                    sleep_performance = COALESCE(excluded.sleep_performance, whoop_metrics.sleep_performance),
                    sleep_duration_hours = COALESCE(excluded.sleep_duration_hours, whoop_metrics.sleep_duration_hours),
                    day_strain = COALESCE(excluded.day_strain, whoop_metrics.day_strain),
                    updated_at = CURRENT_TIMESTAMP
            """, (
                u,
                d_str,
                d_val["recovery_score"],
                d_val["hrv_rmssd"],
                d_val["resting_heart_rate"],
                d_val["sleep_performance"],
                d_val["sleep_duration_hours"],
                d_val["day_strain"]
            ))
    conn.commit()
    conn.close()

    # Record sync timestamp
    now_ts = datetime.datetime.now().timestamp()
    for u in target_users:
        set_setting("last_whoop_sync_timestamp", now_ts, user_id=u)

    # Read back latest scored row (prioritizing today's scored record, falling back to latest scored record)
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM whoop_metrics WHERE user_id = ? AND date = ? AND recovery_score IS NOT NULL", (uid, today_iso))
    latest_row = c.fetchone()
    if not latest_row:
        c.execute("SELECT * FROM whoop_metrics WHERE user_id = ? AND recovery_score IS NOT NULL ORDER BY date DESC LIMIT 1", (uid,))
        latest_row = c.fetchone()
    if not latest_row:
        c.execute("SELECT * FROM whoop_metrics WHERE user_id = ? ORDER BY date DESC LIMIT 1", (uid,))
        latest_row = c.fetchone()
    if not latest_row and uid == GUEST_USER_ID:
        c.execute("SELECT * FROM whoop_metrics WHERE user_id = ? AND date = ? AND recovery_score IS NOT NULL", (DEFAULT_USER_ID, today_iso))
        latest_row = c.fetchone()
    if not latest_row and uid == GUEST_USER_ID:
        c.execute("SELECT * FROM whoop_metrics WHERE user_id = ? AND recovery_score IS NOT NULL ORDER BY date DESC LIMIT 1", (DEFAULT_USER_ID,))
        latest_row = c.fetchone()

    today_strain_row = None
    if latest_row and latest_row["date"] != today_iso:
        c.execute("SELECT day_strain FROM whoop_metrics WHERE user_id = ? AND date = ?", (uid, today_iso))
        today_strain_row = c.fetchone()
    conn.close()

    trailing_stats = get_trailing_whoop_stats(days=7, user_id=uid)
    effective_strain = None
    if today_strain_row and today_strain_row["day_strain"] is not None:
        effective_strain = float(today_strain_row["day_strain"])
    elif latest_row and latest_row["day_strain"] is not None:
        effective_strain = float(latest_row["day_strain"])

    return {
        "success": True,
        "date": latest_row["date"] if latest_row else today_iso,
        "recovery_score": int(latest_row["recovery_score"]) if (latest_row and latest_row["recovery_score"] is not None) else None,
        "hrv_rmssd": float(latest_row["hrv_rmssd"]) if (latest_row and latest_row["hrv_rmssd"] is not None) else None,
        "resting_heart_rate": int(latest_row["resting_heart_rate"]) if (latest_row and latest_row["resting_heart_rate"] is not None) else None,
        "sleep_performance": int(latest_row["sleep_performance"]) if (latest_row and latest_row["sleep_performance"] is not None) else None,
        "sleep_duration_hours": float(latest_row["sleep_duration_hours"]) if (latest_row and latest_row["sleep_duration_hours"] is not None) else None,
        "day_strain": effective_strain,
        "trailing_7d_strain_avg": trailing_stats.get("trailing_7d_strain_avg", 0.0),
        "trailing_7d_high_strain_count": trailing_stats.get("trailing_7d_high_strain_count", 0),
        "trailing_strains": trailing_stats.get("trailing_strains", [])
    }


def backfill_whoop_history(days: int = 90, user_id: Optional[str] = None) -> Dict[str, Any]:
    """
    Paginates WHOOP v2 recovery, sleep, and cycle endpoints for up to `days` days
    and upserts all daily biometric rows into `whoop_metrics` scoped strictly to `user_id`.
    Used by the Forecast Accuracy Backtest Analyzer to ensure sufficient historical coverage.
    """
    uid = user_id or get_current_user_id()
    days = max(14, min(180, int(days or 90)))
    tokens = get_setting("whoop_tokens", {}, user_id=uid)
    if not tokens and uid == GUEST_USER_ID:
        tokens = get_setting("whoop_tokens", {}, user_id=DEFAULT_USER_ID)
    access_token = tokens.get("access_token") if isinstance(tokens, dict) else None
    if not access_token:
        return {"success": False, "error": "Whoop not connected", "days_synced": 0}

    headers = {"Authorization": f"Bearer {access_token}"}
    tz = get_athlete_timezone(user_id=uid)
    today_dt = get_athlete_date(user_id=uid)
    start_dt = today_dt - datetime.timedelta(days=days + 2)
    start_iso = f"{start_dt.isoformat()}T00:00:00.000Z"

    max_pages = max(1, min(10, (days // 25) + 2))

    def _fetch_paginated(path: str):
        nonlocal access_token, headers
        records = []
        next_token = None
        for _ in range(max_pages):
            params = {"limit": 25, "start": start_iso}
            if next_token:
                params["nextToken"] = next_token
            try:
                res = requests.get(f"{WHOOP_API_BASE}/{path}", headers=headers, params=params, timeout=12)
                if res.status_code == 401:
                    refreshed = refresh_whoop_token(user_id=uid)
                    if not refreshed:
                        return None, "Whoop session expired. Please re-authenticate Whoop in Settings."
                    access_token = refreshed
                    headers = {"Authorization": f"Bearer {access_token}"}
                    res = requests.get(f"{WHOOP_API_BASE}/{path}", headers=headers, params=params, timeout=12)
                if res.status_code != 200:
                    return records, f"Whoop API error {res.status_code} on /{path}"
                payload = res.json() or {}
                batch = payload.get("records") or []
                records.extend(batch)
                next_token = payload.get("next_token")
                if not next_token or not batch:
                    break
            except Exception as e:
                return records, f"Network error fetching Whoop /{path}: {str(e)}"
        return records, None

    rec_records, rec_err = _fetch_paginated("recovery")
    if rec_records is None:
        return {"success": False, "error": rec_err or "Whoop auth failed", "days_synced": 0}
    if not rec_records:
        return {"success": False, "error": rec_err or "No historical recovery records returned from Whoop.", "days_synced": 0}

    sleep_records, _ = _fetch_paginated("activity/sleep")
    sleep_records = sleep_records or []
    cycle_records, _ = _fetch_paginated("cycle")
    cycle_records = cycle_records or []

    rec_by_cycle = {r.get("cycle_id"): r for r in rec_records if r.get("cycle_id")}
    sleep_by_id = {s.get("id"): s for s in sleep_records if s.get("id")}
    sleep_by_cycle = {s.get("cycle_id"): s for s in sleep_records if s.get("cycle_id") and not s.get("nap")}

    daily_records: Dict[str, Dict[str, Any]] = {}

    def get_or_create_day(d: str) -> Dict[str, Any]:
        if d not in daily_records:
            daily_records[d] = {
                "recovery_score": None,
                "hrv_rmssd": None,
                "resting_heart_rate": None,
                "sleep_performance": None,
                "sleep_duration_hours": None,
                "day_strain": None,
            }
        return daily_records[d]

    # Map recoveries first using sleep wake date (or recovery created_at)
    cycle_to_date: Dict[Any, str] = {}
    for rec in rec_records:
        score = rec.get("score") or {}
        rec_score = score.get("recovery_score")
        hrv_val = score.get("hrv_rmssd_milli")
        rhr_val = score.get("resting_heart_rate")

        cid = rec.get("cycle_id")
        sid = rec.get("sleep_id")
        slp = sleep_by_id.get(sid) or sleep_by_cycle.get(cid)

        rec_date = None
        if slp and slp.get("end"):
            rec_date = parse_whoop_iso_date(slp.get("end"), tz)
        if not rec_date and rec.get("created_at"):
            rec_date = parse_whoop_iso_date(rec.get("created_at"), tz)
        if not rec_date:
            continue

        if cid is not None:
            cycle_to_date[cid] = rec_date

        day_entry = get_or_create_day(rec_date)
        if day_entry["recovery_score"] is None and rec_score is not None:
            day_entry["recovery_score"] = int(round(float(rec_score)))
        if day_entry["hrv_rmssd"] is None and hrv_val is not None:
            day_entry["hrv_rmssd"] = round(float(hrv_val), 1)
        if day_entry["resting_heart_rate"] is None and rhr_val is not None:
            day_entry["resting_heart_rate"] = int(round(float(rhr_val)))
        if slp:
            slp_score = slp.get("score") or {}
            s_perf = slp_score.get("sleep_performance_percentage")
            s_milli = (slp_score.get("stage_summary") or {}).get("total_in_bed_time_milli", 0) or 0
            if day_entry["sleep_performance"] is None and s_perf is not None:
                day_entry["sleep_performance"] = int(round(float(s_perf)))
            if day_entry["sleep_duration_hours"] is None and s_milli > 0:
                day_entry["sleep_duration_hours"] = round(s_milli / (1000.0 * 3600.0), 1)

    # Map cycles (day_strain)
    for cycle in cycle_records:
        cid = cycle.get("id")
        strain_raw = (cycle.get("score") or {}).get("strain")
        if strain_raw is None:
            continue
        strain = round(float(strain_raw), 1)
        cycle_date = cycle_to_date.get(cid)
        if not cycle_date:
            rec = rec_by_cycle.get(cid)
            if rec and rec.get("created_at"):
                cycle_date = parse_whoop_iso_date(rec.get("created_at"), tz)
        if not cycle_date and cycle.get("start"):
            cycle_date = parse_whoop_iso_date(cycle.get("start"), tz)
        if cycle_date:
            day_entry = get_or_create_day(cycle_date)
            if day_entry["day_strain"] is None:
                day_entry["day_strain"] = strain

    # Map any remaining non-nap sleeps
    for slp in sleep_records:
        if slp.get("nap"):
            continue
        wake_date = parse_whoop_iso_date(slp.get("end") or slp.get("start"), tz)
        if not wake_date:
            continue
        slp_score = slp.get("score") or {}
        perf = slp_score.get("sleep_performance_percentage")
        milli = (slp_score.get("stage_summary") or {}).get("total_in_bed_time_milli", 0) or 0
        hrs = round(milli / (1000.0 * 3600.0), 1) if milli > 0 else None
        day_entry = get_or_create_day(wake_date)
        if day_entry["sleep_performance"] is None and perf is not None:
            day_entry["sleep_performance"] = int(round(float(perf)))
        if day_entry["sleep_duration_hours"] is None and hrs is not None:
            day_entry["sleep_duration_hours"] = hrs

    target_users = {DEFAULT_USER_ID, GUEST_USER_ID} if uid in (DEFAULT_USER_ID, GUEST_USER_ID) else {uid}
    conn = get_db_connection()
    c = conn.cursor()
    days_synced = 0
    for d_str, d_val in daily_records.items():
        if not d_str:
            continue
        days_synced += 1
        for u in target_users:
            c.execute("""
                INSERT INTO whoop_metrics (
                    user_id, date, recovery_score, hrv_rmssd, resting_heart_rate,
                    sleep_performance, sleep_duration_hours, day_strain, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(user_id, date) DO UPDATE SET
                    recovery_score = COALESCE(excluded.recovery_score, whoop_metrics.recovery_score),
                    hrv_rmssd = COALESCE(excluded.hrv_rmssd, whoop_metrics.hrv_rmssd),
                    resting_heart_rate = COALESCE(excluded.resting_heart_rate, whoop_metrics.resting_heart_rate),
                    sleep_performance = COALESCE(excluded.sleep_performance, whoop_metrics.sleep_performance),
                    sleep_duration_hours = COALESCE(excluded.sleep_duration_hours, whoop_metrics.sleep_duration_hours),
                    day_strain = COALESCE(excluded.day_strain, whoop_metrics.day_strain),
                    updated_at = CURRENT_TIMESTAMP
            """, (
                u,
                d_str,
                d_val["recovery_score"],
                d_val["hrv_rmssd"],
                d_val["resting_heart_rate"],
                d_val["sleep_performance"],
                d_val["sleep_duration_hours"],
                d_val["day_strain"],
            ))
    conn.commit()
    conn.close()

    return {
        "success": True,
        "days_synced": days_synced,
        "recovery_records": len(rec_records),
        "cycle_records": len(cycle_records),
        "sleep_records": len(sleep_records),
    }

