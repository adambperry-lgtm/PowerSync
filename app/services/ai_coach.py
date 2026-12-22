import json
import requests
import datetime
from typing import Dict, Any, List, Optional
from app.services.zwift_service import generate_zwo_xml, generate_intervals_icu_text
from app.database import get_active_target_plan, get_current_user_id, get_athlete_date
from app.services.workout_catalog import select_diverse_archetype

def enrich_workout_strain(workout: Dict[str, Any], ftp: int = 250) -> Dict[str, Any]:
    """
    Enriches a workout dictionary with 3-tier physiological strain metrics:
    Low XSS, High XSS, Peak XSS, Total XSS, Focus Duration, and W'bal battery depletion.
    """
    if not workout:
        return workout
    intervals = workout.get("intervals", [])
    if intervals:
        from app.services.strain_model_service import calculate_intervals_strain
        strain_res = calculate_intervals_strain(intervals, ftp=ftp)
        workout["strain_data"] = strain_res
        workout["low_xss"] = strain_res.get("low_xss", 0.0)
        workout["high_xss"] = strain_res.get("high_xss", 0.0)
        workout["peak_xss"] = strain_res.get("peak_xss", 0.0)
        workout["total_xss"] = strain_res.get("total_xss", 0.0)
        workout["focus_duration"] = strain_res.get("focus_duration", "Endurance / Century (>1h Focus)")
        workout["min_w_bal_pct"] = strain_res.get("min_w_bal_pct", 100.0)
        workout["battery_depleted_pct"] = strain_res.get("battery_depleted_pct", 0.0)
    else:
        workout["strain_data"] = {
            "low_xss": 0.0,
            "high_xss": 0.0,
            "peak_xss": 0.0,
            "total_xss": 0.0,
            "focus_duration": "Rest / Recovery",
            "min_w_bal_pct": 100.0,
            "battery_depleted_pct": 0.0,
            "w_bal_curve": []
        }
        workout["low_xss"] = 0.0
        workout["high_xss"] = 0.0
        workout["peak_xss"] = 0.0
        workout["total_xss"] = 0.0
        workout["focus_duration"] = "Rest / Recovery"
        workout["min_w_bal_pct"] = 100.0
        workout["battery_depleted_pct"] = 0.0
    return workout


def _clean_forecast_body_rationale(rationale: str) -> str:
    """
    Strips forecast wrapper prefixes ('Forecast Confirmed: ...', 'Original Forecasted Session ...')
    and future-outlook prefixes ('Expected Recovery: ~78% (...).') so forecast body rationales
    never repeat recovery projections or accumulate nested 'Forecast Confirmed:' wrappers.
    """
    import re
    s = (rationale or "").strip()
    if not s:
        return ""
    patterns = (
        r"^Forecast\s+Confirmed:\s*Projected\s+recovery\s+was\s+.*?\)\.\s*(?:Executing\s+the\s+planned\s+session\s+from\s+your\s+forward\s+forecast:\s*|Per\s+your\s+confirmed\s+forecast:\s*)?",
        r"^Original\s+Forecasted\s+Session\s*\(before\s+recovery\s+adaptation\):\s*Projected\s+recovery\s+was\s+.*?\)\.\s*",
        r"^Expected\s+Recovery:\s*~?\d+(?:\.\d+)?%\s*(?:\([^)]*\))?\.?\s*",
    )
    changed = True
    while changed and s:
        changed = False
        for pat in patterns:
            new_s = re.sub(pat, "", s, flags=re.IGNORECASE).strip()
            if new_s != s:
                s = new_s
                changed = True
    return s


def _max_interval_power_pct(intervals: List[Dict[str, Any]], exclude_ramps: bool = False) -> float:
    max_pct = 0.0
    ramp_max = 0.0
    for iv in intervals or []:
        iv_type = str(iv.get("type") or "").strip().lower()
        is_ramp = iv_type in ("warmup", "cooldown")
        for key in ("power_pct", "on_power_pct", "off_power_pct", "power_high_pct", "power_low_pct"):
            val = iv.get(key)
            if val is not None:
                try:
                    fv = float(val)
                except (TypeError, ValueError):
                    continue
                if is_ramp:
                    ramp_max = max(ramp_max, fv)
                else:
                    max_pct = max(max_pct, fv)
    if exclude_ramps:
        return max_pct if max_pct > 0 else ramp_max
    return max(max_pct, ramp_max)


def _lookup_catalog_rationale_and_focus(
    title: str,
    duration_min: int,
    ftp: int = 250,
    archetype_id: Optional[str] = None,
) -> Optional[Dict[str, str]]:
    """Looks up the canonical focus_area and sports-science ai_rationale from ZONE_ARCHETYPES when available."""
    try:
        from app.services.workout_catalog import ZONE_ARCHETYPES, _strip_duration_prefix
        stripped_title = _strip_duration_prefix(title or "")
        if not archetype_id and not stripped_title:
            return None
        dur = max(20, int(duration_min or 45))
        for builders in ZONE_ARCHETYPES.values():
            for b in builders:
                cand = b(dur, ftp, None)
                if archetype_id and cand.get("archetype_id") == archetype_id:
                    return {
                        "focus_area": str(cand.get("focus_area") or ""),
                        "ai_rationale": str(cand.get("ai_rationale") or ""),
                    }
                if stripped_title and _strip_duration_prefix(cand.get("title", "")) == stripped_title:
                    return {
                        "focus_area": str(cand.get("focus_area") or ""),
                        "ai_rationale": str(cand.get("ai_rationale") or ""),
                    }
    except Exception:
        pass
    return None


def _infer_focus_from_workout(
    title: str,
    intervals: List[Dict[str, Any]],
    current_focus: str,
    duration_min: int = 45,
    ftp: int = 250,
    archetype_id: Optional[str] = None,
) -> str:
    cf = (current_focus or "").strip()
    if cf and cf.lower() not in ("rest & recovery", "rest", "passive recovery", ""):
        return cf
    cat = _lookup_catalog_rationale_and_focus(title, duration_min, ftp=ftp, archetype_id=archetype_id)
    if cat and cat.get("focus_area"):
        return cat["focus_area"]
    t_low = (title or "").lower()
    if "sweet spot" in t_low:
        return "Sweet Spot Aerobic Density"
    if "threshold" in t_low or "ftp" in t_low:
        return "Threshold Development"
    if "vo2" in t_low:
        return "VO2 Max Intervals"
    if "sprint" in t_low or "anaerobic" in t_low:
        return "Anaerobic & Sprint Power"
    if "tempo" in t_low:
        return "Tempo Endurance"
    if "endurance" in t_low or "base" in t_low or "z2" in t_low or "zone 2" in t_low:
        return "Aerobic Base Endurance"
    if "recovery" in t_low or "easy spin" in t_low:
        return "Active Recovery"
    max_pct = _max_interval_power_pct(intervals, exclude_ramps=True)
    if max_pct > 120:
        return "Anaerobic & Sprint Power"
    if max_pct > 105:
        return "VO2 Max Intervals"
    if max_pct > 94:
        return "Threshold Development"
    if max_pct >= 84:
        return "Sweet Spot Aerobic Density"
    if max_pct > 75:
        return "Tempo Endurance"
    if max_pct > 55:
        return "Aerobic Base Endurance"
    return "Active Recovery"


def _is_rationale_contradictory_to_active_workout(
    rationale: str,
    title: str,
    focus: str,
    intervals: List[Dict[str, Any]],
) -> bool:
    r_low = _clean_forecast_body_rationale(rationale).lower()
    if not r_low:
        return True
    t_low = (title or "").lower()
    f_low = (focus or "").lower()
    work_max_pct = _max_interval_power_pct(intervals, exclude_ramps=True)
    is_easy_title = (
        any(k in t_low for k in ("rest", "active recovery", "recovery flush", "recovery spin", "easy spin"))
        or (work_max_pct <= 55 and "flush" in t_low)
    )

    strict_rest_phrases = (
        "full rest day",
        "dedicated weekly rest day",
        "dedicated rest day",
        "scheduled rest day",
        "rest-day directive",
        "weekly rest-day",
        "rest day or gentle active recovery spin",
        "zero training load",
        "spend the rest of today relaxing",
        "passive rest day",
        "designated as your dedicated rest day",
    )
    if (not is_easy_title or work_max_pct > 55) and any(p in r_low for p in strict_rest_phrases):
        return True
    if f_low in ("rest & recovery", "rest", "passive recovery") and intervals and work_max_pct > 55:
        return True
    if work_max_pct > 65 and not is_easy_title and any(
        p in r_low for p in (
            "gentle active recovery spin",
            "easy active recovery spin",
            "<55% ftp",
            "<50% ftp",
            "supercompensation before friday's ride",
        )
    ):
        return True
    if work_max_pct > 76 and not is_easy_title and any(
        p in r_low for p in ("gentle zone 2 spin", "<65% ftp")
    ):
        return True
    return False


def _synthesize_active_forecast_rationale(
    title: str,
    focus: str,
    duration_min: int,
    estimated_tss: int,
    recovery_score: int,
    intervals: List[Dict[str, Any]],
    ftp: int = 250,
    archetype_id: Optional[str] = None,
) -> str:
    cat = _lookup_catalog_rationale_and_focus(title, duration_min, ftp=ftp, archetype_id=archetype_id)
    if cat and cat.get("ai_rationale"):
        return cat["ai_rationale"]
    max_pct = _max_interval_power_pct(intervals, exclude_ramps=True)
    if max_pct > 120:
        zone_desc = "neuromuscular/anaerobic efforts above 120% FTP"
    elif max_pct > 105:
        zone_desc = f"VO2 max intervals (up to {int(round(max_pct))}% FTP)"
    elif max_pct > 94:
        zone_desc = f"threshold efforts (up to {int(round(max_pct))}% FTP)"
    elif max_pct >= 84:
        zone_desc = f"sustained Sweet Spot blocks (up to {int(round(max_pct))}% FTP)"
    elif max_pct > 75:
        zone_desc = f"steady Zone 3 tempo work (up to {int(round(max_pct))}% FTP)"
    elif max_pct > 55:
        zone_desc = "aerobic Zone 2 endurance pacing"
    else:
        zone_desc = "gentle Zone 1 active recovery (<55% FTP)"
    return (
        f"Prescribed {title} ({duration_min} min, ~{estimated_tss} TSS, {focus}) "
        f"featuring {zone_desc} to align with your {recovery_score}% Whoop recovery."
    )


def sanitize_workout_briefing_consistency(
    workout: Dict[str, Any],
    ftp: int = 250,
    recovery_score: int = 75,
) -> bool:
    """
    Ensures an active workout dictionary's focus_area and ai_rationale never retain
    contradictory rest-day text or duplicated 'Forecast Confirmed' / 'Expected Recovery' prefixes.
    Mutates `workout` in place and returns True if any field was repaired.
    """
    import re
    if not isinstance(workout, dict):
        return False
    dur = int(workout.get("duration_minutes") or workout.get("duration_min") or 0)
    intervals = workout.get("intervals") or []
    if dur <= 0 or workout.get("option_type") == "rest" or not intervals:
        return False

    repaired = False
    title = str(workout.get("title") or "")
    cur_focus = str(workout.get("focus_area") or "")
    new_focus = _infer_focus_from_workout(
        title, intervals, cur_focus, duration_min=dur, ftp=ftp, archetype_id=workout.get("archetype_id")
    )
    if new_focus and new_focus != cur_focus:
        workout["focus_area"] = new_focus
        repaired = True

    raw_rat = str(workout.get("ai_rationale") or "")
    fc_prefix_match = re.match(
        r"^(Forecast\s+Confirmed:\s*Projected\s+recovery\s+was\s+.*?\)\.\s*)",
        raw_rat,
        flags=re.IGNORECASE,
    )
    fc_header = fc_prefix_match.group(1) if fc_prefix_match else ""
    body = _clean_forecast_body_rationale(raw_rat)

    if _is_rationale_contradictory_to_active_workout(body, title, workout.get("focus_area") or new_focus, intervals):
        clean_body = _synthesize_active_forecast_rationale(
            title=title,
            focus=workout.get("focus_area") or new_focus,
            duration_min=dur,
            estimated_tss=int(workout.get("estimated_tss") or round(dur * 0.75)),
            recovery_score=recovery_score,
            intervals=intervals,
            ftp=ftp,
            archetype_id=workout.get("archetype_id"),
        )
        workout["ai_rationale"] = (
            f"{fc_header}Executing the planned session from your forward forecast: {clean_body}"
            if fc_header
            else clean_body
        )
        repaired = True
    elif fc_header:
        normalized = f"{fc_header}Executing the planned session from your forward forecast: {body}"
        if normalized != raw_rat:
            workout["ai_rationale"] = normalized
            repaired = True

    return repaired



def _get_goal_aligned_training_focus(uid: Optional[str]) -> Optional[Dict[str, Any]]:
    """
    Inspects the athlete's 1-Hz Spiderweb power profile relative to their Active Goal
    and returns the highest-priority unmet limiter and best matching catalog zone
    ('vo2_max' for 15s-10m gaps, 'sweet_spot' for 15m-60m threshold/stamina gaps).
    """
    if not uid or uid == "usr_guest":
        return None
    try:
        from app.services.power_profile_service import get_power_spiderweb_profile
        profile = get_power_spiderweb_profile(user_id=uid, timeframe="30d")
        active_goal = profile.get("active_goal")
        axes = profile.get("axes") or []
        if not active_goal or not axes:
            return None

        unmet = [
            ax for ax in axes
            if (ax.get("target_watts") or 0) > 0 and (ax.get("goal_remaining_watts") or 0) > 0
        ]
        if not unmet:
            return None

        goal_key = str(active_goal.get("target_key") or "").lower()

        def _priority_score(ax: Dict[str, Any]) -> float:
            rel_gap = float(ax["goal_remaining_watts"]) / max(1.0, float(ax["target_watts"]))
            if ax.get("key") == goal_key:
                rel_gap *= 1.35
            return rel_gap

        top = max(unmet, key=_priority_score)
        z_grp = top.get("zone_group", "vo2")
        zone = "sweet_spot" if z_grp == "threshold" else "vo2_max"
        return {
            "zone": zone,
            "limiter_key": top.get("key"),
            "limiter_name": top.get("name") or top.get("label"),
            "limiter_cur_w": int(top.get("current_watts") or 0),
            "limiter_target_w": int(top.get("target_watts") or 0),
            "limiter_gap_w": int(top.get("goal_remaining_watts") or 0),
            "goal_title": active_goal.get("target_title", "Active Goal"),
        }
    except Exception:
        return None


def build_adaptive_workout_local(
    recovery_score: int,
    hrv_rmssd: float,
    sleep_score: int,
    recent_volume_hours: float,
    recent_high_intensity: bool,
    target_duration_min: int = 60,
    ftp: int = 250,
    user_note: str = "",
    program_phase: str = "Build Phase",
    today_strain: float = 0.0,
    today_activities: Optional[List[Dict[str, Any]]] = None,
    trailing_7d_strain_avg: float = 0.0,
    trailing_7d_high_strain_count: int = 0,
    recent_weighted_strain: float = 0.0,
    yesterday_strain: float = 0.0,
    total_tss: int = 0,
    acute_weighted_tss: int = 0,
    yesterday_tss: int = 0,
    load_profile: str = "Evenly Distributed",
    strain_profile: str = "Evenly Distributed",
    target_plan: Optional[Dict[str, Any]] = None,
    target_date: Optional[datetime.date] = None,
    has_explicit_duration: bool = False
) -> Dict[str, Any]:
    duration = target_duration_min
    active_plan = target_plan if target_plan is not None else get_active_target_plan()
    days_until = active_plan.get("days_until") if active_plan else None
    
    # 3-Tier Strain Assessment (XSS Equivalent)
    from app.services.strain_model_service import calculate_trailing_strain_systems, calculate_intervals_strain
    strain_systems = calculate_trailing_strain_systems(ftp=ftp)
    acute_high_xss = strain_systems.get("acute_48h", {}).get("high_xss", 0.0)
    yesterday_high_xss = strain_systems.get("yesterday", {}).get("high_xss", 0.0)
    acute_peak_xss = strain_systems.get("acute_48h", {}).get("peak_xss", 0.0)
    has_glycolytic_surge = (acute_high_xss >= 30.0 or yesterday_high_xss >= 20.0)

    # 0. Parse explicit duration or intent from user_note if provided
    from app.database import get_setting, get_current_user_id
    from app.services.plan_service import get_plan_pause_state
    uid = get_current_user_id()
    pause_state = get_plan_pause_state(target_date=target_date, user_id=uid)
    is_travel_recovery = bool(pause_state.get("is_paused"))

    import re
    note_clean = (user_note or "").strip().lower()
    wants_rest_note = bool(note_clean and any(k in note_clean for k in [
        "rest day", "take today off", "full rest", "skip today", "no ride", "day off"
    ]) and not any(k in note_clean for k in ["active", "spin", "flush"]))
    wants_rest_pill = bool(has_explicit_duration and target_duration_min is not None and target_duration_min == 0)
    has_explicit_override = bool(
        (note_clean and not wants_rest_note) or
        (has_explicit_duration and target_duration_min is not None and target_duration_min > 0)
    )

    if is_travel_recovery and not has_explicit_override:
        p_reason = pause_state.get("reason") or "Travel & Recovery"
        p_start = pause_state.get("pause_start")
        p_end = pause_state.get("pause_end")
        r_start = pause_state.get("ramp_start")
        r_end = pause_state.get("ramp_end")
        r_days = pause_state.get("ramp_days", 0)
        window_str = f" ({p_start} to {p_end})" if (p_start and p_end) else ""
        ramp_str = f" Your {r_days}-day phase-back-in ramp begins {r_start} through {r_end}." if (r_days and r_start and r_end) else ""

        if pause_state.get("mode") == "light_maintenance":
            title = f"30-Min Light Maintenance Spin ({p_reason})"
            focus_area = "Active Recovery & Mobility"
            badge_text = "🧘 Plan Paused • Light Maintenance"
            ai_rationale = (
                f"Training Plan Paused{window_str}: Maintaining gentle aerobic blood flow with an optional 30-min Zone 1 spin (<55% FTP, ~{round(ftp * 0.50)}W) "
                f"and mobility work.{ramp_str}"
            )
            intervals = [
                {"type": "Warmup", "duration_sec": 300, "power_low_pct": 38, "power_high_pct": 48, "cadence": 85, "name": "Easy Warmup"},
                {"type": "SteadyState", "duration_sec": 1200, "power_pct": 50, "cadence": 88, "name": "Zone 1 Maintenance Spin"},
                {"type": "Cooldown", "duration_sec": 300, "power_low_pct": 48, "power_high_pct": 38, "cadence": 82, "name": "Relaxed Cooldown"}
            ]
            workout_obj = {
                "id": "workout_primary",
                "option_type": "recovery",
                "badge": badge_text,
                "badge_color": "emerald",
                "title": title,
                "description": f"Plan paused{window_str}. Optional light maintenance spin & mobility.",
                "focus_area": focus_area,
                "duration_minutes": 30,
                "estimated_tss": 12,
                "ai_rationale": ai_rationale,
                "intervals": intervals,
                "is_travel_recovery": True,
                "is_plan_paused": True,
            }
            workout_obj["zwo_content"] = generate_zwo_xml(workout_obj, ftp)
            workout_obj["intervals_icu_text"] = generate_intervals_icu_text(workout_obj)
            return enrich_workout_strain(workout_obj, ftp)

        title = f"Rest Day & Light Mobility ({p_reason})"
        focus_area = "Rest & Recovery"
        badge_text = "🧘 Plan Paused • Travel & Recovery"
        ai_rationale = (
            f"Training Plan Paused{window_str}: High-intensity intervals are paused while your active goals remain preserved. "
            f"Today is designated for restorative passive rest, travel adaptation, or light mobility.{ramp_str}"
        )
        workout_obj = {
            "id": "workout_primary",
            "option_type": "rest",
            "badge": badge_text,
            "badge_color": "emerald",
            "title": title,
            "description": f"Plan paused{window_str}. Rest, travel recovery, and light mobility work.",
            "focus_area": focus_area,
            "duration_minutes": 0,
            "estimated_tss": 0,
            "ai_rationale": ai_rationale,
            "intervals": [],
            "is_travel_recovery": True,
            "is_plan_paused": True,
        }
        workout_obj["zwo_content"] = generate_zwo_xml(workout_obj, ftp)
        workout_obj["intervals_icu_text"] = generate_intervals_icu_text(workout_obj)
        return enrich_workout_strain(workout_obj, ftp)

    if note_clean and not wants_rest_note:
        dur_min_match = re.search(r'\b(\d{2,3})\s*(?:m|min|mins|minute|minutes)\b', note_clean)
        dur_hr_match = re.search(r'\b(\d+(?:\.\d+)?)\s*(?:h|hr|hrs|hour|hours)\b', note_clean)
        if dur_min_match:
            parsed_d = int(dur_min_match.group(1))
            if 15 <= parsed_d <= 240:
                duration = parsed_d
        elif dur_hr_match:
            parsed_d = round(float(dur_hr_match.group(1)) * 60)
            if 15 <= parsed_d <= 240:
                duration = parsed_d

    # 0A. Check if today is a scheduled weekly rest day per athlete preferences
    from app.services.preferences_service import get_day_target_config
    day_cfg = get_day_target_config(target_date)
    is_dir_rest = day_cfg.get("is_directive_rest", False)
    is_default_rest = day_cfg.get("is_default_rest", False)

    if has_explicit_override and duration <= 0:
        pref_d = day_cfg.get("preferred_duration_min", 45)
        duration = pref_d if pref_d > 0 else 45

    is_scheduled_rest_day = wants_rest_note or wants_rest_pill or ((is_default_rest or is_dir_rest) and not has_explicit_override)
    
    if is_scheduled_rest_day:
        title = "Rest Day or Easy Spin" if is_dir_rest and not (wants_rest_note or wants_rest_pill) else "Rest & Recovery"
        focus_area = "Rest & Recovery"
        badge_text = "✨ Adapted Rest Day" if (wants_rest_note or wants_rest_pill) else ("📋 Schedule Directive" if is_dir_rest else "🛋️ Scheduled Rest Day")
        dir_supercomp_tail = (
            "to allow cellular supercompensation before Friday's ride."
            if day_cfg.get("weekday_key") == "thursday"
            else "to satisfy your weekly rest-day directive and support cellular supercompensation for the rest of the week."
        )
        ai_rationale = (
            f"Adapted to your instruction ('{user_note}'): Today is set as a full passive rest day to prioritize autonomic recovery ({recovery_score}% Whoop recovery) and glycogen restoration."
            if wants_rest_note else (
                f"Rest Day Selected: Today is set as a full passive rest day to prioritize autonomic recovery ({recovery_score}% Whoop recovery) and glycogen restoration."
                if wants_rest_pill else (
                    f"Whoop recovery is {recovery_score}%. Per your forward directive, {day_cfg.get('day_name', 'today')} is recommended as a full rest day or gentle active recovery spin (<55% FTP, <{int(ftp * 0.55)}W, ~15 Low XSS) {dir_supercomp_tail}"
                    if is_dir_rest else
                    (day_cfg.get("notes") or f"Per your coaching schedule preferences, {day_cfg.get('day_name', 'today')} is designated as your dedicated rest day. Your Whoop recovery is {recovery_score}%. Focus on hydration, mobility, and restorative sleep before your upcoming sessions.")
                )
            )
        )
        workout_obj = {
            "id": "workout_primary",
            "option_type": "rest",
            "badge": badge_text,
            "badge_color": "emerald",
            "title": title,
            "description": f"Scheduled rest day for {day_cfg.get('day_name', 'today')}",
            "focus_area": focus_area,
            "duration_minutes": 0,
            "estimated_tss": 0,
            "ai_rationale": ai_rationale,
            "intervals": []
        }
        workout_obj["zwo_content"] = generate_zwo_xml(workout_obj, ftp)
        workout_obj["intervals_icu_text"] = generate_intervals_icu_text(workout_obj)
        return enrich_workout_strain(workout_obj, ftp)

    if duration is None or duration <= 0:
        pref_d = day_cfg.get("preferred_duration_min", 45)
        duration = pref_d if pref_d > 0 else 45

    # 0B. Check if athlete already trained today or reached target daily strain
    cur_eval_date = target_date or get_athlete_date()
    is_eval_today = (cur_eval_date == get_athlete_date())
    today_acts = today_activities or []
    today_moving_min = sum(a.get("moving_time_sec") or 0 for a in today_acts) // 60
    # Must be corroborated by daytime cardiovascular strain (or substantial moving time with daytime strain).
    # A fresh morning recovery baseline (e.g. 0.0 strain with 95% recovery) should never be blocked as "already trained".
    has_active_day_strain = (today_strain >= 4.0) or (today_acts and today_strain >= 2.0)
    has_substantial_ride = (today_moving_min >= 20 and has_active_day_strain) or (today_moving_min >= 45 and today_strain >= 1.5)
    high_strain_reached = today_strain >= 13.5 or (today_strain >= 11.5 and recovery_score <= 55)
    
    if is_eval_today and (has_substantial_ride or high_strain_reached) and not has_explicit_override:
        act_name = today_acts[0].get("name", "training session") if today_acts else "an intense session"
        dur_note = f" ({today_moving_min}m)" if today_moving_min > 0 else ""
        title = "Daily Target Achieved — Rest & Recovery"
        focus_area = "Active Recovery & Restoration"
        trailing_note = f" (trailing 7D strain avg: {trailing_7d_strain_avg:.1f})" if trailing_7d_strain_avg > 0 else ""
        ai_rationale = (
            f"You've already completed '{act_name}'{dur_note} today with a current Whoop day strain of {today_strain:.1f}{trailing_note}. "
            f"Given your {recovery_score}% recovery score, your body has absorbed its optimal training stimulus for today. "
            f"Further high-intensity riding would cause non-functional overreaching and impair tomorrow's adaptation. "
            f"Recommended action: Rest, hydrate, or do a gentle 20-minute active recovery spin to flush the legs."
        )
        intervals = [
            {"type": "Warmup", "duration_sec": 300, "power_low_pct": 35, "power_high_pct": 45, "cadence": 85, "name": "Gentle Spin"},
            {"type": "SteadyState", "duration_sec": 600, "power_pct": 48, "cadence": 88, "name": "Zone 1 Active Flush"},
            {"type": "Cooldown", "duration_sec": 300, "power_low_pct": 45, "power_high_pct": 35, "cadence": 80, "name": "Easy Spin Out"}
        ]
        duration = 20
        estimated_tss = 8
        workout_obj = {
            "id": "workout_primary",
            "option_type": "recovery",
            "badge": f"✅ {today_strain:.1f} Strain Met",
            "badge_color": "emerald",
            "title": title,
            "description": f"Daily target met with {today_strain:.1f} Whoop strain. Recommended active recovery.",
            "focus_area": focus_area,
            "duration_minutes": duration,
            "estimated_tss": estimated_tss,
            "ai_rationale": ai_rationale,
            "intervals": intervals
        }
        workout_obj["zwo_content"] = generate_zwo_xml(workout_obj, ftp)
        workout_obj["intervals_icu_text"] = generate_intervals_icu_text(workout_obj)
        return enrich_workout_strain(workout_obj, ftp)

    # 0B-2. Phase-Back-In Progressive Ramp (following a scheduled plan pause)
    if pause_state.get("is_phase_in") and not has_explicit_override:
        tier = pause_state.get("phase_in_tier") or "early_aerobic"
        ramp_idx = pause_state.get("ramp_day_index", 1)
        ramp_days = pause_state.get("ramp_days", 4)
        dur_scale = float(pause_state.get("duration_scale") or 0.7)
        ramp_dur = max(25, min(duration, int(round((duration * dur_scale) / 5.0) * 5)))

        if tier == "early_aerobic" or recovery_score < 50:
            zone_key = "endurance_base"
            tier_label = "Aerobic Re-Entry (Z1/Z2)"
        elif tier == "mid_tempo":
            zone_key = "tempo" if recovery_score >= 55 else "endurance_base"
            tier_label = "Progressive Tempo Re-Entry" if zone_key == "tempo" else "Aerobic Base Re-Entry"
        else:
            zone_key = "sweet_spot" if (recovery_score >= 60 and not has_glycolytic_surge) else "tempo"
            tier_label = "Sub-Threshold Re-Entry" if zone_key == "sweet_spot" else "Tempo Re-Entry"

        plan_ctx_str = f"Phase-Back-In Day {ramp_idx}/{ramp_days}"
        selected = select_diverse_archetype(zone_key, ramp_dur, ftp=ftp, plan_ctx=plan_ctx_str, user_id=uid)
        p_reason = pause_state.get("reason") or "Travel / Break"
        workout_obj = {
            "id": "workout_primary",
            "option_type": "primary",
            "badge": f"🔄 Phase-Back-In (Day {ramp_idx}/{ramp_days})",
            "badge_color": "blue",
            "title": f"{selected['title']} (Phase-In)",
            "description": f"{tier_label} following your {p_reason} pause ({ramp_dur}m, capped at ~{pause_state.get('intensity_cap_pct', 75)}% FTP).",
            "focus_area": f"Phase-Back-In • {tier_label}",
            "duration_minutes": ramp_dur,
            "estimated_tss": selected["estimated_tss"],
            "ai_rationale": (
                f"Phase-Back-In Day {ramp_idx} of {ramp_days} (following {p_reason} pause {pause_state.get('pause_start')} to {pause_state.get('pause_end')}): "
                f"Volume scaled to {ramp_dur} min ({int(round(dur_scale * 100))}% of normal) with {tier_label} to rebuild aerobic rhythm "
                f"and protect recovery ({recovery_score}% Whoop recovery) before returning to full block intensity."
            ),
            "intervals": selected["intervals"],
            "is_phase_in": True,
            "archetype_id": selected.get("archetype_id"),
        }
        workout_obj["zwo_content"] = generate_zwo_xml(workout_obj, ftp)
        workout_obj["intervals_icu_text"] = generate_intervals_icu_text(workout_obj)
        return enrich_workout_strain(workout_obj, ftp)

    # 0C. Explicit User Note Workout Adaptation (when athlete enters a training instruction)
    if note_clean:
        from app.services.zwift_service import reconcile_workout_intervals
        w_sec = 360 if duration <= 40 else 420
        c_sec = 240 if duration <= 40 else 300
        custom_matched = True

        if any(k in note_clean for k in ["ftp test", "ramp test", "20m test", "20-min test", "20 min test"]):
            from app.services.ftp_test_service import build_ftp_test_workout
            proto = "ramp_test" if ("ramp" in note_clean or (has_explicit_duration and duration <= 45)) else "20m_coggan"
            req_dur = duration if has_explicit_duration and duration >= 30 else None
            test_w = build_ftp_test_workout(protocol_type=proto, ftp=ftp, duration_min=req_dur)
            test_w["badge"] = "🧪 Coach FTP Test"
            test_w["ai_rationale"] = f"Adapted to your instruction ('{user_note}'): {test_w['ai_rationale']}"
            return test_w

        if any(k in note_clean for k in ["recovery", "easy", "flush", "zone 1", "z1", "spin", "tired", "exhausted", "sore", "light", "gentle"]):
            title = f"{duration}-Min Active Recovery & Flush"
            focus_area = "Active Recovery"
            estimated_tss = max(8, int(duration * 0.38))
            ai_rationale = (
                f"Adapted to your instruction ('{user_note}'): Dialed into a gentle {duration}-minute Zone 1 active recovery spin (<55% FTP, ~{round(ftp * 0.50)}W) "
                f"calibrated for your {recovery_score}% Whoop recovery to promote blood flow and clear metabolic fatigue without autonomic strain."
            )
            intervals = [
                {"type": "Warmup", "duration_sec": 300, "power_low_pct": 40, "power_high_pct": 52, "cadence": 86, "name": "Gentle Ramp Up"},
                {"type": "SteadyState", "duration_sec": max(300, (duration * 60) - 540), "power_pct": 52, "cadence": 90, "name": "Zone 1 Active Flush"},
                {"type": "Cooldown", "duration_sec": 240, "power_low_pct": 52, "power_high_pct": 38, "cadence": 82, "name": "Easy Spin Out"}
            ]
        elif any(k in note_clean for k in ["sweet spot", "sweetspot", "sst", "sub-threshold", "subthreshold"]):
            uid = get_current_user_id()
            plan_note = f"T-{days_until} Event Prep" if (active_plan and days_until is not None) else None
            selected = select_diverse_archetype("sweet_spot", duration, ftp=ftp, plan_ctx=plan_note, user_id=uid)
            title = selected["title"]
            focus_area = selected["focus_area"]
            estimated_tss = selected["estimated_tss"]
            ai_rationale = (
                f"Adapted to your instruction ('{user_note}'): Configured {title} "
                f"({selected['ai_rationale']}) for high aerobic density with controlled autonomic cost ({recovery_score}% Whoop recovery)."
            )
            intervals = selected["intervals"]
        elif any(k in note_clean for k in ["over-under", "over under", "overunder", "threshold", "zone 4", "z4", "lactate", "ftp"]):
            uid = get_current_user_id()
            plan_note = f"T-{days_until} Event Prep" if (active_plan and days_until is not None) else None
            forced_id = "sst_over_under" if any(k in note_clean for k in ["over-under", "over under", "overunder"]) else None
            selected = select_diverse_archetype("sweet_spot", duration, ftp=ftp, plan_ctx=plan_note, user_id=uid, forced_archetype_id=forced_id)
            title = selected["title"]
            focus_area = selected["focus_area"]
            estimated_tss = selected["estimated_tss"]
            ai_rationale = (
                f"Adapted to your instruction ('{user_note}'): Built {title} "
                f"({selected['ai_rationale']}) to maximize lactate clearance and raise your threshold ceiling."
            )
            intervals = selected["intervals"]
        elif any(k in note_clean for k in ["vo2", "hiit", "microburst", "high intensity", "hard", "anaerobic", "sprint", "tabata", "zone 5", "z5", "intervals", "30/30", "40/20"]):
            if any(k in note_clean for k in ["microburst", "30/30", "40/20", "tabata", "sprint"]):
                title = f"{duration}-Min High-Cadence Microbursts"
                focus_area = "VO2 Max & Neuromuscular"
                estimated_tss = int(duration * 0.88)
                main_sec = max(480, (duration * 60) - w_sec - c_sec - 300)
                reps = max(6, main_sec // 60)
                ai_rationale = (
                    f"Adapted to your instruction ('{user_note}'): Prescribed {duration}-minute High-Cadence Microbursts "
                    f"(30s @ 120% FTP / {round(ftp * 1.20)}W, 30s @ 50% FTP) to drive peak oxygen uptake and fast-twitch recruitment."
                )
                intervals = [
                    {"type": "Warmup", "duration_sec": w_sec, "power_low_pct": 45, "power_high_pct": 78, "cadence": 90, "name": "Gradual Wattage Ramp"},
                    {"type": "Repeats", "repeat": reps, "on_duration_sec": 30, "off_duration_sec": 30, "on_power_pct": 120, "off_power_pct": 50, "cadence": 102, "cadence_rest": 85, "name": f"{reps}x 30/30s VO2 Microbursts"},
                    {"type": "SteadyState", "duration_sec": 300, "power_pct": 65, "cadence": 90, "name": "Aerobic Bridge"},
                    {"type": "Cooldown", "duration_sec": c_sec, "power_low_pct": 65, "power_high_pct": 40, "cadence": 82, "name": "Progressive Cooldown Ramp"}
                ]
            else:
                title = f"{duration}-Min VO2 Max Intervals"
                focus_area = "VO2 Max & High Aerobic"
                estimated_tss = int(duration * 0.90)
                main_sec = max(360, (duration * 60) - w_sec - c_sec)
                reps = max(2, main_sec // 360)
                ai_rationale = (
                    f"Adapted to your instruction ('{user_note}'): Prescribed {duration}-minute VO2 Max 3-minute intervals at 115% FTP ({round(ftp * 1.15)}W) "
                    f"to push maximal stroke volume and aerobic ceiling."
                )
                intervals = [
                    {"type": "Warmup", "duration_sec": w_sec, "power_low_pct": 45, "power_high_pct": 78, "cadence": 90, "name": "Gradual Wattage Ramp"},
                    {"type": "Repeats", "repeat": reps, "on_duration_sec": 180, "off_duration_sec": 180, "on_power_pct": 115, "off_power_pct": 50, "cadence": 98, "cadence_rest": 85, "name": f"{reps}x 3m VO2 Max Blocks (115% FTP)"},
                    {"type": "Cooldown", "duration_sec": c_sec, "power_low_pct": 65, "power_high_pct": 40, "cadence": 82, "name": "Progressive Cooldown Ramp"}
                ]
        elif any(k in note_clean for k in ["tempo", "zone 3", "z3", "muscular endurance", "cadence", "climbing", "climb"]):
            title = f"{duration}-Min Tempo Cadence Ladders"
            focus_area = "Tempo / Muscular Endurance"
            estimated_tss = int(duration * 0.70)
            val_sec = 180 if duration < 45 else 240
            work_sec = max(240, ((duration * 60) - w_sec - c_sec - val_sec) // 2)
            ai_rationale = (
                f"Adapted to your instruction ('{user_note}'): Built a {duration}-minute Zone 3 Tempo session (80–82% FTP, ~{round(ftp * 0.81)}W) "
                f"targeting muscular endurance and sustained torque."
            )
            intervals = [
                {"type": "Warmup", "duration_sec": w_sec, "power_low_pct": 45, "power_high_pct": 72, "cadence": 88, "name": "Gradual Wattage Ramp"},
                {"type": "SteadyState", "duration_sec": work_sec, "power_pct": 80, "cadence": 92, "name": "Tempo Block 1"},
                {"type": "SteadyState", "duration_sec": val_sec, "power_pct": 55, "cadence": 85, "name": "Recovery Valley"},
                {"type": "SteadyState", "duration_sec": work_sec, "power_pct": 82, "cadence": 94, "name": "Tempo Block 2"},
                {"type": "Cooldown", "duration_sec": c_sec, "power_low_pct": 65, "power_high_pct": 40, "cadence": 82, "name": "Progressive Cooldown Ramp"}
            ]
        elif any(k in note_clean for k in ["zone 2", "z2", "endurance", "base", "aerobic", "steady", "foundation", "fat burn"]):
            title = f"{duration}-Min Zone 2 Aerobic Foundation"
            focus_area = "Zone 2 Aerobic Base"
            estimated_tss = int(duration * 0.58)
            ai_rationale = (
                f"Adapted to your instruction ('{user_note}'): Prescribed a {duration}-minute steady Zone 2 aerobic base session at 68% FTP ({round(ftp * 0.68)}W) "
                f"with progressive warmup and cooldown ramps to build mitochondrial density and fat oxidation."
            )
            intervals = [
                {"type": "Warmup", "duration_sec": w_sec, "power_low_pct": 45, "power_high_pct": 68, "cadence": 88, "name": "Gradual Wattage Ramp"},
                {"type": "SteadyState", "duration_sec": max(300, (duration * 60) - w_sec - c_sec), "power_pct": 68, "cadence": 90, "name": "Zone 2 Endurance Base"},
                {"type": "Cooldown", "duration_sec": c_sec, "power_low_pct": 65, "power_high_pct": 40, "cadence": 82, "name": "Progressive Cooldown Ramp"}
            ]
        else:
            custom_matched = False

        if custom_matched:
            intervals = reconcile_workout_intervals(intervals, duration, ftp=ftp)
            workout_obj = {
                "id": "workout_primary",
                "option_type": "primary",
                "badge": "✨ Adapted to Your Note",
                "badge_color": "cyan",
                "title": title,
                "description": f"Adapted workout: {user_note}",
                "focus_area": focus_area,
                "duration_minutes": duration,
                "estimated_tss": estimated_tss,
                "ai_rationale": ai_rationale,
                "intervals": intervals
            }
            workout_obj["zwo_content"] = generate_zwo_xml(workout_obj, ftp)
            workout_obj["intervals_icu_text"] = generate_intervals_icu_text(workout_obj)
            return enrich_workout_strain(workout_obj, ftp)

    # 0D. TARGET PLAN ACTIVE ADAPTATION: T-0 (Event Day), T-1 (Primer), T-2 (Flush), T-3 (Taper Onset)
    is_periodized_target = bool(
        active_plan and (
            active_plan.get("is_periodized_goal") or
            active_plan.get("activate_taper") or
            any(k in str(active_plan.get("title", "")).lower() for k in ["gran fondo", "century race", "championship", "a-race", "state crit"])
        )
    )

    if active_plan and days_until is not None and days_until >= 0 and not (note_clean and not wants_rest_note):
        plan_title = active_plan.get("title", "Target Event")
        plan_dist = float(active_plan.get("distance_miles") or 50.0)
        plan_tss = int(active_plan.get("estimated_tss") or 160)
        plan_target_date = active_plan.get("target_date", "")

        if days_until == 0:
            # EVENT DAY TODAY!
            default_ev_dur = min(180, int(active_plan.get("estimated_duration_min") or 180))
            duration = int(duration) if (has_explicit_duration and duration and duration > 0) else default_ev_dur
            title = f"Target Event: {plan_title}"
            focus_area = f"{plan_dist:.1f} Miles • Event Day Execution"
            estimated_tss = max(15, round(plan_tss * (duration / max(1, default_ev_dur)))) if duration != default_ev_dur else plan_tss
            ai_rationale = (
                f"Today is your scheduled target event: '{plan_title}' ({plan_dist:.1f} mi, est. {estimated_tss} TSS). "
                f"Execution strategy: Maintain smooth aerobic economy in Zone 2 on flats (60–68% FTP) and cap climbs strictly below threshold (<85% FTP) to preserve muscle glycogen. "
                f"Fuel with 60–80g carbs/hr and maintain consistent electrolyte hydration."
            )
            w_sec = 360 if duration <= 40 else 600
            c_sec = 240 if duration <= 40 else 300
            main_sec = max(300, (duration * 60) - w_sec - c_sec)
            intervals = [
                {"type": "Warmup", "duration_sec": w_sec, "power_low_pct": 50, "power_high_pct": 65, "cadence": 88, "name": "Gradual Warmup"},
                {"type": "SteadyState", "duration_sec": main_sec, "power_pct": 68, "cadence": 90, "name": f"Event Pacing Simulation ({plan_dist:.1f} mi)"},
                {"type": "Cooldown", "duration_sec": c_sec, "power_low_pct": 60, "power_high_pct": 45, "cadence": 82, "name": "Cooldown Spin"}
            ]
            workout_obj = {
                "id": "workout_primary",
                "option_type": "event_day",
                "badge": "🏁 TARGET EVENT TODAY",
                "badge_color": "magenta",
                "title": title,
                "description": f"Target event execution for {plan_title}",
                "focus_area": focus_area,
                "duration_minutes": duration,
                "estimated_tss": estimated_tss,
                "ai_rationale": ai_rationale,
                "intervals": intervals
            }
            workout_obj["zwo_content"] = generate_zwo_xml(workout_obj, ftp)
            workout_obj["intervals_icu_text"] = generate_intervals_icu_text(workout_obj)
            return enrich_workout_strain(workout_obj, ftp)

        elif days_until == 1 and is_periodized_target:
            # T-1 PRIMER (Day Before Major Event with Active Taper)
            duration = int(duration) if (has_explicit_duration and duration and duration > 0) else 30
            title = "Pre-Event Neuromuscular Primer"
            focus_area = "Neural Activation & Glycogen Sparing"
            estimated_tss = max(12, round(22 * (duration / 30.0)))
            ai_rationale = (
                f"Target Event Horizon: Tomorrow is your scheduled '{plan_title}' ({plan_dist:.1f} mi, ~{plan_tss} TSS). "
                f"To guarantee green Whoop recovery and full glycogen stores tomorrow morning, today is dialed into a {duration}-minute primer. "
                f"Includes three 30-second cadence spin-ups (105% FTP, 102+ rpm) to open neuromuscular pathways and prime enzyme turnover without glycogen depletion."
            )
            intervals = [
                {"type": "Warmup", "duration_sec": 480, "power_low_pct": 50, "power_high_pct": 65, "cadence": 90, "name": "Easy Spin Up"},
                {
                    "type": "Repeats",
                    "repeat": 3,
                    "on_duration_sec": 30,
                    "off_duration_sec": 90,
                    "on_power_pct": 105,
                    "off_power_pct": 50,
                    "cadence": 102,
                    "cadence_rest": 85,
                    "name": "3x 30s Neuromuscular Openers"
                },
                {"type": "SteadyState", "duration_sec": 600, "power_pct": 60, "cadence": 90, "name": "Aerobic Flush"},
                {"type": "Cooldown", "duration_sec": 360, "power_low_pct": 55, "power_high_pct": 40, "cadence": 80, "name": "Smooth Spin Out"}
            ]
            workout_obj = {
                "id": "workout_primary",
                "option_type": "primer",
                "badge": "⚡ T-1 Event Primer",
                "badge_color": "cyan",
                "title": title,
                "description": f"Pre-event neuromuscular primer for tomorrow's {plan_title}",
                "focus_area": focus_area,
                "duration_minutes": duration,
                "estimated_tss": estimated_tss,
                "ai_rationale": ai_rationale,
                "intervals": intervals
            }
            workout_obj["zwo_content"] = generate_zwo_xml(workout_obj, ftp)
            workout_obj["intervals_icu_text"] = generate_intervals_icu_text(workout_obj)
            return enrich_workout_strain(workout_obj, ftp)

        elif days_until == 2 and is_periodized_target:
            # T-2 FLUSH (2 Days Before Event)
            duration = int(duration) if (has_explicit_duration and duration and duration > 0) else 35
            title = "Pre-Event Active Recovery Flush"
            focus_area = "Active Flush & Supercompensation"
            estimated_tss = max(10, round(20 * (duration / 35.0)))
            ai_rationale = (
                f"Target Event Horizon: 2 days until '{plan_title}' ({plan_dist:.1f} mi on {plan_target_date}). "
                f"Entering peak taper window. Prescribed gentle Zone 1 active recovery (52–58% FTP) to clear metabolic waste, "
                f"stimulate circulation, and allow deep cellular glycogen supercompensation. Emphasize hydration and 8+ hours of sleep tonight."
            )
            intervals = [
                {"type": "Warmup", "duration_sec": 300, "power_low_pct": 45, "power_high_pct": 55, "cadence": 85, "name": "Gentle Spin"},
                {"type": "SteadyState", "duration_sec": 1500, "power_pct": 54, "cadence": 88, "name": "Metabolic Flush"},
                {"type": "Cooldown", "duration_sec": 300, "power_low_pct": 50, "power_high_pct": 40, "cadence": 80, "name": "Easy Spin Out"}
            ]
            workout_obj = {
                "id": "workout_primary",
                "option_type": "recovery",
                "badge": "🌱 T-2 Taper Flush",
                "badge_color": "emerald",
                "title": title,
                "description": f"Taper active recovery flush 2 days before {plan_title}",
                "focus_area": focus_area,
                "duration_minutes": duration,
                "estimated_tss": estimated_tss,
                "ai_rationale": ai_rationale,
                "intervals": intervals
            }
            workout_obj["zwo_content"] = generate_zwo_xml(workout_obj, ftp)
            workout_obj["intervals_icu_text"] = generate_intervals_icu_text(workout_obj)
            return enrich_workout_strain(workout_obj, ftp)

        elif days_until == 3 and is_periodized_target:
            # T-3 TAPER ONSET (3 Days Before Event)
            duration = int(duration) if (has_explicit_duration and duration and duration > 0) else 45
            title = "Taper Onset: Controlled Tempo Touch"
            focus_area = "Taper Onset & Muscular Tension"
            estimated_tss = max(18, round(38 * (duration / 45.0)))
            ai_rationale = (
                f"Target Event Horizon: 3 days until '{plan_title}' ({plan_dist:.1f} mi). "
                f"Beginning pre-event taper. Training duration is scaled to {duration} minutes with 2x 6-minute controlled Zone 3 tempo blocks (80% FTP) "
                f"to maintain neuromuscular tension and blood plasma volume without digging into recovery reserves."
            )
            intervals = [
                {"type": "Warmup", "duration_sec": 480, "power_low_pct": 50, "power_high_pct": 72, "cadence": 90, "name": "Warmup"},
                {"type": "SteadyState", "duration_sec": 360, "power_pct": 80, "cadence": 92, "name": "Tempo Block 1"},
                {"type": "SteadyState", "duration_sec": 240, "power_pct": 55, "cadence": 85, "name": "Recovery Valley"},
                {"type": "SteadyState", "duration_sec": 360, "power_pct": 80, "cadence": 92, "name": "Tempo Block 2"},
                {"type": "SteadyState", "duration_sec": 720, "power_pct": 65, "cadence": 90, "name": "Aerobic Bridge"},
                {"type": "Cooldown", "duration_sec": 540, "power_low_pct": 60, "power_high_pct": 45, "cadence": 85, "name": "Smooth Spin Out"}
            ]
            workout_obj = {
                "id": "workout_primary",
                "option_type": "taper_onset",
                "badge": "🎯 T-3 Taper Onset",
                "badge_color": "cyan",
                "title": title,
                "description": f"Pre-event taper onset 3 days before {plan_title}",
                "focus_area": focus_area,
                "duration_minutes": duration,
                "estimated_tss": estimated_tss,
                "ai_rationale": ai_rationale,
                "intervals": intervals
            }
            workout_obj["zwo_content"] = generate_zwo_xml(workout_obj, ftp)
            workout_obj["intervals_icu_text"] = generate_intervals_icu_text(workout_obj)
            return enrich_workout_strain(workout_obj, ftp)

    # 0E. FORECAST CONTINUITY INTEGRATION
    # Check if there is an active 3-day forward forecast stored for this date
    cur_date_iso = (target_date or get_athlete_date()).isoformat()
    uid = get_current_user_id()
    from app.services.forecast_service import (
        get_forecast_for_date,
        is_forecast_valid_for_recovery,
        did_miss_prior_scheduled_workout,
    )
    forecast = get_forecast_for_date(cur_date_iso, user_id=uid)
    forecast_divergence_note = ""
    recovery_adapted_forecast = None
    recovery_adapted_msg = ""

    if forecast and not (note_clean and not wants_rest_note):
        f_title = forecast.get("title") or "Endurance Session"
        orig_f_dur = int(forecast.get("duration_min") if forecast.get("duration_min") is not None else duration)
        f_focus = forecast.get("focus_area") or forecast.get("focus") or "Structured Training"
        f_tss = int(forecast.get("estimated_tss") or int(orig_f_dur * 0.75))
        f_intervals = list(forecast.get("intervals") or [])
        f_rationale = forecast.get("ai_rationale") or forecast.get("description") or ""
        f_title_lower = f_title.lower()
        f_focus_lower = str(f_focus).lower()
        is_forecast_rest = bool(orig_f_dur == 0 or forecast.get("is_directive_rest") or forecast.get("is_default_rest"))
        is_forecast_rest_or_easy = bool(
            is_forecast_rest
            or "or rest" in f_title_lower
            or "rest day" in f_title_lower
            or "rest & recovery" in f_focus_lower
            or "recovery or rest" in f_focus_lower
        )

        is_valid, validation_msg = is_forecast_valid_for_recovery(forecast, recovery_score)

        # Guard 1: Clear stale Travel & Recovery rest forecasts once travel mode is no longer active
        if is_forecast_rest_or_easy and ("travel" in f_title_lower) and not is_travel_recovery:
            is_valid = False
            forecast_divergence_note = (
                f"⚡ Forecast Adapted: Travel & Recovery Week is no longer active, so today pivots from stale "
                f"'{f_title}' into an active training session aligned with your {recovery_score}% Whoop recovery. "
            )
        # Guard 2A: Clear stale directive-rest forecasts if the athlete already satisfied their weekly rest directive earlier this week
        elif is_valid and forecast.get("is_directive_rest") and not is_dir_rest and not has_explicit_override and recovery_score >= 34:
            is_valid = False
            forecast_divergence_note = (
                f"⚡ Forecast Adapted: Your weekly rest-day directive was already satisfied earlier this week, "
                f"so today pivots from forecasted '{f_title}' into an active training session aligned with your {recovery_score}% Whoop recovery. "
            )
        # Guard 2B: Do not force a forecasted rest/recovery day if yesterday's scheduled workout was missed
        elif is_valid and is_forecast_rest_or_easy and not has_explicit_override and recovery_score >= 34:
            missed_yesterday, missed_reason = did_miss_prior_scheduled_workout(
                cur_eval_date,
                yesterday_tss=yesterday_tss,
                yesterday_strain=yesterday_strain,
                user_id=uid,
            )
            if missed_yesterday:
                is_valid = False
                forecast_divergence_note = (
                    f"⚡ Forecast Adapted: {missed_reason} (0 TSS logged yesterday), so today pivots from forecasted "
                    f"'{f_title}' into an active training session aligned with your {recovery_score}% Whoop recovery. "
                )

        if is_valid:
            # The forecast assumptions hold true! Select the promised workout archetype and structure.
            f_rationale_clean = _clean_forecast_body_rationale(f_rationale)
            # Check if forecast prescribed rest or active recovery
            if is_forecast_rest and not has_explicit_override:
                rest_body = f_rationale_clean or f"Scheduled rest day ({f_title}) to prioritize cellular recovery."
                workout_obj = {
                    "id": "workout_primary",
                    "option_type": "rest",
                    "badge": "⭐ Coach's Choice • Forecast Confirmed",
                    "badge_color": "emerald",
                    "title": f_title,
                    "description": f"Forecast Confirmed for Whoop Recovery {recovery_score}%",
                    "focus_area": f_focus,
                    "duration_minutes": 0,
                    "estimated_tss": 0,
                    "ai_rationale": (
                        f"Forecast Confirmed: Projected recovery was ~{forecast.get('projected_recovery', recovery_score)}%, "
                        f"and actual Whoop recovery is {recovery_score}% ({validation_msg}). "
                        f"Per your confirmed forecast: {rest_body}"
                    ),
                    "intervals": []
                }
                workout_obj["zwo_content"] = generate_zwo_xml(workout_obj, ftp)
                workout_obj["intervals_icu_text"] = generate_intervals_icu_text(workout_obj)
                return enrich_workout_strain(workout_obj, ftp)

            if is_forecast_rest and has_explicit_override:
                recovery_adapted_forecast = forecast
                recovery_adapted_msg = f"Explicit {duration}-min ride override on forecasted rest day"
                forecast_divergence_note = (
                    f"⚡ Rest Forecast Overridden: Selected a {duration}-minute training session in place of forecasted '{f_title}'. "
                )

            if not is_forecast_rest and f_intervals:
                f_dur = int(duration) if (has_explicit_duration and duration and duration > 0) else orig_f_dur
                proj_rec = forecast.get("projected_recovery", recovery_score)
                p_zone = forecast.get("projected_zone", "green")
                badge_color = "emerald" if p_zone == "green" else ("amber" if p_zone == "yellow" else "rose")

                repaired_focus = _infer_focus_from_workout(
                    f_title,
                    f_intervals,
                    f_focus,
                    duration_min=orig_f_dur,
                    ftp=ftp,
                    archetype_id=forecast.get("archetype_id"),
                )
                was_corrupted = (repaired_focus != f_focus) or _is_rationale_contradictory_to_active_workout(
                    f_rationale_clean, f_title, repaired_focus, f_intervals
                )
                f_focus = repaired_focus
                if was_corrupted:
                    effective_rationale = _synthesize_active_forecast_rationale(
                        f_title,
                        f_focus,
                        orig_f_dur,
                        f_tss,
                        recovery_score,
                        f_intervals,
                        ftp=ftp,
                        archetype_id=forecast.get("archetype_id"),
                    )
                    # Self-heal corrupted forecast entry in storage so stale rest-day text never resurfaces
                    try:
                        from app.database import get_setting, set_setting
                        plan_map = get_setting("coach_forecast_plan", {}, user_id=uid)
                        if isinstance(plan_map, dict) and cur_date_iso in plan_map:
                            healed = dict(plan_map[cur_date_iso])
                            healed["focus_area"] = f_focus
                            healed["focus"] = f_focus
                            healed["ai_rationale"] = effective_rationale
                            healed["description"] = effective_rationale
                            plan_map[cur_date_iso] = healed
                            set_setting("coach_forecast_plan", plan_map, user_id=uid)
                    except Exception:
                        pass
                else:
                    effective_rationale = f_rationale_clean

                continuity_desc = (
                    f"Forecast Confirmed: Projected recovery was ~{proj_rec}%, and actual Whoop recovery is {recovery_score}% ({validation_msg}). "
                    f"Executing the planned session from your forward forecast: {effective_rationale}"
                )

                workout_obj = {
                    "id": "workout_primary",
                    "option_type": "primary",
                    "badge": "⭐ Coach's Choice • Forecast Confirmed",
                    "badge_color": badge_color,
                    "title": f_title,
                    "description": f"Forecast Confirmed for Whoop Recovery {recovery_score}%",
                    "focus_area": f_focus,
                    "duration_minutes": orig_f_dur,
                    "estimated_tss": f_tss,
                    "ai_rationale": continuity_desc,
                    "intervals": f_intervals
                }
                if f_dur != orig_f_dur:
                    from app.services.workout_catalog import rebuild_workout_for_duration
                    workout_obj = rebuild_workout_for_duration(workout_obj, f_dur, ftp=ftp)
                else:
                    workout_obj["zwo_content"] = generate_zwo_xml(workout_obj, ftp)
                    workout_obj["intervals_icu_text"] = generate_intervals_icu_text(workout_obj)
                return enrich_workout_strain(workout_obj, ftp)
        else:
            # Assumptions diverged (e.g. forecast anticipated Green 75% but athlete woke up Red 28%,
            # or yesterday's expected workout was missed)
            if not forecast_divergence_note:
                recovery_adapted_forecast = forecast
                recovery_adapted_msg = validation_msg
                forecast_divergence_note = (
                    f"⚡ Forecast Adapted: Morning Whoop recovery ({recovery_score}%) diverged from projected "
                    f"{forecast.get('projected_recovery')}% ({validation_msg}). "
                    f"Pivoting today's session from forecasted '{forecast.get('title')}' to align with your actual physiological readiness. "
                )
            if duration is None or duration <= 0:
                pref_d = day_cfg.get("preferred_duration_min", 45)
                duration = pref_d if pref_d > 0 else 45

    # 1. Whoop Red Zone (< 34%)
    if recovery_score < 34:
        title = "Zone 1 Active Flush & Restoration"
        focus_area = "Active Recovery"
        strain_ctx = f", weighted strain {recent_weighted_strain:.1f}" if recent_weighted_strain > 0 else ""
        ai_rationale = (
            f"Your Whoop recovery is in the red ({recovery_score}%) with {sleep_score}% sleep performance{strain_ctx}. "
            f"Combined with {recent_volume_hours:.1f} hours logged on Strava, accumulated autonomic and systemic fatigue suggests active recovery over high power. "
            f"Power is strictly capped in Zone 1 (<55% FTP) to clear metabolic waste without cardiovascular strain."
        )
        intervals = [
            {"type": "Warmup", "duration_sec": 300, "power_low_pct": 40, "power_high_pct": 50, "cadence": 85, "name": "Gentle Spin"},
            {"type": "SteadyState", "duration_sec": (duration - 10) * 60, "power_pct": 52, "cadence": 90, "name": "Zone 1 Flush"},
            {"type": "Cooldown", "duration_sec": 300, "power_low_pct": 50, "power_high_pct": 38, "cadence": 80, "name": "Easy Spin Out"}
        ]
        estimated_tss = int(duration * 0.35)

    # 2. Whoop Yellow Zone (34% - 66%)
    elif recovery_score <= 66:
        effective_strain = recent_weighted_strain if recent_weighted_strain > 0 else trailing_7d_strain_avg
        effective_tss = acute_weighted_tss if acute_weighted_tss > 0 else total_tss

        # Recency-weighted fatigue triggers:
        # A) Recent Fatigue Surge (e.g. yesterday 200 TSS or >= 14.2 strain)
        is_recent_fatigue_surge = (
            yesterday_tss >= 80 or
            yesterday_strain >= 14.2 or
            (acute_weighted_tss >= 340 and yesterday_tss >= 50) or
            (effective_strain >= 12.0 and yesterday_strain >= 13.0) or
            load_profile == "Recent Surge (Yesterday Heavy)"
        )

        # B) Front-Loaded Supercompensated (e.g. 200 TSS was 7 days ago, yesterday was 0-30 TSS / rest)
        is_front_loaded_fresh = (
            yesterday_tss < 35 and
            yesterday_strain < 8.5 and
            (total_tss >= 160 or recent_volume_hours >= 4.0) and
            (load_profile == "Front-Loaded (Supercompensated/Fresh)" or (total_tss > 0 and acute_weighted_tss <= total_tss * 0.90))
        )

        # C) Cumulative Volume Load
        is_high_strain_load = (
            is_recent_fatigue_surge or
            (not is_front_loaded_fresh and (
                recent_volume_hours > 7.0 or
                effective_tss >= 350 or
                effective_strain >= 11.5 or
                trailing_7d_high_strain_count >= 3 or
                (recent_volume_hours >= 5.5 and effective_strain >= 10.0)
            ))
        )

        if is_recent_fatigue_surge:
            title = "Zone 2 Steady Aerobic Maintenance"
            focus_area = "Aerobic Base / Active Recovery"
            ai_rationale = (
                f"Whoop recovery is moderate at {recovery_score}%. While your 7-day load totals {recent_volume_hours:.1f} hrs ({total_tss} TSS), "
                f"your fatigue is acutely concentrated in the last 24 hours (yesterday logged {yesterday_tss} TSS and {yesterday_strain:.1f} Whoop strain, "
                f"producing an acute weighted load of {effective_tss} TSS). Because acute muscular damage and glycogen depletion take 3–5 days to clear, "
                f"a simple weekly average would miss this recency spike. Today's goal is steady Zone 2 endurance (65% FTP)—building mitochondrial "
                f"density and clearing metabolic fatigue without sympathetic burnout."
            )
            intervals = [
                {"type": "Warmup", "duration_sec": 480, "power_low_pct": 50, "power_high_pct": 65, "cadence": 88, "name": "Gradual Warmup"},
                {"type": "SteadyState", "duration_sec": (duration - 13) * 60, "power_pct": 65, "cadence": 90, "name": "Z2 Endurance Base"},
                {"type": "Cooldown", "duration_sec": 300, "power_low_pct": 65, "power_high_pct": 45, "cadence": 85, "name": "Cooldown"}
            ]
            estimated_tss = int(duration * 0.55)

        elif is_front_loaded_fresh:
            uid = get_current_user_id()
            plan_note = f"T-{days_until} Event Prep" if (active_plan and days_until is not None) else None
            selected = select_diverse_archetype("tempo", duration, ftp=ftp, plan_ctx=plan_note, user_id=uid)
            title = selected["title"]
            focus_area = selected["focus_area"]
            ai_rationale = (
                f"Whoop recovery is stable at {recovery_score}%. While your 7-day volume totals {recent_volume_hours:.1f} hrs ({total_tss} TSS), "
                f"your heavy training was front-loaded earlier in the cycle. With yesterday being an easy recovery day ({yesterday_strain:.1f} strain, {yesterday_tss} TSS), "
                f"acute residual fatigue has decayed (acute weighted load: {effective_tss} TSS). Your body has supercompensated, "
                f"giving you the physiological green light for {title}: {selected['ai_rationale']}"
            )
            intervals = selected["intervals"]
            estimated_tss = selected["estimated_tss"]

        elif is_high_strain_load:
            title = "Zone 2 Steady Aerobic Maintenance"
            focus_area = "Aerobic Base"
            load_context = []
            if recent_volume_hours > 0:
                load_context.append(f"{recent_volume_hours:.1f} hrs on Strava")
            if effective_strain > 0:
                peak_str = f" with {trailing_7d_high_strain_count} peak days ≥14.0" if trailing_7d_high_strain_count > 0 else ""
                load_context.append(f"recency-weighted Whoop strain of {effective_strain:.1f}{peak_str}")
            load_str = " and a ".join(load_context) if load_context else "accumulated volume"
            ai_rationale = (
                f"Whoop recovery is moderate at {recovery_score}%. Factoring in {load_str}, "
                f"your physiology reflects accumulated systemic and mechanical load. "
                f"Today's goal is steady Zone 2 endurance (65% FTP)—building mitochondrial density and capillary beds without autonomic overreach."
            )
            intervals = [
                {"type": "Warmup", "duration_sec": 480, "power_low_pct": 50, "power_high_pct": 65, "cadence": 88, "name": "Gradual Warmup"},
                {"type": "SteadyState", "duration_sec": (duration - 13) * 60, "power_pct": 66, "cadence": 90, "name": "Z2 Endurance Base"},
                {"type": "Cooldown", "duration_sec": 300, "power_low_pct": 65, "power_high_pct": 45, "cadence": 85, "name": "Cooldown"}
            ]
            estimated_tss = int(duration * 0.55)

        else:
            uid = get_current_user_id()
            plan_note = f"T-{days_until} Event Prep" if (active_plan and days_until is not None) else None
            selected = select_diverse_archetype("tempo", duration, ftp=ftp, plan_ctx=plan_ctx if 'plan_ctx' in locals() else plan_note, user_id=uid)
            title = selected["title"]
            focus_area = selected["focus_area"]
            strain_desc = f", weighted strain {effective_strain:.1f}" if effective_strain > 0 else ""
            ai_rationale = (
                f"Whoop recovery is stable ({recovery_score}%) with moderate training fatigue ({recent_volume_hours:.1f} hrs{strain_desc}). "
                f"Prescribed {title}: {selected['ai_rationale']}"
            )
            intervals = selected["intervals"]
            estimated_tss = selected["estimated_tss"]

    # 3. Whoop Green Zone (> 66%) - Primed for adaptation!
    else:
        # Even with Green recovery, check if yesterday was a heavy training spike or high glycolytic drain
        is_yesterday_surge = yesterday_tss >= 90 or yesterday_strain >= 15.0 or load_profile == "Recent Surge (Yesterday Heavy)" or has_glycolytic_surge
        chronic_heavy_strain = (trailing_7d_strain_avg >= 14.0 or trailing_7d_high_strain_count >= 4 or recent_weighted_strain >= 14.0)

        # Standard warmup & cooldown progressive wattage ramps
        warmup_sec = 360 if duration <= 40 else 420
        cooldown_sec = 240 if duration <= 40 else 300

        if is_yesterday_surge or chronic_heavy_strain or recent_high_intensity:
            uid = get_current_user_id()
            plan_note = f"T-{days_until} Event Prep" if (active_plan and days_until is not None) else None
            selected = select_diverse_archetype("sweet_spot", duration, ftp=ftp, plan_ctx=plan_note, user_id=uid)
            title = selected["title"]
            focus_area = selected["focus_area"]
            if is_yesterday_surge:
                glycolytic_note = f" Additionally, your anaerobic battery incurred heavy glycolytic strain ({acute_high_xss:.1f} High XSS) in the last 48 hours." if has_glycolytic_surge else ""
                ai_rationale = (
                    f"Strong morning recovery ({recovery_score}%, HRV {hrv_rmssd:.0f} ms), but yesterday was an intense session ({yesterday_tss} TSS, {yesterday_strain:.1f} Whoop strain).{glycolytic_note} "
                    f"Because acute peripheral fatigue takes time to clear, today is dialed into {title}. {selected['ai_rationale']}"
                )
            elif chronic_heavy_strain:
                ai_rationale = (
                    f"Strong morning recovery ({recovery_score}%, HRV {hrv_rmssd:.0f} ms), but your recency-weighted Whoop strain is elevated at {recent_weighted_strain:.1f} ({trailing_7d_high_strain_count} peak days ≥14.0). "
                    f"To balance high acute readiness against chronic systemic strain, today features {title} for maximum aerobic density without sympathetic burnout. {selected['ai_rationale']}"
                )
            else:
                strain_note = f" (weighted strain: {recent_weighted_strain:.1f})" if recent_weighted_strain > 0 else ""
                ai_rationale = (
                    f"You're in the green at {recovery_score}% recovery with strong HRV ({hrv_rmssd:.0f} ms){strain_note}. "
                    f"Today's session ({title}) provides the optimal metabolic stimulus with manageable autonomic fatigue. {selected['ai_rationale']}"
                )
            intervals = selected["intervals"]
            estimated_tss = selected["estimated_tss"]
        else:
            uid = get_current_user_id()
            plan_note = f"T-{days_until} Event Prep" if (active_plan and days_until is not None) else None
            goal_focus = _get_goal_aligned_training_focus(uid)
            target_zone = goal_focus["zone"] if goal_focus else "vo2_max"
            selected = select_diverse_archetype(target_zone, duration, ftp=ftp, plan_ctx=plan_note, user_id=uid)
            title = selected["title"]
            focus_area = selected["focus_area"]
            strain_note = f" with well-managed acute load ({recent_weighted_strain:.1f} weighted strain)" if recent_weighted_strain > 0 else ""
            if goal_focus:
                ai_rationale = (
                    f"Exceptional Whoop readiness today ({recovery_score}% Recovery, {sleep_score}% Sleep){strain_note}. "
                    f"Based on your 1-Hz power history, your largest gap to goal is {goal_focus['limiter_name']} "
                    f"({goal_focus['limiter_cur_w']}W → {goal_focus['limiter_target_w']}W, -{goal_focus['limiter_gap_w']}W). "
                    f"Today's session ({title}) directly targets {selected['focus_area']}: {selected['ai_rationale']}"
                )
            else:
                ai_rationale = (
                    f"Exceptional Whoop readiness today ({recovery_score}% Recovery, {sleep_score}% Sleep){strain_note}. "
                    f"Low acute fatigue makes this the ideal window for high-intensity work. "
                    f"Today's session ({title}) targets {selected['focus_area']}: {selected['ai_rationale']}"
                )
            intervals = selected["intervals"]
            estimated_tss = selected["estimated_tss"]

    badge_text = "⭐ Coach's Choice"
    badge_color = "cyan"
    if forecast_divergence_note:
        badge_text = "🔄 Adapted from Forecast"
        badge_color = "amber"
        ai_rationale = forecast_divergence_note + ai_rationale

    if active_plan and days_until is not None and days_until >= 4:
        badge_text = f"🎯 T-{days_until} Prep • Coach's Choice"
        ai_rationale = f"Target Event Horizon: '{active_plan.get('title')}' ({float(active_plan.get('distance_miles') or 50):.1f} mi) in {days_until} days. {ai_rationale}"
    else:
        try:
            from app.services.power_profile_service import get_active_spiderweb_goal
            spiderweb_goal = get_active_spiderweb_goal(user_id=uid)
            if spiderweb_goal and recovery_score >= 67 and not (user_note and user_note.strip()):
                goal_title = spiderweb_goal.get("target_title", "Spiderweb Target")
                focus_sys = spiderweb_goal.get("focus_energy_system", "Target Energy System")
                badge_text = f"🎯 {spiderweb_goal.get('target_badge', 'Spiderweb Goal')}"
                if "Based on your 1-Hz power history" not in ai_rationale:
                    ai_rationale = f"Aligned with your active spiderweb goal ({goal_title}): Today's high-readiness session ({title}) delivers key adaptations for {focus_sys}. {ai_rationale}"
        except Exception:
            pass

    if user_note and user_note.strip():
        badge_text = "✨ Adapted to Your Note"
        ai_rationale = f"Adapted to your instruction ('{user_note.strip()}'): {ai_rationale}"

    workout_obj = {
        "id": "workout_primary",
        "option_type": "primary",
        "badge": badge_text,
        "badge_color": badge_color,
        "title": title,
        "description": f"Adaptive AI Workout for Whoop Recovery {recovery_score}%",
        "focus_area": focus_area,
        "duration_minutes": duration,
        "estimated_tss": estimated_tss,
        "ai_rationale": ai_rationale,
        "intervals": intervals
    }
    if recovery_adapted_forecast:
        workout_obj["forecast_adapted_from"] = recovery_adapted_forecast
        workout_obj["forecast_divergence_reason"] = recovery_adapted_msg
    workout_obj["zwo_content"] = generate_zwo_xml(workout_obj, ftp)
    workout_obj["intervals_icu_text"] = generate_intervals_icu_text(workout_obj)
    return enrich_workout_strain(workout_obj, ftp)

def build_alternative_endurance_workout(
    recovery_score: int,
    duration_min: int = 60,
    ftp: int = 250,
    user_id: Optional[str] = None
) -> Dict[str, Any]:
    """Generates an aerobic base / lower-strain alternative using the dynamic archetype catalog."""
    uid = user_id or get_current_user_id()
    dur = duration_min
    selected = select_diverse_archetype("endurance_base", dur, ftp=ftp, user_id=uid)
    workout = {
        "id": "workout_alt_base",
        "option_type": "endurance",
        "badge": "🚴 Low-Strain Base",
        "badge_color": "emerald",
        "title": selected["title"],
        "description": "Aerobic base alternative session",
        "focus_area": selected["focus_area"],
        "duration_minutes": dur,
        "estimated_tss": selected["estimated_tss"],
        "ai_rationale": (
            f"Alternative Option: If you want a lower cardiac cost today, this {selected['title']} "
            f"builds capillary density and fat oxidation without digging into your recovery reserves."
        ),
        "intervals": selected["intervals"]
    }
    workout["zwo_content"] = generate_zwo_xml(workout, ftp)
    workout["intervals_icu_text"] = generate_intervals_icu_text(workout)
    return enrich_workout_strain(workout, ftp)

def build_alternative_express_workout(
    recovery_score: int,
    duration_min: int = 35,
    ftp: int = 250,
    user_id: Optional[str] = None
) -> Dict[str, Any]:
    """Generates a time-crunched high-efficiency session using the dynamic archetype catalog."""
    uid = user_id or get_current_user_id()
    dur = duration_min or 35
    selected = select_diverse_archetype("express", dur, ftp=ftp, user_id=uid)
    workout = {
        "id": "workout_alt_express",
        "option_type": "express",
        "badge": f"⏱️ Time-Crunched ({dur}m)",
        "badge_color": "amber",
        "title": selected["title"],
        "description": "Time-crunched alternative session",
        "focus_area": selected["focus_area"],
        "duration_minutes": dur,
        "estimated_tss": selected["estimated_tss"],
        "ai_rationale": f"Alternative Option: Short on time? {selected['ai_rationale']}",
        "intervals": selected["intervals"]
    }
    workout["zwo_content"] = generate_zwo_xml(workout, ftp)
    workout["intervals_icu_text"] = generate_intervals_icu_text(workout)
    return enrich_workout_strain(workout, ftp)

def _build_original_forecast_alternative(
    forecast: Dict[str, Any],
    recovery_score: int,
    divergence_reason: str,
    ftp: int = 250,
    user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Build an alternative workout option representing the original pre-adaptation forecast."""
    f_title = forecast.get("title") or "Original Forecasted Session"
    orig_f_dur = int(forecast.get("duration_min") or 0)
    f_focus = forecast.get("focus_area") or forecast.get("focus") or "Structured Training"
    f_tss = int(forecast.get("estimated_tss") or (int(orig_f_dur * 0.75) if orig_f_dur > 0 else 0))
    f_intervals = [dict(iv) for iv in (forecast.get("intervals") or [])]
    f_rationale = _clean_forecast_body_rationale(forecast.get("ai_rationale") or forecast.get("description") or "")
    proj_rec = forecast.get("projected_recovery", "--")
    is_forecast_rest = bool(
        orig_f_dur == 0
        or forecast.get("is_directive_rest")
        or forecast.get("is_default_rest")
    )

    if is_forecast_rest:
        alt = {
            "id": "workout_alt_forecast",
            "option_type": "rest",
            "badge": "📅 Original Forecast (Rest)",
            "badge_color": "cyan",
            "title": f_title,
            "description": f"Original pre-adaptation forecast (projected {proj_rec}% recovery)",
            "focus_area": f_focus,
            "duration_minutes": 0,
            "estimated_tss": 0,
            "ai_rationale": (
                f"Original Forecasted Session (before recovery adaptation): Projected recovery was ~{proj_rec}%, "
                f"while actual Whoop recovery is {recovery_score}% ({divergence_reason}). {f_rationale}"
            ).strip(),
            "intervals": [],
            "is_original_forecast": True,
        }
    else:
        if not f_intervals and orig_f_dur > 0:
            uid = user_id or get_current_user_id()
            fallback_arch = select_diverse_archetype("endurance_base", orig_f_dur, ftp=ftp, user_id=uid)
            f_intervals = fallback_arch["intervals"]
            if not forecast.get("estimated_tss"):
                f_tss = fallback_arch["estimated_tss"]

        alt = {
            "id": "workout_alt_forecast",
            "option_type": "forecast_original",
            "badge": f"📅 Original Forecast ({orig_f_dur}m)",
            "badge_color": "cyan",
            "title": f_title,
            "description": f"Original pre-adaptation forecast (projected {proj_rec}% recovery)",
            "focus_area": f_focus,
            "duration_minutes": orig_f_dur,
            "estimated_tss": f_tss,
            "ai_rationale": (
                f"Original Forecasted Session (before recovery adaptation): Projected recovery was ~{proj_rec}%, "
                f"while actual Whoop recovery is {recovery_score}% ({divergence_reason}). {f_rationale}"
            ).strip(),
            "intervals": f_intervals,
            "is_original_forecast": True,
        }

    alt["zwo_content"] = generate_zwo_xml(alt, ftp)
    alt["intervals_icu_text"] = generate_intervals_icu_text(alt)
    return enrich_workout_strain(alt, ftp)


def build_workout_bundle(
    recovery_score: int,
    hrv_rmssd: float,
    sleep_score: int,
    recent_volume_hours: float,
    recent_high_intensity: bool,
    target_duration_min: int = 60,
    ftp: int = 250,
    user_note: str = "",
    program_phase: str = "Build Phase",
    today_strain: float = 0.0,
    today_activities: Optional[List[Dict[str, Any]]] = None,
    trailing_7d_strain_avg: float = 0.0,
    trailing_7d_high_strain_count: int = 0,
    recent_weighted_strain: float = 0.0,
    yesterday_strain: float = 0.0,
    total_tss: int = 0,
    acute_weighted_tss: int = 0,
    yesterday_tss: int = 0,
    load_profile: str = "Evenly Distributed",
    strain_profile: str = "Evenly Distributed",
    target_date: Optional[datetime.date] = None,
    has_explicit_duration: bool = False
) -> Dict[str, Any]:
    """Generates the primary prescribed workout and tailored alternatives."""
    from app.database import get_setting, get_current_user_id
    cur_eval_date = target_date or get_athlete_date()
    is_eval_today = (cur_eval_date == get_athlete_date())
    today_acts = today_activities or []
    today_moving_min = sum(a.get("moving_time_sec") or 0 for a in today_acts) // 60
    has_active_day_strain = (today_strain >= 4.0) or (today_acts and today_strain >= 2.0)
    has_substantial_ride = (today_moving_min >= 20 and has_active_day_strain) or (today_moving_min >= 45 and today_strain >= 1.5)
    high_strain_reached = today_strain >= 13.5 or (today_strain >= 11.5 and recovery_score <= 55)
    has_explicit_ride_override = bool(
        (user_note and user_note.strip()) or
        (has_explicit_duration and target_duration_min is not None and target_duration_min > 0)
    )

    primary = build_adaptive_workout_local(
        recovery_score=recovery_score,
        hrv_rmssd=hrv_rmssd,
        sleep_score=sleep_score,
        recent_volume_hours=recent_volume_hours,
        recent_high_intensity=recent_high_intensity,
        target_duration_min=target_duration_min,
        ftp=ftp,
        user_note=user_note,
        program_phase=program_phase,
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
        target_date=target_date,
        has_explicit_duration=has_explicit_duration
    )

    adapted_forecast = primary.pop("forecast_adapted_from", None)
    adapted_reason = primary.pop("forecast_divergence_reason", "")
    alt_forecast: Optional[Dict[str, Any]] = None
    if isinstance(adapted_forecast, dict):
        candidate_alt = _build_original_forecast_alternative(
            adapted_forecast,
            recovery_score=recovery_score,
            divergence_reason=adapted_reason,
            ftp=ftp,
            user_id=get_current_user_id(),
        )
        if not (
            candidate_alt.get("title") == primary.get("title")
            and candidate_alt.get("duration_minutes") == primary.get("duration_minutes")
        ):
            alt_forecast = candidate_alt

    if primary.get("is_travel_recovery") or (primary.get("option_type") == "rest" and bool(get_setting("travel_recovery_week_active", False, user_id=get_current_user_id()))):
        alt_cross = {
            "id": "workout_alt_crosstrain",
            "option_type": "cross_training",
            "badge": "🧘 Light Cross-Training (30m)",
            "badge_color": "emerald",
            "title": "30-Min Light Cross-Training & Mobility",
            "description": "Gentle core, hip openers, bodyweight mobility, or light walk/cross-training while traveling.",
            "focus_area": "Cross-Training",
            "duration_minutes": 30,
            "estimated_tss": 15,
            "ai_rationale": "Light cross-training session focusing on joint mobility, thoracic extension, and gentle movement to counteract travel stiffness without creating neuromuscular fatigue.",
            "intervals": [
                {"type": "Warmup", "duration_sec": 300, "power_low_pct": 35, "power_high_pct": 45, "cadence": 80, "name": "Dynamic Joint Mobility & Breathing"},
                {"type": "SteadyState", "duration_sec": 1200, "power_pct": 45, "cadence": 85, "name": "Gentle Aerobic Flow / Core Stability"},
                {"type": "Cooldown", "duration_sec": 300, "power_low_pct": 40, "power_high_pct": 35, "cadence": 80, "name": "Full Body Lengthening & Relaxation"}
            ]
        }
        alt_cross["zwo_content"] = generate_zwo_xml(alt_cross, ftp)
        alt_cross["intervals_icu_text"] = generate_intervals_icu_text(alt_cross)
        alt_cross = enrich_workout_strain(alt_cross, ftp)

        alt_flush = {
            "id": "workout_alt_flush",
            "option_type": "flush",
            "badge": "🌱 Gentle Leg Flush (20m)",
            "badge_color": "emerald",
            "title": "20-Min Active Recovery Flush",
            "description": "Very light recovery spin or walk to keep muscles loose",
            "focus_area": "Active Flush",
            "duration_minutes": 20,
            "estimated_tss": 10,
            "ai_rationale": "Light 20-minute gentle flush (<50% FTP) to stimulate circulation and lymphatic clearance without placing metabolic strain on muscles.",
            "intervals": [
                {"type": "Warmup", "duration_sec": 300, "power_low_pct": 40, "power_high_pct": 50, "cadence": 85, "name": "Gentle Spin"},
                {"type": "SteadyState", "duration_sec": 600, "power_pct": 50, "cadence": 88, "name": "Easy Flush"},
                {"type": "Cooldown", "duration_sec": 300, "power_low_pct": 48, "power_high_pct": 38, "cadence": 80, "name": "Spin Out"}
            ]
        }
        alt_flush["zwo_content"] = generate_zwo_xml(alt_flush, ftp)
        alt_flush["intervals_icu_text"] = generate_intervals_icu_text(alt_flush)
        alt_flush = enrich_workout_strain(alt_flush, ftp)

        return {
            "primary": primary,
            "alternatives": [alt_cross, alt_flush],
            "all_options": [primary, alt_cross, alt_flush]
        }

    if primary.get("option_type") == "rest" or primary.get("duration_minutes") == 0:
        alt_flush = {
            "id": "workout_alt_flush",
            "option_type": "flush",
            "badge": "🌱 Gentle Leg Flush (20m)",
            "badge_color": "emerald",
            "title": "20-Min Active Recovery Flush",
            "description": "Very light recovery spin to keep muscles loose",
            "focus_area": "Active Flush",
            "duration_minutes": 20,
            "estimated_tss": 10,
            "ai_rationale": "Light 20-minute spin (50% FTP) to stimulate circulation and lymphatic clearance without placing metabolic strain on muscles.",
            "intervals": [
                {"type": "Warmup", "duration_sec": 300, "power_low_pct": 40, "power_high_pct": 50, "cadence": 85, "name": "Gentle Spin"},
                {"type": "SteadyState", "duration_sec": 600, "power_pct": 50, "cadence": 88, "name": "Easy Flush"},
                {"type": "Cooldown", "duration_sec": 300, "power_low_pct": 48, "power_high_pct": 38, "cadence": 80, "name": "Spin Out"}
            ]
        }
        alt_flush["zwo_content"] = generate_zwo_xml(alt_flush, ftp)
        alt_flush["intervals_icu_text"] = generate_intervals_icu_text(alt_flush)
        alt_flush = enrich_workout_strain(alt_flush, ftp)

        opt_base_dur = target_duration_min if (target_duration_min and target_duration_min > 0) else 45
        alt_base = build_alternative_endurance_workout(
            recovery_score=recovery_score,
            duration_min=opt_base_dur,
            ftp=ftp
        )
        alt_base["badge"] = f"🚴 Optional Easy Base ({opt_base_dur}m)"
        alt_base["title"] = f"Optional {opt_base_dur}m Aerobic Endurance"
        alt_base["ai_rationale"] = f"If you feel like riding on your scheduled rest day, keep it to a strict Zone 2 steady endurance cruise ({opt_base_dur}m)."
        alt_base["zwo_content"] = generate_zwo_xml(alt_base, ftp)
        alt_base["intervals_icu_text"] = generate_intervals_icu_text(alt_base)
        alt_base = enrich_workout_strain(alt_base, ftp)

        alts = [alt_forecast, alt_flush, alt_base] if alt_forecast else [alt_flush, alt_base]
        return {
            "primary": primary,
            "alternatives": alts,
            "all_options": [primary] + alts,
        }
    
    if is_eval_today and (has_substantial_ride or high_strain_reached) and not has_explicit_ride_override:
        alt_rest = {
            "id": "workout_alt_rest",
            "option_type": "rest",
            "badge": "🛋️ Full Passive Rest",
            "badge_color": "emerald",
            "title": "Complete Rest Day",
            "description": "Full recovery off the bike",
            "focus_area": "Passive Recovery",
            "duration_minutes": 0,
            "estimated_tss": 0,
            "ai_rationale": "Zero training load. Spend the rest of today relaxing with clean nutrition and early sleep to supercompensate from your completed session.",
            "intervals": []
        }
        alt_rest["zwo_content"] = generate_zwo_xml(alt_rest, ftp)
        alt_rest["intervals_icu_text"] = generate_intervals_icu_text(alt_rest)
        alt_rest = enrich_workout_strain(alt_rest, ftp)

        opt_override_dur = max(20, target_duration_min or 45)
        alt_override = build_alternative_endurance_workout(
            recovery_score=recovery_score,
            duration_min=opt_override_dur,
            ftp=ftp
        )
        alt_override["badge"] = f"⚠️ Manual Override ({opt_override_dur}m Z2)"
        alt_override["badge_color"] = "amber"
        alt_override["title"] = f"Manual Override: {opt_override_dur}m Zone 2 Endurance"
        alt_override["ai_rationale"] = f"Override Session: If you deliberately want an extra training session despite {today_strain:.1f} strain today, cap intensity strictly at 65% FTP ({opt_override_dur}m)."
        alt_override["zwo_content"] = generate_zwo_xml(alt_override, ftp)
        alt_override["intervals_icu_text"] = generate_intervals_icu_text(alt_override)
        alt_override = enrich_workout_strain(alt_override, ftp)

        return {
            "primary": primary,
            "alternatives": [alt_rest, alt_override],
            "all_options": [primary, alt_rest, alt_override]
        }

    active_plan = get_active_target_plan()
    days_until = active_plan.get("days_until") if active_plan else None
    if active_plan and days_until is not None and days_until <= 1 and not has_explicit_ride_override:
        alt_rest = {
            "id": "workout_alt_rest",
            "option_type": "rest",
            "badge": "🛋️ Full Passive Rest",
            "badge_color": "emerald",
            "title": "Complete Pre-Event Rest Day",
            "description": "Full recovery off the bike",
            "focus_area": "Passive Recovery & Glycogen Storing",
            "duration_minutes": 0,
            "estimated_tss": 0,
            "ai_rationale": "Zero training load. Rest off the bike with carbo-loading and deep sleep to guarantee fresh legs on event day.",
            "intervals": []
        }
        alt_rest["zwo_content"] = generate_zwo_xml(alt_rest, ftp)
        alt_rest["intervals_icu_text"] = generate_intervals_icu_text(alt_rest)
        alt_rest = enrich_workout_strain(alt_rest, ftp)

        alt_flush = {
            "id": "workout_alt_flush",
            "option_type": "flush",
            "badge": "🌱 Gentle Leg Flush (20m)",
            "badge_color": "emerald",
            "title": "20-Min Easy Leg Flush",
            "description": "Very light spin to keep joints loose",
            "focus_area": "Active Flush",
            "duration_minutes": 20,
            "estimated_tss": 10,
            "ai_rationale": "Very light 20-minute spin (50% FTP) to maintain circulation and joint mobility without using muscle glycogen.",
            "intervals": [
                {"type": "Warmup", "duration_sec": 300, "power_low_pct": 40, "power_high_pct": 50, "cadence": 85, "name": "Gentle Spin"},
                {"type": "SteadyState", "duration_sec": 600, "power_pct": 50, "cadence": 88, "name": "Easy Flush"},
                {"type": "Cooldown", "duration_sec": 300, "power_low_pct": 48, "power_high_pct": 38, "cadence": 80, "name": "Spin Out"}
            ]
        }
        alt_flush["zwo_content"] = generate_zwo_xml(alt_flush, ftp)
        alt_flush["intervals_icu_text"] = generate_intervals_icu_text(alt_flush)
        alt_flush = enrich_workout_strain(alt_flush, ftp)

        return {
            "primary": primary,
            "alternatives": [alt_rest, alt_flush],
            "all_options": [primary, alt_rest, alt_flush]
        }

    opt_base_dur = target_duration_min if (target_duration_min and target_duration_min > 0) else max(30, int(primary.get("duration_minutes") or 45))
    alt_base = build_alternative_endurance_workout(
        recovery_score=recovery_score,
        duration_min=opt_base_dur,
        ftp=ftp
    )
    alt_base["badge"] = f"🚴 Low-Strain Base ({opt_base_dur}m)"
    alt_base["title"] = f"Optional {opt_base_dur}m Aerobic Endurance"
    
    primary_dur = int(primary.get("duration_minutes") or target_duration_min or 60)
    if primary_dur > 45:
        opt_express_dur = 35
    elif primary_dur > 35:
        opt_express_dur = 30
    else:
        opt_express_dur = max(20, primary_dur - 10)
    alt_express = build_alternative_express_workout(
        recovery_score=recovery_score,
        duration_min=opt_express_dur,
        ftp=ftp
    )
    
    alts = [alt_forecast, alt_base, alt_express] if alt_forecast else [alt_base, alt_express]
    return {
        "primary": primary,
        "alternatives": alts,
        "all_options": [primary] + alts,
    }
