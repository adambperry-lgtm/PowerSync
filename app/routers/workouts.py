from fastapi import APIRouter, Response, HTTPException
from pydantic import BaseModel
from typing import Optional, Dict, Any, List
import json
import uuid
import datetime
import re

from app.database import get_setting, get_db_connection, set_setting, get_current_user_id, get_athlete_date, get_athlete_weight_kg
from app.services.ai_coach import build_workout_bundle
from app.services.program_service import get_current_program
from app.services.zwift_service import generate_zwo_xml, generate_intervals_icu_text, push_to_intervals_icu
from app.services.mock_data import get_mock_whoop_data, get_mock_weekly_stats, get_mock_strava_activities
from app.services.fueling_service import generate_fueling_plan
from app.services.strava_service import get_strava_trailing_stats

router = APIRouter(prefix="/api/workouts", tags=["workouts"])

def is_planned_custom_ride_description(text: str) -> bool:
    if not text:
        return False
    lower = text.lower()
    has_dist = bool(re.search(r'\b\d+(?:\.\d+)?\s*(?:miles?|mi|km|k)\b', lower))
    if has_dist:
        return True
    has_outdoor_route = any(k in lower for k in [
        "gravel", "outdoor ride", "outdoor route", "road ride", "gran fondo", "century", "group ride"
    ])
    return has_outdoor_route


def _get_user_fueling_context(uid: str) -> Dict[str, Any]:
    ftp = int(get_setting("athlete_ftp", 250))
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM whoop_metrics WHERE user_id = ? AND recovery_score IS NOT NULL ORDER BY date DESC LIMIT 1", (uid,))
    whoop_row = c.fetchone()
    conn.close()
    rec_score = int(whoop_row["recovery_score"]) if (whoop_row and whoop_row["recovery_score"] is not None) else 50
    from app.services.whoop_service import get_trailing_whoop_stats
    whoop_trailing = get_trailing_whoop_stats(days=7)
    strava_trailing = get_strava_trailing_stats(days=7)
    trailing_strain = float(whoop_trailing.get("trailing_7d_strain_avg") or strava_trailing.get("trailing_7d_strain_avg") or 11.0)
    yesterday_tss = int(strava_trailing.get("yesterday_tss", 0))
    return {
        "ftp": ftp,
        "recovery_score": rec_score,
        "trailing_strain_avg": trailing_strain,
        "yesterday_tss": yesterday_tss,
    }


def _attach_fueling_preview(
    opt: Dict[str, Any],
    ftp: int,
    recovery_score: int,
    trailing_strain_avg: float,
    yesterday_tss: int,
    is_outdoor: bool = False,
) -> Dict[str, Any]:
    if not isinstance(opt, dict):
        return opt
    dur_val = opt.get("duration_minutes")
    if dur_val is None:
        dur_val = opt.get("moving_time_min")
    if dur_val is None and opt.get("moving_time_sec"):
        dur_val = int(opt["moving_time_sec"]) // 60
    if dur_val == 0 or opt.get("option_type") == "rest":
        opt["carbs_per_hour_g"] = 0
        return opt
    dur_min = int(dur_val or 60)
    dist_mi = float(
        opt.get("distance_miles")
        or (round(opt.get("distance_km", 0.0) * 0.621371, 1) if opt.get("distance_km") else 0.0)
    )
    avg_w = int(opt.get("average_watts") or round(ftp * 0.68))
    intensity = opt.get("focus_area") or opt.get("target_zone") or opt.get("zone") or ("Zone 2 Base" if is_outdoor else "Endurance")
    title = opt.get("title") or opt.get("name") or "Selected Ride"
    plan = generate_fueling_plan(
        duration_min=dur_min,
        distance_miles=dist_mi,
        avg_power_watts=avg_w,
        ftp=ftp,
        intensity_type=intensity,
        ride_title=title,
        athlete_weight_kg=get_athlete_weight_kg(),
        temp_f=78 if is_outdoor else 74,
        humidity_pct=60 if is_outdoor else 50,
        is_outdoor=is_outdoor,
        recovery_score=recovery_score,
        trailing_strain_avg=trailing_strain_avg,
        yesterday_tss=yesterday_tss,
    )
    opt["carbs_per_hour_g"] = plan["target_rates"]["carbs_per_hour_g"]
    return opt

class WorkoutGenerateRequest(BaseModel):
    duration_min: Optional[int] = None
    intensity_adjust: Optional[int] = 0
    user_note: Optional[str] = ""
    temp_f: Optional[int] = 74
    humidity_pct: Optional[int] = 50
    gpx_content: Optional[str] = None
    gpx_filename: Optional[str] = None
    target_date: Optional[str] = None
    selected_option_id: Optional[str] = None

class WorkoutSelectRequest(BaseModel):
    option_id: str

class OutdoorRecommendRequest(BaseModel):
    duration_min: int = 60
    user_note: Optional[str] = ""

class OutdoorSelectRequest(BaseModel):
    ride_id: str

class IntervalsPushRequest(BaseModel):
    target_date: Optional[str] = None
    workout: Optional[Dict[str, Any]] = None

class ReplaceCustomRideRequest(BaseModel):
    description: Optional[str] = ""
    title: Optional[str] = ""
    distance_miles: Optional[float] = 0.0
    elevation_gain_ft: Optional[float] = 0.0
    duration_min: Optional[int] = 0
    intensity_type: Optional[str] = "Endurance"
    route_source: Optional[str] = "manual"
    summary_polyline: Optional[str] = ""
    svg_path: Optional[str] = ""
    map_points: Optional[list] = None
    temp_f: Optional[int] = 74
    humidity_pct: Optional[int] = 50
    is_outdoor: Optional[bool] = True

class FuelingPlanRequest(BaseModel):
    duration_min: Optional[int] = 60
    distance_miles: Optional[float] = 0.0
    avg_power_watts: Optional[int] = 0
    ftp: Optional[int] = 250
    intensity_type: Optional[str] = "Endurance"
    ride_title: Optional[str] = "Selected Ride"
    temp_f: Optional[int] = 74
    humidity_pct: Optional[int] = 50
    is_outdoor: Optional[bool] = True

# In-memory caches for active selection scoped by user_id
USER_OPTIONS_CACHE: Dict[str, Dict[str, Dict[str, Any]]] = {}
USER_WORKOUT_CACHE: Dict[str, Dict[str, Any]] = {}
USER_WORKOUT_CACHE_DATE: Dict[str, str] = {}
USER_OUTDOOR_OPTIONS: Dict[str, Dict[str, Dict[str, Any]]] = {}
USER_OUTDOOR_CACHE: Dict[str, Dict[str, Any]] = {}

def get_current_options_cache() -> Dict[str, Dict[str, Any]]:
    uid = get_current_user_id()
    return USER_OPTIONS_CACHE.setdefault(uid, {})

def get_current_workout_cache() -> Dict[str, Any]:
    uid = get_current_user_id()
    return USER_WORKOUT_CACHE.setdefault(uid, {})

def get_current_outdoor_options() -> Dict[str, Dict[str, Any]]:
    uid = get_current_user_id()
    return USER_OUTDOOR_OPTIONS.setdefault(uid, {})

def get_current_outdoor_cache() -> Dict[str, Any]:
    uid = get_current_user_id()
    return USER_OUTDOOR_CACHE.setdefault(uid, {})

@router.post("/generate")
def generate_workout(req: WorkoutGenerateRequest):
    demo_mode = get_setting("demo_mode", False)
    uid = get_current_user_id()
    ftp = int(get_setting("athlete_ftp", 250, user_id=uid))
    whoop_tokens = get_setting("whoop_tokens", None, user_id=uid)
    
    # Retrieve latest recovery metrics
    today_strain = 0.0
    today_iso = get_athlete_date().isoformat()

    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM whoop_metrics WHERE user_id = ? AND recovery_score IS NOT NULL ORDER BY date DESC LIMIT 1", (uid,))
    row = c.fetchone()
    if not row:
        c.execute("SELECT * FROM whoop_metrics WHERE user_id = ? ORDER BY date DESC LIMIT 1", (uid,))
        row = c.fetchone()
    conn.close()

    # Auto-sync live Whoop if connected and today's record missing or >15m elapsed
    if whoop_tokens:
        last_whoop_sync_key = "last_whoop_sync_timestamp"
        last_whoop_sync = float(get_setting(last_whoop_sync_key, 0.0, user_id=uid) or 0.0)
        now_ts = datetime.datetime.now().timestamp()
        if (not row) or (row["date"] != today_iso) or (row["recovery_score"] is None or row["recovery_score"] < 0) or (now_ts - last_whoop_sync > 900):
            try:
                from app.services.whoop_service import fetch_latest_whoop_metrics
                s_res = fetch_latest_whoop_metrics(user_id=uid)
                if s_res.get("success"):
                    set_setting(last_whoop_sync_key, now_ts, user_id=uid)
                    conn = get_db_connection()
                    c = conn.cursor()
                    c.execute("SELECT * FROM whoop_metrics WHERE user_id = ? AND recovery_score IS NOT NULL ORDER BY date DESC LIMIT 1", (uid,))
                    row = c.fetchone()
                    if not row:
                        c.execute("SELECT * FROM whoop_metrics WHERE user_id = ? ORDER BY date DESC LIMIT 1", (uid,))
                        row = c.fetchone()
                    conn.close()
            except Exception:
                pass

    if row:
        row_date = str(row["date"] or "")[:10]
        is_today_whoop = (row_date == today_iso)
        today_strain = float(row["day_strain"] or 0.0) if is_today_whoop else 0.0
        if not is_today_whoop:
            conn = get_db_connection()
            c = conn.cursor()
            c.execute("SELECT day_strain FROM whoop_metrics WHERE user_id = ? AND date = ?", (uid, today_iso))
            ts_row = c.fetchone()
            conn.close()
            if ts_row and ts_row["day_strain"] is not None:
                today_strain = float(ts_row["day_strain"])
        whoop = {
            "recovery_score": int(row["recovery_score"]) if row["recovery_score"] is not None else 50,
            "hrv_rmssd": float(row["hrv_rmssd"]) if row["hrv_rmssd"] is not None else 35.0,
            "sleep_performance": int(row["sleep_performance"]) if row["sleep_performance"] is not None else 85,
            "day_strain": today_strain
        }
    else:
        whoop = get_mock_whoop_data()
        today_strain = float(whoop.get("day_strain", 0.0))

    # Strava metrics: prioritize athlete's private strava_activities table records
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM strava_activities WHERE user_id = ? ORDER BY start_date DESC LIMIT 10", (uid,))
    rows = c.fetchall()
    conn.close()

    strava_tokens = get_setting("strava_tokens", None, user_id=uid)
    today_iso_str = get_athlete_date().isoformat()
    from app.services.strava_service import resolve_strava_local_start
    if strava_tokens and (not rows or not any((resolve_strava_local_start(dict(r), user_id=uid) or dict(r).get("start_date", "")).startswith(today_iso_str) for r in rows)):
        try:
            from app.services.strava_service import fetch_recent_strava_activities
            synced = fetch_recent_strava_activities(limit=10, user_id=uid)
            if synced:
                conn = get_db_connection()
                c = conn.cursor()
                c.execute("SELECT * FROM strava_activities WHERE user_id = ? ORDER BY start_date DESC LIMIT 10", (uid,))
                rows = c.fetchall()
                conn.close()
        except Exception:
            pass

    if rows:
        recent_acts = [dict(r) for r in rows]
    elif strava_tokens:
        recent_acts = []
    else:
        recent_acts = get_mock_strava_activities()

    rec_score = int(whoop.get("recovery_score") or 50)
    hrv = float(whoop.get("hrv_rmssd") or 35.0)
    sleep = int(whoop.get("sleep_performance") or 85)
    
    total_sec = sum(a.get("moving_time_sec") or 0 for a in recent_acts)
    vol_hours = round(total_sec / 3600.0, 1)

    # Detect activities completed today
    today_iso = get_athlete_date(uid).isoformat()
    from app.services.review_coach import get_activity_date_str
    today_activities = []
    for a in recent_acts:
        act_date_str = get_activity_date_str(a, user_id=uid)
        if act_date_str == today_iso:
            today_activities.append(a)

    today_acts = today_activities or []
    today_moving_min = sum(a.get("moving_time_sec") or 0 for a in today_acts) // 60
    has_active_day_strain = (today_strain >= 4.0) or (today_acts and today_strain >= 2.0)
    has_substantial_ride = (today_moving_min >= 20 and has_active_day_strain) or (today_moving_min >= 45 and today_strain >= 1.5)
    high_strain_reached = today_strain >= 13.5 or (today_strain >= 11.5 and rec_score <= 55)

    # Check recent intensity
    recent_high_intensity = False
    for a in recent_acts[:3]:
        if a.get("suffer_score", 0) > 70 or a.get("weighted_average_watts", 0) > (ftp * 0.88):
            recent_high_intensity = True

    # Retrieve trailing Strava stats (with recency decay)
    from app.services.strava_service import get_strava_trailing_stats
    strava_trailing = get_strava_trailing_stats(activities=recent_acts, days=7)
    vol_hours = float(strava_trailing.get("total_hours", vol_hours))
    total_tss = int(strava_trailing.get("total_tss", 0))
    acute_weighted_tss = int(strava_trailing.get("acute_weighted_tss", total_tss))
    yesterday_tss = int(strava_trailing.get("yesterday_tss", 0))
    load_profile = strava_trailing.get("load_profile", "Evenly Distributed")

    # Retrieve trailing Whoop strain stats
    if whoop_tokens or row:
        from app.services.whoop_service import get_trailing_whoop_stats
        trailing_stats = get_trailing_whoop_stats(days=7)
        trailing_7d_strain_avg = float(trailing_stats.get("trailing_7d_strain_avg", 0.0))
        recent_weighted_strain = float(trailing_stats.get("recent_weighted_strain", 0.0))
        yesterday_strain = float(trailing_stats.get("yesterday_strain", 0.0))
        strain_profile = trailing_stats.get("strain_profile", "Evenly Distributed")
        trailing_7d_high_strain_count = int(trailing_stats.get("trailing_7d_high_strain_count", 0))
    else:
        trailing_7d_strain_avg = float(whoop.get("trailing_7d_strain_avg", 11.4))
        recent_weighted_strain = float(whoop.get("recent_weighted_strain", 12.1))
        yesterday_strain = float(whoop.get("yesterday_strain", 14.2))
        strain_profile = whoop.get("strain_profile", "Recent Surge (Yesterday Heavy)")
        trailing_7d_high_strain_count = int(whoop.get("trailing_7d_high_strain_days", 2))

    # Retrieve current program phase (resolves actual Mon–today weekly load automatically)
    prog = get_current_program(user_id=get_current_user_id())
    phase_str = prog.get("phase", "Build Phase")

    # Retrieve athlete day target duration preferences
    from app.services.preferences_service import get_day_target_config
    tgt_dt = None
    if req.target_date:
        try:
            tgt_dt = datetime.date.fromisoformat(req.target_date[:10])
        except Exception:
            tgt_dt = None
    day_cfg = get_day_target_config(tgt_dt)
    is_rest_day = day_cfg.get("is_directive_rest", False) or day_cfg.get("is_default_rest", False)
    note_clean = (req.user_note or "").strip().lower()
    wants_rest_note = bool(note_clean and any(k in note_clean for k in [
        "rest day", "take today off", "full rest", "skip today", "no ride", "day off"
    ]) and not any(k in note_clean for k in ["active", "spin", "flush"]))
    from app.services.forecast_service import get_forecast_for_date
    cur_date_iso = (tgt_dt or get_athlete_date()).isoformat()
    forecast_entry = get_forecast_for_date(cur_date_iso, user_id=get_current_user_id())

    has_explicit_duration = (req.duration_min is not None)
    wants_rest = bool(wants_rest_note or (has_explicit_duration and req.duration_min == 0))
    has_explicit_override = bool(
        (note_clean and not wants_rest_note) or
        (has_explicit_duration and req.duration_min is not None and req.duration_min > 0)
    )

    pref_dur = day_cfg.get("preferred_duration_min", 45)
    fallback_dur = pref_dur if pref_dur > 0 else 45

    if wants_rest or (is_rest_day and not has_explicit_override):
        target_dur = 0
    elif has_explicit_duration and req.duration_min is not None and req.duration_min > 0:
        target_dur = req.duration_min
    elif (
        forecast_entry
        and forecast_entry.get("duration_min") is not None
        and int(forecast_entry["duration_min"]) > 0
        and not has_explicit_override
    ):
        target_dur = int(forecast_entry["duration_min"])
    else:
        target_dur = fallback_dur

    # Generate bundle (Primary + 2 Alternatives) with dual-load modeling
    bundle = build_workout_bundle(
        recovery_score=rec_score,
        hrv_rmssd=hrv,
        sleep_score=sleep,
        recent_volume_hours=vol_hours,
        recent_high_intensity=recent_high_intensity,
        target_duration_min=target_dur,
        ftp=ftp,
        user_note=req.user_note,
        program_phase=phase_str,
        today_strain=today_strain,
        today_activities=today_activities,
        trailing_7d_strain_avg=trailing_7d_strain_avg,
        trailing_7d_high_strain_count=trailing_7d_high_strain_count,
        recent_weighted_strain=recent_weighted_strain,
        yesterday_strain=yesterday_strain,
        total_tss=total_tss,
        acute_weighted_tss=acute_weighted_tss,
        yesterday_tss=yesterday_tss,
        load_profile=load_profile,
        strain_profile=strain_profile,
        target_date=tgt_dt,
        has_explicit_duration=has_explicit_duration
    )

    def _apply_intensity_scale(w_obj: Dict[str, Any], pct_delta: int) -> None:
        from app.services.ai_coach import enrich_workout_strain
        multiplier = 1.0 + (pct_delta / 100.0)
        for interval in w_obj.get("intervals", []):
            if "power_pct" in interval:
                interval["power_pct"] = max(40, round(interval["power_pct"] * multiplier))
            if "on_power_pct" in interval:
                interval["on_power_pct"] = max(45, round(interval["on_power_pct"] * multiplier))
            if "power_low_pct" in interval:
                interval["power_low_pct"] = max(35, round(interval["power_low_pct"] * multiplier))
            if "power_high_pct" in interval:
                interval["power_high_pct"] = max(45, round(interval["power_high_pct"] * multiplier))
        if w_obj.get("estimated_tss", 0) > 0:
            base_tss = w_obj.get("base_estimated_tss") or w_obj["estimated_tss"]
            w_obj["base_estimated_tss"] = base_tss
            # TSS scales with normalized power squared: TSS' = TSS * (multiplier ** 2)
            w_obj["estimated_tss"] = max(5, round(base_tss * (multiplier ** 2)))
        tag = f"[Intensity scaled by {pct_delta:+d}%]"
        if tag not in (w_obj.get("ai_rationale") or ""):
            w_obj["ai_rationale"] = f"{w_obj.get('ai_rationale', '')} {tag}".strip()
        w_obj["zwo_content"] = generate_zwo_xml(w_obj, ftp)
        w_obj["intervals_icu_text"] = generate_intervals_icu_text(w_obj, ftp=ftp)
        enrich_workout_strain(w_obj, ftp)

    # Apply intensity adjustment if requested
    if req.intensity_adjust and req.intensity_adjust != 0:
        for w in bundle["all_options"]:
            _apply_intensity_scale(w, req.intensity_adjust)

    # Check if a workout was scheduled with the coach for target date
    target_iso = req.target_date[:10] if req.target_date else today_iso
    from app.database import get_scheduled_workout_for_date, save_scheduled_workout
    from app.services.workout_catalog import rebuild_workout_for_duration
    from app.services.ai_coach import enrich_workout_strain
    scheduled_target = get_scheduled_workout_for_date(target_iso, user_id=uid)

    options_cache = get_current_options_cache()
    workout_cache = get_current_workout_cache()
    cached_id = workout_cache.get("id") if USER_WORKOUT_CACHE_DATE.get(uid) == cur_date_iso else None
    chosen_id = req.selected_option_id or cached_id
    scheduled_target_id = scheduled_target.get("id") if scheduled_target else None
    is_adjusting_alternative = bool(
        chosen_id
        and chosen_id != "workout_primary"
        and chosen_id != scheduled_target_id
    )

    # If user explicitly adjusted duration while a scheduled workout exists (without a conflicting text note
    # and without an alternative option selected), scale the scheduled workout to match the requested duration and persist it.
    if scheduled_target and has_explicit_duration and not note_clean and not is_adjusting_alternative:
        if target_dur > 0 and scheduled_target.get("duration_minutes") != target_dur:
            scheduled_target = rebuild_workout_for_duration(scheduled_target, target_dur, ftp=ftp)
            try:
                save_scheduled_workout(scheduled_target, target_iso, user_id=uid)
            except Exception:
                pass
        if req.intensity_adjust and req.intensity_adjust != 0 and target_dur > 0:
            _apply_intensity_scale(scheduled_target, req.intensity_adjust)

    is_explicit_adaptation = bool(
        note_clean or
        wants_rest or
        (req.intensity_adjust and req.intensity_adjust != 0) or
        (has_explicit_duration and scheduled_target and target_dur != scheduled_target.get("duration_minutes"))
    )
    if scheduled_target and not day_cfg.get("is_directive_rest") and not wants_rest:
        from app.services.ai_coach import sanitize_workout_briefing_consistency
        if sanitize_workout_briefing_consistency(scheduled_target, ftp=ftp, recovery_score=rec_score):
            try:
                save_scheduled_workout(scheduled_target, target_iso, user_id=uid)
            except Exception:
                pass
        is_synced = bool(scheduled_target.get("synced_to_zwift") or scheduled_target.get("pushed_to_zwift"))
        scheduled_target["badge"] = "🚀 Sent to Zwift" if is_synced else "⭐ Coach's Choice"
        scheduled_target["badge_color"] = "cyan" if is_synced else "emerald"
        scheduled_target["zwo_content"] = generate_zwo_xml(scheduled_target, ftp)
        scheduled_target["intervals_icu_text"] = generate_intervals_icu_text(scheduled_target, ftp=ftp)
        scheduled_target = enrich_workout_strain(scheduled_target, ftp)
        if (has_substantial_ride or high_strain_reached) and target_iso == today_iso and not is_explicit_adaptation and not has_explicit_override:
            scheduled_target["badge"] = "✅ Completed on Zwift"
            scheduled_target["badge_color"] = "emerald"
            scheduled_target["is_completed"] = True
            bundle["all_options"] = [bundle["primary"]] + [
                o for o in bundle["all_options"] if o.get("id") != bundle["primary"].get("id") and o.get("id") != scheduled_target.get("id")
            ] + [scheduled_target]
        elif not is_explicit_adaptation:
            bundle["primary"] = scheduled_target
            bundle["all_options"] = [scheduled_target] + [
                o for o in bundle["all_options"] if o.get("id") != "workout_primary" and o.get("id") != scheduled_target.get("id")
            ]
        else:
            bundle["all_options"] = [bundle["primary"]] + [
                o for o in bundle["all_options"] if o.get("id") != bundle["primary"].get("id") and o.get("id") != scheduled_target.get("id")
            ] + [scheduled_target]

    options_cache.clear()
    for opt in bundle["all_options"]:
        options_cache[opt["id"]] = opt

    # Determine active workout: check if athlete had selected an alternative option today
    if note_clean or wants_rest:
        active_workout = bundle["primary"]
        is_adapted = True
    elif chosen_id and chosen_id in options_cache:
        candidate_w = options_cache[chosen_id]
        if has_explicit_duration and candidate_w.get("duration_minutes") != target_dur:
            if target_dur > 0 and candidate_w.get("intervals"):
                candidate_w = rebuild_workout_for_duration(candidate_w, target_dur, ftp=ftp)
                candidate_w = enrich_workout_strain(candidate_w, ftp)
                options_cache[chosen_id] = candidate_w
                for idx, opt in enumerate(bundle["all_options"]):
                    if opt.get("id") == chosen_id:
                        bundle["all_options"][idx] = candidate_w
                active_workout = candidate_w
            else:
                active_workout = bundle["primary"]
        else:
            active_workout = candidate_w
        is_adapted = True
    else:
        active_workout = bundle["primary"]
        is_adapted = bool(note_clean or has_explicit_duration or (req.intensity_adjust and req.intensity_adjust != 0))

    workout_cache.clear()
    workout_cache.update(active_workout)
    USER_WORKOUT_CACHE_DATE[uid] = cur_date_iso

    # Persist explicit duration adjustment into coach_forecast_plan ONLY when adjusting the confirmed forecast primary
    # (never overwrite the original forecast with a recovery-adapted, rest-overridden, scheduled, or alternative workout)
    orig_fc_was_rest = bool(
        forecast_entry
        and (
            int(forecast_entry.get("duration_min") or 0) == 0
            or forecast_entry.get("is_directive_rest")
            or forecast_entry.get("is_default_rest")
        )
    )
    is_confirmed_forecast_primary = (
        not is_adjusting_alternative
        and not scheduled_target
        and not orig_fc_was_rest
        and active_workout.get("id") == "workout_primary"
        and "Forecast Confirmed" in str(active_workout.get("badge") or "")
        and not any(o.get("id") == "workout_alt_forecast" for o in bundle["all_options"])
    )
    if has_explicit_duration and forecast_entry and is_confirmed_forecast_primary:
        try:
            from app.services.ai_coach import _clean_forecast_body_rationale
            plan_map = get_setting("coach_forecast_plan", {}, user_id=uid)
            if isinstance(plan_map, dict) and cur_date_iso in plan_map:
                updated_entry = dict(plan_map[cur_date_iso])
                updated_entry["duration_min"] = int(active_workout.get("duration_minutes") if active_workout.get("duration_minutes") is not None else target_dur)
                if active_workout.get("title"):
                    updated_entry["title"] = active_workout["title"]
                if active_workout.get("focus_area"):
                    updated_entry["focus_area"] = active_workout["focus_area"]
                    updated_entry["focus"] = active_workout["focus_area"]
                if active_workout.get("estimated_tss") is not None:
                    updated_entry["estimated_tss"] = int(active_workout["estimated_tss"])
                if active_workout.get("total_xss") is not None:
                    updated_entry["estimated_xss"] = active_workout["total_xss"]
                for xk in ("low_xss", "high_xss", "peak_xss"):
                    if active_workout.get(xk) is not None:
                        updated_entry[xk] = active_workout[xk]
                if active_workout.get("intervals") is not None:
                    updated_entry["intervals"] = active_workout["intervals"]
                if active_workout.get("ai_rationale"):
                    clean_rat = _clean_forecast_body_rationale(active_workout["ai_rationale"]) or active_workout["ai_rationale"]
                    updated_entry["ai_rationale"] = clean_rat
                    updated_entry["description"] = clean_rat
                elif active_workout.get("description"):
                    updated_entry["description"] = _clean_forecast_body_rationale(active_workout["description"]) or active_workout["description"]
                if target_dur > 0:
                    updated_entry["is_default_rest"] = False
                    updated_entry["is_directive_rest"] = False
                plan_map[cur_date_iso] = updated_entry
                set_setting("coach_forecast_plan", plan_map, user_id=uid)
        except Exception:
            pass

    # Check if user describes planning a custom ride or uploaded a route
    if req.gpx_content or (req.user_note and is_planned_custom_ride_description(req.user_note)):
        custom_req = ReplaceCustomRideRequest(
            description=req.user_note or "",
            temp_f=req.temp_f or 74,
            humidity_pct=req.humidity_pct or 50,
            is_outdoor=True
        )
        if req.gpx_content:
            from app.services.plan_service import parse_gpx_content
            parsed_gpx = parse_gpx_content(req.gpx_content, req.gpx_filename or "Uploaded Route.gpx")
            if parsed_gpx.get("success"):
                custom_req.distance_miles = parsed_gpx.get("distance_miles")
                custom_req.elevation_gain_ft = parsed_gpx.get("elevation_gain_ft")
                custom_req.duration_min = parsed_gpx.get("estimated_duration_min")
                custom_req.title = parsed_gpx.get("title")
                custom_req.svg_path = parsed_gpx.get("svg_path")
                custom_req.map_points = parsed_gpx.get("map_points")
                custom_req.route_source = "gpx_upload"

        replaced = replace_with_custom_ride(custom_req)
        is_cust_out = (replaced["active_workout"].get("option_type") == "custom" and replaced["active_workout"].get("route_source") != "manual")
        _attach_fueling_preview(replaced["active_workout"], ftp, rec_score, trailing_7d_strain_avg, yesterday_tss, is_outdoor=is_cust_out)
        for opt in bundle["all_options"]:
            _attach_fueling_preview(opt, ftp, rec_score, trailing_7d_strain_avg, yesterday_tss, is_outdoor=False)
        return {
            "active_workout": replaced["active_workout"],
            "options": [replaced["active_workout"]] + [o for o in bundle["all_options"] if o["id"] != replaced["active_workout"]["id"]],
            "fueling_plan": replaced["fueling_plan"],
            "is_custom_replaced": True
        }

    for opt in bundle["all_options"]:
        _attach_fueling_preview(opt, ftp, rec_score, trailing_7d_strain_avg, yesterday_tss, is_outdoor=False)
    if "carbs_per_hour_g" not in active_workout:
        _attach_fueling_preview(active_workout, ftp, rec_score, trailing_7d_strain_avg, yesterday_tss, is_outdoor=False)

    response_payload: Dict[str, Any] = {
        "active_workout": active_workout,
        "options": bundle["all_options"]
    }
    if is_adapted:
        response_payload["is_user_adapted"] = True
        response_payload["fueling_plan"] = generate_fueling_plan(
            duration_min=int(active_workout.get("duration_minutes") if active_workout.get("duration_minutes") is not None else target_dur),
            distance_miles=float(active_workout.get("distance_miles") or 0.0),
            avg_power_watts=round(ftp * 0.72),
            ftp=ftp,
            intensity_type=active_workout.get("focus_area", "Endurance"),
            ride_title=active_workout.get("title", "Adapted Workout"),
            athlete_weight_kg=get_athlete_weight_kg(),
            temp_f=int(req.temp_f or 74),
            humidity_pct=int(req.humidity_pct or 50),
            is_outdoor=False,
            recovery_score=rec_score,
            trailing_strain_avg=trailing_7d_strain_avg,
            yesterday_tss=yesterday_tss
        )

    return response_payload

@router.post("/select")
def select_workout_option(req: WorkoutSelectRequest):
    if get_current_user_id() == "usr_guest":
        raise HTTPException(status_code=401, detail="Please sign in to select a workout.")
    options_cache = get_current_options_cache()
    workout_cache = get_current_workout_cache()
    if req.option_id in options_cache:
        selected = options_cache[req.option_id]
        workout_cache.clear()
        workout_cache.update(selected)

        ftp = int(get_setting("athlete_ftp", 250))
        conn = get_db_connection()
        c = conn.cursor()
        c.execute("SELECT * FROM whoop_metrics WHERE user_id = ? AND recovery_score IS NOT NULL ORDER BY date DESC LIMIT 1", (get_current_user_id(),))
        whoop_row = c.fetchone()
        conn.close()
        rec_score = int(whoop_row["recovery_score"]) if (whoop_row and whoop_row["recovery_score"] is not None) else 50
        from app.services.whoop_service import get_trailing_whoop_stats
        whoop_trailing = get_trailing_whoop_stats(days=7)
        strava_trailing = get_strava_trailing_stats(days=7)
        trailing_strain = float(whoop_trailing.get("trailing_7d_strain_avg") or strava_trailing.get("trailing_7d_strain_avg") or 11.0)
        yesterday_tss = int(strava_trailing.get("yesterday_tss", 0))

        fueling = generate_fueling_plan(
            duration_min=int(selected.get("duration_minutes") or 60),
            distance_miles=float(selected.get("distance_miles") or 0.0),
            avg_power_watts=round(ftp * 0.68),
            ftp=ftp,
            intensity_type=selected.get("focus_area", "Endurance"),
            ride_title=selected.get("title", "Selected Workout"),
            athlete_weight_kg=get_athlete_weight_kg(),
            temp_f=74,
            humidity_pct=50,
            is_outdoor=False,
            recovery_score=rec_score,
            trailing_strain_avg=trailing_strain,
            yesterday_tss=yesterday_tss
        )

        return {
            "success": True,
            "active_workout": selected,
            "options": list(options_cache.values()),
            "fueling_plan": fueling
        }
    raise HTTPException(status_code=404, detail="Option not found in current session")

@router.get("/current")
def get_current_workout():
    uid = get_current_user_id()
    if uid == "usr_guest":
        return {
            "active_workout": None,
            "options": []
        }
    today_iso = get_athlete_date().isoformat()
    from app.database import get_scheduled_workout_for_date, save_scheduled_workout
    from app.services.ai_coach import sanitize_workout_briefing_consistency
    scheduled = get_scheduled_workout_for_date(today_iso, user_id=uid)
    if scheduled:
        ftp_val = int(get_setting("athlete_ftp", 250, user_id=uid))
        if sanitize_workout_briefing_consistency(scheduled, ftp=ftp_val):
            try:
                save_scheduled_workout(scheduled, today_iso, user_id=uid)
            except Exception:
                pass
    workout_cache = get_current_workout_cache()
    options_cache = get_current_options_cache()
    if scheduled and (not workout_cache or workout_cache.get("id") != scheduled.get("id")):
        workout_cache.clear()
        workout_cache.update(scheduled)
        options_cache[scheduled.get("id", "workout_scheduled")] = scheduled
        if "carbs_per_hour_g" not in scheduled or any("carbs_per_hour_g" not in o for o in options_cache.values()):
            ctx = _get_user_fueling_context(uid)
            _attach_fueling_preview(scheduled, **ctx, is_outdoor=False)
            for o in options_cache.values():
                if "carbs_per_hour_g" not in o:
                    _attach_fueling_preview(o, **ctx, is_outdoor=False)
        return {
            "active_workout": scheduled,
            "options": list(options_cache.values())
        }

    if workout_cache:
        if "carbs_per_hour_g" not in workout_cache or any("carbs_per_hour_g" not in o for o in options_cache.values()):
            ctx = _get_user_fueling_context(uid)
            _attach_fueling_preview(workout_cache, **ctx, is_outdoor=False)
            for o in options_cache.values():
                if "carbs_per_hour_g" not in o:
                    _attach_fueling_preview(o, **ctx, is_outdoor=False)
        return {
            "active_workout": workout_cache,
            "options": list(options_cache.values())
        }
    return generate_workout(WorkoutGenerateRequest(duration_min=60))

@router.get("/scheduled")
def get_scheduled_workouts_endpoint():
    """Returns all workouts scheduled for today and upcoming dates."""
    uid = get_current_user_id()
    if uid == "usr_guest":
        return {
            "success": True,
            "scheduled_workouts": []
        }
    from app.database import get_upcoming_scheduled_workouts
    today_iso = get_athlete_date(uid).isoformat()
    workouts = get_upcoming_scheduled_workouts(today_iso, user_id=uid)
    return {
        "success": True,
        "scheduled_workouts": workouts
    }

@router.post("/replace-custom")
def replace_with_custom_ride(req: ReplaceCustomRideRequest):
    """
    Replaces the daily prescribed ride/workout with a custom ride,
    either from natural description or uploaded route, and generates its fueling plan.
    """
    if get_current_user_id() == "usr_guest":
        raise HTTPException(status_code=401, detail="Please sign in to replace your workout.")
    ftp = int(get_setting("athlete_ftp", 250))
    
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM whoop_metrics WHERE user_id = ? AND recovery_score IS NOT NULL ORDER BY date DESC LIMIT 1", (get_current_user_id(),))
    whoop_row = c.fetchone()
    conn.close()
    
    if whoop_row and whoop_row["recovery_score"] is not None:
        rec_score = int(whoop_row["recovery_score"])
    else:
        whoop = get_mock_whoop_data()
        rec_score = int(whoop.get("recovery_score", 50))
        
    from app.services.whoop_service import get_trailing_whoop_stats
    whoop_trailing = get_trailing_whoop_stats(days=7)
    strava_trailing = get_strava_trailing_stats(days=7)
    trailing_strain = float(whoop_trailing.get("trailing_7d_strain_avg") or strava_trailing.get("trailing_7d_strain_avg") or 11.0)
    yesterday_tss = int(strava_trailing.get("yesterday_tss", 0))

    desc = req.description or ""
    dist = float(req.distance_miles or 0.0)
    elev = float(req.elevation_gain_ft or 0.0)
    dur = int(req.duration_min or 0)
    title = req.title or ""
    intensity = req.intensity_type or "Endurance"

    if desc and dist <= 0:
        from app.services.plan_service import parse_plan_description
        parsed = parse_plan_description(desc)
        dist = float(parsed.get("distance_miles") or 40.0)
        elev = float(parsed.get("elevation_gain_ft") or 2000.0)
        dur = int(parsed.get("estimated_duration_min") or round(dist / 17.5 * 60))
        title = title or parsed.get("title") or f"Custom {dist:.0f}-Mile Planned Ride"
        intensity = intensity or parsed.get("intensity_type") or "Endurance"

    if dist <= 0:
        dist = 40.0
    if dur <= 0:
        dur = max(30, round(dist / 17.5 * 60))
    if not title:
        title = f"Custom {dist:.0f}-Mile Planned Ride"

    est_tss = max(20, round(dur * 0.65))

    # Calculate physiological target power based on Whoop recovery
    if rec_score < 40:
        base_pct = 62 # Zone 2 strictly, glycogen sparing
        pacing_label = f"Zone 2 Aerobic Base (Glycogen Protection, {round(ftp * 0.62)}W)"
    elif rec_score >= 67 and ("tempo" in intensity.lower() or "group" in intensity.lower()):
        base_pct = 72
        pacing_label = f"Tempo Pacing ({round(ftp * 0.72)}W)"
    else:
        base_pct = 67
        pacing_label = f"Endurance Simulation ({round(ftp * 0.67)}W)"

    warmup_s = 480
    cd_s = 300
    rem_s = max(300, (dur * 60) - warmup_s - cd_s)

    if dur >= 75 and rec_score >= 40:
        part1 = round(rem_s * 0.40)
        part2 = round(rem_s * 0.35)
        part3 = rem_s - part1 - part2
        tempo_pct = 78 if rec_score >= 67 else 72
        intervals = [
            {"type": "Warmup", "duration_sec": warmup_s, "power_low_pct": 50, "power_high_pct": 65, "cadence": 88, "name": "Dynamic Warmup"},
            {"type": "SteadyState", "duration_sec": part1, "power_pct": base_pct, "cadence": 90, "name": f"Aerobic Base ({dist * 0.4:.1f} mi)"},
            {"type": "SteadyState", "duration_sec": part2, "power_pct": tempo_pct, "cadence": 92, "name": f"Rolling Terrain Block ({dist * 0.35:.1f} mi)"},
            {"type": "SteadyState", "duration_sec": part3, "power_pct": base_pct, "cadence": 88, "name": f"Sustained Cruise ({dist * 0.25:.1f} mi)"},
            {"type": "Cooldown", "duration_sec": cd_s, "power_low_pct": 60, "power_high_pct": 45, "cadence": 82, "name": "Cooldown Spin"}
        ]
    else:
        intervals = [
            {"type": "Warmup", "duration_sec": warmup_s, "power_low_pct": 50, "power_high_pct": 65, "cadence": 88, "name": "Dynamic Warmup"},
            {"type": "SteadyState", "duration_sec": rem_s, "power_pct": base_pct, "cadence": 90, "name": f"{pacing_label} ({dist:.1f} mi)"},
            {"type": "Cooldown", "duration_sec": cd_s, "power_low_pct": 60, "power_high_pct": 45, "cadence": 82, "name": "Cooldown Spin"}
        ]

    fueling = generate_fueling_plan(
        duration_min=dur,
        distance_miles=dist,
        avg_power_watts=round(ftp * (base_pct / 100.0)),
        ftp=ftp,
        intensity_type=intensity,
        ride_title=title,
        athlete_weight_kg=get_athlete_weight_kg(),
        temp_f=int(req.temp_f or 74),
        humidity_pct=int(req.humidity_pct or 50),
        is_outdoor=req.is_outdoor,
        recovery_score=rec_score,
        trailing_strain_avg=trailing_strain,
        yesterday_tss=yesterday_tss
    )

    rationale_parts = [
        f"Custom Planned Ride: Replaced today's prescription with '{title}' ({dist:.1f} mi, est. {dur} min, {est_tss} TSS)."
    ]
    if rec_score < 40:
        rationale_parts.append(
            f"Whoop Recovery Alert ({rec_score}%): Autonomic readiness is low. "
            f"Pacing is capped strictly in Zone 2 ({round(ftp * (base_pct / 100.0))}W) to protect fatigued muscles, "
            f"and target fueling is boosted to {fueling['target_rates']['carbs_per_hour_g']}g/hr carbs to spare depleted glycogen reserves."
        )
    elif rec_score >= 67:
        rationale_parts.append(
            f"Whoop Recovery ({rec_score}%): High physiological readiness. Pacing calibrated at {round(ftp * (base_pct / 100.0))}W with optimal carb oxidation."
        )
    else:
        rationale_parts.append(
            f"Whoop Recovery ({rec_score}%): Moderate readiness. Steady aerobic endurance pacing recommended."
        )

    if trailing_strain >= 13.5 or yesterday_tss >= 80:
        rationale_parts.append(
            f"Trailing Load Impact: 7-day strain average ({trailing_strain:.1f}) and yesterday's TSS ({yesterday_tss}) indicate acute residual fatigue. "
            f"Pre-ride meal target increased to {fueling['pre_ride']['target_carbs_g']}g carbs."
        )

    if req.is_outdoor and (int(req.temp_f or 74) >= 78 or int(req.humidity_pct or 50) >= 55):
        rationale_parts.append(
            f"Weather Calibration: Outdoor conditions ({req.temp_f}°F, {req.humidity_pct}% humidity) elevate sweat rate. "
            f"Fluid intake scaled to {fueling['target_rates']['fluid_ml_per_hour']} ml/hr with {fueling['target_rates']['sodium_mg_per_hour']} mg/hr sodium."
        )

    ai_rationale = " ".join(rationale_parts)

    custom_workout = {
        "id": "workout_custom_replaced",
        "option_type": "custom",
        "badge": "✨ Custom Replaced Ride",
        "badge_color": "cyan",
        "title": title,
        "description": f"Custom {dist:.1f}-mile planned ride ({dur} min, {elev:.0f} ft climbing)",
        "focus_area": f"{dist:.1f} Miles • {intensity}",
        "duration_minutes": dur,
        "distance_miles": dist,
        "elevation_gain_ft": elev,
        "estimated_tss": est_tss,
        "summary_polyline": req.summary_polyline or "",
        "svg_path": req.svg_path or "",
        "map_points": req.map_points or [],
        "route_source": req.route_source or "manual",
        "ai_rationale": ai_rationale,
        "intervals": intervals
    }
    custom_workout["zwo_content"] = generate_zwo_xml(custom_workout, ftp)
    custom_workout["intervals_icu_text"] = generate_intervals_icu_text(custom_workout, ftp=ftp)
    from app.services.ai_coach import enrich_workout_strain
    custom_workout = enrich_workout_strain(custom_workout, ftp)

    workout_cache = get_current_workout_cache()
    outdoor_cache = get_current_outdoor_cache()
    options_cache = get_current_options_cache()
    workout_cache.clear()
    workout_cache.update(custom_workout)
    outdoor_cache.clear()
    outdoor_cache.update(custom_workout)
    options_cache["workout_custom_replaced"] = custom_workout

    return {
        "success": True,
        "message": f"Ride replaced with '{title}' ({dist:.1f} mi). Fueling plan generated!",
        "active_workout": custom_workout,
        "fueling_plan": fueling
    }

@router.post("/fueling-plan")
def get_custom_fueling_plan(req: FuelingPlanRequest):
    """Generates sports-science fueling strategy for specific ride and environmental conditions."""
    ftp = int(get_setting("athlete_ftp", req.ftp or 250))
    
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM whoop_metrics WHERE user_id = ? AND recovery_score IS NOT NULL ORDER BY date DESC LIMIT 1", (get_current_user_id(),))
    whoop_row = c.fetchone()
    conn.close()
    
    rec_score = int(whoop_row["recovery_score"]) if (whoop_row and whoop_row["recovery_score"] is not None) else 50
    from app.services.whoop_service import get_trailing_whoop_stats
    whoop_trailing = get_trailing_whoop_stats(days=7)
    strava_trailing = get_strava_trailing_stats(days=7)
    trailing_strain = float(whoop_trailing.get("trailing_7d_strain_avg") or strava_trailing.get("trailing_7d_strain_avg") or 11.0)
    yesterday_tss = int(strava_trailing.get("yesterday_tss", 0))

    plan = generate_fueling_plan(
        duration_min=req.duration_min or 60,
        distance_miles=req.distance_miles,
        avg_power_watts=req.avg_power_watts,
        ftp=ftp,
        intensity_type=req.intensity_type or "Endurance",
        ride_title=req.ride_title or "Selected Ride",
        athlete_weight_kg=get_athlete_weight_kg(),
        temp_f=int(req.temp_f or 74),
        humidity_pct=int(req.humidity_pct or 50),
        is_outdoor=req.is_outdoor if req.is_outdoor is not None else True,
        recovery_score=rec_score,
        trailing_strain_avg=trailing_strain,
        yesterday_tss=yesterday_tss
    )
    return plan

@router.get("/fueling-plan")
def get_active_fueling_plan(temp_f: int = 74, humidity_pct: int = 50, is_outdoor: bool = True):
    """Returns fueling plan for current active workout/ride."""
    workout_cache = get_current_workout_cache()
    outdoor_cache = get_current_outdoor_cache()
    options_cache = get_current_options_cache()
    workout = workout_cache or outdoor_cache or options_cache.get("workout_primary")
    if not workout:
        gen = generate_workout(WorkoutGenerateRequest(duration_min=60))
        workout = gen["active_workout"]
        
    dur = int(workout.get("duration_minutes") or workout.get("moving_time_min") or (workout.get("moving_time_sec", 3600) // 60) or 60)
    dist = float(workout.get("distance_miles") or (round(workout.get("distance_km", 0.0) * 0.621371, 1) if workout.get("distance_km") else 0.0))
    title = workout.get("title") or workout.get("name") or "Selected Ride"
    intensity = workout.get("focus_area") or workout.get("target_zone") or "Endurance"
    ftp = int(get_setting("athlete_ftp", 250))

    return get_custom_fueling_plan(FuelingPlanRequest(
        duration_min=dur,
        distance_miles=dist,
        ride_title=title,
        intensity_type=intensity,
        temp_f=temp_f,
        humidity_pct=humidity_pct,
        is_outdoor=is_outdoor,
        ftp=ftp
    ))

@router.post("/push-intervals-icu")
def push_to_zwift_via_intervals(req: IntervalsPushRequest):
    uid = get_current_user_id()
    if uid == "usr_guest":
        raise HTTPException(status_code=401, detail="Please sign in to push workouts to Zwift.")
    athlete_id = get_setting("intervals_athlete_id", "", user_id=uid)
    api_key = get_setting("intervals_icu_api_key", "", user_id=uid)
    
    if not athlete_id or not api_key or "•" in api_key or "\u2022" in api_key:
        return {
            "success": False,
            "error": "Intervals.icu API Key is unconfigured or needs to be re-entered. Please open Settings (⚙️) and enter your Intervals.icu API Key to enable direct Zwift sync."
        }
        
    workout_cache = get_current_workout_cache()
    options_cache = get_current_options_cache()
    workout = req.workout or workout_cache or options_cache.get("workout_primary")
    if not workout:
        gen = generate_workout(WorkoutGenerateRequest(duration_min=60))
        workout = gen["active_workout"]
        
    target_date = req.target_date or get_athlete_date().isoformat()
    ftp = int(get_setting("athlete_ftp", 250, user_id=uid))
    result = push_to_intervals_icu(athlete_id, api_key, workout, target_date, ftp=ftp)
    if result.get("success"):
        from app.database import save_scheduled_workout
        if workout:
            workout["pushed_to_zwift"] = True
            workout["synced_to_zwift"] = True
            workout["badge"] = "🚀 Sent to Zwift"
            workout["badge_color"] = "cyan"
            save_scheduled_workout(workout, target_date, user_id=uid)
        if workout_cache:
            workout_cache["pushed_to_zwift"] = True
            workout_cache["synced_to_zwift"] = True
            workout_cache["badge"] = "🚀 Sent to Zwift"
            workout_cache["badge_color"] = "cyan"
        if options_cache:
            for opt_id, opt in options_cache.items():
                if opt_id == workout.get("id") or opt_id == "workout_primary":
                    opt["pushed_to_zwift"] = True
                    opt["synced_to_zwift"] = True
                    opt["badge"] = "🚀 Sent to Zwift"
                    opt["badge_color"] = "cyan"
        result["active_workout"] = workout
        result["options"] = list(options_cache.values()) if options_cache else []
    return result

@router.post("/outdoor-recommendation")
def generate_outdoor_recommendation(req: OutdoorRecommendRequest):
    ftp = int(get_setting("athlete_ftp", 250))
    whoop_tokens = get_setting("whoop_tokens", None)
    
    uid = get_current_user_id()
    today_iso = get_athlete_date(uid).isoformat()
    today_strain = 0.0
    if whoop_tokens:
        conn = get_db_connection()
        c = conn.cursor()
        c.execute("SELECT * FROM whoop_metrics WHERE user_id = ? AND recovery_score IS NOT NULL ORDER BY date DESC LIMIT 1", (uid,))
        row = c.fetchone()
        if not row:
            c.execute("SELECT * FROM whoop_metrics WHERE user_id = ? ORDER BY date DESC LIMIT 1", (uid,))
            row = c.fetchone()
        ts_row = None
        if row and str(row["date"] or "")[:10] != today_iso:
            c.execute("SELECT day_strain FROM whoop_metrics WHERE user_id = ? AND date = ?", (uid, today_iso))
            ts_row = c.fetchone()
        conn.close()
        if row:
            row_date = str(row["date"] or "")[:10]
            if row_date == today_iso:
                today_strain = float(row["day_strain"] or 0.0)
            elif ts_row and ts_row["day_strain"] is not None:
                today_strain = float(ts_row["day_strain"])
            whoop = {
                "recovery_score": int(row["recovery_score"]) if row["recovery_score"] is not None else 50,
                "hrv_rmssd": float(row["hrv_rmssd"]) if row["hrv_rmssd"] is not None else 35.0,
                "sleep_performance": int(row["sleep_performance"]) if row["sleep_performance"] is not None else 85,
                "day_strain": today_strain
            }
        else:
            whoop = get_mock_whoop_data()
            today_strain = float(whoop.get("day_strain", 0.0))
    else:
        whoop = get_mock_whoop_data()
        today_strain = float(whoop.get("day_strain", 0.0))

    strava_tokens = get_setting("strava_tokens", None)
    if strava_tokens:
        conn = get_db_connection()
        c = conn.cursor()
        c.execute("SELECT * FROM strava_activities WHERE user_id = ? ORDER BY start_date DESC LIMIT 15", (uid,))
        rows = c.fetchall()
        conn.close()
        recent_acts = [dict(r) for r in rows] if rows else get_mock_strava_activities()
    else:
        recent_acts = get_mock_strava_activities()

    rec_score = int(whoop.get("recovery_score") or 50)
    hrv = float(whoop.get("hrv_rmssd") or 35.0)
    sleep = int(whoop.get("sleep_performance") or 85)
    
    total_sec = sum(a.get("moving_time_sec") or 0 for a in recent_acts)
    vol_hours = round(total_sec / 3600.0, 1)

    today_iso = get_athlete_date(uid).isoformat()
    from app.services.review_coach import get_activity_date_str
    today_activities = []
    for a in recent_acts:
        act_date_str = get_activity_date_str(a, user_id=uid)
        if act_date_str == today_iso:
            today_activities.append(a)

    recent_high_intensity = False
    for a in recent_acts[:3]:
        if (a.get("suffer_score") or 0) > 70 or (a.get("weighted_average_watts") or 0) > (ftp * 0.88):
            recent_high_intensity = True

    # Retrieve trailing Strava stats (with recency decay)
    from app.services.strava_service import get_strava_trailing_stats
    strava_trailing = get_strava_trailing_stats(activities=recent_acts, days=7)
    vol_hours = float(strava_trailing.get("total_hours", vol_hours))
    total_tss = int(strava_trailing.get("total_tss", 0))
    acute_weighted_tss = int(strava_trailing.get("acute_weighted_tss", total_tss))
    yesterday_tss = int(strava_trailing.get("yesterday_tss", 0))
    load_profile = strava_trailing.get("load_profile", "Evenly Distributed")

    if whoop_tokens:
        from app.services.whoop_service import get_trailing_whoop_stats
        trailing_stats = get_trailing_whoop_stats(days=7)
        trailing_7d_strain_avg = float(trailing_stats.get("trailing_7d_strain_avg", 0.0))
        recent_weighted_strain = float(trailing_stats.get("recent_weighted_strain", 0.0))
        yesterday_strain = float(trailing_stats.get("yesterday_strain", 0.0))
        strain_profile = trailing_stats.get("strain_profile", "Evenly Distributed")
        trailing_7d_high_strain_count = int(trailing_stats.get("trailing_7d_high_strain_count", 0))
    else:
        trailing_7d_strain_avg = float(whoop.get("trailing_7d_strain_avg", 11.4))
        recent_weighted_strain = float(whoop.get("recent_weighted_strain", 12.1))
        yesterday_strain = float(whoop.get("yesterday_strain", 14.2))
        strain_profile = whoop.get("strain_profile", "Recent Surge (Yesterday Heavy)")
        trailing_7d_high_strain_count = int(whoop.get("trailing_7d_high_strain_days", 2))

    # Resolve target duration: explicit req.duration_min > active/scheduled today workout > forecast/day pref > 60
    effective_dur = req.duration_min
    inherited_from_workout = False
    if effective_dur is None:
        active_w = get_current_workout_cache()
        if active_w and int(active_w.get("duration_minutes") or 0) >= 20:
            effective_dur = int(active_w["duration_minutes"])
            inherited_from_workout = True
        else:
            from app.database import get_scheduled_workout_for_date
            sched_w = get_scheduled_workout_for_date(today_iso, user_id=uid)
            if sched_w and int(sched_w.get("duration_minutes") or 0) >= 20:
                effective_dur = int(sched_w["duration_minutes"])
                inherited_from_workout = True
            else:
                from app.services.forecast_service import get_forecast_for_date
                from app.services.preferences_service import get_day_target_config
                f_entry = get_forecast_for_date(today_iso, user_id=uid)
                if f_entry and int(f_entry.get("duration_min") or 0) >= 20:
                    effective_dur = int(f_entry["duration_min"])
                else:
                    d_cfg = get_day_target_config()
                    pref_d = int(d_cfg.get("preferred_duration_min") or 60)
                    effective_dur = pref_d if pref_d >= 20 else 60

    from app.services.outdoor_coach import build_outdoor_ride_recommendation
    outdoor_bundle = build_outdoor_ride_recommendation(
        recovery_score=rec_score,
        hrv_rmssd=hrv,
        sleep_score=sleep,
        recent_volume_hours=vol_hours,
        recent_high_intensity=recent_high_intensity,
        today_strain=today_strain,
        trailing_7d_strain_avg=trailing_7d_strain_avg,
        trailing_7d_high_strain_count=trailing_7d_high_strain_count,
        recent_weighted_strain=recent_weighted_strain,
        yesterday_strain=yesterday_strain,
        total_tss=total_tss,
        acute_weighted_tss=acute_weighted_tss,
        yesterday_tss=yesterday_tss,
        load_profile=load_profile,
        strain_profile=strain_profile,
        target_duration_min=int(effective_dur or 60),
        ftp=ftp,
        user_note=req.user_note or "",
        today_activities=today_activities,
        explicit_duration=bool(req.duration_min is not None or inherited_from_workout),
    )

    outdoor_options = get_current_outdoor_options()
    outdoor_cache = get_current_outdoor_cache()
    outdoor_options.clear()
    for opt in outdoor_bundle["all_options"]:
        outdoor_options[opt["id"]] = opt

    primary_ride = outdoor_bundle["primary"]
    outdoor_cache.clear()
    outdoor_cache.update(primary_ride)

    ftp = int(get_setting("athlete_ftp", 250))
    for opt in outdoor_bundle["all_options"]:
        _attach_fueling_preview(opt, ftp, rec_score, trailing_7d_strain_avg, yesterday_tss, is_outdoor=True)
    if "carbs_per_hour_g" not in primary_ride:
        _attach_fueling_preview(primary_ride, ftp, rec_score, trailing_7d_strain_avg, yesterday_tss, is_outdoor=True)

    outdoor_fueling = generate_fueling_plan(
        duration_min=int(primary_ride.get("moving_time_min") or (primary_ride.get("moving_time_sec", 3600) // 60) or 60),
        distance_miles=float(primary_ride.get("distance_miles") or (round(primary_ride.get("distance_km", 0.0) * 0.621371, 1) if primary_ride.get("distance_km") else 25.0)),
        avg_power_watts=int(primary_ride.get("average_watts") or round(ftp * 0.68)),
        ftp=ftp,
        intensity_type=primary_ride.get("target_zone") or primary_ride.get("zone") or "Zone 2 Aerobic Base",
        ride_title=primary_ride.get("name", "Recommended Outdoor Route"),
        athlete_weight_kg=get_athlete_weight_kg(),
        temp_f=78,
        humidity_pct=60,
        is_outdoor=True,
        recovery_score=rec_score,
        trailing_strain_avg=trailing_7d_strain_avg,
        yesterday_tss=yesterday_tss
    )

    return {
        "success": True,
        "active_ride": primary_ride,
        "options": outdoor_bundle["all_options"],
        "all_routes": outdoor_bundle["all_routes"],
        "telemetry": outdoor_bundle["telemetry"],
        "fueling_plan": outdoor_fueling
    }

@router.get("/outdoor-recommendation")
def get_outdoor_recommendation(duration_min: int = 60, user_note: str = ""):
    return generate_outdoor_recommendation(OutdoorRecommendRequest(duration_min=duration_min, user_note=user_note))

@router.post("/select-outdoor")
def select_outdoor_option(req: OutdoorSelectRequest):
    if get_current_user_id() == "usr_guest":
        raise HTTPException(status_code=401, detail="Please sign in to select an outdoor ride.")
    target_id = str(req.ride_id).strip("'\"")
    
    ftp = int(get_setting("athlete_ftp", 250))
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM whoop_metrics WHERE user_id = ? AND recovery_score IS NOT NULL ORDER BY date DESC LIMIT 1", (get_current_user_id(),))
    whoop_row = c.fetchone()
    conn.close()
    rec_score = int(whoop_row["recovery_score"]) if (whoop_row and whoop_row["recovery_score"] is not None) else 50
    from app.services.whoop_service import get_trailing_whoop_stats
    whoop_trailing = get_trailing_whoop_stats(days=7)
    strava_trailing = get_strava_trailing_stats(days=7)
    trailing_strain = float(whoop_trailing.get("trailing_7d_strain_avg") or strava_trailing.get("trailing_7d_strain_avg") or 11.0)
    yesterday_tss = int(strava_trailing.get("yesterday_tss", 0))

    outdoor_options = get_current_outdoor_options()
    outdoor_cache = get_current_outdoor_cache()

    def make_fueling(ride_dict):
        return generate_fueling_plan(
            duration_min=int(ride_dict.get("moving_time_min") or (ride_dict.get("moving_time_sec", 3600) // 60) or 60),
            distance_miles=float(ride_dict.get("distance_miles") or (round(ride_dict.get("distance_km", 0.0) * 0.621371, 1) if ride_dict.get("distance_km") else 25.0)),
            avg_power_watts=int(ride_dict.get("average_watts") or round(ftp * 0.68)),
            ftp=ftp,
            intensity_type=ride_dict.get("target_zone") or ride_dict.get("zone") or "Zone 2 Aerobic Base",
            ride_title=ride_dict.get("name", "Selected Outdoor Route"),
            athlete_weight_kg=get_athlete_weight_kg(),
            temp_f=78,
            humidity_pct=60,
            is_outdoor=True,
            recovery_score=rec_score,
            trailing_strain_avg=trailing_strain,
            yesterday_tss=yesterday_tss
        )

    # 1. Check in outdoor_options with flexible key matching
    for k, v in list(outdoor_options.items()):
        if str(k).strip("'\"") == target_id or str(v.get("id")).strip("'\"") == target_id:
            outdoor_cache.clear()
            outdoor_cache.update(v)
            return {
                "success": True,
                "active_ride": v,
                "options": list(outdoor_options.values()),
                "fueling_plan": make_fueling(v)
            }

    # 2. Cache might have cleared (e.g. server auto-reload) -> Regenerate
    rec = generate_outdoor_recommendation(OutdoorRecommendRequest(duration_min=60))
    for k, v in list(outdoor_options.items()):
        if str(k).strip("'\"") == target_id or str(v.get("id")).strip("'\"") == target_id:
            outdoor_cache.clear()
            outdoor_cache.update(v)
            return {
                "success": True,
                "active_ride": v,
                "options": list(outdoor_options.values()),
                "fueling_plan": make_fueling(v)
            }

    # 3. Search in all_routes fallback
    for r in rec.get("all_routes", []):
        if str(r.get("id")).strip("'\"") == target_id:
            outdoor_cache.clear()
            outdoor_cache.update(r)
            return {
                "success": True,
                "active_ride": r,
                "options": rec.get("options", []),
                "fueling_plan": make_fueling(r)
            }

    raise HTTPException(status_code=404, detail=f"Outdoor ride option {target_id} not found")


# ==============================================================================
# WORKOUT ARCHIVE & LIBRARY ENDPOINTS
# ==============================================================================

class ArchiveWorkoutSaveRequest(BaseModel):
    id: Optional[str] = None
    title: str
    description: Optional[str] = ""
    focus_area: Optional[str] = "Custom"
    ai_rationale: Optional[str] = ""
    date: Optional[str] = None
    status: Optional[str] = "archived"
    intervals: List[Dict[str, Any]]
    duration_minutes: Optional[int] = None
    intensity_adjust_pct: Optional[int] = 0

class ArchiveWorkoutPreviewRequest(BaseModel):
    title: Optional[str] = "Custom Workout"
    ai_rationale: Optional[str] = ""
    intervals: List[Dict[str, Any]]
    duration_minutes: Optional[int] = None
    intensity_adjust_pct: Optional[int] = 0

class ArchivePushZwiftRequest(BaseModel):
    workout_id: Optional[str] = None
    archetype_id: Optional[str] = None
    workout: Optional[Dict[str, Any]] = None
    target_date: Optional[str] = None
    duration_min: Optional[int] = None
    intensity_adjust_pct: Optional[int] = 0
    save_to_archive: Optional[bool] = True


@router.get("/archive")
def get_workout_archive_and_library(
    duration_min: int = 60,
    zone: Optional[str] = None,
    q: Optional[str] = None,
    min_dur: Optional[int] = None,
    max_dur: Optional[int] = None,
    min_dist: Optional[float] = None,
    max_dist: Optional[float] = None,
    terrain: Optional[str] = None,
    sort: str = "recent",
):
    """Returns the user's prior/saved workouts, outdoor routes, and the structured Coach Library."""
    uid = get_current_user_id()
    ftp = int(get_setting("athlete_ftp", 250, user_id=uid))

    from app.services.workout_archive_service import (
        get_archived_outdoor_routes,
        get_archived_workouts,
        get_workout_library,
    )

    prior_workouts = [] if uid == "usr_guest" else get_archived_workouts(user_id=uid, ftp=ftp, query=q)
    library_workouts = get_workout_library(ftp=ftp, duration_min=duration_min, zone_filter=zone, query=q)
    outdoor_routes = [] if uid == "usr_guest" else get_archived_outdoor_routes(
        user_id=uid,
        ftp=ftp,
        query=q,
        min_duration_min=min_dur,
        max_duration_min=max_dur,
        min_distance_mi=min_dist,
        max_distance_mi=max_dist,
        terrain=terrain,
        sort_by=sort,
    )

    return {
        "success": True,
        "ftp": ftp,
        "prior_workouts": prior_workouts,
        "library_workouts": library_workouts,
        "outdoor_routes": outdoor_routes,
    }


@router.post("/archive/preview")
def preview_archive_workout(req: ArchiveWorkoutPreviewRequest):
    """Recalculates NP, IF, TSS, 3-tier XSS, .zwo XML, and Intervals.icu text for edited intervals."""
    uid = get_current_user_id()
    ftp = int(get_setting("athlete_ftp", 250, user_id=uid))
    from app.services.workout_archive_service import adjust_workout_structure

    base = {
        "title": req.title or "Custom Workout",
        "ai_rationale": req.ai_rationale or "",
        "intervals": req.intervals,
    }
    hydrated = adjust_workout_structure(
        base,
        target_duration_min=req.duration_minutes,
        intensity_adjust_pct=int(req.intensity_adjust_pct or 0),
        ftp=ftp,
    )
    return {
        "success": True,
        "ftp": ftp,
        "workout": hydrated,
    }


@router.post("/archive/save")
def save_archive_workout_endpoint(req: ArchiveWorkoutSaveRequest):
    """Saves a new or customized workout to the current user's Workout Archive."""
    uid = get_current_user_id()
    if uid == "usr_guest":
        raise HTTPException(status_code=401, detail="Sign in required to save custom workouts.")
    ftp = int(get_setting("athlete_ftp", 250, user_id=uid))

    from app.services.workout_archive_service import adjust_workout_structure, save_custom_workout

    base = {
        "id": req.id,
        "title": req.title.strip() or "Custom Workout",
        "description": req.description or req.ai_rationale or "",
        "focus_area": req.focus_area or "Custom",
        "ai_rationale": req.ai_rationale or "",
        "date": req.date or get_athlete_date(uid).isoformat(),
        "status": req.status or "archived",
        "intervals": req.intervals,
    }
    if req.duration_minutes or (req.intensity_adjust_pct and req.intensity_adjust_pct != 0):
        base = adjust_workout_structure(
            base,
            target_duration_min=req.duration_minutes,
            intensity_adjust_pct=int(req.intensity_adjust_pct or 0),
            ftp=ftp,
        )
        base["id"] = req.id
        base["date"] = req.date or get_athlete_date(uid).isoformat()
        base["status"] = req.status or "archived"

    saved = save_custom_workout(base, user_id=uid, ftp=ftp)
    return {
        "success": True,
        "message": f"Saved '{saved['title']}' to your Workout Archive.",
        "workout": saved,
    }


@router.delete("/archive/{workout_id}")
def delete_archive_workout_endpoint(workout_id: str):
    """Deletes a workout from the current user's Workout Archive."""
    uid = get_current_user_id()
    if uid == "usr_guest":
        raise HTTPException(status_code=401, detail="Sign in required.")
    from app.services.workout_archive_service import delete_archived_workout

    deleted = delete_archived_workout(workout_id, user_id=uid)
    if not deleted:
        raise HTTPException(status_code=404, detail="Archived workout not found.")
    return {"success": True, "deleted_id": workout_id}


@router.post("/archive/push-zwift")
def push_archive_workout_to_zwift(req: ArchivePushZwiftRequest):
    """
    Loads an archived, library, or customized workout, applies optional duration/intensity adjustments,
    and pushes it directly to Zwift via Intervals.icu.
    """
    uid = get_current_user_id()
    if uid == "usr_guest":
        raise HTTPException(status_code=401, detail="Sign in required to send workouts to Zwift.")

    athlete_id = get_setting("intervals_athlete_id", "", user_id=uid)
    api_key = get_setting("intervals_icu_api_key", "", user_id=uid)
    if not athlete_id or not api_key or "•" in api_key or "\u2022" in api_key:
        return {
            "success": False,
            "error": "Intervals.icu API Key is unconfigured or needs to be re-entered. Please open Settings (⚙️) and enter your Intervals.icu API Key to enable direct Zwift sync.",
        }

    ftp = int(get_setting("athlete_ftp", 250, user_id=uid))
    from app.services.workout_archive_service import (
        adjust_workout_structure,
        hydrate_workout_payload,
        resolve_workout_by_identifier,
        save_custom_workout,
    )

    workout = None
    if req.workout:
        workout = hydrate_workout_payload(req.workout, ftp=ftp, reconcile_duration=False)
    else:
        workout = resolve_workout_by_identifier(
            workout_id=req.workout_id,
            archetype_id=req.archetype_id,
            duration_min=int(req.duration_min or 60),
            ftp=ftp,
            user_id=uid,
        )

    if not workout:
        raise HTTPException(status_code=404, detail="Workout not found in archive or library.")

    if req.duration_min or (req.intensity_adjust_pct and req.intensity_adjust_pct != 0):
        workout = adjust_workout_structure(
            workout,
            target_duration_min=req.duration_min,
            intensity_adjust_pct=int(req.intensity_adjust_pct or 0),
            ftp=ftp,
        )

    target_date = req.target_date or get_athlete_date(uid).isoformat()
    result = push_to_intervals_icu(athlete_id, api_key, workout, target_date, ftp=ftp)

    if result.get("success"):
        workout["pushed_to_zwift"] = True
        workout["synced_to_zwift"] = True
        workout["badge"] = "🚀 Sent to Zwift"
        workout["badge_color"] = "cyan"
        workout["date"] = target_date
        workout["status"] = "scheduled"

        saved = save_custom_workout(workout, user_id=uid, ftp=ftp)
        workout = saved

        today_iso = get_athlete_date(uid).isoformat()
        if target_date == today_iso:
            workout_cache = get_current_workout_cache()
            options_cache = get_current_options_cache()
            workout_cache.clear()
            workout_cache.update(workout)
            options_cache[workout["id"]] = workout

        result["workout"] = workout
        result["active_workout"] = workout

    return result


class ArchiveGenerateAiRequest(BaseModel):
    prompt: str
    duration_minutes: Optional[int] = None


class ArchiveGenerateNotesRequest(BaseModel):
    title: Optional[str] = "Custom Workout"
    focus_area: Optional[str] = ""
    intervals: List[Dict[str, Any]] = []


def _summarize_intervals_for_ai(intervals: List[Dict[str, Any]], ftp: int) -> str:
    parts: List[str] = []
    for iv in intervals or []:
        t = str(iv.get("type") or "SteadyState")
        tl = t.lower()
        name = iv.get("name") or t
        if tl in ("repeats", "intervalblock", "intervals"):
            rep = int(iv.get("repeat") or 1)
            on_s = int(iv.get("on_duration_sec") or 60)
            off_s = int(iv.get("off_duration_sec") or 60)
            on_p = int(iv.get("on_power_pct") or 95)
            off_p = int(iv.get("off_power_pct") or 55)
            on_w = round(ftp * on_p / 100.0)
            off_w = round(ftp * off_p / 100.0)
            parts.append(f"{name}: {rep}x ({on_s}s @ {on_p}% FTP [{on_w}W] / {off_s}s @ {off_p}% FTP [{off_w}W])")
        elif tl in ("warmup", "cooldown", "ramp"):
            mins = round(int(iv.get("duration_sec") or 300) / 60.0, 1)
            lo = int(iv.get("power_low_pct") or 45)
            hi = int(iv.get("power_high_pct") or 75)
            parts.append(f"{name}: {mins:g}m ramp {lo}%->{hi}% FTP")
        else:
            mins = round(int(iv.get("duration_sec") or 300) / 60.0, 1)
            p = int(iv.get("power_pct") or 75)
            w = round(ftp * p / 100.0)
            parts.append(f"{name}: {mins:g}m @ {p}% FTP ({w}W)")
    return "; ".join(parts) if parts else "No intervals defined"


def _build_fallback_workout_notes(hydrated: Dict[str, Any], ftp: int) -> str:
    dur = int(hydrated.get("duration_minutes") or 0)
    np_w = int(hydrated.get("normalized_power_watts") or 0)
    if_val = float(hydrated.get("intensity_factor") or 0.0)
    tss = int(hydrated.get("estimated_tss") or 0)
    xss = round(float(hydrated.get("total_xss") or 0.0))
    low_x = round(float(hydrated.get("low_xss") or 0.0))
    high_x = round(float(hydrated.get("high_xss") or 0.0))
    peak_x = round(float(hydrated.get("peak_xss") or 0.0))
    summary = _summarize_intervals_for_ai(hydrated.get("intervals") or [], ftp)
    return (
        f"{dur}-minute structured session calibrated to {ftp}W FTP "
        f"(NP {np_w}W, IF {if_val:.2f}, ~{tss} TSS, {xss} XSS [{low_x} Low / {high_x} High / {peak_x} Peak]). "
        f"Structure: {summary}."
    )


def _normalize_ai_intervals(raw_intervals: Any) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    if not isinstance(raw_intervals, list):
        return out
    for iv in raw_intervals:
        if not isinstance(iv, dict):
            continue
        t = str(iv.get("type") or "SteadyState").strip()
        tl = t.lower()
        name = str(iv.get("name") or t).strip()[:60]
        cadence = max(55, min(130, int(iv.get("cadence") or 90)))
        if tl in ("repeats", "intervalblock", "intervals"):
            out.append({
                "type": "Repeats",
                "repeat": max(1, min(40, int(iv.get("repeat") or 4))),
                "on_duration_sec": max(10, min(3600, int(iv.get("on_duration_sec") or 120))),
                "off_duration_sec": max(10, min(3600, int(iv.get("off_duration_sec") or 60))),
                "on_power_pct": max(40, min(250, int(iv.get("on_power_pct") or 105))),
                "off_power_pct": max(35, min(140, int(iv.get("off_power_pct") or 55))),
                "cadence": cadence,
                "name": name or "Intervals",
            })
        elif tl in ("warmup", "cooldown", "ramp"):
            canon = "Warmup" if tl == "warmup" else ("Cooldown" if tl == "cooldown" else "Ramp")
            out.append({
                "type": canon,
                "duration_sec": max(60, min(7200, int(iv.get("duration_sec") or 300))),
                "power_low_pct": max(35, min(180, int(iv.get("power_low_pct") or (65 if canon == "Cooldown" else 45)))),
                "power_high_pct": max(35, min(180, int(iv.get("power_high_pct") or (40 if canon == "Cooldown" else 75)))),
                "cadence": cadence,
                "name": name or canon,
            })
        else:
            out.append({
                "type": "SteadyState",
                "duration_sec": max(30, min(10800, int(iv.get("duration_sec") or 300))),
                "power_pct": max(35, min(220, int(iv.get("power_pct") or 80))),
                "cadence": cadence,
                "name": name or "Steady Block",
            })
    return out


@router.post("/archive/generate-ai")
def generate_ai_library_workout(req: ArchiveGenerateAiRequest):
    """Generates a structured cycling workout from a natural-language prompt for the Workout Customizer."""
    uid = get_current_user_id()
    if uid == "usr_guest":
        raise HTTPException(status_code=401, detail="Sign in required to generate AI workouts.")
    prompt_text = (req.prompt or "").strip()
    if not prompt_text:
        raise HTTPException(status_code=400, detail="Please enter a workout prompt.")

    ftp = int(get_setting("athlete_ftp", 250, user_id=uid))
    from app.services.workout_archive_service import adjust_workout_structure
    from app.services.coach_chat_service import get_gemini_api_key
    from app.services.gemini_client import generate_structured_json

    dur_match = re.search(r"(\d{2,3})\s*(?:m|min|mins|minute|minutes)\b", prompt_text.lower())
    parsed_dur = int(req.duration_minutes or (dur_match.group(1) if dur_match else 0) or 0)
    target_dur = max(20, min(240, parsed_dur)) if parsed_dur > 0 else None

    api_key = get_gemini_api_key()
    generated: Optional[Dict[str, Any]] = None
    model_used: Optional[str] = None
    provider = "fallback"

    if api_key:
        schema = {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "focus_area": {"type": "string"},
                "ai_rationale": {"type": "string"},
                "intervals": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "type": {"type": "string"},
                            "name": {"type": "string"},
                            "duration_sec": {"type": "integer"},
                            "power_pct": {"type": "integer"},
                            "power_low_pct": {"type": "integer"},
                            "power_high_pct": {"type": "integer"},
                            "repeat": {"type": "integer"},
                            "on_duration_sec": {"type": "integer"},
                            "off_duration_sec": {"type": "integer"},
                            "on_power_pct": {"type": "integer"},
                            "off_power_pct": {"type": "integer"},
                            "cadence": {"type": "integer"},
                        },
                        "required": ["type", "name"],
                    },
                },
            },
            "required": ["title", "focus_area", "ai_rationale", "intervals"],
        }
        ai_prompt = (
            f"Design a structured indoor cycling workout for an athlete with FTP {ftp}W based on this request:\n"
            f"\"{prompt_text}\"\n"
            f"{f'Target total duration: {target_dur} minutes.' if target_dur else ''}\n\n"
            "Rules:\n"
            "- Always include a Warmup, structured main work blocks (SteadyState, Ramp, or Repeats), and a Cooldown.\n"
            "- Allowed interval `type` values: 'Warmup', 'SteadyState', 'Repeats', 'Ramp', 'Cooldown'.\n"
            "- For Warmup/Cooldown/Ramp: provide `duration_sec`, `power_low_pct`, `power_high_pct`, `cadence`, `name`.\n"
            "- For SteadyState: provide `duration_sec`, `power_pct`, `cadence`, `name`.\n"
            "- For Repeats: provide `repeat`, `on_duration_sec`, `off_duration_sec`, `on_power_pct`, `off_power_pct`, `cadence`, `name`.\n"
            "- Write `ai_rationale` as concise, accurate coaching notes explaining the physiological stimulus and execution cues."
        )
        parsed_json, model_used = generate_structured_json(
            api_key,
            ai_prompt,
            schema,
            system_instruction="You are an elite WorldTour cycling Directeur Sportive and exercise physiologist.",
            timeout=20.0,
            user_id=uid,
        )
        if isinstance(parsed_json, dict) and parsed_json.get("intervals"):
            norm_intervals = _normalize_ai_intervals(parsed_json.get("intervals"))
            if norm_intervals:
                generated = {
                    "id": None,
                    "title": str(parsed_json.get("title") or "AI Custom Workout").strip()[:90],
                    "focus_area": str(parsed_json.get("focus_area") or "Structured Training").strip()[:50],
                    "ai_rationale": str(parsed_json.get("ai_rationale") or "").strip(),
                    "source": "archive",
                    "intervals": norm_intervals,
                }
                provider = "gemini"

    if not generated:
        from app.services.workout_catalog import select_diverse_archetype
        pl = prompt_text.lower()
        cat = "sweet_spot"
        if any(k in pl for k in ("vo2", "v02", "40/20", "30/30", "30/15", "max aerobic", "5m")):
            cat = "vo2_max"
        elif any(k in pl for k in ("threshold", "ftp", "over-under", "over under", "20m")):
            cat = "threshold"
        elif any(k in pl for k in ("tempo", "torque", "climb", "muscular")):
            cat = "tempo"
        elif any(k in pl for k in ("endurance", "zone 2", "z2", "base", "aerobic", "easy", "recovery", "flush")):
            cat = "endurance_base"
        elif any(k in pl for k in ("sprint", "anaerobic", "neuromuscular", "express", "short", "time-crunched")):
            cat = "express"

        dur_val = target_dur or 60
        arch = select_diverse_archetype(cat, dur_val, ftp=ftp, user_id=uid)
        generated = {
            "id": None,
            "title": arch.get("title") or "Custom AI Workout",
            "focus_area": arch.get("focus_area") or "Structured Training",
            "ai_rationale": arch.get("ai_rationale") or "",
            "source": "archive",
            "intervals": arch.get("intervals") or [],
        }

    hydrated = adjust_workout_structure(
        generated,
        target_duration_min=target_dur if provider == "fallback" else None,
        ftp=ftp,
    )
    if not hydrated.get("ai_rationale"):
        hydrated["ai_rationale"] = _build_fallback_workout_notes(hydrated, ftp)
    hydrated["description"] = hydrated["ai_rationale"]
    hydrated["source"] = "archive"
    return {
        "success": True,
        "provider": provider,
        "model": model_used or "powersync-sports-science",
        "workout": hydrated,
    }


@router.post("/archive/generate-notes")
def generate_ai_workout_notes(req: ArchiveGenerateNotesRequest):
    """Generates fresh, accurate coaching notes & description based on the current modified intervals."""
    uid = get_current_user_id()
    if uid == "usr_guest":
        raise HTTPException(status_code=401, detail="Sign in required to generate workout notes.")
    ftp = int(get_setting("athlete_ftp", 250, user_id=uid))
    from app.services.workout_archive_service import adjust_workout_structure
    from app.services.coach_chat_service import get_gemini_api_key
    from app.services.gemini_client import generate_structured_json

    hydrated = adjust_workout_structure(
        {
            "title": (req.title or "Custom Workout").strip(),
            "focus_area": (req.focus_area or "").strip(),
            "ai_rationale": "",
            "intervals": req.intervals or [],
        },
        ftp=ftp,
    )
    interval_summary = _summarize_intervals_for_ai(hydrated.get("intervals") or [], ftp)
    fallback_notes = _build_fallback_workout_notes(hydrated, ftp)

    api_key = get_gemini_api_key()
    if api_key and hydrated.get("intervals"):
        schema = {
            "type": "object",
            "properties": {
                "notes": {"type": "string"},
                "focus_area": {"type": "string"},
            },
            "required": ["notes", "focus_area"],
        }
        prompt = (
            f"Write concise, accurate coaching notes (2-3 sentences) for this modified cycling workout:\n"
            f"- Title: {hydrated.get('title')}\n"
            f"- Athlete FTP: {ftp}W\n"
            f"- Duration: {hydrated.get('duration_minutes')} min\n"
            f"- Normalized Power: {hydrated.get('normalized_power_watts')}W (IF {hydrated.get('intensity_factor')})\n"
            f"- Estimated TSS: {hydrated.get('estimated_tss')} | Total XSS: {round(float(hydrated.get('total_xss') or 0))}\n"
            f"- Intervals: {interval_summary}\n\n"
            "Describe the actual physiological stimulus, target wattage/zones, and pacing focus of these exact intervals."
        )
        parsed, model_used = generate_structured_json(
            api_key,
            prompt,
            schema,
            system_instruction="You are a cycling coach writing concise, accurate workout descriptions.",
            timeout=14.0,
            user_id=uid,
        )
        if isinstance(parsed, dict) and str(parsed.get("notes") or "").strip():
            return {
                "success": True,
                "provider": "gemini",
                "model": model_used,
                "notes": str(parsed["notes"]).strip(),
                "focus_area": str(parsed.get("focus_area") or hydrated.get("focus_area") or "Custom").strip(),
            }

    return {
        "success": True,
        "provider": "fallback",
        "model": "powersync-sports-science",
        "notes": fallback_notes,
        "focus_area": hydrated.get("focus_area") or "Custom",
    }


@router.post("/archive/schedule-today")
def schedule_library_workout_today(req: ArchiveWorkoutSaveRequest):
    """Saves the customized workout and schedules it as today's active workout."""
    uid = get_current_user_id()
    if uid == "usr_guest":
        raise HTTPException(status_code=401, detail="Sign in required to schedule today's workout.")

    ftp = int(get_setting("athlete_ftp", 250, user_id=uid))
    today_iso = get_athlete_date(uid).isoformat()
    from app.database import save_scheduled_workout
    from app.services.workout_archive_service import adjust_workout_structure, save_custom_workout

    base = {
        "id": req.id,
        "title": req.title.strip() or "Custom Workout",
        "description": req.description or req.ai_rationale or "",
        "focus_area": req.focus_area or "Custom",
        "ai_rationale": req.ai_rationale or "",
        "date": today_iso,
        "status": "scheduled",
        "intervals": req.intervals,
    }
    if req.duration_minutes or (req.intensity_adjust_pct and req.intensity_adjust_pct != 0):
        base = adjust_workout_structure(
            base,
            target_duration_min=req.duration_minutes,
            intensity_adjust_pct=int(req.intensity_adjust_pct or 0),
            ftp=ftp,
        )
        base["id"] = req.id
        base["date"] = today_iso
        base["status"] = "scheduled"

    saved = save_custom_workout(base, user_id=uid, ftp=ftp)
    saved["badge"] = "⭐ Coach's Choice"
    saved["badge_color"] = "emerald"
    saved["date"] = today_iso
    saved["status"] = "scheduled"

    save_scheduled_workout(saved, today_iso, user_id=uid)

    workout_cache = get_current_workout_cache()
    options_cache = get_current_options_cache()
    workout_cache.clear()
    workout_cache.update(saved)
    options_cache[saved["id"]] = saved
    USER_WORKOUT_CACHE_DATE[uid] = today_iso

    return {
        "success": True,
        "message": f"Scheduled '{saved['title']}' as today's workout.",
        "target_date": today_iso,
        "workout": saved,
    }


class ArchivePushGarminRequest(BaseModel):
    ride_id: str
    course_name: Optional[str] = None


@router.post("/archive/push-garmin")
def push_archive_route_to_garmin(req: ArchivePushGarminRequest):
    """
    Fetches high-res GPS (or polyline fallback) for a prior outdoor ride,
    generates a GPX course, and pushes it directly to Garmin Connect Courses.
    """
    uid = get_current_user_id()
    if uid == "usr_guest":
        raise HTTPException(status_code=401, detail="Sign in required to send routes to Garmin.")

    from app.services.garmin_service import fetch_activity_gpx_data, push_course_to_garmin

    gpx_res = fetch_activity_gpx_data(req.ride_id, user_id=uid)
    if not gpx_res.get("success"):
        return gpx_res

    course_name = (req.course_name or gpx_res.get("name") or "PowerSync Route").strip()
    return push_course_to_garmin(
        course_name=course_name,
        gpx_xml=gpx_res["gpx_xml"],
        sport_type=gpx_res.get("sport_type", "Ride"),
        user_id=uid,
    )


@router.get("/archive/outdoor/{ride_id}/download-gpx")
def download_archive_outdoor_gpx(ride_id: str):
    """Generates and downloads a .gpx file for a prior outdoor ride."""
    uid = get_current_user_id()
    if uid == "usr_guest":
        raise HTTPException(status_code=401, detail="Sign in required to download GPX routes.")

    from app.services.garmin_service import fetch_activity_gpx_data

    gpx_res = fetch_activity_gpx_data(ride_id, user_id=uid)
    if not gpx_res.get("success"):
        raise HTTPException(status_code=404, detail=gpx_res.get("error", "Route not found."))

    safe_title = re.sub(r"[^A-Za-z0-9_-]+", "_", gpx_res.get("name") or "PowerSync_Route").strip("_")
    filename = f"{safe_title or 'PowerSync_Route'}.gpx"
    return Response(
        content=gpx_res["gpx_xml"],
        media_type="application/gpx+xml",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/archive/outdoor/{ride_id}")
def get_archive_outdoor_route_detail(ride_id: str):
    """Returns full GPS map_points and SVG path on demand for a single outdoor route."""
    uid = get_current_user_id()
    if uid == "usr_guest":
        raise HTTPException(status_code=401, detail="Sign in required.")
    ftp = int(get_setting("athlete_ftp", 250, user_id=uid))

    from app.services.workout_archive_service import get_single_outdoor_route_detail

    route = get_single_outdoor_route_detail(ride_id=ride_id, user_id=uid, ftp=ftp)
    if not route:
        raise HTTPException(status_code=404, detail="Outdoor route not found.")
    return {"success": True, "route": route}




