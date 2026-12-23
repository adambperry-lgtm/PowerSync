import datetime
import math
import re
import xml.etree.ElementTree as ET
from typing import Dict, Any, List, Optional, Tuple

from app.database import (
    get_athlete_date,
    get_setting,
    get_db_connection,
    save_target_plan as db_save_target_plan,
    get_active_target_plan as db_get_active_target_plan,
    get_all_target_plans as db_get_all_target_plans,
    delete_target_plan as db_delete_target_plan,
    clear_active_target_plans as db_clear_active_target_plans
)
from app.services.outdoor_coach import (
    decode_polyline,
    sample_coordinates,
    generate_svg_path,
    get_candidate_outdoor_rides
)

def haversine_distance_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calculates great-circle distance between two GPS coordinates in meters."""
    R = 6371000.0 # Earth radius in meters
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return R * c

def parse_gpx_content(gpx_str: str, filename: str = "Uploaded Route") -> Dict[str, Any]:
    """
    Parses GPX XML string. Calculates distance, elevation gain,
    extracts trackpoints, generates SVG path for preview.
    """
    if not gpx_str:
        return {"success": False, "error": "Empty GPX content."}
    if isinstance(gpx_str, (bytes, bytearray)):
        gpx_str = gpx_str.decode("utf-8", errors="replace")
    if len(gpx_str) > 5_000_000:
        return {"success": False, "error": "GPX file exceeds the 5 MB limit."}
    if re.search(r"<!(?:DOCTYPE|ENTITY)\b", gpx_str, re.IGNORECASE):
        return {"success": False, "error": "Unsupported XML declaration in GPX file."}
    
    try:
        # Strip XML namespaces for easier traversal
        clean_xml = re.sub(r'\sxmlns(:\w+)?="[^"]+"', '', gpx_str, count=1)
        root = ET.fromstring(clean_xml)
    except Exception as e:
        return {"success": False, "error": f"Invalid GPX XML format: {str(e)}"}
    
    trkpts = root.findall(".//trkpt")
    if not trkpts:
        trkpts = root.findall(".//rtept") # route points fallback
        
    if not trkpts:
        return {"success": False, "error": "No track points (<trkpt>) found in GPX."}
    
    total_dist_m = 0.0
    total_elev_gain_m = 0.0
    coords = []
    prev_lat = None
    prev_lon = None
    prev_ele = None
    
    for pt in trkpts:
        try:
            lat = float(pt.attrib.get("lat"))
            lon = float(pt.attrib.get("lon"))
            coords.append([round(lat, 5), round(lon, 5)])
            
            ele_elem = pt.find("ele")
            ele = float(ele_elem.text) if ele_elem is not None and ele_elem.text else None
            
            if prev_lat is not None and prev_lon is not None:
                step_dist = haversine_distance_meters(prev_lat, prev_lon, lat, lon)
                total_dist_m += step_dist
                
                if ele is not None and prev_ele is not None and ele > prev_ele:
                    # Threshold small noise (< 0.5m)
                    diff = ele - prev_ele
                    if diff > 0.4:
                        total_elev_gain_m += diff
            
            prev_lat = lat
            prev_lon = lon
            if ele is not None:
                prev_ele = ele
        except Exception:
            continue
            
    if len(coords) < 2:
        return {"success": False, "error": "Insufficient valid coordinate points in GPX."}
        
    distance_miles = round(total_dist_m * 0.000621371, 1)
    elevation_gain_ft = round(total_elev_gain_m * 3.28084)
    
    # Extract route name from GPX <name> tag if available
    name_elem = root.find(".//trk/name") or root.find(".//name")
    route_name = name_elem.text.strip() if name_elem is not None and name_elem.text else filename.replace(".gpx", "")
    
    sampled = sample_coordinates(coords, max_points=140)
    svg_path, _, _ = generate_svg_path(sampled, width=380, height=170, padding=14)
    
    # Estimate ride duration and TSS
    est_duration_min = max(30, round(distance_miles / 17.0 * 60))
    est_tss = max(20, round(est_duration_min * 0.58))
    
    start_lat = coords[0][0] if coords else None
    start_lon = coords[0][1] if coords else None

    return {
        "success": True,
        "title": route_name,
        "distance_miles": distance_miles,
        "elevation_gain_ft": elevation_gain_ft,
        "estimated_duration_min": est_duration_min,
        "estimated_tss": est_tss,
        "point_count": len(coords),
        "svg_path": svg_path,
        "map_points": sampled,
        "route_source": "gpx_upload",
        "start_lat": start_lat,
        "start_lon": start_lon
    }

def parse_plan_description(text: str, default_date: Optional[str] = None) -> Dict[str, Any]:
    """
    Intelligently parses unstructured user input such as:
    'a 50 mile ride on Sunday'
    'planning a 40 mile ride'
    'hard 45 mile group ride with 3,000 ft climbing this Saturday'
    '30 mi easy recovery spin tomorrow'
    Extracts distance, target date, elevation, intensity, and estimates duration & TSS.
    """
    clean_text = text.strip()
    today = get_athlete_date()
    lower = clean_text.lower()
    
    # 0. Check duration in text first
    dur_match = re.search(r'(\d+(?:\.\d+)?)\s*[-–—]?\s*(?:mins|min|minutes|minute|m\b|hours|hour|hrs|hr\b)', clean_text, re.IGNORECASE)
    parsed_duration_min = None
    if dur_match:
        dur_val = float(dur_match.group(1))
        dur_unit = dur_match.group(0).lower()
        if 'h' in dur_unit:
            parsed_duration_min = round(dur_val * 60)
        elif dur_val >= 10:
            parsed_duration_min = round(dur_val)

    # Check if this is an indoor/interval session
    is_indoor_interval = any(k in lower for k in [
        "over-under", "over under", "overunder", "interval", "trainer",
        "zwift", "sweet spot", "vo2", "threshold", "microburst", "tabata"
    ])

    # 1. Parse Distance in Miles
    dist_match = re.search(r'(\d+(?:\.\d+)?)\s*[-–—]?\s*(?:miles|mile|mi|k|km)\b', clean_text, re.IGNORECASE)
    if dist_match:
        val = float(dist_match.group(1))
        # If user typed km, convert to miles
        unit = dist_match.group(0).lower()
        if 'k' in unit and 'm' not in unit:
            distance_miles = round(val * 0.621371, 1)
        else:
            distance_miles = round(val, 1)
    else:
        # Check standalone numbers followed by "on" or words like "50 on sunday"
        num_match = re.search(r'\b(\d{2,3})\b(?=\s*(?:on|this|next|sunday|saturday|friday|monday|tuesday|wednesday|thursday))', clean_text, re.IGNORECASE)
        if num_match:
            distance_miles = float(num_match.group(1))
        elif is_indoor_interval:
            # Indoor trainer / interval sessions do not have outdoor road distance
            distance_miles = 0.0
        elif parsed_duration_min:
            # Realistic distance based on duration (~17.5 mph endurance speed), NEVER hardcoded 40 miles!
            distance_miles = round((parsed_duration_min / 60.0) * 17.5, 1)
        else:
            distance_miles = 25.0

    # 2. Parse Target Date
    target_date = default_date
    date_label = "Upcoming Event"
    explicit_day = False
    
    weekdays = {
        "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
        "friday": 4, "saturday": 5, "sunday": 6
    }
    
    today_weekday = today.weekday() # 0 = Monday, 6 = Sunday
    
    # Check for relative keywords
    if "today" in lower:
        target_date = today.isoformat()
        date_label = "Today"
        explicit_day = True
    elif "tomorrow" in lower:
        target_dt = today + datetime.timedelta(days=1)
        target_date = target_dt.isoformat()
        date_label = "Tomorrow"
        explicit_day = True
    elif "this weekend" in lower or "weekend" in lower:
        days_ahead = (5 - today_weekday) % 7 # Saturday
        if days_ahead == 0 and today_weekday == 5:
            days_ahead = 7
        target_dt = today + datetime.timedelta(days=days_ahead)
        target_date = target_dt.isoformat()
        date_label = target_dt.strftime("%A, %b %-d")
        explicit_day = True
    else:
        matched_weekday = None
        for day_name, day_idx in weekdays.items():
            if re.search(rf'\b{day_name}\b', lower):
                matched_weekday = (day_name, day_idx)
                break
                
        if matched_weekday:
            name, day_idx = matched_weekday
            days_ahead = (day_idx - today_weekday) % 7
            if days_ahead == 0:
                # If today matches and user says that day, schedule for next occurrence (7 days)
                days_ahead = 7
            target_dt = today + datetime.timedelta(days=days_ahead)
            target_date = target_dt.isoformat()
            date_label = target_dt.strftime("%A, %b %-d")
            explicit_day = True
            
    if not target_date:
        if any(k in lower for k in ["replace", "today", "now", "plan to do"]):
            target_date = today.isoformat()
            date_label = "Today"
        else:
            # Fallback to next upcoming Sunday
            days_to_sunday = (6 - today_weekday) % 7
            if days_to_sunday == 0:
                days_to_sunday = 7
            target_dt = today + datetime.timedelta(days=days_to_sunday)
            target_date = target_dt.isoformat()
            date_label = target_dt.strftime("%A, %b %-d")

    # 3. Parse Elevation Gain (feet/meters)
    elev_match = re.search(r'(\d+(?:,\d+)?)\s*(?:ft|feet|\'|m|meters|meter)\b', clean_text, re.IGNORECASE)
    elevation_gain_ft = 0.0
    if elev_match:
        raw_val = float(elev_match.group(1).replace(",", ""))
        unit = elev_match.group(0).lower()
        if 'm' in unit and 'mi' not in unit:
            elevation_gain_ft = round(raw_val * 3.28084)
        else:
            elevation_gain_ft = round(raw_val)
    elif is_indoor_interval:
        elevation_gain_ft = 0.0
    else:
        # Sensible estimate based on distance (~50-60 ft per mile for typical rolling terrain)
        elevation_gain_ft = round(distance_miles * 50) if distance_miles > 0 else 0.0

    # 4. Parse Intensity & Ride Type
    intensity_type = "Endurance"
    avg_speed = 16.5
    tss_factor = 0.58

    if is_indoor_interval:
        if any(k in lower for k in ["over-under", "over under", "overunder", "threshold"]):
            intensity_type = "Threshold Over-Unders"
            tss_factor = 0.82
        elif any(k in lower for k in ["vo2", "microburst", "anaerobic"]):
            intensity_type = "VO2 Max"
            tss_factor = 0.95
        elif any(k in lower for k in ["sweet spot", "sst"]):
            intensity_type = "Sweet Spot"
            tss_factor = 0.80
        elif any(k in lower for k in ["recovery", "easy", "spin"]):
            intensity_type = "Active Recovery"
            tss_factor = 0.40
        else:
            intensity_type = "Intervals"
            tss_factor = 0.75
    elif any(k in lower for k in ["race", "gran fondo", "hammer", "hard", "fast", "sprint"]):
        intensity_type = "Hard / Race"
        avg_speed = 19.5
        tss_factor = 0.85
    elif any(k in lower for k in ["group ride", "tempo", "paceline", "spirited", "club ride"]):
        intensity_type = "Tempo / Group Ride"
        avg_speed = 18.0
        tss_factor = 0.70
    elif any(k in lower for k in ["easy", "recovery", "spin", "coffee ride", "chill"]):
        intensity_type = "Recovery"
        avg_speed = 14.5
        tss_factor = 0.38
    elif any(k in lower for k in ["climb", "climbing", "hills", "mountain"]):
        intensity_type = "Climbing Endurance"
        avg_speed = 15.0
        tss_factor = 0.75
    else:
        intensity_type = "Endurance"
        avg_speed = 16.5
        tss_factor = 0.58

    # 5. Calculate Duration & TSS
    est_duration_min = parsed_duration_min or max(30, round((distance_miles / avg_speed) * 60))
    est_tss = max(15, round(est_duration_min * tss_factor))

    # 6. Generate Friendly Title
    dist_str = f"{int(distance_miles)}" if distance_miles.is_integer() else f"{distance_miles:.1f}"
    
    if explicit_day and target_date:
        weekday_str = datetime.date.fromisoformat(target_date).strftime("%A")
        day_qualifier = f" {weekday_str}" if "today" not in lower else ""
    else:
        day_qualifier = ""
        
    if is_indoor_interval:
        dur_label = f"{est_duration_min}-Min"
        if "over-under" in lower or "over under" in lower or "overunder" in lower:
            title = f"{dur_label} Threshold Over-Unders"
        elif "sweet spot" in lower or "sst" in lower:
            title = f"{dur_label} Sweet Spot Aerobic Density"
        elif "vo2" in lower:
            title = f"{dur_label} VO2 Max High Intensity"
        elif "recovery" in lower or "easy" in lower or "spin" in lower:
            title = f"{dur_label} Cadence Flush & Spin"
        elif "threshold" in lower:
            title = f"{dur_label} Threshold Session"
        else:
            title = f"{dur_label} Structured Intervals"
    elif intensity_type == "Tempo / Group Ride":
        title = f"{dist_str}-Mile{day_qualifier} Group Ride"
    elif intensity_type == "Hard / Race":
        title = f"{dist_str}-Mile{day_qualifier} Race / Hard Pace"
    elif intensity_type == "Climbing Endurance":
        title = f"{dist_str}-Mile{day_qualifier} Hill Climb"
    else:
        title = f"{dist_str}-Mile{day_qualifier} Endurance Ride"

    return {
        "success": True,
        "title": title,
        "description": clean_text,
        "target_date": target_date,
        "date_label": date_label,
        "distance_miles": distance_miles,
        "elevation_gain_ft": elevation_gain_ft,
        "intensity_type": intensity_type,
        "estimated_duration_min": est_duration_min,
        "estimated_tss": est_tss,
        "route_source": "manual"
    }

def get_strava_route_candidates() -> List[Dict[str, Any]]:
    """
    Returns candidate routes from synced Strava activities and mock data,
    ready for 1-click selection as an upcoming target plan.
    """
    rides = get_candidate_outdoor_rides()
    candidates = []
    
    for r in rides:
        poly = r.get("summary_polyline")
        dist_m = float(r.get("distance_meters") or 0.0)
        dist_mi = round(dist_m * 0.000621371, 1)
        elev_m = float(r.get("total_elevation_gain") or 0.0)
        elev_ft = round(elev_m * 3.28084)
        moving_min = int(r.get("moving_time_sec") or 0) // 60
        suffer = int(r.get("suffer_score") or r.get("kilojoules") or 0)
        est_tss = max(30, round(moving_min * 0.65)) if suffer <= 0 else min(300, suffer)
        
        svg_path = ""
        if poly:
            coords = decode_polyline(poly)
            sampled = sample_coordinates(coords, max_points=120)
            svg_path, _, _ = generate_svg_path(sampled, width=320, height=140, padding=12)
            
        candidates.append({
            "id": str(r.get("id_str") or r.get("id") or ""),
            "title": r.get("name", "Strava Ride"),
            "distance_miles": dist_mi,
            "elevation_gain_ft": elev_ft,
            "moving_time_min": moving_min,
            "estimated_tss": est_tss,
            "summary_polyline": poly or "",
            "svg_path": svg_path,
            "date_recorded": r.get("start_date", "")[:10]
        })
        
    # Sort descending by distance
    candidates.sort(key=lambda x: x["distance_miles"], reverse=True)
    return candidates

def compute_taper_leadup_schedule(
    target_plan: Dict[str, Any],
    current_ftp: int = 250
) -> List[Dict[str, Any]]:
    """
    Computes a daily training roadmap from today up through the event day,
    showing how each day is specifically calibrated for the upcoming ride.
    """
    today = get_athlete_date()
    target_date_str = target_plan.get("target_date", "")
    try:
        target_dt = datetime.date.fromisoformat(target_date_str[:10])
    except Exception:
        target_dt = today + datetime.timedelta(days=6)
        
    days_until = (target_dt - today).days
    schedule = []
    
    # Cap timeline between 0 and 7 days
    total_steps = max(1, min(8, days_until + 1))
    
    plan_title = target_plan.get("title", "Target Event")
    plan_dist = float(target_plan.get("distance_miles") or 50.0)
    plan_tss = int(target_plan.get("estimated_tss") or 160)
    
    for offset in range(total_steps):
        day_date = today + datetime.timedelta(days=offset)
        days_remaining = (target_dt - day_date).days
        date_fmt = day_date.strftime("%a, %b %-d")
        
        if days_remaining == 0:
            # EVENT DAY
            schedule.append({
                "day_offset": offset,
                "days_remaining": 0,
                "date_formatted": date_fmt,
                "relative_label": "Today" if offset == 0 else "Event Day",
                "phase": "Event Execution",
                "title": f"🎯 {plan_title}",
                "duration_min": target_plan.get("estimated_duration_min", 180),
                "estimated_tss": plan_tss,
                "badge": "🏁 TARGET EVENT",
                "badge_color": "magenta",
                "focus": f"{plan_dist:.1f} Miles • Full Performance Execution",
                "directive": f"Execute target pacing. Consume 60–80g carbs/hr and 600ml fluids with electrolytes.",
                "is_event_day": True
            })
        elif days_remaining == 1:
            # T-1 PRIMER
            schedule.append({
                "day_offset": offset,
                "days_remaining": 1,
                "date_formatted": date_fmt,
                "relative_label": "Today" if offset == 0 else "T-1 Day",
                "phase": "Pre-Event Primer",
                "title": "⚡ Pre-Event Neuromuscular Primer",
                "duration_min": 30,
                "estimated_tss": 22,
                "badge": "⚡ T-1 Primer",
                "badge_color": "cyan",
                "focus": "Neural Activation & Glycogen Sparing",
                "directive": "30-min easy spin with 3x 30s cadence openers. Guarantees fresh glycogen and high recovery for event day.",
                "is_event_day": False
            })
        elif days_remaining == 2:
            # T-2 FLUSH
            schedule.append({
                "day_offset": offset,
                "days_remaining": 2,
                "date_formatted": date_fmt,
                "relative_label": "Today" if offset == 0 else "T-2 Days",
                "phase": "Active Taper & Flush",
                "title": "🌱 Pre-Event Active Recovery Flush",
                "duration_min": 35,
                "estimated_tss": 22,
                "badge": "🌱 T-2 Flush",
                "badge_color": "emerald",
                "focus": "Lactate Clearance & Cellular Repair",
                "directive": "Gentle Zone 1 flush (<55% FTP). Clear metabolic fatigue and prioritize sleep/hydration.",
                "is_event_day": False
            })
        elif days_remaining == 3:
            # T-3 TAPER ONSET
            schedule.append({
                "day_offset": offset,
                "days_remaining": 3,
                "date_formatted": date_fmt,
                "relative_label": "Today" if offset == 0 else "T-3 Days",
                "phase": "Taper Onset",
                "title": "🎯 Taper Onset: Controlled Tempo Touch",
                "duration_min": 45,
                "estimated_tss": 38,
                "badge": "🎯 T-3 Onset",
                "badge_color": "amber",
                "focus": "Muscular Tension & Blood Volume",
                "directive": "Short 45m session with 2x 6m controlled tempo blocks. Preserves tone while fatigue decays.",
                "is_event_day": False
            })
        else:
            # T-4+ VOLUME MANAGEMENT
            schedule.append({
                "day_offset": offset,
                "days_remaining": days_remaining,
                "date_formatted": date_fmt,
                "relative_label": "Today" if offset == 0 else f"T-{days_remaining} Days",
                "phase": "Volume Management",
                "title": "Zone 2 Steady Aerobic Foundation",
                "duration_min": 60,
                "estimated_tss": 45,
                "badge": f"🎯 T-{days_remaining} Prep",
                "badge_color": "blue",
                "focus": "Aerobic Density & Fat Oxidation",
                "directive": "Maintain aerobic efficiency while managing weekly cumulative fatigue before the weekend.",
                "is_event_day": False
            })
            
    return schedule

def execute_clear_plan(user_id: Optional[str] = None, is_recovery_week: bool = True, notes: str = "") -> Dict[str, Any]:
    """
    Centralized plan cancellation engine:
    1. Deactivates target plans in SQLite.
    2. Deletes scheduled interval sessions in database.
    3. Clears coach chat planned sessions and active spiderweb goals.
    4. Sets travel_recovery_week_active = True for seamless deload.
    5. Rebuilds and caches today's Rest Day & Light Mobility bundle.
    6. Refreshes 3-day forecast with restorative sessions.
    7. Updates macrocycle program phase to 'Recovery & Travel Week'.
    """
    from app.database import (
        get_current_user_id,
        get_athlete_date,
        clear_active_target_plans,
        clear_scheduled_workouts,
        set_setting,
        get_setting,
        get_db_connection
    )
    from app.services.forecast_service import clear_athlete_planned_session, save_coach_forecast_plan
    from app.services.power_profile_service import clear_active_spiderweb_goal
    from app.services.review_coach import build_preference_aligned_outlook_days
    from app.services.program_service import get_current_program
    from app.services.ai_coach import build_workout_bundle
    from app.routers.workouts import USER_WORKOUT_CACHE, USER_OPTIONS_CACHE

    uid = user_id or get_current_user_id()
    today_iso = get_athlete_date(uid).isoformat()

    # 1. Clear target plans and scheduled workouts
    clear_active_target_plans(user_id=uid)
    clear_scheduled_workouts(from_date=today_iso, user_id=uid)
    clear_athlete_planned_session(user_id=uid)
    clear_active_spiderweb_goal(user_id=uid)

    # 2. Persist travel / recovery week state only when requested
    set_setting("travel_recovery_week_active", bool(is_recovery_week), user_id=uid)
    if is_recovery_week:
        set_setting("travel_recovery_week_start", today_iso, user_id=uid)
        if notes:
            set_setting("travel_recovery_week_notes", notes, user_id=uid)
    else:
        set_setting("travel_recovery_week_start", "", user_id=uid)
        set_setting("travel_recovery_week_notes", "", user_id=uid)

    # 3. Retrieve Whoop recovery baseline & build rest/recovery workout bundle
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM whoop_metrics WHERE user_id = ? ORDER BY date DESC LIMIT 1", (uid,))
    whoop_row = c.fetchone()
    conn.close()

    whoop_dict = dict(whoop_row) if whoop_row else {}
    rec_score = int(whoop_dict.get("recovery_score") or 65)
    hrv_val = float(whoop_dict.get("hrv_rmssd") or 45.0)
    sleep_sc = int(whoop_dict.get("sleep_performance") or 75)
    try:
        athlete_ftp = int(get_setting("athlete_ftp", 250, user_id=uid))
    except Exception:
        athlete_ftp = 250

    today_dt = get_athlete_date(uid)
    if is_recovery_week:
        clear_target_dur = 0
    else:
        from app.services.preferences_service import get_day_target_config
        d_cfg = get_day_target_config(today_dt)
        if d_cfg.get("is_default_rest") or d_cfg.get("is_directive_rest"):
            clear_target_dur = 0
        else:
            p_dur = d_cfg.get("preferred_duration_min", 45)
            clear_target_dur = p_dur if p_dur > 0 else 45

    bundle = build_workout_bundle(
        recovery_score=rec_score,
        hrv_rmssd=hrv_val,
        sleep_score=sleep_sc,
        recent_volume_hours=4.5,
        recent_high_intensity=False,
        target_duration_min=clear_target_dur,
        ftp=athlete_ftp,
        target_date=today_dt
    )

    primary_w = bundle["primary"]
    all_opts = bundle["all_options"]

    # Invalidate and update caches
    w_cache = USER_WORKOUT_CACHE.setdefault(uid, {})
    o_cache = USER_OPTIONS_CACHE.setdefault(uid, {})
    w_cache.clear()
    w_cache.update(primary_w)
    o_cache.clear()
    for opt in all_opts:
        o_cache[opt["id"]] = opt

    # 4. Generate refreshed restorative 3-day forecast
    refreshed_outlook = []
    try:
        refreshed_outlook = build_preference_aligned_outlook_days(
            today=today_dt,
            today_recovery=rec_score,
            today_strain=0.0,
            workout_strain=0.0,
            is_today=False,
            is_yesterday=False,
            has_trained_today=False,
            session_summary={},
            ftp=athlete_ftp,
            program={}
        )
        save_coach_forecast_plan(uid, refreshed_outlook)
    except Exception as e:
        print("Error refreshing outlook in execute_clear_plan:", e)

    # 5. Fetch updated macrocycle program
    updated_program = get_current_program(user_id=uid)

    return {
        "success": True,
        "action_type": "clear_upcoming_plan",
        "is_recovery_week": bool(is_recovery_week),
        "plan_cleared": True,
        "message": (
            "Training plan cleared! Activated Rest & Travel Recovery Week with light cross-training and mobility."
            if is_recovery_week
            else "Training plan cleared and normal training readiness restored."
        ),
        "active_workout": primary_w,
        "workout": primary_w,
        "options": all_opts,
        "forecast": refreshed_outlook,
        "program": updated_program
    }


def execute_clear_travel_recovery_week(user_id: Optional[str] = None) -> Dict[str, Any]:
    """
    Deactivates the Travel & Recovery Week flag and restores normal daily workout,
    3-day forecast, and macrocycle program phase.
    """
    from app.database import (
        get_current_user_id,
        get_athlete_date,
        set_setting,
        get_setting,
        get_db_connection
    )
    from app.services.forecast_service import save_coach_forecast_plan
    from app.services.review_coach import build_preference_aligned_outlook_days
    from app.services.program_service import get_current_program
    from app.services.ai_coach import build_workout_bundle
    from app.services.preferences_service import get_day_target_config
    from app.routers.workouts import USER_WORKOUT_CACHE, USER_OPTIONS_CACHE

    uid = user_id or get_current_user_id()
    today_dt = get_athlete_date(uid)

    # 1. Clear Travel & Recovery Week flags, plan_pause_config, and any stale travel-rest entries in coach_forecast_plan
    set_setting("travel_recovery_week_active", False, user_id=uid)
    set_setting("travel_recovery_week_start", "", user_id=uid)
    set_setting("travel_recovery_week_notes", "", user_id=uid)
    set_setting("plan_pause_config", {"active": False}, user_id=uid)
    set_setting("cached_daily_debrief", None, user_id=uid)
    existing_fc = get_setting("coach_forecast_plan", {}, user_id=uid)
    if isinstance(existing_fc, dict):
        cleaned_fc = {
            k: v for k, v in existing_fc.items()
            if not (isinstance(v, dict) and any(tok in str(v.get("title") or "").lower() for tok in ["travel", "paused", "phase-back-in"]))
        }
        if len(cleaned_fc) != len(existing_fc):
            set_setting("coach_forecast_plan", cleaned_fc, user_id=uid)

    # 2. Retrieve Whoop recovery baseline & athlete FTP
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM whoop_metrics WHERE user_id = ? ORDER BY date DESC LIMIT 1", (uid,))
    whoop_row = c.fetchone()
    conn.close()

    whoop_dict = dict(whoop_row) if whoop_row else {}
    rec_score = int(whoop_dict.get("recovery_score") or 65)
    hrv_val = float(whoop_dict.get("hrv_rmssd") or 45.0)
    sleep_sc = int(whoop_dict.get("sleep_performance") or 75)
    try:
        athlete_ftp = int(get_setting("athlete_ftp", 250, user_id=uid))
    except Exception:
        athlete_ftp = 250

    day_cfg = get_day_target_config(today_dt)
    if day_cfg.get("is_default_rest") or day_cfg.get("is_directive_rest"):
        target_dur = 0
    else:
        pref_dur = day_cfg.get("preferred_duration_min", 45)
        target_dur = pref_dur if pref_dur > 0 else 45

    bundle = build_workout_bundle(
        recovery_score=rec_score,
        hrv_rmssd=hrv_val,
        sleep_score=sleep_sc,
        recent_volume_hours=4.5,
        recent_high_intensity=False,
        target_duration_min=target_dur,
        ftp=athlete_ftp,
        target_date=today_dt
    )

    primary_w = bundle["primary"]
    all_opts = bundle["all_options"]

    w_cache = USER_WORKOUT_CACHE.setdefault(uid, {})
    o_cache = USER_OPTIONS_CACHE.setdefault(uid, {})
    w_cache.clear()
    w_cache.update(primary_w)
    o_cache.clear()
    for opt in all_opts:
        o_cache[opt["id"]] = opt

    # 3. Refresh 3-day forecast
    refreshed_outlook = []
    try:
        refreshed_outlook = build_preference_aligned_outlook_days(
            today=today_dt,
            today_recovery=rec_score,
            today_strain=0.0,
            workout_strain=0.0,
            is_today=False,
            is_yesterday=False,
            has_trained_today=False,
            session_summary={},
            ftp=athlete_ftp,
            program={}
        )
        save_coach_forecast_plan(uid, refreshed_outlook)
    except Exception as e:
        print("Error refreshing outlook in execute_clear_travel_recovery_week:", e)

    updated_program = get_current_program(user_id=uid)

    return {
        "success": True,
        "action_type": "clear_travel_recovery_week",
        "travel_week_cleared": True,
        "is_recovery_week": False,
        "message": "Travel & Recovery Week tag cleared! Normal training schedule and daily prescription restored.",
        "active_workout": primary_w,
        "workout": primary_w,
        "options": all_opts,
        "forecast": refreshed_outlook,
        "program": updated_program
    }


def get_plan_pause_state(
    target_date: Optional[datetime.date] = None,
    user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Evaluates the athlete's scheduled training plan pause & phase-back-in ramp
    for a given target_date (defaults to athlete's today).
    """
    from app.database import get_current_user_id, get_athlete_date, get_setting

    uid = user_id or get_current_user_id()
    check_date = target_date or get_athlete_date(uid)
    if isinstance(check_date, datetime.datetime):
        check_date = check_date.date()

    default_state = {
        "configured": False,
        "status": "none",
        "is_paused": False,
        "is_phase_in": False,
        "is_upcoming": False,
        "pause_start": "",
        "pause_end": "",
        "pause_days": 0,
        "ramp_start": "",
        "ramp_end": "",
        "ramp_days": 0,
        "ramp_day_index": 0,
        "ramp_progress_pct": 0,
        "intensity_cap_pct": 100,
        "duration_scale": 1.0,
        "phase_in_tier": None,
        "reason": "",
        "mode": "rest_or_mobility",
        "paused_days_elapsed": 0,
    }

    cfg = get_setting("plan_pause_config", None, user_id=uid)
    if isinstance(cfg, dict) and cfg.get("active"):
        try:
            p_start = datetime.date.fromisoformat(str(cfg["pause_start"])[:10])
            p_end = datetime.date.fromisoformat(str(cfg["pause_end"])[:10])
            r_days = max(0, int(cfg.get("ramp_days") or 0))
            r_end_str = cfg.get("ramp_end")
            if r_end_str:
                r_end = datetime.date.fromisoformat(str(r_end_str)[:10])
            else:
                r_end = p_end + datetime.timedelta(days=r_days)
            r_start = p_end + datetime.timedelta(days=1)
            pause_days = max(1, (p_end - p_start).days + 1)
            reason = str(cfg.get("reason") or "Travel / Break")
            mode = str(cfg.get("mode") or "rest_or_mobility")

            if check_date > r_end:
                return default_state

            # Calculate how many pause days have elapsed up to check_date (for macrocycle pause offset)
            if check_date < p_start:
                paused_days_elapsed = 0
            elif check_date <= p_end:
                paused_days_elapsed = (check_date - p_start).days + 1
            else:
                paused_days_elapsed = pause_days

            state = {
                **default_state,
                "configured": True,
                "pause_start": p_start.isoformat(),
                "pause_end": p_end.isoformat(),
                "pause_days": pause_days,
                "ramp_start": r_start.isoformat() if r_days > 0 else "",
                "ramp_end": r_end.isoformat() if r_days > 0 else "",
                "ramp_days": r_days,
                "reason": reason,
                "mode": mode,
                "paused_days_elapsed": paused_days_elapsed,
            }

            if check_date < p_start:
                state["status"] = "upcoming"
                state["is_upcoming"] = True
            elif p_start <= check_date <= p_end:
                state["status"] = "paused"
                state["is_paused"] = True
                state["intensity_cap_pct"] = 55 if mode == "light_maintenance" else 0
                state["duration_scale"] = 0.4 if mode == "light_maintenance" else 0.0
            else:
                # Inside phase-back-in ramp window
                ramp_idx = (check_date - p_end).days
                progress = ramp_idx / float(max(1, r_days))
                state["status"] = "phase_in"
                state["is_phase_in"] = True
                state["ramp_day_index"] = ramp_idx
                state["ramp_progress_pct"] = min(100, max(10, round(progress * 100)))
                if progress <= 0.35:
                    state["intensity_cap_pct"] = 68
                    state["duration_scale"] = 0.55
                    state["phase_in_tier"] = "early_aerobic"
                elif progress <= 0.70:
                    state["intensity_cap_pct"] = 80
                    state["duration_scale"] = 0.75
                    state["phase_in_tier"] = "mid_tempo"
                else:
                    state["intensity_cap_pct"] = 92
                    state["duration_scale"] = 0.90
                    state["phase_in_tier"] = "late_sweet_spot"

            return state
        except Exception as e:
            print("Error evaluating plan_pause_config:", e)

    # Backward compatibility with legacy boolean flag
    if bool(get_setting("travel_recovery_week_active", False, user_id=uid)):
        return {
            **default_state,
            "configured": True,
            "status": "paused",
            "is_paused": True,
            "reason": "Travel & Recovery Week",
            "mode": "rest_or_mobility",
            "intensity_cap_pct": 0,
            "duration_scale": 0.0,
        }

    return default_state


def _refresh_caches_for_plan_change(uid: str) -> Dict[str, Any]:
    """Rebuilds today's workout cache, 3-day forecast, and program snapshot after a plan pause change."""
    from app.database import get_athlete_date, get_setting, set_setting, get_db_connection
    from app.services.forecast_service import save_coach_forecast_plan
    from app.services.review_coach import build_preference_aligned_outlook_days
    from app.services.program_service import get_current_program
    from app.services.ai_coach import build_workout_bundle
    from app.services.preferences_service import get_day_target_config
    from app.routers.workouts import USER_WORKOUT_CACHE, USER_OPTIONS_CACHE

    today_dt = get_athlete_date(uid)
    set_setting("cached_daily_debrief", None, user_id=uid)

    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM whoop_metrics WHERE user_id = ? ORDER BY date DESC LIMIT 1", (uid,))
    whoop_row = c.fetchone()
    conn.close()

    whoop_dict = dict(whoop_row) if whoop_row else {}
    rec_score = int(whoop_dict.get("recovery_score") or 65)
    hrv_val = float(whoop_dict.get("hrv_rmssd") or 45.0)
    sleep_sc = int(whoop_dict.get("sleep_performance") or 75)
    try:
        athlete_ftp = int(get_setting("athlete_ftp", 250, user_id=uid))
    except Exception:
        athlete_ftp = 250

    day_cfg = get_day_target_config(today_dt)
    if day_cfg.get("is_default_rest") or day_cfg.get("is_directive_rest"):
        target_dur = 0
    else:
        pref_dur = day_cfg.get("preferred_duration_min", 45)
        target_dur = pref_dur if pref_dur > 0 else 45

    bundle = build_workout_bundle(
        recovery_score=rec_score,
        hrv_rmssd=hrv_val,
        sleep_score=sleep_sc,
        recent_volume_hours=4.5,
        recent_high_intensity=False,
        target_duration_min=target_dur,
        ftp=athlete_ftp,
        target_date=today_dt,
    )

    primary_w = bundle["primary"]
    all_opts = bundle["all_options"]

    w_cache = USER_WORKOUT_CACHE.setdefault(uid, {})
    o_cache = USER_OPTIONS_CACHE.setdefault(uid, {})
    w_cache.clear()
    w_cache.update(primary_w)
    o_cache.clear()
    for opt in all_opts:
        o_cache[opt["id"]] = opt

    refreshed_outlook = []
    try:
        refreshed_outlook = build_preference_aligned_outlook_days(
            today=today_dt,
            today_recovery=rec_score,
            today_strain=0.0,
            workout_strain=0.0,
            is_today=False,
            is_yesterday=False,
            has_trained_today=False,
            session_summary={},
            ftp=athlete_ftp,
            program={},
        )
        save_coach_forecast_plan(uid, refreshed_outlook)
    except Exception as e:
        print("Error refreshing outlook after plan pause change:", e)

    updated_program = get_current_program(user_id=uid)
    return {
        "active_workout": primary_w,
        "options": all_opts,
        "forecast": refreshed_outlook,
        "program": updated_program,
    }


def schedule_plan_pause_and_ramp(
    pause_start: str,
    pause_end: str,
    ramp_days: Optional[int] = None,
    reason: str = "Travel / Break",
    mode: str = "rest_or_mobility",
    user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Schedules a non-destructive training plan pause for [pause_start, pause_end]
    followed by an automatic progressive phase-back-in ramp period.
    Preserves active target plans and Spiderweb goals.
    """
    from app.database import get_current_user_id, get_athlete_date, set_setting

    uid = user_id or get_current_user_id()
    today_dt = get_athlete_date(uid)

    try:
        start_dt = datetime.date.fromisoformat(str(pause_start)[:10])
        end_dt = datetime.date.fromisoformat(str(pause_end)[:10])
    except Exception:
        return {"success": False, "error": "Invalid date format. Please use YYYY-MM-DD."}

    if end_dt < start_dt:
        start_dt, end_dt = end_dt, start_dt

    pause_days = (end_dt - start_dt).days + 1
    if ramp_days is None or int(ramp_days) <= 0:
        if pause_days <= 2:
            computed_ramp = 2
        elif pause_days <= 5:
            computed_ramp = 4
        elif pause_days <= 10:
            computed_ramp = 5
        else:
            computed_ramp = 7
    else:
        computed_ramp = max(1, min(14, int(ramp_days)))

    ramp_start_dt = end_dt + datetime.timedelta(days=1)
    ramp_end_dt = end_dt + datetime.timedelta(days=computed_ramp)

    clean_mode = mode if mode in ("rest_or_mobility", "light_maintenance") else "rest_or_mobility"
    cfg = {
        "active": True,
        "pause_start": start_dt.isoformat(),
        "pause_end": end_dt.isoformat(),
        "pause_days": pause_days,
        "ramp_days": computed_ramp,
        "ramp_start": ramp_start_dt.isoformat(),
        "ramp_end": ramp_end_dt.isoformat(),
        "reason": (reason or "Travel / Break").strip(),
        "mode": clean_mode,
        "created_at": today_dt.isoformat(),
    }

    set_setting("plan_pause_config", cfg, user_id=uid)
    # Use plan_pause_config as the clean, date-scoped source of truth
    set_setting("travel_recovery_week_active", False, user_id=uid)
    set_setting("travel_recovery_week_start", "", user_id=uid)
    set_setting("travel_recovery_week_notes", "", user_id=uid)

    refreshed = _refresh_caches_for_plan_change(uid)
    today_state = get_plan_pause_state(target_date=today_dt, user_id=uid)

    return {
        "success": True,
        "action_type": "pause_training_plan",
        "pause_config": cfg,
        "current_state": today_state,
        "message": (
            f"Training plan paused from {cfg['pause_start']} to {cfg['pause_end']} ({pause_days} days, '{cfg['reason']}'), "
            f"with a {computed_ramp}-day phase-back-in ramp from {cfg['ramp_start']} to {cfg['ramp_end']}."
        ),
        **refreshed,
    }


def clear_plan_pause(user_id: Optional[str] = None) -> Dict[str, Any]:
    """Clears any active or upcoming plan pause / phase-back-in window and restores normal training."""
    from app.database import get_current_user_id, set_setting, get_setting

    uid = user_id or get_current_user_id()
    set_setting("plan_pause_config", {"active": False}, user_id=uid)
    set_setting("travel_recovery_week_active", False, user_id=uid)
    set_setting("travel_recovery_week_start", "", user_id=uid)
    set_setting("travel_recovery_week_notes", "", user_id=uid)

    existing_fc = get_setting("coach_forecast_plan", {}, user_id=uid)
    if isinstance(existing_fc, dict):
        cleaned_fc = {
            k: v for k, v in existing_fc.items()
            if not (isinstance(v, dict) and any(tok in str(v.get("title") or "").lower() for tok in ["travel", "paused", "phase-back-in"]))
        }
        if len(cleaned_fc) != len(existing_fc):
            set_setting("coach_forecast_plan", cleaned_fc, user_id=uid)

    refreshed = _refresh_caches_for_plan_change(uid)
    return {
        "success": True,
        "action_type": "clear_plan_pause",
        "message": "Plan pause cleared. Normal training schedule and 3-day forecast restored.",
        **refreshed,
    }

