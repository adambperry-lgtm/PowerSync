from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from typing import Optional, Dict, Any
from app.database import (
    get_setting, set_setting, get_all_settings,
    get_primary_owner_email, set_primary_owner_email,
    get_current_user_id, DEFAULT_USER_ID, GUEST_USER_ID,
    get_athlete_weight_kg, get_athlete_weight_lbs,
    set_athlete_weight_kg, set_athlete_weight_lbs,
    CONNECTION_KEYS, get_enabled_connections, set_enabled_connections
)

def require_authenticated_user(request: Request) -> str:
    """Ensures the caller has an active authenticated session (rejects unauthenticated guest requests)."""
    user = getattr(request.state, "user", None)
    uid = get_current_user_id()
    if not user or user.get("is_guest", False) or uid == GUEST_USER_ID:
        raise HTTPException(
            status_code=401,
            detail="Authentication required. Please sign in to access settings.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return uid

router = APIRouter(
    prefix="/api/settings",
    tags=["settings"],
    dependencies=[Depends(require_authenticated_user)],
)

class SettingsUpdate(BaseModel):
    athlete_timezone: Optional[str] = None
    athlete_ftp: Optional[int] = Field(default=None, ge=50, le=700)
    athlete_max_hr: Optional[int] = Field(default=None, ge=100, le=240)
    athlete_w_prime_kj: Optional[float] = Field(default=None, ge=5.0, le=60.0)
    athlete_peak_power_watts: Optional[int] = Field(default=None, ge=150, le=3000)
    athlete_weight_lbs: Optional[float] = None
    athlete_weight_kg: Optional[float] = None
    demo_mode: Optional[bool] = None
    gemini_api_key: Optional[str] = None
    intervals_athlete_id: Optional[str] = None
    intervals_icu_api_key: Optional[str] = None
    strava_client_id: Optional[str] = None
    strava_client_secret: Optional[str] = None
    whoop_client_id: Optional[str] = None
    whoop_client_secret: Optional[str] = None
    wyze_email: Optional[str] = None
    wyze_password: Optional[str] = None
    wyze_key_id: Optional[str] = None
    wyze_api_key: Optional[str] = None
    wyze_totp_secret: Optional[str] = None
    garmin_email: Optional[str] = None
    garmin_password: Optional[str] = None
    program_goal: Optional[str] = None
    program_target_ftp: Optional[int] = None
    program_target_date: Optional[str] = None
    program_weekly_tss_target: Optional[int] = None
    program_weekly_xss_target: Optional[int] = None
    google_maps_api_key: Optional[str] = None
    preferred_map_layer: Optional[str] = None
    theme_mode: Optional[str] = None
    google_client_id: Optional[str] = None
    google_client_secret: Optional[str] = None
    primary_owner_email: Optional[str] = None
    reset_block: Optional[bool] = None
    enabled_connections: Optional[Dict[str, bool]] = None

def is_valid_secret(secret: Optional[str]) -> bool:
    if not secret or not secret.strip():
        return False
    v = secret.strip()
    # Masked values containing bullet characters must never be treated as valid plaintext secrets
    if "•" in v or "\u2022" in v:
        return False
    return True

@router.get("")
def get_settings_endpoint(uid: str = Depends(require_authenticated_user)):
    all_s = get_all_settings(user_id=uid)

    intervals_key = all_s.get("intervals_icu_api_key", "")
    gemini_key = all_s.get("gemini_api_key", "")
    google_maps_key = all_s.get("google_maps_api_key", "")
    strava_secret = all_s.get("strava_client_secret", "")
    whoop_secret = all_s.get("whoop_client_secret", "")
    google_client_id = all_s.get("google_client_id", "")
    google_secret = all_s.get("google_client_secret", "")
    wyze_api_key = all_s.get("wyze_api_key", "")
    wyze_password = all_s.get("wyze_password", "")
    wyze_totp = all_s.get("wyze_totp_secret", "")
    owner_email = get_primary_owner_email() or ""

    weight_kg = get_athlete_weight_kg(user_id=uid)
    weight_lbs = get_athlete_weight_lbs(user_id=uid)

    from app.services.wyze_service import get_wyze_scale_summary
    wyze_summary = get_wyze_scale_summary(user_id=uid)

    return {
        "athlete_timezone": str(all_s.get("athlete_timezone", "America/New_York")),
        "athlete_ftp": int(all_s.get("athlete_ftp", 250)),
        "athlete_max_hr": int(all_s.get("athlete_max_hr", 185)),
        "athlete_w_prime_kj": float(all_s.get("athlete_w_prime_kj", 20.0)),
        "athlete_peak_power_watts": int(all_s.get("athlete_peak_power_watts", 1050)),
        "athlete_weight_lbs": weight_lbs,
        "athlete_weight_kg": weight_kg,
        "demo_mode": bool(all_s.get("demo_mode", not bool(all_s.get("whoop_tokens") or all_s.get("strava_tokens")))),
        "gemini_api_key_set": is_valid_secret(gemini_key),
        "google_maps_api_key_set": is_valid_secret(google_maps_key),
        "google_client_id_set": is_valid_secret(google_client_id),
        "google_client_secret_set": is_valid_secret(google_secret),
        "google_configured": bool(is_valid_secret(google_client_id) and is_valid_secret(google_secret)),
        "preferred_map_layer": all_s.get("preferred_map_layer", "google_roads"),
        "intervals_athlete_id": all_s.get("intervals_athlete_id", "") if uid == DEFAULT_USER_ID or all_s.get("intervals_athlete_id") else "",
        "intervals_icu_api_key_set": is_valid_secret(intervals_key),
        "strava_client_secret_set": is_valid_secret(strava_secret),
        "strava_connected": bool(all_s.get("strava_tokens")),
        "whoop_client_secret_set": is_valid_secret(whoop_secret),
        "whoop_connected": bool(all_s.get("whoop_tokens")),
        "wyze_connected": bool(all_s.get("wyze_tokens") or wyze_summary.get("connected")),
        "wyze_email": str(all_s.get("wyze_email", "")),
        "wyze_key_id": str(all_s.get("wyze_key_id", "")),
        "wyze_api_key_set": is_valid_secret(wyze_api_key),
        "wyze_password_set": is_valid_secret(wyze_password),
        "wyze_totp_secret_set": is_valid_secret(wyze_totp),
        "wyze_summary": wyze_summary,
        "program_goal": all_s.get("program_goal", "FTP_BUILD"),
        "program_target_ftp": int(all_s.get("program_target_ftp", 265)),
        "program_target_date": all_s.get("program_target_date", ""),
        "program_weekly_tss_target": int(all_s.get("program_weekly_tss_target", 360)),
        "program_weekly_xss_target": int(all_s.get("program_weekly_xss_target", all_s.get("program_weekly_tss_target", 360))),
        "theme_mode": all_s.get("theme_mode", "system"),
        "primary_owner_email": owner_email if uid == DEFAULT_USER_ID else "",
        "primary_owner_locked": bool(owner_email),
        "enabled_connections": get_enabled_connections(user_id=uid)
    }

@router.post("")
def update_settings_endpoint(payload: SettingsUpdate, uid: str = Depends(require_authenticated_user)):
    if payload.enabled_connections is not None:
        set_enabled_connections(payload.enabled_connections, user_id=uid)
    if payload.primary_owner_email is not None and payload.primary_owner_email.strip():
        existing_owner = get_primary_owner_email()
        uid = get_current_user_id()
        if not existing_owner or uid == DEFAULT_USER_ID:
            set_primary_owner_email(payload.primary_owner_email.strip())
    if is_valid_secret(payload.google_client_id):
        set_setting("google_client_id", payload.google_client_id.strip())
    if is_valid_secret(payload.google_client_secret):
        set_setting("google_client_secret", payload.google_client_secret.strip())
    if payload.theme_mode is not None and payload.theme_mode.strip() in ("dark", "light", "system"):
        set_setting("theme_mode", payload.theme_mode.strip())
    if payload.athlete_timezone is not None and payload.athlete_timezone.strip():
        set_setting("athlete_timezone", payload.athlete_timezone.strip())
    if payload.athlete_ftp is not None:
        set_setting("athlete_ftp", payload.athlete_ftp)
    if payload.athlete_max_hr is not None:
        set_setting("athlete_max_hr", payload.athlete_max_hr)
    if payload.athlete_w_prime_kj is not None:
        set_setting("athlete_w_prime_kj", payload.athlete_w_prime_kj)
    if payload.athlete_peak_power_watts is not None:
        set_setting("athlete_peak_power_watts", payload.athlete_peak_power_watts)
    if payload.athlete_weight_lbs is not None and payload.athlete_weight_lbs > 40:
        set_athlete_weight_lbs(payload.athlete_weight_lbs, user_id=uid)
    elif payload.athlete_weight_kg is not None and payload.athlete_weight_kg > 20:
        set_athlete_weight_kg(payload.athlete_weight_kg, user_id=uid)
    if payload.demo_mode is not None:
        set_setting("demo_mode", payload.demo_mode)
    if is_valid_secret(payload.gemini_api_key):
        set_setting("gemini_api_key", payload.gemini_api_key.strip())
    if is_valid_secret(payload.google_maps_api_key):
        set_setting("google_maps_api_key", payload.google_maps_api_key.strip())
    if payload.preferred_map_layer is not None:
        set_setting("preferred_map_layer", payload.preferred_map_layer.strip())
    if payload.intervals_athlete_id is not None:
        set_setting("intervals_athlete_id", payload.intervals_athlete_id.strip())
    if is_valid_secret(payload.intervals_icu_api_key):
        set_setting("intervals_icu_api_key", payload.intervals_icu_api_key.strip())
    if is_valid_secret(payload.strava_client_id):
        set_setting("strava_client_id", payload.strava_client_id.strip())
    if is_valid_secret(payload.strava_client_secret):
        set_setting("strava_client_secret", payload.strava_client_secret.strip())
    if is_valid_secret(payload.whoop_client_id):
        set_setting("whoop_client_id", payload.whoop_client_id.strip())
    if is_valid_secret(payload.whoop_client_secret):
        set_setting("whoop_client_secret", payload.whoop_client_secret.strip())
    wyze_cred_updated = False
    if payload.wyze_email is not None and payload.wyze_email.strip():
        set_setting("wyze_email", payload.wyze_email.strip(), user_id=uid)
        wyze_cred_updated = True
    if is_valid_secret(payload.wyze_password):
        set_setting("wyze_password", payload.wyze_password.strip(), user_id=uid)
        wyze_cred_updated = True
    if payload.wyze_key_id is not None and payload.wyze_key_id.strip():
        set_setting("wyze_key_id", payload.wyze_key_id.strip(), user_id=uid)
        wyze_cred_updated = True
    if is_valid_secret(payload.wyze_api_key):
        set_setting("wyze_api_key", payload.wyze_api_key.strip(), user_id=uid)
        wyze_cred_updated = True
    if is_valid_secret(payload.wyze_totp_secret):
        set_setting("wyze_totp_secret", payload.wyze_totp_secret.strip(), user_id=uid)
        wyze_cred_updated = True
    if payload.garmin_email is not None and payload.garmin_email.strip():
        set_setting("garmin_email", payload.garmin_email.strip(), user_id=uid)
    if is_valid_secret(payload.garmin_password):
        set_setting("garmin_password", payload.garmin_password.strip(), user_id=uid)

    if wyze_cred_updated or not get_setting("wyze_tokens", None, user_id=uid):
        if (
            get_setting("wyze_email", "", user_id=uid)
            and get_setting("wyze_password", "", user_id=uid)
            and get_setting("wyze_key_id", "", user_id=uid)
            and get_setting("wyze_api_key", "", user_id=uid)
        ):
            try:
                from app.services.wyze_service import login_wyze, fetch_latest_wyze_scale_data
                login_res = login_wyze(user_id=uid)
                if login_res.get("success"):
                    fetch_latest_wyze_scale_data(user_id=uid)
            except Exception as e:
                print(f"[PowerSync] Wyze auto-connect on settings save error: {e}")
    if payload.program_goal is not None:
        set_setting("program_goal", payload.program_goal, user_id=uid)
    if payload.program_target_ftp is not None:
        set_setting("program_target_ftp", payload.program_target_ftp, user_id=uid)
    if payload.program_target_date is not None:
        set_setting("program_target_date", payload.program_target_date, user_id=uid)
    if payload.program_weekly_tss_target is not None:
        set_setting("program_weekly_tss_target", payload.program_weekly_tss_target, user_id=uid)
    if payload.program_weekly_xss_target is not None:
        set_setting("program_weekly_xss_target", payload.program_weekly_xss_target, user_id=uid)

    # Bidirectional Sync: Keep Spiderweb Target Envelope aligned with Long-Term Fitness Goal & Program
    if (
        payload.program_goal is not None
        or payload.program_target_ftp is not None
        or payload.athlete_ftp is not None
        or payload.athlete_weight_lbs is not None
        or payload.athlete_weight_kg is not None
    ):
        try:
            from app.services.power_profile_service import sync_spiderweb_goal_from_program
            sync_spiderweb_goal_from_program(
                program_goal=payload.program_goal,
                program_target_ftp=payload.program_target_ftp,
                user_id=uid,
                reset_block=bool(payload.reset_block) if payload.reset_block is not None else False
            )
        except Exception:
            pass

    return {"success": True, "message": "Settings updated successfully"}

class DirectivePayload(BaseModel):
    directive: str

@router.get("/coaching-preferences")
def get_preferences_endpoint():
    from app.services.preferences_service import get_coaching_preferences
    return {
        "success": True,
        "preferences": get_coaching_preferences()
    }

@router.post("/coaching-preferences")
def update_preferences_endpoint(payload: Dict[str, Any]):
    from app.services.preferences_service import save_coaching_preferences
    updated = save_coaching_preferences(payload)
    return {
        "success": True,
        "message": "Coaching directives & preferences saved successfully",
        "preferences": updated
    }

@router.post("/coaching-preferences/directives")
def add_directive_endpoint(payload: DirectivePayload):
    from app.services.preferences_service import add_custom_directive
    directives = add_custom_directive(payload.directive)
    return {
        "success": True,
        "directives": directives
    }

@router.delete("/coaching-preferences/directives/{index}")
def delete_directive_endpoint(index: int):
    from app.services.preferences_service import remove_custom_directive
    directives = remove_custom_directive(index)
    return {
        "success": True,
        "directives": directives
    }

@router.post("/coaching-preferences/reset")
def reset_preferences_endpoint():
    from app.services.preferences_service import DEFAULT_COACHING_PREFERENCES, save_coaching_preferences
    restored = save_coaching_preferences(DEFAULT_COACHING_PREFERENCES)
    return {
        "success": True,
        "message": "Coaching preferences reset to defaults",
        "preferences": restored
    }


class ConnectionTogglePayload(BaseModel):
    service: str
    enabled: bool


@router.post("/connections/toggle")
def toggle_connection_endpoint(
    payload: ConnectionTogglePayload,
    uid: str = Depends(require_authenticated_user),
):
    svc = (payload.service or "").strip().lower()
    if svc not in CONNECTION_KEYS:
        raise HTTPException(status_code=400, detail=f"Unknown connection service: {svc}")
    updated = set_enabled_connections({svc: payload.enabled}, user_id=uid)
    return {
        "success": True,
        "service": svc,
        "enabled": updated[svc],
        "enabled_connections": updated,
    }


class GarminConnectPayload(BaseModel):
    email: Optional[str] = None
    password: Optional[str] = None
    mfa_code: Optional[str] = None
    token_data: Optional[str] = None


@router.post("/garmin/connect")
def connect_garmin_endpoint(
    payload: GarminConnectPayload,
    uid: str = Depends(require_authenticated_user),
):
    from app.services.garmin_service import connect_garmin
    return connect_garmin(
        email=payload.email,
        password=payload.password,
        mfa_code=payload.mfa_code,
        token_data=payload.token_data,
        user_id=uid,
    )


@router.post("/garmin/disconnect")
def disconnect_garmin_endpoint(uid: str = Depends(require_authenticated_user)):
    from app.services.garmin_service import disconnect_garmin
    return disconnect_garmin(user_id=uid)


