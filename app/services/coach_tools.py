import os
import json
import math
import requests
import datetime
from typing import Dict, Any, List, Optional

from app.database import (
    get_db_connection,
    get_setting,
    get_current_user_id,
    get_athlete_date,
    resolve_strava_local_start
)
from app.services.strava_service import refresh_strava_token, extract_strava_id
from app.services.strain_model_service import calculate_activity_strain

STRAVA_API_BASE = "https://www.strava.com/api/v3"

COACH_TOOL_DECLARATIONS = [
    {
        "name": "get_strava_activity_details",
        "description": (
            "Retrieves detailed ride data, interval lap splits (avg watts, HR, duration, cadence), "
            "segment efforts, 3-tier XSS strain (Low, High, Peak), and anaerobic W' battery depletion "
            "for a specific Strava workout. Use this whenever the athlete asks about their latest ride, "
            "yesterday's ride, how their intervals went, pacing stability, or wattage breakdown."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "activity_id": {
                    "type": "STRING",
                    "description": (
                        "The Strava activity ID (e.g. '123456789'), or 'latest' for their most recent workout, "
                        "or 'yesterday' for yesterday's workout."
                    )
                }
            },
            "required": ["activity_id"]
        }
    },
    {
        "name": "get_strava_activity_streams_and_power_curve",
        "description": (
            "Analyzes second-by-second ride data streams (watts, heart rate, cadence) for a Strava activity "
            "to calculate peak power intervals (best 5s sprint, 1m anaerobic, 5m VO2 max, 20m threshold), "
            "interval fatigue index (decay from 1st interval to final interval), and aerobic decoupling (cardiac drift)."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "activity_id": {
                    "type": "STRING",
                    "description": "The Strava activity ID, or 'latest' or 'yesterday'."
                }
            },
            "required": ["activity_id"]
        }
    },
    {
        "name": "search_strava_activities",
        "description": (
            "Searches the athlete's Strava workout history by keywords (e.g. 'Sweet Spot', 'Endurance', 'Threshold', 'Climb'), "
            "sport type (Ride, VirtualRide, Run), or timeframe. Returns a structured list of matching workouts with power, duration, TSS, and XSS."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {
                    "type": "STRING",
                    "description": "Optional keyword or workout title to search for (e.g. 'sweet spot', 'tempo', 'morning')."
                },
                "sport_type": {
                    "type": "STRING",
                    "description": "Optional filter: 'Ride', 'VirtualRide', 'Run', or 'All'."
                },
                "days_back": {
                    "type": "INTEGER",
                    "description": "How many days back to search (default 30, max 90)."
                },
                "limit": {
                    "type": "INTEGER",
                    "description": "Maximum number of activities to return (default 5, max 10)."
                }
            }
        }
    },
    {
        "name": "get_whoop_biometrics_timeline",
        "description": (
            "Retrieves daily Whoop biometrics (recovery score %, resting heart rate, HRV rMSSD, sleep performance %, sleep debt, and daytime strain) "
            "across recent days. Use this to correlate the athlete's physiological recovery with their training load."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "days": {
                    "type": "INTEGER",
                    "description": "Number of days of Whoop history to retrieve (default 7, max 14)."
                }
            }
        }
    },
    {
        "name": "get_active_spiderweb_goal",
        "description": (
            "Retrieves the athlete's active Power Spiderweb training goal, current progress percentage, "
            "remaining wattage gaps across physiological durations, and recommended weekly interval focus."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {}
        }
    },
    {
        "name": "set_spiderweb_goal",
        "description": (
            "Sets the athlete's active training goal based on a specific duration achievement "
            "(e.g. '20m' threshold target of 260W, '5m' VO2 max target of 350W) or a rider type transformation "
            "(e.g. 'Puncheur', 'Rouleur', 'Climber', 'Sprinter', 'Pursuiter'). "
            "Use this whenever the athlete asks you to focus their training on becoming a Puncheur, Rouleur, Climber, "
            "or hitting a specific wattage target on their power spiderweb."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "goal_type": {
                    "type": "STRING",
                    "description": "'phenotype' for rider type changes (e.g. Puncheur), or 'duration' for specific power duration (e.g. 20m)."
                },
                "target_key": {
                    "type": "STRING",
                    "description": "Rider type name ('Puncheur', 'Rouleur', 'Climber', 'Sprinter', 'Pursuiter') or duration key ('5s', '1m', '5m', '20m', '60m')."
                },
                "target_watts": {
                    "type": "INTEGER",
                    "description": "Target wattage if setting a duration goal (e.g. 260)."
                }
            },
            "required": ["goal_type", "target_key"]
        }
    },
    {
        "name": "search_workout_archive_and_library",
        "description": (
            "Searches both the athlete's saved/prior Workout Archive and the 19-workout structured Coach Library "
            "(Sweet Spot, Tempo, VO2 Max, Endurance Base, Express). Use this when the athlete asks what workouts are "
            "available in their library or archive, wants to revisit a past workout, or wants to pick a specific workout to send to Zwift."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {
                    "type": "STRING",
                    "description": "Optional keyword to filter by title or focus (e.g. 'criss-cross', 'over-under', '40/20', 'ladder')."
                },
                "zone": {
                    "type": "STRING",
                    "description": "Optional zone filter: 'all', 'sweet_spot', 'tempo', 'vo2_max', 'endurance_base', 'express'."
                },
                "source": {
                    "type": "STRING",
                    "description": "'all' (default), 'archive' (prior/saved workouts only), or 'library' (coach archetypes only)."
                },
                "duration_min": {
                    "type": "INTEGER",
                    "description": "Optional target duration in minutes for library previews (default 60)."
                }
            }
        }
    },
    {
        "name": "customize_and_save_workout",
        "description": (
            "Loads a workout from the Coach Library or the athlete's Archive (or uses custom intervals), "
            "customizes its duration, intensity (% scale), title, or notes, recalculates Coggan NP/IF/TSS and 3-tier XSS, "
            "and saves it to the athlete's Workout Archive."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "workout_id": {
                    "type": "STRING",
                    "description": "Existing archive workout ID (optional)."
                },
                "archetype_id": {
                    "type": "STRING",
                    "description": "Coach library archetype ID (e.g. 'sst_criss_cross', 'vo2_microbursts_40_20', 'tempo_cadence_ladders')."
                },
                "query": {
                    "type": "STRING",
                    "description": "Fuzzy title search if exact ID is not known."
                },
                "new_title": {
                    "type": "STRING",
                    "description": "Optional new title for the customized workout."
                },
                "duration_min": {
                    "type": "INTEGER",
                    "description": "Optional target duration in minutes (e.g. 45, 60, 75, 90)."
                },
                "intensity_adjust_pct": {
                    "type": "INTEGER",
                    "description": "Optional percentage to scale all interval power targets (e.g. -5 for 5% easier, +5 for 5% harder)."
                },
                "notes": {
                    "type": "STRING",
                    "description": "Optional custom rationale or coaching notes."
                }
            }
        }
    },
    {
        "name": "send_workout_to_zwift",
        "description": (
            "Sends a specific workout from the athlete's Archive or the Coach Library directly to Zwift via Intervals.icu "
            "for a target date (default today). Can also adjust duration or intensity (%) before sending."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "workout_id": {
                    "type": "STRING",
                    "description": "Archive workout ID to send (optional)."
                },
                "archetype_id": {
                    "type": "STRING",
                    "description": "Library archetype ID to send (e.g. 'sst_over_under', 'vo2_30_30')."
                },
                "query": {
                    "type": "STRING",
                    "description": "Workout title or keyword if exact ID is not known."
                },
                "target_date": {
                    "type": "STRING",
                    "description": "ISO date YYYY-MM-DD (defaults to today in athlete timezone)."
                },
                "duration_min": {
                    "type": "INTEGER",
                    "description": "Optional target duration in minutes to scale/reconcile before sending."
                },
                "intensity_adjust_pct": {
                    "type": "INTEGER",
                    "description": "Optional intensity scaling percentage (e.g. -5 or +5) before sending."
                }
            }
        }
    },
    {
        "name": "get_ftp_test_readiness",
        "description": (
            "Analyzes the athlete's training block progress, FTP staleness, recent eFTP power breakthroughs, "
            "Whoop recovery, 48h glycolytic fatigue clearance, and weekly schedule to determine if and when "
            "it is a good time to perform an FTP test, plus the optimal test protocol (20-min Coggan or Ramp)."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {}
        }
    },
    {
        "name": "clear_travel_recovery_week",
        "description": (
            "Clears/deactivates the Travel & Recovery Week tag (travel_recovery_week_active = False) "
            "and restores normal daily workout prescriptions, 3-day forecast, and training phase. "
            "Call this immediately whenever the athlete says the Travel & Rest/Recovery Week tag was set in error, "
            "asks to clear/remove that tag, or says they are back to normal training."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {}
        }
    },
    {
        "name": "pause_training_plan",
        "description": (
            "Pauses the athlete's training plan for a specific date window (e.g. an upcoming week of travel, vacation, or break) "
            "WITHOUT deleting their active target plans or Spiderweb goals, and automatically builds a progressive phase-back-in "
            "ramp-up period afterward (gradually scaling volume and intensity from Z1/Z2 aerobic re-entry to tempo/sweet spot). "
            "Use this whenever the athlete asks to pause their plan for travel/vacation/break or asks to build in a phase-back-in period."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "start_date": {
                    "type": "STRING",
                    "description": "Start date of the pause/travel window in ISO format YYYY-MM-DD."
                },
                "end_date": {
                    "type": "STRING",
                    "description": "End date of the pause/travel window in ISO format YYYY-MM-DD."
                },
                "ramp_days": {
                    "type": "INTEGER",
                    "description": "Optional number of phase-back-in days after end_date (1-14). Auto-calculated from pause length if omitted (e.g. 5 days for a 1-week trip)."
                },
                "reason": {
                    "type": "STRING",
                    "description": "Optional reason for the pause (e.g. 'Travel', 'Work trip', 'Vacation', 'Illness recovery')."
                },
                "mode": {
                    "type": "STRING",
                    "description": "'rest_or_mobility' (default, full rest & light mobility) or 'light_maintenance' (optional 30m Z1 spin/cross-training)."
                }
            },
            "required": ["start_date", "end_date"]
        }
    },
    {
        "name": "get_plan_pause_status",
        "description": (
            "Checks whether a training plan pause or phase-back-in ramp is currently scheduled, active, or in progress, "
            "returning the exact pause dates, ramp dates, and current phase-in progress."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {}
        }
    },
    {
        "name": "resume_or_clear_plan_pause",
        "description": (
            "Cancels/clears any scheduled or active training plan pause and phase-back-in ramp, "
            "immediately restoring normal daily workouts and 3-day forecast."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {}
        }
    }
]

def _resolve_activity_record(activity_id: str, user_id: str) -> Optional[Dict[str, Any]]:
    """Resolves an activity from SQLite by explicit ID, 'latest', or 'yesterday'."""
    conn = get_db_connection()
    c = conn.cursor()
    row = None
    act_param = str(activity_id).lower().strip()

    if act_param in ("latest", "recent", "today"):
        c.execute("SELECT * FROM strava_activities WHERE user_id = ? ORDER BY start_date DESC LIMIT 1", (user_id,))
        row = c.fetchone()

    elif act_param in ("yesterday", "previous", "prior"):
        today = get_athlete_date(user_id)
        yesterday_iso = (today - datetime.timedelta(days=1)).isoformat()
        c.execute("SELECT * FROM strava_activities WHERE user_id = ? AND start_date LIKE ? ORDER BY start_date DESC LIMIT 1", (user_id, f"{yesterday_iso}%"))
        row = c.fetchone()
        if not row:
            # Fallback to second-most recent
            c.execute("SELECT * FROM strava_activities WHERE user_id = ? ORDER BY start_date DESC LIMIT 2", (user_id,))
            rows = c.fetchall()
            if len(rows) > 1:
                row = rows[1]
            elif rows:
                row = rows[0]

    else:
        # Match by ID or partial name
        c.execute("SELECT * FROM strava_activities WHERE user_id = ? AND id = ?", (user_id, act_param))
        row = c.fetchone()
        if not row:
            c.execute("SELECT * FROM strava_activities WHERE user_id = ? AND name LIKE ? ORDER BY start_date DESC LIMIT 1", (user_id, f"%{act_param}%"))
            row = c.fetchone()

    conn.close()
    if row:
        return dict(row)
    return None

def _fetch_strava_api_activity(activity_id: str, user_id: str) -> Optional[Dict[str, Any]]:
    """Directly calls Strava API /activities/{id} to get laps, splits, and segment efforts."""
    tokens = get_setting("strava_tokens", {}, user_id=user_id)
    access_token = tokens.get("access_token") if isinstance(tokens, dict) else None
    if not access_token:
        return None

    headers = {"Authorization": f"Bearer {access_token}"}
    url = f"{STRAVA_API_BASE}/activities/{activity_id}"
    try:
        res = requests.get(url, headers=headers, timeout=8)
        if res.status_code == 401:
            refreshed = refresh_strava_token(user_id=user_id)
            if refreshed:
                headers = {"Authorization": f"Bearer {refreshed}"}
                res = requests.get(url, headers=headers, timeout=8)
        if res.status_code == 200:
            return res.json()
    except Exception as e:
        print(f"Error fetching Strava activity details: {e}")
    return None

def _fetch_strava_api_streams(activity_id: str, user_id: str) -> Optional[Dict[str, Any]]:
    """Fetches high-resolution second-by-second activity streams from Strava API."""
    tokens = get_setting("strava_tokens", {}, user_id=user_id)
    access_token = tokens.get("access_token") if isinstance(tokens, dict) else None
    if not access_token:
        return None

    headers = {"Authorization": f"Bearer {access_token}"}
    url = f"{STRAVA_API_BASE}/activities/{activity_id}/streams?keys=time,watts,heartrate,cadence,velocity_smooth&key_by_type=true"
    try:
        res = requests.get(url, headers=headers, timeout=8)
        if res.status_code == 401:
            refreshed = refresh_strava_token(user_id=user_id)
            if refreshed:
                headers = {"Authorization": f"Bearer {refreshed}"}
                res = requests.get(url, headers=headers, timeout=8)
        if res.status_code == 200:
            return res.json()
    except Exception as e:
        print(f"Error fetching Strava activity streams: {e}")
    return None

def tool_get_strava_activity_details(activity_id: str = "latest", user_id: Optional[str] = None) -> Dict[str, Any]:
    """Implementation of get_strava_activity_details tool."""
    uid = user_id or get_current_user_id()
    ftp = int(get_setting("athlete_ftp", 250, user_id=uid))

    db_rec = _resolve_activity_record(activity_id, uid)
    if not db_rec:
        return {
            "found": False,
            "error": f"No Strava activity found matching '{activity_id}'. Please sync Strava or check recent workouts.",
            "tool_summary": f"Could not locate activity '{activity_id}'"
        }

    numeric_id = extract_strava_id(db_rec)
    api_detail = _fetch_strava_api_activity(numeric_id, uid)

    # Blend API detail with DB record
    act_data = api_detail if api_detail else db_rec
    if not api_detail and db_rec.get("raw_json"):
        try:
            raw_parsed = json.loads(db_rec["raw_json"])
            if isinstance(raw_parsed, dict):
                act_data = {**raw_parsed, **db_rec}
        except Exception:
            pass

    # Extract local date
    local_start = resolve_strava_local_start(act_data, user_id=uid) or act_data.get("start_date", "")

    # Calculate 3-tier strain
    strain = calculate_activity_strain(act_data, ftp=ftp)

    # Format Laps
    laps_formatted = []
    raw_laps = act_data.get("laps") or []
    for l in raw_laps:
        l_dur = round(l.get("moving_time") or l.get("elapsed_time") or 0)
        l_dur_str = f"{l_dur // 60}:{l_dur % 60:02d}"
        laps_formatted.append({
            "lap_index": l.get("lap_index", len(laps_formatted) + 1),
            "name": l.get("name", f"Lap {len(laps_formatted) + 1}"),
            "duration": l_dur_str,
            "duration_sec": l_dur,
            "avg_watts": round(l.get("average_watts") or 0),
            "weighted_watts": round(l.get("weighted_average_watts") or l.get("average_watts") or 0),
            "pct_ftp": round(((l.get("weighted_average_watts") or l.get("average_watts") or 0) / float(ftp)) * 100) if ftp > 0 else 0,
            "avg_hr": round(l.get("average_heartrate") or 0),
            "max_hr": round(l.get("max_heartrate") or 0),
            "cadence": round(l.get("average_cadence") or 0)
        })

    # Segment efforts
    segments_formatted = []
    for s in (act_data.get("segment_efforts") or [])[:5]:
        segments_formatted.append({
            "name": s.get("name", "Segment"),
            "elapsed_time_sec": s.get("elapsed_time", 0),
            "avg_watts": round(s.get("average_watts") or 0),
            "avg_hr": round(s.get("average_heartrate") or 0),
            "pr_rank": s.get("pr_rank")
        })

    moving_sec = int(act_data.get("moving_time_sec") or act_data.get("moving_time") or 0)
    dur_min = round(moving_sec / 60.0, 1)
    dist_mi = round((act_data.get("distance_meters") or act_data.get("distance") or 0.0) / 1609.34, 1)
    np_watts = round(act_data.get("weighted_average_watts") or act_data.get("average_watts") or 0)
    pct_ftp = round((np_watts / float(ftp)) * 100) if ftp > 0 else 0

    return {
        "found": True,
        "activity_id": numeric_id,
        "name": act_data.get("name", "Workout"),
        "sport_type": act_data.get("sport_type") or act_data.get("type", "Ride"),
        "date": local_start[:10] if local_start else "Recent",
        "start_time_local": local_start[11:16] if len(local_start) > 16 else "",
        "duration_minutes": dur_min,
        "distance_miles": dist_mi,
        "elevation_gain_ft": round((act_data.get("total_elevation_gain") or 0.0) * 3.28084),
        "power_summary": {
            "average_watts": round(act_data.get("average_watts") or 0),
            "normalized_power_watts": np_watts,
            "pct_of_ftp": pct_ftp,
            "kilojoules": round(act_data.get("kilojoules") or 0),
            "cadence_avg_rpm": round(act_data.get("average_cadence") or 0)
        },
        "heart_rate_summary": {
            "avg_hr": round(act_data.get("average_heartrate") or 0),
            "max_hr": round(act_data.get("max_heartrate") or 0),
            "suffer_score": round(act_data.get("suffer_score") or 0)
        },
        "physiological_strain": {
            "total_xss": round(strain.get("total_xss", 0.0), 1),
            "low_aerobic_xss": round(strain.get("low_xss", 0.0), 1),
            "high_glycolytic_xss": round(strain.get("high_xss", 0.0), 1),
            "peak_neuromuscular_xss": round(strain.get("peak_xss", 0.0), 1),
            "focus_duration": strain.get("focus_duration", ""),
            "min_w_bal_remaining_pct": round(strain.get("min_w_bal_pct", 100.0), 1),
            "anaerobic_battery_depleted_pct": round(strain.get("battery_depleted_pct", 0.0), 1)
        },
        "laps": laps_formatted,
        "has_laps": len(laps_formatted) > 0,
        "segment_efforts": segments_formatted,
        "tool_summary": f"Analyzed ride data & {len(laps_formatted)} laps for '{act_data.get('name')}' ({dur_min}m, {np_watts}W NP, {round(strain.get('total_xss', 0))} XSS)"
    }

def tool_get_strava_activity_streams_and_power_curve(activity_id: str = "latest", user_id: Optional[str] = None) -> Dict[str, Any]:
    """Analyzes streams to extract power curve and cardiac drift."""
    uid = user_id or get_current_user_id()
    ftp = int(get_setting("athlete_ftp", 250, user_id=uid))

    db_rec = _resolve_activity_record(activity_id, uid)
    if not db_rec:
        return {
            "found": False,
            "error": f"No activity found matching '{activity_id}'.",
            "tool_summary": f"Could not find activity '{activity_id}'"
        }

    numeric_id = extract_strava_id(db_rec)
    streams = _fetch_strava_api_streams(numeric_id, uid)
    act_name = db_rec.get("name", "Workout")

    # If streams available, compute sliding window peak powers
    watts_data = streams.get("watts", {}).get("data", []) if streams else []
    hr_data = streams.get("heartrate", {}).get("data", []) if streams else []
    time_data = streams.get("time", {}).get("data", []) if streams else []

    peak_curve = {}
    aerobic_decoupling_pct = None
    decoupling_assessment = "Streams not available; cardiac drift estimated from lap heart rate."

    if watts_data:
        n = len(watts_data)
        # Compute sliding windows
        def sliding_peak(window_sec):
            if n < window_sec:
                return round(sum(watts_data) / max(1, n))
            cur = sum(watts_data[:window_sec])
            m = cur
            for i in range(window_sec, n):
                cur += watts_data[i] - watts_data[i - window_sec]
                if cur > m:
                    m = cur
            return round(m / window_sec)

        peak_curve = {
            "peak_5s_sprint_watts": sliding_peak(5),
            "peak_15s_sprint_watts": sliding_peak(15),
            "peak_30s_watts": sliding_peak(30),
            "peak_1m_anaerobic_watts": sliding_peak(60),
            "peak_3m_vo2max_watts": sliding_peak(180),
            "peak_5m_vo2max_watts": sliding_peak(300),
            "peak_10m_threshold_watts": sliding_peak(600),
            "peak_20m_threshold_watts": sliding_peak(1200) if n >= 1200 else None
        }

        # Aerobic Decoupling (Pw:HR)
        if hr_data and len(hr_data) == n and n >= 600:
            half = n // 2
            p1 = sum(watts_data[:half]) / half
            hr1 = sum(hr_data[:half]) / half
            p2 = sum(watts_data[half:]) / (n - half)
            hr2 = sum(hr_data[half:]) / (n - half)

            ratio1 = p1 / hr1 if hr1 > 0 else 0
            ratio2 = p2 / hr2 if hr2 > 0 else 0
            if ratio1 > 0:
                aerobic_decoupling_pct = round(((ratio1 - ratio2) / ratio1) * 100.0, 1)
                if aerobic_decoupling_pct < 4.0:
                    decoupling_assessment = f"Excellent aerobic stability ({aerobic_decoupling_pct}% drift). Minimal cardiac strain over duration."
                elif aerobic_decoupling_pct < 8.0:
                    decoupling_assessment = f"Normal aerobic drift ({aerobic_decoupling_pct}%). Well within expected physiological tolerance."
                else:
                    decoupling_assessment = f"Elevated cardiac drift ({aerobic_decoupling_pct}%). Power-to-HR decoupled significantly in second half (fatigue or hydration)."

    else:
        # Fallback estimated power curve from NP and average watts
        np_w = float(db_rec.get("weighted_average_watts") or db_rec.get("average_watts") or ftp)
        peak_curve = {
            "peak_5s_sprint_watts": round(np_w * 1.6),
            "peak_1m_anaerobic_watts": round(np_w * 1.35),
            "peak_5m_vo2max_watts": round(np_w * 1.15),
            "peak_20m_threshold_watts": round(np_w * 1.02)
        }

    return {
        "found": True,
        "activity_id": numeric_id,
        "name": act_name,
        "power_curve": peak_curve,
        "aerobic_decoupling_pct": aerobic_decoupling_pct,
        "cardiac_drift_assessment": decoupling_assessment,
        "has_high_resolution_streams": bool(watts_data),
        "tool_summary": f"Calculated power curve & cardiac drift for '{act_name}' (Peak 5m: {peak_curve.get('peak_5m_vo2max_watts')}W)"
    }

def tool_search_strava_activities(
    query: str = "",
    sport_type: str = "All",
    days_back: int = 30,
    limit: int = 5,
    user_id: Optional[str] = None
) -> Dict[str, Any]:
    """Searches athlete's Strava workouts in SQLite."""
    uid = user_id or get_current_user_id()
    ftp = int(get_setting("athlete_ftp", 250, user_id=uid))

    conn = get_db_connection()
    c = conn.cursor()

    cutoff_date = (get_athlete_date(uid) - datetime.timedelta(days=days_back)).isoformat()
    sql = "SELECT * FROM strava_activities WHERE user_id = ? AND start_date >= ?"
    params = [uid, cutoff_date]

    if query and query.strip():
        sql += " AND (name LIKE ? OR sport_type LIKE ?)"
        q_term = f"%{query.strip()}%"
        params.extend([q_term, q_term])

    if sport_type and sport_type != "All":
        sql += " AND sport_type = ?"
        params.append(sport_type)

    sql += " ORDER BY start_date DESC LIMIT ?"
    params.append(min(limit, 10))

    c.execute(sql, tuple(params))
    rows = c.fetchall()
    conn.close()

    results = []
    for r in rows:
        act = dict(r)
        np_w = round(act.get("weighted_average_watts") or act.get("average_watts") or 0)
        dur_m = round((act.get("moving_time_sec") or 0) / 60.0)
        dist_mi = round((act.get("distance_meters") or 0.0) / 1609.34, 1)
        strain = calculate_activity_strain(act, ftp=ftp)
        results.append({
            "id": extract_strava_id(act),
            "name": act.get("name"),
            "date": str(act.get("start_date", ""))[:10],
            "sport": act.get("sport_type", "Ride"),
            "duration_min": dur_m,
            "distance_miles": dist_mi,
            "normalized_power_watts": np_w,
            "pct_ftp": round((np_w / float(ftp)) * 100) if ftp > 0 else 0,
            "tss": round(act.get("suffer_score") or 0),
            "total_xss": round(strain.get("total_xss", 0.0)),
            "focus": strain.get("focus_duration", "")
        })

    return {
        "count": len(results),
        "activities": results,
        "tool_summary": f"Found {len(results)} matching Strava workouts over past {days_back} days"
    }

def tool_get_whoop_biometrics_timeline(days: int = 7, user_id: Optional[str] = None) -> Dict[str, Any]:
    """Retrieves Whoop recovery, HRV, sleep, and strain timeline."""
    uid = user_id or get_current_user_id()
    today_dt = get_athlete_date(uid)
    today_iso = today_dt.isoformat()
    yesterday_iso = (today_dt - datetime.timedelta(days=1)).isoformat()

    conn = get_db_connection()
    c = conn.cursor()

    c.execute("""
        SELECT date, recovery_score, hrv_rmssd, resting_heart_rate,
               sleep_performance, sleep_duration_hours, day_strain
        FROM whoop_metrics
        WHERE user_id = ?
        ORDER BY date DESC
        LIMIT ?
    """, (uid, min(days, 14)))
    rows = c.fetchall()
    conn.close()

    timeline = []
    for r in rows:
        d_str = str(r["date"] or "")[:10]
        if d_str == today_iso:
            rel_day = "TODAY (this morning)"
        elif d_str == yesterday_iso:
            rel_day = "YESTERDAY (yesterday morning)"
        else:
            rel_day = d_str
        rec = int(r["recovery_score"] or 50)
        zone = "Green" if rec >= 67 else ("Red" if rec < 34 else "Yellow")
        timeline.append({
            "date": d_str,
            "relative_day": rel_day,
            "morning_recovery_score_pct": rec,
            "recovery_score_pct": rec,
            "recovery_zone": zone,
            "hrv_rmssd_ms": round(float(r["hrv_rmssd"] or 0.0), 1),
            "resting_heart_rate_bpm": int(r["resting_heart_rate"] or 0),
            "sleep_performance_pct": int(r["sleep_performance"] or 0),
            "sleep_duration_hours": round(float(r["sleep_duration_hours"] or 0.0), 1),
            "daytime_strain_after_waking": round(float(r["day_strain"] or 0.0), 1),
            "day_strain": round(float(r["day_strain"] or 0.0), 1)
        })

    return {
        "today_date": today_iso,
        "count": len(timeline),
        "timeline_semantics": (
            "CAUSAL ORDER ON EACH DATE D: There is strictly ONE Whoop recovery score per calendar day, finalized UPON WAKING "
            "from day D-1's activities/strain and overnight sleep. All rides and daytime_strain_after_waking on day D occur AFTER "
            "day D's morning recovery was already set—so a ride on day D CANNOT cause day D's morning recovery; it affects day D+1's morning recovery."
        ),
        "timeline": timeline,
        "tool_summary": f"Retrieved {len(timeline)} days of Whoop biometric recovery history"
    }


def tool_search_workout_archive_and_library(
    query: str = "",
    zone: str = "all",
    source: str = "all",
    duration_min: int = 60,
    user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Searches the athlete's saved Workout Archive and the structured Coach Library."""
    uid = user_id or get_current_user_id()
    ftp = int(get_setting("athlete_ftp", 250, user_id=uid))
    from app.services.workout_archive_service import (
        get_archived_workouts,
        get_workout_library,
    )

    src = (source or "all").strip().lower()
    archived_items = []
    library_items = []

    if src in ("all", "archive"):
        for w in get_archived_workouts(user_id=uid, ftp=ftp, query=query)[:15]:
            archived_items.append({
                "id": w.get("id"),
                "title": w.get("title"),
                "date": w.get("date"),
                "status": w.get("status"),
                "focus_area": w.get("focus_area"),
                "duration_minutes": w.get("duration_minutes"),
                "estimated_tss": w.get("estimated_tss"),
                "normalized_power_watts": w.get("normalized_power_watts"),
                "total_xss": w.get("total_xss"),
                "source": "archive",
            })

    if src in ("all", "library"):
        for w in get_workout_library(ftp=ftp, duration_min=duration_min, zone_filter=zone, query=query):
            library_items.append({
                "id": w.get("id"),
                "archetype_id": w.get("archetype_id"),
                "title": w.get("title"),
                "zone": w.get("zone"),
                "zone_label": w.get("zone_label"),
                "focus_area": w.get("focus_area"),
                "duration_minutes": w.get("duration_minutes"),
                "estimated_tss": w.get("estimated_tss"),
                "normalized_power_watts": w.get("normalized_power_watts"),
                "total_xss": w.get("total_xss"),
                "source": "library",
            })

    return {
        "ftp": ftp,
        "archive_count": len(archived_items),
        "library_count": len(library_items),
        "archive_workouts": archived_items,
        "library_workouts": library_items,
        "tool_summary": f"Found {len(archived_items)} archived workouts and {len(library_items)} library archetypes",
    }


def tool_customize_and_save_workout(
    workout_id: Optional[str] = None,
    archetype_id: Optional[str] = None,
    query: Optional[str] = None,
    new_title: Optional[str] = None,
    duration_min: Optional[int] = None,
    intensity_adjust_pct: int = 0,
    notes: Optional[str] = None,
    user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Loads a workout from archive or library, customizes it, and saves to the user's archive."""
    uid = user_id or get_current_user_id()
    ftp = int(get_setting("athlete_ftp", 250, user_id=uid))
    from app.services.workout_archive_service import (
        adjust_workout_structure,
        resolve_workout_by_identifier,
        save_custom_workout,
    )

    target_dur = int(duration_min) if duration_min else 60
    base = resolve_workout_by_identifier(
        workout_id=workout_id,
        archetype_id=archetype_id,
        query=query,
        duration_min=target_dur,
        ftp=ftp,
        user_id=uid,
    )
    if not base:
        return {
            "success": False,
            "error": "Could not find a matching workout in your Archive or Library.",
            "tool_summary": "Workout not found for customization",
        }

    customized = adjust_workout_structure(
        base,
        target_duration_min=duration_min,
        intensity_adjust_pct=int(intensity_adjust_pct or 0),
        ftp=ftp,
    )
    if new_title and new_title.strip():
        customized["title"] = new_title.strip()
    if notes and notes.strip():
        customized["ai_rationale"] = notes.strip()
        customized["description"] = notes.strip()
    # Force minting a new custom archive ID when cloning from library
    if str(customized.get("id", "")).startswith("lib_"):
        customized["id"] = ""
    customized["status"] = "archived"

    saved = save_custom_workout(customized, user_id=uid, ftp=ftp)
    return {
        "success": True,
        "workout": {
            "id": saved["id"],
            "title": saved["title"],
            "duration_minutes": saved["duration_minutes"],
            "estimated_tss": saved["estimated_tss"],
            "normalized_power_watts": saved.get("normalized_power_watts"),
            "intensity_factor": saved.get("intensity_factor"),
            "total_xss": saved.get("total_xss"),
            "date": saved.get("date"),
        },
        "tool_summary": f"Customized and saved '{saved['title']}' ({saved['duration_minutes']}m, {saved['estimated_tss']} TSS) to Workout Archive",
    }


def tool_send_workout_to_zwift(
    workout_id: Optional[str] = None,
    archetype_id: Optional[str] = None,
    query: Optional[str] = None,
    target_date: Optional[str] = None,
    duration_min: Optional[int] = None,
    intensity_adjust_pct: int = 0,
    user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Resolves a workout from archive/library, optionally adjusts it, and pushes it to Zwift via Intervals.icu."""
    uid = user_id or get_current_user_id()
    athlete_id = get_setting("intervals_athlete_id", "", user_id=uid)
    api_key = get_setting("intervals_icu_api_key", "", user_id=uid)
    if not athlete_id or not api_key or "•" in api_key or "\u2022" in api_key:
        return {
            "success": False,
            "error": "Intervals.icu API Key is not configured. Open Settings (⚙️) to add your Intervals.icu Athlete ID and API Key.",
            "tool_summary": "Zwift push blocked: Intervals.icu credentials not configured",
        }

    ftp = int(get_setting("athlete_ftp", 250, user_id=uid))
    from app.services.workout_archive_service import (
        adjust_workout_structure,
        resolve_workout_by_identifier,
        save_custom_workout,
    )
    from app.services.zwift_service import push_to_intervals_icu

    target_dur = int(duration_min) if duration_min else 60
    base = resolve_workout_by_identifier(
        workout_id=workout_id,
        archetype_id=archetype_id,
        query=query,
        duration_min=target_dur,
        ftp=ftp,
        user_id=uid,
    )
    if not base:
        return {
            "success": False,
            "error": "Could not find a matching workout in your Archive or Library.",
            "tool_summary": "Workout not found for Zwift push",
        }

    if duration_min or (intensity_adjust_pct and intensity_adjust_pct != 0):
        workout = adjust_workout_structure(
            base,
            target_duration_min=duration_min,
            intensity_adjust_pct=int(intensity_adjust_pct or 0),
            ftp=ftp,
        )
    else:
        workout = base

    push_date = target_date or get_athlete_date(uid).isoformat()
    res = push_to_intervals_icu(athlete_id, api_key, workout, push_date, ftp=ftp)
    if res.get("success"):
        workout["pushed_to_zwift"] = True
        workout["synced_to_zwift"] = True
        workout["badge"] = "🚀 Sent to Zwift"
        workout["badge_color"] = "cyan"
        workout["date"] = push_date
        workout["status"] = "scheduled"
        saved = save_custom_workout(workout, user_id=uid, ftp=ftp)

        today_iso = get_athlete_date(uid).isoformat()
        if push_date == today_iso:
            from app.routers.workouts import USER_OPTIONS_CACHE, USER_WORKOUT_CACHE
            wc = USER_WORKOUT_CACHE.setdefault(uid, {})
            oc = USER_OPTIONS_CACHE.setdefault(uid, {})
            wc.clear()
            wc.update(saved)
            oc[saved["id"]] = saved

        return {
            "success": True,
            "date": push_date,
            "workout_id": saved["id"],
            "title": saved["title"],
            "duration_minutes": saved["duration_minutes"],
            "estimated_tss": saved["estimated_tss"],
            "message": res.get("message"),
            "tool_summary": f"Sent '{saved['title']}' ({saved['duration_minutes']}m, {saved['estimated_tss']} TSS) to Zwift for {push_date}",
        }

    return {
        "success": False,
        "error": res.get("error", "Failed to push workout to Zwift."),
        "tool_summary": f"Zwift push failed: {res.get('error', 'Unknown error')}",
    }


def execute_coach_tool(name: str, args: Dict[str, Any], user_id: Optional[str] = None) -> Dict[str, Any]:
    """Dispatcher executing Gemini tool calls."""
    uid = user_id or get_current_user_id()
    if name == "get_strava_activity_details":
        return tool_get_strava_activity_details(activity_id=args.get("activity_id", "latest"), user_id=uid)
    elif name == "get_strava_activity_streams_and_power_curve":
        return tool_get_strava_activity_streams_and_power_curve(activity_id=args.get("activity_id", "latest"), user_id=uid)
    elif name == "search_strava_activities":
        return tool_search_strava_activities(
            query=args.get("query", ""),
            sport_type=args.get("sport_type", "All"),
            days_back=int(args.get("days_back") or 30),
            limit=int(args.get("limit") or 5),
            user_id=uid
        )
    elif name == "get_whoop_biometrics_timeline":
        return tool_get_whoop_biometrics_timeline(days=int(args.get("days") or 7), user_id=uid)
    elif name == "get_active_spiderweb_goal":
        from app.services.power_profile_service import get_power_spiderweb_profile
        profile = get_power_spiderweb_profile(user_id=uid)
        goal = profile.get("active_goal")
        return {
            "has_active_goal": bool(goal),
            "goal": goal,
            "current_phenotype": profile["phenotype"]["title"],
            "tool_summary": f"Active Spiderweb Goal: {goal.get('target_title') if goal else 'None configured'}"
        }
    elif name == "set_spiderweb_goal":
        from app.services.power_profile_service import set_active_spiderweb_goal, get_power_spiderweb_profile
        g = set_active_spiderweb_goal(args, user_id=uid)
        prof = get_power_spiderweb_profile(user_id=uid)
        return {
            "success": True,
            "goal": g,
            "progress_pct": prof.get("active_goal", {}).get("progress_pct", 0.0),
            "tool_summary": f"Configured active spiderweb training goal: {g.get('target_title')}"
        }
    elif name == "search_workout_archive_and_library":
        return tool_search_workout_archive_and_library(
            query=args.get("query", ""),
            zone=args.get("zone", "all"),
            source=args.get("source", "all"),
            duration_min=int(args.get("duration_min") or 60),
            user_id=uid,
        )
    elif name == "customize_and_save_workout":
        return tool_customize_and_save_workout(
            workout_id=args.get("workout_id"),
            archetype_id=args.get("archetype_id"),
            query=args.get("query"),
            new_title=args.get("new_title"),
            duration_min=args.get("duration_min"),
            intensity_adjust_pct=int(args.get("intensity_adjust_pct") or 0),
            notes=args.get("notes"),
            user_id=uid,
        )
    elif name == "send_workout_to_zwift":
        return tool_send_workout_to_zwift(
            workout_id=args.get("workout_id"),
            archetype_id=args.get("archetype_id"),
            query=args.get("query"),
            target_date=args.get("target_date"),
            duration_min=args.get("duration_min"),
            intensity_adjust_pct=int(args.get("intensity_adjust_pct") or 0),
            user_id=uid,
        )
    elif name == "get_ftp_test_readiness":
        from app.services.ftp_test_service import evaluate_ftp_test_readiness
        res = evaluate_ftp_test_readiness(user_id=uid)
        res["tool_summary"] = f"FTP Test Readiness: {res['status_label']} ({res['readiness_score']}/100) — {res['headline']}"
        return res
    elif name == "clear_travel_recovery_week":
        from app.services.plan_service import execute_clear_travel_recovery_week
        res = execute_clear_travel_recovery_week(user_id=uid)
        res["tool_summary"] = "Cleared Travel & Recovery Week tag and restored normal training schedule"
        return res
    elif name == "pause_training_plan":
        from app.services.plan_service import schedule_plan_pause_and_ramp
        res = schedule_plan_pause_and_ramp(
            pause_start=args.get("start_date", ""),
            pause_end=args.get("end_date", ""),
            ramp_days=args.get("ramp_days"),
            reason=args.get("reason") or "Travel / Break",
            mode=args.get("mode") or "rest_or_mobility",
            user_id=uid,
        )
        if res.get("success"):
            cfg = res.get("pause_config", {})
            res["tool_summary"] = (
                f"Paused training plan {cfg.get('pause_start')} to {cfg.get('pause_end')} ({cfg.get('reason')}) "
                f"with {cfg.get('ramp_days')}-day phase-back-in ({cfg.get('ramp_start')} to {cfg.get('ramp_end')})"
            )
        else:
            res["tool_summary"] = f"Failed to pause training plan: {res.get('error', 'Unknown error')}"
        return res
    elif name == "get_plan_pause_status":
        from app.services.plan_service import get_plan_pause_state
        st = get_plan_pause_state(user_id=uid)
        if st.get("configured"):
            summary = f"Plan pause status: {st['status']} ({st['pause_start']} to {st['pause_end']}, ramp {st['ramp_start']} to {st['ramp_end']})"
        else:
            summary = "No active or scheduled training plan pause"
        return {**st, "tool_summary": summary}
    elif name == "resume_or_clear_plan_pause":
        from app.services.plan_service import clear_plan_pause
        res = clear_plan_pause(user_id=uid)
        res["tool_summary"] = "Cleared scheduled/active plan pause and restored normal training"
        return res
    else:
        return {"error": f"Unknown tool '{name}'", "tool_summary": f"Unknown tool '{name}'"}
