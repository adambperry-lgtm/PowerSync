import datetime
import math
import json
import requests
from typing import Dict, Any, List, Optional
from app.database import get_db_connection, get_setting, set_setting, get_active_target_plan, get_current_user_id, get_athlete_date
from app.services.mock_data import get_mock_whoop_data, get_mock_strava_activities
from app.services.program_service import get_current_program
from app.services.strava_service import get_strava_trailing_stats
from app.services.whoop_service import get_trailing_whoop_stats
from app.services.strain_model_service import is_cycling_sport

def get_activity_date_str(a: Optional[Dict[str, Any]], user_id: Optional[str] = None) -> str:
    """Extracts local calendar date YYYY-MM-DD from an activity dictionary."""
    if not a or not isinstance(a, dict):
        return ""
    from app.services.strava_service import resolve_strava_local_start
    local_start = resolve_strava_local_start(a, user_id=user_id or a.get("user_id"))
    if local_start:
        return str(local_start)[:10]
    start_date = a.get("start_date") or a.get("date") or ""
    return str(start_date)[:10]

def get_today_and_recent_activities() -> Dict[str, Any]:
    """
    Identifies activities completed today (or groups activities for the evaluated day),
    and falls back to recent activities if none completed today.
    """
    strava_tokens = get_setting("strava_tokens", None)
    activities = []
    
    if strava_tokens:
        uid = get_current_user_id()
        conn = get_db_connection()
        c = conn.cursor()
        c.execute("""
            SELECT user_id, id, name, sport_type, start_date, moving_time_sec, distance_meters,
                   total_elevation_gain, average_watts, weighted_average_watts,
                   average_heartrate, max_heartrate, suffer_score, kilojoules, raw_json
            FROM strava_activities
            WHERE user_id = ?
            ORDER BY start_date DESC
            LIMIT 15
        """, (uid,))
        rows = c.fetchall()
        conn.close()
        activities = [dict(r) for r in rows]
    
    if not activities:
        activities = get_mock_strava_activities()

    uid = get_current_user_id()
    today_iso = get_athlete_date(uid).isoformat()
    
    today_activities = []
    for a in activities:
        act_date = get_activity_date_str(a, user_id=uid)
        if act_date == today_iso:
            today_activities.append(a)

    latest_activity = activities[0] if activities else None

    # Identify all activities for the evaluated day:
    # If athlete trained today, group all today's workouts collectively.
    # If athlete did not train today but trained recently, group all workouts matching latest_activity's date.
    if today_activities:
        day_activities = today_activities
    elif latest_activity:
        latest_date = get_activity_date_str(latest_activity, user_id=uid)
        day_activities = [a for a in activities if get_activity_date_str(a, user_id=uid) == latest_date]
    else:
        day_activities = []

    return {
        "today_activities": today_activities,
        "day_activities": day_activities,
        "has_trained_today": len(today_activities) > 0,
        "latest_activity": latest_activity,
        "all_recent": activities[:5]
    }

def get_whoop_for_date(target_date_str: str) -> Optional[Dict[str, Any]]:
    """Fetches stored Whoop metrics for a specific date (YYYY-MM-DD) for active user."""
    uid = get_current_user_id()
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("""
        SELECT date, recovery_score, hrv_rmssd, resting_heart_rate,
               sleep_performance, sleep_duration_hours, day_strain
        FROM whoop_metrics
        WHERE user_id = ? AND date = ?
    """, (uid, target_date_str))
    row = c.fetchone()
    conn.close()
    if row:
        return dict(row)
    return None

def parse_athlete_feedback_for_outlook(note: str, today: datetime.date, ftp: int = 250) -> Dict[int, Dict[str, Any]]:
    """
    Parses subjective athlete debrief notes (e.g. 'tomorrow will be zone 2 or a rest day',
    'tired from poor sleep', 'Friday rest day') to dynamically adapt the 3-day forecast.
    """
    if not note or not note.strip():
        return {}

    n = note.lower().strip()
    overrides = {}

    # 1. Determine target day offset(s)
    target_offsets = []
    weekday_names = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    for off in [1, 2, 3]:
        d = today + datetime.timedelta(days=off)
        w_name = weekday_names[d.weekday()]
        if w_name in n:
            target_offsets.append(off)

    if not target_offsets:
        if any(w in n for w in ["tomorrow", "tmrw", "next day"]):
            target_offsets = [1]
        elif any(w in n for w in ["day after tomorrow", "in two days", "+2"]):
            target_offsets = [2]
        elif any(w in n for w in ["in three days", "+3"]):
            target_offsets = [3]
        else:
            # Default to tomorrow (offset 1) if subjective note targets upcoming training
            target_offsets = [1]

    has_rest = any(w in n for w in ["rest day", "rest", "day off", "off day", "take off", "passive rest", "skip"])
    has_z2 = any(w in n for w in ["zone 2", "zone 1", "z2", "z1", "easy spin", "easy ride", "flush", "recovery spin", "endurance"])
    has_fatigue = any(w in n for w in ["tired", "fatigued", "exhausted", "fried", "sore", "poor sleep", "bad sleep", "drained", "heavy legs", "sluggish", "cooked"])

    for off in target_offsets:
        if has_rest and has_z2:
            overrides[off] = {
                "type": "zone_2_or_rest",
                "title": "Zone 2 Spin or Rest Day",
                "duration_min": 35,
                "estimated_tss": 20,
                "estimated_xss": 20,
                "low_xss": 20,
                "high_xss": 0,
                "peak_xss": 0,
                "focus": "Active Recovery or Rest",
                "focus_duration": "Active Recovery / Base (>1h Focus)",
                "intervals": [
                    {"type": "Warmup", "duration_sec": 300, "power_low_pct": 45, "power_high_pct": 65, "cadence": 88, "name": "Gradual Warmup Ramp"},
                    {"type": "SteadyState", "duration_sec": 1500, "power_pct": 65, "cadence": 90, "name": "Zone 2 Steady Aerobic Base"},
                    {"type": "Cooldown", "duration_sec": 300, "power_low_pct": 65, "power_high_pct": 40, "cadence": 82, "name": "Progressive Cooldown Ramp"}
                ],
                "description": f"Adapted to your note (\"{note}\"): High-intensity intervals removed. Gentle Zone 2 spin (<65% FTP, <{int(ftp * 0.65)}W, ~20 Low XSS) or optional rest day."
            }
        elif has_rest:
            overrides[off] = {
                "type": "rest",
                "title": "Rest Day",
                "duration_min": 0,
                "estimated_tss": 0,
                "estimated_xss": 0,
                "low_xss": 0,
                "high_xss": 0,
                "peak_xss": 0,
                "focus": "Rest & Recovery",
                "focus_duration": "Rest & Recovery",
                "intervals": [],
                "description": f"Adapted to your note (\"{note}\"): Scheduled rest day. Focus on hydration, mobility, and restorative sleep."
            }
        elif has_z2:
            overrides[off] = {
                "type": "zone_2",
                "title": "Zone 2 Aerobic Base",
                "duration_min": 35,
                "estimated_tss": 24,
                "estimated_xss": 24,
                "low_xss": 24,
                "high_xss": 0,
                "peak_xss": 0,
                "focus": "Aerobic Base",
                "focus_duration": "Endurance / Century (>1h Focus)",
                "intervals": [
                    {"type": "Warmup", "duration_sec": 300, "power_low_pct": 45, "power_high_pct": 65, "cadence": 88, "name": "Gradual Warmup Ramp"},
                    {"type": "SteadyState", "duration_sec": 1500, "power_pct": 65, "cadence": 90, "name": "Zone 2 Steady Aerobic Base"},
                    {"type": "Cooldown", "duration_sec": 300, "power_low_pct": 65, "power_high_pct": 40, "cadence": 82, "name": "Progressive Cooldown Ramp"}
                ],
                "description": f"Adapted to your note (\"{note}\"): Steady Zone 2 endurance spin (<68% FTP, <{int(ftp * 0.68)}W) with progressive ramp warmup and cooldown."
            }
        elif has_fatigue:
            overrides[off] = {
                "type": "fatigue_downgrade",
                "title": "Active Recovery (35m)",
                "duration_min": 35,
                "estimated_tss": 18,
                "estimated_xss": 18,
                "low_xss": 18,
                "high_xss": 0,
                "peak_xss": 0,
                "focus": "Active Recovery",
                "focus_duration": "Active Recovery (>1h Focus)",
                "intervals": [
                    {"type": "Warmup", "duration_sec": 300, "power_low_pct": 40, "power_high_pct": 50, "cadence": 85, "name": "Gentle Spin"},
                    {"type": "SteadyState", "duration_sec": 1500, "power_pct": 50, "cadence": 88, "name": "Zone 1 Active Flush"},
                    {"type": "Cooldown", "duration_sec": 300, "power_low_pct": 48, "power_high_pct": 38, "cadence": 80, "name": "Easy Spin Out"}
                ],
                "description": f"Adjusted for reported fatigue (\"{note}\"): Easy 35-minute recovery spin (<55% FTP, <{int(ftp * 0.55)}W) or rest day to recover."
            }

    return overrides

def _clamp_val(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def _schedule_prior_strain(target_date: datetime.date, weekly_schedule: Optional[Dict[str, Any]] = None) -> float:
    """Returns prior expected WHOOP day strain for a calendar weekday from athlete schedule preferences."""
    from app.services.preferences_service import DEFAULT_COACHING_PREFERENCES
    weekday_keys = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    w_key = weekday_keys[target_date.weekday()]
    sched_map = weekly_schedule if isinstance(weekly_schedule, dict) else DEFAULT_COACHING_PREFERENCES["weekly_schedule"]
    sched = sched_map.get(w_key) or DEFAULT_COACHING_PREFERENCES["weekly_schedule"].get(w_key, {})
    mode = sched.get("mode", "indoor_priority")
    is_default_rest = bool(sched.get("is_default_rest", False)) or (w_key == "saturday")

    if is_default_rest or mode == "rest_day":
        return 5.5
    if w_key == "sunday" or mode == "outdoor_or_long_indoor":
        return 14.5
    if w_key in ("wednesday", "friday") or mode == "outdoor_priority":
        return 13.8
    return 11.2


def _load_athlete_recovery_baseline_context(
    today: datetime.date,
    today_recovery: int,
    user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Loads strictly past/present (<= today) personal WHOOP baselines for `user_id`:
      - 21-day rolling recovery mean
      - 21-day rolling WHOOP day strain mean
      - Today's HRV % deviation vs. trailing 14-day HRV baseline
      - Trailing 60-day weekday WHOOP strain history for Day +2/+3 load propagation
    """
    uid = user_id or get_current_user_id()
    today_iso = today.isoformat()
    start_60_iso = (today - datetime.timedelta(days=60)).isoformat()
    start_21_iso = (today - datetime.timedelta(days=20)).isoformat()
    start_14_iso = (today - datetime.timedelta(days=14)).isoformat()

    recs_21: List[float] = []
    strains_21: List[float] = []
    hrvs_14: List[float] = []
    today_hrv: Optional[float] = None
    weekday_strain_hist: Dict[int, List[float]] = {wd: [] for wd in range(7)}

    try:
        conn = get_db_connection()
        c = conn.cursor()
        c.execute(
            """
            SELECT date, recovery_score, hrv_rmssd, day_strain
            FROM whoop_metrics
            WHERE user_id = ? AND date >= ? AND date <= ?
            ORDER BY date ASC
            """,
            (uid, start_60_iso, today_iso),
        )
        rows = c.fetchall()
        conn.close()
    except Exception:
        rows = []

    for row in rows:
        d_str = str(row["date"] or "")[:10]
        if not d_str:
            continue
        try:
            rdt = datetime.date.fromisoformat(d_str)
        except ValueError:
            continue

        if row["day_strain"] is not None:
            st = float(row["day_strain"])
            weekday_strain_hist[rdt.weekday()].append(st)
            if d_str >= start_21_iso:
                strains_21.append(st)

        if d_str >= start_21_iso and row["recovery_score"] is not None:
            recs_21.append(float(row["recovery_score"]))

        if row["hrv_rmssd"] is not None:
            if d_str == today_iso:
                today_hrv = float(row["hrv_rmssd"])
            elif d_str >= start_14_iso and d_str < today_iso:
                hrvs_14.append(float(row["hrv_rmssd"]))

    personal_rec_mean = sum(recs_21) / len(recs_21) if recs_21 else float(today_recovery)
    mean_strain = sum(strains_21) / len(strains_21) if strains_21 else 10.5
    hrv_pct_diff = 0.0
    if today_hrv is not None and len(hrvs_14) >= 3:
        hrv_base = sum(hrvs_14) / len(hrvs_14)
        if hrv_base > 0:
            hrv_pct_diff = ((today_hrv - hrv_base) / hrv_base) * 100.0

    return {
        "personal_rec_mean": personal_rec_mean,
        "mean_strain": mean_strain,
        "hrv_pct_diff": hrv_pct_diff,
        "weekday_strain_hist": weekday_strain_hist,
    }


def predict_3day_recovery_heuristic(
    today_recovery: int,
    today_strain: float,
    workout_strain: float,
    is_today: bool,
    is_yesterday: bool,
    has_trained_today: bool,
    suffer_score: float = 0,
    verdict: str = "",
) -> Dict[str, Any]:
    """
    Legacy rule-based 3-branch WHOOP recovery forecast heuristic (v1).
    Preserved as a standalone helper for historical backtest comparison against
    PowerSync's active Calibrated Hybrid 3-Branch + Personal Baseline model.
    """
    trained_today_heavy = is_today and ((workout_strain >= 13.5) or (suffer_score >= 60))
    trained_yesterday_heavy = is_yesterday and (
        (workout_strain >= 13.5)
        or (suffer_score >= 40)
        or (verdict == "Intensity Overreach")
    )
    today_passive_or_light = (not has_trained_today) and (today_strain < 13.5)

    if trained_today_heavy:
        # Acute fatigue spike peaks tomorrow morning (Day +1)
        branch = "trained_today_heavy"
        branch_label = "Heavy Load Today"
        day1_recovery = max(38, min(62, today_recovery - 10))
        day2_recovery = min(84, day1_recovery + 24)
        day3_recovery = min(88, day2_recovery + 6)
    elif trained_yesterday_heavy and today_passive_or_light:
        # 48 hours post-workout: fatigue clears, recovery rebounds
        branch = "trained_yesterday_heavy"
        branch_label = "Heavy Yesterday + Light Today"
        day1_recovery = min(74, today_recovery + 22)
        day2_recovery = min(86, day1_recovery + 14)
        day3_recovery = 76
    else:
        # Standard balanced progression
        branch = "standard"
        branch_label = "Standard / Balanced"
        day1_recovery = min(88, today_recovery + 12)
        day2_recovery = max(45, day1_recovery - 14)
        day3_recovery = 74

    return {
        "branch": branch,
        "branch_label": branch_label,
        "recoveries": [day1_recovery, day2_recovery, day3_recovery],
    }


def predict_3day_recovery_hybrid(
    origin_dt: datetime.date,
    today_recovery: int,
    today_strain: float,
    workout_strain: float,
    is_today: bool,
    is_yesterday: bool,
    has_trained_today: bool,
    suffer_score: float = 0,
    verdict: str = "",
    personal_rec_mean: Optional[float] = None,
    mean_strain: float = 10.5,
    hrv_pct_diff: float = 0.0,
    weekly_schedule: Optional[Dict[str, Any]] = None,
    weekday_strain_hist: Optional[Dict[int, List[float]]] = None,
) -> Dict[str, Any]:
    """
    Active PowerSync Calibrated Hybrid 3-Branch + Personal Baseline WHOOP recovery model:
      - Day +1 preserves nonlinear 3-branch step/rebound dynamics while fixing:
          1) Heavy Load Today: calibrated -10 to -12 strain-scaled drop + gentle HRV nudge
             with a 36% Yellow floor (prevents false-Red zone flips while preserving ~12.9 MAE)
          2) Heavy Yesterday + Light Today: lifts the 74% cap to 82% on true rest days (<5 strain)
             and prevents false-Red predictions after extreme lows via a mean-rebound floor
          3) Standard / Balanced: separates easy days (<8.5 strain) from moderate training days
             (8.5-13.4 strain, eliminating +9pt bias) and handles unlogged >=13.5 strain days
      - Days +2 & +3 replace hardcoded 74/76/88 targets with smooth mean reversion toward the
        athlete's own 21-day personal recovery baseline, adjusted by expected weekday strain.
    """
    mu = float(personal_rec_mean) if personal_rec_mean is not None else float(today_recovery)
    hrv_nudge = _clamp_val(hrv_pct_diff * 0.10, -3.0, 3.0)

    trained_today_heavy = is_today and ((workout_strain >= 13.5) or (suffer_score >= 60))
    trained_yesterday_heavy = is_yesterday and (
        (workout_strain >= 13.5)
        or (suffer_score >= 40)
        or (verdict == "Intensity Overreach")
    )
    today_passive_or_light = (not has_trained_today) and (today_strain < 13.5)

    # --- DAY +1 ---
    if trained_today_heavy:
        branch = "trained_today_heavy"
        branch_label = "Heavy Load Today"
        extra_strain = max(0.0, today_strain - 13.5)
        drop = 10.0 + 0.5 * min(4.0, extra_strain)
        pred1 = int(round(_clamp_val(today_recovery - drop + hrv_nudge, 36.0, 62.0)))
    elif trained_yesterday_heavy and today_passive_or_light:
        branch = "trained_yesterday_heavy"
        branch_label = "Heavy Yesterday + Light Today"
        is_full_rest = today_strain < 5.0
        boost = 26.0 if is_full_rest else 22.0
        cap = 82.0 if is_full_rest else 76.0
        rebound_from_low = 0.45 * today_recovery + 0.55 * mu + 14.0
        raw_d1 = max(today_recovery + boost, rebound_from_low) + 0.5 * hrv_nudge
        pred1 = int(round(_clamp_val(raw_d1, 36.0, cap)))
    else:
        branch = "standard"
        branch_label = "Standard / Balanced"
        if today_strain >= 13.5:
            extra_strain = max(0.0, today_strain - 13.5)
            pred1 = int(round(_clamp_val(today_recovery - (10.0 + 0.5 * min(4.0, extra_strain)) + hrv_nudge, 36.0, 62.0)))
        elif today_strain < 8.5:
            easy_target = 0.65 * (today_recovery + 8.0) + 0.35 * (mu + 8.0) + 0.5 * hrv_nudge
            pred1 = int(round(_clamp_val(easy_target, 38.0, 84.0)))
        else:
            mod_target = (
                0.55 * today_recovery
                + 0.45 * mu
                - 1.5 * max(0.0, today_strain - 10.0)
                + 0.5 * hrv_nudge
            )
            pred1 = int(round(_clamp_val(mod_target, 36.0, 78.0)))

    # --- DAYS +2 & +3 (Personal-baseline mean reversion + expected weekday strain) ---
    hist_map = weekday_strain_hist or {}

    def _expected_day_strain(dt: datetime.date) -> float:
        p_strain = _schedule_prior_strain(dt, weekly_schedule)
        s_hist = hist_map.get(dt.weekday()) or []
        k = 3.0
        return (sum(s_hist) + k * p_strain) / (len(s_hist) + k)

    exp_s1 = _expected_day_strain(origin_dt + datetime.timedelta(days=1))
    exp_s2 = _expected_day_strain(origin_dt + datetime.timedelta(days=2))

    pred2 = int(round(_clamp_val(mu + 0.30 * (pred1 - mu) - 1.2 * (exp_s1 - mean_strain), 34.0, 86.0)))
    pred3 = int(round(_clamp_val(mu + 0.15 * (pred2 - mu) - 1.0 * (exp_s2 - mean_strain), 34.0, 84.0)))

    return {
        "branch": branch,
        "branch_label": branch_label,
        "recoveries": [pred1, pred2, pred3],
    }


def build_preference_aligned_outlook_days(
    today: datetime.date,
    today_recovery: int,
    today_strain: float,
    workout_strain: float,
    is_today: bool,
    is_yesterday: bool,
    has_trained_today: bool,
    session_summary: Dict[str, Any],
    ftp: int,
    program: Dict[str, Any],
    custom_prompt: str = ""
) -> List[Dict[str, Any]]:
    """
    Constructs a 3-day forward forecast using PowerSync's Calibrated Hybrid
    3-Branch + Personal Baseline WHOOP recovery model while strictly aligning
    with the athlete's persistent weekly schedule preferences:
      - Monday, Tuesday, Thursday: 35–45 minutes ONLY (indoor efficiency, secondary rest candidates)
      - Wednesday & Friday: 60+ minutes (an hour or more, outdoor priority if weather allows)
      - Saturday: Dedicated weekly rest day (0 min)
      - Sunday: 60–90+ minutes (longer outdoor endurance or long indoor session)
      - Warmup/Cooldown: Progressive wattage ramps (never flat Zone 2 blocks)
      - Threshold / Sweet Spot: Diverse interval archetypes (sustained blocks, stepped ladders, criss-cross surges, pyramids, over-unders)
      - Dynamically adapts to subjective athlete notes (e.g. 'tomorrow will be zone 2 or a rest day')
    """
    from app.services.preferences_service import (
        get_day_target_config,
        get_weekday_rest_quota_and_status,
        DEFAULT_COACHING_PREFERENCES,
    )

    uid = get_current_user_id()
    rest_quota_status = get_weekday_rest_quota_and_status(ref_date=today)
    must_rest_days = rest_quota_status.get("must_rest_days", [])

    # Parse athlete subjective notes for dynamic forecast adaptation
    feedback_overrides = parse_athlete_feedback_for_outlook(custom_prompt, today, ftp)

    # 1. Base recovery progression over next 3 days (Calibrated Hybrid 3-Branch + Personal Baseline)
    stored_prefs = get_setting("coaching_preferences", None, user_id=uid)
    weekly_schedule = (
        stored_prefs.get("weekly_schedule", DEFAULT_COACHING_PREFERENCES["weekly_schedule"])
        if isinstance(stored_prefs, dict)
        else DEFAULT_COACHING_PREFERENCES["weekly_schedule"]
    )
    baseline_ctx = _load_athlete_recovery_baseline_context(
        today=today,
        today_recovery=today_recovery,
        user_id=uid,
    )
    hybrid_pred = predict_3day_recovery_hybrid(
        origin_dt=today,
        today_recovery=today_recovery,
        today_strain=today_strain,
        workout_strain=workout_strain,
        is_today=is_today,
        is_yesterday=is_yesterday,
        has_trained_today=has_trained_today,
        suffer_score=session_summary.get("suffer_score", 0) or 0,
        verdict=str(session_summary.get("verdict") or ""),
        personal_rec_mean=baseline_ctx["personal_rec_mean"],
        mean_strain=baseline_ctx["mean_strain"],
        hrv_pct_diff=baseline_ctx["hrv_pct_diff"],
        weekly_schedule=weekly_schedule,
        weekday_strain_hist=baseline_ctx["weekday_strain_hist"],
    )
    recoveries = list(hybrid_pred["recoveries"])
    outlook_days = []
    forecast_history: List[str] = []
    from app.services.workout_catalog import select_diverse_archetype
    from app.services.strain_model_service import calculate_intervals_strain
    from app.services.forecast_service import get_athlete_planned_sessions
    planned_sessions = get_athlete_planned_sessions(uid)
    active_target_plan = get_active_target_plan(uid)

    from app.services.plan_service import get_plan_pause_state
    today_pause = get_plan_pause_state(target_date=today, user_id=uid)
    is_travel_recovery = bool(today_pause.get("is_paused"))

    # Proactive weekly directive rest-day placement inside the 3-day outlook:
    # When the athlete has a weekly rest-day quota (e.g. 'one of Mon/Tue/Wed/Thu as an additional rest day')
    # and has not yet taken a rest day among those candidates this week, ensure the 3-day forecast
    # schedules one rest day when the remaining candidate window closes inside the 3-day outlook.
    planned_directive_rest_iso: Optional[str] = None
    if (
        not is_travel_recovery
        and not must_rest_days
        and len(rest_quota_status.get("rest_days_taken_in_candidates", [])) == 0
    ):
        weekday_keys = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
        week_monday = today - datetime.timedelta(days=today.weekday())
        today_iso_str = today.isoformat()
        today_cfg = get_day_target_config(today, ref_date=today)
        today_chat_plan = planned_sessions.get(today_iso_str) if isinstance(planned_sessions, dict) else None
        today_is_planned_rest = bool(
            today_cfg.get("is_default_rest")
            or today_cfg.get("is_directive_rest")
            or (
                isinstance(today_chat_plan, dict)
                and (
                    today_chat_plan.get("is_rest")
                    or int(today_chat_plan.get("duration_min") or 0) == 0
                )
            )
        )

        if has_trained_today or not today_is_planned_rest:
            cand_days = list(rest_quota_status.get("candidate_days") or [])
            future_cand_entries = []
            for w in cand_days:
                if w in weekday_keys:
                    c_dt = week_monday + datetime.timedelta(days=weekday_keys.index(w))
                    if c_dt > today:
                        future_cand_entries.append((w, c_dt))

            outlook_date_to_offset = {
                (today + datetime.timedelta(days=o)): o for o in (1, 2, 3)
            }
            if future_cand_entries:
                last_cand_dt = max(dt for _, dt in future_cand_entries)
                if last_cand_dt in outlook_date_to_offset:
                    already_rest_in_outlook = False
                    open_candidates = []
                    for w, c_dt in future_cand_entries:
                        if c_dt not in outlook_date_to_offset:
                            continue
                        off = outlook_date_to_offset[c_dt]
                        c_iso = c_dt.isoformat()
                        c_plan = planned_sessions.get(c_iso) if isinstance(planned_sessions, dict) else None
                        c_ovr = feedback_overrides.get(off)
                        if isinstance(c_plan, dict):
                            if c_plan.get("is_rest") or int(c_plan.get("duration_min") or 0) == 0:
                                already_rest_in_outlook = True
                                break
                            continue
                        if isinstance(c_ovr, dict):
                            if c_ovr.get("type") in ("rest", "zone_2_or_rest") or int(c_ovr.get("duration_min") or 0) == 0:
                                already_rest_in_outlook = True
                                break
                            continue
                        if active_target_plan and active_target_plan.get("target_date") == c_iso:
                            continue
                        sched_w = weekly_schedule.get(w, DEFAULT_COACHING_PREFERENCES["weekly_schedule"].get(w, {}))
                        is_pref_rest_cand = bool(sched_w.get("is_rest_candidate", False))
                        open_candidates.append((w, c_dt, off, recoveries[off - 1], is_pref_rest_cand))

                    if not already_rest_in_outlook and open_candidates:
                        preferred = [c for c in open_candidates if c[4]] or open_candidates
                        low_rec = [c for c in preferred if c[3] < 50]
                        if low_rec:
                            chosen = min(low_rec, key=lambda c: (c[3], c[1]))
                        else:
                            chosen = max(preferred, key=lambda c: c[1])
                        planned_directive_rest_iso = chosen[1].isoformat()

    for offset in [1, 2, 3]:
        target_date = today + datetime.timedelta(days=offset)
        rec_est = recoveries[offset - 1]
        zone = "green" if rec_est > 66 else ("yellow" if rec_est >= 34 else "red")
        date_relative = "Tomorrow" if offset == 1 else f"Day +{offset}"
        date_formatted = target_date.strftime("%a, %b %-d")

        cfg = get_day_target_config(target_date, ref_date=today)
        w_key = cfg.get("weekday_key", "")
        day_name = cfg.get("day_name", w_key.capitalize())
        min_dur = cfg.get("min_duration_min", 35)
        max_dur = cfg.get("max_duration_min", 45)
        preferred_dur = cfg.get("preferred_duration_min", 45)
        tgt_iso = target_date.isoformat()
        same_week = (target_date.isocalendar()[:2] == today.isocalendar()[:2])
        is_directive_rest = (
            (same_week and (w_key in must_rest_days))
            or cfg.get("is_directive_rest", False)
            or (tgt_iso == planned_directive_rest_iso)
        )
        is_default_rest = (cfg.get("is_default_rest", False) and not is_directive_rest) or (w_key == "saturday")
        mode = cfg.get("mode", "indoor_priority")

        has_specific_planned_session = bool(planned_sessions and tgt_iso in planned_sessions)

        day_pause = get_plan_pause_state(target_date=target_date, user_id=uid)

        # CASE -1: Plan Paused / Travel & Recovery Window Active (when no explicit session is scheduled for this date)
        if day_pause.get("is_paused") and not has_specific_planned_session:
            p_reason = day_pause.get("reason") or "Travel & Recovery"
            r_start = day_pause.get("ramp_start")
            r_days = day_pause.get("ramp_days", 0)
            ramp_tail = f" Phase-back-in ramp starts {r_start} ({r_days} days)." if (r_days and r_start) else ""
            if offset == 1:
                desc = (
                    f"Expected Recovery: ~{rec_est}% ({zone.capitalize()}). Plan Paused ({p_reason}): Light 30m cross-training & mobility session "
                    f"focusing on hips, core, and thoracic spine to ease travel fatigue without cardiovascular strain.{ramp_tail}"
                )
                item = {
                    "day_offset": offset,
                    "target_date": target_date.isoformat(),
                    "date_iso": target_date.isoformat(),
                    "date_relative": date_relative,
                    "date_formatted": date_formatted,
                    "projected_recovery": rec_est,
                    "projected_zone": zone,
                    "title": f"30-Min Light Cross-Training ({p_reason})",
                    "duration_min": 30,
                    "estimated_tss": 15,
                    "estimated_xss": 15,
                    "low_xss": 15,
                    "high_xss": 0,
                    "peak_xss": 0,
                    "focus_duration": "Active Recovery & Mobility",
                    "focus": "Cross-Training",
                    "is_travel_recovery": True,
                    "intervals": [
                        {"type": "Warmup", "duration_sec": 300, "power_low_pct": 35, "power_high_pct": 45, "cadence": 80, "name": "Dynamic Joint Mobility & Breathing"},
                        {"type": "SteadyState", "duration_sec": 1200, "power_pct": 45, "cadence": 85, "name": "Gentle Aerobic Flow / Core Stability"},
                        {"type": "Cooldown", "duration_sec": 300, "power_low_pct": 40, "power_high_pct": 35, "cadence": 80, "name": "Full Body Lengthening & Relaxation"}
                    ],
                    "ai_rationale": desc,
                    "description": desc
                }
            elif offset == 2:
                desc = (
                    f"Expected Recovery: ~{min(85, rec_est + 10)}% (Rebound). Plan Paused ({p_reason}): Dedicated rest day. "
                    f"Focus on hydration, restorative sleep, and letting autonomic nervous system fully rebound.{ramp_tail}"
                )
                item = {
                    "day_offset": offset,
                    "target_date": target_date.isoformat(),
                    "date_iso": target_date.isoformat(),
                    "date_relative": date_relative,
                    "date_formatted": date_formatted,
                    "projected_recovery": min(85, rec_est + 10),
                    "projected_zone": "green",
                    "title": f"Rest Day ({p_reason} Pause)",
                    "duration_min": 0,
                    "estimated_tss": 0,
                    "estimated_xss": 0,
                    "low_xss": 0,
                    "high_xss": 0,
                    "peak_xss": 0,
                    "focus_duration": "Rest & Recovery",
                    "focus": "Rest & Recovery",
                    "is_default_rest": True,
                    "is_travel_recovery": True,
                    "intervals": [],
                    "ai_rationale": desc,
                    "description": desc
                }
            else:
                desc = (
                    f"Expected Recovery: ~{rec_est}% ({zone.capitalize()}). Plan Paused ({p_reason}): Light 20m active recovery flush "
                    f"or walk (<50% FTP) to maintain metabolic suppleness.{ramp_tail}"
                )
                item = {
                    "day_offset": offset,
                    "target_date": target_date.isoformat(),
                    "date_iso": target_date.isoformat(),
                    "date_relative": date_relative,
                    "date_formatted": date_formatted,
                    "projected_recovery": rec_est,
                    "projected_zone": zone,
                    "title": f"20-Min Active Recovery Flush ({p_reason})",
                    "duration_min": 20,
                    "estimated_tss": 10,
                    "estimated_xss": 10,
                    "low_xss": 10,
                    "high_xss": 0,
                    "peak_xss": 0,
                    "focus_duration": "Active Flush",
                    "focus": "Active Recovery",
                    "is_travel_recovery": True,
                    "intervals": [
                        {"type": "Warmup", "duration_sec": 300, "power_low_pct": 40, "power_high_pct": 50, "cadence": 85, "name": "Gentle Spin"},
                        {"type": "SteadyState", "duration_sec": 600, "power_pct": 50, "cadence": 88, "name": "Easy Flush"},
                        {"type": "Cooldown", "duration_sec": 300, "power_low_pct": 48, "power_high_pct": 38, "cadence": 80, "name": "Spin Out"}
                    ],
                    "ai_rationale": desc,
                    "description": desc
                }
            outlook_days.append(item)
            continue

        # CASE -0.5: Phase-Back-In Progressive Ramp (following a scheduled plan pause)
        if day_pause.get("is_phase_in") and not has_specific_planned_session and not is_default_rest and not is_directive_rest:
            tier = day_pause.get("phase_in_tier") or "early_aerobic"
            ramp_idx = day_pause.get("ramp_day_index", 1)
            ramp_days = day_pause.get("ramp_days", 4)
            dur_scale = float(day_pause.get("duration_scale") or 0.7)
            base_pref = preferred_dur if preferred_dur > 0 else 45
            ramp_dur = max(25, min(base_pref, int(round((base_pref * dur_scale) / 5.0) * 5)))

            if tier == "early_aerobic" or rec_est < 50:
                zone_key = "endurance_base"
                tier_label = "Aerobic Re-Entry (Z1/Z2)"
            elif tier == "mid_tempo":
                zone_key = "tempo" if rec_est >= 55 else "endurance_base"
                tier_label = "Progressive Tempo Re-Entry" if zone_key == "tempo" else "Aerobic Base Re-Entry"
            else:
                zone_key = "sweet_spot" if rec_est >= 60 else "tempo"
                tier_label = "Sub-Threshold Re-Entry" if zone_key == "sweet_spot" else "Tempo Re-Entry"

            arch = select_diverse_archetype(
                zone_key,
                ramp_dur,
                ftp=ftp,
                exclude_ids=forecast_history,
                plan_ctx=f"Phase-Back-In Day {ramp_idx}/{ramp_days}",
                user_id=uid,
            )
            if arch.get("archetype_id"):
                forecast_history.append(arch["archetype_id"])
            st = calculate_intervals_strain(arch["intervals"], ftp=ftp)
            p_reason = day_pause.get("reason") or "Travel / Break"
            desc = (
                f"Expected Recovery: ~{rec_est}% ({zone.capitalize()}). Phase-Back-In Day {ramp_idx}/{ramp_days} after {p_reason}: "
                f"{tier_label} scaled to {ramp_dur}m ({int(round(dur_scale * 100))}% volume) to rebuild aerobic rhythm safely."
            )
            outlook_days.append({
                "day_offset": offset,
                "target_date": target_date.isoformat(),
                "date_iso": target_date.isoformat(),
                "date_relative": date_relative,
                "date_formatted": date_formatted,
                "projected_recovery": rec_est,
                "projected_zone": zone,
                "title": f"{arch['title']} (Phase-In {ramp_idx}/{ramp_days})",
                "duration_min": ramp_dur,
                "estimated_tss": arch["estimated_tss"],
                "estimated_xss": st.get("total_xss", arch["estimated_tss"]),
                "low_xss": st.get("low_xss", arch["estimated_tss"]),
                "high_xss": st.get("high_xss", 0),
                "peak_xss": st.get("peak_xss", 0),
                "focus_duration": f"Phase-Back-In • {tier_label}",
                "focus": tier_label,
                "is_phase_in": True,
                "intervals": arch["intervals"],
                "ai_rationale": desc,
                "description": desc,
            })
            continue

        # CASE 0: Directive-Mandated Rest / Easy Day (e.g. Thursday when Mon/Tue/Wed workouts are planned/logged)
        if is_directive_rest:
            supercomp_tail = (
                "to allow cellular supercompensation before Friday's ride."
                if w_key == "thursday"
                else "to satisfy your weekly rest-day directive and support cellular supercompensation for the rest of the week."
            )
            desc = (
                f"Expected Recovery: ~{max(78, rec_est)}% (Supercompensation). "
                f"Per your forward directive, {day_name} is recommended as a full rest day or gentle active recovery spin "
                f"(<55% FTP, <{int(ftp * 0.55)}W, ~15 Low XSS) {supercomp_tail}"
            )
            item = {
                "day_offset": offset,
                "target_date": target_date.isoformat(),
                "date_iso": target_date.isoformat(),
                "date_relative": date_relative,
                "date_formatted": date_formatted,
                "projected_recovery": max(78, rec_est),
                "projected_zone": "green",
                "title": "Rest Day or Easy Spin",
                "duration_min": 0,
                "estimated_tss": 0,
                "estimated_xss": 0,
                "low_xss": 0,
                "high_xss": 0,
                "peak_xss": 0,
                "focus_duration": "Rest & Recovery",
                "focus": "Rest & Recovery",
                "is_directive_rest": True,
                "intervals": [],
                "ai_rationale": desc,
                "description": desc
            }
            if offset < 3:
                recoveries[offset] = min(88, recoveries[offset] + 8)

        # CASE A: Dedicated Rest Day (e.g. Saturday)
        elif is_default_rest or mode == "rest_day":
            desc = (
                f"Expected Recovery: ~{rec_est}% ({zone.capitalize()}). Dedicated weekly rest day consistent with your scheduling preferences. "
                f"Focus on hydration, mobility, and restorative sleep before Sunday's longer endurance ride."
            )
            item = {
                "day_offset": offset,
                "target_date": target_date.isoformat(),
                "date_iso": target_date.isoformat(),
                "date_relative": date_relative,
                "date_formatted": date_formatted,
                "projected_recovery": rec_est,
                "projected_zone": zone,
                "title": "Rest & Recovery",
                "duration_min": 0,
                "estimated_tss": 0,
                "estimated_xss": 0,
                "low_xss": 0,
                "high_xss": 0,
                "peak_xss": 0,
                "focus_duration": "Rest & Recovery",
                "focus": "Rest & Recovery",
                "is_default_rest": True,
                "intervals": [],
                "ai_rationale": desc,
                "description": desc
            }

        # CASE B: Sunday (Outdoor or Long Indoor Ride)
        elif w_key == "sunday" or mode == "outdoor_or_long_indoor":
            dur = max(60, min(90, preferred_dur or 75))
            if rec_est >= 60:
                selected = select_diverse_archetype("endurance_base", dur, ftp=ftp, user_id=uid, extra_history=forecast_history)
                forecast_history.insert(0, selected["title"].lower())
                strain = calculate_intervals_strain(selected["intervals"], ftp=ftp)
                desc = (
                    f"Expected Recovery: ~{rec_est}% (Prime). Sunday volume ride ({dur} min, outdoors if weather permits, or indoor endurance). "
                    f"{selected['ai_rationale']}"
                )
                item = {
                    "day_offset": offset,
                    "target_date": target_date.isoformat(),
                    "date_iso": target_date.isoformat(),
                    "date_relative": date_relative,
                    "date_formatted": date_formatted,
                    "projected_recovery": rec_est,
                    "projected_zone": zone,
                    "title": selected["title"],
                    "duration_min": dur,
                    "estimated_tss": selected["estimated_tss"],
                    "estimated_xss": int(strain.get("total_xss", selected["estimated_tss"])),
                    "low_xss": int(strain.get("low_xss", 0)),
                    "high_xss": int(strain.get("high_xss", 0)),
                    "peak_xss": int(strain.get("peak_xss", 0)),
                    "focus_duration": strain.get("focus_duration", "Endurance / Base (>1h Focus)"),
                    "focus": selected["focus_area"],
                    "intervals": selected.get("intervals", []),
                    "ai_rationale": selected.get("ai_rationale", desc),
                    "description": desc
                }
            else:
                dur = 60
                selected = select_diverse_archetype("endurance_base", dur, ftp=ftp, user_id=uid, extra_history=forecast_history)
                forecast_history.insert(0, selected["title"].lower())
                strain = calculate_intervals_strain(selected["intervals"], ftp=ftp)
                desc = (
                    f"Expected Recovery: ~{rec_est}% ({zone.capitalize()}). Steady 60-minute Zone 2 spin "
                    f"with progressive ramp warmup and cooldown. {selected['ai_rationale']}"
                )
                item = {
                    "day_offset": offset,
                    "target_date": target_date.isoformat(),
                    "date_iso": target_date.isoformat(),
                    "date_relative": date_relative,
                    "date_formatted": date_formatted,
                    "projected_recovery": rec_est,
                    "projected_zone": zone,
                    "title": selected["title"],
                    "duration_min": 60,
                    "estimated_tss": selected["estimated_tss"],
                    "estimated_xss": int(strain.get("total_xss", selected["estimated_tss"])),
                    "low_xss": int(strain.get("low_xss", 0)),
                    "high_xss": int(strain.get("high_xss", 0)),
                    "peak_xss": int(strain.get("peak_xss", 0)),
                    "focus_duration": strain.get("focus_duration", "Endurance / Base (>1h Focus)"),
                    "focus": selected["focus_area"],
                    "intervals": selected.get("intervals", []),
                    "ai_rationale": selected.get("ai_rationale", desc),
                    "description": desc
                }

        # CASE C: Wednesday & Friday (60+ Minutes, Outdoor Priority if Weather Allows)
        elif w_key in ["wednesday", "friday"] or mode == "outdoor_priority":
            dur = max(60, min(90, preferred_dur or 60))
            if rec_est >= 66:
                selected = select_diverse_archetype("sweet_spot", dur, ftp=ftp, user_id=uid, extra_history=forecast_history)
                forecast_history.insert(0, selected["title"].lower())
                strain = calculate_intervals_strain(selected["intervals"], ftp=ftp)
                desc = (
                    f"Expected Recovery: ~{rec_est}% (Green). Prescribed {dur}+ min session consistent with your {day_name} preference (outdoors if weather permits, or indoor). "
                    f"{selected['ai_rationale']}"
                )
                item = {
                    "day_offset": offset,
                    "target_date": target_date.isoformat(),
                    "date_iso": target_date.isoformat(),
                    "date_relative": date_relative,
                    "date_formatted": date_formatted,
                    "projected_recovery": rec_est,
                    "projected_zone": zone,
                    "title": selected["title"],
                    "duration_min": dur,
                    "estimated_tss": selected["estimated_tss"],
                    "estimated_xss": int(strain.get("total_xss", selected["estimated_tss"])),
                    "low_xss": int(strain.get("low_xss", 0)),
                    "high_xss": int(strain.get("high_xss", 0)),
                    "peak_xss": int(strain.get("peak_xss", 0)),
                    "focus_duration": strain.get("focus_duration", "Climber / Sweet Spot (45:00 Focus)"),
                    "focus": selected["focus_area"],
                    "intervals": selected.get("intervals", []),
                    "ai_rationale": selected.get("ai_rationale", desc),
                    "description": desc
                }
            elif rec_est >= 45:
                selected = select_diverse_archetype("tempo", dur, ftp=ftp, user_id=uid, extra_history=forecast_history)
                forecast_history.insert(0, selected["title"].lower())
                strain = calculate_intervals_strain(selected["intervals"], ftp=ftp)
                desc = (
                    f"Expected Recovery: ~{rec_est}% (Yellow). {dur}-min steady session consistent with your {day_name} preference. "
                    f"{selected['ai_rationale']}"
                )
                item = {
                    "day_offset": offset,
                    "target_date": target_date.isoformat(),
                    "date_iso": target_date.isoformat(),
                    "date_relative": date_relative,
                    "date_formatted": date_formatted,
                    "projected_recovery": rec_est,
                    "projected_zone": zone,
                    "title": selected["title"],
                    "duration_min": dur,
                    "estimated_tss": selected["estimated_tss"],
                    "estimated_xss": int(strain.get("total_xss", selected["estimated_tss"])),
                    "low_xss": int(strain.get("low_xss", 0)),
                    "high_xss": int(strain.get("high_xss", 0)),
                    "peak_xss": int(strain.get("peak_xss", 0)),
                    "focus_duration": strain.get("focus_duration", "Rouleur (20:00 Focus)"),
                    "focus": selected["focus_area"],
                    "intervals": selected.get("intervals", []),
                    "ai_rationale": selected.get("ai_rationale", desc),
                    "description": desc
                }
            else:
                desc = (
                    f"Expected Recovery: ~{rec_est}% (Red). Easy active recovery spin (<55% FTP, <{int(ftp * 0.55)}W) or complete rest to allow full recovery."
                )
                rec_intervals = [
                    {"type": "Warmup", "duration_sec": 300, "power_low_pct": 35, "power_high_pct": 45, "cadence": 85, "name": "Gentle Spin"},
                    {"type": "SteadyState", "duration_sec": 2100, "power_pct": 48, "cadence": 88, "name": "Zone 1 Active Flush"},
                    {"type": "Cooldown", "duration_sec": 300, "power_low_pct": 45, "power_high_pct": 35, "cadence": 80, "name": "Easy Spin Out"}
                ]
                item = {
                    "day_offset": offset,
                    "target_date": target_date.isoformat(),
                    "date_iso": target_date.isoformat(),
                    "date_relative": date_relative,
                    "date_formatted": date_formatted,
                    "projected_recovery": rec_est,
                    "projected_zone": zone,
                    "title": "Active Recovery or Rest",
                    "duration_min": 45,
                    "estimated_tss": 22,
                    "estimated_xss": 22,
                    "low_xss": 22,
                    "high_xss": 0,
                    "peak_xss": 0,
                    "focus_duration": "Active Recovery (>1h Focus)",
                    "focus": "Active Recovery",
                    "intervals": rec_intervals,
                    "ai_rationale": desc,
                    "description": desc
                }

        # CASE D: Monday, Tuesday, Thursday (35–45 Minutes ONLY, Secondary Rest Candidates)
        else:
            if rec_est < 50:
                # Active flush or rest day candidate
                desc = (
                    f"Expected Recovery: ~{rec_est}% ({'Red' if rec_est < 34 else 'Yellow'}). Consistent with your preference that one of Mon/Tue/Thu serves as an extra rest day: "
                    f"35-min gentle spin (<55% FTP, <{int(ftp * 0.55)}W) or rest day to absorb recent training stress."
                )
                rec_intervals = [
                    {"type": "Warmup", "duration_sec": 300, "power_low_pct": 35, "power_high_pct": 45, "cadence": 85, "name": "Gentle Spin"},
                    {"type": "SteadyState", "duration_sec": 1500, "power_pct": 48, "cadence": 88, "name": "Zone 1 Active Flush"},
                    {"type": "Cooldown", "duration_sec": 300, "power_low_pct": 45, "power_high_pct": 35, "cadence": 80, "name": "Easy Spin Out"}
                ]
                item = {
                    "day_offset": offset,
                    "target_date": target_date.isoformat(),
                    "date_iso": target_date.isoformat(),
                    "date_relative": date_relative,
                    "date_formatted": date_formatted,
                    "projected_recovery": rec_est,
                    "projected_zone": zone,
                    "title": "Active Recovery or Rest (35m)",
                    "duration_min": 35,
                    "estimated_tss": 18,
                    "estimated_xss": 18,
                    "low_xss": 18,
                    "high_xss": 0,
                    "peak_xss": 0,
                    "focus_duration": "Active Recovery (>1h Focus)",
                    "focus": "Active Recovery",
                    "intervals": rec_intervals,
                    "ai_rationale": desc,
                    "description": desc
                }
            else:
                dur = min(45, max(35, preferred_dur or 40))
                zone_pick = "sweet_spot" if rec_est >= 66 else "tempo"
                selected = select_diverse_archetype(zone_pick, dur, ftp=ftp, user_id=uid, extra_history=forecast_history)
                forecast_history.insert(0, selected["title"].lower())
                strain = calculate_intervals_strain(selected["intervals"], ftp=ftp)
                desc = (
                    f"Expected Recovery: ~{rec_est}% (Ready). High-efficiency {dur}-minute indoor session respecting your 35–45 min weekday limit. "
                    f"{selected['ai_rationale']}"
                )
                item = {
                    "day_offset": offset,
                    "target_date": target_date.isoformat(),
                    "date_iso": target_date.isoformat(),
                    "date_relative": date_relative,
                    "date_formatted": date_formatted,
                    "projected_recovery": rec_est,
                    "projected_zone": zone,
                    "title": selected["title"],
                    "duration_min": dur,
                    "estimated_tss": selected["estimated_tss"],
                    "estimated_xss": int(strain.get("total_xss", selected["estimated_tss"])),
                    "low_xss": int(strain.get("low_xss", 0)),
                    "high_xss": int(strain.get("high_xss", 0)),
                    "peak_xss": int(strain.get("peak_xss", 0)),
                    "focus_duration": strain.get("focus_duration", "Climber / Sweet Spot (45:00 Focus)"),
                    "focus": selected["focus_area"],
                    "intervals": selected.get("intervals", []),
                    "ai_rationale": selected.get("ai_rationale", desc),
                    "description": desc
                }

        # Check for athlete Coach Chat planned sessions or active target plans
        tgt_iso = target_date.isoformat()
        chat_plan = planned_sessions.get(tgt_iso)
        if not chat_plan and active_target_plan and active_target_plan.get("target_date") == tgt_iso:
            chat_plan = {
                "title": active_target_plan.get("title", "Target Event Ride"),
                "duration_min": int(active_target_plan.get("estimated_duration_min") or 120),
                "estimated_tss": int(active_target_plan.get("estimated_tss") or 100),
                "estimated_xss": int(active_target_plan.get("estimated_tss") or 100),
                "focus_area": active_target_plan.get("intensity_type", "Target Race / Fondo"),
                "focus_duration": "Target Event",
                "description": active_target_plan.get("description", f"Target event: {active_target_plan.get('title')}"),
                "is_rest": False
            }

        if chat_plan:
            is_chat_rest = bool(
                chat_plan.get("is_rest") or
                any(k in str(chat_plan.get("title", "")).lower() for k in ["rest", "day off", "off day", "skip", "take off"])
            )
            chat_dur = 0 if is_chat_rest else int(chat_plan.get("duration_min") or chat_plan.get("duration_minutes") or 45)
            chat_tss = 0 if is_chat_rest else int(chat_plan.get("estimated_tss") or 50)
            chat_xss = 0 if is_chat_rest else int(chat_plan.get("estimated_xss") or chat_tss)

            item["title"] = chat_plan.get("title") or item["title"]
            item["duration_min"] = chat_dur
            item["estimated_tss"] = chat_tss
            item["estimated_xss"] = chat_xss
            item["low_xss"] = chat_xss if is_chat_rest or chat_tss < 40 else int(chat_xss * 0.7)
            item["high_xss"] = 0 if is_chat_rest or chat_tss < 40 else int(chat_xss * 0.3)
            item["peak_xss"] = 0
            item["focus"] = "Rest & Recovery" if is_chat_rest else (chat_plan.get("focus_area") or chat_plan.get("intensity_type") or item["focus"])
            item["focus_duration"] = "Rest & Recovery" if is_chat_rest else (chat_plan.get("focus_duration") or "Coach Chat Plan")
            item["description"] = f"🎯 Planned in Coach Chat: {chat_plan.get('description') or chat_plan.get('title')}"
            item["ai_rationale"] = item["description"]
            item["intervals"] = [] if is_chat_rest else (chat_plan.get("intervals") or item.get("intervals", []))
            item["is_coach_scheduled"] = True
            item["is_athlete_adjusted"] = True
            item["is_default_rest"] = is_chat_rest
            item["is_directive_rest"] = False

            # Adjust recovery projection for subsequent days based on this planned load
            if offset < 3:
                if chat_tss >= 80 or chat_dur >= 75:
                    recoveries[offset] = max(38, recoveries[offset] - 16)
                elif is_chat_rest:
                    recoveries[offset] = min(88, recoveries[offset] + 12)

        # Check for athlete subjective debrief note overrides (e.g. "tomorrow will be zone 2 or a rest day")
        if offset in feedback_overrides:
            ovr = feedback_overrides[offset]
            item["title"] = ovr["title"]
            item["duration_min"] = ovr["duration_min"]
            item["estimated_tss"] = ovr["estimated_tss"]
            item["estimated_xss"] = ovr["estimated_xss"]
            item["low_xss"] = ovr["low_xss"]
            item["high_xss"] = ovr["high_xss"]
            item["peak_xss"] = ovr["peak_xss"]
            item["focus"] = ovr["focus"]
            item["focus_duration"] = ovr["focus_duration"]
            item["description"] = ovr["description"]
            item["ai_rationale"] = ovr["description"]
            if "intervals" in ovr:
                item["intervals"] = ovr["intervals"]
            item["is_athlete_adjusted"] = True

        outlook_days.append(item)

    # Persist the generated 3-day forward forecast plan for workout selector integration
    try:
        from app.services.forecast_service import save_coach_forecast_plan
        save_coach_forecast_plan(uid, outlook_days)
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning("Failed to save coach forecast plan: %s", e)

    return outlook_days

def _estimate_workout_np_and_work_pct(intervals: List[Dict[str, Any]], ftp: int = 250) -> Optional[Dict[str, float]]:
    """
    Computes the expected whole-ride Normalized Power (% FTP) across all intervals
    (Warmup, Cooldown, Ramp, SteadyState, Rest, and Repeats) using Coggan 30s rolling NP,
    plus the work-block average % FTP for accurate zone classification.
    """
    if not intervals:
        return None

    safe_ftp = max(1, int(ftp or 250))
    pct_stream: List[float] = []
    work_blocks: List[tuple] = []  # (duration_sec, power_pct)

    def _to_pct(pct_val: Any, watts_val: Any, default_pct: float) -> float:
        if watts_val is not None and float(watts_val) > 0:
            return (float(watts_val) / safe_ftp) * 100.0
        if pct_val is not None and float(pct_val) > 0:
            return float(pct_val)
        return default_pct

    for iv in intervals:
        if not isinstance(iv, dict):
            continue
        seg_type = str(iv.get("type", "SteadyState")).lower()

        if seg_type in ("repeats", "intervalblock", "intervals"):
            repeat = max(1, int(iv.get("repeat", 1) or 1))
            on_dur = max(0, int(iv.get("on_duration_sec", 0) or 0))
            off_dur = max(0, int(iv.get("off_duration_sec", 0) or 0))
            on_pct = _to_pct(iv.get("on_power_pct"), iv.get("on_watts"), 95.0)
            off_pct = _to_pct(iv.get("off_power_pct"), iv.get("off_watts"), 55.0)
            for _ in range(repeat):
                if on_dur > 0:
                    pct_stream.extend([on_pct] * on_dur)
                if off_dur > 0:
                    pct_stream.extend([off_pct] * off_dur)
            if on_dur > 0 and on_pct > 40:
                work_blocks.append((repeat * on_dur, on_pct))
        elif seg_type in ("warmup", "cooldown", "ramp") or (
            iv.get("power_pct") is None
            and (iv.get("power_low_pct") is not None or iv.get("power_high_pct") is not None)
        ):
            dur = max(0, int(iv.get("duration_sec", 0) or 0))
            if dur <= 0:
                continue
            p_low = _to_pct(iv.get("power_low_pct"), iv.get("low_watts"), 50.0)
            p_high = _to_pct(iv.get("power_high_pct"), iv.get("high_watts"), 75.0)
            if dur == 1:
                pct_stream.append((p_low + p_high) / 2.0)
            else:
                step = (p_high - p_low) / float(dur - 1)
                pct_stream.extend(p_low + i * step for i in range(dur))
            if seg_type == "ramp":
                avg_p = (p_low + p_high) / 2.0
                if avg_p > 40:
                    work_blocks.append((dur, avg_p))
        else:
            dur = max(0, int(iv.get("duration_sec", 0) or 0))
            if dur <= 0:
                continue
            p_pct = _to_pct(
                iv.get("power_pct"),
                iv.get("power_watts") or iv.get("target_watts"),
                65.0,
            )
            pct_stream.extend([p_pct] * dur)
            if seg_type != "rest" and p_pct > 40:
                work_blocks.append((dur, p_pct))

    n = len(pct_stream)
    if n == 0:
        return None

    if n >= 30:
        window_sum = sum(pct_stream[:30])
        p4_sum = (window_sum / 30.0) ** 4
        count = 1
        for i in range(30, n):
            window_sum += pct_stream[i] - pct_stream[i - 30]
            p4_sum += (window_sum / 30.0) ** 4
            count += 1
        whole_ride_np_pct = (p4_sum / count) ** 0.25
    else:
        whole_ride_np_pct = (sum(p ** 4 for p in pct_stream) / n) ** 0.25

    primary_blocks = [(d, p) for d, p in work_blocks if p > 60]
    zone_blocks = primary_blocks if primary_blocks else work_blocks
    if zone_blocks:
        tot_w_dur = sum(d for d, _ in zone_blocks)
        work_avg_pct = sum(d * p for d, p in zone_blocks) / max(1, tot_w_dur)
    else:
        work_avg_pct = whole_ride_np_pct

    return {
        "whole_ride_np_pct": whole_ride_np_pct,
        "work_avg_pct": work_avg_pct,
    }


def resolve_day_prescribed_target(
    date_str: str,
    workout_recovery: int,
    ftp: int = 250,
    user_id: Optional[str] = None,
    is_today: bool = False
) -> Dict[str, Any]:
    """
    Resolves the prescribed workout intensity and target zone for an evaluated workout day.
    Prioritizes:
    1. Specifically scheduled workout for that date (get_scheduled_workout_for_date)
    2. Planned session from Coach Chat / Forecast (get_athlete_planned_sessions)
    3. Active today's workout prescription from workout_cache (if evaluating today)
    4. Day Target Config weekly schedule preferences (e.g. rest day, 35-45m cap, indoor/outdoor)
    5. Fallback to Whoop recovery baseline (only if no schedule/plan exists)
    """
    uid = user_id or get_current_user_id()

    # 1. Scheduled workout for this date
    from app.database import get_scheduled_workout_for_date
    scheduled_w = get_scheduled_workout_for_date(date_str, user_id=uid)

    # 2. Planned session for this date
    from app.services.forecast_service import get_athlete_planned_sessions
    planned_sessions = get_athlete_planned_sessions(user_id=uid)
    planned_session = planned_sessions.get(date_str) if planned_sessions else None

    # 3. Active prescribed workout if evaluating today
    active_prescribed = None
    if is_today:
        try:
            from app.routers.workouts import get_current_workout_cache
            w_cache = get_current_workout_cache()
            active_prescribed = (w_cache.get("workout_primary") or w_cache.get("workout_custom_replaced")) if w_cache else None
        except Exception:
            active_prescribed = None

    # 4. Weekly schedule / Day Target config
    day_cfg = None
    try:
        act_d = datetime.date.fromisoformat(date_str)
        from app.services.preferences_service import get_day_target_config
        day_cfg = get_day_target_config(act_d)
    except Exception:
        pass

    target_obj = scheduled_w or planned_session or active_prescribed
    planned_dur_min = None
    if target_obj and isinstance(target_obj, dict):
        raw_dur = target_obj.get("duration_minutes") or target_obj.get("duration_min")
        if raw_dur is not None:
            try:
                planned_dur_min = int(raw_dur)
            except Exception:
                planned_dur_min = None

    def _pack(target_pct_ftp: int, target_zone: str, target_title: str, source: str) -> Dict[str, Any]:
        return {
            "target_pct_ftp": target_pct_ftp,
            "target_zone": target_zone,
            "target_title": target_title,
            "source": source,
            "planned_duration_min": planned_dur_min,
            "day_cfg": day_cfg,
        }

    if target_obj and isinstance(target_obj, dict):
        title = target_obj.get("title", "")
        focus = (target_obj.get("focus_area") or target_obj.get("focus") or target_obj.get("description") or title).lower()
        opt_type = (target_obj.get("option_type") or "").lower()
        intervals = target_obj.get("intervals") or []
        is_rest = target_obj.get("is_rest") or (opt_type == "rest") or ("rest" in title.lower() and "interval" not in title.lower())

        # Compute expected whole-ride Normalized Power (% FTP) across all intervals
        # (including Warmup, Cooldown, Rest, and Repeats) so target matches actual ride NP.
        np_stats = _estimate_workout_np_and_work_pct(intervals, ftp=ftp)
        if np_stats and not is_rest:
            pct = round(np_stats["whole_ride_np_pct"])
            zone_pct = round(np_stats["work_avg_pct"])
            if zone_pct <= 55:
                zone = "Zone 1 Active Recovery"
            elif zone_pct <= 75:
                zone = "Zone 2 Aerobic Base"
            elif zone_pct <= 85:
                zone = "Zone 3 Tempo"
            elif zone_pct <= 94:
                zone = "Sweet Spot"
            elif zone_pct <= 105:
                zone = "Threshold"
            else:
                zone = "VO2 Max"
            return _pack(pct, zone, title or zone, "prescribed_intervals")

        if is_rest:
            return _pack(50, "Rest & Recovery", title or "Rest & Recovery", "scheduled_rest")

        if any(k in focus for k in ["recovery", "flush", "active recovery", "gentle spin"]):
            return _pack(50, "Zone 1 Active Recovery", title or "Active Recovery Flush", "prescribed_recovery")

        if any(k in focus for k in ["zone 2", "endurance", "aerobic base", "base flush", "easy base", "cruise"]):
            return _pack(70, "Zone 2 Aerobic Base", title or "Zone 2 Aerobic Base", "prescribed_endurance")

        if any(k in focus for k in ["tempo", "zone 3"]):
            return _pack(80, "Zone 3 Tempo", title or "Tempo Cruise", "prescribed_tempo")

        if "sweet spot" in focus:
            return _pack(88, "Sweet Spot", title or "Sweet Spot Sustained", "prescribed_sweet_spot")

        if any(k in focus for k in ["threshold", "over-under", "over under", "ladder"]):
            return _pack(98, "Threshold", title or "Threshold Intervals", "prescribed_threshold")

        if any(k in focus for k in ["vo2", "anaerobic", "microburst", "climb"]):
            return _pack(110, "VO2 Max", title or "VO2 Max Climbing", "prescribed_vo2")

    # 5. Check Day Config (e.g. dedicated rest day or directive rest)
    if day_cfg and (day_cfg.get("is_default_rest") or day_cfg.get("is_directive_rest")):
        return _pack(50, "Rest & Recovery", day_cfg.get("notes") or "Scheduled Rest Day", "weekly_rest_directive")

    # 6. Fallback: Whoop recovery baseline (when no scheduled or updated workout was prescribed)
    if workout_recovery < 34:
        pct = 50
        zone = "Zone 1 Active Recovery"
    elif workout_recovery <= 66:
        pct = 66
        zone = "Zone 2 Aerobic Base"
    else:
        pct = 90
        zone = "Sweet Spot / VO2 Max"

    return _pack(pct, zone, zone, "recovery_baseline")

def build_daily_review_and_outlook_local(
    whoop_data: Dict[str, Any],
    trailing_strava: Dict[str, Any],
    today_acts: List[Dict[str, Any]],
    latest_act: Optional[Dict[str, Any]],
    program: Dict[str, Any],
    ftp: int = 250,
    max_hr: int = 185,
    custom_prompt: str = "",
    day_acts: Optional[List[Dict[str, Any]]] = None
) -> Dict[str, Any]:
    """
    Generates a deep physiological Debrief of completed workouts
    and a forward-looking 3-day training outlook based on acute fatigue decay.
    Accurately distinguishes sessions completed today vs. yesterday/earlier,
    and aggregates multiple workouts on the same day collectively.
    """
    today = get_athlete_date()
    today_iso = today.isoformat()
    yesterday_iso = (today - datetime.timedelta(days=1)).isoformat()
    
    today_recovery = int(whoop_data.get("recovery_score", 50))
    today_hrv = float(whoop_data.get("hrv_rmssd", 40.0))
    today_strain = float(whoop_data.get("day_strain", 0.0))
    sleep_score = int(whoop_data.get("sleep_performance", 85))
    sleep_needed = float(whoop_data.get("sleep_needed_hours", 8.0))
    
    acute_tss = int(trailing_strava.get("acute_weighted_tss", 0))
    total_tss = int(trailing_strava.get("total_tss", 0))
    load_profile = trailing_strava.get("load_profile", "Evenly Distributed")
    
    has_trained_today = len(today_acts) > 0

    # Resolve all sessions completed on the evaluated day
    if day_acts is not None:
        evaluated_acts = list(day_acts)
    elif has_trained_today:
        evaluated_acts = list(today_acts)
    elif latest_act:
        evaluated_acts = [latest_act]
    else:
        evaluated_acts = []
    
    # 1. EVALUATION OF COMPLETED SESSION(S)
    if evaluated_acts:
        from app.services.strain_model_service import calculate_activity_strain

        # Sort chronologically so session 1 is first effort of the day
        sorted_acts = sorted(evaluated_acts, key=lambda a: a.get("start_date") or "")

        # Categorize cycling vs cross-training activities
        cycling_acts = [a for a in evaluated_acts if is_cycling_sport(a.get("sport_type") or a.get("type", ""), a.get("name", ""))]
        has_cycling = bool(cycling_acts)

        # Identify primary session (prioritize primary cycling effort if cycling took place)
        if has_cycling:
            primary_act = max(
                cycling_acts,
                key=lambda a: (
                    (a.get("kilojoules") or 0)
                    or (int(a.get("moving_time_sec", 0) or 0) * float(a.get("weighted_average_watts") or a.get("average_watts") or 0.0))
                    or int(a.get("suffer_score") or 0)
                    or int(a.get("moving_time_sec", 0) or 0)
                )
            )
        else:
            primary_act = max(
                evaluated_acts,
                key=lambda a: (
                    int(a.get("suffer_score") or 0)
                    or int(a.get("moving_time_sec", 0) or 0)
                )
            )

        # Collective duration, distance, elevation, suffer score
        act_sec = sum(int(a.get("moving_time_sec", 0) or 0) for a in evaluated_acts)
        act_min = act_sec // 60
        act_dist_km = round(sum(float(a.get("distance_meters", 0) or 0) for a in evaluated_acts) / 1000.0, 1)
        act_elev_m = sum(int(a.get("total_elevation_gain", 0) or 0) for a in evaluated_acts)
        act_suffer = sum(int(a.get("suffer_score") or 0) for a in evaluated_acts)

        # Coggan 4th-power normalized power across CYCLING sessions only
        if has_cycling:
            total_weighted_p4 = 0.0
            total_p_dur = 0
            for a in cycling_acts:
                dur = int(a.get("moving_time_sec", 0) or 0)
                w = float(a.get("weighted_average_watts") or a.get("average_watts") or 0.0)
                if dur > 0 and w > 0:
                    total_weighted_p4 += dur * (w ** 4)
                    total_p_dur += dur
            if total_p_dur > 0 and total_weighted_p4 > 0:
                act_watts = round((total_weighted_p4 / total_p_dur) ** 0.25)
            else:
                act_watts = round(primary_act.get("weighted_average_watts") or primary_act.get("average_watts") or 0.0)

            pct_ftp = round((act_watts / max(1, ftp)) * 100) if act_watts > 0 else 65
            primary_watts = round(primary_act.get("weighted_average_watts") or primary_act.get("average_watts") or 0.0)
            primary_pct_ftp = round((primary_watts / max(1, ftp)) * 100) if primary_watts > 0 else 65
        else:
            act_watts = 0
            pct_ftp = 0
            primary_watts = 0
            primary_pct_ftp = 0

        # Time-weighted average Heart Rate across all sessions
        total_hr_dur = 0
        total_hr_weighted = 0.0
        for a in evaluated_acts:
            dur = int(a.get("moving_time_sec", 0) or 0)
            hr = float(a.get("average_heartrate") or 0.0)
            if dur > 0 and hr > 0:
                total_hr_weighted += dur * hr
                total_hr_dur += dur
        if total_hr_dur > 0:
            act_hr = round(total_hr_weighted / total_hr_dur)
        else:
            act_hr = round(primary_act.get("average_heartrate") or 0)

        # Individual session breakdown and cumulative 3-tier strain
        sessions_list = []
        total_power_tss = 0
        total_calculated_tss = 0
        total_low_xss = 0.0
        total_high_xss = 0.0
        total_peak_xss = 0.0
        total_xss = 0.0
        min_w_bal_pct = 100.0

        for a in sorted_acts:
            s_is_cycling = is_cycling_sport(a.get("sport_type") or a.get("type", ""), a.get("name", ""))
            s_sec = int(a.get("moving_time_sec", 0) or 0)
            s_min = s_sec // 60
            s_watts = round(a.get("weighted_average_watts") or a.get("average_watts") or 0.0) if s_is_cycling else 0
            s_hr = round(a.get("average_heartrate") or 0)
            s_dist_km = round(float(a.get("distance_meters", 0) or 0) / 1000.0, 1)
            s_elev_m = int(a.get("total_elevation_gain", 0) or 0)
            s_suffer = int(a.get("suffer_score") or 0)

            if s_is_cycling and s_sec > 0 and s_watts > 0 and ftp > 0:
                s_if = s_watts / ftp
                s_p_tss = round((s_sec * s_watts * s_if) / (ftp * 3600.0) * 100)
            else:
                s_p_tss = 0

            s_strain = calculate_activity_strain(a, ftp=ftp)
            s_tot_xss = float(s_strain.get("total_xss", 0.0))
            s_calc_tss = s_p_tss if (s_is_cycling and s_p_tss > 0) else (s_suffer if s_suffer > 0 else int(s_tot_xss))

            total_power_tss += s_p_tss
            total_calculated_tss += s_calc_tss
            total_low_xss += float(s_strain.get("low_xss", 0.0))
            total_high_xss += float(s_strain.get("high_xss", 0.0))
            total_peak_xss += float(s_strain.get("peak_xss", 0.0))
            total_xss += s_tot_xss
            if float(s_strain.get("min_w_bal_pct", 100.0)) < min_w_bal_pct:
                min_w_bal_pct = float(s_strain.get("min_w_bal_pct", 100.0))

            sessions_list.append({
                "id": str(a.get("id_str") or a.get("id") or ""),
                "name": a.get("name", "Ride" if s_is_cycling else "Cross-Training"),
                "is_primary": (a is primary_act),
                "is_cross_training": not s_is_cycling,
                "sport_type": a.get("sport_type") or a.get("type", "Ride" if s_is_cycling else "Cross-Training"),
                "moving_time_sec": s_sec,
                "moving_time_min": s_min,
                "moving_time_formatted": f"{s_min // 60}h {s_min % 60}m" if s_min >= 60 else f"{s_min}m",
                "distance_km": s_dist_km,
                "distance_miles": round(s_dist_km * 0.621371, 1),
                "elevation_m": s_elev_m,
                "elevation_ft": int(s_elev_m * 3.28084),
                "weighted_watts": s_watts if s_is_cycling else None,
                "avg_hr": s_hr,
                "suffer_score": s_suffer,
                "tss": s_calc_tss,
                "pct_ftp": round((s_watts / max(1, ftp)) * 100) if (s_is_cycling and s_watts > 0) else None,
                "total_xss": round(s_tot_xss, 1),
                "focus_duration": s_strain.get("focus_duration", "Endurance")
            })

        power_tss = total_power_tss
        calculated_tss = total_calculated_tss

        # Composite strain data object
        primary_strain = calculate_activity_strain(primary_act, ftp=ftp)
        act_strain = {
            "low_xss": round(total_low_xss, 1),
            "high_xss": round(total_high_xss, 1),
            "peak_xss": round(total_peak_xss, 1),
            "total_xss": round(total_xss, 1),
            "min_w_bal_pct": round(min_w_bal_pct, 1),
            "battery_depleted_pct": round(100.0 - min_w_bal_pct, 1),
            "focus_duration": primary_strain.get("focus_duration", "Endurance / Century (>1h Focus)")
        }

        # Activity Title
        if len(evaluated_acts) > 1:
            other_names = [a.get("name", "Ride") for a in sorted_acts if a is not primary_act]
            if len(sorted_acts) == 2:
                act_name = f"2 Sessions: {primary_act.get('name', 'Main Session')} + {other_names[0]}"
            else:
                act_name = f"{len(sorted_acts)} Sessions: {primary_act.get('name', 'Main Session')} (+{len(other_names)} more)"
        else:
            act_name = evaluated_acts[0].get("name", "Ride")

        # Determine activity date
        act_date_str = get_activity_date_str(primary_act or evaluated_acts[0])
        is_today = (act_date_str == today_iso)
        is_yesterday = (act_date_str == yesterday_iso)
        
        try:
            act_d = datetime.date.fromisoformat(act_date_str)
            days_ago = (today - act_d).days
            date_display = act_d.strftime("%A, %b ") + str(act_d.day)
        except Exception:
            days_ago = 0 if is_today else (1 if is_yesterday else 2)
            date_display = act_date_str

        if is_today:
            relative_day_label = "Today"
        elif is_yesterday:
            relative_day_label = "Yesterday"
        else:
            relative_day_label = f"{days_ago} Days Ago"

        # Query Whoop telemetry specifically for the date the activity occurred
        workout_whoop = get_whoop_for_date(act_date_str)
        if workout_whoop:
            workout_recovery = int(workout_whoop.get("recovery_score") or 50)
            workout_strain = float(workout_whoop.get("day_strain") or 0.0)
            workout_hrv = float(workout_whoop.get("hrv_rmssd") or 40.0)
        elif is_today:
            workout_recovery = today_recovery
            workout_strain = today_strain
            workout_hrv = today_hrv
        else:
            workout_recovery = 50
            workout_strain = 12.0
            workout_hrv = 35.0

        # Resolve prescribed target taking into account updated schedule, planned sessions, and weekly preferences
        prescribed_info = resolve_day_prescribed_target(
            date_str=act_date_str,
            workout_recovery=workout_recovery,
            ftp=ftp,
            user_id=get_current_user_id(),
            is_today=is_today
        )
        target_pct_ftp = prescribed_info["target_pct_ftp"]
        target_zone_name = prescribed_info["target_zone"]
        prescribed_title = prescribed_info["target_title"]
        prescribed_source = prescribed_info["source"]

        # Pacing diff: evaluate against primary effort (or combined) so cooldown doesn't penalize
        diff_pct_primary = abs(primary_pct_ftp - target_pct_ftp)
        diff_pct_combined = abs(pct_ftp - target_pct_ftp)
        diff_pct = min(diff_pct_primary, diff_pct_combined)
        compliance_score = max(55, min(99, 100 - int(diff_pct * 1.5)))

        is_multi = len(evaluated_acts) > 1

        if not has_cycling:
            verdict = "Cross-Training Completed"
            verdict_badge = "🏃 Cross-Training"
            verdict_color = "emerald"
            compliance_score = 95
            sport_label = primary_act.get("sport_type") or primary_act.get("type", "Cross-Training")
            if is_multi:
                assessment_text = (
                    f"Completed {len(evaluated_acts)} cross-training sessions on {date_display} ({relative_day_label}) "
                    f"({act_min}m combined, {calculated_tss} TSS, {workout_strain:.1f} Whoop strain). This aerobic cross-training stimulus "
                    f"developed cardiovascular fitness and overall conditioning while sparing cycling pedal musculature. "
                    f"Systemic fatigue is factored into your recovery ({today_recovery}% today)."
                )
            else:
                assessment_text = (
                    f"Completed cross-training session '{act_name}' ({act_min}m, {calculated_tss} TSS, {act_hr} bpm avg HR, "
                    f"{workout_strain:.1f} Whoop strain). This non-cycling {sport_label} workout stimulated cardiovascular conditioning "
                    f"and aerobic endurance while giving cycling-specific pedal musculature an active absorption stimulus. "
                    f"Systemic fatigue has been factored into your recovery ({today_recovery}% today)."
                )
        elif diff_pct <= 8:
            verdict = "Execution Bullseye"
            verdict_badge = "🎯 Target Mastered"
            verdict_color = "emerald"
            if is_multi:
                if is_today:
                    assessment_text = (
                        f"Outstanding multi-session execution today across {len(evaluated_acts)} workouts ({act_min}m combined, "
                        f"{act_watts}W combined NP, {calculated_tss} TSS). Your primary effort '{primary_act.get('name')}' nailed your target "
                        f"({primary_pct_ftp}% FTP, {primary_watts}W NP) aligning with your {workout_recovery}% Whoop recovery, "
                        f"followed by an active recovery flush to clear lactate without adding cardiac fatigue ({act_hr} bpm avg). "
                        f"Both sessions collectively built quality aerobic stimulus ({workout_strain:.1f} Whoop strain)."
                    )
                elif is_yesterday:
                    assessment_text = (
                        f"Outstanding multi-session execution yesterday across {len(evaluated_acts)} workouts ({act_min}m combined, "
                        f"{act_watts}W combined NP, {calculated_tss} TSS). Your primary session '{primary_act.get('name')}' locked onto your "
                        f"{target_zone_name} target ({primary_pct_ftp}% FTP, {primary_watts}W NP), followed by a dedicated cooldown spin. "
                        f"Logging {calculated_tss} TSS and {workout_strain:.1f} strain on {workout_recovery}% recovery protected systemic fatigue, "
                        f"keeping today's readiness at {today_recovery}%."
                    )
                else:
                    assessment_text = (
                        f"Disciplined multi-session training across {len(evaluated_acts)} workouts on {date_display} ({relative_day_label}) "
                        f"({act_min}m combined, {act_watts}W combined NP, {calculated_tss} TSS, {workout_strain:.1f} Whoop strain). "
                        f"Today's recovery sits at {today_recovery}%."
                    )
            else:
                if is_today:
                    assessment_text = (
                        f"Outstanding discipline during today's '{act_name}' ({act_min}m, {act_watts}W NP, {pct_ftp}% FTP). "
                        f"You matched your {workout_recovery}% Whoop recovery by holding power within your target "
                        f"{target_zone_name} ceiling ({workout_strain:.1f} Whoop day strain). Your average heart rate ({act_hr} bpm) "
                        f"indicates clean aerobic effort without excessive strain."
                    )
                elif is_yesterday:
                    assessment_text = (
                        f"Outstanding pacing discipline during yesterday's '{act_name}' ({act_min}m, {act_watts}W NP, {pct_ftp}% FTP). "
                        f"You executed to your {workout_recovery}% Whoop recovery baseline, logging {calculated_tss} TSS and "
                        f"{workout_strain:.1f} day strain within your target {target_zone_name}. This balanced aerobic stimulus "
                        f"protected recovery, keeping today's readiness at {today_recovery}% ({today_strain:.1f} strain today)."
                    )
                else:
                    assessment_text = (
                        f"Disciplined pacing in '{act_name}' on {date_display} ({relative_day_label}) ({act_min}m, {act_watts}W NP, {pct_ftp}% FTP, "
                        f"{workout_strain:.1f} strain on {workout_recovery}% recovery). Today's recovery sits at {today_recovery}%."
                    )
        elif primary_pct_ftp > target_pct_ftp + 8:
            verdict = "Intensity Overreach"
            verdict_badge = "⚠️ Exceeded Target Zone"
            verdict_color = "amber"
            if is_multi:
                if is_today:
                    assessment_text = (
                        f"Across today's {len(evaluated_acts)} sessions ({act_min}m combined, {calculated_tss} TSS), the primary effort "
                        f"'{primary_act.get('name')}' pushed power ({primary_pct_ftp}% FTP, {primary_watts}W NP) above your prescribed "
                        f"{target_zone_name} target. While following with a cooldown spin aided metabolic clearing, accumulating {workout_strain:.1f} "
                        f"Whoop strain on {workout_recovery}% recovery elevates acute fatigue. Prioritize recovery tonight."
                    )
                elif is_yesterday:
                    assessment_text = (
                        f"In yesterday's {len(evaluated_acts)} sessions ({act_min}m combined, {calculated_tss} TSS), your primary effort "
                        f"'{primary_act.get('name')}' pushed power ({primary_pct_ftp}% FTP, {primary_watts}W NP) above your {target_zone_name} "
                        f"target. Even with a cooldown spin, {workout_strain:.1f} Whoop strain on {workout_recovery}% recovery drove today's "
                        f"recovery dip to {today_recovery}%. Today serves as an absorption day to clear fatigue."
                    )
                else:
                    assessment_text = (
                        f"High-intensity multi-session load on {date_display} ({relative_day_label}) ({act_min}m, {calculated_tss} TSS, {workout_strain:.1f} strain). "
                        f"Today's recovery sits at {today_recovery}%."
                    )
            else:
                if is_today:
                    assessment_text = (
                        f"In today's session '{act_name}' ({act_min}m, {act_watts}W NP, {pct_ftp}% FTP), power was pushed {diff_pct}% "
                        f"above your prescribed {target_zone_name} target. While cardiovascular stimulus was strong "
                        f"({calculated_tss} TSS logged, {workout_strain:.1f} Whoop strain), digging into anaerobic and sweet-spot reserves "
                        f"on a {workout_recovery}% recovery day shifts your acute fatigue load upward. "
                        f"Prioritize hydration and sleep tonight to ensure tomorrow's adaptation."
                    )
                elif is_yesterday:
                    assessment_text = (
                        f"In yesterday's session '{act_name}' ({act_min}m, {act_watts}W NP, {pct_ftp}% FTP), power was pushed {diff_pct}% "
                        f"above your prescribed {target_zone_name} target. You logged {calculated_tss} TSS and accumulated a heavy "
                        f"{workout_strain:.1f} Whoop day strain against a {workout_recovery}% recovery baseline. Digging into anaerobic "
                        f"and sweet-spot reserves yesterday is the primary driver of today's recovery dip to {today_recovery}% "
                        f"(with {today_strain:.1f} Whoop strain accumulated so far today). With today serving as an absorption day, "
                        f"prioritize restorative sleep tonight to clear residual glycogen debt and unlock tomorrow's rebound."
                    )
                else:
                    assessment_text = (
                        f"In '{act_name}' on {date_display} ({relative_day_label}) ({act_min}m, {act_watts}W NP, {pct_ftp}% FTP), power was pushed {diff_pct}% "
                        f"above your prescribed {target_zone_name} target ({calculated_tss} TSS logged, {workout_strain:.1f} Whoop strain on "
                        f"{workout_recovery}% recovery). Today's recovery sits at {today_recovery}% with {today_strain:.1f} daytime strain."
                    )
        else:
            verdict = "Conservative Pacing"
            verdict_badge = "🛡️ Recovery Preserved"
            verdict_color = "cyan"
            if is_multi:
                if is_today:
                    assessment_text = (
                        f"Controlled volume across today's {len(evaluated_acts)} sessions ({act_min}m combined, {calculated_tss} TSS, {act_hr} bpm avg). "
                        f"Both '{primary_act.get('name')}' and your additional spin kept physiological stress conservative ({workout_strain:.1f} Whoop strain), "
                        f"preserving energy reserves for high-intensity work ahead."
                    )
                elif is_yesterday:
                    assessment_text = (
                        f"Controlled volume across yesterday's {len(evaluated_acts)} sessions ({act_min}m combined, {calculated_tss} TSS). "
                        f"Cardiac stress remained modest ({act_hr} bpm avg), supporting today's recovery rebound to {today_recovery}%."
                    )
                else:
                    assessment_text = (
                        f"Conservative multi-session volume on {date_display} ({relative_day_label}) ({act_min}m combined, {calculated_tss} TSS). "
                        f"Today's recovery sits at {today_recovery}%."
                    )
            else:
                if is_today:
                    assessment_text = (
                        f"Controlled session in today's '{act_name}' ({act_min}m, {act_watts}W NP, {pct_ftp}% FTP). "
                        f"You kept cardiac stress low ({act_hr} bpm), absorbing an easy active recovery stimulus "
                        f"({workout_strain:.1f} Whoop day strain). Your energy reserves remain well-protected for upcoming training."
                    )
                elif is_yesterday:
                    assessment_text = (
                        f"Controlled session during yesterday's '{act_name}' ({act_min}m, {act_watts}W NP, {pct_ftp}% FTP, "
                        f"{workout_strain:.1f} day strain). You kept cardiac stress low ({act_hr} bpm), preserving energy "
                        f"and supporting today's recovery ({today_recovery}%)."
                    )
                else:
                    assessment_text = (
                        f"Controlled session in '{act_name}' on {date_display} ({relative_day_label}) ({act_min}m, {act_watts}W NP, {pct_ftp}% FTP, "
                        f"{workout_strain:.1f} strain on {workout_recovery}% recovery). Today's recovery sits at {today_recovery}%."
                    )

        active_plan = get_active_target_plan()
        uid = get_current_user_id()
        act_max_hr = round(max((float(a.get("max_heartrate") or 0.0) for a in evaluated_acts), default=0.0))

        primary_streams = None
        if has_cycling and primary_act:
            try:
                from app.services.strava_service import get_or_fetch_activity_streams
                primary_streams = get_or_fetch_activity_streams(primary_act, user_id=uid)
            except Exception:
                primary_streams = None

        from app.services.debrief_analytics import build_four_pillar_debrief
        four_pillars = build_four_pillar_debrief(
            has_cycling=has_cycling,
            primary_act=primary_act,
            primary_watts=primary_watts,
            primary_pct_ftp=primary_pct_ftp,
            act_min=act_min,
            act_hr=act_hr,
            act_max_hr=act_max_hr,
            max_hr=max_hr,
            calculated_tss=calculated_tss,
            low_xss=act_strain.get("low_xss", 0.0),
            high_xss=act_strain.get("high_xss", 0.0),
            peak_xss=act_strain.get("peak_xss", 0.0),
            total_xss=act_strain.get("total_xss", 0.0),
            battery_depleted_pct=act_strain.get("battery_depleted_pct", 0.0),
            workout_strain=workout_strain,
            workout_recovery=workout_recovery,
            workout_hrv=workout_hrv,
            today_recovery=today_recovery,
            today_hrv=today_hrv,
            sleep_score=sleep_score,
            acute_tss=acute_tss,
            program=program,
            active_plan=active_plan,
            day_cfg=prescribed_info.get("day_cfg"),
            prescribed_info=prescribed_info,
            is_today=is_today,
            is_yesterday=is_yesterday,
            act_date_str=act_date_str,
            today=today,
            ftp=ftp,
            user_id=uid,
            streams=primary_streams,
            evaluated_acts=evaluated_acts,
            custom_prompt=custom_prompt,
        )

        # Enrich local fallback assessment_text with non-circular physiological, PR & goal highlights
        phys_p = four_pillars["physiological_response"]
        read_p = four_pillars["readiness_fit"]
        goal_p = four_pillars["goal_progress"]
        sess_prs = four_pillars.get("session_power_prs") or {}
        extra_bits = []
        if sess_prs.get("has_prs") and sess_prs.get("summary_text"):
            extra_bits.append(str(sess_prs["summary_text"]))
        if has_cycling and phys_p.get("ef") is not None:
            if phys_p.get("ef_delta_pct") is not None:
                extra_bits.append(f"Efficiency Factor was {phys_p['ef']:.2f} ({phys_p['ef_delta_pct']:+.1f}% vs. baseline).")
            else:
                extra_bits.append(f"Efficiency Factor registered {phys_p['ef']:.2f}.")
        if phys_p.get("decoupling_pct") is not None:
            extra_bits.append(f"Aerobic decoupling (Pw:Hr) was {phys_p['decoupling_pct']:.1f}%.")
        if read_p.get("status"):
            extra_bits.append(f"Readiness Fit: {read_p['status']} ({read_p['recommended_tier']}).")
        if goal_p.get("weekly_tss_target"):
            extra_bits.append(
                f"Long-Term Goal ('{goal_p['goal_title']}'): {goal_p['weekly_tss_actual']}/{goal_p['weekly_tss_target']} weekly TSS ({goal_p['status']})."
            )
        if extra_bits:
            assessment_text = f"{assessment_text} {' '.join(extra_bits)}"

        session_summary = {
            "title": act_name,
            "is_today": is_today,
            "is_yesterday": is_yesterday,
            "relative_day_label": relative_day_label,
            "date": act_date_str,
            "date_display": date_display,
            "moving_time_formatted": f"{act_min // 60}h {act_min % 60}m" if act_min >= 60 else f"{act_min}m",
            "moving_time_min": act_min,
            "distance_km": act_dist_km,
            "distance_miles": round(act_dist_km * 0.621371, 1),
            "elevation_m": act_elev_m,
            "elevation_ft": int(act_elev_m * 3.28084),
            "weighted_watts": act_watts,
            "pct_ftp": pct_ftp,
            "avg_hr": act_hr,
            "suffer_score": act_suffer,
            "power_tss": power_tss,
            "calculated_tss": calculated_tss,
            "compliance_score": compliance_score,
            "verdict": verdict,
            "verdict_badge": verdict_badge,
            "verdict_color": verdict_color,
            "assessment_text": assessment_text,
            "workout_strain": workout_strain,
            "workout_recovery": workout_recovery,
            "today_strain": today_strain,
            "today_recovery": today_recovery,
            "day_strain": workout_strain if not is_today else today_strain,
            "target_zone": target_zone_name,
            "target_watts": int(ftp * (target_pct_ftp / 100.0)),
            "target_pct_ftp": target_pct_ftp,
            "prescribed_workout_title": prescribed_title,
            "prescribed_source": prescribed_source,
            "low_strain_xss": act_strain.get("low_xss", 0.0),
            "high_strain_xss": act_strain.get("high_xss", 0.0),
            "peak_strain_xss": act_strain.get("peak_xss", 0.0),
            "total_xss": act_strain.get("total_xss", 0.0),
            "min_w_bal_pct": act_strain.get("min_w_bal_pct", 100.0),
            "battery_depleted_pct": act_strain.get("battery_depleted_pct", 0.0),
            "focus_duration": act_strain.get("focus_duration", "Endurance / Century (>1h Focus)"),
            "strain_data": act_strain,
            "debrief_pillars": four_pillars,
            "session_power_prs": sess_prs,
            "sessions": sessions_list,
            "sessions_count": len(evaluated_acts)
        }
    else:
        active_plan = get_active_target_plan()
        uid = get_current_user_id()
        is_today = True
        is_yesterday = False
        workout_strain = 0.0
        workout_recovery = today_recovery

        from app.services.debrief_analytics import analyze_long_term_goal_progress
        rest_goal_pillar = analyze_long_term_goal_progress(
            program=program,
            active_plan=active_plan,
            ftp=ftp,
            calculated_tss=0,
            low_xss=0.0,
            high_xss=0.0,
            peak_xss=0.0,
            total_xss=0.0,
            acute_tss=acute_tss,
            today=today,
            user_id=uid,
        )
        from app.services.debrief_analytics import analyze_post_ride_fueling
        rest_pillars = {
            "physiological_response": {
                "status": "Passive Absorption",
                "color": "emerald",
                "chips": [f"Recovery {today_recovery}%", f"Day Strain {today_strain:.1f}"],
                "summary": f"No cycling load logged today. Keeping daytime strain light ({today_strain:.1f}) lets your nervous system and glycogen stores rebound.",
            },
            "readiness_fit": {
                "status": "Rest Day",
                "color": "emerald",
                "chips": [f"Recovery {today_recovery}%", f"HRV {today_hrv:.0f}ms"],
                "summary": f"With {today_recovery}% recovery today, taking a passive recovery day clears residual fatigue ahead of your next quality block.",
            },
            "execution_nuances": {
                "status": "Off-Bike Day",
                "color": "cyan",
                "is_erg_like": False,
                "chips": ["0m Moving Time", "0 XSS"],
                "summary": "Zero on-bike work logged. Focus on sleep, hydration, and light mobility.",
            },
            "post_ride_fueling": analyze_post_ride_fueling(
                has_cycling=False,
                today_recovery=today_recovery,
                user_id=uid,
            ),
            "goal_progress": rest_goal_pillar,
            "has_stream_telemetry": False,
            "is_erg_like": False,
            "takeaway_badge": "🛋️ Passive Recovery",
            "takeaway_color": "emerald",
        }

        session_summary = {
            "title": "Rest / Off-Bike Day",
            "is_today": True,
            "is_yesterday": False,
            "relative_day_label": "Today",
            "date": today_iso,
            "date_display": "Today",
            "moving_time_formatted": "0m",
            "moving_time_min": 0,
            "compliance_score": 100,
            "verdict": "Full Rest Observed",
            "verdict_badge": "🛋️ Passive Recovery",
            "verdict_color": "emerald",
            "assessment_text": (
                f"Zero moving time logged today. With today's Whoop recovery of {today_recovery}% and current day strain of {today_strain:.1f}, "
                f"taking a rest day allows fatigue to clear before your next structured session."
            ),
            "workout_strain": 0.0,
            "workout_recovery": today_recovery,
            "today_strain": today_strain,
            "today_recovery": today_recovery,
            "day_strain": today_strain,
            "target_zone": "Passive Rest",
            "target_watts": 0,
            "low_strain_xss": 0.0,
            "high_strain_xss": 0.0,
            "peak_strain_xss": 0.0,
            "total_xss": 0.0,
            "min_w_bal_pct": 100.0,
            "battery_depleted_pct": 0.0,
            "focus_duration": "Rest / Recovery",
            "strain_data": {
                "low_xss": 0.0,
                "high_xss": 0.0,
                "peak_xss": 0.0,
                "total_xss": 0.0,
                "min_w_bal_pct": 100.0,
                "battery_depleted_pct": 0.0,
                "focus_duration": "Rest / Recovery"
            },
            "debrief_pillars": rest_pillars,
        }

    # 2. MULTI-DAY OUTLOOK (Next 3 Days)
    # Model forward fatigue decay (tau = 3.0 days) strictly compliant with athlete weekly schedule preferences
    outlook_days = build_preference_aligned_outlook_days(
        today=today,
        today_recovery=today_recovery,
        today_strain=today_strain,
        workout_strain=workout_strain,
        is_today=is_today,
        is_yesterday=is_yesterday,
        has_trained_today=has_trained_today,
        session_summary=session_summary,
        ftp=ftp,
        program=program,
        custom_prompt=custom_prompt
    )

    days_until_event = active_plan.get("days_until") if active_plan else None

    # Dynamically inject target event into outlook if within horizon
    if active_plan and days_until_event is not None and days_until_event >= 1:
        p_title = active_plan.get("title", "Target Event")
        p_dist = float(active_plan.get("distance_miles") or 50.0)
        p_tss = int(active_plan.get("estimated_tss") or 160)
        p_dur = int(active_plan.get("estimated_duration_min") or 180)
        p_type = active_plan.get("intensity_type", "Endurance")

        for item in outlook_days:
            offset = item["day_offset"]
            if item.get("is_athlete_adjusted"):
                continue
            if offset == days_until_event:
                # Target Event Day
                est_xss = int(p_tss * 1.05) if p_type in ["Punchy / Rolling", "Climber / Hilly"] else p_tss
                low_x = int(est_xss * 0.8)
                high_x = int(est_xss * 0.15)
                peak_x = max(0, est_xss - low_x - high_x)
                f_dur = "Rouleur (20:00 Focus)" if p_type == "Tempo / Steady" else ("Climber / Sweet Spot (45:00 Focus)" if p_type == "Climber / Hilly" else "Endurance / Century (>1h Focus)")

                item["title"] = f"🎯 TARGET EVENT: {p_title}"
                item["focus"] = f"{p_dist:.1f} Miles • {p_type}"
                item["duration_min"] = p_dur
                item["estimated_tss"] = p_tss
                item["estimated_xss"] = est_xss
                item["low_xss"] = low_x
                item["high_xss"] = high_x
                item["peak_xss"] = peak_x
                item["focus_duration"] = f_dur
                item["projected_recovery"] = 84
                item["projected_zone"] = "green"
                item["intervals"] = [
                    {"type": "Warmup", "duration_sec": 600, "power_low_pct": 50, "power_high_pct": 75, "cadence": 88, "name": "Event Warmup Ramp"},
                    {"type": "SteadyState", "duration_sec": max(1200, (p_dur - 15) * 60), "power_pct": 72 if p_type == "Endurance" else (82 if "Tempo" in p_type else 88), "cadence": 88, "name": f"Event Pacing: {p_title}"},
                    {"type": "Cooldown", "duration_sec": 300, "power_low_pct": 65, "power_high_pct": 45, "cadence": 80, "name": "Event Cooldown"}
                ]
                item["description"] = (
                    f"TARGET EVENT DAY: {p_title} ({p_dist:.1f} mi, est. {est_xss} XSS / {p_tss} TSS). "
                    f"Target pacing: {p_type} ({f_dur}). Fuel with 60–80g carbs/hr and maintain consistent electrolyte hydration."
                )
            elif offset == days_until_event - 1:
                # T-1 Day
                item["title"] = "⚡ Pre-Event Neuromuscular Primer"
                item["focus"] = "Neural Priming & Glycogen Sparing"
                item["duration_min"] = 30
                item["estimated_tss"] = 22
                item["estimated_xss"] = 22
                item["low_xss"] = 14
                item["high_xss"] = 5
                item["peak_xss"] = 3
                item["focus_duration"] = "Sprinter / Neuromuscular (0:20 Focus)"
                item["projected_recovery"] = 78
                item["projected_zone"] = "green"
                item["intervals"] = [
                    {"type": "Warmup", "duration_sec": 480, "power_low_pct": 45, "power_high_pct": 70, "cadence": 88, "name": "Progressive Warmup"},
                    {"type": "Interval", "duration_sec": 30, "power_pct": 115, "cadence": 105, "name": "Neural Opener 1"},
                    {"type": "SteadyState", "duration_sec": 150, "power_pct": 55, "cadence": 85, "name": "Spin Easy"},
                    {"type": "Interval", "duration_sec": 30, "power_pct": 115, "cadence": 105, "name": "Neural Opener 2"},
                    {"type": "SteadyState", "duration_sec": 150, "power_pct": 55, "cadence": 85, "name": "Spin Easy"},
                    {"type": "Interval", "duration_sec": 30, "power_pct": 115, "cadence": 105, "name": "Neural Opener 3"},
                    {"type": "SteadyState", "duration_sec": 150, "power_pct": 55, "cadence": 85, "name": "Spin Easy"},
                    {"type": "Cooldown", "duration_sec": 360, "power_low_pct": 65, "power_high_pct": 40, "cadence": 85, "name": "Cooling Spin"}
                ]
                item["description"] = (
                    f"T-1 Primer: 30-min easy spin with 3x 30s cadence openers (~22 XSS). "
                    f"Wakes up motor unit firing while sparing glycogen for tomorrow's {p_dist:.1f} mi ride."
                )
            elif offset == days_until_event - 2:
                # T-2 Day
                item["title"] = "Pre-Event Recovery Spin"
                item["focus"] = "Active Recovery"
                item["duration_min"] = 35
                item["estimated_tss"] = 20
                item["estimated_xss"] = 20
                item["low_xss"] = 20
                item["high_xss"] = 0
                item["peak_xss"] = 0
                item["focus_duration"] = "Active Flush / Base (>1h Focus)"
                item["projected_recovery"] = 70
                item["projected_zone"] = "green"
                item["intervals"] = [
                    {"type": "Warmup", "duration_sec": 300, "power_low_pct": 35, "power_high_pct": 45, "cadence": 85, "name": "Gentle Spin"},
                    {"type": "SteadyState", "duration_sec": 1500, "power_pct": 48, "cadence": 88, "name": "Zone 1 Active Flush"},
                    {"type": "Cooldown", "duration_sec": 300, "power_low_pct": 45, "power_high_pct": 35, "cadence": 80, "name": "Easy Spin Out"}
                ]
                item["description"] = (
                    f"T-2 Primer: Gentle Zone 1 spin (<55% FTP, ~20 Low XSS) to promote recovery before {p_title}."
                )

    # 2b. Dynamically inject Coach-Scheduled Workouts into 3-Day Forecast
    from app.database import get_scheduled_workout_for_date
    for item in outlook_days:
        offset = item["day_offset"]
        # If athlete explicitly requested rest or zone 2 via debrief note, or if day is directive rest, honor it
        if (item.get("is_athlete_adjusted") and not item.get("is_coach_scheduled")) or item.get("is_directive_rest"):
            continue

        target_iso = (today + datetime.timedelta(days=offset)).isoformat()
        scheduled_w = get_scheduled_workout_for_date(target_iso, user_id=uid)
        if scheduled_w:
            w_title = scheduled_w.get("title", "Scheduled Workout")
            w_dur = int(scheduled_w.get("duration_minutes") or 45)
            w_tss = int(scheduled_w.get("estimated_tss") or 50)
            w_focus = scheduled_w.get("focus_area") or "Structured Intervals"
            w_desc = scheduled_w.get("description") or f"Scheduled {w_focus} workout with AI Coach."

            est_xss = int(w_tss * 1.05) if ("vo2" in w_focus.lower() or "over-under" in w_focus.lower()) else w_tss
            if "over-under" in w_focus.lower() or "threshold" in w_focus.lower():
                low_x = int(est_xss * 0.65)
                high_x = int(est_xss * 0.30)
                peak_x = max(0, est_xss - low_x - high_x)
                f_dur = "Climber / Sweet Spot (45:00 Focus)"
            elif "vo2" in w_focus.lower():
                low_x = int(est_xss * 0.50)
                high_x = int(est_xss * 0.40)
                peak_x = max(0, est_xss - low_x - high_x)
                f_dur = "Pursuiter / VO2 Max (6:00 Focus)"
            elif "sweet spot" in w_focus.lower():
                low_x = int(est_xss * 0.75)
                high_x = int(est_xss * 0.25)
                peak_x = 0
                f_dur = "Climber / Sweet Spot (45:00 Focus)"
            elif "recovery" in w_focus.lower():
                low_x = est_xss
                high_x = 0
                peak_x = 0
                f_dur = "Active Recovery (>1h Focus)"
            else:
                low_x = int(est_xss * 0.85)
                high_x = int(est_xss * 0.15)
                peak_x = 0
                f_dur = "Endurance / Base (>1h Focus)"

            item["title"] = f"📅 {w_title}"
            item["focus"] = w_focus
            item["duration_min"] = w_dur
            item["estimated_tss"] = w_tss
            item["estimated_xss"] = est_xss
            item["low_xss"] = low_x
            item["high_xss"] = high_x
            item["peak_xss"] = peak_x
            item["focus_duration"] = f_dur
            item["is_coach_scheduled"] = True
            item["scheduled_workout_id"] = scheduled_w.get("id")
            if scheduled_w.get("intervals"):
                item["intervals"] = scheduled_w.get("intervals")
            item["description"] = f"Coach-Scheduled: {w_desc} Calibrated for your {ftp}W FTP and synced to Zwift/Intervals.icu."

    # 3. RECOVERY PROTOCOL FOR TONIGHT
    sleep_target_hrs = round(max(7.5, sleep_needed), 1)
    carb_target_g = round(session_summary.get("moving_time_min", 0) * 0.9) if session_summary.get("moving_time_min", 0) > 0 else 0

    if active_plan and days_until_event is not None and days_until_event <= 2:
        sleep_target_hrs = max(8.5, sleep_target_hrs)
        recovery_protocol = {
            "sleep_target_hours": sleep_target_hrs,
            "sleep_target_text": f"Aim for {sleep_target_hrs} hours of restorative sleep to ensure you are well-rested before the event.",
            "nutrition_headline": "Pre-Event Fueling & Hydration",
            "nutrition_advice": f"High complex-carbohydrate intake (7–9g/kg carbs) to replenish glycogen stores before {active_plan.get('title')}.",
            "hydration_target": "Drink 750–1000 ml water with electrolytes throughout the evening to stay well-hydrated."
        }
    else:
        recovery_protocol = {
            "sleep_target_hours": sleep_target_hrs,
            "sleep_target_text": f"Aim for {sleep_target_hrs} hours of restorative sleep tonight to support recovery.",
            "nutrition_headline": "Nutrition & Recovery",
            "nutrition_advice": f"Consume ~{max(40, carb_target_g)}g complex carbohydrates with 25–30g lean protein to refuel.",
            "hydration_target": "500–750 ml water with electrolytes before bed to support overnight recovery."
        }

    from app.services.strain_model_service import calculate_trailing_strain_systems
    strain_systems = calculate_trailing_strain_systems(ftp=ftp)
    rolling_7d_xss = int(round(float(
        strain_systems.get("total_xss")
        or strain_systems.get("trailing_7d", {}).get("total_xss", 0)
        or 0
    )))

    gp = (session_summary.get("debrief_pillars") or {}).get("goal_progress") or {}
    macro_weekly_tss_actual = (
        int(gp["weekly_tss_actual"])
        if gp.get("weekly_tss_actual") is not None
        else int(program.get("weekly_tss_actual") or 0)
    )
    macro_weekly_xss_actual = (
        int(gp["weekly_xss_actual"])
        if gp.get("weekly_xss_actual") is not None
        else int(program.get("weekly_xss_actual") if program.get("weekly_xss_actual") is not None else macro_weekly_tss_actual)
    )

    return {
        "today_assessment": session_summary,
        "outlook_days": outlook_days,
        "recovery_protocol": recovery_protocol,
        "strain_systems": strain_systems,
        "macrocycle_context": {
            "goal_title": program.get("goal_title", program.get("title", "Threshold & FTP Booster")),
            "phase": program.get("phase", "Build Phase"),
            "current_week": int(gp.get("current_week") or program.get("current_week") or 1),
            "total_weeks": int(gp.get("total_weeks") or program.get("total_weeks") or 8),
            "week_start": gp.get("week_start") or program.get("week_start"),
            "week_end": gp.get("week_end") or program.get("week_end"),
            "current_ftp": ftp,
            "target_ftp": program.get("target_ftp", ftp + 15),
            "weekly_tss_actual": macro_weekly_tss_actual,
            "weekly_tss_target": program.get("weekly_tss_target", 360),
            "weekly_xss_actual": macro_weekly_xss_actual,
            "weekly_xss_target": program.get("weekly_xss_target", program.get("weekly_tss_target", 360)),
            "rolling_7d_tss": int(program.get("rolling_7d_tss") if program.get("rolling_7d_tss") is not None else total_tss),
            "rolling_7d_xss": int(program.get("rolling_7d_xss") if program.get("rolling_7d_xss") is not None else rolling_7d_xss),
            "phase_focus_duration": program.get("target_focus_duration", "Climber / Sweet Spot (45:00 Focus)")
        }
    }

DEBRIEF_CACHE_VERSION = 8


def _build_debrief_activity_signature(
    today_iso: str,
    day_acts: List[Dict[str, Any]],
    latest_act: Optional[Dict[str, Any]],
    user_id: Optional[str] = None,
) -> str:
    act_ids = sorted([str(a.get("id") or "") for a in (day_acts or []) if isinstance(a, dict) and a.get("id") is not None])
    latest_id = str(latest_act.get("id") or "") if isinstance(latest_act, dict) else ""
    sched_sig = ""
    try:
        from app.database import get_upcoming_scheduled_workouts
        from app.services.forecast_service import get_athlete_planned_sessions
        uid = user_id or get_current_user_id()
        upcoming = get_upcoming_scheduled_workouts(today_iso, user_id=uid)
        sched_parts = sorted([
            f"{str(w.get('date') or '')[:10]}:{w.get('id') or ''}:{w.get('title') or ''}:{w.get('duration_minutes') or ''}"
            for w in (upcoming or [])
        ])
        planned = get_athlete_planned_sessions(user_id=uid) or {}
        plan_parts = sorted([
            f"{d}:{(v or {}).get('title') or ''}:{(v or {}).get('duration_min') or (v or {}).get('duration_minutes') or ''}"
            for d, v in planned.items() if d >= today_iso
        ])
        sched_sig = f"|{'/'.join(sched_parts)}|{'/'.join(plan_parts)}"
    except Exception:
        sched_sig = ""
    return f"{today_iso}|{latest_id}|{','.join(act_ids)}{sched_sig}"


def _build_cached_strava_payload(uid: str, recent_activities: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Builds a complete user-scoped Strava payload (weekly_stats, strain_systems, recent_activities) from SQLite without external API calls."""
    from app.services.strava_service import get_current_week_load_stats

    conn = get_db_connection()
    c = conn.cursor()
    c.execute(
        "SELECT * FROM strava_activities WHERE user_id = ? ORDER BY start_date DESC LIMIT 30",
        (uid,),
    )
    rows = c.fetchall()
    conn.close()

    activities = [dict(r) for r in rows] if rows else get_mock_strava_activities()
    ftp = int(get_setting("athlete_ftp", 250, user_id=uid) or 250)
    weekly_stats = get_strava_trailing_stats(activities=activities, days=7, user_id=uid)
    cur_wk = get_current_week_load_stats(activities=activities, ftp=ftp, user_id=uid)

    from app.services.strain_model_service import calculate_trailing_strain_systems
    strain_systems = calculate_trailing_strain_systems(activities=activities, days=7, ftp=ftp)

    weekly_stats["total_xss"] = int(
        strain_systems.get("total_xss")
        or strain_systems.get("trailing_7d", {}).get("total_xss", 0.0)
    )
    weekly_stats["low_xss"] = int(
        strain_systems.get("low_xss")
        or strain_systems.get("trailing_7d", {}).get("low_xss", 0.0)
    )
    weekly_stats["high_xss"] = int(
        strain_systems.get("high_xss")
        or strain_systems.get("trailing_7d", {}).get("high_xss", 0.0)
    )
    weekly_stats["peak_xss"] = int(
        strain_systems.get("peak_xss")
        or strain_systems.get("trailing_7d", {}).get("peak_xss", 0.0)
    )
    weekly_stats["week_start"] = cur_wk.get("week_start")
    weekly_stats["week_end"] = cur_wk.get("week_end")
    weekly_stats["current_week_tss"] = int(cur_wk.get("total_tss", 0))
    weekly_stats["current_week_xss"] = int(cur_wk.get("total_xss", 0))
    weekly_stats["current_week_hours"] = cur_wk.get("total_hours", 0.0)
    weekly_stats["current_week_distance_miles"] = cur_wk.get("total_distance_miles", 0.0)
    weekly_stats["current_week_rides"] = cur_wk.get("ride_count", 0)

    return {
        "weekly_stats": weekly_stats,
        "strain_systems": strain_systems,
        "recent_activities": recent_activities,
    }


def generate_ai_review_and_outlook(custom_prompt: str = "", force_refresh: bool = False) -> Dict[str, Any]:
    """
    Main entry point: pulls live Whoop and Strava telemetry,
    checks if Gemini LLM is enabled (and uses it for deep qualitative insights),
    or uses our local sports-science model.

    Caches the generated debrief per user for the rest of the local calendar day
    for the current activity signature so tab reloads are instant and sticky
    unless another activity is synced or force_refresh=True is requested.
    """
    uid = get_current_user_id()
    today_iso = get_athlete_date(uid).isoformat()

    act_info = get_today_and_recent_activities()
    today_acts = act_info.get("today_activities", [])
    day_acts = act_info.get("day_activities", today_acts)
    latest_act = act_info.get("latest_activity")

    activity_signature = _build_debrief_activity_signature(today_iso, day_acts, latest_act, user_id=uid)
    has_custom_note = bool(custom_prompt and custom_prompt.strip())

    if not force_refresh and not has_custom_note:
        cached = get_setting("cached_daily_debrief", None, user_id=uid)
        if (
            isinstance(cached, dict)
            and cached.get("version") == DEBRIEF_CACHE_VERSION
            and cached.get("signature") == activity_signature
            and isinstance(cached.get("review"), dict)
        ):
            cached_out = dict(cached["review"])
            existing_strava = cached_out.get("strava")
            if not isinstance(existing_strava, dict) or not existing_strava.get("weekly_stats"):
                cached_out["strava"] = _build_cached_strava_payload(uid, act_info.get("all_recent", []))
            return cached_out

    from app.routers.dashboard import get_dashboard_data
    dash = get_dashboard_data()
    
    whoop_data = dash.get("whoop", {})
    strava_stats = dash.get("strava", {}).get("weekly_stats", {})
    athlete = dash.get("athlete", {})
    program = dash.get("program", {})
    ftp = int(athlete.get("ftp", 250))
    max_hr = int(athlete.get("max_hr", 185))

    if has_custom_note:
        set_setting("latest_debrief_athlete_note", custom_prompt.strip(), user_id=uid)
        set_setting("latest_debrief_athlete_note_date", today_iso, user_id=uid)
    else:
        saved_date = get_setting("latest_debrief_athlete_note_date", "", user_id=uid)
        if saved_date == today_iso:
            custom_prompt = get_setting("latest_debrief_athlete_note", "", user_id=uid)
        else:
            custom_prompt = ""

    # 1. Generate local sports-science baseline
    base_review = build_daily_review_and_outlook_local(
        whoop_data=whoop_data,
        trailing_strava=strava_stats,
        today_acts=today_acts,
        latest_act=latest_act,
        program=program,
        ftp=ftp,
        max_hr=max_hr,
        custom_prompt=custom_prompt,
        day_acts=day_acts
    )
    base_review["athlete_note"] = custom_prompt
    base_review["strava"] = dash.get("strava", {})
    
    # 2. Check if Gemini API key is configured
    gemini_key = get_setting("gemini_api_key", "").strip()
    if gemini_key:
        try:
            enhanced_assessment = call_gemini_coach_review(
                api_key=gemini_key,
                review_data=base_review,
                whoop_data=whoop_data,
                custom_prompt=custom_prompt
            )
            if enhanced_assessment and enhanced_assessment.get("insights"):
                clean_insights = str(enhanced_assessment.get("insights")).strip()
                # Ensure no JSON leakage
                if clean_insights.startswith("{") or clean_insights.startswith('"insights"'):
                    import re
                    m = re.search(r'"insights"\s*:\s*"((?:[^"\\]|\\.)*)', clean_insights, re.DOTALL)
                    if m and len(m.group(1).strip()) > 20:
                        clean_insights = m.group(1).replace(r'\"', '"').replace(r'\n', '\n').strip()
                    else:
                        clean_insights = ""
                if len(clean_insights) > 25:
                    sess_info = base_review.get("today_assessment", {})
                    is_td = sess_info.get("is_today")
                    is_yd = sess_info.get("is_yesterday")
                    if not is_td and not is_yd:
                        import re
                        r_lbl = sess_info.get("relative_day_label") or "previous"
                        d_disp = sess_info.get("date_display") or sess_info.get("date") or "previous session"
                        date_phrase = f"your session on {d_disp} ({r_lbl.lower()})" if d_disp != r_lbl else f"your session from {r_lbl.lower()}"
                        clean_insights = re.sub(r'\bYesterday was\b', f"{date_phrase.capitalize()} was", clean_insights, flags=re.IGNORECASE)
                        clean_insights = re.sub(r'\bYesterday\'s\b', f"{date_phrase}'s", clean_insights, flags=re.IGNORECASE)
                        clean_insights = re.sub(r'\bin yesterday\b', f"in {date_phrase}", clean_insights, flags=re.IGNORECASE)
                        clean_insights = re.sub(r'\bduring yesterday\b', f"during {date_phrase}", clean_insights, flags=re.IGNORECASE)
                    elif is_td:
                        import re
                        clean_insights = re.sub(r'\bYesterday was\b', "Today's session was", clean_insights, flags=re.IGNORECASE)
                        clean_insights = re.sub(r'\bYesterday\'s\b', "Today's", clean_insights, flags=re.IGNORECASE)
                        clean_insights = re.sub(r'\bin yesterday\b', "in today's session", clean_insights, flags=re.IGNORECASE)
                        clean_insights = re.sub(r'\bduring yesterday\b', "during today's session", clean_insights, flags=re.IGNORECASE)

                    base_review["today_assessment"]["assessment_text"] = clean_insights
                    base_review["today_assessment"]["ai_coach_insights"] = clean_insights
                if custom_prompt and "Athlete Note:" not in base_review["today_assessment"]["assessment_text"]:
                    base_review["today_assessment"]["assessment_text"] += f"\n\nAthlete Note: '{custom_prompt}' — accounted for in fatigue decay and forward outlook modeling."
            if enhanced_assessment and isinstance(enhanced_assessment.get("pillar_notes"), dict):
                pillars = base_review.get("today_assessment", {}).get("debrief_pillars")
                if isinstance(pillars, dict):
                    p_notes = enhanced_assessment["pillar_notes"]
                    key_map = {
                        "physiological": "physiological_response",
                        "readiness": "readiness_fit",
                        "post_ride_fueling": "post_ride_fueling",
                        "execution": "execution_nuances",
                        "goal": "goal_progress",
                    }
                    sess_prs_for_note = pillars.get("session_power_prs") or {}
                    for short_k, full_k in key_map.items():
                        note_val = str(p_notes.get(short_k) or "").strip()
                        if len(note_val) > 15 and not note_val.startswith("{") and isinstance(pillars.get(full_k), dict):
                            if (
                                short_k == "goal"
                                and isinstance(sess_prs_for_note, dict)
                                and sess_prs_for_note.get("has_all_time_prs")
                                and "all-time" not in note_val.lower()
                                and "all time" not in note_val.lower()
                            ):
                                at_hl = [h for h in (sess_prs_for_note.get("highlights") or []) if h.get("scope") == "all_time"]
                                if at_hl:
                                    at_str = ", ".join(f"{h['label']} {h['watts']}W" for h in at_hl[:3])
                                    note_val = f"All-Time PRs set ({at_str}). {note_val}"
                            pillars[full_k]["ai_note"] = note_val
            if enhanced_assessment and enhanced_assessment.get("tomorrow_guidance"):
                clean_guidance = str(enhanced_assessment["tomorrow_guidance"]).strip()
                if len(clean_guidance) > 10 and not clean_guidance.startswith("{"):
                    orig_desc = base_review["outlook_days"][0]["description"]
                    if clean_guidance not in orig_desc:
                        base_review["outlook_days"][0]["description"] = f"{orig_desc} AI Guidance: {clean_guidance}"
        except Exception as e:
            print(f"Gemini API review call error: {e}")
            if custom_prompt and "Athlete Note:" not in base_review["today_assessment"]["assessment_text"]:
                base_review["today_assessment"]["assessment_text"] += f"\n\nAthlete Note: '{custom_prompt}' — accounted for in fatigue decay and forward outlook modeling."
    else:
        if custom_prompt and "Athlete Note:" not in base_review["today_assessment"]["assessment_text"]:
            base_review["today_assessment"]["assessment_text"] += f"\n\nAthlete Note: '{custom_prompt}' — accounted for in fatigue decay and forward outlook modeling."

    try:
        review_to_cache = {k: v for k, v in base_review.items() if k != "strava"}
        set_setting(
            "cached_daily_debrief",
            {
                "version": DEBRIEF_CACHE_VERSION,
                "signature": activity_signature,
                "date": today_iso,
                "review": review_to_cache,
            },
            user_id=uid,
        )
    except Exception as cache_err:
        print(f"Failed to cache daily debrief: {cache_err}")

    return base_review

DEBRIEF_RESPONSE_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "insights": {
            "type": "string",
            "description": "2 tight paragraphs synthesizing physiological response, readiness fit, execution nuances, and long-term goal progress (plus any new Power PRs), under 190 words.",
        },
        "tomorrow_guidance": {
            "type": "string",
            "description": "Short 1-2 sentence guidance for tomorrow, under 40 words.",
        },
        "pillar_notes": {
            "type": "object",
            "properties": {
                "physiological": {"type": "string", "description": "1 concise insight sentence (<28 words)."},
                "readiness": {"type": "string", "description": "1 concise insight sentence (<28 words)."},
                "post_ride_fueling": {"type": "string", "description": "1 concise post-ride fueling & rehydration insight sentence (<28 words)."},
                "goal": {"type": "string", "description": "1 concise insight sentence (<28 words)."},
            },
            "required": ["physiological", "readiness", "post_ride_fueling", "goal"],
        },
    },
    "required": ["insights", "tomorrow_guidance", "pillar_notes"],
}


def call_gemini_coach_review(api_key: str, review_data: Dict[str, Any], whoop_data: Dict[str, Any], custom_prompt: str = "") -> Optional[Dict[str, Any]]:
    """Invokes Google Gemini Interactions API with strict JSON schema for a non-circular, 4-pillar debrief."""
    sess = review_data["today_assessment"]
    is_today = bool(sess.get("is_today"))
    is_yesterday = bool(sess.get("is_yesterday"))
    act_date = sess.get("date") or "recently"
    rel_label = sess.get("relative_day_label") or "Recently"
    date_display = sess.get("date_display") or act_date
    
    if is_today:
        temporal_context = (
            f"Session was completed TODAY ({act_date}): '{sess.get('title')}' on today's "
            f"{sess.get('workout_recovery')}% recovery baseline ({sess.get('workout_strain')} Whoop day strain). "
            f"CRITICAL TIMELINE RULE: Refer to this workout strictly as taking place today."
        )
    elif is_yesterday:
        temporal_context = (
            f"Session was completed YESTERDAY ({act_date}): '{sess.get('title')}' on yesterday's "
            f"{sess.get('workout_recovery')}% recovery baseline ({sess.get('workout_strain')} Whoop day strain). "
            f"Note: TODAY's recovery is {sess.get('today_recovery')}% with {sess.get('today_strain')} daytime strain accumulated so far, "
            f"which reflects recovery decay and adaptation following yesterday's effort. Do NOT attribute today's {sess.get('today_strain')} strain to yesterday's ride."
        )
    else:
        temporal_context = (
            f"CRITICAL TIMELINE NOTICE: The evaluated session was completed on {date_display} ({rel_label}, date: {act_date}), NOT yesterday and NOT today. "
            f"Session: '{sess.get('title')}' on that day's {sess.get('workout_recovery')}% recovery baseline ({sess.get('workout_strain')} Whoop day strain). "
            f"TODAY'S SEPARATE RECOVERY BASELINE: Today is a subsequent day where recovery sits at {sess.get('today_recovery')}% with {sess.get('today_strain')} daytime strain so far. "
            f"Several absorption/rest days have elapsed since this {rel_label.lower()} workout. "
            f"CRITICAL MANDATORY INSTRUCTION: You MUST NOT refer to this session as 'yesterday' or 'yesterday's session'. "
            f"Refer to it accurately as your previous session on {date_display} ({rel_label.lower()}) or 'in your session from {rel_label.lower()}'. "
            f"Do NOT describe today's {sess.get('today_recovery')}% recovery as an immediate day-after consequence of that workout, because days have elapsed since."
        )

    from app.services.preferences_service import get_coaching_preferences
    prefs = get_coaching_preferences()
    directives_summary = "; ".join(prefs.get("directives", [
        "Mon/Tue/Thu: 35-45m only",
        "Wed/Fri: 60+ min (outdoors if weather allows)",
        "Sat: dedicated rest day",
        "Sun: 60-90+ min endurance"
    ]))
    
    sessions_list = sess.get("sessions") or []
    if len(sessions_list) > 1:
        sessions_breakdown = "Breakdown of ALL sessions completed on this day:\n"
        for idx, s in enumerate(sessions_list, 1):
            role_label = "Primary Workout" if s.get("is_primary") else "Cooldown / Recovery Spin"
            s_watts_str = (
                f"{s.get('weighted_watts')}W NP ({s.get('pct_ftp')}% FTP), "
                if s.get("weighted_watts")
                else ""
            )
            sessions_breakdown += (
                f"  {idx}. '{s.get('name')}' ({role_label}): {s.get('moving_time_formatted')}, "
                f"{s_watts_str}{s.get('avg_hr')} bpm avg, {s.get('tss')} TSS.\n"
            )
        eff_tss = sess.get('calculated_tss') if sess.get('calculated_tss') is not None else sess.get('suffer_score', 0)
        combined_np_str = f"{sess.get('weighted_watts')}W Combined NP, " if sess.get('weighted_watts') else ""
        sessions_breakdown += (
            f"Collective Daily Totals: {sess.get('moving_time_formatted')}, {combined_np_str}"
            f"{eff_tss} Total TSS, {sess.get('total_xss')} Total XSS.\n"
            f"CRITICAL INSTRUCTION FOR MULTI-WORKOUT DAYS: Review ALL sessions of the day collectively. "
            f"Do NOT focus solely on the cooldown spin. Give the athlete full credit for executing their primary workout effort while "
            f"acknowledging the cooldown spin as active recovery / lactate flush."
        )
    else:
        eff_tss = sess.get('calculated_tss') if sess.get('calculated_tss') is not None else sess.get('suffer_score', 0)
        np_str = f"{sess.get('weighted_watts')}W NP ({sess.get('pct_ftp')}% FTP), " if sess.get('weighted_watts') else ""
        sessions_breakdown = f"Session Metrics: {sess.get('moving_time_formatted')}, {np_str}{eff_tss} TSS."

    pillars = sess.get("debrief_pillars") or {}
    p_phys = pillars.get("physiological_response") or {}
    p_read = pillars.get("readiness_fit") or {}
    p_exec = pillars.get("execution_nuances") or {}
    p_fuel = pillars.get("post_ride_fueling") or {}
    p_goal = pillars.get("goal_progress") or {}
    sess_prs = pillars.get("session_power_prs") or sess.get("session_power_prs") or {}
    macro = review_data.get("macrocycle_context") or {}

    is_erg_locked = bool(p_exec.get("is_erg_like"))
    pacing_mode_label = p_exec.get("pacing_mode_label") or ("ERG-Locked" if is_erg_locked else "Self-Paced (Non-ERG)")

    pr_lines: List[str] = []
    has_all_time_prs = False
    if isinstance(sess_prs, dict) and sess_prs.get("has_prs"):
        all_t = sess_prs.get("all_time_prs") or []
        rec_30 = sess_prs.get("recent_30d_bests") or []
        goal_hit = sess_prs.get("goal_axes_achieved") or []
        if all_t:
            has_all_time_prs = True
            def _fmt_at_prompt(p: Dict[str, Any]) -> str:
                prev_dt = f" on {p['previous_date']}" if p.get("previous_date") else ""
                if p.get("is_tie"):
                    return f"{p['label']}: {p['watts']}W ({p['w_kg']} W/kg, TIED All-Time PR from{prev_dt or ' earlier'})"
                if p.get("is_first_mark"):
                    return f"{p['label']}: {p['watts']}W ({p['w_kg']} W/kg, NEW All-Time PR — first recorded mark)"
                return f"{p['label']}: {p['watts']}W ({p['w_kg']} W/kg, +{p['delta_watts']}W / +{p['delta_pct']}% vs prior All-Time PR {p['previous_watts']}W{prev_dt})"
            all_fmt = ", ".join(_fmt_at_prompt(p) for p in all_t)
            pr_lines.append(f"  - ALL-TIME POWER PRs ({len(all_t)}): {all_fmt}")
        if rec_30:
            def _fmt_30_prompt(p: Dict[str, Any]) -> str:
                at_ref = ""
                if p.get("all_time_pr_watts") and p.get("gap_to_all_time_watts") is not None:
                    at_ref = f"; {p['gap_to_all_time_watts']}W shy of {p['all_time_pr_watts']}W All-Time PR"
                return f"{p['label']}: {p['watts']}W (+{p['delta_watts']}W vs prior 30d best {p['previous_watts']}W{at_ref})"
            r30_fmt = ", ".join(_fmt_30_prompt(p) for p in rec_30)
            pr_lines.append(f"  - 30-Day Spiderweb Bests ({len(rec_30)}): {r30_fmt}")
        if goal_hit:
            gh_fmt = ", ".join(f"{g['label']} ({g['watts']}W >= {g['target_watts']}W target)" for g in goal_hit)
            pr_lines.append(f"  - Active Spiderweb Goal Targets Newly Unlocked: {gh_fmt}")

    pr_block = (
        "SPIDERWEB POWER PRs ACHIEVED IN THIS SESSION:\n" + "\n".join(pr_lines) + "\n"
        if pr_lines
        else ""
    )

    wk_num = p_goal.get("current_week", macro.get("current_week", 1))
    wk_tot = p_goal.get("total_weeks", macro.get("total_weeks", 8))
    wk_start_str = p_goal.get("week_start") or macro.get("week_start") or "Monday"
    wk_day_num = p_goal.get("day_of_week_num") or ""
    wk_tss_act = p_goal.get("weekly_tss_actual", macro.get("weekly_tss_actual", 0))
    wk_tss_tgt = p_goal.get("weekly_tss_target", macro.get("weekly_tss_target", 360))
    wk_tss_pct = p_goal.get("weekly_tss_pct", round((wk_tss_act / max(1, wk_tss_tgt)) * 100))
    wk_xss_act = p_goal.get("weekly_xss_actual", macro.get("weekly_xss_actual", wk_tss_act))
    wk_xss_tgt = p_goal.get("weekly_xss_target", macro.get("weekly_xss_target", wk_tss_tgt))
    roll_7d_tss = p_goal.get("rolling_7d_tss") if p_goal.get("rolling_7d_tss") is not None else macro.get("rolling_7d_tss")
    roll_7d_xss = p_goal.get("rolling_7d_xss") if p_goal.get("rolling_7d_xss") is not None else macro.get("rolling_7d_xss")
    rolling_note = (
        f"; Separate Rolling 7-Day Trailing Load: {roll_7d_tss if roll_7d_tss is not None else 'N/A'} TSS / "
        f"{roll_7d_xss if roll_7d_xss is not None else 'N/A'} XSS (DO NOT conflate rolling 7-day totals with Week {wk_num} actuals)"
        if (roll_7d_tss is not None or roll_7d_xss is not None)
        else ""
    )

    pillar_block = (
        f"4-PILLAR TELEMETRY (USE THESE FOR DEEP NON-CIRCULAR ANALYSIS):\n"
        f"1. Physiological Response [{p_phys.get('status', 'N/A')}]: {p_phys.get('summary', 'Standard HR/power telemetry.')} "
        f"(Chips: {', '.join(p_phys.get('chips') or [])})\n"
        f"2. Independent Readiness & Strategic Fit [{p_read.get('status', 'N/A')}]: {p_read.get('summary', 'Evaluated against WHOOP recovery.')} "
        f"(Chips: {', '.join(p_read.get('chips') or [])})\n"
        f"3. Post-Ride Fueling Guidance [{p_fuel.get('status', 'N/A')}]: {p_fuel.get('summary', 'Prioritize carbs, protein, and hydration.')} "
        f"(Chips: {', '.join(p_fuel.get('chips') or [])}; Pacing Mode: {pacing_mode_label}; ERG-locked={is_erg_locked})\n"
        f"4. Long-Term Goal Progress [{p_goal.get('status', 'N/A')}]: {p_goal.get('summary', '')} "
        f"(Goal: '{p_goal.get('goal_title', macro.get('goal_title', 'FTP Build'))}', Phase: {p_goal.get('phase', macro.get('phase', 'Build'))}, "
        f"Week {wk_num}/{wk_tot} [Mon–Sun calendar week starting {wk_start_str}{f', Day {wk_day_num}/7' if wk_day_num else ''}]: "
        f"Current-Week Actual TSS {wk_tss_act}/{wk_tss_tgt} ({wk_tss_pct}%), "
        f"Current-Week Actual XSS {wk_xss_act}/{wk_xss_tgt}{rolling_note}; "
        f"FTP {macro.get('current_ftp', 250)}W -> {macro.get('target_ftp', 265)}W; "
        f"Chips: {', '.join(p_goal.get('chips') or [])})\n"
    )

    if is_erg_locked:
        anti_circ_rule = (
            "CRITICAL ANTI-CIRCULARITY RULE: Do NOT waste words congratulating the athlete for matching ERG-mode power to a workout file they themselves selected or edited. "
            "Instead, deliver real coaching value across all four pillars: (1) internal physiological cost (EF vs personal baseline, cardiac drift/decoupling, HR & WHOOP strain/reaction), "
            "(2) whether the workout truly fit their independent physiological readiness & HRV, (3) execution nuances beyond average NP (VI, cadence stability, duration, W' depletion), "
            "and (4) how this ride moves them toward their long-term goal, weekly TSS pace, Power Spiderweb PRs, and phase target.\n"
        )
        pacing_mode_rule = (
            "CRITICAL ERG-MODE RULE: ERG-locked=True means the smart trainer controlled wattage automatically (even if whole-ride VI > 1.05 due to structured interval steps). "
            "Do NOT state or imply the athlete rode without ERG lock, and do NOT interpret prescribed block wattage differences as power slipping from fatigue—evaluate fatigue via cadence stability, HR drift, and aerobic decoupling.\n"
        )
    else:
        anti_circ_rule = (
            "CRITICAL ANTI-CIRCULARITY RULE: Go beyond rubber-stamping simple target NP compliance. "
            "Deliver deep sports-science coaching across all four pillars: (1) internal physiological cost (EF vs personal baseline, cardiac drift/decoupling, HR & WHOOP strain/reaction), "
            "(2) whether the workout truly fit their independent physiological readiness & HRV, (3) self-paced execution nuances (manual pacing discipline, VI, negative vs. positive split, work-block fade/progression, surge intensity, cadence stability, W' depletion), "
            "and (4) how this ride moves them toward their long-term goal, Power Spiderweb PRs, weekly TSS pace, and phase target.\n"
        )
        pacing_mode_rule = (
            f"CRITICAL SELF-PACED (NON-ERG) RULE: ERG-locked=False ({pacing_mode_label}). The athlete did NOT ride in ERG mode—they controlled power manually through shifting, cadence, and effort. "
            "NEVER state, assume, or imply this workout was in ERG mode or ERG-locked. "
            "Analyze execution accordingly: evaluate their manual pacing discipline (VI, even vs. negative/positive 2nd-half split, power fade or build across work blocks, anaerobic surges/W' usage, and cadence management).\n"
        )

    if has_all_time_prs:
        pr_rule = (
            "CRITICAL POWER PR RULE: The athlete set ALL-TIME POWER PRs in this session (listed above). "
            "You MUST explicitly name and celebrate these All-Time PRs as 'All-Time PRs' (with exact durations, wattages, and +W gains over prior all-time records) in BOTH your main `insights` narrative AND `pillar_notes.goal`, "
            "clearly distinguishing All-Time PRs from any additional 30-day bests and explaining how they advance the athlete's long-term goal.\n"
        )
    elif pr_lines:
        pr_rule = (
            "CRITICAL POWER PR RULE: The athlete set new 30-Day Spiderweb Power Bests in this session (listed above). "
            "You MUST explicitly highlight these specific durations and wattages in BOTH your main `insights` narrative AND `pillar_notes.goal`, noting how they expand the 30-day profile and how close they sit to All-Time PRs.\n"
        )
    else:
        pr_rule = ""

    prompt = (
        f"You are PowerSync's elite cycling sports-science coach. Provide a concise, deeply analytical, NON-CIRCULAR debrief for the athlete.\n"
        f"Athlete FTP: {macro.get('current_ftp', 250)}W.\n"
        f"Athlete Permanent Schedule & Workout Preferences: {directives_summary}\n"
        f"Timeline & Data: {temporal_context}\n"
        f"{sessions_breakdown}\n"
        f"Physiological Strain Breakdown: {sess.get('total_xss', 0)} Total XSS ({sess.get('low_strain_xss', 0)} Low / {sess.get('high_strain_xss', 0)} High / {sess.get('peak_strain_xss', 0)} Peak), W' Anaerobic Battery Depleted: {sess.get('battery_depleted_pct', 0)}%, Focus Duration: {sess.get('focus_duration', 'Endurance')}.\n"
        f"Scheduled / Prescribed Reference: {sess.get('target_zone')} ({sess.get('target_watts', 0)}W NP, {sess.get('target_pct_ftp', 0)}% FTP). Prescribed session: '{sess.get('prescribed_workout_title', sess.get('target_zone'))}'. Plan Compliance: {sess.get('verdict')} ({sess.get('compliance_score', 95)}% score).\n"
        f"{pr_block}"
        f"{pillar_block}"
        f"Tomorrow outlook: {review_data['outlook_days'][0]['title']} (est. {review_data['outlook_days'][0].get('estimated_xss', 50)} XSS, Focus: {review_data['outlook_days'][0].get('focus_duration', 'Sweet Spot')}, {review_data['outlook_days'][0]['focus']}).\n"
        f"{anti_circ_rule}"
        f"{pacing_mode_rule}"
        f"{pr_rule}"
        f"Mandatory: When referencing weekly TSS or Week {wk_num} pacing, ALWAYS cite the Current-Week Actual TSS ({wk_tss_act}/{wk_tss_tgt} TSS, Mon–today) above—NEVER quote Rolling 7-Day trailing TSS or XSS as the current week's total.\n"
        f"Mandatory: Session and target wattage figures above are Normalized Power (NP) unless explicitly labeled 'avg'. Always refer to NP figures as Normalized Power or NP (e.g. '195W NP'), NEVER as 'average power' or 'avg watts'.\n"
        f"Mandatory: All advice and tomorrow guidance MUST strictly respect the athlete's workout and schedule preferences.\n"
        f"Format response as strict JSON: {{\"insights\": \"2 tight paragraphs synthesizing physiological response, readiness fit, execution/pacing, and long-term goal progress (plus any new Power PRs), under 190 words\", \"tomorrow_guidance\": \"short 1-2 sentence guidance for tomorrow, under 40 words\", \"pillar_notes\": {{\"physiological\": \"1 concise insight sentence (<28 words)\", \"readiness\": \"1 concise insight sentence (<28 words)\", \"post_ride_fueling\": \"1 concise post-ride fueling & rehydration insight sentence (<28 words)\", \"goal\": \"1 concise insight sentence (<28 words)\"}}}}"
    )
    if custom_prompt:
        prompt += f"\nAthlete note: '{custom_prompt}'"

    from app.services.gemini_client import generate_structured_json

    parsed, model_used = generate_structured_json(
        api_key=api_key,
        prompt=prompt,
        schema=DEBRIEF_RESPONSE_SCHEMA,
        timeout=22.0,
        thinking_level="low",
    )
    if isinstance(parsed, dict) and parsed.get("insights") and len(str(parsed["insights"]).strip()) > 20:
        out: Dict[str, Any] = {
            "insights": str(parsed["insights"]).strip(),
            "tomorrow_guidance": str(parsed.get("tomorrow_guidance", "")).strip(),
        }
        if isinstance(parsed.get("pillar_notes"), dict):
            out["pillar_notes"] = parsed["pillar_notes"]
        if model_used:
            out["model"] = model_used
        return out

    return None
