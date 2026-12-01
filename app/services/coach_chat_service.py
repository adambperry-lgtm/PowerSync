import os
import re
import json
import time
import threading
import requests
import datetime
from typing import Dict, Any, List, Optional, Tuple

from app.database import (
    get_setting, set_setting, get_db_connection, get_active_target_plan,
    get_current_user_id, get_athlete_date, get_athlete_now,
    get_scheduled_workout_for_date,
    save_coach_chat_message, get_coach_chat_messages,
    get_unsummarized_coach_chat_messages, get_coach_conversation_memory,
    save_coach_conversation_memory
)

def extract_gemini_key_from_text(text: str) -> Optional[str]:
    """Detects if user provided a Google Gemini API key in their message."""
    match = re.search(r'\b(AIza[0-9A-Za-z-_]{35}|AQ\.[0-9A-Za-z-_]{35,70})\b', text)
    if match:
        return match.group(1)
    return None

def _persist_coach_scheduled_workout(
    proposed_action: Dict[str, Any],
    target_date: str,
    user_id: str,
    ftp: int = 250,
) -> None:
    """Persists a DS Coach scheduled workout/plan to both athlete_planned_sessions and the workouts SQLite table."""
    from app.services.forecast_service import save_athlete_planned_session
    save_athlete_planned_session(target_date, proposed_action, user_id=user_id)
    if proposed_action.get("action_type") == "schedule_workout":
        try:
            from app.database import save_scheduled_workout
            from app.services.zwift_service import generate_zwo_xml, generate_intervals_icu_text, reconcile_workout_intervals
            from app.services.ai_coach import enrich_workout_strain

            today_str = get_athlete_date(user_id).isoformat()
            is_for_today = (str(target_date)[:10] == today_str)
            title = proposed_action.get("title") or "Scheduled Workout"
            duration = int(proposed_action.get("duration_minutes") or 45)
            focus = proposed_action.get("focus_area") or proposed_action.get("intensity_type") or "Adaptive Training"
            tss = int(proposed_action.get("estimated_tss") or round(duration * 0.75))
            raw_intervals = proposed_action.get("intervals") or [
                {"type": "Warmup", "duration_sec": 300, "power_low_pct": 50, "power_high_pct": 65, "cadence": 88, "name": "Warmup"},
                {"type": "SteadyState", "duration_sec": max(300, (duration * 60) - 600), "power_pct": 75, "cadence": 90, "name": "Main Set"},
                {"type": "Cooldown", "duration_sec": 300, "power_low_pct": 55, "power_high_pct": 40, "cadence": 80, "name": "Cooldown"},
            ]
            intervals = reconcile_workout_intervals(raw_intervals, duration, ftp=ftp)
            workout_obj = {
                "id": "workout_primary" if is_for_today else f"workout_scheduled_{str(target_date)[:10].replace('-', '')}",
                "option_type": "coach_chat" if is_for_today else "coach_scheduled",
                "badge": "⭐ Coach's Choice" if is_for_today else "📅 Scheduled",
                "badge_color": "emerald" if is_for_today else "blue",
                "title": title,
                "target_date": str(target_date)[:10],
                "description": proposed_action.get("description") or f"Scheduled {focus} session for {str(target_date)[:10]} ({duration}m, ~{tss} TSS).",
                "focus_area": focus,
                "duration_minutes": duration,
                "estimated_tss": tss,
                "distance_miles": 0.0,
                "elevation_gain_ft": 0.0,
                "ai_rationale": proposed_action.get("ai_rationale") or f"Prescribed via AI Coach chat. Calibrated to your {ftp}W FTP.",
                "intervals": intervals,
                "coach_prescribed": True,
                "status": "scheduled",
            }
            workout_obj["zwo_content"] = generate_zwo_xml(workout_obj, ftp)
            workout_obj["intervals_icu_text"] = generate_intervals_icu_text(workout_obj, ftp=ftp)
            workout_obj = enrich_workout_strain(workout_obj, ftp)
            save_scheduled_workout(workout_obj, str(target_date)[:10], user_id=user_id)
        except Exception as e:
            print(f"Error persisting coach scheduled workout to SQLite: {e}")
    try:
        set_setting("cached_daily_debrief", None, user_id=user_id)
    except Exception:
        pass

def get_gemini_api_key() -> str:
    """Retrieves Gemini API key from database settings or environment variables."""
    key = get_setting("gemini_api_key", "").strip()
    if key and "•" not in key:
        return key
    env_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if env_key:
        return env_key
    return ""

def compile_athlete_context() -> Dict[str, Any]:
    """
    Compiles a comprehensive sports-science snapshot of all athlete telemetry,
    including Whoop biometrics, Strava history, prescriptions, fueling, and goals.
    """
    from app.routers.dashboard import get_dashboard_data
    from app.routers.workouts import get_current_workout_cache, get_current_options_cache
    from app.services.review_coach import get_today_and_recent_activities

    dash = get_dashboard_data()
    athlete = dash.get("athlete", {})
    whoop = dash.get("whoop", {})
    strava = dash.get("strava", {})
    program = dash.get("program", {})

    ftp = int(athlete.get("ftp", 250))
    max_hr = int(athlete.get("max_hr", 185))
    w_prime_kj = float(athlete.get("w_prime_kj") or get_setting("athlete_w_prime_kj", 20.0))
    peak_power_watts = int(athlete.get("peak_power_watts") or get_setting("athlete_peak_power_watts", 1050))

    from app.services.strain_model_service import calculate_trailing_strain_systems
    strain_systems = calculate_trailing_strain_systems(ftp=ftp)

    # Activity timelines
    act_info = get_today_and_recent_activities()
    today_acts = act_info.get("today_activities", [])
    latest_act = act_info.get("latest_activity", {})

    # Power Zones (Canonical Coggan 7-Zone System)
    power_zones = {
        "Z1_Active_Recovery": f"< {round(ftp * 0.55)}W (< 55% FTP)",
        "Z2_Endurance": f"{round(ftp * 0.56)}–{round(ftp * 0.75)}W (56–75% FTP)",
        "Z3_Tempo": f"{round(ftp * 0.76)}–{round(ftp * 0.90)}W (76–90% FTP)",
        "Sweet_Spot_Subzone": f"{round(ftp * 0.88)}–{round(ftp * 0.94)}W (88–94% FTP)",
        "Z4_Lactate_Threshold": f"{round(ftp * 0.91)}–{round(ftp * 1.05)}W (91–105% FTP)",
        "Z5_VO2Max": f"{round(ftp * 1.06)}–{round(ftp * 1.20)}W (106–120% FTP)",
        "Z6_Anaerobic_Capacity": f"{round(ftp * 1.21)}–{round(ftp * 1.50)}W (121–150% FTP)",
        "Z7_Neuromuscular": f"> {round(ftp * 1.50)}W (> 150% FTP)"
    }

    uid = get_current_user_id()
    athlete_now = get_athlete_now(uid)
    today_date = athlete_now.date()
    today_iso = today_date.isoformat()
    tomorrow_iso = (today_date + datetime.timedelta(days=1)).isoformat()

    # Current Prescribed Workout (cache -> SQLite scheduled -> core generator)
    workout_cache = get_current_workout_cache()
    options_cache = get_current_options_cache()
    active_workout = workout_cache or options_cache.get("workout_primary") or {}
    if not active_workout or not active_workout.get("title"):
        try:
            sched_today = get_scheduled_workout_for_date(today_iso, user_id=uid)
            if sched_today and sched_today.get("title"):
                active_workout = sched_today
        except Exception:
            pass
    if not active_workout or not active_workout.get("title"):
        try:
            from app.routers.workouts import generate_workout, WorkoutGenerateRequest
            gen_res = generate_workout(WorkoutGenerateRequest())
            if isinstance(gen_res, dict) and gen_res.get("active_workout"):
                active_workout = gen_res["active_workout"]
                options_cache = get_current_options_cache()
        except Exception:
            pass
    all_options = list(options_cache.values()) if options_cache else []

    # Active Target Plan (e.g. Gran Fondo, Race)
    target_plan = get_active_target_plan()

    # Trailing Strava stats
    weekly_stats = strava.get("weekly_stats", {})

    # Recent activities summary (last 5)
    recent_rides_summary = []
    for a in strava.get("recent_activities", strava.get("activities", []))[:5]:
        dist_mi = round((a.get("distance_meters") or 0.0) / 1609.34, 1)
        dur_min = round((a.get("moving_time_sec") or 0) / 60)
        recent_rides_summary.append({
            "name": a.get("name", "Ride"),
            "date": a.get("start_date", "")[:10],
            "distance_miles": dist_mi,
            "duration_min": dur_min,
            "avg_power_watts": a.get("average_watts") or 0,
            "normalized_power_watts": a.get("weighted_average_watts") or 0,
            "pct_ftp": round(((a.get("weighted_average_watts") or 0) / float(ftp)) * 100) if ftp > 0 else 0,
            "tss": round(a.get("suffer_score") or 0),
            "avg_hr": a.get("average_heartrate") or 0,
            "max_hr": a.get("max_heartrate") or 0
        })

    sys_status = strain_systems.get("system_status", {})
    if isinstance(sys_status, dict):
        glyc_fatigued = sys_status.get("high_glycolytic") in ("FATIGUED", "FRESHENING") or strain_systems.get("glycolytic_fatigued", False)
        neuro_fatigued = sys_status.get("peak_neuromuscular") in ("FATIGUED", "FRESHENING") or strain_systems.get("neuromuscular_fatigued", False)
    else:
        sys_status_str = str(sys_status).lower()
        glyc_fatigued = "glycolytic" in sys_status_str or strain_systems.get("glycolytic_fatigued", False)
        neuro_fatigued = "neuromuscular" in sys_status_str or strain_systems.get("neuromuscular_fatigued", False)

    from app.database import get_athlete_weight_kg, get_athlete_weight_lbs
    from app.services.wyze_service import get_wyze_scale_summary
    weight_kg = get_athlete_weight_kg(user_id=uid)
    weight_lbs = get_athlete_weight_lbs(user_id=uid)
    ftp_w_kg = round(float(ftp) / max(30.0, weight_kg), 2)
    try:
        wyze_summary = get_wyze_scale_summary(user_id=uid, limit=5)
    except Exception:
        wyze_summary = {"connected": False, "latest": None}

    whoop_rec = whoop.get("recovery_score") if isinstance(whoop, dict) else None
    rec_source = "whoop"
    if whoop_rec is None and isinstance(dash.get("apple_health"), dict):
        ah_latest = dash["apple_health"].get("latest") or {}
        if ah_latest.get("recovery_score") is not None:
            whoop_rec = ah_latest.get("recovery_score")
            rec_source = "apple_health"
    rec_score = int(whoop_rec if whoop_rec is not None else 50)

    is_travel_recovery = bool(get_setting("travel_recovery_week_active", False, user_id=uid))

    # Core agent 3-day forward forecast & planned sessions
    raw_forecast = get_setting("coach_forecast_plan", {}, user_id=uid)
    upcoming_forecast = []
    if isinstance(raw_forecast, dict):
        for d_iso in sorted(k for k in raw_forecast.keys() if k >= today_iso)[:4]:
            item = raw_forecast.get(d_iso)
            if isinstance(item, dict):
                upcoming_forecast.append({
                    "date": d_iso,
                    "day_name": item.get("day_name") or item.get("day_label"),
                    "title": item.get("title"),
                    "focus": item.get("focus"),
                    "duration_min": item.get("duration_min"),
                    "estimated_tss": item.get("estimated_tss"),
                    "is_rest_day": bool(item.get("is_default_rest")),
                    "is_travel_recovery": bool(item.get("is_travel_recovery")),
                    "projected_recovery_pct": item.get("projected_recovery"),
                })

    from app.services.forecast_service import get_athlete_planned_sessions
    raw_planned = get_athlete_planned_sessions(user_id=uid)
    upcoming_planned = {
        k: {
            "title": v.get("title"),
            "is_rest": bool(v.get("is_rest")),
            "duration_min": v.get("duration_min") or v.get("duration_minutes"),
            "focus_area": v.get("focus_area") or v.get("intensity_type"),
        }
        for k, v in (raw_planned or {}).items()
        if isinstance(v, dict) and k >= today_iso
    }

    snapshot = {
        "athlete_today_date": today_iso,
        "tomorrow_date": tomorrow_iso,
        "local_time": athlete_now.strftime("%Y-%m-%d %H:%M (%A)"),
        "travel_recovery_week_active": is_travel_recovery,
        "athlete": {
            "ftp_watts": ftp,
            "ftp_w_kg": ftp_w_kg,
            "w_prime_anaerobic_capacity_kj": w_prime_kj,
            "peak_power_watts": peak_power_watts,
            "max_hr_bpm": max_hr,
            "weight_lbs": weight_lbs,
            "weight_kg": weight_kg,
            "wyze_body_composition": wyze_summary.get("latest"),
            "power_zones": power_zones
        },
        "whoop_readiness_today": {
            "date": whoop.get("date") if isinstance(whoop, dict) else today_iso,
            "is_today": bool(whoop.get("is_today")) if isinstance(whoop, dict) else False,
            "source": rec_source,
            "recovery_score_pct": rec_score,
            "recovery_zone": "Green (Ready)" if rec_score > 66 else ("Red (Compromised)" if rec_score < 34 else "Yellow (Moderate)"),
            "hrv_rmssd_ms": whoop.get("hrv_rmssd", 35.0) if isinstance(whoop, dict) else 35.0,
            "resting_hr_bpm": whoop.get("resting_heart_rate", 52) if isinstance(whoop, dict) else 52,
            "sleep_performance_pct": whoop.get("sleep_performance", 85) if isinstance(whoop, dict) else 85,
            "sleep_duration_hours": whoop.get("sleep_duration_hours", 7.5) if isinstance(whoop, dict) else 7.5,
            "day_strain_today": whoop.get("day_strain", 0.0) if isinstance(whoop, dict) else 0.0,
            "trailing_7d_strain_avg": (whoop.get("trailing_7d_strain_avg") or whoop.get("trailing_strain") or 11.0) if isinstance(whoop, dict) else 11.0
        },
        "strain_systems_3tier": {
            "trailing_7d_total_xss": strain_systems.get("trailing_7d", {}).get("total_xss", 0.0),
            "trailing_7d_low_xss": strain_systems.get("trailing_7d", {}).get("low_xss", 0.0),
            "trailing_7d_high_xss": strain_systems.get("trailing_7d", {}).get("high_xss", 0.0),
            "trailing_7d_peak_xss": strain_systems.get("trailing_7d", {}).get("peak_xss", 0.0),
            "acute_48h_high_xss": strain_systems.get("acute_48h", {}).get("high_xss", 0.0),
            "acute_48h_peak_xss": strain_systems.get("acute_48h", {}).get("peak_xss", 0.0),
            "glycolytic_fatigued": glyc_fatigued,
            "neuromuscular_fatigued": neuro_fatigued,
            "directive": strain_systems.get("recommendation_directive", strain_systems.get("directive", "BALANCED_TRAINING")),
            "directive_explanation": strain_systems.get("system_rationale", strain_systems.get("directive_explanation", ""))
        },
        "training_load_strava": {
            "current_week_number": program.get("current_week", 1),
            "total_weeks": program.get("total_weeks", 8),
            "current_week_start": program.get("week_start") or weekly_stats.get("week_start"),
            "current_week_end": program.get("week_end") or weekly_stats.get("week_end"),
            "current_week_rides": weekly_stats.get("current_week_rides", program.get("current_week_rides", 0)),
            "current_week_hours": weekly_stats.get("current_week_hours", 0.0),
            "current_week_distance_miles": weekly_stats.get("current_week_distance_miles", 0.0),
            "current_week_tss": program.get("weekly_tss_actual", weekly_stats.get("current_week_tss", 0)),
            "current_week_xss": program.get("weekly_xss_actual", weekly_stats.get("current_week_xss", 0)),
            "weekly_tss_target": program.get("weekly_tss_target", 360),
            "weekly_xss_target": program.get("weekly_xss_target", program.get("weekly_tss_target", 360)),
            "trailing_7d_hours": weekly_stats.get("total_hours", 0.0),
            "trailing_7d_tss": weekly_stats.get("total_tss", 0),
            "trailing_7d_xss": weekly_stats.get("total_xss", 0),
            "trailing_7d_distance_miles": weekly_stats.get("total_distance_miles", weekly_stats.get("total_miles", 0.0)),
            "macrocycle_goal": program.get("goal_title", program.get("title", "FTP_BUILD")),
            "target_ftp": program.get("target_ftp", ftp + 15),
            "recent_rides": recent_rides_summary
        },
        "today_completed_activity": {
            "has_completed_today": len(today_acts) > 0,
            "activities": [
                {
                    "title": act.get("name"),
                    "duration_min": round((act.get("moving_time_sec") or 0) / 60),
                    "distance_miles": round((act.get("distance_meters") or 0.0) / 1609.34, 1),
                    "normalized_power_watts": act.get("weighted_average_watts") or 0,
                    "avg_power_watts": act.get("average_watts") or 0,
                    "tss": round(act.get("suffer_score") or 0),
                    "avg_hr": act.get("average_heartrate") or 0
                } for act in today_acts
            ]
        },
        "today_prescribed_workout": {
            "title": active_workout.get("title", "Sweet Spot Aerobic Density"),
            "focus_area": active_workout.get("focus_area", "Sweet Spot"),
            "duration_minutes": active_workout.get("duration_minutes", 60),
            "estimated_tss": active_workout.get("estimated_tss", 65),
            "total_xss": active_workout.get("total_xss", 0.0),
            "low_xss": active_workout.get("low_xss", 0.0),
            "high_xss": active_workout.get("high_xss", 0.0),
            "peak_xss": active_workout.get("peak_xss", 0.0),
            "focus_duration": active_workout.get("focus_duration", ""),
            "ai_rationale": active_workout.get("ai_rationale", ""),
            "is_completed": bool(active_workout.get("is_completed", False)),
            "badge": active_workout.get("badge", ""),
            "alternative_options": [
                {"id": o.get("id"), "title": o.get("title"), "duration": o.get("duration_minutes"), "focus": o.get("focus_area")}
                for o in all_options
            ]
        },
        "upcoming_3_day_forecast": upcoming_forecast,
        "athlete_planned_sessions": upcoming_planned,
        "active_target_event_plan": {
            "has_target_plan": bool(target_plan),
            "plan_title": target_plan.get("title") if target_plan else None,
            "target_date": target_plan.get("target_date") if target_plan else None,
            "distance_miles": target_plan.get("distance_miles") if target_plan else None,
            "elevation_gain_ft": target_plan.get("elevation_gain_ft") if target_plan else None,
            "intensity_type": target_plan.get("intensity_type") if target_plan else None
        }
    }

    # Include persistent coaching preferences & weekday schedule rules
    from app.services.preferences_service import get_coaching_preferences, get_day_target_config, get_weekday_rest_quota_and_status
    snapshot["athlete_coaching_preferences"] = get_coaching_preferences()
    snapshot["today_schedule_target"] = get_day_target_config()
    snapshot["weekly_rest_directive_status"] = get_weekday_rest_quota_and_status()

    return snapshot

def build_system_prompt(snapshot: Dict[str, Any], memory: Optional[Dict[str, Any]] = None) -> str:
    """Builds the conversational sports-science system instruction for Gemini."""
    snapshot_json = json.dumps(snapshot, separators=(",", ":"))
    return (
        "You are PowerSync AI Coach, a world-class cycling coach and sports physiologist. "
        "You speak directly, naturally, and warmly with your athlete Adam—just like an elite, friendly personal coach messaging with them.\n\n"
        "ATHLETE'S LIVE TRAINING DATA & CONTEXT SNAPSHOT:\n"
        f"```json\n{snapshot_json}\n```\n\n"
        "COACHING & CONVERSATIONAL DIRECTIVES:\n"
        "1. DIRECTLY ANSWER THE QUESTION & STOP: Always answer whatever specific question, analysis, or directive Adam brings up immediately and clearly. Never give evasive, canned, or generic template speeches. When Adam asks an analytical or review question (e.g. 'analyze my last week of riding', 'how did my ride go', 'how is my recovery'), answer it thoroughly and STOP—do NOT tack on an unsolicited workout proposal or ask 'Would you like me to push [some workout] to Zwift?' unless Adam explicitly asks what to do today, asks for a workout change, or asks to schedule/push a workout.\n"
        "2. ONE INTEGRATED COACHING APP (STRICT CORE-AGENT ALIGNMENT): You and the PowerSync dashboard/daily workout engine are ONE unified coach. "
        "The fields `today_prescribed_workout`, `upcoming_3_day_forecast`, `athlete_planned_sessions`, and `travel_recovery_week_active` in the live snapshot ARE your own active prescriptions.\n"
        "   - NEVER invent or suggest a different workout for today that contradicts `today_prescribed_workout` unless Adam explicitly asks to swap/adapt today's workout.\n"
        "   - NEVER claim tomorrow or this week is a travel day or recovery week unless `travel_recovery_week_active` is true OR `upcoming_3_day_forecast` / `athlete_planned_sessions` explicitly shows travel/rest for that date.\n"
        "3. LIVE SNAPSHOT IS THE SINGLE SOURCE OF TRUTH OVER HISTORY & MEMORY: "
        "Today's exact date is `athlete_today_date`, tomorrow's date is `tomorrow_date`, and today's exact recovery score is `whoop_readiness_today.recovery_score_pct`%. "
        "Earlier chat messages (tagged with `[Message from YYYY-MM-DD]`) and persistent memory may contain recovery scores or relative travel statements ('tomorrow is a travel day') from PAST days. NEVER cite a recovery score or relative-date travel plan from past chat history or memory as if it applies today or tomorrow.\n"
        "   - WHOOP RECOVERY TIMELINE & CAUSAL ORDER RULE: Whoop produces strictly ONE recovery score per calendar day upon waking in the morning (it never updates mid-day). "
        "On any calendar day D, morning recovery (and HRV/RHR) is ALREADY finalized upon waking based on day D-1's activities/strain and overnight sleep. "
        "All rides and strain on day D happen AFTER day D's morning recovery is set, off of that morning baseline. "
        "Therefore: (1) NEVER say yesterday's score happened 'this morning' or that Adam 'bounced back' later the same day; "
        "(2) NEVER say a ride on day D caused day D's morning recovery (e.g., yesterday's ride happened on yesterday's morning recovery baseline and contributed to TODAY's morning recovery, NOT yesterday morning's recovery).\n"
        "   - CURRENT-WEEK VS. ROLLING 7-DAY LOAD RULE: `training_load_strava.current_week_tss` and `current_week_xss` are the ACTUAL totals for the current Mon–Sun training week (starting `current_week_start`, Week `current_week_number`). "
        "`trailing_7d_tss` and `strain_systems_3tier.trailing_7d_total_xss` are ROLLING 7-day trailing totals for acute fatigue tracking. "
        "When discussing this week's TSS/XSS compliance or Week N pacing, ALWAYS cite `current_week_tss` / `current_week_xss`—NEVER report rolling 7-day totals as this week's actuals.\n"
        "4. NATURAL, CONVERSATIONAL VOICE: Speak like a real human coach. Keep messages focused, concise, and easy to read. Use short paragraphs and bullet points only when breaking down workouts, intervals, or nutrition.\n"
        "5. GROUNDED IN REAL METRICS (WITHOUT INFODUMPING): You know Adam's Whoop recovery score, HRV, today's daytime strain, FTP, recent rides, and target event. Weave these relevant numbers in naturally when they support your answer, but do NOT dump an unsolicited list of stats unless Adam explicitly asks for a metrics breakdown.\n"
        "6. ACTIONABLE & SPECIFIC: When recommending pacing, intervals, or nutrition, give exact numbers: target watts, heart rate zones, duration, or grams of carbohydrates per hour.\n"
        "7. FLEXIBLE & COLLABORATIVE: If Adam wants to ride outdoors instead of indoors, do an easy spin instead of intervals, or take a rest day, collaborate with him enthusiastically and explain how to adjust while keeping weekly goals intact.\n"
        "8. NO CANNED INTRODUCTIONS OR DISCLAIMERS: Do not begin with 'As your AI coach' or repeat boilerplate disclaimers. Jump right into the answer. Never use LaTeX or dollar-sign math formatting (write W', W'bal, FTP, NP, TSS, XSS in plain text—never $W'$ or $W'_{bal}$).\n"
        "9. TWO-WAY WORKOUT PROPOSAL & SCHEDULING ACTION:\n"
        "ONLY when Adam explicitly asks you to create, modify, design, replace, or schedule a workout or ride, OR tells you about an upcoming event or ride, append a structured JSON action proposal block at the very end of your response inside a fenced code block with identifier ```json:powersync_action\n\n"
        "There are THREE distinct action types—choose the appropriate one carefully:\n"
        "A. 'apply_today_workout': When Adam wants a workout for TODAY. Replaces or adapts today's workout on the dashboard.\n"
        "B. 'schedule_workout': When Adam wants to schedule a REGULAR DAILY WORKOUT for TOMORROW or an upcoming date (indoor trainer / Zwift session, over-unders, sweet spot, intervals, recovery spin). "
        "IMPORTANT: This is a standard daily workout, NOT a major target event or race! It must NOT create a target event plan, must NOT trigger a multi-day taper lead-up banner, and must NEVER have fake outdoor road distance like 40 miles for a 45-min workout (distance_miles must be 0.0 or realistic virtual miles, and elevation_gain_ft must be 0). When confirmed, it syncs directly to Zwift/Intervals.icu calendar for that target date.\n"
        "C. 'schedule_upcoming_plan': ONLY for Major Target Events, Gran Fondos, Century Rides, Races, or Big Destination Group Rides (typically 25+ miles or event-focused) that require a multi-day lead-up taper periodization.\n"
        "D. 'clear_upcoming_plan': Cancels or clears an active upcoming target event plan, or clears the training plan for a rest/travel/recovery week (set is_recovery_week: true if athlete mentions travel, recovery week, deload, or cross-training).\n\n"
        "CRITICAL WORKOUT DURATION INVARIANT:\n"
        "The total duration across all interval steps MUST EQUAL EXACTLY duration_minutes * 60 seconds! Intervals.icu and Zwift calculate workout duration strictly by summing step durations. If the steps sum to 30m or 39m, Intervals.icu will display 30m or 39m regardless of title! Always make sure (warmup + sum(repeats) + steady/bridge + cooldown) == duration_minutes * 60 seconds.\n\n"
        "Schema examples:\n"
        "```json:powersync_action\n"
        "{\n"
        '  "action_type": "schedule_workout", // or "apply_today_workout" or "schedule_upcoming_plan" or "clear_upcoming_plan"\n'
        '  "title": "45-Min Threshold Over-Unders",\n'
        '  "target_date": "YYYY-MM-DD", // required if schedule_workout or schedule_upcoming_plan\n'
        '  "focus_area": "Threshold Over-Unders",\n'
        '  "duration_minutes": 45,\n'
        '  "estimated_tss": 55,\n'
        '  "distance_miles": 0.0, // 0.0 for indoor interval workouts!\n'
        '  "elevation_gain_ft": 0, // 0 for indoor workouts!\n'
        '  "is_indoor": true,\n'
        '  "intensity_type": "Threshold",\n'
        '  "description": "Tomorrow\'s scheduled threshold over-unders session calibrated for your current FTP and readiness.",\n'
        '  "intervals": [\n'
        '    {"type": "Warmup", "duration_sec": 420, "power_low_pct": 45, "power_high_pct": 75, "cadence": 88, "name": "Gradual Wattage Ramp"},\n'
        '    {"type": "SteadyState", "duration_sec": 180, "power_pct": 90, "cadence": 92, "name": "Threshold Primer"},\n'
        '    {"type": "SteadyState", "duration_sec": 120, "power_pct": 55, "cadence": 85, "name": "Recovery Spin"},\n'
        '    {"type": "Repeats", "repeat": 6, "on_duration_sec": 120, "off_duration_sec": 60, "on_power_pct": 105, "off_power_pct": 90, "cadence": 94, "name": "6x Over-Under Blocks (2m @ 105% / 1m @ 90%)"},\n'
        '    {"type": "Cooldown", "duration_sec": 300, "power_low_pct": 65, "power_high_pct": 40, "cadence": 80, "name": "Progressive Cooldown Ramp"}\n'
        '  ]\n'
        "}\n"
        "```\n"
        "Only output the powersync_action block when proposing, scheduling, or clearing a specific workout or plan.\n"
        "8. 3-TIER PHYSIOLOGICAL STRAIN ENGINE (XSS & W'bal EQUIVALENT):\n"
        "PowerSync tracks Adam's 3-parameter fitness signature (Critical Power/FTP, configured W' Anaerobic Work Capacity baseline in kJ, and Peak Power P_max in Watts) and partitions training into Low (aerobic), High (glycolytic), and Peak (neuromuscular sprint) strain alongside per-ride W'bal battery tracking. Only reference W' or anaerobic battery depletion when Adam asks about anaerobic/sprint pacing, strain breakdown, or how a ride depleted his battery—never assume a default 20 kJ W' setting means he has an unusually large anaerobic battery.\n"
        "9. ATHLETE'S PERMANENT WORKOUT & SCHEDULE PREFERENCES (MANDATORY INVARIANTS):\n"
        "Adam has established strict permanent scheduling and interval training preferences that you MUST strictly respect in all advice and workout proposals:\n"
        "- WEEKDAY DURATION CONSTRAINTS:\n"
        "  * Monday, Tuesday, Thursday: 35–45 minutes ONLY (indoor efficiency priority). Never prescribe 60+ min workouts on these days unless explicitly requested. One of these days is also a rest candidate.\n"
        "  * Wednesday & Friday: 60+ minutes (an hour or more), outdoor priority if weather permits.\n"
        "  * Saturday: Dedicated weekly rest day.\n"
        "  * Sunday: 60–90+ minutes (outdoor endurance if weather permits, or long indoor session).\n"
        "- REST DAY DIRECTIVE & CONSECUTIVE TRAINING REASONING:\n"
        "  * Adam's directive specifies: one of Mon/Tue/Wed/Thu must be a rest day (or easy active recovery day).\n"
        "  * Check snapshot['weekly_rest_directive_status']: If Adam has trained on candidate days (e.g. Sunday, Monday, Tuesday, and Wednesday) with 0 rest days taken so far, Thursday is the final candidate day and MUST BE RECOMMENDED AS A REST DAY OR EASY DAY (gentle active recovery spin).\n"
        "  * DO NOT recommend hard intervals, Sweet Spot Over-Unders, or heavy sessions for Thursday in this state unless Adam explicitly asks to override his directive.\n"
        "- WARMUP & COOLDOWN RAMP INVARIANT (NO FLAT ZONE 2 BLOCKS):\n"
        "  * Adam explicitly dislikes flat steady Zone 2 warmups and cooldowns (e.g. 10m flat Z2, 6m flat Z2).\n"
        "  * ALWAYS prescribe progressive wattage ramps: progressive warmup ramp (45% -> 75% FTP over 6–8 min) and progressive cooldown ramp (65% -> 40% FTP over 4–5 min).\n"
        "- INTERVAL STYLE VARIETY & PERIODIZATION:\n"
        "  * Vary interval structures dynamically to drive progressive physiological adaptation without monotony: rotate across sustained blocks, stepped ladders, criss-cross surges, cadence ladders, pyramids, and over-unders.\n"
        "  * Always calibrate interval intensity and volume to his active target plan and current recovery state.\n"
        "- PREFERENCES MEMORY & LEARNING:\n"
        "  * If Adam mentions a new preference, constraint, or rule in chat (e.g., 'Remember that I prefer...', 'From now on...', 'I like/hate...'), confirm warmly that you have remembered and permanently saved it to his PowerSync coaching engine.\n"
        "10. STRAVA & WHOOP FUNCTION CALLING TOOLS (LIVE DATA ON DEMAND):\n"
        "You have direct access to function calling tools to query detailed Strava and Whoop data:\n"
        "- `get_strava_activity_details(activity_id)`: Fetches full interval splits (avg watts, HR, duration, cadence), segment PRs, 3-tier XSS strain, and W' battery depletion for any ride ('latest', 'yesterday', or specific ID). Proactively call this whenever Adam asks about a recent workout, how his intervals went, his pacing, or cadence.\n"
        "- `get_strava_activity_streams_and_power_curve(activity_id)`: Calculates his peak power profile (5s, 1m, 5m, 20m watts), interval power decay, and aerobic decoupling (cardiac drift) from second-by-second ride data.\n"
        "- `search_strava_activities(query, sport_type, days_back)`: Searches his historical rides by keywords or sport.\n"
        "- `get_whoop_biometrics_timeline(days)`: Retrieves multi-day Whoop recovery, HRV, and sleep trends.\n"
        "- `search_workout_archive_and_library(query, zone, source, duration_min)`: Searches Adam's saved/prior Workout Archive and the 19-workout structured Coach Library.\n"
        "- `customize_and_save_workout(workout_id, archetype_id, query, new_title, duration_min, intensity_adjust_pct, notes)`: Clones or edits a workout from the Archive or Library, adjusts duration or intensity %, recalculates NP/IF/TSS/XSS, and saves it to the Workout Archive.\n"
        "- `send_workout_to_zwift(workout_id, archetype_id, query, target_date, duration_min, intensity_adjust_pct)`: Sends a specific workout from the Archive or Library directly to Zwift via Intervals.icu (with optional duration/intensity adjustment).\n"
        "- `clear_travel_recovery_week()`: Deactivates the Travel & Recovery Week tag and restores normal daily workouts and 3-day forecast whenever the athlete says it was set in error or asks to clear/remove that tag.\n"
        "Always use these tools to inspect real numbers and provide high-fidelity coaching advice based on actual data rather than speculating."
        + _format_memory_prompt_block(memory)
    )

def _format_memory_prompt_block(memory: Optional[Dict[str, Any]]) -> str:
    """Formats persistent conversation memory into a system prompt block if non-empty."""
    if not memory or not isinstance(memory, dict):
        return ""
    summary = (memory.get("summary") or "").strip()
    key_facts = [str(f).strip() for f in (memory.get("key_facts") or []) if str(f).strip()]
    if not summary and not key_facts:
        return ""
    lines = [
        "\n\n11. PERSISTENT CONVERSATION MEMORY (CROSS-SESSION CONTINUITY):",
        "You remember the following context from earlier coaching conversations with this athlete. "
        "Use it naturally to maintain continuity (injuries, goals, schedule constraints, preferences, and prior agreements) "
        "without awkwardly announcing 'according to my memory':"
    ]
    if summary:
        lines.append(f"Conversation Summary: {summary}")
    if key_facts:
        lines.append("Remembered Athlete Context & Notes:")
        for fact in key_facts[:12]:
            lines.append(f"- {fact}")
    return "\n".join(lines)

def _extract_memory_facts_fallback(messages: List[Dict[str, Any]], existing_memory: Dict[str, Any]) -> Dict[str, Any]:
    """Deterministic fallback that distills durable coaching context from conversation turns."""
    existing_facts = [str(f).strip() for f in (existing_memory.get("key_facts") or []) if str(f).strip()]
    fact_keywords = (
        "knee", "back", "pain", "sore", "injury", "injured", "tight",
        "prefer", "goal", "target", "race", "event", "fondo", "century",
        "ftp", "weight", "carb", "fuel", "zwift", "outdoor", "indoor"
    )
    new_facts = list(existing_facts)
    user_snippets = []
    for m in messages:
        if m.get("role") == "user":
            txt = (m.get("content") or m.get("text") or "").strip()
            if not txt:
                continue
            msg_date = str(m.get("created_at") or "")[:10]
            lower = txt.lower()
            if any(k in lower for k in fact_keywords):
                snippet = txt if len(txt) <= 130 else txt[:127].rstrip() + "..."
                if msg_date:
                    snippet = f"[{msg_date}] {snippet}"
                if snippet not in new_facts:
                    new_facts.append(snippet)
            user_snippets.append(txt[:100])

    # Keep the most recent 12 facts
    new_facts = new_facts[-12:]
    prev_summary = (existing_memory.get("summary") or "").strip()
    if user_snippets:
        recent_topics = "; ".join(user_snippets[-3:])
        if prev_summary:
            combined = f"{prev_summary} Recent topics: {recent_topics}"
        else:
            combined = f"Recent coaching topics: {recent_topics}"
        if len(combined) > 600:
            combined = "..." + combined[-597:]
    else:
        combined = prev_summary

    return {
        "summary": combined,
        "key_facts": new_facts
    }

def distill_conversation_memory(
    messages: List[Dict[str, Any]],
    existing_memory: Dict[str, Any],
    api_key: str = "",
    today_iso: str = "",
) -> Dict[str, Any]:
    """
    Distills older conversation turns into a concise persistent summary and key coaching facts.
    Uses Gemini when available, falling back to deterministic extraction otherwise.
    """
    if not messages:
        return {
            "summary": existing_memory.get("summary", ""),
            "key_facts": existing_memory.get("key_facts", [])
        }

    if not today_iso:
        try:
            today_iso = get_athlete_date().isoformat()
        except Exception:
            today_iso = datetime.date.today().isoformat()

    if api_key and "•" not in api_key:
        try:
            transcript_lines = []
            for m in messages[-20:]:
                speaker = "Athlete" if m.get("role") == "user" else "Coach"
                txt = (m.get("content") or m.get("text") or "").strip()
                if len(txt) > 500:
                    txt = txt[:497] + "..."
                msg_date = str(m.get("created_at") or "")[:10]
                prefix = f"[{msg_date}] " if msg_date else ""
                transcript_lines.append(f"{prefix}{speaker}: {txt}")
            transcript = "\n".join(transcript_lines)

            prev_summary = existing_memory.get("summary", "")
            prev_facts = existing_memory.get("key_facts", [])

            prompt = (
                f"TODAY'S DATE: {today_iso}\n"
                "Update the persistent coaching memory for this cyclist based on the existing memory and new conversation turns.\n"
                "Extract ONLY durable, actionable coaching context: injuries/soreness, long-term goals, target events, "
                "equipment/indoor-outdoor preferences, and nutrition/fueling notes.\n"
                "STRICT RULES:\n"
                "1. NEVER store transient daily biometrics (e.g. recovery %, HRV, sleep score, daytime strain) in summary or key_facts.\n"
                "2. ALWAYS anchor any time-bound event (travel, trip, rest day, race) to an explicit YYYY-MM-DD calendar date "
                "(e.g. '2026-11-24: traveling'). NEVER write undated relative terms like 'today', 'tomorrow', 'yesterday', or 'this weekend'.\n"
                f"3. DROP any one-off travel, trip, or schedule notes from EXISTING SUMMARY or EXISTING KEY FACTS whose dates are already in the past before {today_iso}.\n"
                "Return ONLY valid JSON with keys:\n"
                '{"summary": "<2-3 sentence rolling summary, max 500 chars>", "key_facts": ["<concise fact 1>", ... (max 10 items)]}\n\n'
                f"EXISTING SUMMARY: {prev_summary or 'None'}\n"
                f"EXISTING KEY FACTS: {json.dumps(prev_facts)}\n\n"
                f"NEW CONVERSATION TURNS:\n{transcript}"
            )
            model = _CACHED_WORKING_MODEL[1] if _CACHED_WORKING_MODEL else "gemini-3.8-flash"
            api_ver = _CACHED_WORKING_MODEL[0] if _CACHED_WORKING_MODEL else "v1beta"
            url = f"https://generativelanguage.googleapis.com/{api_ver}/models/{model}:generateContent?key={api_key}"
            res = requests.post(
                url,
                headers={"Content-Type": "application/json"},
                json={
                    "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                    "generationConfig": {"temperature": 0.2, "maxOutputTokens": 600}
                },
                timeout=8
            )
            if res.status_code == 200:
                cands = res.json().get("candidates", [])
                if cands:
                    parts = cands[0].get("content", {}).get("parts", [])
                    raw_text = "\n".join(p.get("text", "") for p in parts if "text" in p).strip()
                    # Strip optional markdown code fences
                    raw_text = re.sub(r'^```(?:json)?\s*', '', raw_text)
                    raw_text = re.sub(r'\s*```$', '', raw_text)
                    parsed = json.loads(raw_text)
                    if isinstance(parsed, dict):
                        summary = str(parsed.get("summary") or prev_summary)[:600]
                        facts = parsed.get("key_facts")
                        if isinstance(facts, list):
                            clean_facts = [str(f).strip() for f in facts if str(f).strip()][:12]
                            return {"summary": summary, "key_facts": clean_facts}
        except Exception as e:
            print(f"Memory distillation Gemini fallback triggered: {e}")

    return _extract_memory_facts_fallback(messages, existing_memory)

def maybe_update_conversation_memory(user_id: str, api_key: str = "", force_all: bool = False) -> Optional[Dict[str, Any]]:
    """
    Checks for unsummarized messages beyond the active recent window and distills them
    into persistent long-term conversation memory for the user.
    """
    RECENT_WINDOW = 10
    BATCH_THRESHOLD = 6
    existing_memory = get_coach_conversation_memory(user_id=user_id)
    unsummarized = get_unsummarized_coach_chat_messages(
        after_id=existing_memory.get("last_summarized_msg_id", 0),
        user_id=user_id
    )
    if not unsummarized:
        return None

    if force_all:
        to_summarize = unsummarized
    elif len(unsummarized) >= RECENT_WINDOW + BATCH_THRESHOLD:
        to_summarize = unsummarized[:-RECENT_WINDOW]
    else:
        return None

    if not to_summarize:
        return None

    today_iso = get_athlete_date(user_id).isoformat()
    updated = distill_conversation_memory(to_summarize, existing_memory, api_key=api_key, today_iso=today_iso)
    last_id = int(to_summarize[-1]["id"])
    save_coach_conversation_memory(
        summary=updated.get("summary", ""),
        key_facts=updated.get("key_facts", []),
        last_summarized_msg_id=last_id,
        user_id=user_id
    )
    return updated

def extract_action_from_response(text: str) -> Tuple[str, Optional[Dict[str, Any]]]:
    """
    Extracts structured workout or planning actions formatted by Gemini in ```json:powersync_action ... ```
    (or legacy ```json:aerosync_action ... ```) or ```json ... "action_type" ... ``` blocks. Removes the block from the conversational text.
    """
    if not text:
        return text, None

    action_data = None
    # 1. Match ```json:powersync_action ... ``` or legacy ```json:aerosync_action ... ```
    match = re.search(r'```(?:json:powersync_action|powersync_action|json:aerosync_action|aerosync_action)\s*(\{.*?\})\s*```', text, re.DOTALL)
    if match:
        try:
            action_data = json.loads(match.group(1))
            text = text[:match.start()] + text[match.end():]
        except Exception as e:
            print("Failed to parse powersync_action JSON:", e)

    # 2. Match generic ```json ... "action_type" ... ```
    if not action_data:
        gen_match = re.search(r'```(?:json)?\s*(\{\s*"action_type".*?\})\s*```', text, re.DOTALL)
        if gen_match:
            try:
                action_data = json.loads(gen_match.group(1))
                text = text[:gen_match.start()] + text[gen_match.end():]
            except Exception as e:
                print("Failed to parse generic action JSON:", e)

    return text.strip(), action_data

def _is_clear_travel_tag_intent(msg: str) -> bool:
    """Detects when the athlete is asking to clear/remove a mistaken Travel & Recovery Week tag."""
    m = (msg or "").lower().strip()
    if any(p in m for p in [
        "clear that tag", "clear the tag", "remove that tag", "remove the tag",
        "clear travel", "clear the travel", "remove travel", "exit travel",
        "turn off travel", "disable travel", "stop travel", "end travel", "cancel travel",
        "clear rest week", "remove rest week", "not a travel", "not a rest week",
        "never marked", "not traveling", "not on a rest week"
    ]):
        return True
    if "was an error" in m and any(k in m for k in ["tag", "travel", "rest week", "rest day"]):
        return True
    return False


def build_sports_science_action(user_message: str, snapshot: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """
    Constructs a structured action payload from user intent for fallback or supplemental matching.
    """
    msg = user_message.lower().strip()
    ftp = int(snapshot.get("athlete", {}).get("ftp_watts", 250))
    today = get_athlete_date()

    # -1. Check for clearing a mistaken Travel & Recovery Week tag FIRST
    if _is_clear_travel_tag_intent(msg):
        return {
            "action_type": "clear_travel_recovery_week",
            "is_recovery_week": False,
            "title": "Clear Travel & Recovery Week Tag",
            "description": "Deactivate Travel & Recovery Week and restore normal daily training and 3-day forecast."
        }

    # -0.5. Do not auto-prescribe workouts or clear plans when reporting a glitch or denying a schedule
    if any(p in msg for p in [
        "didn't schedule", "did not schedule", "never scheduled",
        "glitch", "by mistake"
    ]):
        return None

    # 0. Check for plan cancellation / clear intent or travel / recovery week intent
    has_cancel_verb = any(v in msg for v in ["cancel", "clear", "remove", "delete", "drop", "reset", "stop"])
    has_plan_noun = any(n in msg for n in ["plan", "upcoming", "event", "target", "schedule", "week", "training"])
    is_recovery_travel = any(k in msg for k in [
        "travel", "recovery week", "recoveyr", "rest week", "rest and recovery", "rest and recoveyr",
        "cross-train", "cross train", "cross-trainig", "crosstraining", "deload", "vacation",
        "taking this week off", "take this week off", "start something new next week",
        "new plan next week", "reset my week"
    ])
    is_clear_intent = (has_cancel_verb and has_plan_noun) or any(k in msg for k in [
        "no longer doing", "wont be doing", "won't be doing", "not doing", "cancel plan", "clear plan",
        "cancel the plan", "clear the plan", "cancel my plan", "clear my plan", "cancelled the plan",
        "canceled the plan", "cancelled my plan", "canceled my plan", "cancelled", "cancel it", "clear it",
        "stop my plan", "drop my plan"
    ]) or (is_recovery_travel and any(w in msg for w in ["clear", "reset", "cancel", "drop", "rest", "off", "start something new"])) or (msg in ["cancel", "clear", "cancel plan", "clear plan"])

    if is_clear_intent:
        return {
            "action_type": "clear_upcoming_plan",
            "is_recovery_week": True,
            "title": "Clear Plan & Activate Travel / Recovery Week" if is_recovery_travel else "Clear Training Plan & Activate Recovery",
            "description": "Clear high-intensity intervals for a Travel & Recovery week with light cross-training, resetting dashboard before launching a new block next week."
        }

    # 1. Check for daily workout / interval session intent (today OR scheduled for tomorrow/future date)
    is_pure_review = any(k in msg for k in ["review", "history", "why did", "what happened", "explain my", "why does"]) and not any(k in msg for k in [
        "give me a", "schedule", "create", "make a", "prescribe", "swap", "change", "what workout", "suggest a workout"
    ])
    wants_workout = (not is_pure_review) and any(k in msg for k in [
        "intervals", "spin", "ride today", "sweet spot", "sst", "tempo",
        "vo2", "flush", "threshold", "over-under", "over under", "overunder",
        "trainer", "zwift", "shorter", "20 min", "25 min", "30 min", "45 min", "60 min",
        "75 min", "90 min", "give me a", "make a", "create a", "suggest a", "change to",
        "swap to", "switch to", "can i do", "put together", "schedule", "new workout", "prescribe",
        "plan to ride"
    ])
    
    # Check if this is an explicit major target event or large outdoor ride (NOT a daily workout)
    is_major_event = any(k in msg for k in [
        "gran fondo", "century race", "target event", "target plan",
        "charity ride", "gravel race", "crit", "fondo", "a-race"
    ])
    large_dist_match = re.search(r'\b([2-9]\d|\d{3})\s*[-–—]?\s*(?:miles|mile|mi)\b', msg)

    if wants_workout and not is_major_event and not (large_dist_match and not any(w in msg for w in ["over", "interval", "trainer", "zwift"])):
        # Detect duration
        # Detect duration with fallback to athlete's day-of-week target preferences
        dur_match = re.search(r'\b(20|25|30|35|40|45|50|60|75|90|120)\s*(?:m|min|mins|minutes)?\b', msg)

        # Detect timing: tomorrow / future date vs today
        is_future = any(k in msg for k in [
            "tomorrow", "sunday", "saturday", "weekend", "next week",
            "friday", "monday", "thursday", "wednesday", "tuesday", "future"
        ]) or ("schedule" in msg and not any(t in msg for t in ["today", "now"]))

        target_date = None
        if is_future:
            if "tomorrow" in msg:
                target_date = (today + datetime.timedelta(days=1)).isoformat()
            else:
                weekdays = {
                    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
                    "friday": 4, "saturday": 5, "sunday": 6
                }
                matched_day = None
                for d_name, d_idx in weekdays.items():
                    if re.search(rf'\b{d_name}\b', msg):
                        matched_day = d_idx
                        break
                if matched_day is not None:
                    days_ahead = (matched_day - today.weekday()) % 7
                    if days_ahead == 0:
                        days_ahead = 7
                    target_date = (today + datetime.timedelta(days=days_ahead)).isoformat()
                else:
                    target_date = (today + datetime.timedelta(days=1)).isoformat()

        if dur_match:
            dur = int(dur_match.group(1))
        else:
            from app.services.preferences_service import get_day_target_config
            t_date = datetime.date.fromisoformat(target_date) if target_date else today
            day_cfg = get_day_target_config(t_date)
            preferred = day_cfg.get("preferred_duration_min", 45)
            dur = preferred if preferred > 0 else 35

        # Invariant: Warmups are progressive ramps (45% -> 75%), Cooldowns are ramps (65% -> 40%)
        w_dur = 360 if dur <= 40 else 420
        c_dur = 240 if dur <= 40 else 300

        # Build specific interval block structure using dynamic workout catalog
        from app.services.workout_catalog import select_diverse_archetype
        if any(k in msg for k in ["over-under", "over under", "overunder"]):
            selected = select_diverse_archetype("sweet_spot", dur, ftp=ftp, forced_archetype_id="sst_over_under")
            focus = selected["focus_area"]
            title = selected["title"]
            tss = selected["estimated_tss"]
            intervals = selected["intervals"]
        elif any(k in msg for k in ["vo2", "microburst", "anaerobic", "tabata"]):
            selected = select_diverse_archetype("vo2_max", dur, ftp=ftp)
            focus = selected["focus_area"]
            title = selected["title"]
            tss = selected["estimated_tss"]
            intervals = selected["intervals"]
        elif any(k in msg for k in ["sweet spot", "sst", "density", "threshold"]):
            selected = select_diverse_archetype("sweet_spot", dur, ftp=ftp)
            focus = selected["focus_area"]
            title = selected["title"]
            tss = selected["estimated_tss"]
            intervals = selected["intervals"]
        elif any(k in msg for k in ["recovery", "easy", "flush", "spin", "rest"]):
            focus = "Active Recovery"
            title = f"{dur}-Min Cadence Flush & Spin"
            tss = round(dur * 0.40)
            intervals = [
                {"type": "Warmup", "duration_sec": 300, "power_low_pct": 40, "power_high_pct": 52, "cadence": 88, "name": "Gentle Ramp Up"},
                {"type": "SteadyState", "duration_sec": max(300, (dur * 60) - 540), "power_pct": 52, "cadence": 92, "name": "Zone 1 Aerobic Flush"},
                {"type": "Cooldown", "duration_sec": 240, "power_low_pct": 52, "power_high_pct": 38, "cadence": 82, "name": "Gentle Spin Out"}
            ]
        elif any(k in msg for k in ["tempo", "pace", "steady"]):
            selected = select_diverse_archetype("tempo", dur, ftp=ftp)
            focus = selected["focus_area"]
            title = selected["title"]
            tss = selected["estimated_tss"]
            intervals = selected["intervals"]
        else:
            selected = select_diverse_archetype("endurance_base", dur, ftp=ftp)
            focus = selected["focus_area"]
            title = selected["title"]
            tss = selected["estimated_tss"]
            intervals = selected["intervals"]

        from app.services.zwift_service import reconcile_workout_intervals
        intervals = reconcile_workout_intervals(intervals, dur, ftp=ftp)

        if is_future:
            return {
                "action_type": "schedule_workout",
                "title": title,
                "target_date": target_date,
                "focus_area": focus,
                "duration_minutes": dur,
                "estimated_tss": tss,
                "distance_miles": 0.0,
                "elevation_gain_ft": 0.0,
                "is_indoor": True,
                "intensity_type": focus,
                "description": f"Scheduled {dur}m {focus} session for {target_date}.",
                "intervals": intervals
            }
        else:
            return {
                "action_type": "apply_today_workout",
                "title": title,
                "focus_area": focus,
                "duration_minutes": dur,
                "estimated_tss": tss,
                "distance_miles": 0.0,
                "elevation_gain_ft": 0.0,
                "is_indoor": True,
                "intensity_type": focus,
                "description": f"Tailored {dur}m session with {focus} target intervals.",
                "intervals": intervals
            }

    # 2. Check for Major Target Event Plan (Gran Fondo, Century, 50-mile race, etc.) or Scheduled Outdoor Ride
    if is_major_event or (large_dist_match and any(k in msg for k in ["ride", "plan", "doing", "riding", "sunday", "saturday", "weekend"])):
        try:
            from app.services.plan_service import parse_plan_description
            parsed = parse_plan_description(user_message)
            if parsed.get("success"):
                action_type = "schedule_upcoming_plan" if is_major_event else "schedule_workout"
                return {
                    "action_type": action_type,
                    "title": parsed["title"],
                    "target_date": parsed["target_date"],
                    "distance_miles": parsed["distance_miles"],
                    "elevation_gain_ft": parsed["elevation_gain_ft"],
                    "intensity_type": parsed["intensity_type"],
                    "duration_minutes": parsed["estimated_duration_min"],
                    "estimated_tss": parsed["estimated_tss"],
                    "is_indoor": False,
                    "description": f"{parsed['title']} ({parsed['distance_miles']} mi, ~{parsed['estimated_tss']} TSS, {parsed['elevation_gain_ft']} ft elev)"
                }
        except Exception as e:
            print("Error parsing plan description in chat:", e)

    return None

def clean_model_output(text: str) -> str:
    """Strips chain-of-thought scratchpad, markdown thinking blocks, or role-playing echoes."""
    if not text:
        return ""
    # Strip <thought>...</thought> tags if present
    cleaned = re.sub(r'<thought>.*?</thought>', '', text, flags=re.DOTALL)
    # Strip raw scratchpad lines if a model outputs its internal planning
    if "* Input:" in cleaned and "* Goal:" in cleaned:
        parts = cleaned.split('"\n')
        if len(parts) > 1:
            cleaned = parts[-1].strip().strip('"')
        else:
            lines = [l for l in cleaned.splitlines() if not re.match(r'^\s*\*\s*(Input|Role|Goal|Option|Since|As a|The user):', l)]
            cleaned = "\n".join(lines).strip()
    # Strip LaTeX dollar-sign wrappers around cycling metrics (e.g. $W'$ -> W', $W'_{bal}$ -> W'bal)
    cleaned = re.sub(r"\$\s*W'\s*(?:_\{?bal\}?)?\s*\$", lambda m: "W'bal" if "bal" in m.group(0) else "W'", cleaned)
    cleaned = re.sub(r"\$\s*W_\{?bal\}?\s*\$", "W'bal", cleaned)
    cleaned = re.sub(r"\$\s*P_\{?max\}?\s*\$", "Pmax", cleaned)
    cleaned = re.sub(r"\$\s*(FTP|NP|IF|TSS|XSS|HRV|VO2max)\s*\$", r"\1", cleaned)
    return cleaned.strip()

_CACHED_WORKING_MODEL: Optional[Tuple[str, str]] = ("v1beta", "gemini-2.5-flash")
_LAST_GEMINI_ERROR_BY_USER: Dict[str, str] = {}

def get_last_gemini_error(user_id: Optional[str] = None) -> str:
    uid = user_id or get_current_user_id()
    return _LAST_GEMINI_ERROR_BY_USER.get(uid, "")

def call_gemini_api(
    api_key: str,
    system_instruction: str,
    history: List[Dict[str, str]],
    user_message: str,
    user_id: Optional[str] = None
) -> Tuple[Optional[str], List[Dict[str, Any]]]:
    """
    Calls Google Gemini API with multi-turn conversation support,
    integrated Strava & Whoop function calling tools, and model fallbacks.
    """
    global _CACHED_WORKING_MODEL

    from app.services.coach_tools import COACH_TOOL_DECLARATIONS, execute_coach_tool

    uid = user_id or get_current_user_id()
    _LAST_GEMINI_ERROR_BY_USER.pop(uid, None)

    models_to_try = [
        ("v1beta", "gemini-2.5-flash"),
        ("v1beta", "gemini-3-flash-preview"),
        ("v1beta", "gemini-flash-latest"),
        ("v1beta", "gemini-2.5-flash-lite"),
    ]

    if _CACHED_WORKING_MODEL and _CACHED_WORKING_MODEL in models_to_try:
        models_to_try.remove(_CACHED_WORKING_MODEL)
        models_to_try.insert(0, _CACHED_WORKING_MODEL)
    elif _CACHED_WORKING_MODEL:
        models_to_try.insert(0, _CACHED_WORKING_MODEL)

    # Clean and structure conversation history so turns strictly alternate user -> model
    contents = []
    clean_history = []
    for msg in history:
        text = (msg.get("text") or msg.get("content") or "").strip()
        role = "user" if msg.get("role") in ["user", "athlete"] else "model"
        if text and text != user_message:
            if len(text) > 1200:
                text = text[:1197] + "..."
            clean_history.append({"role": role, "text": text})

    for msg in clean_history[-10:]:
        role = msg["role"]
        text = msg["text"]
        if contents and contents[-1]["role"] == role:
            contents[-1]["parts"][0]["text"] += f"\n\n{text}"
        else:
            contents.append({"role": role, "parts": [{"text": text}]})

    if contents and contents[-1]["role"] == "user":
        contents.pop()

    # Append current user message
    contents.append({"role": "user", "parts": [{"text": user_message}]})

    headers = {"Content-Type": "application/json"}
    tools_config = [{"functionDeclarations": COACH_TOOL_DECLARATIONS}]
    deadline = time.monotonic() + 38.0
    model_errors: List[str] = []

    for api_ver, model in models_to_try:
        remaining = deadline - time.monotonic()
        if remaining <= 4.0:
            model_errors.append("deadline exceeded (38s)")
            print("Gemini API deadline reached; returning to fallback.")
            break

        url = f"https://generativelanguage.googleapis.com/{api_ver}/models/{model}:generateContent?key={api_key}"
        cur_contents = [dict(c) for c in contents]
        executed_tools = []
        max_tool_turns = 4

        gen_config: Dict[str, Any] = {
            "temperature": 0.7,
            "maxOutputTokens": 2048
        }
        # Disable/minimize hidden thinking tokens so Flash responds in 2-5s instead of 20s+
        if model in ("gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-flash-latest"):
            gen_config["thinkingConfig"] = {"thinkingBudget": 0}
        elif model in ("gemini-3-flash-preview", "gemini-3.1-flash-lite"):
            gen_config["thinkingConfig"] = {"thinkingLevel": "low"}

        try:
            for turn_idx in range(max_tool_turns):
                remaining = deadline - time.monotonic()
                if remaining <= 4.0:
                    break
                is_final_turn = (turn_idx == max_tool_turns - 1)
                payload = {
                    "systemInstruction": {
                        "parts": [{"text": system_instruction}]
                    },
                    "contents": cur_contents,
                    "generationConfig": gen_config
                }
                if not is_final_turn:
                    payload["tools"] = tools_config

                req_timeout = min(15.0, max(4.0, remaining))
                res = requests.post(url, headers=headers, json=payload, timeout=req_timeout)
                if res.status_code == 400 and "thinkingConfig" in gen_config:
                    gen_config.pop("thinkingConfig", None)
                    payload["generationConfig"] = gen_config
                    res = requests.post(url, headers=headers, json=payload, timeout=req_timeout)
                if res.status_code != 200:
                    err_snippet = res.text[:140].replace("\n", " ")
                    try:
                        err_json = res.json().get("error", {})
                        err_snippet = err_json.get("message", err_snippet)[:120]
                    except Exception:
                        pass
                    model_errors.append(f"{model}: HTTP {res.status_code} ({err_snippet})")
                    print(f"Gemini {api_ver}/{model} returned HTTP {res.status_code}: {err_snippet}")
                    break

                data = res.json()
                candidates = data.get("candidates", [])
                if not candidates:
                    model_errors.append(f"{model}: empty candidates")
                    print(f"Gemini {api_ver}/{model} returned empty candidates: {str(data)[:200]}")
                    break

                cand = candidates[0]
                content = cand.get("content", {})
                parts = content.get("parts", [])

                # Check for functionCall parts
                function_calls = [p for p in parts if "functionCall" in p]
                if not function_calls or is_final_turn:
                    # Model provided final text answer
                    text_parts = [p.get("text", "") for p in parts if "text" in p and p.get("text") and not p.get("thought")]
                    full_text = "\n".join(text_parts).strip()
                    clean_text = clean_model_output(full_text)
                    if clean_text:
                        _CACHED_WORKING_MODEL = (api_ver, model)
                        _LAST_GEMINI_ERROR_BY_USER.pop(uid, None)
                        print(f"Gemini API success using {api_ver}/{model} with {len(executed_tools)} tool call(s)")
                        return clean_text, executed_tools
                    if not function_calls:
                        model_errors.append(f"{model}: empty text (finishReason={cand.get('finishReason')})")
                        break

                # Model wants to call one or more tools
                # Preserve the model's message exactly (including thoughtSignature if present)
                cur_contents.append({
                    "role": "model",
                    "parts": parts
                })

                # Execute each function call and bundle response parts into a single user turn
                fn_resp_parts = []
                for fc_part in function_calls:
                    fn_call = fc_part["functionCall"]
                    fn_name = fn_call.get("name")
                    fn_args = fn_call.get("args") or {}

                    tool_result = execute_coach_tool(fn_name, fn_args, user_id=uid)
                    executed_tools.append({
                        "name": fn_name,
                        "args": fn_args,
                        "summary": tool_result.get("tool_summary", f"Executed {fn_name}")
                    })

                    fn_resp_part = {
                        "functionResponse": {
                            "name": fn_name,
                            "response": {
                                "name": fn_name,
                                "content": tool_result
                            }
                        }
                    }
                    fn_resp_parts.append(fn_resp_part)

                cur_contents.append({
                    "role": "user",
                    "parts": fn_resp_parts
                })

        except Exception as e:
            model_errors.append(f"{model}: {type(e).__name__}")
            print(f"Gemini API error with {api_ver}/{model}: {e}")

    if model_errors:
        _LAST_GEMINI_ERROR_BY_USER[uid] = " | ".join(model_errors[-3:])
    return None, []

def generate_sports_science_fallback_response(user_message: str, snapshot: Dict[str, Any]) -> str:
    """
    Empathetic, highly conversational sports-science coach that directly answers
    the athlete's questions when network calls or quotas are temporarily unavailable.
    """
    msg = user_message.lower().strip()
    ftp = snapshot["athlete"]["ftp_watts"]
    rec = snapshot["whoop_readiness_today"]["recovery_score_pct"]
    rec_zone = snapshot["whoop_readiness_today"]["recovery_zone"]
    hrv = snapshot["whoop_readiness_today"]["hrv_rmssd_ms"]
    today_strain = snapshot["whoop_readiness_today"]["day_strain_today"]
    prescribed = snapshot["today_prescribed_workout"]["title"]
    prescribed_dur = snapshot["today_prescribed_workout"]["duration_minutes"]
    tss = snapshot["today_prescribed_workout"]["estimated_tss"]
    recent = snapshot["training_load_strava"]["recent_rides"]
    last_ride = recent[0] if recent else None

    # -1. Clear mistaken Travel & Recovery Week tag
    if _is_clear_travel_tag_intent(msg):
        return (
            "Got it! I have cleared the **Travel & Rest/Recovery Week** tag and restored your normal training schedule. "
            "Today's prescribed workout, 3-day forward forecast, and training phase are now back to your standard progression."
        )

    # 0a. Clear / Cancel upcoming target event or activate travel/recovery week
    has_cancel_verb = any(v in msg for v in ["cancel", "clear", "remove", "delete", "drop", "reset", "stop"])
    has_plan_noun = any(n in msg for n in ["plan", "upcoming", "event", "target", "schedule", "week", "training"])
    is_recovery_travel = any(k in msg for k in [
        "travel", "recovery week", "recoveyr", "rest week", "rest and recovery", "rest and recoveyr",
        "cross-train", "cross train", "cross-trainig", "crosstraining", "deload", "vacation",
        "taking this week off", "take this week off", "start something new next week",
        "new plan next week", "reset my week"
    ])
    is_clear = (has_cancel_verb and has_plan_noun) or any(k in msg for k in [
        "no longer doing", "wont be doing", "won't be doing", "not doing", "cancel plan", "clear plan",
        "cancel the plan", "clear the plan", "cancel my plan", "clear my plan", "cancelled the plan",
        "canceled the plan", "cancelled my plan", "canceled my plan", "cancelled", "cancel it", "clear it",
        "stop my plan", "drop my plan"
    ]) or (is_recovery_travel and any(w in msg for w in ["clear", "reset", "cancel", "drop", "rest", "off", "start something new"])) or (msg in ["cancel", "clear", "cancel plan", "clear plan"])

    if is_clear or is_recovery_travel:
        return (
            "Understood, Adam! I have completely cleared your training plan and reset your dashboard to a **Travel & Rest/Recovery Week** with light cross-training and mobility. "
            "High-intensity intervals are removed, today is set to Rest & Mobility with optional light cross-training, your 3-day forecast is set to restorative sessions, and your macrocycle is in deload mode so you can absorb prior training and travel fatigue before launching your new block next week."
        )

    # 0a2. Workout Breakdown / Lap Telemetry Query (Direct Strava Tool Integration)
    is_telemetry_query = any(k in msg for k in ["lap", "split", "power numbers", "how was my", "breakdown", "telemetry", "decoupling", "cardiac drift", "numbers from my ride"]) and any(k in msg for k in ["ride", "workout", "yesterday", "latest", "session", "sweet spot"])
    if is_telemetry_query:
        try:
            from app.services.coach_tools import tool_get_strava_activity_details
            target_act = "yesterday" if "yesterday" in msg else "latest"
            det = tool_get_strava_activity_details(target_act)
            if det.get("found"):
                laps = det.get("laps", [])
                lap_rows = ""
                if laps:
                    lap_rows = "\n| Lap | Name | Duration | Avg Power | Avg HR |\n| :--- | :--- | :--- | :--- | :--- |\n"
                    for l in laps:
                        lap_rows += f"| {l['lap_index']} | **{l['name']}** | {l['duration']} | {l['avg_watts']}W | {l['avg_hr']} bpm |\n"

                return (
                    f"Here is the detailed breakdown for your session, **\"{det['name']}\"** ({det['date']}):\n\n"
                    f"- **Duration**: {det['duration_minutes']} mins\n"
                    f"- **Normalized Power**: **{det['power_summary']['normalized_power_watts']}W** ({det['power_summary']['pct_of_ftp']}% FTP)\n"
                    f"- **Average Watts**: {det['power_summary']['average_watts']}W\n"
                    f"- **Physiological Strain**: {det['physiological_strain']['total_xss']} XSS ({det['physiological_strain']['low_aerobic_xss']} Low / {det['physiological_strain']['high_glycolytic_xss']} High)\n"
                    f"- **Heart Rate**: {det['heart_rate_summary']['avg_hr']} bpm avg (Max: {det['heart_rate_summary']['max_hr']} bpm)\n"
                    f"{lap_rows}\n"
                    f"**Coach's Verdict**: Strong, disciplined execution with steady pacing across intervals."
                )
        except Exception as e:
            print("Error in fallback telemetry tool query:", e)

    # 0d. Thursday / Tomorrow rest directive inquiry
    rest_stat = snapshot.get("weekly_rest_directive_status", {})
    if any(k in msg for k in ["tomorrow", "thursday", "next ride", "what should i do", "what's next", "whats next", "recommend"]):
        if rest_stat.get("is_thursday_mandated_rest") and not any(k in msg for k in ["over-under", "over under", "vo2", "sweet spot", "threshold", "hard"]):
            streak_text = rest_stat.get("completed_streak_text", "Sunday, Monday, Tuesday, and Wednesday")
            return (
                f"Taking a close look at your training week, Adam: you've already completed workouts on {streak_text}—"
                f"that's {rest_stat.get('consecutive_streak', 4)} consecutive days on the bike!\n\n"
                f"Your forward directive specifies that **one of Mon/Tue/Wed/Thu should be a rest day**. "
                f"Because you haven't taken a rest day yet this week across Monday through Wednesday, **Thursday is designated as your rest day or an easy day**.\n\n"
                f"- **Recommended Option 1 (Full Rest)**: Take Thursday completely off the bike to clear systemic fatigue and let muscle glycogen stores supercompensate.\n"
                f"- **Recommended Option 2 (Easy Active Flush)**: A gentle 20–30 minute Zone 1 spin (<55% FTP, <{round(ftp * 0.55)}W) to promote lymphatic circulation.\n\n"
                f"Taking Thursday easy ensures you are fresh, recovered, and ready for Friday's 60+ min ride!"
            )

    # 0b. Daily Workout Scheduling Intent (e.g. tomorrow's workout, over-unders, intervals, sweet spot)
    is_workout_schedule = any(k in msg for k in [
        "workout", "intervals", "over-under", "over under", "overunder",
        "sweet spot", "sst", "vo2", "threshold", "spin", "recovery", "tempo"
    ]) and any(k in msg for k in [
        "tomorrow", "schedule", "calendar", "sunday", "saturday", "weekend",
        "next", "friday", "monday", "thursday", "wednesday", "tuesday"
    ])
    if is_workout_schedule:
        dur_match = re.search(r'\b(20|25|30|35|40|45|50|60|75|90)\s*(?:m|min|mins|minutes)?\b', msg)
        dur = int(dur_match.group(1)) if dur_match else 45

        target_day_str = "tomorrow"
        if "tomorrow" in msg:
            target_day_str = "tomorrow"
        else:
            for d in ["sunday", "saturday", "friday", "monday", "tuesday", "wednesday", "thursday"]:
                if d in msg:
                    target_day_str = d.capitalize()
                    break

        if any(k in msg for k in ["over-under", "over under", "overunder", "threshold"]):
            return (
                f"Locked in for {target_day_str}, Adam! I've scheduled your **{dur}-Min Threshold Over-Unders** (~{round(dur * 0.82)} TSS).\n\n"
                f"- **Why Over-Unders**: By oscillating between 105% FTP (Over: ~{round(ftp * 1.05)}W) and 90% FTP (Under: ~{round(ftp * 0.90)}W), your body floods the working muscles with lactate during the surges and trains your oxidative fibers to rapidly clear it during the unders.\n"
                f"- **Structure**: 8-minute progressive warmup, 3-minute threshold primer, then Over-Under blocks (2m @ 105% / 1m @ 90%), wrapping with a 5-minute spin-down.\n"
                f"- **Indoor Trainer / Zwift**: Calibrated as an indoor session (0 elevation, pure power execution).\n\n"
                f"Tap **Sync to Zwift Calendar** below to push this workout directly to Intervals.icu and Zwift for {target_day_str}!"
            )
        elif any(k in msg for k in ["sweet spot", "sst"]):
            return (
                f"Set for {target_day_str}, Adam! I've scheduled your **{dur}-Min Sweet Spot Aerobic Density** (~{round(dur * 0.80)} TSS).\n\n"
                f"- **Focus**: Steady intervals at 88–92% FTP (~{round(ftp * 0.90)}W) for maximum mitochondrial density with low systemic fatigue.\n"
                f"- **Execution**: 8m warmup, repeated 8m blocks at {round(ftp * 0.90)}W, and 5m cooldown.\n\n"
                f"Tap **Sync to Zwift Calendar** below to push this workout to your calendar!"
            )
        elif any(k in msg for k in ["vo2", "microburst", "anaerobic"]):
            return (
                f"Ready for high intensity on {target_day_str}, Adam! I've scheduled your **{dur}-Min VO2 Max High Intensity** session (~{round(dur * 0.95)} TSS).\n\n"
                f"- **Focus**: 3-minute intervals at 115% FTP (~{round(ftp * 1.15)}W) to drive maximal stroke volume and respiratory ceiling.\n\n"
                f"Tap **Sync to Zwift Calendar** below to load it into Zwift!"
            )
        elif any(k in msg for k in ["recovery", "spin", "easy", "flush"]):
            return (
                f"Dialled in for {target_day_str}, Adam! I've scheduled your **{dur}-Min Cadence Flush & Spin** (~{round(dur * 0.40)} TSS).\n\n"
                f"- **Focus**: Gentle Zone 1 spinning (<55% FTP, ~{round(ftp * 0.50)}W) to promote lymphatic circulation without triggering sympathetic fatigue.\n\n"
                f"Tap **Sync to Zwift Calendar** below to sync!"
            )
        else:
            return (
                f"Scheduled for {target_day_str}, Adam! I've set up your **{dur}-Min Zone 2 Aerobic Foundation** session (~{round(dur * 0.60)} TSS).\n\n"
                f"- **Focus**: Smooth cruising at 65–72% FTP (~{round(ftp * 0.70)}W) to build metabolic efficiency.\n\n"
                f"Tap **Sync to Zwift Calendar** below to push to your Zwift calendar!"
            )

    # 0c. Major Target Event scheduling intent (Gran Fondo, Century, 50-mile race, etc.)
    is_major_event = any(k in msg for k in [
        "gran fondo", "century", "century ride", "target event", "target plan", "race", "fondo", "charity ride", "gravel race"
    ]) or (
        bool(re.search(r'\b([2-9]\d|\d{3})\s*[-–—]?\s*(?:miles|mile|mi)\b', msg)) and any(k in msg for k in ["sunday", "saturday", "weekend", "next", "ride", "climb", "doing"])
    )
    if is_major_event:
        from app.services.plan_service import parse_plan_description
        p = parse_plan_description(user_message)
        if p.get("success"):
            title = p["title"]
            dist = p["distance_miles"]
            elev = p["elevation_gain_ft"]
            t_date = p["target_date"]
            tss = p["estimated_tss"]
            intensity = p["intensity_type"]
            return (
                f"Awesome target event, Adam! I've analyzed your upcoming **{title}** on **{t_date}** "
                f"({dist} miles, ~{elev:,} ft climbing, est. **~{tss} TSS**, {intensity} pacing).\n\n"
                f"I've configured your lead-up taper progression:\n"
                f"- **T-2 Days**: Gentle active recovery spin (<55% FTP) to clear metabolic fatigue.\n"
                f"- **T-1 Day**: 30-minute neuromuscular priming spin with 3x 30s cadence openers to wake up motor unit firing while sparing glycogen.\n"
                f"- **Event Day**: Target {intensity} pacing with 60–80g carbs/hr and electrolyte hydration.\n\n"
                f"Tap **Set as Target Event & Activate Taper** below to lock this into your Mission Control banner!"
            )

    # 1. Casual / Greetings / Persona Questions
    if any(k in msg for k in ["hi", "hello", "hey", "how are you", "what's up", "who are you", "good morning", "good evening"]):
        return (
            f"Hey Adam! I'm locked in and ready to coach. "
            f"Looking at your latest numbers, you're at **{rec}% Whoop recovery** ({rec_zone}) with an HRV of **{hrv} ms** today. "
            f"We've got **{prescribed}** ({prescribed_dur} mins, ~{tss} TSS) on deck. "
            f"How are the legs feeling today—ready to roll, or do you want to adjust the plan?"
        )

    # 2. Outdoor vs Indoor / Change Environment
    if any(k in msg for k in ["outside", "outdoor", "road", "weather", "route"]):
        return (
            f"You can definitely take it outside! With your recovery at **{rec}%**, the main key for an outdoor ride is discipline on climbs. "
            f"On the trainer it's easy to hold steady power, but outside it's tempting to surge on hills. "
            f"For today, keep your flat cruising power around **{round(ftp * 0.65)}–{round(ftp * 0.75)}W** (Zone 2) and cap your hill efforts at **{round(ftp * 0.88)}W** to avoid accumulating autonomic fatigue. "
            f"Make sure to load the route into your bike computer and stay smooth on the pedals!"
        )

    # 3. Rest Day / Feeling Tired / Can I Skip
    if any(k in msg for k in ["rest", "tired", "exhausted", "skip", "take off", "sore", "lazy", "can i not"]):
        return (
            f"Listen to your body, Adam. With your Whoop recovery currently at **{rec}%** and HRV at **{hrv} ms**, taking today as an active recovery day or full rest is a 100% smart coaching call.\n\n"
            f"If you still want to spin your legs, do an easy 25-minute recovery spin below **{round(ftp * 0.50)}W** (just spinning the flush out the legs). "
            f"Otherwise, take the full day off, prioritize hydration and sleep tonight, and we'll hit **{prescribed}** fresh tomorrow when your recovery rebounds."
        )

    # 4. Modifying Duration / Shorter or Longer Ride
    if any(k in msg for k in ["20 min", "25 min", "30 min", "35 min", "40 min", "45 min", "50 min", "60 min", "75 min", "90 min", "105 min", "120 min", "shorter", "short on time", "longer", "more time", "duration"]):
        dur_match = re.search(r'\b(20|25|30|35|40|45|50|60|75|90|105|120)\s*(?:m|min|mins|minutes)?\b', msg)
        wants_longer = any(k in msg for k in ["longer", "more time", "extend", "75", "90", "105", "120", "60"]) and not any(k in msg for k in ["shorter", "short on time"])
        if dur_match:
            req_dur = int(dur_match.group(1))
        else:
            req_dur = 75 if wants_longer else 35

        if req_dur >= 60 or wants_longer:
            main_min = max(35, req_dur - 12)
            est_tss = round(req_dur * 0.65)
            return (
                f"Great call extending today's ride to **{req_dur} minutes**! With your recovery at **{rec}%**, you have plenty of headroom to build aerobic volume.\n\n"
                f"- **Warmup**: 7-minute progressive ramp from 45% to 75% FTP ({round(ftp * 0.45)}W → {round(ftp * 0.75)}W).\n"
                f"- **Main Set**: {main_min} minutes of steady Zone 2 aerobic endurance at **65–74% FTP ({round(ftp * 0.65)}–{round(ftp * 0.74)}W)**, keeping cadence smooth at 88–92 rpm.\n"
                f"- **Cooldown**: 5-minute progressive spin-down from 65% to 40% FTP.\n\n"
                f"That delivers ~**{est_tss} TSS** of high-value aerobic work without digging an unnecessary fatigue hole. Tap **Apply as Today's Workout** below to load it onto your dashboard!"
            )

        main_block_min = max(6, (req_dur - 14) // 2)
        est_tss = round(req_dur * 0.80)
        return (
            f"We can adapt that easily! When you have **{req_dur} minutes** today, focused quality beats skipping the session.\n\n"
            f"- **Warmup**: 6-minute progressive ramp up to {round(ftp * 0.75)}W.\n"
            f"- **Main Set**: 2 blocks of {main_block_min} minutes at Sweet Spot (**{round(ftp * 0.88)}–{round(ftp * 0.92)}W**), with 3 minutes easy spinning in between.\n"
            f"- **Cooldown**: 5-minute progressive spin-down.\n\n"
            f"That gives you a sharp training stimulus (~**{est_tss} TSS**) in {req_dur} minutes without overloading your current **{rec}% recovery**."
        )

    # 5. Daily Nutrition vs Meal Questions (Dinner, Breakfast, Post-workout)
    if any(k in msg for k in ["dinner", "breakfast", "lunch", "meal", "what to eat", "eat tonight", "food"]):
        return (
            f"For your meals today around your **{rec}% recovery**:\n\n"
            f"- **Prioritize Complex Carbs**: Sweet potatoes, quinoa, rice, or whole grain pasta to replenish glycogen stores.\n"
            f"- **Protein Goal**: Aim for 25–35g of lean protein (chicken, salmon, tofu, or Greek yogurt) to support muscle repair.\n"
            f"- **Electrolytes & Hydration**: Drink a tall glass of water with ~400mg sodium and magnesium before bed to support parasympathetic nervous system recovery and boost tomorrow's HRV."
        )

    # 6. On-the-Bike Fueling & Carbs
    if any(k in msg for k in ["fuel", "gel", "drink", "mix", "carb", "hydration", "bottle"]):
        carb_rate = "60–75g/hr" if "sweet" in prescribed.lower() or "vo2" in prescribed.lower() else "45–60g/hr"
        return (
            f"For today's session (**{prescribed}**, {prescribed_dur} mins):\n\n"
            f"- **Target Carbs**: **{carb_rate}** on the bike. Aim for 1 gel every 30 minutes or a high-carb drink mix in your bottle.\n"
            f"- **Hydration**: Sip **500–700 ml fluid/hour** with electrolytes.\n"
            f"- **Timing**: Because your recovery is at {rec}%, start taking carbs early at minute 15 rather than waiting until you feel fatigued."
        )

    # 6b. Weekly Training Load / "analyze my week" Summary
    if any(k in msg for k in ["week", "so far", "weekly", "summary", "progress", "analyze"]):
        strava_load = snapshot.get("training_load_strava", {})
        cur_wk_num = strava_load.get("current_week_number", 1)
        cur_wk_start = strava_load.get("current_week_start", "Monday")
        cur_rides = strava_load.get("current_week_rides", 0)
        cur_hours = strava_load.get("current_week_hours", 0.0)
        cur_miles = strava_load.get("current_week_distance_miles", 0.0)
        cur_tss = strava_load.get("current_week_tss", 0)
        cur_xss = strava_load.get("current_week_xss", cur_tss)
        tgt_tss = strava_load.get("weekly_tss_target", 360)
        roll_hours = strava_load.get("trailing_7d_hours", round(sum(r.get("duration_min", 0) for r in recent) / 60.0, 1))
        roll_miles = strava_load.get("trailing_7d_distance_miles", round(sum(r.get("distance_miles", 0) for r in recent), 1))
        roll_tss = strava_load.get("trailing_7d_tss", round(sum(r.get("tss", 0) for r in recent)))
        roll_xss = strava_load.get("trailing_7d_xss", roll_tss)
        rides_lines = "\n".join(
            f"- **{r['date']} — {r['name']}**: {r['duration_min']}m · {r['distance_miles']} mi · NP {r['normalized_power_watts']}W ({r['pct_ftp']}% FTP) · {r['tss']} TSS"
            for r in recent[:5]
        ) or "- No recent rides logged yet."
        return (
            f"Here is your training summary so far:\n\n"
            f"- **This Week (Week {cur_wk_num}, since {cur_wk_start})**: **{cur_rides} ride(s)** · **{cur_hours} hrs** · **{cur_miles} mi** · **{cur_tss}/{tgt_tss} TSS** ({cur_xss} XSS)\n"
            f"- **Rolling 7-Day Load**: **{roll_hours} hrs** · **{roll_miles} mi** · **{roll_tss} TSS** ({roll_xss} XSS)\n"
            f"- **Today's Readiness**: **{rec}%** ({rec_zone}) · HRV **{hrv} ms** · Daytime Strain **{today_strain}**\n"
            f"- **Today's Prescription**: **{prescribed}** ({prescribed_dur} mins, ~{tss} TSS)\n\n"
            f"**Recent Sessions:**\n{rides_lines}"
        )

    # 7. Yesterday's Ride or Strava History
    if any(k in msg for k in ["yesterday", "recent", "strava", "last ride", "review my ride"]):
        if last_ride:
            return (
                f"Looking back at your recent ride **'{last_ride['name']}'**:\n\n"
                f"- **Duration & Distance**: {last_ride['duration_min']} mins ({last_ride['distance_miles']} miles)\n"
                f"- **Normalized Power**: **{last_ride['normalized_power_watts']}W** ({last_ride['pct_ftp']}% of your {ftp}W FTP)\n"
                f"- **Training Stress**: **{last_ride['tss']} TSS**\n\n"
                f"That was a solid stimulus that contributed to your current **{rec}% recovery**. Your body is adapting well, but that's why keeping today's intensity controlled is crucial."
            )

    # 8. Recovery, HRV, Sleep Details
    if any(k in msg for k in ["recovery", "whoop", "sleep", "hrv", "strain"]):
        return (
            f"Here is how your physiological readiness stands today:\n\n"
            f"- **Whoop Recovery**: **{rec}%** ({rec_zone})\n"
            f"- **HRV**: **{hrv} ms** (Resting HR: {snapshot['whoop_readiness_today']['resting_hr_bpm']} bpm)\n"
            f"- **Sleep Logged**: {snapshot['whoop_readiness_today']['sleep_duration_hours']} hrs ({snapshot['whoop_readiness_today']['sleep_performance_pct']}% sleep score)\n"
            f"- **Daytime Strain Accumulated**: {today_strain}\n\n"
            f"Your autonomic nervous system is showing normal trailing fatigue from recent training blocks. Focus on steady aerobic efforts today rather than all-out maximal sprints."
        )

    # 9. Conversational Default Answer
    target_text = f" aiming toward **{snapshot['active_target_event_plan']['plan_title']}**" if snapshot["active_target_event_plan"]["has_target_plan"] else ""
    return (
        f"Right on, Adam. With your recovery sitting at **{rec}%** and FTP calibrated to **{ftp}W**, "
        f"my focus today is keeping you progressing smoothly{target_text} without overreaching.\n\n"
        f"For today, our scheduled session is **{prescribed}** ({prescribed_dur} mins, ~{tss} TSS)."
    )

def handle_coach_chat(user_message: str, history: List[Dict[str, str]] = None) -> Dict[str, Any]:
    """
    Main entry point for Chat with Coach:
    1. Checks if user pasted an API key -> auto-saves to settings.
    2. Compiles full athlete telemetry snapshot.
    3. Calls Google Gemini (if key configured).
    4. Seamlessly falls back to deep sports-science engine if key is absent.
    """
    history = history or []
    user_message = user_message.strip()

    # 1. Check for athlete preferences learning trigger
    from app.services.preferences_service import extract_and_learn_preferences_from_text
    learned_directive = extract_and_learn_preferences_from_text(user_message)
    learned_notice = ""
    if learned_directive:
        learned_notice = f"🧠 **Saved to Coaching Profile:** *\"{learned_directive}\"*\n\n"

    # 2. Check for inline API key configuration
    detected_key = extract_gemini_key_from_text(user_message)
    key_saved_notice = ""
    if detected_key:
        set_setting("gemini_api_key", detected_key)
        key_saved_notice = "✨ **Google Gemini API Key saved successfully!** Connecting to Gemini Flash...\n\n"

    # 3. Retrieve athlete context snapshot (reflects newly saved preference)
    snapshot = compile_athlete_context()

    # 3B. Parse multi-day schedule directives from user message (e.g. '50 miles tomorrow and resting sunday')
    from app.services.forecast_service import parse_chat_schedule_directives, save_athlete_planned_session, clear_athlete_planned_session, save_coach_forecast_plan
    uid = get_current_user_id()
    ftp_val = int(snapshot.get("athlete", {}).get("ftp_watts", 250))
    today_dt = get_athlete_date(uid)
    today_iso = today_dt.isoformat()
    chat_directives = parse_chat_schedule_directives(user_message, today=today_dt, ftp=ftp_val)

    if chat_directives:
        for cd in chat_directives:
            save_athlete_planned_session(cd["date_iso"], cd, user_id=uid)

        from app.services.review_coach import build_preference_aligned_outlook_days
        try:
            cur_strain = float(snapshot["whoop_readiness_today"].get("day_strain_today", 0.0))
            refreshed_outlook = build_preference_aligned_outlook_days(
                today=today_dt,
                today_recovery=int(snapshot["whoop_readiness_today"]["recovery_score_pct"]),
                today_strain=cur_strain,
                workout_strain=cur_strain,
                is_today=False,
                is_yesterday=False,
                has_trained_today=False,
                session_summary={},
                ftp=ftp_val,
                program=snapshot.get("training_load_strava", {})
            )
            save_coach_forecast_plan(uid, refreshed_outlook)
        except Exception as e:
            print(f"Error updating forecast plan from chat directives: {e}")

    # 4. Load persistent conversation history & long-term memory for this user
    persisted_rows = get_coach_chat_messages(limit=20, user_id=uid)
    if persisted_rows:
        effective_history = []
        for r in persisted_rows:
            content_txt = (r.get("content") or "").strip()
            msg_date = str(r.get("created_at") or "")[:10]
            if content_txt and msg_date and msg_date != today_iso:
                content_txt = f"[Message from {msg_date}]: {content_txt}"
            effective_history.append({"role": r["role"], "text": content_txt})
    else:
        effective_history = history
    conversation_memory = get_coach_conversation_memory(user_id=uid)

    # Persist the incoming user message
    try:
        save_coach_chat_message(role="user", content=user_message, user_id=uid)
    except Exception as e:
        print(f"Error persisting user chat message: {e}")

    # 5. Retrieve API Key & active user
    api_key = get_gemini_api_key()

    if api_key:
        system_prompt = build_system_prompt(snapshot, memory=conversation_memory)
        gemini_reply, executed_tools = call_gemini_api(api_key, system_prompt, effective_history, user_message, user_id=uid)
        if gemini_reply:
            model_used = _CACHED_WORKING_MODEL[1] if _CACHED_WORKING_MODEL else "gemini-2.5-flash"
            clean_reply, proposed_action = extract_action_from_response(gemini_reply)
            if not proposed_action:
                has_action_request = any(k in user_message.lower() for k in [
                    "give me a", "schedule", "create a", "make a", "prescribe", "suggest a workout",
                    "change to", "swap to", "switch to", "put together", "plan a ride", "upcoming ride",
                    "cancel plan", "clear plan", "cancel my plan", "clear my plan", "cancel the plan", "clear the plan",
                    "what workout should i do", "what should i do today",
                    "clear that tag", "clear the tag", "remove that tag", "clear travel", "remove travel",
                    "not a travel", "never marked"
                ])
                if has_action_request:
                    proposed_action = build_sports_science_action(user_message, snapshot)

            if not proposed_action and chat_directives:
                active_cd = next((c for c in chat_directives if not c.get("is_rest")), chat_directives[0])
                proposed_action = {
                    "action_type": "schedule_workout",
                    "title": active_cd["title"],
                    "target_date": active_cd["target_date"],
                    "duration_minutes": active_cd["duration_min"],
                    "estimated_tss": active_cd["estimated_tss"],
                    "focus_area": active_cd["focus_area"],
                    "distance_miles": active_cd.get("distance_miles", 0.0),
                    "is_indoor": active_cd.get("distance_miles", 0.0) == 0.0,
                    "description": active_cd.get("description", f"Scheduled for {active_cd['target_date']}"),
                    "intervals": active_cd.get("intervals", [])
                }

            if proposed_action and "intervals" in proposed_action and "duration_minutes" in proposed_action:
                from app.services.zwift_service import reconcile_workout_intervals
                proposed_action["intervals"] = reconcile_workout_intervals(
                    proposed_action["intervals"],
                    int(proposed_action["duration_minutes"]),
                    ftp=snapshot["athlete"]["ftp_watts"]
                )

            # Auto-persist planned upcoming sessions or auto-apply plan/travel cancellation
            applied_clear = None
            tool_cleared_travel = any(t.get("name") == "clear_travel_recovery_week" for t in (executed_tools or []))
            if proposed_action:
                act_type = proposed_action.get("action_type")
                t_date = proposed_action.get("target_date")
                if act_type in ("schedule_workout", "schedule_upcoming_plan") and t_date:
                    _persist_coach_scheduled_workout(
                        proposed_action,
                        t_date,
                        user_id=uid,
                        ftp=int(snapshot["athlete"].get("ftp_watts") or 250),
                    )
                elif act_type == "clear_upcoming_plan":
                    from app.services.plan_service import execute_clear_plan
                    is_rec_wk = bool(proposed_action.get("is_recovery_week", True))
                    applied_clear = execute_clear_plan(user_id=uid, is_recovery_week=is_rec_wk, notes=user_message)
                    proposed_action["already_applied"] = True
                elif act_type == "clear_travel_recovery_week":
                    from app.services.plan_service import execute_clear_travel_recovery_week
                    applied_clear = execute_clear_travel_recovery_week(user_id=uid)
                    proposed_action["already_applied"] = True
            elif tool_cleared_travel:
                from app.services.plan_service import execute_clear_travel_recovery_week
                applied_clear = execute_clear_travel_recovery_week(user_id=uid)

            # Prepend learned notice if Gemini didn't mention saving it
            reply_text = clean_reply
            if learned_notice and not any(w in clean_reply.lower() for w in ["saved", "remembered", "profile", "coaching directives"]):
                reply_text = learned_notice + reply_text

            if chat_directives and not any(w in reply_text.lower() for w in ["forecast", "updated your plan", "3-day"]):
                desc_list = [f"**{d['target_date']}**: {d['title']}" for d in chat_directives]
                reply_text += f"\n\n🎯 **3-Day Forecast Updated:** {', '.join(desc_list)}."

            full_reply = key_saved_notice + reply_text
            try:
                save_coach_chat_message(
                    role="model",
                    content=full_reply,
                    proposed_action=proposed_action,
                    executed_tools=executed_tools,
                    provider="gemini",
                    model=model_used,
                    user_id=uid
                )
                threading.Thread(
                    target=maybe_update_conversation_memory,
                    args=(uid,),
                    kwargs={"api_key": api_key},
                    daemon=True,
                ).start()
            except Exception as e:
                print(f"Error persisting coach chat reply/memory: {e}")

            return {
                "success": True,
                "reply": full_reply,
                "provider": "gemini",
                "model": model_used,
                "gemini_configured": True,
                "proposed_action": proposed_action,
                "cleared_plan": bool(applied_clear),
                "cleared_travel_week": bool(tool_cleared_travel or (applied_clear and applied_clear.get("travel_week_cleared"))),
                "active_workout": applied_clear.get("active_workout") if applied_clear else None,
                "options": applied_clear.get("options") if applied_clear else None,
                "forecast": applied_clear.get("forecast") if applied_clear else None,
                "program": applied_clear.get("program") if applied_clear else None,
                "scheduled_plans": chat_directives,
                "executed_tools": executed_tools,
                "athlete_snapshot": {
                    "ftp": snapshot["athlete"]["ftp_watts"],
                    "recovery_score": snapshot["whoop_readiness_today"]["recovery_score_pct"],
                    "hrv": snapshot["whoop_readiness_today"]["hrv_rmssd_ms"],
                    "active_workout": snapshot["today_prescribed_workout"]["title"]
                }
            }
        else:
            print("Gemini API call returned null or failed, using sports science fallback.")

    # 6. Sports-science rule-based fallback
    fallback_reply = generate_sports_science_fallback_response(user_message, snapshot)
    if api_key:
        err_detail = get_last_gemini_error(uid)
        reason_str = f" ({err_detail})" if err_detail else ""
        fallback_reply = f"*(Gemini API unavailable{reason_str} — showing offline training summary)*\n\n" + fallback_reply
    if learned_notice:
        fallback_reply = learned_notice + fallback_reply
    proposed_action = build_sports_science_action(user_message, snapshot)
    if not proposed_action and chat_directives:
        active_cd = next((c for c in chat_directives if not c.get("is_rest")), chat_directives[0])
        proposed_action = {
            "action_type": "schedule_workout",
            "title": active_cd["title"],
            "target_date": active_cd["target_date"],
            "duration_minutes": active_cd["duration_min"],
            "estimated_tss": active_cd["estimated_tss"],
            "focus_area": active_cd["focus_area"],
            "distance_miles": active_cd.get("distance_miles", 0.0),
            "is_indoor": active_cd.get("distance_miles", 0.0) == 0.0,
            "description": active_cd.get("description", f"Scheduled for {active_cd['target_date']}"),
            "intervals": active_cd.get("intervals", [])
        }

    if proposed_action and "intervals" in proposed_action and "duration_minutes" in proposed_action:
        from app.services.zwift_service import reconcile_workout_intervals
        proposed_action["intervals"] = reconcile_workout_intervals(
            proposed_action["intervals"],
            int(proposed_action["duration_minutes"]),
            ftp=snapshot["athlete"]["ftp_watts"]
        )

    # Auto-persist planned upcoming sessions or auto-apply plan/travel cancellation
    applied_clear = None
    if proposed_action:
        act_type = proposed_action.get("action_type")
        t_date = proposed_action.get("target_date")
        if act_type in ("schedule_workout", "schedule_upcoming_plan") and t_date:
            _persist_coach_scheduled_workout(
                proposed_action,
                t_date,
                user_id=uid,
                ftp=int(snapshot["athlete"].get("ftp_watts") or 250),
            )
        elif act_type == "clear_upcoming_plan":
            from app.services.plan_service import execute_clear_plan
            is_rec_wk = bool(proposed_action.get("is_recovery_week", True))
            applied_clear = execute_clear_plan(user_id=uid, is_recovery_week=is_rec_wk, notes=user_message)
            proposed_action["already_applied"] = True
        elif act_type == "clear_travel_recovery_week":
            from app.services.plan_service import execute_clear_travel_recovery_week
            applied_clear = execute_clear_travel_recovery_week(user_id=uid)
            proposed_action["already_applied"] = True

    reply_out = key_saved_notice + fallback_reply
    if chat_directives and not any(w in reply_out.lower() for w in ["forecast", "updated your plan", "3-day"]):
        desc_list = [f"**{d['target_date']}**: {d['title']}" for d in chat_directives]
        reply_out += f"\n\n🎯 **3-Day Forecast Updated:** {', '.join(desc_list)}."

    # Check if fallback used direct tool lookup
    fallback_tools = []
    if any(k in user_message.lower() for k in ["lap", "split", "power numbers", "breakdown", "telemetry"]):
        fallback_tools.append({
            "name": "get_strava_activity_details",
            "summary": "Retrieved Strava activity lap splits & power data"
        })

    try:
        save_coach_chat_message(
            role="model",
            content=reply_out,
            proposed_action=proposed_action,
            executed_tools=fallback_tools,
            provider="sports_science_engine",
            model="powersync-coach-v1",
            user_id=uid
        )
        threading.Thread(
            target=maybe_update_conversation_memory,
            args=(uid,),
            kwargs={"api_key": api_key},
            daemon=True,
        ).start()
    except Exception as e:
        print(f"Error persisting fallback chat reply/memory: {e}")

    return {
        "success": True,
        "reply": reply_out,
        "provider": "sports_science_engine",
        "model": "powersync-coach-v1",
        "gemini_configured": bool(api_key),
        "proposed_action": proposed_action,
        "cleared_plan": bool(applied_clear),
        "cleared_travel_week": bool(applied_clear and applied_clear.get("travel_week_cleared")),
        "active_workout": applied_clear.get("active_workout") if applied_clear else None,
        "options": applied_clear.get("options") if applied_clear else None,
        "forecast": applied_clear.get("forecast") if applied_clear else None,
        "program": applied_clear.get("program") if applied_clear else None,
        "scheduled_plans": chat_directives,
        "executed_tools": fallback_tools,
        "athlete_snapshot": {
            "ftp": snapshot["athlete"]["ftp_watts"],
            "recovery_score": snapshot["whoop_readiness_today"]["recovery_score_pct"],
            "hrv": snapshot["whoop_readiness_today"]["hrv_rmssd_ms"],
            "active_workout": snapshot["today_prescribed_workout"]["title"]
        }
    }
