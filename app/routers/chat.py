import json
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from typing import Optional, List, Dict, Any

from app.database import (
    get_setting, set_setting, get_current_user_id, get_athlete_date, GUEST_USER_ID,
    get_athlete_timezone_name, get_athlete_weight_kg,
    set_current_user_context, reset_current_user_context,
    set_current_timezone_context, reset_current_timezone_context,
    get_coach_chat_messages, clear_coach_chat_messages,
    get_coach_conversation_memory, clear_coach_conversation_memory,
    mark_coach_chat_action_applied, get_upcoming_scheduled_workouts
)
from app.routers.settings import require_authenticated_user
from app.services.coach_chat_service import (
    handle_coach_chat, stream_coach_chat, compile_athlete_context, get_gemini_api_key,
    maybe_update_conversation_memory
)
from app.services.gemini_client import get_active_gemini_model

router = APIRouter(prefix="/api/chat", tags=["chat"])

class ChatMessagePayload(BaseModel):
    message: str
    history: Optional[List[Dict[str, str]]] = []

class SaveApiKeyPayload(BaseModel):
    api_key: str

@router.post("")
def chat_with_coach_endpoint(payload: ChatMessagePayload):
    """
    Interactive chat with PowerSync AI Coach:
    Injects full athlete telemetry into Google Gemini Interactions API or the sports-science engine.
    """
    if get_current_user_id() == GUEST_USER_ID:
        raise HTTPException(status_code=401, detail="Sign in required to chat with AI Coach.")
    if not payload.message or not payload.message.strip():
        raise HTTPException(status_code=400, detail="Message cannot be empty.")
        
    try:
        result = handle_coach_chat(payload.message.strip(), payload.history or [])
        return result
    except Exception as e:
        print(f"Error handling coach chat: {e}")
        raise HTTPException(status_code=500, detail=f"Coach chatbot error: {str(e)}")


@router.post("/stream")
def stream_chat_with_coach_endpoint(payload: ChatMessagePayload):
    """
    Real-time Server-Sent Events (SSE) endpoint for the Directeur Sportive chat.
    Streams ``status``, ``tool``, ``delta``, and ``done`` events using the
    official ``google-genai`` Interactions API with per-user context isolation.
    """
    uid = get_current_user_id()
    if uid == GUEST_USER_ID:
        raise HTTPException(status_code=401, detail="Sign in required to chat with AI Coach.")
    if not payload.message or not payload.message.strip():
        raise HTTPException(status_code=400, detail="Message cannot be empty.")

    tz_name = get_athlete_timezone_name(uid)
    msg_clean = payload.message.strip()
    history = payload.history or []

    def event_generator():
        gen = stream_coach_chat(msg_clean, history)
        while True:
            token = set_current_user_context(uid)
            tz_token = set_current_timezone_context(tz_name)
            try:
                event_name, data = next(gen)
            except StopIteration:
                break
            except Exception as e:
                print(f"Error streaming coach chat: {e}")
                yield f"event: error\ndata: {json.dumps({'detail': str(e)})}\n\n"
                break
            finally:
                reset_current_timezone_context(tz_token)
                reset_current_user_context(token)
            yield f"event: {event_name}\ndata: {json.dumps(data, default=str)}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )

@router.get("/history")
def get_chat_history_endpoint(limit: int = 50):
    """Returns persisted conversation history and distilled long-term memory for the current user."""
    uid = get_current_user_id()
    safe_limit = max(1, min(int(limit or 50), 200))
    messages = get_coach_chat_messages(limit=safe_limit, user_id=uid)
    try:
        today_iso = get_athlete_date(uid).isoformat()
        scheduled = get_upcoming_scheduled_workouts(today_iso, user_id=uid)
        sched_by_date = {}
        for sw in scheduled:
            d = str(sw.get("date") or "")[:10]
            if d:
                sched_by_date.setdefault(d, []).append(sw)
        for msg in messages:
            pa = msg.get("proposed_action")
            if not isinstance(pa, dict):
                continue
            act_type = pa.get("action_type")
            if act_type in ("schedule_workout", "apply_today_workout"):
                t_date = str(pa.get("target_date") or (today_iso if act_type == "apply_today_workout" else ""))[:10]
                if t_date and t_date in sched_by_date:
                    pa_title = str(pa.get("title") or "").strip().lower()
                    for sw in sched_by_date[t_date]:
                        sw_title = str(sw.get("title") or "").strip().lower()
                        if not pa_title or not sw_title or pa_title == sw_title or pa_title in sw_title or sw_title in pa_title:
                            pa["already_applied"] = True
                            break
    except Exception:
        pass
    memory = get_coach_conversation_memory(user_id=uid)
    return {
        "success": True,
        "messages": messages,
        "memory": {
            "summary": memory.get("summary", ""),
            "key_facts": memory.get("key_facts", []),
            "updated_at": memory.get("updated_at")
        }
    }

@router.delete("/history")
def clear_chat_history_endpoint(clear_memory: bool = False):
    """
    Clears persisted chat transcript for the current user.
    By default, distills any unsummarized turns into long-term memory before clearing the transcript,
    unless clear_memory=true is passed.
    """
    uid = get_current_user_id()
    if uid == GUEST_USER_ID:
        raise HTTPException(status_code=401, detail="Sign in required.")
    if clear_memory:
        deleted = clear_coach_chat_messages(user_id=uid)
        clear_coach_conversation_memory(user_id=uid)
    else:
        try:
            maybe_update_conversation_memory(uid, api_key=get_gemini_api_key(), force_all=True)
        except Exception as e:
            print(f"Error distilling memory before clear: {e}")
        deleted = clear_coach_chat_messages(user_id=uid)

    memory = get_coach_conversation_memory(user_id=uid)
    return {
        "success": True,
        "cleared_messages": deleted,
        "cleared_memory": clear_memory,
        "memory": {
            "summary": memory.get("summary", ""),
            "key_facts": memory.get("key_facts", []),
            "updated_at": memory.get("updated_at")
        }
    }

@router.delete("/memory")
def clear_chat_memory_endpoint():
    """Clears distilled long-term conversation memory for the current user."""
    uid = get_current_user_id()
    if uid == GUEST_USER_ID:
        raise HTTPException(status_code=401, detail="Sign in required.")
    clear_coach_conversation_memory(user_id=uid)
    return {"success": True, "message": "Long-term coach memory cleared."}

@router.get("/status")
def get_chat_status():
    """Returns Gemini readiness, athlete snapshot summary, and suggested starter questions."""
    key = get_gemini_api_key()
    snapshot = compile_athlete_context()
    rec = snapshot["whoop_readiness_today"]["recovery_score_pct"]
    dur = snapshot["today_prescribed_workout"]["duration_minutes"]
    workout = snapshot["today_prescribed_workout"]["title"]

    model_name = get_active_gemini_model()

    suggested = [
        f"🎯 How should I tackle today's {workout} with my {rec}% recovery?",
        "📊 Breakdown my interval laps and power on my latest ride",
        "⚡ What was my peak 5-minute power and cardiac drift yesterday?",
        "🔍 Search my recent sweet spot workouts and compare my normalized power",
        "🥪 What is my ideal carbohydrate & hydration fueling plan?"
    ]

    return {
        "success": True,
        "gemini_configured": bool(key),
        "gemini_model": model_name if key else None,
        "gemini_status_text": f"Connected ({model_name} • Strava & Whoop Tools)" if key else "Not connected",
        "tools_enabled": bool(key),
        "athlete_ftp": snapshot["athlete"]["ftp_watts"],
        "recovery_score": rec,
        "active_workout": workout,
        "suggested_questions": suggested
    }

class TestConnectionPayload(BaseModel):
    api_key: Optional[str] = None

@router.post("/test-connection", dependencies=[Depends(require_authenticated_user)])
def test_gemini_connection_endpoint(payload: Optional[TestConnectionPayload] = None):
    """Live-tests the Google Gemini API connection using the provided or saved key."""
    key = (payload.api_key.strip() if payload and payload.api_key else "") or get_gemini_api_key()
    if not key or "•" in key:
        return {"success": False, "message": "No valid Gemini API key found to test."}

    from app.services.coach_chat_service import call_gemini_api, get_last_gemini_error
    reply, _ = call_gemini_api(key, "You are a cycling coach.", [], "Ping test")
    if reply:
        model = get_active_gemini_model()
        return {
            "success": True,
            "model": model,
            "message": f"Successfully connected to Google Gemini ({model})!"
        }
    err_detail = get_last_gemini_error()
    return {
        "success": False,
        "message": f"Could not connect to Gemini API{f' ({err_detail})' if err_detail else '. Please check your key or network connection.'}"
    }

@router.post("/save-key", dependencies=[Depends(require_authenticated_user)])
def save_gemini_key_endpoint(payload: SaveApiKeyPayload, uid: str = Depends(require_authenticated_user)):
    """Allows athlete to save or update Gemini API key directly from the chat interface."""
    key = payload.api_key.strip()
    if not key or len(key) < 20:
        raise HTTPException(status_code=400, detail="Invalid Gemini API key provided.")
    set_setting("gemini_api_key", key, user_id=uid)
    return {
        "success": True,
        "message": "Google Gemini API key saved! AI Coach is now fully powered by Gemini."
    }

def _clean_int(val: Any, default: int = 0) -> int:
    if val is None:
        return default
    if isinstance(val, (int, float)):
        return int(val)
    import re
    match = re.search(r'\d+', str(val))
    if match:
        try:
            return int(match.group(0))
        except (ValueError, TypeError):
            return default
    return default

def _clean_float(val: Any, default: float = 0.0) -> float:
    if val is None:
        return default
    if isinstance(val, (int, float)):
        return float(val)
    import re
    match = re.search(r'[\d.]+', str(val))
    if match:
        try:
            return float(match.group(0))
        except (ValueError, TypeError):
            return default
    return default

class ApplyChatActionPayload(BaseModel):
    action_type: str  # "apply_today_workout" | "schedule_upcoming_plan"
    action_data: Dict[str, Any]
    message_id: Optional[int] = None

@router.post("/apply-action")
def apply_chat_action_endpoint(payload: ApplyChatActionPayload):
    """
    Applies a workout or target plan proposed in coach chat directly to the dashboard.
    """
    if get_current_user_id() == GUEST_USER_ID:
        raise HTTPException(status_code=401, detail="Sign in required to apply coach actions.")
    try:
        action_type = payload.action_type
        data = payload.action_data or {}
        import datetime
        uid = get_current_user_id()
        ftp = _clean_int(get_setting("athlete_ftp", 250, user_id=uid), 250)

        if action_type == "apply_today_workout":
            from app.routers.workouts import get_current_workout_cache, get_current_options_cache
            from app.services.zwift_service import generate_zwo_xml, generate_intervals_icu_text, reconcile_workout_intervals
            from app.services.fueling_service import generate_fueling_plan
            from app.database import get_db_connection
            from app.services.strava_service import get_strava_trailing_stats

            title = data.get("title") or "Coach Tailored Workout"
            duration = _clean_int(data.get("duration_minutes"), 45)
            focus = data.get("focus_area") or data.get("intensity_type") or "Adaptive Training"
            tss = _clean_int(data.get("estimated_tss"), round(duration * 0.75))
            raw_intervals = data.get("intervals") or [
                {"type": "Warmup", "duration_sec": 300, "power_low_pct": 50, "power_high_pct": 65, "cadence": 88, "name": "Warmup"},
                {"type": "SteadyState", "duration_sec": max(300, (duration * 60) - 600), "power_pct": 75, "cadence": 90, "name": "Main Set"},
                {"type": "Cooldown", "duration_sec": 300, "power_low_pct": 55, "power_high_pct": 40, "cadence": 80, "name": "Cooldown"}
            ]
            intervals = reconcile_workout_intervals(raw_intervals, duration, ftp=ftp)

            today_iso = get_athlete_date().isoformat()
            from app.database import save_scheduled_workout
            from app.services.ai_coach import enrich_workout_strain

            workout_obj = {
                "id": "workout_primary",
                "option_type": "coach_chat",
                "badge": "⭐ Coach's Choice",
                "badge_color": "emerald",
                "title": title,
                "description": data.get("description") or f"Collaborative session crafted with AI Coach ({duration}m, ~{tss} TSS).",
                "focus_area": focus,
                "duration_minutes": duration,
                "estimated_tss": tss,
                "ai_rationale": data.get("ai_rationale") or "Prescribed directly from your coach consultation. Calibrated for your current recovery and training phase.",
                "intervals": intervals,
                "coach_prescribed": True
            }
            workout_obj["zwo_content"] = generate_zwo_xml(workout_obj, ftp)
            workout_obj["intervals_icu_text"] = generate_intervals_icu_text(workout_obj, ftp=ftp)
            workout_obj = enrich_workout_strain(workout_obj, ftp)

            save_scheduled_workout(workout_obj, today_iso, user_id=uid)
            mark_coach_chat_action_applied(
                "apply_today_workout",
                target_date=today_iso,
                title=title,
                message_id=payload.message_id,
                user_id=uid,
            )
            set_setting("cached_daily_debrief", None, user_id=uid)

            workout_cache = get_current_workout_cache()
            options_cache = get_current_options_cache()
            workout_cache.clear()
            workout_cache.update(workout_obj)

            remaining_options = [
                opt for opt_id, opt in options_cache.items()
                if opt_id not in ("workout_primary", "workout_coach_prescribed")
            ]
            options_cache.clear()
            options_cache["workout_primary"] = workout_obj
            for opt in remaining_options[:2]:
                options_cache[opt["id"]] = opt

            # Calculate fueling plan
            uid = get_current_user_id()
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

            fueling = generate_fueling_plan(
                duration_min=duration,
                distance_miles=float(data.get("distance_miles") or 0.0),
                avg_power_watts=round(ftp * 0.70),
                ftp=ftp,
                intensity_type=focus,
                ride_title=title,
                athlete_weight_kg=get_athlete_weight_kg(user_id=uid),
                temp_f=74,
                humidity_pct=50,
                is_outdoor=bool(data.get("distance_miles")),
                recovery_score=rec_score,
                trailing_strain_avg=trailing_strain,
                yesterday_tss=yesterday_tss
            )

            return {
                "success": True,
                "action_type": "apply_today_workout",
                "message": f"Applied '{title}' as Coach's Choice for Today's Training!",
                "active_workout": workout_obj,
                "options": list(options_cache.values()),
                "fueling_plan": fueling
            }

        elif action_type == "schedule_workout":
            from app.services.zwift_service import generate_zwo_xml, generate_intervals_icu_text, push_to_intervals_icu, reconcile_workout_intervals
            from app.database import save_scheduled_workout
            from app.services.ai_coach import enrich_workout_strain

            target_date = data.get("target_date")
            today_str = get_athlete_date().isoformat()
            if not target_date or target_date == "tomorrow":
                target_date = (get_athlete_date() + datetime.timedelta(days=1)).isoformat()
            is_for_today = (target_date == today_str)

            ftp = _clean_int(get_setting("athlete_ftp", 250, user_id=uid), 250)
            title = data.get("title") or "Scheduled Workout"
            duration = _clean_int(data.get("duration_minutes"), 45)
            focus = data.get("focus_area") or data.get("intensity_type") or "Adaptive Training"
            tss = _clean_int(data.get("estimated_tss"), round(duration * 0.75))
            raw_intervals = data.get("intervals") or [
                {"type": "Warmup", "duration_sec": 300, "power_low_pct": 50, "power_high_pct": 65, "cadence": 88, "name": "Warmup"},
                {"type": "SteadyState", "duration_sec": max(300, (duration * 60) - 600), "power_pct": 75, "cadence": 90, "name": "Main Set"},
                {"type": "Cooldown", "duration_sec": 300, "power_low_pct": 55, "power_high_pct": 40, "cadence": 80, "name": "Cooldown"}
            ]
            intervals = reconcile_workout_intervals(raw_intervals, duration, ftp=ftp)

            workout_obj = {
                "id": "workout_primary" if is_for_today else f"workout_scheduled_{target_date.replace('-', '')}",
                "option_type": "coach_chat" if is_for_today else "coach_scheduled",
                "badge": "⭐ Coach's Choice" if is_for_today else "📅 Scheduled",
                "badge_color": "emerald" if is_for_today else "blue",
                "title": title,
                "target_date": target_date,
                "description": data.get("description") or f"Scheduled {focus} session for {target_date} ({duration}m, ~{tss} TSS).",
                "focus_area": focus,
                "duration_minutes": duration,
                "estimated_tss": tss,
                "distance_miles": 0.0,
                "elevation_gain_ft": 0.0,
                "ai_rationale": data.get("ai_rationale") or f"Prescribed via AI Coach chat. Calibrated to your {ftp}W FTP.",
                "intervals": intervals,
                "coach_prescribed": True
            }
            workout_obj["zwo_content"] = generate_zwo_xml(workout_obj, ftp)
            workout_obj["intervals_icu_text"] = generate_intervals_icu_text(workout_obj, ftp=ftp)
            workout_obj = enrich_workout_strain(workout_obj, ftp)

            athlete_id = get_setting("intervals_athlete_id", "", user_id=uid)
            api_key = get_setting("intervals_icu_api_key", "", user_id=uid)
            sync_result = None
            if athlete_id and api_key and "•" not in api_key and "\u2022" not in api_key:
                try:
                    sync_result = push_to_intervals_icu(athlete_id, api_key, workout_obj, target_date, ftp=ftp)
                except Exception as e:
                    print("Error pushing scheduled workout to Intervals.icu:", e)

            synced_zwift = bool(sync_result and sync_result.get("success"))
            workout_obj["synced_to_zwift"] = synced_zwift
            workout_obj["pushed_to_zwift"] = synced_zwift
            if synced_zwift:
                workout_obj["badge"] = "🚀 Sent to Zwift"
                workout_obj["badge_color"] = "cyan"

            save_scheduled_workout(workout_obj, target_date, user_id=uid)
            from app.services.forecast_service import save_athlete_planned_session
            save_athlete_planned_session(target_date, workout_obj, user_id=uid)
            mark_coach_chat_action_applied(
                "schedule_workout",
                target_date=target_date,
                title=title,
                synced_to_zwift=synced_zwift,
                message_id=payload.message_id,
                user_id=uid,
            )
            set_setting("cached_daily_debrief", None, user_id=uid)

            from app.services.review_coach import build_preference_aligned_outlook_days
            from app.services.forecast_service import save_coach_forecast_plan
            try:
                today_dt = get_athlete_date(uid)
                refreshed_outlook = build_preference_aligned_outlook_days(
                    today=today_dt,
                    today_recovery=75,
                    today_strain=5.0,
                    workout_strain=5.0,
                    is_today=False,
                    is_yesterday=False,
                    has_trained_today=False,
                    session_summary={},
                    ftp=ftp,
                    program={}
                )
                save_coach_forecast_plan(uid, refreshed_outlook)
            except Exception:
                pass

            options_list = []
            if is_for_today:
                from app.routers.workouts import get_current_workout_cache, get_current_options_cache
                workout_cache = get_current_workout_cache()
                options_cache = get_current_options_cache()
                workout_cache.clear()
                workout_cache.update(workout_obj)
                remaining_options = [
                    opt for opt_id, opt in options_cache.items()
                    if opt_id not in ("workout_primary", "workout_coach_prescribed")
                ]
                options_cache.clear()
                options_cache["workout_primary"] = workout_obj
                for opt in remaining_options[:2]:
                    options_cache[opt["id"]] = opt
                options_list = list(options_cache.values())

            sync_msg = " & synced to Zwift calendar" if synced_zwift else " (ready to sync to Zwift)"
            return {
                "success": True,
                "action_type": "schedule_workout",
                "message": f"'{title}' scheduled for {target_date}{sync_msg}! 🚀",
                "workout": workout_obj,
                "active_workout": workout_obj if is_for_today else None,
                "options": options_list if is_for_today else None,
                "target_date": target_date,
                "is_for_today": is_for_today,
                "synced_to_zwift": synced_zwift
            }

        elif action_type == "schedule_upcoming_plan":
            from app.database import save_target_plan, get_active_target_plan
            from app.services.plan_service import compute_taper_leadup_schedule

            target_date = data.get("target_date")
            if not target_date:
                target_date = (get_athlete_date() + datetime.timedelta(days=1)).isoformat()

            plan_dict = {
                "title": data.get("title") or "Planned Ride",
                "target_date": target_date,
                "distance_miles": _clean_float(data.get("distance_miles"), 40.0),
                "elevation_gain_ft": _clean_float(data.get("elevation_gain_ft"), 1500.0),
                "intensity_type": data.get("intensity_type") or data.get("focus_area") or "Endurance",
                "estimated_duration_min": _clean_int(data.get("duration_minutes") or data.get("estimated_duration_min"), 120),
                "estimated_tss": _clean_int(data.get("estimated_tss"), 100),
                "description": data.get("description") or "Scheduled via AI Coach chat consultation"
            }
            plan_id = save_target_plan(plan_dict)
            set_setting("travel_recovery_week_active", False, user_id=uid)
            from app.services.forecast_service import save_athlete_planned_session, save_coach_forecast_plan
            save_athlete_planned_session(plan_dict["target_date"], plan_dict, user_id=uid)
            mark_coach_chat_action_applied(
                "schedule_upcoming_plan",
                target_date=plan_dict["target_date"],
                title=plan_dict["title"],
                message_id=payload.message_id,
                user_id=uid,
            )
            set_setting("cached_daily_debrief", None, user_id=uid)

            from app.services.review_coach import build_preference_aligned_outlook_days
            try:
                today_dt = get_athlete_date(uid)
                refreshed_outlook = build_preference_aligned_outlook_days(
                    today=today_dt,
                    today_recovery=75,
                    today_strain=5.0,
                    workout_strain=5.0,
                    is_today=False,
                    is_yesterday=False,
                    has_trained_today=False,
                    session_summary={},
                    ftp=ftp,
                    program={}
                )
                save_coach_forecast_plan(uid, refreshed_outlook)
            except Exception:
                pass

            active = get_active_target_plan()
            schedule = compute_taper_leadup_schedule(active, current_ftp=ftp) if active else []

            return {
                "success": True,
                "action_type": "schedule_upcoming_plan",
                "message": f"Scheduled '{plan_dict['title']}' for {plan_dict['target_date']}! Lead-up taper active.",
                "plan": active,
                "schedule": schedule
            }

        elif action_type == "clear_upcoming_plan":
            from app.services.plan_service import execute_clear_plan
            is_rec_wk = bool(data.get("is_recovery_week", True))
            res = execute_clear_plan(user_id=uid, is_recovery_week=is_rec_wk, notes=str(data.get("description", "")))
            mark_coach_chat_action_applied("clear_upcoming_plan", message_id=payload.message_id, user_id=uid)
            set_setting("cached_daily_debrief", None, user_id=uid)
            return res

        elif action_type == "clear_travel_recovery_week":
            from app.services.plan_service import execute_clear_travel_recovery_week
            res = execute_clear_travel_recovery_week(user_id=uid)
            mark_coach_chat_action_applied("clear_travel_recovery_week", message_id=payload.message_id, user_id=uid)
            set_setting("cached_daily_debrief", None, user_id=uid)
            return res

        else:
            raise HTTPException(status_code=400, detail=f"Unsupported action type: {action_type}")
    except Exception as e:
        import traceback
        traceback.print_exc()
        return {
            "success": False,
            "message": f"Error applying workout action: {str(e)}"
        }
