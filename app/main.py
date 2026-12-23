import os
from typing import Optional, Dict, Any
from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from starlette.concurrency import run_in_threadpool
from starlette.middleware.gzip import GZipMiddleware

from app.database import (
    get_user_by_session, get_guest_user, get_default_athlete_user, get_user_by_id,
    set_current_user_context, reset_current_user_context,
    set_current_timezone_context, reset_current_timezone_context
)
from app.routers import dashboard, workouts, settings, auth, review, plans, chat, power, history, apple_health

app = FastAPI(
    title="PowerSync - AI Fitness Dashboard",
    description="Adaptive fitness dashboard integrating Whoop recovery, Strava load, and Zwift / Apple TV sync."
)


class _SSESafeGZipMiddleware(GZipMiddleware):
    """Applies GZip compression to HTML/CSS/JS/JSON while bypassing SSE streams."""
    async def __call__(self, scope, receive, send):
        if scope.get("type") == "http" and scope.get("path", "").endswith("/stream"):
            await self.app(scope, receive, send)
            return
        await super().__call__(scope, receive, send)


app.add_middleware(_SSESafeGZipMiddleware, minimum_size=500)


def _build_cors_origins():
    origins = {
        "http://localhost:8000",
        "http://127.0.0.1:8000",
        "http://localhost:3000",
    }
    raw_cors = os.environ.get("CORS_ORIGINS", "")
    for item in raw_cors.split(","):
        cleaned = item.strip().rstrip("/")
        if cleaned and cleaned != "*":
            origins.add(cleaned)
    app_base = os.environ.get("APP_BASE_URL", "").strip().rstrip("/")
    if app_base:
        origins.add(app_base if app_base.startswith(("http://", "https://")) else f"https://{app_base}")
    for env_host in (os.environ.get("RAILWAY_PUBLIC_DOMAIN", ""), os.environ.get("RENDER_EXTERNAL_HOSTNAME", "")):
        host = env_host.strip().rstrip("/")
        if host:
            origins.add(host if host.startswith(("http://", "https://")) else f"https://{host}")
    return sorted(origins)


app.add_middleware(
    CORSMiddleware,
    allow_origins=_build_cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.middleware("http")
async def add_cache_headers(request, call_next):
    response = await call_next(request)
    path = request.url.path or ""
    if path.startswith("/api/"):
        if path.endswith("/stream"):
            response.headers.setdefault("Cache-Control", "no-cache, no-transform")
        else:
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
    elif path.startswith("/static/") and "v" in request.query_params:
        # Versioned static assets (?v=...) can be cached safely and busted on bump
        response.headers["Cache-Control"] = "public, max-age=86400, stale-while-revalidate=604800"
    else:
        # Use no-cache (not no-store) on HTML so bfcache remains eligible while staying fresh
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
    return response

@app.middleware("http")
async def user_session_middleware(request, call_next):
    """
    Multi-User Context Middleware.
    Resolves session token from powersync_session cookie or Bearer header,
    sets request.state.user, and binds CURRENT_USER_ID for complete data isolation.
    Unauthenticated visitors are safely bound to an isolated guest context.
    """
    candidate_tokens = []
    if "authorization" in request.headers:
        auth_val = request.headers["authorization"]
        if auth_val.startswith("Bearer "):
            bt = auth_val[7:].strip()
            if bt:
                candidate_tokens.append(bt)

    cookie_tok = request.cookies.get("powersync_session")
    if cookie_tok and cookie_tok not in candidate_tokens:
        candidate_tokens.append(cookie_tok)

    query_tok = request.query_params.get("token")
    if query_tok and query_tok not in candidate_tokens:
        candidate_tokens.append(query_tok)

    user = None
    for tok in candidate_tokens:
        user = await run_in_threadpool(get_user_by_session, tok)
        if user:
            break

    if not user:
        user = await run_in_threadpool(get_guest_user)

    request.state.user = user
    ctx_token = set_current_user_context(user["id"])

    req_tz = request.headers.get("x-timezone") or request.query_params.get("timezone")
    tz_token = set_current_timezone_context(req_tz.strip()) if (req_tz and req_tz.strip()) else None

    try:
        response = await call_next(request)
    finally:
        if tz_token:
            reset_current_timezone_context(tz_token)
        reset_current_user_context(ctx_token)

    return response

@app.on_event("startup")
def startup_gemini_status():
    from app.services.coach_chat_service import get_gemini_api_key
    key = get_gemini_api_key()
    print(f"=== PowerSync AI Coach initialized. Gemini Key present: {bool(key)} ===")

# Include Routers
app.include_router(dashboard.router)
app.include_router(workouts.router)
app.include_router(settings.router)
app.include_router(auth.router)
app.include_router(review.router)
app.include_router(plans.router)
app.include_router(chat.router)
app.include_router(power.router)
app.include_router(history.router)
app.include_router(apple_health.router)

# Mount Static Files
static_dir = os.path.join(os.path.dirname(__file__), "static")
os.makedirs(static_dir, exist_ok=True)
app.mount("/static", StaticFiles(directory=static_dir), name="static")

@app.get("/")
def serve_index():
    index_path = os.path.join(static_dir, "index.html")
    if os.path.exists(index_path):
        return FileResponse(index_path)
    return {"message": "PowerSync API is running. UI index.html not yet found."}

@app.get("/api/health")
def health_check():
    return {"status": "ok", "app": "PowerSync"}

@app.post("/api/program/reset-block")
def reset_program_block_api(payload: Optional[dict] = None):
    from app.routers.power import reset_program_block_endpoint
    return reset_program_block_endpoint(payload)

@app.get("/api/version")
def version_info():
    return {
        "version": "3.3.7",
        "release_name": "UX Cohesiveness, Unified Sync, Today at a Glance & Modular Frontend",
        "build_date": "2026-12-23",
        "services": {
            "whoop": "v2 REST API",
            "strava": "v3 REST API",
            "wyze": "Wyze Scale Cloud API (Pluto & Classic Scale)",
            "apple_health": "Auto-Export Webhook (Health Auto Export / Shortcuts) & Manual Entry",
            "zwift": "Intervals.icu Cloud Bridge",
            "ai_coach": "Google Gemini 4 Hydrogen (Interactions API • SSE Streaming • Structured Outputs)",
            "cloud": "Railway 24/7 + Persistent Volume"
        },
        "changelog": [
            {
                "version": "v3.3.7",
                "date": "2026-12-23",
                "title": "UX Cohesiveness, Unified Sync, Today at a Glance & Modular Frontend",
                "items": [
                    "Production Auth Surface, Dynamic Prompts & Tab Persistence: Exposed is_production/email_login_enabled auth metadata to hide disabled email/sandbox forms in production, generated live telemetry-aware Coach Chat quick prompts (removing hardcoded 360 goal), and persisted active tabs via URL hash with Back/Forward and arrow-key navigation.",
                    "Unified Sync, Today at a Glance & Contextual Coach: Added header Sync pill and Connections Sync All with freshness tracking, a compact Today at a Glance strip above Daily Training, and contextual Ask Coach triggers inside Ride Briefing, Power Spiderweb, Axis details, and Ride Inspector.",
                    "Cross-Tab Invalidation, Unified Modals & ES Modules: Extracted 5 zero-build ES modules under app/static/js/modules/ (core, modal-toast, tab-state, ui-cohesion, bootstrap), added cross-tab dirty cache invalidation (including Ride History IndexedDB), standardized all 10 native <dialog> modals with typed timer-safe toasts (app.js?v=196, style.css?v=86)."
                ]
            },
            {
                "version": "v3.3.6",
                "date": "2026-12-22",
                "title": "Solo-Owner Production Lockdown & Full Guest Write Guards",
                "items": [
                    "Single-Owner Production Auth: Disabled passwordless email-login/dev-login in production (HTTP 403) while preserving localhost dev login, and restricted production Google OAuth sign-in to the primary owner email once claimed.",
                    "Complete Guest Write Guards: Added HTTP 401 usr_guest guards on spiderweb goal mutations, macrocycle block reset, workout selection, custom ride replacement, Intervals.icu Zwift push, and outdoor ride selection."
                ]
            },
            {
                "version": "v3.3.5",
                "date": "2026-12-22",
                "title": "Full Audit Hardening: CORS, Guest Guards, Input Bounds & Resilient Sync",
                "items": [
                    "CORS, Middleware & Host Security: Replaced wildcard CORS with an explicit origin allowlist, offloaded SQLite session lookups in user_session_middleware via run_in_threadpool, hardened Host/X-Forwarded-Host validation in get_app_base_url(), and optimized Strava local-time migration to scan only unmigrated rows.",
                    "Guest Guards, Bounds & Payload Protection: Blocked unauthenticated usr_guest (HTTP 401) on AI chat, target plan mutations, and archive AI generation; enforced Pydantic physiological bounds on FTP/HR/W'/Peak Power with zero-division clamping; added 5 MB & XXE DOCTYPE/ENTITY rejection for GPX uploads and a 10 MB cap (HTTP 413) on Apple Health ingest.",
                    "Personalization, Backfill Locks & UI Error Handling: Replaced hardcoded 70 kg athlete weights with stored athlete weight in fueling plans, bound timezone context inside SSE chat streams and Strava backfill threads with per-user concurrency locks, wired ?full=true Strava route backfill, and hardened res.ok error recovery across app.js (?v=195)."
                ]
            },
            {
                "version": "v3.3.4",
                "date": "2026-12-22",
                "title": "Pre-Production Security, Crash & Concurrency Hardening",
                "items": [
                    "Auth, OAuth CSRF & Multi-User Isolation: Removed unauthenticated X-User-Id header impersonation, protected Google-linked and owner-locked accounts in production email-login, enforced TTL-validated OAuth state across Google/Strava/Whoop callbacks with URL-fragment token handoff, and stopped Whoop tokens/biometrics from mirroring into usr_guest.",
                    "Runtime Crash & Zwift Data-Loss Fixes: Fixed HTTP 500 TypeError on Spiderweb stream status/sync endpoints, stopped pushing today's workout to Intervals.icu from deleting tomorrow's scheduled Zwift workout, guarded all workout/fueling/chat queries against NULL pending Whoop recovery scores, and fixed Wyze auto-connect on Settings save.",
                    "SQLite WAL, Indexes & Frontend Hardening: Enabled SQLite WAL mode with composite hot-query indexes, fixed evening UTC date rollovers via getLocalDateIso() (app.js?v=194), and escaped external Strava/chat/avatar DOM sinks."
                ]
            },
            {
                "version": "v3.3.3",
                "date": "2026-12-22",
                "title": "Ride Briefing Hardening & Coggan Zone Precision",
                "items": [
                    "Prefix Deduplication & Self-Healing Storage: Stripped redundant 'Expected Recovery: ~XX%' and nested 'Forecast Confirmed:' prefixes when confirming or saving forecast adjustments, recovered exact catalog sports-science rationales when healing corrupted forecast/scheduled entries, and preserved '📅 Original Forecast (Rest)' when overriding a forecasted rest day with an explicit ride duration.",
                    "Coggan-Aligned Target Zone Pill: Hardened #briefingTargetPill (app.js?v=193) to evaluate work intervals excluding warmup/cooldown ramps and removed broad 'flush'/'recovery' substring checks that could misclassify 'Zone 2 Cadence Flushes' or 'Microburst & Cadence Flush' as Zone 1."
                ]
            },
            {
                "version": "v3.3.2",
                "date": "2026-12-22",
                "title": "Ride Briefing & Workout Consistency Fix",
                "items": [
                    "Ride Briefing Narrative & Forecast Sync: Fixed explicit duration overrides in workouts.py leaving stale rest-day rationales attached to active forecast workouts, and added contradiction sanitization in ai_coach.py so Ride Briefing text always matches the prescribed intervals.",
                    "Dynamic Ride Briefing Target Pill: Updated #briefingTargetPill in renderWorkout() (app.js?v=192) to display the selected workout's actual power zone target (e.g., Sweet Spot 84–94% FTP, Zone 2 Base, Active Recovery, or Rest) instead of a static Zone 4 label."
                ]
            },
            {
                "version": "v3.3.1",
                "date": "2026-12-16",
                "title": "Whoop Recovery Sync & Accuracy Fix",
                "items": [
                    "Whoop Recovery Date & Pending-Score Fix: Prevented Whoop v2 null-score payloads (PENDING_SCORE / UNSCORABLE) from aborting sync, stopped yesterday's recovery from leaking onto today's date when today's recovery is still pending, handled naps preceding overnight sleep, rounded recovery/RHR/sleep percentages accurately, and preserved 0% recovery values."
                ]
            },
            {
                "version": "v3.3.0",
                "date": "2026-12-11",
                "title": "Plan Pause & Phase-Back-In Ramp",
                "items": [
                    "Coach Chat Plan Pause & Phase-Back-In: Ask Coach Chat to pause your training plan for upcoming or current travel/breaks without deleting your target plans or Spiderweb goals, and automatically build a progressive phase-back-in ramp (Aerobic Re-Entry -> Tempo -> Sweet Spot) across daily workouts, 3-day forecast, and macrocycle phase."
                ]
            },
            {
                "version": "v3.2.5",
                "date": "2026-12-11",
                "title": "Post-Ride Fueling Guidance Debrief",
                "items": [
                    "Post-Ride Fueling Guidance Pillar: Replaced the Execution Nuances card in Today's Debrief with Post-Ride Fueling Guidance showing tailored carbohydrate, protein, fluid, electrolyte, and kJ-burn recovery targets based on session load and athlete body weight (app.js?v=191)."
                ]
            },
            {
                "version": "v3.2.4",
                "date": "2026-12-11",
                "title": "Ride Selector Original Forecast & Time-Crunched Fixes",
                "items": [
                    "Original Forecast Preservation: Tweaking the prescribed ride's duration no longer overwrites the stored Original Forecast, and adjusting the duration of Original Forecast (or other alternatives) scales that option directly instead of copying the prescribed ride.",
                    "Time-Crunched Option Duration: Fixed the Time-Crunched option adopting explicit 60m/75m target durations; it now stays genuinely compact (30–35m, or shorter when the primary ride is <= 35m)."
                ]
            },
            {
                "version": "v3.2.3",
                "date": "2026-12-09",
                "title": "Full-Screen Workout Library & Customizer Polish",
                "items": [
                    "Removed Empty Collapse Bars: Removed the redundant Collapse/Expand bars from both the Library & Archive and AI Generator & Customizer headers.",
                    "True Full-Screen Panes: Switched .archive-workspace-grid to full-width block layout, hid the customizer pane on initial load, and enforced full-screen rendering when toggling between Library & Archive and AI Generator & Customizer."
                ]
            },
            {
                "version": "v3.2.2",
                "date": "2026-12-09",
                "title": "Schedule as Today's Workout Refresh Fix",
                "items": [
                    "Fixed Today's Training Refresh: Fixed scheduleArchiveWorkoutToday() passing { force: true } into loadWorkout()'s positional duration parameter, which caused a 422 validation error on /api/workouts/generate."
                ]
            },
            {
                "version": "v3.2.1",
                "date": "2026-12-09",
                "title": "Full-Screen Workout Library & AI Customizer Pill Toggle",
                "items": [
                    "Full-Screen Pill Menu Toggle: Added a segmented pill toggle at the top of Workout Library to switch cleanly between '📚 Library & Archive' and '✨ AI Generator & Customizer' in full-screen mode.",
                    "Unconstrained Customizer Scrolling: Removed sticky clipping on the customizer panel and auto-switched to the full-screen customizer when selecting a workout or clicking '+ New Custom'."
                ]
            },
            {
                "version": "v3.2.0",
                "date": "2026-12-09",
                "title": "Workout Library AI Studio & One-Click Today Scheduling",
                "items": [
                    "Workout Library Tab: Renamed the Workout Archive tab and studio workspace to Workout Library.",
                    "AI Prompt Workout Generator: Added a natural-language AI Workout Generator inside the Workout Customizer so you can prompt any session and fine-tune its intervals, duration, and intensity.",
                    "Live AI Coaching Notes Regeneration: Automatically generates fresh, accurate coaching notes and physiological descriptions whenever you modify intervals in the customizer (plus an on-demand Refresh AI Notes button).",
                    "Schedule as Today's Workout: Added a 'Schedule as Today's Workout' button in the customizer to immediately set any customized or AI-generated session as today's active workout.",
                    "Removed .ZWO Downloads: Removed the unused .ZWO download button and backend download endpoints."
                ]
            },
            {
                "version": "v3.1.0",
                "date": "2026-12-09",
                "title": "Original Forecast Alternative on Recovery Adaptation",
                "items": [
                    "Preserved Original Forecast in Daily Training Options: When today's forecasted workout is adapted because morning Whoop recovery diverged from projections, the original pre-adaptation forecasted workout (intervals, TSS, and Zwift/Intervals.icu export) now remains selectable as a '📅 Original Forecast' alternative card in the Daily Training tab."
                ]
            },
            {
                "version": "v3.0.8",
                "date": "2026-12-09",
                "title": "Gemini Streaming Thought-Signature & Fallback Model Fix",
                "items": [
                    "Preserved Thought Signatures in SSE Tool Calls: Updated stream_coach_interaction() in gemini_client.py to capture streamed thought steps and thought_signature deltas so multi-turn stateless function calling succeeds without 400 BadRequestError.",
                    "Updated Fallback Model Chain: Replaced unavailable gemini-4-argon in FALLBACK_GEMINI_MODELS with gemini-4-neon."
                ]
            },
            {
                "version": "v3.0.7",
                "date": "2026-12-08",
                "title": "Post-Ride Daily Debrief & Outlook Prioritization",
                "items": [
                    "Dynamic Section Reordering: Added syncDailySectionOrder() in app.js so once a workout is completed and logged for the day, 'Daily Debrief and Outlook' automatically moves above 'Today's Training'.",
                    "Card Title Update: Renamed 'AI Coach Daily Debrief & Forward Outlook' to 'Daily Debrief and Outlook'."
                ]
            },
            {
                "version": "v3.0.6",
                "date": "2026-12-08",
                "title": "Transparent Road Wheel Page Logo",
                "items": [
                    "Transparent Page Logo: Updated logo.png in the navbar and footer to the transparent-background Road Wheel + Lightning Bolt emblem while keeping the dark-navy squircle artwork for browser favicons and the Apple Touch Icon."
                ]
            },
            {
                "version": "v3.0.5",
                "date": "2026-12-08",
                "title": "Unified Road Wheel Squircle Logo & Favicons",
                "items": [
                    "Unified Brand Iconography: Replaced custom SVG favicons and header/footer icons with the unified squircle Road Wheel + Lightning Bolt artwork across logo.png, favicon-16x16.png, favicon-32x32.png, apple-touch-icon.png (180x180), icon-192.png, and icon-512.png."
                ]
            },
            {
                "version": "v3.0.4",
                "date": "2026-12-08",
                "title": "Crisp PowerSync Wordmark & Single-Line iOS Header",
                "items": [
                    "Crisp Solid 'S' Rendering: Replaced background-clip: text on .brand-sync-s with clean solid #2563EB so the italicized 'S' in PowerSync never appears cut off on desktop or iOS Safari.",
                    "Single-Line iOS Top Header: Compacted .brand-logo-ring (32px) and hid #navUserName on mobile (<600px) so the PowerSync logo and action buttons (Connections, Settings, Avatar) fit cleanly on one single row."
                ]
            },
            {
                "version": "v3.0.3",
                "date": "2026-12-08",
                "title": "Road Wheel Wordmark, iOS Header & Favicon Border Polish",
                "items": [
                    "Fixed Italic 'S' Clipping: Added inline-block glyph padding to .brand-sync-s and .brand-wordmark so the italicized 'S' in PowerSync is never clipped by background-clip: text.",
                    "Restored PowerSync Wordmark on iOS/Mobile: Scoped mobile subtitle hiding to .brand-text > .brand-tagline instead of all spans inside .brand-text so 'PowerSync' remains visible on iPhone and PWA views.",
                    "Refined Concentric Wheel Border: Rebuilt favicon.svg, apple-touch-icon.svg, and the navbar SVG with cleanly concentric tire/rim rings and spaced outer speed arcs."
                ]
            },
            {
                "version": "v3.0.2",
                "date": "2026-12-08",
                "title": "Clean Header, Toolbar & Footer Copy",
                "items": [
                    "UI Copy Cleanup: Removed the legacy 'Data-driven training meets human passion. Your personalized AI coach for every pedal stroke.' tagline from the navbar tooltip, dashboard toolbar hint, and version footer."
                ]
            },
            {
                "version": "v3.0.1",
                "date": "2026-12-08",
                "title": "Enforced Light-Only Theme for PowerSync v3.0",
                "items": [
                    "Light Mode Enforcement: Removed the Dark Mode toggle and [data-theme='dark'] overrides, locked color-scheme to light, and ensured initThemeSystem() resets any saved dark preference back to crisp Light Mode."
                ]
            },
            {
                "version": "v3.0.0",
                "date": "2026-12-08",
                "title": "Road Wheel Brand Identity, Apple Touch Icon & Dark Mode Utility",
                "items": [
                    "v3.0 Road Wheel Brand Identity: Replaced the legacy Speed & Summit square icon with the new circular Road Wheel + dual-tone Lightning Bolt emblem, italicized PowerSync wordmark, and tracked-out PERSONALIZED AI CYCLING DS navigation lockup.",
                    "Unified v3.0 Color Palette: Upgraded all CSS custom properties, inline SVGs, charts, and UI accents across index.html, style.css, and app.js to the v3.0 palette (#0F172A Slate Navy, #2563EB Electric Blue, #06B6D4 Cyan, #FF6B00 Orange, #FFFFFF White).",
                    "Browser Favicons, Apple Touch Icon & PWA Manifest: Generated crisp vector favicon.svg, 16x16 & 32x32 PNG favicons, 180x180 dark-navy Apple Touch Icon, 192x192/512x512 icons, and manifest.webmanifest with updated browser tab title 'PowerSync | AI Cycling Coach'.",
                    "Dark Mode Utility & Theme Toggle: Added full [data-theme='dark'] support with #0F172A/#1E293B surfaces, color-scheme adaptation, meta theme-color synchronization, and a persistent Light/Dark navbar toggle."
                ]
            },
            {
                "version": "v2.31.2",
                "date": "2026-12-07",
                "title": "Proactive Weekly Rest-Day Placement in 3-Day Forecast",
                "items": [
                    "3-Day Outlook Directive Rest Placement: Proactively schedules your Mon–Thu directive rest day inside the 3-day forward forecast whenever today is a training day and the remaining candidate window closes inside the 3-day outlook (choosing a fatigued candidate <50% recovery, or otherwise Thursday ahead of Friday's 60+ min ride while preserving Wednesday and respecting Coach Chat plans).",
                    "Expanded Directive Parsing: Recognized 'one rest day out of Monday, Tuesday, Wednesday, Thursday' in addition to 'one of Mon/Tue/Wed/Thu as a rest day'.",
                    "Adaptive Quota Sync: Automatically pivots away from a previously forecasted directive rest day if you take your weekday rest day earlier in the week, and bumped DEBRIEF_CACHE_VERSION to 7 for immediate refresh."
                ]
            },
            {
                "version": "v2.31.1",
                "date": "2026-12-07",
                "title": "Continuous FTP Test Readiness Scoring & Apple Health Recovery Fallback",
                "items": [
                    "Continuous 4-Pillar Readiness Model: Replaced coarse step-function buckets in evaluate_ftp_test_readiness() with smooth physiological curves across Block Timing & Staleness, Progress/eFTP Proximity, Recovery + Sleep + 7d HRV Baseline, and Acute Fatigue Clearance so daily scores accurately track day-to-day changes instead of snapping repeatedly to 77/100.",
                    "Apple Health Recovery Fallback & Dynamic Labeling: Wired real Apple Health recovery records into FTP Test Readiness on both /api/dashboard and /api/power/ftp-test-readiness when Whoop is disconnected or disabled, preventing mock 78% Whoop fallback from pinning the readiness pillar to 25/25.",
                    "Stale-Strain & Strava-Only Accuracy Guards: Prevented yesterday's Whoop day_strain from falsely flagging today as already trained, enabled Strava-only trained-today detection, guarded empty activity lists from mock Strava injection, and expanded dashboard Strava lookback to 60 activities."
                ]
            },
            {
                "version": "v2.31.0",
                "date": "2026-12-07",
                "title": "Daily Training First Fast-Boot Pipeline",
                "items": [
                    "Tier-1 Daily Training Priority Boot: Refactored bootApp() so the Daily Training view loads first via a single /api/auth/me check, parallel /api/dashboard?fast=1 + scheduled/upcoming plan fetches, and immediate settled workout generation—without waiting on Daily Debrief/Gemini, Version History, Settings, Coach Chat status, or hidden tabs.",
                    "Fast Dashboard Mode & Parallel Biometric Sync: Added GET /api/dashboard?fast=1 to skip hidden Long-Term Analysis work (Power Spiderweb, FTP Test Readiness, Wyze cloud HTTP sync) on boot while executing Whoop and Strava live syncs concurrently with strict per-thread user/timezone isolation and eliminating duplicate client sync calls.",
                    "On-Demand & Idle Long-Term Analysis Hydration: Added hydrateLongTermAnalysis() so Power Spiderweb, FTP Test Readiness, and Wyze cloud sync hydrate quietly during browser idle time or immediately when switching to the Long-Term Analysis tab."
                ]
            },
            {
                "version": "v2.30.2",
                "date": "2026-12-07",
                "title": "Flicker-Free Atomic Initial Workout Prescription",
                "items": [
                    "Single-Pass Settled Startup Render: Runs initial Whoop/Strava biometric syncs (4s cap), scheduled workouts, and daily debrief in the background during bootApp() before painting the final settled workout and options atomically in one frame.",
                    "Eliminated Startup Placeholder & Fallback Cycling: Removed hardcoded placeholder ride names in index.html and guarded renderAiCoachTodayCard()/loadDashboard() so PowerSync shows a calm calibrating state instead of cycling through fake intermediate workouts on load.",
                    "Request-Sequence & Foreground Sync Guards: Added latestWorkoutRequestSeq stale-response protection in loadWorkout() and debounced visibilitychange/focus listeners to prevent redundant background refreshes."
                ]
            },
            {
                "version": "v2.30.1",
                "date": "2026-12-07",
                "title": "Coach Chat Rest-Directive False-Positive & Contradiction Guard",
                "items": [
                    "Strict Rest-Day Directive Parsing: Replaced loose 'rest'/'off' substring matching in parse_chat_schedule_directives() with word-bounded intent regexes and guards against advice questions, negated/observational rest mentions ('instead of rest', 'well-rested', 'resting HR', 'kick off', 'rest of the week'), and active workout prompts.",
                    "Active-Workout Contradiction Guard: Automatically drops and clears any heuristic Rest & Recovery directive when Gemini prescribes an active workout for the same date so chat never appends a contradictory '3-Day Forecast Updated: Rest & Recovery' banner."
                ]
            },
            {
                "version": "v2.30.0",
                "date": "2026-12-07",
                "title": "Gemini 4 Interactions API, Live SSE Streaming & Modern Web Modernization",
                "items": [
                    "Gemini 4 Hydrogen & Interactions API SDK: Migrated Coach Chat, Daily Ride Debriefs, and Memory Distillation from raw REST generateContent calls to the official google-genai v1 Interactions API using gemini-4-hydrogen (with gemini-3.5-flash-lite and gemini-4-argon fallbacks) and strict JSON Schema response_format outputs.",
                    "Real-Time Streaming Coach Chat (SSE): Added POST /api/chat/stream with progressive token rendering and live tool-execution status pills in the Directeur Sportive chat drawer (with seamless fallback to /api/chat).",
                    "Performance & Compression: Enabled SSE-safe GZip compression across HTML, CSS, JS, and JSON responses, deferred non-critical Leaflet and app scripts, adopted bfcache-friendly Cache-Control headers, and lazy-rendered the Changelog list to cut initial DOM size by 38%.",
                    "Native <dialog> Modals & 100/100 Lighthouse A11y/SEO: Migrated all 10 modal overlays to native top-layer <dialog closedby=\"any\"> elements, added content-visibility: auto for below-the-fold lists, fixed WCAG AA muted/badge contrast, restored mobile pinch-zoom, and labeled all form controls."
                ]
            },
            {
                "version": "v2.29.13",
                "date": "2026-12-07",
                "title": "Missed-Workout Rest-Day Adaptation & Stale Strain Guard",
                "items": [
                    "Missed-Workout Forecast Pivot: Added missed prior-day workout detection so forecasted rest or 'Active Recovery or Rest' days (and 0-minute forecast entries) automatically adapt into an active workout when yesterday's scheduled session (e.g., Sunday) was missed.",
                    "Stale Whoop Strain & Cycle Protection: Prevented prior-day Whoop day_strain and completed previous cycles from leaking into today's live strain and falsely triggering 'Daily Target Achieved — Rest & Recovery'.",
                    "Rest-Quota & Cache Hygiene: Scoped weekly directive rest quotas strictly to the current ISO week without forcing rest on a 0-day streak, fixed empty-ride mock Strava fallbacks for connected athletes, and date-scoped workout option caching."
                ]
            },
            {
                "version": "v2.29.12",
                "date": "2026-12-04",
                "title": "Top-Right Collapse Button Layout Fix",
                "items": [
                    "Top-Right Collapse Button Pinning: Updated collapsible panel headers with tabs or action buttons (AI Coach Daily Debrief, Power Spiderweb, Fitness Goal & Periodization, Upcoming Target Plan, and Workout Archive & Library) so the Collapse/Expand button always stays pinned in the top-right corner even when header controls wrap onto a second row."
                ]
            },
            {
                "version": "v2.29.11",
                "date": "2026-12-01",
                "title": "Shared TSS Calculator & Ride History Auto-Sync",
                "items": [
                    "Unified Activity TSS Calculator: Consolidated Dashboard, Ride History, and Outdoor Route Archive onto the single shared calculate_activity_tss() calculator, eliminating rounding and fallback drift.",
                    "Ride History Auto-Sync: Enabled cooldown-gated automatic Strava (60s) and Whoop (120s) incremental syncing on /api/history/analytics with instant IndexedDB paint and background revalidation (cache v4)."
                ]
            },
            {
                "version": "v2.29.10",
                "date": "2026-12-01",
                "title": "Pre-Ride Briefing Copy Update",
                "items": [
                    "Pre-Ride Briefing Label: Removed 'RACE' from 'DIRECTEUR SPORTIVE • PRE-RIDE RACE BRIEFING' so the Ride Briefing header cleanly reads 'DIRECTEUR SPORTIVE • PRE-RIDE BRIEFING'."
                ]
            },
            {
                "version": "v2.29.9",
                "date": "2026-12-01",
                "title": "Current-Week vs. Rolling 7D TSS/XSS Fix",
                "items": [
                    "Actual Current-Week TSS & XSS: Separated ISO calendar-week (Mon–today, inclusive) TSS and XSS from rolling 7-day trailing load so Daily Debrief pacing, Program Weekly Compliance, and Coach Chat never mix rolling 7-day carryover into the current week's total.",
                    "Cross-Week Debrief & Cache Refresh: Fixed macrocycle_context and Gemini debrief prompts to strictly cite current-week actuals (and handle prior-week rides reviewed on Monday), and invalidated stale cached debriefs (DEBRIEF_CACHE_VERSION = 6)."
                ]
            },
            {
                "version": "v2.29.8",
                "date": "2026-11-30",
                "title": "Whoop Causal Sequencing Fix",
                "items": [
                    "Morning-Before-Activity Sequencing: Clarified in Coach Chat and Whoop timeline tools that day D's morning recovery is set upon waking from day D-1's strain and sleep, while day D's rides occur afterward off that baseline and drive day D+1's recovery."
                ]
            },
            {
                "version": "v2.29.7",
                "date": "2026-11-30",
                "title": "Whoop Recovery Timeline Clarity",
                "items": [
                    "One Recovery Per Calendar Day: Labeled Whoop timeline entries with TODAY (this morning) vs. YESTERDAY (yesterday morning) and added an explicit timeline rule in Coach Chat so yesterday's recovery is never confused with this morning's score."
                ]
            },
            {
                "version": "v2.29.6",
                "date": "2026-11-30",
                "title": "Ride History 30D Weekly Window Fix",
                "items": [
                    "30D Weekly Window Boundary: Prevented weekly Ride History bar charts from pre-populating an empty partial leading week whose Monday falls before the 30-day cutoff."
                ]
            },
            {
                "version": "v2.29.5",
                "date": "2026-11-30",
                "title": "Ride History Volume Chart Granularity",
                "items": [
                    "7D Daily, 30D Weekly & YTD Monthly Bars: Updated Ride History Volume & Strain Distribution so 7D displays daily bars, 30D/90D display weekly bars (always including the most recent week), and YTD/1Y/All Time display monthly bars.",
                    "Fresh Ride History Cache: Versioned PowerSyncRideHistoryDB (v2) with same-day 15-minute freshness checks so 30D always reflects the latest week."
                ]
            },
            {
                "version": "v2.29.4",
                "date": "2026-11-30",
                "title": "Unified Coach Chat & Live Readiness Alignment",
                "items": [
                    "One Integrated Coaching App: Wired today's live prescribed workout, 3-day forward forecast, planned sessions, and travel/recovery status directly into Coach Chat so it never contradicts the core coaching engine or invents conflicting workouts.",
                    "Live Recovery & Date Fidelity: Fixed stale recovery scores and phantom travel days by date-tagging prior-day chat history, anchoring persistent memory facts to calendar dates, and enforcing the live athlete-timezone snapshot as the single source of truth.",
                    "Focused Answers Without Unsolicited Pitches: Updated Coach Chat directives so analytical/review questions (e.g. weekly ride analysis) are answered directly without tacking on unsolicited workout proposals or Zwift push prompts."
                ]
            },
            {
                "version": "v2.29.3",
                "date": "2026-11-29",
                "title": "XSS-Based Weekly Compliance",
                "items": [
                    "Weekly Compliance on XSS: Switched Macrocycle Weekly Compliance, progress meter, headline readout (actual / target XSS), and collapsed compliance chip to measure against XSS instead of TSS, with TSS load retained as a secondary reference."
                ]
            },
            {
                "version": "v2.29.2",
                "date": "2026-11-29",
                "title": "Power Duration Curve 5s Sprint Fix",
                "items": [
                    "5s Sprint on Power Duration Curve: Fixed the 0W drop-off at 5s on the Power Duration Curve Progression chart and collapsed 5s header chip by wiring 5s current, previous, All-Time PR, and target watts from summary_deltas.sprint_5s."
                ]
            },
            {
                "version": "v2.29.1",
                "date": "2026-11-26",
                "title": "Explicit All-Time Power PR Debrief Callouts",
                "items": [
                    "All-Time PR Coverage & Accuracy: Expanded session PR detection across 5s Sprint and all 12 Spiderweb axes (including first-ever duration marks and tied All-Time PRs) while preventing confirmed power-meterless Strava estimates from blocking real stream-backed All-Time PRs.",
                    "Unmistakable All-Time PR Callouts: Explicitly labels every All-Time PR in the debrief PR banner (gold-amber pills), Pillar 4 status & chips, takeaway badge, and AI Coach insights, and shows proximity to All-Time PR on 30-day bests."
                ]
            },
            {
                "version": "v2.29.0",
                "date": "2026-11-26",
                "title": "Accurate Non-ERG Self-Paced Analysis & Spiderweb Power PR Debriefs",
                "items": [
                    "Multi-Signal ERG vs. Self-Paced Detection: Upgraded 1-Hz stream analysis with tightened CV, plateau flatness, power-cadence coupling veto, and race/free-ride/note signals so steady non-ERG indoor rides are never mislabeled as ERG-locked.",
                    "Tailored Non-ERG Execution Analysis: Self-paced rides are now analyzed on manual pacing discipline, negative vs. positive splits, work-block fade/progression, peak 5s bursts, and >120% FTP surges—both locally and in Gemini AI coaching.",
                    "Spiderweb Power PRs in Daily Debrief: Automatically detects All-Time Spiderweb PRs, 30-Day Spiderweb Bests, and newly unlocked Spiderweb Goal targets across all 12 axes (15s–60m), surfacing them in a dedicated debrief PR banner, Pillar 4, and AI Coach insights."
                ]
            },
            {
                "version": "v2.28.1",
                "date": "2026-11-26",
                "title": "Unified Cross-Device DS Coach Scheduled Workouts",
                "items": [
                    "Cross-Device Scheduled Workout Sync: Workouts scheduled via DS Coach now persist immediately to the SQLite workouts table, update chat action cards as applied across browsers/devices, and invalidate stale 3-day outlook caches so your Mac and phone always stay in sync."
                ]
            },
            {
                "version": "v2.28.0",
                "date": "2026-11-25",
                "title": "1-Hz eFTP Breakthroughs & Goal-Gap-Driven Daily Workouts",
                "items": [
                    "1-Hz eFTP Breakthrough Detection: Wired cached 1-Hz 20m and 60m Strava power stream peaks into eFTP estimation so hard intervals inside longer rides trigger accurate FTP test readiness.",
                    "Goal-Gap-Driven Daily Workouts: Green-recovery daily workout suggestions now target your largest unmet 1-Hz Spiderweb gap relative to your Active Goal (Threshold/Stamina vs. Anaerobic/VO2 Max)."
                ]
            },
            {
                "version": "v2.27.7",
                "date": "2026-11-25",
                "title": "Accurate 12-Axis Goal Progress Percentage",
                "items": [
                    "Realistic Goal Progress Bar: Fixed inflated goal progress percentages by scoring all 12 axes directly against your Active Goal target watts (with an 80%-of-target floor) instead of a 1.0x FTP fallback."
                ]
            },
            {
                "version": "v2.27.6",
                "date": "2026-11-25",
                "title": "Spiderweb & Phenotype Goal Table Parity",
                "items": [
                    "Goal Table Parity: Synced the Phenotype Transformation table below the Spiderweb directly with your Active Goal target_envelope across all 12 durations so Met vs. gap watts never disagree with the Spiderweb."
                ]
            },
            {
                "version": "v2.27.5",
                "date": "2026-11-25",
                "title": "Full 12-Axis Goal Targets on Spiderweb",
                "items": [
                    "12-Axis Goal Parity: Expanded saved and new Active Goal target_envelopes across all 12 Power Skills durations (15s through 60m) so every spoke displays its exact goal gap instead of (No goal)."
                ]
            },
            {
                "version": "v2.27.4",
                "date": "2026-11-25",
                "title": "Spiderweb Timeframe Pills & vs Prior / vs Goal Toggle",
                "items": [
                    "Clean Timeframe Pills: Simplified Spiderweb timeframe tabs to 30D, 60D, 90D, and All-Time.",
                    "vs Prior | vs Goal Delta Toggle: Added a dedicated toggle to switch parenthetical gaps between Prior Period (for 30D/60D/90D) and Active Goal (automatically locked to vs Goal on All-Time)."
                ]
            },
            {
                "version": "v2.27.3",
                "date": "2026-11-25",
                "title": "All-Time PRs vs. Goal Spiderweb Comparison",
                "items": [
                    "All-Time PRs Primary Polygon: Selecting All-Time PRs now plots your All-Time PRs as the primary Spiderweb polygon, evaluates Active Goal gaps against your All-Time PRs, and shows Last 30 Days as the reference baseline."
                ]
            },
            {
                "version": "v2.27.2",
                "date": "2026-11-25",
                "title": "Intuitive Spiderweb Color Scheme & Gap Labels",
                "items": [
                    "Consistent Absolute + (Gap) Labels: Every Spiderweb spoke now shows your absolute tested wattage on line 1 and your parenthetical gap to the relevant metric on line 2 (prior period, All-Time PR, or Active Goal).",
                    "De-Conflicted Color Scheme: Switched the Baseline polygon to Slate (#64748B) and the outer energy-zone arc ring to Indigo (Anaerobic), Teal (VO2 Max), and Amber (Threshold) with an inline zone key."
                ]
            },
            {
                "version": "v2.27.1",
                "date": "2026-11-25",
                "title": "Daily Training Card Spacing Polish",
                "items": [
                    "Consistent Daily Card Spacing: Added matching bottom margin to Today's Training (.workout-stage) on mobile (0.85rem) and desktop (1.5rem) so it no longer sits flush against AI Coach Daily Debrief & Forward Outlook.",
                    "Unified Daily Pane Spacing: Added desktop bottom spacing to the top telemetry grid, prevented double margins on mobile, aligned .main-view-pane display mode with the tab switcher, and bumped style.css?v=74."
                ]
            },
            {
                "version": "v2.27.0",
                "date": "2026-11-25",
                "title": "12-Axis Strava Power Skills Spiderweb",
                "items": [
                    "12-Axis Power Skills Radar: Upgraded the Power Spiderweb from 5 axes to all 12 Strava Power Skills durations (15s, 30s, 1m, 2m, 3m, 5m, 10m, 15m, 20m, 30m, 45m, 60m) computed from 1-Hz Strava power streams.",
                    "Color-Coded Zone Arc Ring: Added Blue (Anaerobic 15s–1m), Green (VO2 Max 2m–10m), and Orange (Threshold 15m–60m) outer arc bands with clean perimeter wattage and W/kg readouts.",
                    "Automatic Local Backfill: Existing cached Strava streams automatically populate all 12 durations locally with zero extra Strava API calls."
                ]
            },
            {
                "version": "v2.26.1",
                "date": "2026-11-25",
                "title": "Fueling Packing List Precision & Mobile Readiness Bar Fix",
                "items": [
                    "Exact Packing List Sync: Derived the Jersey Pocket & Bike Packing Checklist 1:1 from the Hour-by-Hour Feeding Protocol so packed drink mix, gels, and solids always sum to the exact recommended carb target (removing phantom gels on 35g bottle-only rides and carb mix on 0g rides).",
                    "Mobile Readiness Pill Wrapping: Fixed the Optimal Glycogen Readiness card pill row (#fuelingRecoveryPills and #modalReplaceRecoveryPills) so the Yesterday TSS badge wraps cleanly inside the card border on mobile screens."
                ]
            },
            {
                "version": "v2.26.0",
                "date": "2026-11-24",
                "title": "Exact 1-Hz Strava Power Stream Spiderweb & Live Sync Progress",
                "items": [
                    "Exact 1-Hz MMP Peak Calculation: Added strava_activity_mmp_peaks cache and sliding-window Mean Maximal Power (5s, 30s, 1m, 5m, 20m, 60m) computation from per-second Strava watts streams with pause zero-padding.",
                    "Rate-Limit-Safe Background Stream Worker: Automatically backfills missing per-second Strava power streams in the background (newest rides first), reusing already-cached streams locally and pausing safely when approaching Strava X-ReadRateLimit-Usage caps or HTTP 429.",
                    "Live Spiderweb Progress Indicator: Added a live progress pill, progress bar, rate-limit cooldown status, and automatic Spiderweb chart refresh to the Power Spiderweb & Fitness Profile card."
                ]
            },
            {
                "version": "v2.25.2",
                "date": "2026-11-24",
                "title": "Structured ERG-Mode Detection for Indoor Interval Workouts",
                "items": [
                    "Stream-Based ERG Detection: Added within-block 20-second power steadiness analysis (median CV <= 0.055) so structured Zwift/ERG interval workouts with whole-ride VI > 1.05 (e.g. 1.08) are accurately recognized as ERG-locked rather than non-ERG stochastic rides.",
                    "Accurate ERG Fatigue Analysis: Prevented prescribed interval step-downs or block differences in ERG mode from being mislabeled as power fade; AI debriefs now focus on cadence stability, HR drift, and aerobic decoupling."
                ]
            },
            {
                "version": "v2.25.1",
                "date": "2026-11-24",
                "title": "Strava Training Load Display Fix on Cached Debrief Loads",
                "items": [
                    "Fixed Strava 7-Day Load Display Glitch: Resolved a v2.25.0 regression where cached daily debrief loads returned a partial strava payload (without weekly_stats) and overwrote the Strava Training Load (7 Days) card with zeros on page reload.",
                    "Complete Cached Strava Payload: Sticky debrief cache hits now populate full user-scoped weekly_stats (including XSS) and strain_systems directly from local SQLite without extra API calls.",
                    "Frontend State Guard: Hardened renderStrava() and loadDebrief() so partial strava responses can never clear live 7-day training load metrics."
                ]
            },
            {
                "version": "v2.25.0",
                "date": "2026-11-23",
                "title": "Non-Circular 4-Pillar Ride Debrief & Goal Progress",
                "items": [
                    "4-Pillar Ride Debrief Engine: Replaced circular ERG wattage confirmation with four independent pillars — Physiological Response (Efficiency Factor vs. 60-day baseline, stream-computed Pw:Hr aerobic decoupling, HR % max, WHOOP strain & next-day recovery reaction), Readiness & Strategic Fit (independent WHOOP recovery + 14-day HRV ceiling vs. actual session demand), Execution Nuances (VI, ERG detection, planned duration completion, cadence/power/interval fade), and Long-Term Goal Progress (macrocycle phase alignment, pace-adjusted weekly TSS progress bar, FTP gap, and 42-day power trends).",
                    "Cached Strava Streams: Added user-isolated SQLite caching for Strava time/watts/heartrate/cadence streams to power real aerobic decoupling and work-interval fade detection without repeated API calls.",
                    "Anti-Circular AI Coach Debrief: Upgraded Gemini debrief synthesis to analyze all four pillars and deliver per-pillar coaching notes while explicitly avoiding rubber-stamp ERG compliance praise."
                ]
            },
            {
                "version": "v2.24.1",
                "date": "2026-11-23",
                "title": "Forecast Accuracy Backtest Moved to Settings",
                "items": [
                    "Cleaner Daily Training UI: Removed the '📊 Forecast Accuracy Backtest' button from the 3-Day Forecast tab and moved it into a dedicated card inside the Settings modal right below Coaching Preferences & Weekly Schedule."
                ]
            },
            {
                "version": "v2.24.0",
                "date": "2026-11-23",
                "title": "Calibrated Hybrid 3-Branch + Personal Baseline Live Forecast",
                "items": [
                    "Promoted to Live 3-Day Forecast: Upgraded build_preference_aligned_outlook_days() to use PowerSync's backtest-validated Calibrated Hybrid 3-Branch + Personal Baseline WHOOP recovery model (predict_3day_recovery_hybrid) with your 21-day personal recovery baseline and 60-day weekday strain rhythm.",
                    "Heavy-Day Yellow Floor Refinement: Calibrated Heavy Load Today to a -10 to -12 strain-scaled drop with a 36% Yellow floor (eliminating false-Red zone flips while keeping ~12.9 MAE), alongside the 82% full-rest rebound cap, strain-gated Standard branch, and personal-baseline Day +2/+3 reversion.",
                    "Backtest Analyzer Promotion: Updated the Forecast Accuracy Backtest modal to display the Active Live Hybrid model as the primary scorecard compared against Legacy 3-Branch v1 and statistical baselines."
                ]
            },
            {
                "version": "v2.23.0",
                "date": "2026-11-23",
                "title": "Calibrated Hybrid 3-Branch + Personal Baseline Candidate",
                "items": [
                    "Hybrid Candidate Upgrade: Replaced the over-damped linear ridge shadow model with a Calibrated Hybrid 3-Branch + Personal Baseline model that preserves sharp Day +1 nonlinear step dynamics (strain-scaled heavy drop -12 to -19 with 30% floor, full-rest rebound cap raised to 82%, strain-gated Standard branch eliminating +9pt moderate-day bias, and unlogged >=13.5 strain handling) while reverting Days +2/+3 smoothly toward your 21-day personal mean + expected weekday load.",
                    "Accurate Diagnostic Wording: Fixed the Candidate vs. Current diagnostic insight banner so it evaluates both Day +1 and All-3d MAE + Zone Match together and accurately states whether bias and False-Green rate decreased or increased."
                ]
            },
            {
                "version": "v2.22.0",
                "date": "2026-11-23",
                "title": "Candidate Personalized Recovery Model (Shadow Backtest)",
                "items": [
                    "Walk-Forward Candidate Model: Added a strictly out-of-sample Personalized Strain + HRV Mean-Reverting Candidate Model (Bayesian-shrunk ridge regression anchored to your 21-day recovery mean, WHOOP strain, cycling volume, HRV vs. 14d baseline, 2-day stacked strain, and weekday schedule propagation for Days +2/+3) inside the Forecast Accuracy Backtest without altering live forecasts.",
                    "Head-to-Head Scorecard & Learned Profile: Added a shadow comparison card showing Candidate vs. Current 3-Branch Heuristic deltas across Day +1 MAE, All-3d MAE, bias, False-Green rate, and your learned personal sensitivity weights.",
                    "3-Line Timeline Chart & Switchable Confusion Matrix: Plotted Actual WHOOP, Candidate Model, and Current Heuristic together on the Day +1 chart, added Candidate MAE/Bias columns to the Regime Breakdown and Recent Predictions tables, and added a Candidate/Current toggle on the Confusion Matrix."
                ]
            },
            {
                "version": "v2.21.0",
                "date": "2026-11-23",
                "title": "3-Day WHOOP Forecast Backtest & Accuracy Analyzer",
                "items": [
                    "Walk-Forward Backtest Engine: Replays the exact 3-branch WHOOP recovery heuristic against your historical WHOOP & Strava records across Day +1, +2, and +3 to compute MAE, RMSE, signed bias, WHOOP zone accuracy, Forecast Confirmation rate, and workout intensity tier match rate.",
                    "Baseline & Per-Branch Audit: Compares the 3-branch heuristic head-to-head against Rolling 7-Day Personal Mean, 50/50 Mean-Reversion, and Persistence baselines, breaks down Predicted vs. Actual recovery deltas for each heuristic branch, and builds a 3×3 zone confusion matrix + Pearson feature correlations.",
                    "Interactive Backtest Modal & WHOOP History Backfill: Added the '📊 Forecast Accuracy Backtest' modal in the 3-Day Forecast tab (GET /api/review/forecast-accuracy) with a Day +1 Predicted vs. Actual chart and on-demand paginated WHOOP history backfill (up to 180 days)."
                ]
            },
            {
                "version": "v2.20.0",
                "date": "2026-11-21",
                "title": "Persistent Outdoor Route Cache & Incremental Sync",
                "items": [
                    "Persistent Cloud Cache: Precomputed outdoor routes are now saved in outdoor_routes_cache in fitness.db with incremental sync for new rides only.",
                    "On-Demand GPS & Paginated Grid: Route GPS points load only when inspecting a route, tab switches use session cache, and cards render 36 at a time with Show More."
                ]
            },
            {
                "version": "v2.19.6",
                "date": "2026-11-21",
                "title": "Outdoor Route Inspect Modal Reliability",
                "items": [
                    "Inspect Button Fix: Moved #modalOutdoorRouteInspector outside <main> with z-index 9999 and added direct openOutdoorRouteInspectorById() click handling."
                ]
            },
            {
                "version": "v2.19.5",
                "date": "2026-11-20",
                "title": "Outdoor Route Inspector Modal Pop-up",
                "items": [
                    "Route Inspector Pop-up: Moved Route Inspector into a modal pop-up with an × close button (plus backdrop & Escape close) so inspecting a route keeps your scroll position in the list."
                ]
            },
            {
                "version": "v2.19.4",
                "date": "2026-11-20",
                "title": "Outdoor Route Inspector Leaflet Map Fix",
                "items": [
                    "Leaflet Map Background: Added #archiveOutdoorLeafletMap container in index.html and initialized L.map with center/zoom and Google/Carto tile layers matching Daily Training."
                ]
            },
            {
                "version": "v2.19.3",
                "date": "2026-11-20",
                "title": "Outdoor Route Terrain Filter, Inspect Scroll & Leaflet Map",
                "items": [
                    "Terrain Filter Fix: Restored Flat / Rolling / Hilly filtering in renderArchiveGrid().",
                    "Inspect & Map Background: Tapping Inspect or a route card now scrolls to the Route Inspector and renders an interactive Leaflet street/terrain map behind the route."
                ]
            },
            {
                "version": "v2.19.2",
                "date": "2026-11-20",
                "title": "Outdoor Routes Strava Link Cleanup",
                "items": [
                    "Card Button Cleanup: Replaced the remaining Send to Garmin button on outdoor route cards with Open in Strava ↗ and removed the Garmin Connect card from Settings."
                ]
            },
            {
                "version": "v2.19.1",
                "date": "2026-11-20",
                "title": "Outdoor Routes Terrain Filter (Flat / Rolling / Hilly)",
                "items": [
                    "Terrain Preset Pills: Added All / Flat (<30 ft/mi) / Rolling (30–65 ft/mi) / Hilly (>65 ft/mi) filter pills to Outdoor Routes in the Workout Archive."
                ]
            },
            {
                "version": "v2.19.0",
                "date": "2026-11-20",
                "title": "Outdoor Routes Strava Link & GPX Export",
                "items": [
                    "Open in Strava: Replaced the Garmin Connect login flow with direct 'Open in Strava ↗' links on every outdoor route card and in the Route Inspector (alongside ⬇️ .GPX export) so you can create/star a Strava route for automatic Garmin sync.",
                    "Cleaner Connections UI: Removed the Garmin Connect login card from Settings and the navbar Connections dropdown."
                ]
            },
            {
                "version": "v2.18.6",
                "date": "2026-11-20",
                "title": "Outdoor Routes Archive Endpoint Fix",
                "items": [
                    "Outdoor Routes API Fix: Restored outdoor_routes in GET /api/workouts/archive so synced Strava outdoor rides populate in the Workout Archive."
                ]
            },
            {
                "version": "v2.18.5",
                "date": "2026-11-20",
                "title": "Outdoor Routes Strava Backfill & Cache-Bust",
                "items": [
                    "Outdoor Routes Backfill: Automatically fetches up to 200 Strava activities and triggers full backfill when recent cached rides are all indoor/Zwift.",
                    "Cache-Bust & Manual Sync: Bumped static asset versions (app.js?v=150, style.css?v=72) and added a Sync Strava Routes button."
                ]
            },
            {
                "version": "v2.18.4",
                "date": "2026-11-20",
                "title": "Ride Debrief Normalized Power Labels",
                "items": [
                    "Ride Debrief NP Labels: Relabeled the Ride Debrief power card from 'Avg Power' to 'Norm. Power', updated the Full Debrief card to 'NP vs Target' with 'W NP' units, and added 'NP' tags to multi-session pills.",
                    "Accurate Coach Debrief Copy: Fixed local debrief prose ('W avg' → 'W NP'), explicitly tagged all Gemini debrief prompt power metrics as Normalized Power (NP) with a no-'average power' guardrail, and clarified today_completed_activity NP vs avg power fields for Coach Chat."
                ]
            },
            {
                "version": "v2.18.3",
                "date": "2026-11-20",
                "title": "Garmin Connections Dropdown & Session Token Import",
                "items": [
                    "Garmin in Connections Dropdown: Added live Garmin Connect status to the top navbar Connections menu.",
                    "Session Token Workaround: Added 1-step Garmin session token paste in Settings for cases where Garmin SSO blocks cloud server IPs from password login."
                ]
            },
            {
                "version": "v2.18.2",
                "date": "2026-11-20",
                "title": "Outdoor Routes Archive Null-Map Fix",
                "items": [
                    "Outdoor Routes Display Fix: Fixed a crash when Strava activities have map: null in raw_json, aligned outdoor cycling detection with Ride History, and added automatic Strava fetch fallback."
                ]
            },
            {
                "version": "v2.18.1",
                "date": "2026-11-20",
                "title": "Outdoor Recommendation Duration Inheritance",
                "items": [
                    "Active Workout Duration Sync: Switching to the Outdoor Ride tab now inherits today's Coach-scheduled or active workout duration (e.g. 90m) instead of defaulting to 60m."
                ]
            },
            {
                "version": "v2.18.0",
                "date": "2026-11-20",
                "title": "Outdoor Route Archive, Time/Distance Search & Garmin Course Sync",
                "items": [
                    "Outdoor Routes in Workout Archive: Added Indoor Workouts | Outdoor Routes pill toggle with Time (<45m to 2h+) and Distance (<15 mi to 60+ mi) preset search pills and SVG route previews.",
                    "1-Click Garmin Connect Course Push: Added Garmin Connect login in Settings (with 2FA support) and direct 1-click GPX course upload to Garmin Connect Courses (plus .GPX download).",
                    "Outdoor Ride Recommendation Fix: Expanded candidate history from 40 to 300 rides and added range parsing (e.g. 75-90 min) so in-window rides are prioritized above shorter rides."
                ]
            },
            {
                "version": "v2.17.14",
                "date": "2026-11-20",
                "title": "Fueling Timeline & Packing Checklist Cleanup",
                "items": [
                    "Consistent Ride-Clock Fueling Timeline: Folded <=15m tails into the previous hour, replaced relative Min 15/Min 40 timestamps with actual ride-clock minutes, and ensured item carbs sum to each hour's target.",
                    "Weather-Accurate Packing Checklist: Restricted Electrolyte Salt Capsules to very hot & humid outdoor rides (>=82°F & >=60% humidity, or >=88°F) and fixed singular/plural bottle & gel labels."
                ]
            },
            {
                "version": "v2.17.13",
                "date": "2026-11-20",
                "title": "Plain-Text W' Formatting & Anaerobic Battery Context",
                "items": [
                    "No Raw LaTeX in Chat: Stripped $W'$, $W'_{bal}$, and similar LaTeX wrappers in both clean_model_output() and app.js (v=149) and instructed Gemini to use plain text.",
                    "Anaerobic Battery Baseline Context: Clarified in the coach prompt that the default 20 kJ W' setting is a baseline capacity rather than an unusually large anaerobic battery."
                ]
            },
            {
                "version": "v2.17.12",
                "date": "2026-11-20",
                "title": "Gemini 2.5 Flash Latency & Payload Tuning",
                "items": [
                    "Primary Model & Zero-Thinking Fast Mode: Switched primary Coach Chat model to gemini-2.5-flash with thinkingBudget: 0 (and low thinkingLevel on Gemini 3 previews) to eliminate 20s+ ReadTimeouts.",
                    "Leaner Prompt Payload: Compacted athlete snapshot JSON, capped history to 10 turns (1,200 chars/turn), and set maxOutputTokens to 2048 for 2–5s responses."
                ]
            },
            {
                "version": "v2.17.11",
                "date": "2026-11-20",
                "title": "Duration Fallback & Gemini Timeout Resilience",
                "items": [
                    "Accurate Duration Adaptation: Updated offline coach duration adaptation to prescribe the exact requested duration (e.g. 75–90m aerobic endurance) instead of a hardcoded 30–45m response.",
                    "Faster Gemini Fallback Chain: Enabled low thinkingLevel on gemini-3.8-flash and tightened per-model timeout to 14s so backup Gemini models are reached within the 40s budget."
                ]
            },
            {
                "version": "v2.17.10",
                "date": "2026-11-20",
                "title": "Plain-English Coaching Copy",
                "items": [
                    "Plain-English UI & Agent Copy: Replaced 'telemetry' with natural, plain-English phrasing ('training data', 'ride data', 'Ride Details', 'Reviewing your training data...') across index.html, app.js (v=148), coach_chat_service.py, and coach_tools.py."
                ]
            },
            {
                "version": "v2.17.9",
                "date": "2026-11-20",
                "title": "Whoop Metrics Column Key Hotfix",
                "items": [
                    "Fixed SQLite Row Key Error: Updated execute_clear_plan() and execute_clear_travel_recovery_week() in plan_service.py to read hrv_rmssd and sleep_performance instead of hrv and sleep_score."
                ]
            },
            {
                "version": "v2.17.8",
                "date": "2026-11-20",
                "title": "Chat Intent Guard, Travel Tag Clear & Timeout Resilience",
                "items": [
                    "Intent & Auto-Schedule Guard: Tightened Coach Chat and forecast directive parsing so casual questions, negations, and error reports never auto-schedule a 45-min workout or activate Travel & Recovery Week.",
                    "Clear Travel & Recovery Week Tag: Added clear_travel_recovery_week tool and chat action so athletes can immediately clear a mistaken Travel & Recovery Week tag and restore normal workouts and 3-day forecasts.",
                    "Timeout & Error Resilience: Lowered Gemini deadline to 40s, moved fallback memory distillation to a background thread to avoid 60s proxy timeouts, and surfaced exact HTTP error details in the chat UI (app.js?v=147)."
                ]
            },
            {
                "version": "v2.17.7",
                "date": "2026-11-19",
                "title": "Gemini 3.8 Flash Paid-Tier Upgrade",
                "items": [
                    "Primary Model Upgrade: Upgraded Coach Chat (coach_chat_service.py), Chat Status/Test (chat.py), and Daily Ride Debriefs (review_coach.py) to gemini-3.8-flash as the primary Paid-Tier model.",
                    "Paid-Tier Fallbacks: Added gemini-3.1-pro-preview alongside gemini-flash-latest, gemini-3-flash-preview, and gemini-3.5-flash-lite for automatic resilience."
                ]
            },
            {
                "version": "v2.17.6",
                "date": "2026-11-19",
                "title": "Low-Thinking Latency & Multi-Model Error Trace",
                "items": [
                    "Low Thinking Level for Fast Chat: Configured thinkingConfig: {thinkingLevel: 'low'} on gemini-3-flash-preview and gemini-3.1-flash-lite so Gemini doesn't spend 20+ seconds thinking before answering.",
                    "55s Backend / 65s Frontend Budget: Raised per-request timeout to 35s (55s overall) and frontend AbortController to 65s (app.js?v=146).",
                    "Multi-Model Error Trace: Surfaces errors from up to 3 attempted models when falling back so any rate limit or timeout is immediately visible."
                ]
            },
            {
                "version": "v2.17.5",
                "date": "2026-11-19",
                "title": "Gemini ReadTimeout Budget Expansion",
                "items": [
                    "Extended Per-Model & Overall Timeout Budget: Increased call_gemini_api() overall deadline to 48s (22s per HTTP call) and frontend AbortController timeout to 60s (app.js?v=145) so fallback to gemini-3.1-flash-lite has sufficient time to complete generation without ReadTimeout."
                ]
            },
            {
                "version": "v2.17.4",
                "date": "2026-11-19",
                "title": "Flash-Lite 500-RPD Fallback & Error Diagnostics",
                "items": [
                    "Flash-Lite 500-RPD Fallback: Added gemini-3.5-flash-lite and removed the early 429 break in call_gemini_api() so Free-Tier keys that hit the 20-RPD Flash cap seamlessly fall through to 500-RPD Flash-Lite models.",
                    "Per-User Error Diagnostics: Recorded the exact Gemini API error reason per user (_LAST_GEMINI_ERROR_BY_USER) and surfaced it in the offline fallback notice and /api/chat/test-connection."
                ]
            },
            {
                "version": "v2.17.3",
                "date": "2026-11-19",
                "title": "AI Coach Chat Hang & Timeout Fix",
                "items": [
                    "32s Backend Deadline & Rate-Limit Bailout: Enforced a 32-second overall deadline (15s per request) in call_gemini_api(), trimmed fallback models to active Free-Tier Flash models, removed the slow ListModels catalog loop, and bailed out cleanly after 2 HTTP 429 responses so chat never hangs waiting on 100+ seconds of retries.",
                    "Async Memory Distillation: Moved maybe_update_conversation_memory() to a background thread so Gemini chat replies return immediately.",
                    "45s Frontend Timeout Guard: Added an AbortController 45s timeout and HTTP status check to sendCoachMessage() (app.js?v=144) so the 'Analyzing telemetry...' indicator never gets stuck."
                ]
            },
            {
                "version": "v2.17.2",
                "date": "2026-11-19",
                "title": "AI Coach Tool-Calling Loop & Weekly Fallback Fix",
                "items": [
                    "Tool-Calling Synthesis Fix: Increased max_tool_turns to 5 in call_gemini_api() and omitted tool declarations on the final turn so multi-tool queries (e.g. 'analyze my week so far') always produce a synthesized Gemini response instead of dropping out of the loop.",
                    "Free-Tier Rate-Limit Protection: Capped ListModels fallback to 3 Flash models instead of querying every Gemini model in the catalog.",
                    "Weekly Summary Fallback & Transparency: Added a weekly training load & recent rides summary branch to generate_sports_science_fallback_response() and a clear offline-fallback notice when the Gemini API is unavailable or rate-limited."
                ]
            },
            {
                "version": "v2.17.1",
                "date": "2026-11-19",
                "title": "Gemini Flash-Latest Default Model",
                "items": [
                    "Default AI Coach Model: Updated Coach Chat (coach_chat_service.py), Chat Status/Test (chat.py), and Daily Ride Debriefs (review_coach.py) to prioritize gemini-flash-latest first, keeping gemini-3.8-flash and gemini-3-flash-preview as automatic fallbacks."
                ]
            },
            {
                "version": "v2.17.0",
                "date": "2026-11-19",
                "title": "Per-Connection Enable/Disable Toggles",
                "items": [
                    "Per-Connection Enable Switches in Settings: Toggle any integration (Strava, Whoop, Wyze Scale, Apple Health, Zwift, AI Coach) on or off with instant persistence (POST /api/settings/connections/toggle).",
                    "Skip Disabled Syncs: Dashboard and backend auto-sync skip disabled integrations so unused services are never polled or checked.",
                    "Filtered Connections Indicator: The top Connections dropdown and X/Y status pill now display and count only enabled connections (style.css?v=71, app.js?v=143)."
                ]
            },
            {
                "version": "v2.16.0",
                "date": "2026-11-18",
                "title": "Apple Health Webhook Push & Manual Biometrics",
                "items": [
                    "Automated iPhone Push (POST /api/apple-health/ingest): Personal per-user Bearer token webhook supporting Health Auto Export (iOS) JSON and Apple Shortcuts JSON payloads.",
                    "Manual Biometric Entry (POST /api/apple-health/manual): Inline Settings form for logging Resting HR, HRV, Sleep, Weight, Body Fat %, VO2 Max, and Readiness.",
                    "Readiness & Weight Sync: Automatically powers the dashboard Readiness & Recovery card when Whoop is not connected and keeps athlete weight in sync.",
                    "In-App Setup Guide & Connections Badge: Step-by-step iOS setup instructions in Settings and live status in the Connections dropdown (app.js?v=142)."
                ]
            },
            {
                "version": "v2.15.5",
                "date": "2026-11-18",
                "title": "Wyze Connections Dropdown & Dashboard Summary Fix",
                "items": [
                    "Fixed get_wyze_scale_summary() accepting the limit parameter and returning a structured latest object so /api/dashboard resolves integrations.wyze.connected = true and displays live synced lbs in the Connections dropdown.",
                    "Added automatic Wyze login & scale sync when saving Wyze credentials via Save Settings (POST /api/settings) or on dashboard refresh."
                ]
            },
            {
                "version": "v2.15.4",
                "date": "2026-11-18",
                "title": "Daily Training Streamline",
                "items": [
                    "Removed Recent Workouts (Strava) from Daily Training: Removed the redundant #cardRecentWorkouts table from the Daily Training tab now that full ride logs and analytics live in the Ride History tab.",
                    "Asset Cache Busting: Bumped app.js?v=141 and style.css?v=70."
                ]
            },
            {
                "version": "v2.15.3",
                "date": "2026-11-18",
                "title": "Ride Inspector Pop-Up Modal Fix",
                "items": [
                    "Centered Pop-Up Modal: Updated #modalRideInspector to use PowerSync's .modal-overlay / .modal-dialog / .modal-close styling and .open class toggling so clicking any ride in the Ride Log, Heatmap, or Scatter Plot opens the Ride Telemetry pop-up.",
                    "Asset Cache Busting: Bumped app.js?v=140."
                ]
            },
            {
                "version": "v2.15.2",
                "date": "2026-11-18",
                "title": "Ride Log Miles Display",
                "items": [
                    "Ride Log & Inspector in Miles: Updated renderHistoryRideTable() and openRideInspectorModal() to display ride distances in miles (mi).",
                    "Asset Cache Busting: Bumped app.js?v=139."
                ]
            },
            {
                "version": "v2.15.1",
                "date": "2026-11-18",
                "title": "Sticky Daily Ride Debrief Caching",
                "items": [
                    "Persistent Daily Ride Debrief Cache: Cached the analyzed ride debrief per user by local calendar date and activity signature so reloading the tab restores the Ride Debrief instantly without re-running AI analysis.",
                    "Automatic New-Activity Invalidation: Syncing a new Strava activity today automatically invalidates the cache and re-evaluates the day's sessions collectively; explicit Regenerate also refreshes on demand.",
                    "Frontend Coalescing & Sticky View: Coalesced concurrent debrief fetches on startup and kept the Ride Debrief view sticky for the rest of the day (app.js?v=138)."
                ]
            },
            {
                "version": "v2.15.0",
                "date": "2026-11-18",
                "title": "Wyze Smart Scale Integration & Dual-Unit Weight Engine",
                "items": [
                    "Wyze Smart Scale Cloud Sync: Added native Wyze Scale API client (app/services/wyze_service.py) supporting Scale, Scale S, Scale X, and Scale Ultra with triple-MD5 authentication, Developer Key ID + API Key, TOTP 2FA, and an Apple ID Sign-In setup guide.",
                    "Dual-Unit Weight Architecture: Displays body weight in lbs across the UI (Athlete Power Profile, Connections menu, and Settings) while automatically converting and storing kg for all W/kg power references (5-axis Power Spiderweb, phenotype benchmarks, Ride History MMP curve, and pre-ride fueling).",
                    "Automatic & Manual Scale Sync: Auto-syncs latest Wyze weigh-in and body composition (body fat %, muscle mass, body water %) on dashboard load with 1-click Connect & Sync in Settings."
                ]
            },
            {
                "version": "v2.14.0",
                "date": "2026-11-18",
                "title": "Coach FTP Test Readiness & Timing Advisor",
                "items": [
                    "FTP Test Readiness Engine: Evaluates training block timing, FTP staleness, eFTP breakthrough signals, Whoop recovery, and 48h High XSS fatigue clearance (0–100 score).",
                    "Optimal Window & Protocol Selection: Identifies the best upcoming test day and recommends either a Coggan 20-Min Standard FTP Test or Progressive Ramp Test.",
                    "1-Click Test Launch & Result Logging: Load the recommended FTP test directly into Today's Training (with ZWO/Intervals.icu export) or log a new FTP result to recalibrate zones and spiderweb goals."
                ]
            },
            {
                "version": "v2.13.0",
                "date": "2026-11-18",
                "title": "Local Ride History DB & Incremental Sync",
                "items": [
                    "Local IndexedDB Persistence: Ride History analytics are now cached locally in IndexedDB (PowerSyncRideHistoryDB) scoped per user, range, and environment for instant tab loads across reloads.",
                    "Incremental Refresh Sync: Clicking Refresh triggers sync=true on /api/history/analytics to pull newer Strava rides and Whoop metrics and update the local database.",
                    "Asset Cache Busting: Bumped app.js?v=135."
                ]
            },
            {
                "version": "v2.12.2",
                "date": "2026-11-18",
                "title": "3-Tier Strain Distribution Fix",
                "items": [
                    "Volume & Strain Distribution: Fixed ride_history_service.py reading low_xss, high_xss, and peak_xss from calculate_activity_strain() (and forwarding max_watts from raw_json) so the 3-Tier Strain chart and Single-Ride Inspector display non-zero Low/High/Peak strain."
                ]
            },
            {
                "version": "v2.12.1",
                "date": "2026-11-18",
                "title": "Ride History Google Maps Tiles",
                "items": [
                    "Google Maps Base Layer: Switched the Ride History heatmap and Single-Ride Inspector mini-map from CartoDB to PowerSync's Google Maps Leaflet tile layer (getTileLayerConfig) so no external map API key is required.",
                    "Asset Cache Busting: Bumped app.js?v=134."
                ]
            },
            {
                "version": "v2.12.0",
                "date": "2026-11-18",
                "title": "Ride History & Explorer Tab",
                "items": [
                    "4th Top-Level Navbar Tab: Added Ride History & Explorer with range-aware filters (7D, 30D, 90D, YTD, 1Y, All Time) and Indoor/Outdoor toggles.",
                    "Period in Sport Recap & KPI Strip: Auto-generated highlights and prior-period delta badges for Distance, Moving Time, Elevation, Work, TSS, and Avg NP/EF.",
                    "Volume, PMC & Recovery Matrix: Added Weekly/Monthly Volume & 3-Tier Strain chart, CTL/ATL/TSB PMC curve with Whoop Recovery % overlay, Recovery x Performance buckets & scatter plot, and MMP Power Curve.",
                    "One Map Heatmap & Ride Inspector: Added Leaflet geographic ride heatmap with intensity bleed and a searchable Ride Log with Single-Ride Inspector modal."
                ]
            },
            {
                "version": "v2.11.14",
                "date": "2026-11-18",
                "title": "Outdoor Route Briefing & UI Polish",
                "items": [
                    "Outdoor Alternative Route Briefings: Generated tailored ai_rationale and coaching_tips for all alternative outdoor route options so Ride Briefing • Route Analysis is always populated when switching options.",
                    "Outdoor Header Cleanup: Restyled the Route Map header thumbnail for light-theme contrast, removed the redundant inline Collapse Tile button, and bumped style.css?v=69 & app.js?v=132."
                ]
            },
            {
                "version": "v2.11.13",
                "date": "2026-11-18",
                "title": "Accurate Fueling Plan Previews",
                "items": [
                    "Backend Fueling Preview: Attached exact carbs_per_hour_g from generate_fueling_plan() to all indoor workout and outdoor route options.",
                    "Frontend Alignment: Replaced hardcoded card approximations in renderWorkoutOptions() and renderOutdoorOptions() with formatCarbPreview() so card previews match the proposed fueling plan 1:1 (including intensity and Whoop fatigue boosts).",
                    "Asset Cache Busting: Bumped app.js?v=131."
                ]
            },
            {
                "version": "v2.11.12",
                "date": "2026-11-17",
                "title": "Streamlined Workout Archive Header",
                "items": [
                    "Removed Top Archive Bar: Hid the redundant .dashboard-toolbar ('Workout Archive & Customizer') on the Workout Archive tab so the Archive/Library and Customizer panels sit cleanly at the top.",
                    "Asset Cache Busting: Bumped app.js?v=130."
                ]
            },
            {
                "version": "v2.11.11",
                "date": "2026-11-17",
                "title": "Auto-Archive Every Zwift Push",
                "items": [
                    "Guaranteed Zwift Push Archiving: Hardened all four Zwift push paths (Daily Training, Archive/Customizer, AI Coach chat, and Coach tool calling) to always persist pushed workouts to the user's SQLite Archive with date-scoped or custom IDs."
                ]
            },
            {
                "version": "v2.11.10",
                "date": "2026-11-17",
                "title": "Archive Duration Filter Fix",
                "items": [
                    "Unified Archive Duration Filter: Added All Durations option and updated renderArchiveGrid() so selecting a specific duration (e.g. 45 min) filters archived workouts to ±5 min in addition to scaling library templates.",
                    "Asset Cache Busting: Bumped app.js?v=129."
                ]
            },
            {
                "version": "v2.11.9",
                "date": "2026-11-17",
                "title": "Clean PowerSync Workout Archive",
                "items": [
                    "Removed Strava Auto-Import from Archive: Reverted pulling raw Strava rides into get_archived_workouts() so the Archive only shows structured PowerSync workouts.",
                    "Preserved Date-Scoped IDs: Kept date-scoping in save_scheduled_workout() so pushed daily workouts never overwrite prior days going forward."
                ]
            },
            {
                "version": "v2.11.8",
                "date": "2026-11-17",
                "title": "Spiderweb Click Popup Fix",
                "items": [
                    "Spiderweb Axis Click Popup Fix: Populated currentSpiderwebData inside renderPowerSpiderweb() so clicking any power number or vertex opens the detail modal immediately on initial load, with pointer-events=\"all\" hit targets, and bumped app.js?v=128."
                ]
            },
            {
                "version": "v2.11.7",
                "date": "2026-11-17",
                "title": "Archive History Preservation & Strava Rides",
                "items": [
                    "Date-Scoped Archive IDs: Fixed save_scheduled_workout() overwriting prior days' workouts when pushing workout_primary or workout_alt_* on a new day.",
                    "Completed Strava & Zwift Rides in Archive: Surfaced completed cycling rides from strava_activities in the Workout Archive with editable intervals so past rides can be customized and re-pushed to Zwift.",
                    "Asset Cache Busting: Bumped app.js?v=127."
                ]
            },
            {
                "version": "v2.11.6",
                "date": "2026-11-17",
                "title": "Strava 64-Bit ID & id_str Compatibility",
                "items": [
                    "Canonical String ID Extraction: Added extract_strava_id() in strava_service.py preferring Strava's id_str field over numeric id (with string fallback) to safely handle 64-bit Activity and Athlete IDs.",
                    "OAuth Athlete Metadata Preservation: Normalized athlete.id_str during Strava OAuth code exchange and preserved athlete metadata across token refreshes.",
                    "End-to-End String ID Propagation: Updated Strava activity upserts, Coach Tools, Outdoor Coach, Review Coach, Plan Service, and Dashboard responses to consistently emit string IDs."
                ]
            },
            {
                "version": "v2.11.5",
                "date": "2026-11-17",
                "title": "Collapsible Archive & Customizer Panels",
                "items": [
                    "Unified Archive & Library Panel: Removed the separate top header panel and unified search, duration selector, filter pills, and workout cards inside a single collapsible Workout Archive & Library card.",
                    "Expand & Collapse Controls: Added Collapse/Expand buttons to both the Workout Archive & Library and Workout Customizer panels, wired into the master Collapse All / Expand All toolbar toggle.",
                    "Asset Cache Busting: Bumped app.js?v=126."
                ]
            },
            {
                "version": "v2.11.4",
                "date": "2026-11-17",
                "title": "Adaptive Duration Pill Override Fix",
                "items": [
                    "Duration Pill Override Fix: Fixed a bug where clicking 35m (or any duration pill) in Today's Training reverted back to 45m due to forecast continuity and scheduled workout duration locks.",
                    "Dynamic Archetype & Express Scaling: Added rebuild_workout_for_duration() and dynamic duration scaling for Express, Base, Flush, and Coach-Scheduled workouts so interval blocks and TSS match the selected pill duration.",
                    "Forecast Continuity Sync: Persists explicit duration pill changes into today's forecast entry and scheduled workout record."
                ]
            },
            {
                "version": "v2.11.3",
                "date": "2026-11-16",
                "title": "iPhone Tab Switcher Fit Fix",
                "items": [
                    "iPhone 3-Tab Navbar Fit: Scaled .main-view-tabs-container and .main-view-tab-btn on mobile (<=640px) so Daily Training, Long-Term Analysis, and Workout Archive all fit cleanly inside iPhone viewports without left/right clipping.",
                    "Asset Cache Busting: Bumped style.css?v=68."
                ]
            },
            {
                "version": "v2.11.2",
                "date": "2026-11-16",
                "title": "Streamlined Power Curve Progression",
                "items": [
                    "Removed Monthly Mini-Spiderwebs: Removed the monthly mini-spiderweb grid and view switcher in favor of the clean 3-Line Power Duration Curve chart."
                ]
            },
            {
                "version": "v2.11.1",
                "date": "2026-11-16",
                "title": "Full-Width Spiderweb & Clickable Detail Popup",
                "items": [
                    "Full-Width Spiderweb Layout: Removed the right-hand metrics column and expanded the spiderweb radar across the full card width (max-width: 860px) for much larger graphics and numbers.",
                    "Click-to-Inspect Axis Popup: Clicking any wattage number or vertex on the spiderweb opens a detail modal showing current vs prior power, All-Time PR, benchmark ceiling progress, and active goal targets.",
                    "Asset Cache Busting: Bumped style.css?v=67 and app.js?v=124."
                ]
            },
            {
                "version": "v2.11.0",
                "date": "2026-11-16",
                "title": "All-Time Strava History Backfill & Background Sync",
                "items": [
                    "Paginated All-Time Strava Backfill: sync_all_strava_activities() paginates /athlete/activities at 200/page across full history with incremental watermarks and 429 rate-limit protection.",
                    "Background Sync & Endpoints: Auto-triggers background backfill on Strava OAuth connect and first Spiderweb load, plus POST /api/auth/sync/strava/full and GET /api/auth/sync/strava/status.",
                    "Spiderweb UI Trigger: Added 🔄 Sync All-Time button with live activity count polling and automatic Power Spiderweb refresh."
                ]
            },
            {
                "version": "v2.10.2",
                "date": "2026-11-16",
                "title": "Power Spiderweb Readability & Graphic Scale",
                "items": [
                    "Larger Spiderweb Radar Panel: Widened the left radar column in .spiderweb-main-layout and expanded #spiderwebSvg viewBox to 600x455 with a 29% larger radar radius (142 vs 110).",
                    "Readable Axis & Ring Numbers: Scaled up wattage, W/kg, delta, goal target, and percentage ring tick font sizes (11–14px) and vertex markers in renderSpiderwebSvg().",
                    "Asset Cache Busting: Bumped style.css?v=66 and app.js?v=122."
                ]
            },
            {
                "version": "v2.10.1",
                "date": "2026-11-15",
                "title": "Workout Archive Tab Visibility Fix",
                "items": [
                    "Navbar Tab Switcher Width Fix: Removed the 440px max-width cap on .main-view-tabs-container and added a 1320px responsive wrap breakpoint so the Workout Archive tab is fully visible without overlapping Connections.",
                    "Asset Cache Busting: Bumped style.css?v=65 and app.js?v=121."
                ]
            },
            {
                "version": "v2.10.0",
                "date": "2026-11-15",
                "title": "Workout Archive, Customizer & Zwift Sync Agent",
                "items": [
                    "Workout Archive & Library Tab: Browse prior/saved workouts and all 19 structured Coach archetypes with search, zone filters, duration scaling, and SVG power sparklines.",
                    "Interactive Workout Customizer: Edit interval blocks, scale intensity (-10% to +10%) or duration, preview live Coggan NP/IF/TSS & 3-tier XSS, save to Archive, download .zwo, or push directly to Zwift.",
                    "AI Coach Agent Tools: Added search_workout_archive_and_library, customize_and_save_workout, and send_workout_to_zwift so the AI Coach can find, tailor, and send library/archive workouts to Zwift on command."
                ]
            },
            {
                "version": "v2.9.9",
                "date": "2026-11-15",
                "title": "Workout Option Badge Overlap Fix",
                "items": [
                    "Workout Option Card Active Pill: Added right-side clearance on .workout-option-card.active .workout-option-badge so long target labels wrap cleanly instead of overlapping the ✓ Active pill."
                ]
            },
            {
                "version": "v2.9.8",
                "date": "2026-11-15",
                "title": "Desktop & Mobile Telemetry Header Fix",
                "items": [
                    "Telemetry Card Header Layout: Moved status badges (Today, Optimal Load Balance, DS Live/Connected) inline/wrapped with each card title inside .card-header-left so 3-column desktop cards never squeeze titles into single-character vertical columns."
                ]
            },
            {
                "version": "v2.9.7",
                "date": "2026-11-13",
                "title": "Program & Spiderweb Mobile Grid Fix",
                "items": [
                    "Mobile Header Grid Layout: Switched #programCardHeader and #powerSpiderwebHeader to a 2-column CSS Grid on mobile with a dedicated 2x2 .program-action-btns row below so titles, badges, and descriptions always render at full width."
                ]
            },
            {
                "version": "v2.9.6",
                "date": "2026-11-13",
                "title": "All-Time PR Chip & Long-Term Mobile Polish",
                "items": [
                    "All-Time PRs Summary Chip Fix: Displayed true all_time_pr_watts (e.g., 280W PR) instead of 30-day current_watts in Power Spiderweb collapsed summary chips when All-Time PRs is selected.",
                    "Long-Term Analysis Header Polish: Hid timeframe tabs and action buttons when collapsed and pinned Collapse/Expand controls to the top-right on mobile."
                ]
            },
            {
                "version": "v2.9.5",
                "date": "2026-11-13",
                "title": "Tight Mobile UI & Dropdown Fix",
                "items": [
                    "Compact Telemetry Card Headers: Removed the redundant Sync Whoop button and eliminated header wrapping and dead space across Whoop Biometrics, Strava Training Load, Ride Debrief, and Today's Training panels.",
                    "Connected Services Dropdown Positioning: Anchored #connectionsDropdownMenu within viewport bounds on mobile so it no longer clips off the left edge of the screen."
                ]
            },
            {
                "version": "v2.9.4",
                "date": "2026-11-13",
                "title": "Auto Ride Debrief Panel (Startup Fix)",
                "items": [
                    "Initial-Load Ride Debrief Persistence: Prevented loadWorkout() from overwriting state.activeCoachView = 'prescribed' on initial page load so the top-right panel stays in Ride Debrief mode whenever a ride has already occurred today."
                ]
            },
            {
                "version": "v2.9.3",
                "date": "2026-11-13",
                "title": "Auto Ride Debrief Panel",
                "items": [
                    "Automatic Ride Debrief Mode: Top-right panel automatically switches from Ride Briefing to Ride Debrief once a completed ride is detected today, while keeping a quick toggle back to Ride Briefing.",
                    "Theme & Navigation Polish: Fixed Duration metric text color to var(--text-primary) and preserved the Full Debrief ↓ jump link."
                ]
            },
            {
                "version": "v2.9.2",
                "date": "2026-11-13",
                "title": "Whole-Ride NP Target Alignment",
                "items": [
                    "Whole-Ride Normalized Power Targets: Updated resolve_day_prescribed_target() to compute expected Coggan 30s rolling Normalized Power across all prescribed intervals (including Warmup, Cooldown, Rest, and Repeats blocks) so Power vs Target matches an exact ERG ride.",
                    "Primary Zone Preservation: Preserved accurate physiological zone labels (e.g., Zone 3 Tempo, VO2 Max) from the main work intervals even when recovery valleys lower the whole-ride NP."
                ]
            },
            {
                "version": "v2.9.1",
                "date": "2026-11-13",
                "title": "Exact Zwift Target Wattage Precision",
                "items": [
                    "Half-Up Rounding Parity: Matched backend ZWO power calculation to frontend Math.round() and increased the truncation guard to +0.25W so Zwift ERG targets never drop 1W below prescribed watts.",
                    "Intervals.icu Precision Sync: Updated Intervals.icu workout text generation to emit precision-compensated percentages instead of integer percentages that truncated in Zwift.",
                    "Fresh FTP Regeneration: Ensured push_to_intervals_icu and /api/workouts/download-zwo always regenerate ZWO and Intervals.icu payloads with the athlete's current FTP."
                ]
            },
            {
                "version": "v2.9.0",
                "date": "2026-11-13",
                "title": "Persistent AI Coach Conversation Memory",
                "items": [
                    "Cross-Session Chat Persistence: Stored all AI coach conversations (including proposed workout action cards and tool call pills) in SQLite scoped by user_id.",
                    "Long-Term Memory Distillation: Automatically summarizes older turns beyond the active 14-message context window into durable coaching notes injected into every prompt.",
                    "History & Memory APIs: Added GET/DELETE /api/chat/history and DELETE /api/chat/memory endpoints.",
                    "UI Restoration & Memory Controls: Coach Chat drawer automatically restores prior conversations on open and includes a 🧠 memory inspection/reset button."
                ]
            },
            {
                "version": "v2.8.0",
                "date": "2026-11-12",
                "title": "Unauthenticated Privacy Lockdown & Isolated Sign-In Gate",
                "items": [
                    "Strict Multi-User Privacy: Addressed data leakage by enforcing complete zero-data visibility for unauthenticated visitors and incognito windows.",
                    "Removed Guest Fallbacks: Purged all legacy queries falling back from usr_guest to usr_default across all services and routers.",
                    "Sign-In Portal Gate: Added #unauthenticatedGate concealing private metrics and presenting clean Email and Google OAuth authentication flows.",
                    "Eliminated Auto-Login: Blocked automatic login endpoints from silently authenticating guest visitors as default user accounts."
                ]
            },
            {
                "version": "v2.7.2",
                "date": "2026-11-12",
                "title": "Spiderweb Active Goal & Target Planner Progress Synchronization",
                "items": [
                    "All-Time PRs Progress Fix: Eliminated the bug causing 0% progress in All-Time PRs by replacing the flawed period-delta formula with the unified continuous archetype readiness model.",
                    "Spiderweb & Target Planner Alignment: Synchronized active goal progress calculation across the spiderweb banner and Target Planner cards, ensuring identical completion percentages (e.g. 96.8% readiness).",
                    "Continuous Archetype Readiness: Evaluates athlete power against archetype targets across all 5 durations (5s, 1m, 5m, 20m, 60m) with 2.5x weighting on phenotype signature axes and 1.0x on supporting axes.",
                    "Active Goal Card Badge Alignment: Harmonized planner card badges to clearly indicate active status with exact readiness percentages and watt gaps."
                ]
            },
            {
                "version": "v2.7.1",
                "date": "2026-11-11",
                "title": "Canonical Coggan 7-Zone Power Ribbon & Prescription Fidelity",
                "items": [
                    "Full Coggan 7-Zone Ribbon: Upgraded athlete profile with all 7 scientific Coggan power zones (Z1 Recovery through Z7 Neuromuscular) and eliminated the missing Zone 3 and Threshold wattage gap.",
                    "Sweet Spot Sub-Zone Architecture: Formally framed Sweet Spot (88-94% FTP) as the high-density sub-zone bridging upper Tempo and lower Threshold with a dedicated callout banner.",
                    "Prescription Integrity Verification: Mathematically verified that workout intervals and Zwift .zwo targets are derived directly from explicit percentages of athlete FTP, guaranteeing prescribed training was never impacted by UI zone omissions.",
                    "Responsive Zone Cards & Legend: Redesigned zone cards with physiological descriptors, dynamic wattage scaling, and full light/dark theme contrast."
                ]
            },
            {
                "version": "v2.7.0",
                "date": "2026-11-11",
                "title": "Physiological Monotonicity & Interval Sustained Power Calibration",
                "items": [
                    "Physiological Monotonicity: Enforced P(5s) >= P(30s) >= P(1m) >= P(5m) >= P(20m) >= P(60m) so shorter durations can never have lower power than longer durations.",
                    "Sustained Interval Floors: Eliminated downward sprint-decay capping that artificially degraded steady trainer workouts (e.g. 14m @ 215W+) down to 143W at 5m and 163W at 1m.",
                    "Telemetry-Driven Durations: Anchored 5m, 1m, and sprint intervals to normalized power (NP), average power, and lap telemetry for accurate anaerobic and VO2 representation."
                ]
            },
            {
                "version": "v2.6.9",
                "date": "2026-11-11",
                "title": "Cycling Activity Detection Telemetry & Consistent Ride Counts",
                "items": [
                    "Ride Count Consistency: Synchronized monthly card header and footer ride counts, accurately attributing non-cycling sessions as cross-training (+N cross) without inflating ride tallies.",
                    "Power Telemetry & Indoor Recognition: Enhanced is_cycling_sport to detect smart trainer intervals, indoor rides, and power meter telemetry (watts/kilojoules) regardless of generic 'Workout' tagging.",
                    "Interval Block Peak Extraction: Updated peak power calculations to analyze sustained 10-25m interval blocks (e.g. 3x14m @ 215W+) for accurate 5m and 20m curve modeling.",
                    "Live Strava Auto-Sync: Automatically syncs recent Strava activities when accessing the Power Spiderweb to guarantee same-day rides appear immediately."
                ]
            },
            {
                "version": "v2.6.8",
                "date": "2026-11-11",
                "title": "Refined Mini-Spiderweb Hero Radars & 5-Column Power Strip",
                "items": [
                    "Hero Mini-Spiderweb Centerpiece: Enlarged 105px radar canvas with 5 clearly labeled duration vertices (5s, 1m, 5m, 20m, 60m), concentric rings, and interactive tooltips.",
                    "Full-Width 5-Column Power Strip: Replaced cramped side-by-side pills with a structured 5-column metric strip that perfectly aligns with card boundaries and never overflows.",
                    "Zero Border Clipping: Applied overflow: hidden and box-sizing: border-box across timeline cards and power cells for flawless rendering across all screen sizes."
                ]
            },
            {
                "version": "v2.6.7",
                "date": "2026-11-11",
                "title": "Visual Power Curve Progression & Monthly Mini-Spiderwebs",
                "items": [
                    "3-Line Power Duration Curve: Interactive SVG chart comparing Current Period (Cobalt Blue), Previous Period (Slate Purple dashed), and All-Time PR / Target Envelope (Speed Orange) across 5s, 1m, 5m, 20m, and 60m.",
                    "Monthly Mini-Spiderwebs: Native 5-axis mini-radar charts embedded in monthly progression cards to visualize phenotype evolution and duration balance over time.",
                    "Interactive Timeline View Switcher: 3-way toggle between All, 3-Line Curve, and Mini-Spiderwebs with responsive theme styling."
                ]
            },
            {
                "version": "v2.6.6",
                "date": "2026-11-11",
                "title": "Rider Type Change Macrocycle Reset Confirmation",
                "items": [
                    "User Confirmation on Goal Change: Prompts athlete confirmation before resetting the macrocycle block timeline when selecting or changing rider types or targets.",
                    "Athlete Agency: Clicking OK resets the block to Week 1 (56 days, Base Phase); clicking Cancel updates the target phenotype and envelope while keeping the existing macrocycle schedule intact.",
                    "Dual-Planner & Settings Integration: Confirmation flows seamlessly through both the Fitness Profile Target Planner and the Settings modal."
                ]
            },
            {
                "version": "v2.6.5",
                "date": "2026-11-11",
                "title": "Macrocycle Block Timeline Reset on Goal Activation",
                "items": [
                    "Automatic Block Reset: Selecting a new Rider Type or Spiderweb Goal absent a scheduled race now automatically resets the periodization macrocycle to Week 1 (8-week adaptation block).",
                    "Eliminated Trailing Block Expiration: Prevents new training goals from inheriting an old block's countdown (e.g. 8 days remaining in block), resetting days remaining to 56 days in Base Phase.",
                    "1-Click 'Reset Block' Action: Added #btnResetProgramBlock to the Long-Term Program card and POST /api/program/reset-block endpoint for instant manual block calibration.",
                    "Settings Goal Synchronization: update_program_goal now automatically recalibrates start and target dates for new phenotype blocks."
                ]
            },
            {
                "version": "v2.6.4",
                "date": "2026-11-11",
                "title": "Unified Rider Type Target Envelope & Periodization Macrocycle",
                "items": [
                    "First-Class Rider Types: Pursuiter, Climber, Rouleur, Puncheur, Sprinter, and All-Rounder are now first-class goals across Settings and the Long-Term Program card.",
                    "Spiderweb Drives Long-Term Envelope: The 5-axis target envelope directly defines the athlete's target power profile and Target FTP absent a specific event.",
                    "Phenotype Adaptation Periodization: Without a scheduled race, the macrocycle follows a 4-phase adaptation progression culminating in Phase 4: Mastery & Benchmark Test rather than an artificial race taper.",
                    "Visible Target Envelope Chips: Added #programEnvelopeStrip displaying the 5-axis target wattages (5s, 1m, 5m, 20m, 60m) directly within the Long-Term Goal card."
                ]
            },
            {
                "version": "v2.6.3",
                "date": "2026-11-11",
                "title": "Coggan Elite Physiological Benchmarks & Ceiling Calibration",
                "items": [
                    "Scientific Elite Benchmarks: Calibrated duration benchmarks against Coggan Category 1 / Elite power-to-weight (W/kg) standards and athlete body weight (5s: 20.5, 1m: 9.6, 5m: 6.1, 20m: 5.0, 60m: 4.6 W/kg).",
                    "Dynamic Ceiling Protection: Guaranteed that benchmark ceilings dynamically scale to exceed athlete current bests and all-time PRs (max(coggan_elite, cur_watts * 1.15, all_time_pr * 1.10)).",
                    "Monotonic Duration Tiers: Tier 3 Benchmark Ceiling targets are mathematically guaranteed to sit above Tier 1 (+5%), Tier 2 (+10%), and current bests, preventing inverted targets.",
                    "High-Contrast Light Theme Accents: Updated Tier 3 duration planner cards to crisp #7C3AED accent pills and readable typography."
                ]
            },
            {
                "version": "v2.6.2",
                "date": "2026-11-11",
                "title": "Long-Term Fitness Goal & Periodization Color Palette Alignment",
                "items": [
                    "Card & Elevation Harmony: Aligned .program-card with Speed & Summit palette (#F4F7FA card background, #DCE4EE borders, soft elevation), eliminating dark navy backgrounds and contrast clashes.",
                    "Macrocycle Timeline: Modernized periodization track with #E2E8F0 rail and Speed & Summit gradient (#0052FF -> #00C896 -> #FF5E00).",
                    "Crisp Badges & Typography: Phase badges updated to cobalt blue (#0052FF on light blue pill) and active timeline column highlighting.",
                    "Target FTP Callout: Dedicated .program-stat-box-target styling with high-contrast Speed Orange (#FF5E00) metric value and subtle accent borders."
                ]
            },
            {
                "version": "v2.6.1",
                "date": "2026-11-11",
                "title": "Cross-Training Isolation & Cycling Power Telemetry Integrity",
                "items": [
                    "Cycling Power Isolation: Strictly quarantined cycling power duration models, peak power calculation, 5-axis radar spiderwebs, and PR breakthroughs from non-cycling activities (running, swimming, weight training, rowing, hiking).",
                    "PR Breakthroughs Integrity: PR breakthroughs in the breakthroughs feed now scan authentic cycling rides exclusively, preventing non-cycling workouts from claiming cycling power PR breakthroughs.",
                    "Cross-Training Fitness & Fatigue: Enhanced calculate_activity_strain to convert non-cycling cardiovascular training stress (Strava Suffer Score / Relative Effort, heart rate intensity, duration) into systemic aerobic strain (Low XSS and Total XSS) and acute fatigue without depleting cycling pedal W' balance.",
                    "Holistic Sports Science Debriefs: Debrief engine now natively identifies cross-training days, presenting conditioning summaries without comparing running or gym watts against cycling FTP."
                ]
            },
            {
                "version": "v2.6.0",
                "date": "2026-11-11",
                "title": "Power Spiderweb & Multi-Axis Coggan Phenotype Profiling Engine",
                "items": [
                    "Unified Multi-Axis Coggan Phenotype Profiling: Replaced the order-dependent if/elif waterfall with a scientific, multi-axis power profile classification model (classify_athlete_phenotype). Evaluates relative energy system strengths across all 5 durations (5s sprint, 1m glycolytic, 5m VO2 Max, 20m threshold, 60m stamina) to classify phenotypes (All-Rounder, Pursuiter, Puncheur, Rouleur, Climber, Sprinter) without cascade pre-emption.",
                    "Continuous Phenotype Readiness & Affinity Scoring: Computes smooth, weighted readiness percentages (0–100%) and multi-axis affinity scores, ending conflicting 100% qualifications across disparate archetypes.",
                    "Transformation Goal Progression & 0W Gap Elimination: Signature axes for target phenotypes now challenge athletes with a progressive +5% adaptation overload when baseline requirements are already met, ensuring transformation targets always provide positive, actionable wattage goals instead of instant 0W completion.",
                    "Physiological Duration Gating & Activity Peak Power Accuracy: Refined calculate_activity_peak_powers to enforce strict minimum moving times (e.g. 20m and 60m require genuine ride durations), honor power meter max_watts telemetry, extract lap/segment interval peaks, and calibrate anaerobic W' contribution to ride intensity.",
                    "Planner UI Status & Card Polish: Updated rider archetype cards to show '🎯 Current Classification (X% Match)' for the active phenotype and clear progressive readiness for transformation goals."
                ]
            },
            {
                "version": "v2.5.7",
                "date": "2026-11-11",
                "title": "Removed Static Live In-Ride Pacing Bottom Sheet",
                "items": [
                    "Directeur Sportif Live Pacing Removal: Removed the static simulated in-ride pacing bottom sheet ('DIRECTEUR SPORTIVE • LIVE PACING INSIGHT') from the workout interface since in-ride telemetry is not live during pre-ride workout planning.",
                    "Cleaned DOM & Styles: Removed the bottom sheet markup, event listeners, and unused CSS rules across mobile and desktop styles."
                ]
            },
            {
                "version": "v2.5.6",
                "date": "2026-11-11",
                "title": "Debrief Workout Timeline Accuracy & Past Session Attribution",
                "items": [
                    "Debrief Workout Timeline Accuracy: Corrected temporal attribution in the Sports-Science Assessment debrief so older workouts (e.g. from several days ago or last week) are never falsely described as 'yesterday' or linked as immediate day-after causes of today's Whoop recovery score.",
                    "Gemini Coach Prompt Engineering: Enforced strict timeline directives in call_gemini_coach_review, explicitly separating today's baseline recovery from past session dates (e.g., Wednesday, Nov 4 / 6 Days Ago) and forbidding 'yesterday' hallucination when reviewing older sessions.",
                    "Defense-in-Depth Sanitization: Implemented automated timeline post-processing to replace any hallucinated 'yesterday' phrases in coach debriefs with accurate date and relative day labels.",
                    "UI Debrief Headers & Subtitles: Enhanced debrief activity metadata and subtitles to format friendly date displays (e.g., 'Wednesday, Nov 4 (6 Days Ago)') for single and multi-session historical reviews."
                ]
            },
            {
                "version": "v2.5.5",
                "date": "2026-11-11",
                "title": "Renamed AI Race Briefing to Ride Briefing",
                "items": [
                    "Ride Briefing Terminology: Updated card title, collapse header, and directive banners across top telemetry cards, indoor structured stages, and outdoor route previews from 'AI Race Briefing' to 'Ride Briefing' for a more natural daily training experience."
                ]
            },
            {
                "version": "v2.5.4",
                "date": "2026-11-11",
                "title": "Card Header Layout & Text Bubble Collision Fixes",
                "items": [
                    "Telemetry Grid Header Layout & Wrapping: Fixed card-header flex wrapping and prevented title wrapping under icons by enforcing nowrap in card-header-left and setting a resilient minimum width on header titles. Sub-status badges and collapse controls now wrap cleanly without overlapping card titles.",
                    "AI Coach Narrative Overflow & Scrollbar: Added overflow-y: auto and box-sizing to #coachCardNarrative with a sleek thin scrollbar, ensuring long briefing texts (e.g., forecast confirmation explanations) never spill over or collide with footer jump links.",
                    "Ellipsis Protection & Title Tooltips: Added text-overflow: ellipsis and full title hover tooltips for formStatusBadge and coachCardFooterSubtext to safeguard against multi-line text running across adjacent controls."
                ]
            },
            {
                "version": "v2.5.3",
                "date": "2026-11-11",
                "title": "Default Opening Tab Set to Daily Training View",
                "items": [
                    "Default Daily View on Startup: Configured initMainViewSwitcher() so PowerSync always opens on the Daily Training ('daily') tab by default when launching or refreshing the app."
                ]
            },
            {
                "version": "v2.5.2",
                "date": "2026-11-11",
                "title": "Restored 'PowerSync' Brand Name on Speed & Summit UI",
                "items": [
                    "PowerSync Brand Restoration: Changed the application name back to PowerSync across the navigation bar, browser title, iOS PWA title, Coach Chat drawer, modals, footer, and launcher pages while preserving the Speed & Summit design system."
                ]
            },
            {
                "version": "v2.5.1",
                "date": "2026-11-10",
                "title": "iPhone & Mobile Viewport Formatting & Light-Theme Contrast Fixes",
                "items": [
                    "Mobile Media Query & Telemetry Grid Fix: Fixed a stray closing brace in @media (max-width: 768px) and ensured Whoop, Strava, and AI Race Briefing cards stack cleanly at 100% width on iPhone screens.",
                    "Sleek 2-Row iPhone Navbar & 3-Column Mode Tabs: Compacted mobile navbar actions onto Row 1 with the Daily/Analysis switcher on Row 2, and formatted 3-tab switchers (#debriefTabGroup, #planSourceTabs) into a balanced 3-column layout.",
                    "Live Workout Dynamic Coaching Bottom Sheet: Positioned the Directeur Sportive live pacing bottom sheet directly inside the Live Workout Interface with animated 4-bar wave indicators and mobile-friendly actions.",
                    "Mobile Coach Chat & 3-Tier Strain Contrast: Replaced dark-mode mobile overrides in the Coach Chat drawer, pull-to-reload pill, and 3-Tier Strain / W' Battery readouts with high-contrast Ice Frost (#F4F7FA), Electric Cobalt Blue (#0052FF), and Midnight Carbon (#111625) styles."
                ]
            },
            {
                "version": "v2.5.0",
                "date": "2026-11-10",
                "title": "VeloMetrics AI — 'Speed & Summit' Design System & UI Rebranding",
                "items": [
                    "Brand Identity Rebrand to VeloMetrics AI: Updated application branding, header logo, modals, and footer with the value proposition 'Data-driven training meets human passion. Your personalized AI coach for every pedal stroke.'",
                    "'Speed & Summit' High-Contrast Palette: Applied Pure White (#FFFFFF) primary background, Ice Frost (#F4F7FA) card containers, Electric Cobalt Blue (#0052FF) primary brand/navigation metrics, Sunset Orange (#FF5E00) high-energy CTAs and peak power alerts, Midnight Carbon (#111625) primary typography, Slate Gray (#64748B) labels, and Mint Teal (#00C896) recovery indicators.",
                    "Geometric Typography & Custom Iconography: Paired Outfit (Bold/Black weights) for headlines and big wattage metrics with Inter (Regular/Medium) for body copy, alongside custom rounded line icons, filled Sunset Orange lightning bolts, cadence dials, elevation profiles, and glowing AI wave pulses.",
                    "Directeur Sportif (DS) AI UI Elements: Introduced pulsing dual-tone gradient rings (#0052FF to #FF5E00) around AI insights, Ice Frost AI 'Race Briefing' cards with Sunset Orange FTP/Zone 4 highlights, smooth Blue-to-Orange workout power zone bars, and a sleek live coaching bottom sheet."
                ]
            },
            {
                "version": "v2.4.5",
                "date": "2026-11-10",
                "title": "Settings Authentication & Credential Hardening",
                "items": [
                    "Authenticated /api/settings Guard: Placed /api/settings and all coaching preference sub-routes behind mandatory session authentication (HTTP 401 Unauthorized for unauthenticated requests).",
                    "Zero-Credential Response Payload: Removed masked API key strings and raw OAuth client IDs from /api/settings and /api/auth/google/status responses, exposing only boolean status indicators.",
                    "Endpoint Security Hardening: Restricted /api/auth/debug-headers, /api/auth/lock-owner, /api/auth/disconnect, /api/chat/save-key, and /api/chat/test-connection to signed-in sessions."
                ]
            },
            {
                "version": "v2.4.4",
                "date": "2026-11-09",
                "title": "Header Branding Subtitle Update",
                "items": [
                    "Updated navbar branding subtitle from 'Adaptive Coach & Zwift Sync' to 'AI Cycling Coach'."
                ]
            },
            {
                "version": "v2.4.3",
                "date": "2026-11-01",
                "title": "Comprehensive Code Audit, Multi-User Isolation & UI Hardening",
                "items": [
                    "Coach Chat UnboundLocalError Remediation: Lifted uid and ftp definitions to top of apply_chat_action_endpoint, ensuring seamless execution across schedule_workout, schedule_upcoming_plan, clear_upcoming_plan, and apply_today_workout.",
                    "Strict Multi-User Isolation in Coach Tools: Removed default user fallbacks across Strava activity details, API proxies, and Whoop timeline tools, guaranteeing authenticated athletes never leak or view another user's biometric telemetry or ride data.",
                    "Gemini Parallel Tool Call Turn Bundling: Bundled all parallel tool function response parts into a single user turn, strictly satisfying Gemini API multi-turn alternation requirements and preventing HTTP 400 errors.",
                    "Comprehensive Null-Safety Hardening: Added fallback defaults for nullable moving_time_sec, distance_meters, suffer_score, and recovery_score fields across workouts, preferences, outdoor coach, and dashboard routers.",
                    "Canvas & Outdoor Map View Switcher Redraw: Bound drawWorkoutGraph, outdoorMap.invalidateSize, and spiderweb SVG rendering to requestAnimationFrame triggers during tab transitions, preventing canvas collapsing.",
                    "Touch Target & Modal Accessibility: Enlarged modal close buttons to 44x44px minimum touch targets and refined light-mode contrast across inputs, dropdowns, and form labels."
                ]
            },
            {
                "version": "v2.4.2",
                "date": "2026-11-01",
                "title": "Dual Dashboard View Switcher & Evening Workout Timezone Alignment",
                "items": [
                    "Segmented Dashboard View Switcher: High-contrast toggle at top of dashboard separating Daily Training & Execution (Whoop, Strava, Coach Directive, Workout Stage, 3-Day Forecast, Debrief, Recent Workouts) from Long-Term Performance & Strategy (Power Spiderweb, Macrocycle Program, Coggan Zones).",
                    "View State & Hash Persistence: Preserves active view in localStorage and URL hash (#daily vs #analysis) with automatic tab switching on cross-pane anchor clicks.",
                    "View-Scoped Master Collapse/Expand: Dynamically scopes the master expand/collapse button to control tiles only within the active view pane.",
                    "Authoritative Evening Workout Timezone Resolution: Prioritizes athlete's configured timezone over inaccurate Strava/Watopia UTC timestamps for virtual/indoor rides, preventing 9-10 PM workouts from rolling into the next day.",
                    "Daily Training Slate & Debrief Harmony: Ensures evening workouts appear with their true local calendar date, properly referenced in yesterday's debrief while keeping today's prescription fresh and unblocked."
                ]
            },
            {
                "version": "v2.4.1",
                "date": "2026-11-01",
                "title": "Category Target Changes Explorer & Spiderweb Training Goal Setting",
                "items": [
                    "Duration Category Target Explorer: Interactive target progression engine analyzing what wattage changes (+W, +%, +W/kg) are required across 5s, 1m, 5m, 20m, and 60m durations to achieve Progressive (+5%), Transformative (+10%), or Elite Benchmark Ceiling leaps.",
                    "Rider Type Transformation Analysis: Precise multi-axis gap analysis mapping exact power envelope requirements needed to transform into target phenotypes (Puncheur, Rouleur, Climber, Sprinter, Pursuiter, All-Rounder) with readiness completion percentages.",
                    "Active Spiderweb Training Goal Setting: Athletes can set active training goals from any duration milestone or rider archetype via UI or Coach Chat. Persisted per athlete in database.",
                    "3rd Radar Target Overlay Polygon: Visualizes active training goal directly on the spiderweb radar as a glowing emerald dashed polygon (#10b981) with diamond vertex targets and progress tracking.",
                    "AI Coach Adaptation & Tool Calling: AI coach incorporates active spiderweb goals into daily session prescriptions and sports-science debriefs, and exposes Gemini function calling tools (get_active_spiderweb_goal, set_spiderweb_goal) in Coach Chat."
                ]
            },
            {
                "version": "v2.4.0",
                "date": "2026-11-01",
                "title": "Interactive Power Spiderweb Radar & Progress Over Time (Strava & Xert Signature Model)",
                "items": [
                    "5-Axis Physiological Power Spiderweb: Implemented interactive radar spiderweb comparing athlete power outputs across 5 core energy system durations: 5s Sprint (Neuromuscular), 1m Anaerobic (Glycolytic), 5m VO2 Max (Aerobic Ceiling), 20m Threshold (Lactate Equilibrium), and 60m Stamina (Aerobic Endurance).",
                    "Dual-Period Overlay Polygons: Visualizes current period (glowing cyan polygon) overlaid directly against baseline comparative periods (translucent dashed violet polygon) with dynamic percentage scaling against benchmark physiology ceilings.",
                    "Multi-Window Timeframe Analysis: Interactive timeframe tabs supporting 30D vs Prior 30D, 60D vs Prior 60D, 90D vs Season, and All-Time PR envelopes.",
                    "Rider Phenotype Classification: Analyzes envelope distribution to categorize athlete phenotype (Sprinter, Puncheur, Pursuiter, Rouleur, Climber, All-Rounder) highlighting primary strengths and targeted physiological growth opportunities.",
                    "Duration Metrics Grid & Progression Timeline: Displays live power deltas (+W, +%, W/kg) for each duration alongside chronological monthly peak power progressions and historical power PR breakthroughs feed."
                ]
            },
            {
                "version": "v2.3.3",
                "date": "2026-10-30",
                "title": "Prescribed Schedule Target Fidelity in Coach Analysis & Live Strava List Auto-Sync",
                "items": [
                    "Updated Schedule Target Fidelity: Enhanced review coach with resolve_day_prescribed_target() to evaluate completed workouts against the specific prescribed session (e.g. Zone 2 Aerobic Base, Active Recovery Flush, or scheduled intervals) rather than defaulting to Sweet Spot whenever Whoop recovery is high.",
                    "Execution Bullseye for Lower-Effort Adherence: Athletes adhering precisely to lower-effort rides or endurance targets receive 'Target Mastered' / 'Execution Bullseye' verdicts without false 'Conservative Pacing' warnings.",
                    "Live Strava Feed Auto-Sync: Added automatic background syncing for Strava on 60s cadence and on tab focus, auto-populating the Recent Workouts table at the bottom of the dashboard without manual button clicks.",
                    "Expanded Recent Workouts Feed: Increased recent Strava activity history from 5 to 15 items in the dashboard response."
                ]
            },
            {
                "version": "v2.3.2",
                "date": "2026-10-30",
                "title": "Multi-Day Weekend Forecast Sync, Instant UI Refresh & Training Slate Safeguard",
                "items": [
                    "Multi-Day Weekend Directives: Coach Chat and forecast service simultaneously extract multi-clause weekend plans (e.g. '50 miles tomorrow and resting sunday'), correctly splitting athlete intent from complaint clauses and staging distinct workouts for both days.",
                    "3-Day Forecast UI Reactive Refresh: Instantly updates the 3-day forecast in the DOM as soon as plans are discussed or confirmed, prioritizing '💬 Coach Scheduled' badges over generic athlete notes.",
                    "Slate Protection Against Taper Hijacking: Casual weekend rides no longer truncate or overwrite today's Friday prescribed session into a 30-minute pre-event neuromuscular primer.",
                    "Universal Strain Corroboration: Unified daytime cardiovascular strain checking across all workout endpoints to guarantee fresh 0.0 strain morning baselines receive their prescribed workouts without false rest day locks."
                ]
            },
            {
                "version": "v2.3.1",
                "date": "2026-10-29",
                "title": "Coach Chat 3-Day Forecast Dynamic Adjustment & Evening Workout Timezone Resolution",
                "items": [
                    "Dynamic 3-Day Forecast Chat Adjustment: Discussing upcoming rides or schedule changes in Coach Chat (e.g. 50-mile Saturday group ride, tomorrow threshold over-unders, or Friday rest day) automatically adapts the 3-day forward forecast outlook cards and interval breakdowns with '💬 Coach Scheduled' badges and fatigue decay modeling.",
                    "Upcoming Plan Persistence: Staged and confirmed Coach Chat plans are permanently stored in coach_upcoming_plans and seamlessly override future forecast day archetypes while preserving athlete weekly preferences.",
                    "Strava True start_date_local Prioritization: Enhanced resolve_strava_local_start to prioritize Strava's true start_date_local and utc_offset over generic UTC server conversions, ensuring evening rides (9-10 PM) stay permanently anchored to the evening date they occurred.",
                    "Morning Training Slate Physiological Guardrail: Prevented workouts from falsely blocking morning training when Whoop daytime strain is 0.0 with green recovery, ensuring 95% recovery slates receive their proper prescribed session.",
                    "Auto-Timezone Calibration: Automatically extracts athlete timezone from synced Strava activities if unconfigured."
                ]
            },
            {
                "version": "v2.3.0",
                "date": "2026-10-29",
                "title": "Google Gemini Function Calling & Live Strava/Whoop Tool Engine",
                "items": [
                    "Gemini Tool Calling Loop: Integrated native function declarations with Google Gemini (gemini-3-flash-preview / gemini-3.8-flash) enabling the AI Coach to dynamically execute tools to query real Strava telemetry on demand.",
                    "Granular Strava Lap & Split Telemetry: Added get_strava_activity_details tool to retrieve detailed lap breakdowns, work vs rest intervals, cadence, and 3-tier XSS strain for any ride ('latest', 'yesterday', or specific ID).",
                    "Power Curve & Aerobic Decoupling: Added get_strava_activity_streams_and_power_curve tool calculating peak power sliding windows (5s, 1m, 5m, 20m) and heart rate cardiac drift percentage.",
                    "Activity Search & Whoop Correlation: Added search_strava_activities and get_whoop_biometrics_timeline tools enabling historical workout comparison and physiological recovery correlation.",
                    "Interactive Chat Tool Badges: Visualized tool execution chips in the Coach Chat modal showing the athlete exactly what telemetry the coach analyzed."
                ]
            },
            {
                "version": "v2.2.10",
                "date": "2026-10-28",
                "title": "Evening Workout Timezone Migration & Training Slate Unification",
                "items": [
                    "Zero-Dependency Database Migration: Decoupled timestamp migration from the Strava service to ensure all legacy UTC-stored Strava rides in SQLite are reliably migrated to the athlete's local ISO time on startup without circular import blocks.",
                    "Strava Resync Local Start Preservation: Updated conflict resolution during Strava re-syncs to update start_date with local timestamps, ensuring Zwift evening sessions stay properly anchored to the night they occurred.",
                    "Robust VirtualRide Timezone Handling: Enhanced resolve_strava_local_start to accurately transform UTC timestamps for virtual indoor rides (which lack physical GPS coordinates) directly into the athlete's local time zone (America/New_York).",
                    "Clean Morning Training Slate: Guaranteed that yesterday evening rides do not populate today's completed workouts, unlocking fresh tailored workouts based on 95% Whoop recovery."
                ]
            },
            {
                "version": "v2.2.9",
                "date": "2026-10-28",
                "title": "Evening Workout Timezone Alignment & Clean Daily Slate",
                "items": [
                    "Local Start Time Resolution: Strava activities recorded in evening hours (e.g. 9-10 PM) are accurately mapped to the athlete's local calendar date rather than rolling over into the next day via UTC timestamps.",
                    "Clean Morning Training Slate: Resolved issue where yesterday evening's ride caused the AI Coach to mistakenly assume today's workout was already completed, wrongly prescribing 'Daily Target Achieved — Rest & Recovery'.",
                    "Eliminated Rolling Window Heuristics: Removed legacy 20-hour window logic in workout generator that conflated prior night rides with today's training session, aligning workout prescription directly with the athlete's local calendar day and fresh Whoop recovery.",
                    "Automated Historical Strava Migration: Added automatic database migration converting existing UTC-stored Strava timestamps to athlete local time on startup."
                ]
            },
            {
                "version": "v2.2.8",
                "date": "2026-10-25",
                "title": "Automatic Whoop Biometric Sync & Session Persistence",
                "items": [
                    "Whoop Auto-Sync on Dashboard Load: Automatically checks and fetches the athlete's latest Whoop metrics in the background upon opening the app and at 15-minute intervals.",
                    "Persistent Biometric Storage: Synced Whoop biometrics (Recovery %, Sleep %, HRV, RHR, Strain) are permanently stored in SQLite and retained across browser exits, tab closes, and mobile PWA sessions until overwritten by the next sync.",
                    "Accurate Physiological Date Resolution: Whoop recovery records are correctly aligned to the athlete's wake-up calendar day in their local timezone, eliminating false 'Yesterday' labels and unnecessary re-sync prompts.",
                    "Zero-Data-Loss Session Bridge: Personal single-owner instances automatically establish persistent sessions and provide seamless credential/biometric fallbacks so unauthenticated visits never revert to empty mock data."
                ]
            },
            {
                "version": "v2.2.7",
                "date": "2026-10-23",
                "title": "Multi-Workout Collective Daily Assessment & Coggan Power Integration",
                "items": [
                    "Collective Multi-Workout Debrief: AI Coach now aggregates all sessions completed on a single day (e.g. main ride + cooldown spin) collectively instead of assessing only the most recent spin.",
                    "Coggan 4th-Power NP Aggregation: Combined daily normalized power is calculated via 4th-power weighting to preserve primary workout intensity rather than dragging averages down to cooldown levels.",
                    "Primary Effort Target Fidelity: Pacing compliance scores evaluate the primary workout's target zone alignment, crediting the athlete for hitting targets while acknowledging cooldowns as active recovery / lactate clearing.",
                    "Session Breakdown Badges: Daily Debrief header surfaces individual session pills detailing duration, power, and TSS for every ride completed."
                ]
            },
            {
                "version": "v2.2.6",
                "date": "2026-10-21",
                "title": "Forecasted Workout Preview & Interactive Interval Breakdown",
                "items": [
                    "Clickable 3-Day Forecast Cards: Athletes can now click on any day card in the 3-day forward training forecast to launch an interactive, high-fidelity Workout Preview Modal.",
                    "Full-Color Canvas Profile & Wattage Telemetry: Dynamically visualizes the forecasted session's interval sequence, progressive ramp warmup, work intervals, recovery spin valleys, and cooldown, scaled to athlete FTP with 100% FTP threshold reference line.",
                    "Structured Step-by-Step Interval Breakdown: Detailed list displaying every interval repetition, target power (% FTP & exact Watts), target cadence (RPM), and duration.",
                    "1-Click Target Day Zwift Sync & Coach Chat: Direct 'Push to Zwift for This Day' button enables staging future rides directly to Apple TV / Zwift, plus 1-click 'Edit in Coach Chat' alignment."
                ]
            },
            {
                "version": "v2.2.5",
                "date": "2026-10-21",
                "title": "Mobile Settings Form Layout & Date Input Alignment",
                "items": [
                    "Resolved Settings Input Overflow & Misalignment: Fixed an issue where the Target Event Date input and adjacent form fields blew out past the right boundary of the cyan card container onto the modal backdrop on mobile screens.",
                    "Mobile-Responsive Modal Form Grid: Implemented dedicated .settings-form-grid with full-width stacking on mobile screens (<= 768px) and min-width: 0 protection on grid cells to eliminate horizontal clipping.",
                    "Native iOS Date Input Styling: Applied appearance: none, color-scheme: dark, and left-aligned date formatting (::-webkit-date-and-time-value) for seamless native rendering on iOS Safari and PWA."
                ]
            },
            {
                "version": "v2.2.4",
                "date": "2026-10-21",
                "title": "Zwift ERG Target Wattage Precision Calibration",
                "items": [
                    "Eliminated 1-2 Watt Truncation Drop: Fixed an issue where Zwift's C++ ERG game engine integer-truncated floating-point power ratios from .zwo files, causing targets in Zwift to appear 1-2W lower than in PowerSync.",
                    "Exact-Watt Centering Calibration: Calibrated .zwo power ratio export with high-precision centering ((target_watts + 0.15) / ftp) to guarantee 100% exact integer watt matching across all athlete FTPs.",
                    "User-Scoped Sync Lookups: Scoped Intervals.icu credentials and athlete FTP directly to user session in push endpoint."
                ]
            },
            {
                "version": "v2.2.3",
                "date": "2026-10-21",
                "title": "Dedicated Route Uploader & Conversational Coach Chat Alignment",
                "items": [
                    "Removed Legacy Adapt/Plan Ride Text Box: Eliminated the confusing text input and button that previously reran keyword-matching heuristics instead of targeted interval edits.",
                    "Direct GPX Route Uploader: Converted the workout controls into a streamlined 1-click GPX route uploader (🗺️ Upload Route (.gpx)) that immediately loads route elevation, distance, and pacing targets.",
                    "Conversational Coach Chat Alignment: Unified all custom interval tweaks and workout modifications into the Gemini AI Coach Chat with direct 1-click workout application."
                ]
            },
            {
                "version": "v2.2.2",
                "date": "2026-10-21",
                "title": "Automated Morning Whoop Sync & Continuous Biometric Heartbeat",
                "items": [
                    "Automated Morning Whoop Refresh: Morning recovery, sleep performance, and day strain auto-refresh seamlessly upon opening the app or pulling to reload.",
                    "15-Minute Recency Sync: Added timestamp staleness tracking to continuously poll live Whoop metrics without requiring manual button taps.",
                    "Unfinalized Recovery Auto-Fetch: If today's recovery was recorded prior to morning wake-up scoring, PowerSync automatically fetches final scored recovery.",
                    "Multi-User Token Resolution: Scoped all Whoop credential lookups directly to the active athlete session."
                ]
            },
            {
                "version": "v2.2.1",
                "date": "2026-10-20",
                "title": "Athlete Timezone Continuity & Evening UTC Offset Normalization",
                "items": [
                    "Athlete Timezone Continuity: Fixed premature calendar rollover on UTC cloud servers (00:00+ UTC / 8:00 PM+ EDT) so evening workouts are correctly evaluated as Today rather than Yesterday.",
                    "3-Day Forward Outlook Alignment: Synced forecast generator to local athlete time so Tomorrow consistently points to the immediate next calendar day (Day +1).",
                    "Client Timezone Auto-Discovery: Intercepts browser IANA timezone (X-Timezone header) and binds request context to athlete's local clock."
                ]
            },
            {
                "version": "v2.2.0",
                "date": "2026-10-20",
                "title": "3-Day Forecast Integration, Anti-Repetition Engine & Real-Time Sync Resilience",
                "items": [
                    "3-Day Forecast & Daily Workout Integration: Forward 3-day forecast plans are persisted in database storage. When morning recovery matches projected assumptions, the daily workout selector confirms and prescribes the exact promised session (⭐ Coach's Choice • Forecast Confirmed). If recovery drops into the red, the coach adaptively explains the physiological pivot.",
                    "Dynamic Workout Catalog & Anti-Repetition Engine: Replaced static sweet spot over-unders with an extensive catalog of diverse archetypes across Sweet Spot, Threshold, VO2 Max, Tempo, and Endurance Base (Sustained Blocks, Criss-Cross Surges, Pyramid Power Density, Microbursts, Over-Unders). Anti-repetition history tracking prevents identical workouts on consecutive sessions (e.g. Wednesday vs. Friday).",
                    "Auto-Syncing Strava & Completed Workout Protection: Added automatic live syncing for Strava activities on dashboard and workout load. Completed daily rides now transition Today's Training into 'Daily Target Achieved — Rest & Recovery' and prevent scheduled workouts from overwriting completed sessions.",
                    "3-Tier Physiological Strain Engine (XSS & W'bal): Integrated Morton/Skiba Critical Power and W' anaerobic battery depletion modeling, partitioning mechanical and autonomic stress into Low (Aerobic), High (Glycolytic), and Peak (Sprint) strain tiers.",
                    "Mobile Layout & iPhone PWA Polish: Redesigned the 3-Tier Strain card header to eliminate multi-line text squishing on mobile screens, cleaned up battery meter typography, and added bottom safe-area scroll clearance to prevent floating coach action buttons from obstructing debrief content.",
                    "True Power-Based TSS & HR Telemetry: Fixed cardiovascular load calculation to derive true power-based Training Stress Score (TSS = (sec * NP * IF) / (FTP * 3600) * 100) and populate actual average/max heart rate from Strava streams."
                ]
            },
            {
                "version": "v2.1.0",
                "date": "2026-10-16",
                "title": "Multi-User Security Isolation, Unified Typography & Google OAuth",
                "items": [
                    "Full Multi-User Database Isolation: Scoped all settings, biometric histories, Strava activities, training plans, and forecast caches by user session ID with automatic data migration and dev-account switching.",
                    "5-Level Typography & Card Accents: Coherent typographic hierarchy and gradient accent bars across all tiles.",
                    "Natural Language Workout Customization: Direct chat instructions dynamically adapt workouts, recalculate TSS/XSS, and generate exportable .zwo / Intervals.icu workouts."
                ]
            },
            {
                "version": "v2.0.0",
                "date": "2026-10-15",
                "title": "Cloud 24/7 Architecture, 1-Click Integrations & Permanent Dark Mode",
                "items": [
                    "24/7 Cloud Deployment on Railway: Docker containerized backend accessible 24/7 at powersync.up.railway.app with automated health checks",
                    "Persistent Volume Storage: SQLite fitness database backed by persistent Railway volume (/app/data/fitness.db), preserving biometric trends, Strava activities, and tokens across redeployments",
                    "Streamlined 1-Click Connect Cards: Replaced developer credential input fields with clean 1-click Connect & Disconnect cards for Strava and Whoop",
                    "Secure Cloud Environment Secrets: Gemini API key, Strava/Whoop client credentials, and biometrics seamlessly loaded from Railway environment variables with alias normalization",
                    "Permanent High-Contrast Dark Theme: Locked-in high-contrast carbon aesthetic optimized for indoor pain caves, OLED displays, and low-light training rooms",
                    "Persistent Weekly Schedule Engine: Custom day-by-day duration rules, progressive wattage ramp warmup/cooldown invariants, and Saturday dedicated rest directives",
                    "Dynamic OAuth Domain Resolution: Intelligent multi-environment redirect host resolution matching active browser domains"
                ]
            },
            {
                "version": "v1.5.1",
                "date": "2026-10-12",
                "title": "Interactive Clickable Profile Graph & Section Power Inspector",
                "items": [
                    "Clickable Interval Profile: Click any section, ramp, or steady bar on the workout canvas to inspect its exact power targets (Watts & % FTP), duration, timeline, and zone",
                    "Spotlight Highlighting: Selected section is emphasized with a glowing border and top target indicator badge, subtly dimming other segments",
                    "Section Power Inspector Card: Detailed telemetry card showing Target Power (scaled to athlete FTP), Duration & Elapsed Timing, Target Cadence (RPM), and Zone metadata",
                    "Keyboard & Step Navigation: Step through sections using ◀ Prev / Next ▶ buttons or Left/Right arrow keys",
                    "Collapsible Section Breakdown Table: View and click through all interval blocks in a structured, sortable overview table"
                ]
            },
            {
                "version": "v1.5.0",
                "date": "2026-10-12",
                "title": "AI Coach Daily Debrief, 3-Day Outlook & GPS Course Maps",
                "items": [
                    "AI Coach Daily Debrief: Evaluates completed workouts against daily Whoop recovery prescriptions and macrocycle targets with Execution Compliance Scoring (0-100%)",
                    "3-Day Forward Outlook: Sports-science projection of recovery zones, workout durations, target TSS, and physiological focuses modeled on acute fatigue decay (tau ~ 3.0 days)",
                    "Tonight's Recovery Directive: Tailored sleep targets (factoring sleep debt), glycogen replenishment guidelines, and hydration protocols for autonomic restoration",
                    "Interactive GPS Route Map: Embedded high-contrast dark route map with Leaflet tiles, glowing course polyline, and start/finish flags for outdoor rides",
                    "Instant Alternative Route Switching: Zero-latency instantaneous switching between alternative outdoor routes with live course map rendering"
                ]
            },
            {
                "version": "v1.4.0",
                "date": "2026-10-12",
                "title": "Outdoor Ride Recommendations & Dual-Load Trailing Strain",
                "items": [
                    "Outdoor Ride Recommender: Analyzes your Strava outdoor ride history and suggests prior routes matching your current Whoop recovery and target time",
                    "On-the-Bike Execution Plan: Power ceiling on climbs (% FTP), cadence focus, and terrain management tailored to your daily readiness",
                    "Dual-Load Modeling: Factors trailing 7-day Whoop strain average and peak strain days (>=14.0) alongside Strava cycling volume",
                    "Mode Switcher: Seamlessly toggle between Indoor Structured Workouts (Zwift/Apple TV) and Outdoor Route Matches",
                    "Direct Strava Link: 1-click route launcher to inspect GPS tracks, elevation profiles, and segments on Strava"
                ]
            },
            {
                "version": "v1.3.1",
                "date": "2026-10-11",
                "title": "Whoop 3-Rings Biometric Display",
                "items": [
                    "All 3 Whoop Rings: Real-time Recovery, Day Strain (0-21.0), and Sleep Performance (%) rings",
                    "Dynamic Zone Reactive Styling: Green, Yellow, and Red zones with signature Whoop cyan and purple accents",
                    "Secondary Biometrics: Real-time HRV rMSSD, Resting Heart Rate, and sleep duration integration"
                ]
            },
            {
                "version": "v1.3.0",
                "date": "2026-10-11",
                "title": "Alternative Workouts & Long-Term Fitness Goals",
                "items": [
                    "Alternative Workouts Generator: Generates 3 daily options (Coach's Choice, Low-Strain Base, 35m Express)",
                    "Interactive Workout Switcher: 1-click option switching updating intervals, profile chart, and Zwift export",
                    "Long-Term Periodization Program: Xert alternative tracking Base/Build/Peak/Taper phases and countdown",
                    "Weekly TSS Compliance & Target FTP: Tracks progress against Strava actual training load and target watts",
                    "Custom Goal Configuration: Set target dates, FTP goals, and weekly TSS in Settings modal"
                ]
            },
            {
                "version": "v1.2.4",
                "date": "2026-10-11",
                "title": "Whoop v2 Sync & Real Biometric Pipeline",
                "items": [
                    "Upgraded Whoop to active v2 endpoints (/v2/recovery, /v2/activity/sleep, /v2/cycle)",
                    "Added high-entropy CSRF state protection for Whoop OAuth",
                    "Added dedicated 'Sync Whoop' manual trigger to dashboard",
                    "Live recovery (50% Yellow), sleep (83%), and strain (15.0) integration"
                ]
            },
            {
                "version": "v1.2.0",
                "date": "2026-10-11",
                "title": "Brand Identity & Strava Integration",
                "items": [
                    "Added custom PowerSync biometric lightning app icon and favicon",
                    "Strava OAuth handshake and activity history synchronization",
                    "Enabled outbound socket support for real-time cloud data polling"
                ]
            },
            {
                "version": "v1.1.0",
                "date": "2026-10-11",
                "title": "Apple TV Zwift Engine",
                "items": [
                    "Engineered 1-click cloud sync to Zwift via free Intervals.icu bridge",
                    "Native .zwo XML file generator with power interval steps",
                    "Real-time interactive Canvas interval profile graph with power zone colors"
                ]
            },
            {
                "version": "v1.0.0",
                "date": "2026-10-11",
                "title": "Initial Architecture",
                "items": [
                    "Anti-Xert high-signal, low-clutter responsive dashboard",
                    "Adaptive Coggan sports-science engine & Gemini AI prompt generator",
                    "SQLite local data layer"
                ]
            }
        ]
    }
