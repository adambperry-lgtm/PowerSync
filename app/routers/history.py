import datetime
from fastapi import APIRouter, HTTPException, Query
from typing import Optional

from app.database import (
    get_current_user_id,
    get_enabled_connections,
    get_setting,
    set_setting,
)
from app.services.ride_history_service import (
    get_ride_history_analytics,
    get_single_ride_detail,
)
from app.services.strava_service import fetch_recent_strava_activities
from app.services.whoop_service import fetch_latest_whoop_metrics

router = APIRouter(prefix="/api/history", tags=["history"])

STRAVA_AUTO_SYNC_COOLDOWN_SEC = 60
WHOOP_AUTO_SYNC_COOLDOWN_SEC = 120


@router.get("/analytics")
def get_history_analytics_endpoint(
    range: Optional[str] = Query("90d"),
    env: Optional[str] = Query("all"),
    sync: bool = Query(False),
):
    """
    Returns historical ride analytics for the Ride History tab.
    Automatically performs cooldown-gated incremental Strava (60s) and Whoop (120s)
    syncs for authenticated users with enabled connections, or forces an immediate
    sync when sync=true.
    """
    uid = get_current_user_id()
    synced_new = False
    if uid and uid != "usr_guest":
        enabled_conns = get_enabled_connections(user_id=uid)
        now_ts = datetime.datetime.now().timestamp()

        strava_tokens = (
            get_setting("strava_tokens", None, user_id=uid)
            if enabled_conns["strava"]
            else None
        )
        if enabled_conns["strava"] and strava_tokens:
            last_strava_sync = float(
                get_setting("last_strava_sync_timestamp", 0.0, user_id=uid) or 0.0
            )
            if sync or (now_ts - last_strava_sync) > STRAVA_AUTO_SYNC_COOLDOWN_SEC:
                try:
                    synced_acts = fetch_recent_strava_activities(limit=30, user_id=uid)
                    if synced_acts:
                        set_setting("last_strava_sync_timestamp", now_ts, user_id=uid)
                        synced_new = True
                except Exception as e:
                    print(f"Incremental Strava sync skipped during history refresh: {e}")

        whoop_tokens = (
            get_setting("whoop_tokens", None, user_id=uid)
            if enabled_conns["whoop"]
            else None
        )
        if enabled_conns["whoop"] and whoop_tokens:
            last_whoop_sync = float(
                get_setting("last_whoop_sync_timestamp", 0.0, user_id=uid) or 0.0
            )
            if sync or (now_ts - last_whoop_sync) > WHOOP_AUTO_SYNC_COOLDOWN_SEC:
                try:
                    whoop_res = fetch_latest_whoop_metrics(user_id=uid)
                    if isinstance(whoop_res, dict) and whoop_res.get("success"):
                        set_setting("last_whoop_sync_timestamp", now_ts, user_id=uid)
                        synced_new = True
                except Exception as e:
                    print(f"Incremental Whoop sync skipped during history refresh: {e}")

    res = get_ride_history_analytics(
        user_id=uid,
        range_key=range or "90d",
        env_filter=env or "all",
    )
    res["synced_incremental"] = synced_new
    return res


@router.get("/ride/{ride_id}")
def get_single_ride_detail_endpoint(ride_id: str):
    """Returns detailed telemetry, Whoop morning context, 3-tier strain, and similar rides."""
    uid = get_current_user_id()
    detail = get_single_ride_detail(ride_id=ride_id, user_id=uid)
    if not detail:
        raise HTTPException(status_code=404, detail="Ride not found")
    return detail
