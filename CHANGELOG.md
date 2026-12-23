# PowerSync Version History & Changelog

All notable changes to the PowerSync Adaptive Cycling Coach & Zwift Sync platform are documented in this file.
From version 2.2.0 forward, this changelog and the in-app version endpoint (`/api/version`) are automatically updated with every meaningful release.

## [3.3.7] - 2026-12-23
### Added
- **Unified Sync Pill & Today at a Glance Quick-Action Strip**:
  - Added header `#btnQuickSyncAll` pill and Connections dropdown `#btnDropdownSyncAll` with live relative freshness tracking (`Synced now`, `Whoop 4m ago`) wired to [`runUnifiedSyncAll()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) in [`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html) and [`ui-cohesion.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/modules/ui-cohesion.js).
  - Added compact [`#todayGlanceStrip`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html) above Daily Training telemetry displaying Whoop recovery status, active prescribed session, duration selector, indoor/outdoor toggle, 1-click Zwift push, and quick Coach trigger.
  - Added contextual **Ask Coach** triggers on the Ride Briefing card (`#btnBriefingAskCoach`), Power Spiderweb header (`#btnSpiderwebAskCoach`), Spiderweb Axis modal (`#btnSpiderwebAxisAskCoach`), and Ride Inspector modal (`#btnRideInspectorAskCoach`).
- **Zero-Build Native ES Modules**:
  - Extracted shared frontend utilities into 5 native ES modules under `app/static/js/modules/`: [`core.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/modules/core.js), [`modal-toast.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/modules/modal-toast.js), [`tab-state.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/modules/tab-state.js), [`ui-cohesion.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/modules/ui-cohesion.js), and [`bootstrap.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/modules/bootstrap.js), loaded ahead of `app.js?v=196` and `style.css?v=86`.

### Changed
- **Production Auth UI, Dynamic Coach Prompts & URL Hash Persistence**:
  - Exposed `is_production` and `email_login_enabled` on `GET /api/auth/me` and `GET /api/auth/owner-status` in [`auth.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/auth.py) and hid disabled email/sandbox login forms on production hosts via [`applyProductionAuthSurface()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/modules/ui-cohesion.js), elevating Google Sign-In as the primary CTA.
  - Replaced hardcoded Directeur Sportive quick prompts (including `"toward my 360 goal"`) with live telemetry-aware pills via [`renderDynamicCoachQuickPrompts()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/modules/ui-cohesion.js).
  - Updated [`switchMainDashboardView()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) and [`initMainViewSwitcher()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) to preserve active tabs across reloads via URL hash / `localStorage`, support browser Back/Forward (`pushState`/`popstate`) and arrow-key tab navigation with a WCAG shape underline indicator, and hydrate non-daily tabs immediately on boot.
- **Cross-Tab Cache Invalidation & Unified Dialog/Toast Controller**:
  - Added [`createTabStateManager()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/modules/tab-state.js) and `invalidateCrossTabCaches()` across Settings save, FTP test recording, Coach Chat actions/tools, Spiderweb goal changes, block resets, and Unified Sync (clearing Ride History IndexedDB cache when invalidated).
  - Consolidated all 10 native `<dialog>` modals onto `openModalDialog()` / `closeModalDialog()` with smooth progressive `@starting-style` transitions, removed duplicate manual `Escape` listeners, and fixed timer/type handling in `showToast()` (`"error"` / `"success"` / `"info"`).

## [3.3.6] - 2026-12-22
### Changed
- **Production Single-Owner Auth Lockdown**:
  - Disabled `POST /api/auth/email-login` and `POST /api/auth/dev-login` completely in production (`HTTP 403`) in [`auth.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/auth.py#L325-L337) while keeping local dev login available on `localhost`.
  - Restricted production Google OAuth sign-in in [`google_callback()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/auth.py#L203-L226) to the claimed/configured primary owner email so external Google accounts cannot create profiles or consume Gemini API quota.

### Fixed
- **Complete Guest Write Protection**:
  - Added `HTTP 401` `usr_guest` guards on `POST /api/power/spiderweb/goal`, `DELETE /api/power/spiderweb/goal`, and `POST /api/power/program/reset-block` in [`power.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/power.py#L85-L135), as well as `POST /api/workouts/select`, `POST /api/workouts/replace-custom`, `POST /api/workouts/push-intervals-icu`, and `POST /api/workouts/select-outdoor` in [`workouts.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/workouts.py).

## [3.3.5] - 2026-12-22
### Changed
- **CORS, Middleware Threadpool & Host Validation Hardening**:
  - Replaced wildcard `allow_origins=["*"]` with an explicit `_build_cors_origins()` allowlist in [`app/main.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/main.py) (supporting `CORS_ORIGINS`, `APP_BASE_URL`, `RAILWAY_PUBLIC_DOMAIN`, `RENDER_EXTERNAL_HOSTNAME`, and localhost dev origins).
  - Offloaded synchronous SQLite session lookups (`get_user_by_session`, `get_guest_user`) in [`user_session_middleware()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/main.py) via `run_in_threadpool` and removed the redundant module-level `init_db()` call.
  - Hardened [`get_app_base_url()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/auth.py) to validate `Host` / `X-Forwarded-Host` headers against a strict hostname regex and prefer configured canonical origins in production.
  - Optimized [`migrate_strava_activities_to_local_time()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/database.py) to scan only unmigrated UTC-offset rows (`WHERE start_date LIKE '%Z' OR start_date LIKE '%+%'`).

### Fixed
- **Guest Auth Guards, Input Bounds, Payload Limits & XXE Protection**:
  - Blocked unauthenticated `usr_guest` access (`HTTP 401`) on AI chat (`/api/chat`, `/api/chat/stream`, `/api/chat/history`, `/api/chat/memory`, `/api/chat/apply-action`), target plan mutations (`/api/plans*`), and archive AI generation (`/api/workouts/archive/generate-ai`, `/api/workouts/archive/generate-notes`).
  - Added Pydantic physiological bounds on [`SettingsUpdate`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/settings.py) (`athlete_ftp` 50–700, `athlete_max_hr` 100–240, `athlete_w_prime_kj` 5–60, `athlete_peak_power_watts` 150–3000) and defensive `ZeroDivisionError` clamping in [`fueling_service.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/fueling_service.py) and [`strain_model_service.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/strain_model_service.py).
  - Added a 5 MB file limit and `<!DOCTYPE`/`<!ENTITY` XML declaration rejection in [`parse_gpx_content()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/plan_service.py), and a 10 MB `Content-Length` cap (`HTTP 413`) on [`POST /api/apple-health/ingest`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/apple_health.py).
- **Personalization, Background Context & Frontend Error Recovery**:
  - Replaced hardcoded `athlete_weight_kg=70.0` with [`get_athlete_weight_kg()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/database.py) across [`workouts.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/workouts.py) and [`chat.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/chat.py).
  - Bound athlete timezone context (`set_current_timezone_context`) inside SSE chat streaming ([`chat.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/chat.py)) and Strava background backfill threads, added per-user concurrency locks to prevent duplicate Strava activity/stream backfills in [`strava_service.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/strava_service.py), and wired `POST /api/auth/sync/strava?full=true` in [`auth.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/auth.py).
  - Hardened `res.ok` checks, safe JSON parsing, and button-state recovery on Spiderweb stream sync, Archive Strava sync, Target Plan submit, Archive Save, and Zwift push in [`app.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) (`?v=195`).

## [3.3.4] - 2026-12-22
### Fixed
- **Authentication, OAuth CSRF & Multi-User Isolation Hardening**:
  - Removed the unauthenticated `X-User-Id` / `X-Athlete-Id` header impersonation bypass in [`user_session_middleware()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/main.py#L65-L110).
  - Hardened [`email_login()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/auth.py#L290-L355) so production requests cannot claim `usr_default` anonymously or bypass Google Sign-In on Google-linked / owner-locked accounts.
  - Enforced 15-minute TTL OAuth CSRF `state` verification via [`consume_oauth_state_record()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/database.py#L1595-L1617) across Google, Strava, and Whoop callbacks, blocked unauthenticated guests from linking Strava/Whoop OAuth tokens, and moved redirect `session_token` handoff into URL hash fragments (`#session_token=`) scrubbed immediately on boot.
  - Eliminated Whoop OAuth token and biometric mirroring from `usr_default` into `usr_guest` across [`whoop_service.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/whoop_service.py), blocked guest `gemini_api_key` inheritance in [`get_setting()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/database.py#L823-L828), and removed guest-to-default timezone overwrites in [`strava_service.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/strava_service.py#L100-L106).
- **Critical Runtime Crashes & Zwift Data-Loss Fixes**:
  - Fixed HTTP 500 `TypeError` on `GET /api/power/spiderweb/streams/status` and `POST /api/power/spiderweb/streams/sync` in [`power.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/power.py#L34-L62).
  - Removed the destructive next-day workout deletion block in [`push_to_intervals_icu()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/zwift_service.py#L375-L483) so pushing today's session never deletes tomorrow's scheduled Zwift workout.
  - Guarded all 6 workout, fueling, outdoor, and chat action queries in [`workouts.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/workouts.py) and [`chat.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/chat.py) against `NULL` `recovery_score` / `hrv_rmssd` on pending Whoop rows.
  - Defaulted [`login_wyze()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/wyze_service.py#L106-L128) credential arguments to stored per-user settings so saving Wyze credentials in Settings auto-connects cleanly.
- **SQLite Concurrency, Evening Local Dates & DOM XSS Protection**:
  - Enabled `PRAGMA journal_mode = WAL` and `PRAGMA synchronous = NORMAL` in [`get_db_connection()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/database.py#L230-L245), added composite indexes on `strava_activities`, `workouts`, and `target_plans`, swept expired sessions/OAuth states, and excluded `.env*` / SQLite WAL files from [`.dockerignore`](file:///home/antigravity/adambperry-lgtm/PowerSync/.dockerignore) and [`.gitignore`](file:///home/antigravity/adambperry-lgtm/PowerSync/.gitignore).
  - Added [`getLocalDateIso()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js#L4-L7) and [`escapeHtml()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js#L9-L17) in [`app.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) (`?v=194`) to fix evening UTC date rollovers across Coach Chat, Target Plans, and Workout Library, escape external Strava/chat `innerHTML` sinks, and render user avatars safely via DOM APIs.

## [3.3.3] - 2026-12-22
### Fixed
- **Ride Briefing Prefix Deduplication, Rest-Override Isolation & Coggan Target Pill Precision**:
  - Added [`_clean_forecast_body_rationale()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/ai_coach.py#L49-L72), [`_lookup_catalog_rationale_and_focus()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/ai_coach.py#L97-L125), and [`sanitize_workout_briefing_consistency()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/ai_coach.py#L244-L303) in [`ai_coach.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/ai_coach.py) so confirmed forecasts never repeat `"Expected Recovery: ~78%..."` or nest `"Forecast Confirmed: ..."` across reloads/duration adjustments, recover the exact catalog archetype sports-science rationale when sanitizing stale rest-day text, and self-heal both `coach_forecast_plan` and scheduled workouts (`workouts` table).
  - Updated [`generate_workout()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/workouts.py#L510-L560) in [`workouts.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/workouts.py) and [`build_adaptive_workout_local()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/ai_coach.py#L1037-L1043) so clicking a ride duration on a forecasted rest day preserves `"📅 Original Forecast (Rest)"` as an alternative option instead of overwriting `coach_forecast_plan` as `"Forecast Confirmed"`.
  - Refined `#briefingTargetPill` in [`renderWorkout()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js#L2607-L2674) (`app.js?v=193`) to evaluate work intervals separately from warmup/cooldown ramps and avoid false-positive `"flush"`/`"recovery"` substring matches on `"Zone 2 Cadence Flushes"`, `"Microburst & Cadence Flush"`, and `"Zone 2 Steady Aerobic Maintenance"`.

## [3.3.2] - 2026-12-22
### Fixed
- **Ride Briefing Text & Target Pill Consistency**:
  - Fixed [`generate_workout()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/workouts.py#L519-L548) in [`workouts.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/workouts.py) updating `title`, `duration_min`, and `intervals` in `coach_forecast_plan` on explicit duration overrides without updating `focus_area`, `ai_rationale`, `description`, or `XSS` metrics (which could leave a rest-day directive narrative attached to an active Sweet Spot or interval session).
  - Added [`_is_rationale_contradictory_to_active_workout()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/ai_coach.py#L97-L130), [`_infer_focus_from_workout()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/ai_coach.py#L62-L94), and [`_synthesize_active_forecast_rationale()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/ai_coach.py#L133-L159) in [`ai_coach.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/ai_coach.py) so any already-persisted forecast entry with stale or contradictory rest-day text is automatically sanitized to match the selected workout's actual intervals and zones.
  - Updated the Ride Briefing header pill (`#briefingTargetPill`) in [`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html#L877) and [`renderWorkout()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js#L2607-L2637) (`app.js?v=192`) to dynamically reflect the selected workout's actual target power zones (e.g., Sweet Spot `84–94% FTP`, Zone 2 Base, Active Recovery, or Rest) instead of statically displaying `"Target FTP & Zone 4 Intervals Active"`.

## [3.3.1] - 2026-12-16
### Fixed
- **Whoop Recovery Sync, Date Attribution & Score Accuracy**:
  - Fixed [`fetch_latest_whoop_metrics()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/whoop_service.py#L221-L490) in [`whoop_service.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/whoop_service.py) crashing with `AttributeError` when Whoop v2 returns `"score": null` for `PENDING_SCORE` or `UNSCORABLE` cycle/sleep/recovery records.
  - Stopped blindly copying the most recent recovery/sleep record (`idx == 0`) onto today's date when today's recovery has not been scored yet, preventing yesterday's recovery score from being saved and shown as today's recovery.
  - Fixed non-nap sleep mapping when a nap precedes overnight sleep, and switched recovery, resting heart rate, and sleep performance integers from truncation (`int(...)`) to rounding (`int(round(float(...)))`).
  - Updated [`dashboard.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/dashboard.py) and [`workouts.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/workouts.py) to query the latest scored `whoop_metrics` row (`recovery_score IS NOT NULL`), preserve today's active `day_strain` when today's recovery is pending, and preserve `0%` recovery instead of coercing it to `50%`.

## [3.3.0] - 2026-12-11
### Added
- **Coach Chat Training Plan Pause & Phase-Back-In Ramp**:
  - Added non-destructive, date-aware plan pausing (`plan_pause_config`) via [`schedule_plan_pause_and_ramp()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/plan_service.py#L964-L1044), [`get_plan_pause_state()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/plan_service.py#L756-L879), and [`clear_plan_pause()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/plan_service.py#L1047-L1072) in [`plan_service.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/plan_service.py), preserving active target plans and Spiderweb goals during travel or breaks.
  - Added `pause_training_plan`, `get_plan_pause_status`, and `resume_or_clear_plan_pause` Gemini function-calling tools in [`coach_tools.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_tools.py) and updated [`coach_chat_service.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_chat_service.py) so upcoming travel/pause requests are never hijacked by legacy plan-clear heuristics.
  - Integrated per-date pause and progressive 3-tier phase-back-in ramp-up (`early_aerobic` -> `mid_tempo` -> `late_sweet_spot`, scaling duration and capping intensity) into [`ai_coach.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/ai_coach.py), [`review_coach.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/review_coach.py), and [`program_service.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/program_service.py).

## [3.2.5] - 2026-12-11
### Changed
- **Post-Ride Fueling Guidance in Today's Debrief**:
  - Replaced the **Execution Nuances** pillar card (`#debriefPillarExecution`) with **🍽️ Post-Ride Fueling Guidance** (`#debriefPillarFueling`) in [`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html#L1296-L1304) and [`app.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js#L5053) (`app.js?v=191`).
  - Added [`analyze_post_ride_fueling()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/debrief_analytics.py#L1237-L1378) in [`debrief_analytics.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/debrief_analytics.py) and wired `post_ride_fueling` into [`build_four_pillar_debrief()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/debrief_analytics.py#L1612-L1800) and [`review_coach.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/review_coach.py#L2460-L2685) (`DEBRIEF_CACHE_VERSION = 8`) to surface personalized post-ride carb, protein, fluid, electrolyte, and kJ-burn recovery targets.

## [3.2.4] - 2026-12-11
### Fixed
- **Original Forecast & Alternative Duration Adjustment Isolation**:
  - Fixed [`generate_workout()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/workouts.py#L220-L570) in [`workouts.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/workouts.py) so tweaking the prescribed ride's duration no longer overwrites `coach_forecast_plan` with the recovery-adapted or scheduled workout, and adjusting the duration of an alternative option (such as `"📅 Original Forecast"`) scales that option cleanly without mutating `scheduled_target` or copying the prescribed ride.
- **Time-Crunched Option Duration**:
  - Fixed [`build_workout_bundle()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/ai_coach.py#L1072-L1354) in [`ai_coach.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/ai_coach.py) so `"⏱️ Time-Crunched"` (`workout_alt_express`) always stays genuinely shorter than the primary workout (35m when primary > 45m, 30m when primary is 36–45m, or 20–25m when shorter) instead of adopting explicit 60m/75m target durations.

## [3.2.3] - 2026-12-09
### Fixed
- **True Full-Screen Workout Library & Customizer Panes (No Empty Collapse Bars)**:
  - Removed the redundant expand/collapse bars (`#btnToggleArchiveLibrary`, `#btnToggleArchiveEditor`) and `setupCollapsibleTile` hooks from `#cardWorkoutArchive` and `#archiveEditorPanel` in [`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html#L1954-L2080) and [`app.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js#L11997-L12000) (`app.js?v=190`, `style.css?v=85`).
  - Set `.archive-workspace-grid` to `display: block; width: 100%;` and hid `#archiveEditorPanel` by default (`display: none; width: 100%;`) while calling `setArchiveWorkspacePane("library")` on init, ensuring **Library & Archive** and **AI Generator & Customizer** each render at full screen when selected.

## [3.2.2] - 2026-12-09
### Fixed
- **Schedule as Today's Workout Refresh**:
  - Fixed [`scheduleArchiveWorkoutToday()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js#L11970-L12015) in [`app.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) (`app.js?v=189`) passing `{ force: true }` as the first positional `duration` argument to [`loadWorkout()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js#L2401), which caused `POST /api/workouts/generate` to fail validation (`422`) and show `"Error generating workout. Check server logs."`. Now sets `state.activeOptionId` to the newly scheduled workout ID and calls `await loadWorkout()`.

## [3.2.1] - 2026-12-09
### Fixed & Changed
- **Full-Screen Pill Menu Toggle for Workout Library vs. AI Generator & Customizer**:
  - Replaced the split sticky layout in `#viewArchiveContainer` with a top segmented pill toggle (`#archiveWorkspaceToggle`: **📚 Library & Archive** vs. **✨ AI Generator & Customizer**) in [`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html#L1944-L1952), [`style.css`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/css/style.css#L7151-L7257) (`style.css?v=84`), and [`app.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js#L11328-L11354) (`app.js?v=188`).
  - Removed `position: sticky` clipping on `.archive-editor-panel` so the AI Generator & Customizer scrolls freely in full-screen mode, and automatically switches to the customizer pane when clicking any workout card or `+ New Custom`.

## [3.2.0] - 2026-12-09
### Added
- **Workout Library AI Prompt Generator**:
  - Added an interactive **AI Workout Generator** (`#archiveAiGenForm`, `POST /api/workouts/archive/generate-ai`) inside the Workout Customizer that builds a structured workout from any natural-language prompt and loads it directly into the customizer for fine-tuning.
- **Automatic AI Coaching Notes Regeneration**:
  - Added `POST /api/workouts/archive/generate-notes` and [`refreshArchiveAiNotes()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js#L11113-L11151) so modifying intervals, intensity, or duration in the customizer automatically replaces stale notes with accurate coaching notes & physiological descriptions based on the modified intervals (plus an on-demand `✨ Refresh AI Notes` button).
- **Schedule as Today's Workout**:
  - Added `POST /api/workouts/archive/schedule-today` and the `📅 Schedule as Today's Workout` button (`#btnArchiveScheduleToday`) in the Workout Customizer to immediately set any customized or AI-generated session as today's active workout.

### Changed
- **Renamed Workout Archive Tab to Workout Library**:
  - Renamed the navigation tab and panel header from **Workout Archive** to **Workout Library** (`Studio`) across [`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html) (`app.js?v=187`).

### Removed
- **`.ZWO` File Download Functionality**:
  - Removed the `⬇️ .ZWO` download button (`#btnArchiveDownloadZwo`), [`downloadArchiveZwo()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js), and the `/api/workouts/download-zwo` / `/api/workouts/archive/download-zwo` endpoints.

## [3.1.0] - 2026-12-09
### Added
- **Original Forecasted Workout Alternative on Recovery Adaptation**:
  - Updated [`build_adaptive_workout_local()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/ai_coach.py#L430-L942) and [`build_workout_bundle()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/ai_coach.py#L1072-L1354) in [`ai_coach.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/ai_coach.py) with [`_build_original_forecast_alternative()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/ai_coach.py#L1002-L1070) so whenever today's forecasted workout is adapted due to morning Whoop recovery divergence, the original pre-adaptation forecasted session (including its intervals, TSS, Zwift `.zwo`, and Intervals.icu export) is preserved as a selectable `"📅 Original Forecast"` alternative card in the Daily Training tab.

## [3.0.8] - 2026-12-09
### Fixed
- **Gemini SSE Streaming Tool-Call `thought_signature` & Fallback Model Fix**:
  - Updated [`stream_coach_interaction()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/gemini_client.py#L428-L658) in [`gemini_client.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/gemini_client.py) to capture streamed `thought` steps, `thought_signature` deltas, and `thought_summary` deltas in chronological step order so multi-turn stateless function calling preserves required thought signatures instead of failing with `400 BadRequestError`.
  - Updated [`_step_to_dict()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/gemini_client.py#L188-L197) to safely serialize plain attribute objects alongside Pydantic models and dicts.
  - Replaced unavailable `gemini-4-argon` in `FALLBACK_GEMINI_MODELS` with `gemini-4-neon` to prevent `404 NotFoundError` fallback failures.

## [3.0.7] - 2026-12-08
### Changed
- **Post-Ride Daily Debrief & Outlook Prioritization**:
  - Renamed `"AI Coach Daily Debrief & Forward Outlook"` to `"Daily Debrief and Outlook"` in [`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html) (`app.js?v=186`).
  - Added [`syncDailySectionOrder()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js#L957-L977) so once a workout has been completed and logged for the day, **Daily Debrief and Outlook** automatically moves above **Today's Training**.

## [3.0.6] - 2026-12-08
### Changed
- **Transparent Road Wheel Page Logo**:
  - Updated [`logo.png`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/img/logo.png) (`256×256` RGBA) to the transparent-background Road Wheel + Lightning Bolt emblem for the navbar and footer in [`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html) (`?v=33`), while preserving the dark-navy squircle artwork for browser favicons and the Apple Touch Icon.

## [3.0.5] - 2026-12-08
### Changed
- **Unified Squircle Road Wheel Logo & Favicons**:
  - Replaced custom SVG favicons and navbar/footer SVGs with the unified Road Wheel squircle artwork across [`logo.png`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/img/logo.png), `favicon-16x16.png`, `favicon-32x32.png`, `apple-touch-icon.png` (180×180), `icon-192.png`, `icon-512.png`, [`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html), and [`PowerSync.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/PowerSync.html).

## [3.0.4] - 2026-12-08
### Fixed
- **Crisp `PowerSync` Wordmark & Single-Line iOS Header**:
  - Removed `background-clip: text` from `.brand-sync-s` in [`style.css`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/css/style.css) (`style.css?v=83`) so the italicized `S` renders in solid `#2563EB` without appearing cut off.
  - Compacted `.brand-logo-ring` to `32px` and hid `#navUserName` on mobile (`<=600px`) so the brand lockup and action buttons fit on a single top row on iOS.

## [3.0.3] - 2026-12-08
### Fixed
- **Italic `S` Clipping & iOS Wordmark Visibility**:
  - Added `display: inline-block` glyph overhang padding to `.brand-sync-s` and `.brand-wordmark` in [`style.css`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/css/style.css) so the italicized `S` in `PowerSync` is never clipped by `background-clip: text`.
  - Scoped mobile subtitle hiding to `.brand-text > .brand-tagline` (replacing `.brand-text span`) so the `PowerSync` wordmark stays visible on iOS and narrow viewports.
- **Concentric Wheel Border in Favicons & Navbar**:
  - Refined [`favicon.svg`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/img/favicon.svg), [`apple-touch-icon.svg`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/img/apple-touch-icon.svg), the rendered PNG icons, and [`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html) (`style.css?v=82`, `?v=31`) with clean concentric tire/rim rings and properly spaced outer speed arcs.

## [3.0.2] - 2026-12-08
### Removed
- **Legacy Tagline Copy**:
  - Removed `"Data-driven training meets human passion. Your personalized AI coach for every pedal stroke."` from the navbar subtitle tooltip, dashboard toolbar hint, and footer in [`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html).

## [3.0.1] - 2026-12-08
### Changed
- **Enforced Light-Only Theme**:
  - Removed the navbar Dark Mode toggle (`#btnThemeToggle`) and `[data-theme="dark"]` CSS overrides, locked `<meta name="color-scheme" content="light">`, and updated [`initThemeSystem()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js#L3382) to always enforce Light Mode.

## [3.0.0] - 2026-12-08
### Changed
- **v3.0 Road Wheel Brand Identity & Color System**:
  - Upgraded the primary navbar lockup, footer lockup, and launcher ([`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html), [`PowerSync.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/PowerSync.html)) to the **Road Wheel + Dual-Tone Lightning Bolt** emblem, italicized ***Power*Sync** wordmark, and `PERSONALIZED AI CYCLING DS` tagline, with browser tab title `PowerSync | AI Cycling Coach`.
  - Migrated all CSS tokens, inline SVGs, and JS chart/status accents across [`style.css`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/css/style.css) (`style.css?v=80`) and [`app.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) (`app.js?v=184`) to the v3.0 branding palette (`#0F172A`, `#2563EB`, `#06B6D4`, `#FF6B00`, `#FFFFFF`).
  - Updated [`/api/version`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/main.py#L171) and footer fallback badge to `v3.0.0`.

### Added
- **Favicons, 180×180 Apple Touch Icon & PWA Manifest**:
  - Created vector [`favicon.svg`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/img/favicon.svg) and [`apple-touch-icon.svg`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/img/apple-touch-icon.svg), rendered crisp `favicon-16x16.png`, `favicon-32x32.png`, `apple-touch-icon.png` (180×180), `icon-192.png`, and `icon-512.png` assets, and added [`manifest.webmanifest`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/manifest.webmanifest).
- **Dark Mode Utility**:
  - Added `[data-theme="dark"]` theme tokens and component overrides (`#0F172A` / `#1E293B` surfaces, `color-scheme: light dark` support, `<meta name="theme-color">` sync) with a persistent `#btnThemeToggle` control in [`initThemeSystem()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js#L3398).

## [2.31.2] - 2026-12-07
### Fixed
- **Proactive Mon–Thu Directive Rest-Day Placement in 3-Day Forecast**:
  - Updated [`build_preference_aligned_outlook_days()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/review_coach.py) so that when the athlete has not yet taken their weekly directive rest day (e.g., `"one rest day out of Monday, Tuesday, Wednesday, Thursday"`) and today is an active training day, the 3-day forecast proactively schedules one rest day inside the remaining Mon–Thu candidate window (preferring a fatigued candidate `<50%` recovery, or otherwise Thursday right before Friday's 60+ min ride while preserving Wednesday's 60+ min session and respecting Coach Chat plans). Bumped `DEBRIEF_CACHE_VERSION` to `7` so cached daily debriefs refresh automatically.
  - Expanded directive parsing in [`get_weekday_rest_quota_and_status()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/preferences_service.py) to match both `"one of Mon/Tue/Wed/Thu as a rest day"` and `"one rest day out of Monday, Tuesday, Wednesday, Thursday"` phrasings.
  - Added Guard 2A in [`build_adaptive_workout_local()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/ai_coach.py) to automatically pivot away from a previously forecasted directive rest day (e.g. Thursday) if the athlete ended up taking their weekday rest day earlier in the week (e.g. Tuesday).
  - Added regression tests in [`test_missed_workout_rest_day_fix.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/tests/test_missed_workout_rest_day_fix.py).

## [2.31.1] - 2026-12-07
### Changed
- **Continuous Physiological FTP Test Readiness Scoring**:
  - Replaced coarse flat step-function buckets in [`evaluate_ftp_test_readiness()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/ftp_test_service.py#L232) with continuous curves across all four pillars (0–100) so daily readiness no longer collapses repeatedly onto `77/100`:
    - **Block Timing & Staleness (0–30)**: Scales smoothly with block `progress_pct` (6–20 pts + phase alignment) and days since last FTP test (0–10 pts across 14–56d), with recent-test recency damping (`< 14d` without breakthrough) and event-taper / deload caps.
    - **Progress & eFTP Signal (0–25)**: Scales smoothly with 28-day ride frequency, 28-day average weekly TSS, recent 30-day `peak_recent_eftp` proximity to FTP (0–20 pts), and breakthrough wattage delta + consistency support (15–25 pts).
    - **Physiological Readiness (0–25)**: Scales continuously across Yellow (`34–66%` → 3–14 pts) and Green (`67–98%+` → 15–22 pts) recovery with sleep performance (`-1` to `+2` pts) and 7-day HRV baseline delta (`-1` to `+1` pt) modifiers via [`get_trailing_whoop_stats()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/whoop_service.py#L112) and Apple Health history, while keeping Red recovery (`< 34%`) at a strict `0/25` safety floor.
    - **Fatigue Clearance (0–20)**: Decays continuously from `20` based on 48h High XSS, yesterday's cycling TSS, yesterday's systemic Whoop strain, and 48h Peak XSS, plus load-proportional scoring when already trained today.

### Fixed
- **Apple Health Recovery Fallback & Stale-Strain / Mock-Data Guards in FTP Readiness**:
  - Wired real Apple Health recovery ([`get_latest_apple_health_as_recovery()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/apple_health_service.py#L528)) into both [`get_dashboard_data()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/dashboard.py#L365) and [`evaluate_ftp_test_readiness()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/ftp_test_service.py#L258) so non-Whoop users no longer get pinned to mock `78%` Whoop recovery (`25/25`), and updated [`renderFtpTestReadiness()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js#L760) (`app.js?v=183`) to display source-aware readiness labels.
  - Added a prior-day `day_strain` date guard so yesterday's Whoop cycle never falsely flags `already_trained_today`, enabled Strava-only `already_trained_today` detection without Whoop strain, guarded empty activity lists against mock Strava fallback, and increased dashboard Strava query limit from 30 to 60 rows for complete 28-day windows.
  - Expanded [`test_ftp_test_readiness.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/tests/test_ftp_test_readiness.py) with continuous-scoring, Apple Health multi-user isolation, and stale-strain regression tests.

## [2.31.0] - 2026-12-07
### Changed
- **Daily Training First Fast-Boot Pipeline**:
  - Added fast-boot mode (`GET /api/dashboard?fast=1`) in [`get_dashboard_data()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/dashboard.py#L18) and `skip_spiderweb_sync` in [`get_current_program()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/program_service.py#L140) to skip hidden Long-Term Analysis calculations (`get_power_spiderweb_profile()`, `evaluate_ftp_test_readiness()`) and synchronous Wyze Scale cloud HTTP sync during initial Daily Training load while returning full Daily Training telemetry and `sync_meta`.
  - Parallelized live Whoop and Strava biometric auto-syncs inside [`get_dashboard_data()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/dashboard.py#L18) via `ThreadPoolExecutor` with strict per-thread `user_id` and timezone context isolation (`set_current_user_context` / `set_current_timezone_context`), cutting server-side sync latency from sequential sum to max-of-two and eliminating duplicate frontend `POST /api/auth/sync/*` calls on boot.
  - Refactored [`bootApp()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js#L10760) (`app.js?v=182`) into a 2-tier priority pipeline: **Tier 1 (Daily Training Critical Path)** runs a single `/api/auth/me` check, parallelizes `GET /api/dashboard?fast=1` + `/api/workouts/scheduled` + `/api/plans/upcoming`, and immediately generates and paints today's settled workout without waiting on Daily Debrief/Gemini, Version History, Settings, Coach Chat status, or Long-Term Analysis; **Tier 2 (Deferred Background Hydration)** quietly loads Debrief, Changelog metadata, Gemini status, secondary auth metadata, Settings, and idle-hydrates Long-Term Analysis via [`hydrateLongTermAnalysis()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js#L364) (or immediately on clicking the Long-Term Analysis tab).
  - Added unit tests in [`test_fast_daily_boot.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/tests/test_fast_daily_boot.py) verifying fast-boot exclusions, parallel Whoop/Strava context-isolated syncs, and full-mode Long-Term Analysis hydration.

## [2.30.2] - 2026-12-07
### Fixed
- **Flicker-Free Single-Paint Initial Workout Prescription**:
  - Replaced hardcoded placeholder workouts (`"Zwift - PowerSync: 35-Min Microburst & Cadence Flush"` and `"Sweet Spot Aerobic Density"`) in [`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html) (`style.css?v=79`, `app.js?v=181`) with neutral `"Preparing today's workout..."` calibrating states styled with `.is-workout-calibrating` in [`style.css`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/css/style.css).
  - Guarded [`renderAiCoachTodayCard()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js#L905) and [`loadDashboard()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js#L363) so PowerSync never flashes a fake fallback (`"Zone 2 Aerobic Base Flush"`) or double-triggers `loadDebrief()` before today's workout settles.
  - Updated [`bootApp()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js#L10665), [`loadWorkout()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js#L2329), and [`loadDebrief()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js#L4682) to complete initial background Whoop/Strava syncs (capped at 4s) and compute today's workout + debrief in parallel with `deferRender: true`, painting the final settled ride and options atomically in one pass with request-sequence guarding (`latestWorkoutRequestSeq`) and debounced foreground sync checks.

## [2.30.1] - 2026-12-07
### Fixed
- **Coach Chat False-Positive `Rest & Recovery` Forecast Override**:
  - Replaced loose substring checks (`"rest"`, `"off"`, `"skip"`) in [`parse_chat_schedule_directives()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/forecast_service.py#L234) with word-bounded rest-intent matching plus guards for advice questions, negated/observational rest mentions (e.g., `"instead of rest"`, `"today is showing rest"`, `"well-rested"`, `"resting HR"`, `"coffee"`, `"kick off"`, `"rest of the week"`), and active workout requests.
  - Added a contradiction guard in [`_finalize_gemini_chat_reply()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_chat_service.py#L1364) so when Gemini proposes an active workout for a date, any conflicting heuristic `Rest & Recovery` directive for that date is cleared from `coach_upcoming_plans` and never appended as `🎯 3-Day Forecast Updated: <date>: Rest & Recovery.`.
  - Added regression coverage in [`test_multi_day_chat_plans.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/tests/test_multi_day_chat_plans.py).

## [2.30.0] - 2026-12-07
### Added
- **Unified Google Gemini Interactions API Client (`google-genai >= 3.5.0`)**:
  - Created [`app/services/gemini_client.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/gemini_client.py) targeting the stable `v1` Interactions API with `gemini-4-hydrogen` as the primary model and `gemini-3.5-flash-lite` / `gemini-4-argon` as automatic fallbacks, removing all deprecated `gemini-2.5-*` and preview model strings.
  - Added strict JSON Schema constrained decoding via `response_format` (`type: "text"`, `mime_type: "application/json"`, `schema`) for Daily Ride Debriefs ([`review_coach.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/review_coach.py)) and Conversation Memory Distillation ([`coach_chat_service.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_chat_service.py)).
  - Added real-time Server-Sent Events (SSE) streaming via `POST /api/chat/stream` in [`app/routers/chat.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/chat.py), [`stream_coach_chat()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_chat_service.py), and progressive token/tool-pill rendering in [`app.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) (`v=180`) with graceful fallback to `POST /api/chat`.
  - Added SSE-safe GZip compression middleware (`_SSESafeGZipMiddleware`) and bfcache-friendly `Cache-Control` headers in [`app/main.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/main.py).
  - Added unit test suite [`tests/test_gemini_interactions.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/tests/test_gemini_interactions.py) covering Gemini 4 model config, JSON Schema structured outputs, multi-turn function calling, and SSE streaming.

### Changed
- **Native `<dialog>` Modal Architecture & Rendering Optimizations**:
  - Migrated all 10 modal overlays in [`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html) to native top-layer `<dialog closedby="any" aria-labelledby="...">` elements with `::backdrop` styling, `overscroll-behavior: contain`, automatic `Esc` / focus management, and a Safari `closedBy` fallback in [`app.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) and [`style.css`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/css/style.css) (`v=78`).
  - Lazy-rendered `#changelogList` on modal open instead of eagerly injecting 158 release entries on page load, reducing initial DOM size by 38% (3,564 → 2,202 nodes).
  - Deferred `leaflet.js` and `app.js` and loaded `leaflet.css` non-blocking to shrink render-blocking critical resources from 5 → 2.
  - Added `content-visibility: auto` + `contain-intrinsic-size` on below-the-fold archive/history/changelog items and CSS containment (`contain: layout style paint`) on heavy SVG chart containers.

### Fixed
- **Accessibility & Mobile UX (Lighthouse 100/100 across Accessibility, Best Practices, SEO, and Agentic Browsing)**:
  - Removed `maximum-scale=1.0, user-scalable=no` from `<meta name="viewport">`, added `<meta name="description">` and `<meta name="mobile-web-app-capable">`, and added a keyboard skip-to-content link targeting `#mainContent`.
  - Fixed WCAG AA color contrast ratios on `--text-muted` (`#64748B` → `#526075`) and `.connections-count-badge` (`#0052FF` → `#003ECC`).
  - Added accessible name (`aria-label="Settings"`) to `#btnOpenSettings`, wrapped `#settingsModal` password inputs inside `<form id="settingsForm">`, paired 43 `<label>` elements via explicit `for`/`id`, and ensured all interactive form controls carry accessible labels.

## [2.29.13] - 2026-12-07
### Fixed
- **Missed-Workout Adaptation & Stale Rest-Day Guard in Workout Generator**:
  - Added [`did_miss_prior_scheduled_workout()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/forecast_service.py) to detect when yesterday's planned or scheduled training session (such as Sunday's long ride) was missed (`0` TSS logged and no high daytime strain).
  - Fixed [`generate_workout()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/workouts.py) and [`build_adaptive_workout_local()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/ai_coach.py) so a forecasted `0`-minute rest day on a non-rest weekday no longer short-circuits Section `0A` (`duration == 0`) before Section `0E` Forecast Continuity Integration can validate morning recovery and missed prior workouts.
  - Updated Section `0E` in [`build_adaptive_workout_local()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/ai_coach.py) to automatically pivot away from forecasted rest or `"Active Recovery or Rest"` days (and stale Travel & Recovery rest forecasts) into a recovery-calibrated active workout whenever yesterday's scheduled workout was missed.
  - Fixed stale prior-day Whoop `day_strain` leakage in [`generate_workout()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/workouts.py), [`generate_outdoor_recommendation()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/workouts.py), [`get_trailing_whoop_stats()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/whoop_service.py), and [`fetch_latest_whoop_metrics()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/whoop_service.py) so completed prior-day cycles never falsely trigger `"Daily Target Achieved — Rest & Recovery"` on a fresh morning.
  - Fixed mock Strava fallback when a connected athlete has zero recent rides in [`generate_workout()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/workouts.py) and [`get_strava_trailing_stats()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/strava_service.py), date-scoped `USER_WORKOUT_CACHE` across calendar days, scoped directive rest quotas in [`preferences_service.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/preferences_service.py) and [`review_coach.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/review_coach.py) to the same ISO week without forcing rest on a 0-day streak, and pruned stale travel rest forecasts in [`plan_service.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/plan_service.py).
  - Added regression coverage in [`test_missed_workout_rest_day_fix.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/tests/test_missed_workout_rest_day_fix.py).

## [2.29.12] - 2026-12-04
### Fixed
- **Top-Right Collapse Button Pinning on Collapsible Panels**:
  - Updated [`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html) (`style.css?v=77`) and [`style.css`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/css/style.css) with a dedicated `.collapsible-tile-header.has-actions` / `.collapsible-header-main` layout for panels with header tabs or action buttons (`#coachDebriefHeader`, `#powerSpiderwebHeader`, `#programCardHeader`, `#upcomingPlanHeader`, and `#archiveLibraryHeader`).
  - Ensures the `▲ Collapse` / `▼ Expand` button stays pinned in the top-right corner of each panel when header tabs or action buttons wrap onto a second row across desktop, tablet, and mobile viewports.

## [2.29.11] - 2026-12-01
### Changed
- **Unified Activity TSS Calculator**:
  - Standardized activity TSS computation on the single shared [`calculate_activity_tss()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/strava_service.py#L368-L402) helper across Dashboard trailing/current-week load, Ride History analytics ([`ride_history_service.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/ride_history_service.py)), and Outdoor Route Archive cards ([`workout_archive_service.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/workout_archive_service.py)), removing the duplicate `_compute_ride_tss()` implementation and eliminating rounding/fallback drift between views.
- **Ride History Auto-Sync**:
  - Updated [`get_history_analytics_endpoint()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/history.py) (`/api/history/analytics`) to automatically run cooldown-gated incremental Strava (`60s`) and Whoop (`120s`) syncs for authenticated users with enabled connections (sharing sync timestamps with the Dashboard while still honoring `sync=true` on manual Refresh).
  - Updated [`initRideHistoryTab()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) and [`loadRideHistoryAnalytics()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) (`v=179`, `HISTORY_CACHE_VERSION = "v4"`) to paint instantly from IndexedDB while revalidating in the background with request-sequence guarding so new rides appear automatically without manual refreshes.
  - Added regression coverage for TSS parity and auto-sync cooldowns in [`test_ride_history.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/tests/test_ride_history.py).

## [2.29.10] - 2026-12-01
### Changed
- **Pre-Ride Briefing Heading Copy**:
  - Removed `"RACE"` from the `"DIRECTEUR SPORTIVE • PRE-RIDE RACE BRIEFING"` eyebrow label in [`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html#L490) and [`app.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js#L903) (`v=178`) so it reads `"DIRECTEUR SPORTIVE • PRE-RIDE BRIEFING"`.

## [2.29.9] - 2026-12-01
### Fixed
- **Actual Current-Week (Mon–Sun) TSS & XSS vs. Rolling 7-Day Load**:
  - Added [`calculate_activity_tss()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/strava_service.py) (Coggan power TSS) and [`get_current_week_load_stats()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/strava_service.py) to compute actual ISO calendar-week (Monday through today, inclusive) TSS and XSS separately from rolling 7-day trailing load (`get_strava_trailing_stats` / `calculate_trailing_strain_systems`).
  - Updated [`get_dashboard_data()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/dashboard.py) and [`get_current_program()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/program_service.py) so Weekly Compliance (`weekly_tss_actual`, `weekly_xss_actual`) reflects actual current-week volume and never overwrites `0` current-week XSS with rolling 7-day XSS, while exposing `rolling_7d_tss` and `rolling_7d_xss` separately.
  - Updated [`analyze_long_term_goal_progress()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/debrief_analytics.py), [`build_daily_review_and_outlook_local()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/review_coach.py), and [`call_gemini_coach_review()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/review_coach.py) so Daily Debrief Goal Progress, `macrocycle_context`, and Gemini prompts strictly cite actual current-week TSS/XSS (Mon–today) instead of rolling 7-day or exponentially weighted `acute_tss`, preventing false "Ahead of Weekly Pace" verdicts early in a new week and handling prior-week rides reviewed on Monday cleanly. Bumped `DEBRIEF_CACHE_VERSION` to `6`.
  - Updated [`build_live_coach_snapshot()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_chat_service.py) and [`build_system_prompt()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_chat_service.py) to expose and distinguish current-week actuals from rolling 7-day trailing load in Coach Chat.
  - Clarified `7D Time` label, Weekly Compliance Mon–Sun tooltip, and Debrief Goal Progress bar (`Wk N`) in [`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html) and [`app.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) (`v=177`).
  - Added regression coverage in [`test_weekly_tss_vs_rolling.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/tests/test_weekly_tss_vs_rolling.py).

## [2.29.8] - 2026-11-30
### Fixed
- **Whoop Morning-Recovery vs. Daytime-Activity Causal Ordering**:
  - Updated [`tool_get_whoop_biometrics_timeline()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_tools.py#L648-L668) to expose `morning_recovery_score_pct` and `daytime_strain_after_waking` alongside explicit `CAUSAL ORDER ON EACH DATE D` semantics (day D morning recovery is set upon waking from day D-1 strain + sleep; day D rides occur after waking off that baseline and drive day D+1 recovery).
  - Updated the `WHOOP RECOVERY TIMELINE & CAUSAL ORDER RULE` in [`build_system_prompt()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_chat_service.py#L365-L369) so Coach Chat never attributes day D's morning recovery to a ride that occurred later on day D.

## [2.29.7] - 2026-11-30
### Fixed
- **Whoop One-Recovery-Per-Day Timeline Clarity in Coach Chat**:
  - Updated [`tool_get_whoop_biometrics_timeline()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_tools.py#L616-L666) to tag each biometric row with `relative_day` (`"TODAY (this morning)"`, `"YESTERDAY (yesterday morning)"`) and an explicit `timeline_semantics` note explaining that Whoop produces strictly one morning recovery score per calendar day.
  - Added the **WHOOP RECOVERY TIMELINE RULE** to [`build_system_prompt()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_chat_service.py#L365-L367) so Coach Chat never mistakes yesterday morning's recovery score for "this morning" or claims recovery "bounced back" mid-day.
  - Added regression coverage in [`test_coach_chat_integration.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/tests/test_coach_chat_integration.py).

## [2.29.6] - 2026-11-30
### Fixed
- **30D Weekly Volume Chart Leading Week Boundary**:
  - Updated [`_compute_volume_buckets()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/ride_history_service.py) so weekly charts (`30D`, `90D`) do not pre-populate an empty partial leading week whose Monday falls before `start_date` (e.g., excluding an empty `Oct 26` week on Nov 30 so `30D` shows only weeks within the prior 30 days).
  - Bumped `HISTORY_CACHE_VERSION` to `"v3"` in [`app.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) (`v=176`) and updated [`test_ride_history.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/tests/test_ride_history.py).

## [2.29.5] - 2026-11-30
### Fixed
- **Ride History Volume Bar Graph Granularity & Most Recent Week Inclusion**:
  - Updated [`_compute_volume_buckets()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/ride_history_service.py) and [`get_ride_history_analytics()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/ride_history_service.py) so **7D** renders **daily** bars, **30D** and **90D** render **weekly** bars, and **YTD**, **1Y**, and **All Time** render **monthly** bars.
  - Pre-populated all contiguous daily, weekly, and monthly buckets across the selected `[start_date .. today]` window so the most recent week (e.g., week of Nov 23 in 30D), day, or month is always displayed even when a period has zero rides.
  - Updated [`renderHistoryVolumeChart()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) (`v=175`) and `PowerSyncRideHistoryDB` cache keying (`HISTORY_CACHE_VERSION = "v2"`, same-day + 15-minute TTL) so stale snapshots from earlier days are automatically refreshed and zero-ride buckets display hoverable baseline markers.
  - Added regression tests in [`test_ride_history.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/tests/test_ride_history.py).

## [2.29.4] - 2026-11-30
### Fixed
- **Unified Coach Chat & Core Coaching Engine Alignment**:
  - Updated [`compile_athlete_context()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_chat_service.py) to use the athlete's local timezone (`get_athlete_now()`), resolve `today_prescribed_workout` from SQLite scheduled workouts or the core workout generator when the in-memory cache is cold (eliminating hardcoded fallback workouts), include `travel_recovery_week_active`, `upcoming_3_day_forecast`, and `athlete_planned_sessions`, and fall back to Apple Health readiness when Whoop is unavailable.
  - Updated [`build_system_prompt()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_chat_service.py) so Coach Chat acts as one unified coaching app with the core engine—stopping directly after answering analytical/review questions without tacking on unsolicited workout pitches or Zwift push prompts, never contradicting `today_prescribed_workout` or hallucinating travel days, and treating the live snapshot as the single source of truth over past chat history and memory.
  - Date-tagged prior-day chat messages (`[Message from YYYY-MM-DD]: ...`) in [`handle_coach_chat()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_chat_service.py) and updated [`distill_conversation_memory()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_chat_service.py) to anchor events to calendar dates and exclude transient daily recovery scores or expired travel notes.
  - Fixed the offline weekly summary fallback in [`generate_sports_science_fallback_response()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_chat_service.py) and added regression tests in [`test_coach_chat_integration.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/tests/test_coach_chat_integration.py).

## [2.29.3] - 2026-11-29
### Changed
- **Weekly Compliance Measured Against XSS (Not TSS)**:
  - Updated [`get_current_program()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/program_service.py#L314) so `weekly_compliance_pct` is calculated from `strava_weekly_xss / weekly_xss_target` (while still exposing `weekly_tss_compliance_pct` for reference).
  - Updated the Macrocycle Program **Weekly Compliance** card in [`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html#L1740-L1756) and [`renderProgram()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js#L1306-L1343) (`v=174`) so the headline readout (`actual / target XSS`), progress bar, and collapsed header pill reflect **XSS compliance**, with TSS load shown below as a secondary reference.
  - Added regression coverage in [`test_stream_mmp_spiderweb.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/tests/test_stream_mmp_spiderweb.py).

## [2.29.2] - 2026-11-29
### Fixed
- **Power Duration Curve (PDC) `5s` Sprint `0W` Drop-off**:
  - Fixed a regression from the 12-axis Spiderweb expansion (`15s`–`60m`) where `renderPowerCurveTimelineChart()` and the collapsed `#collapsedSpiderweb5s` chip in [`app.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) (`v=173`) looked up `"5s"` strictly inside `data.axes` (which excludes `5s`), causing **Current Period**, **Previous Period**, and **All-Time PR** (when no goal was active) to plot `0W` at `5s` with a duplicate `5s` subtitle.
  - Enriched `summary_deltas["sprint_5s"]` in [`get_power_spiderweb_profile()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/power_profile_service.py) with `all_time_pr_watts`, `target_watts`, and `name: "Sprint (5s)"`, wired it into `renderPowerCurveTimelineChart()` and `renderPowerSpiderweb()`, and added regression coverage in [`test_stream_mmp_spiderweb.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/tests/test_stream_mmp_spiderweb.py).

## [2.29.1] - 2026-11-26
### Enhanced
- **Explicit All-Time Power PR Callouts & Coverage in Daily Debrief**:
  - Upgraded [`detect_session_spiderweb_prs()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/power_profile_service.py) to track **All-Time Power PRs** across `5s` Sprint plus all 12 Spiderweb axes (`15s`–`60m`), including first-ever recorded duration marks and tied All-Time PRs, while excluding confirmed power-meterless rides (`has_power_stream = 0`) from blocking real stream-backed All-Time PRs.
  - Added `previous_date` on beaten All-Time PRs and `all_time_pr_watts` / `gap_to_all_time_watts` on 30-Day Bests so the debrief also highlights how close near-miss 30-day bests came to All-Time PRs.
  - Updated PR pills, Pillar 4 status/chips, takeaway badge, and [`call_gemini_coach_review()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/review_coach.py) (`DEBRIEF_CACHE_VERSION = 5`) to explicitly label every All-Time PR as **`All-Time PR`** with distinct gold-amber styling in [`app.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) (`v=172`) and [`style.css`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/css/style.css) (`v=76`).

## [2.29.0] - 2026-11-26
### Added
- **Spiderweb Power PRs in Daily Debrief**:
  - Added [`detect_session_spiderweb_prs()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/power_profile_service.py) to compare the evaluated session's 1-Hz MMP peaks across all 12 Spiderweb axes (`15s`–`60m`) against strictly prior user-isolated cycling history, identifying **All-Time Spiderweb PRs**, **30-Day Spiderweb Bests**, and newly unlocked Active Spiderweb Goal targets.
  - Wired session Power PRs into Pillar 4 (`Long-Term Goal Progress`), the debrief takeaway badge, local fallback narrative, and [`call_gemini_coach_review()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/review_coach.py) with a dedicated `CRITICAL POWER PR RULE`.
  - Added the `#debriefPowerPrsBanner` UI banner in [`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html), [`app.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) (`v=171`), and [`style.css`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/css/style.css) (`v=75`) displaying newly unlocked PR pills and a quick **View Spiderweb →** jump button.
  - Expanded Spiderweb `recent_breakthroughs` in [`get_power_spiderweb_profile()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/power_profile_service.py) from 3 durations (`5s`, `5m`, `20m`) to all 12 Spiderweb axes plus `5s` Sprint.

### Fixed
- **Accurate Non-ERG vs. ERG-Mode Detection & Tailored Self-Paced Analysis**:
  - Upgraded [`_detect_erg_stream_steadiness()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/debrief_analytics.py) to combine tightened within-block CV (`<= 0.038`), adjacent-window plateau flatness, and **power-cadence coupling** (vetoing SIM/resistance rides where power rises and falls with cadence, `r >= 0.50`).
  - Fixed [`analyze_execution_nuances()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/debrief_analytics.py) so 1-Hz stream telemetry and explicit non-ERG metadata/titles/notes (`_has_explicit_non_erg_signal()`) always take precedence over whole-ride `VI <= 1.05`, eliminating false ERG-mode labels on steady Zwift free rides, climbs, races, and SIM-mode efforts.
  - Added tailored self-paced indoor (non-ERG) execution analysis—evaluating manual pacing discipline, 2nd-half negative/positive splits, work-block power progression/fade, peak 5s bursts, and `>120% FTP` surges—along with an explicit `CRITICAL SELF-PACED (NON-ERG) RULE` in [`call_gemini_coach_review()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/review_coach.py).
  - Bumped `DEBRIEF_CACHE_VERSION` to `4` in [`review_coach.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/review_coach.py) so stale cached debriefs automatically regenerate on load.

## [2.28.1] - 2026-11-26
### Fixed
- **Unified Cross-Device DS Coach Scheduled Workouts**:
  - Updated [`_persist_coach_scheduled_workout()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_chat_service.py) so workouts scheduled via DS Coach are immediately persisted to the SQLite `workouts` table (`status = 'scheduled'`) in addition to `athlete_planned_sessions`.
  - Added [`mark_coach_chat_action_applied()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/database.py) and cross-checking in [`get_chat_history_endpoint()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/chat.py) + [`appendCoachChatMessage()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) so applied DS Coach action cards (`schedule_workout`, `apply_today_workout`, `schedule_upcoming_plan`) show as scheduled across all browsers and devices.
  - Updated [`_build_debrief_activity_signature()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/review_coach.py) and invalidated `cached_daily_debrief` on action apply so the 3-Day Forward Outlook immediately reflects scheduled workouts on every device, and added [`loadScheduledWorkouts()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) to hydrate `/api/workouts/scheduled` on app boot.

## [2.28.0] - 2026-11-25
### Added
- **1-Hz Stream eFTP Breakthrough Detection & Goal-Gap-Driven Daily Workouts**:
  - Wired cached 1-Hz `20m` (`× 0.95`) and `60m` (`× 1.00`) Mean Maximal Power peaks from `strava_activity_mmp_peaks` into [`_estimate_breakthrough_eftp()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/ftp_test_service.py) and [`evaluate_ftp_test_readiness()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/ftp_test_service.py), so hard 20-minute or 60-minute efforts embedded inside longer rides accurately trigger eFTP breakthroughs.
  - Added [`_get_goal_aligned_training_focus()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/ai_coach.py) in [`ai_coach.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/ai_coach.py) so Green-recovery daily workout suggestions inspect your 1-Hz Spiderweb gaps relative to your Active Goal and prescribe `sweet_spot` (for `15m–60m` Threshold/Stamina limiters) or `vo2_max` (for `15s–10m` Anaerobic/VO2 limiters) with explicit gap-to-goal rationale.
  - Added unit tests for 1-Hz eFTP breakthroughs and goal-aligned workout selection in [`test_stream_mmp_spiderweb.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/tests/test_stream_mmp_spiderweb.py).

## [2.27.7] - 2026-11-25
### Fixed
- **Spiderweb Goal Progress Bar Percentage Accuracy**:
  - Fixed [`get_power_spiderweb_profile()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/power_profile_service.py) and [`calculate_spiderweb_target_changes()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/power_profile_service.py) where `progress_pct` was inflated (e.g. `97.7%` despite `214W` remaining and only `4 of 12` goals met) because 8 of the 12 axes compared current watts against a `1.0 * FTP` fallback instead of `goal_envelope[k]`.
  - Both the Goal Progress bar and the Phenotype table's `% Readiness` now measure attainment directly against each axis's `target_watts` in `goal_envelope` using a realistic `80%`-of-target floor (`0%` at `0.80 * target`, `100%` when all 12 axes are met).

## [2.27.6] - 2026-11-25
### Fixed
- **Phenotype Goal Table Parity with Spiderweb Active Goal**:
  - Fixed [`calculate_spiderweb_target_changes()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/power_profile_service.py) so the active phenotype card in the table below the Spiderweb uses the exact `active_goal["target_envelope"]` (expanded to all 12 axes) instead of recomputing a lower target from current FTP, and computes non-active phenotype targets from the 5 Coggan ratio anchors + [`_fill_intermediate_peaks()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/power_profile_service.py) so `✓ Met` / gap values always match the Spiderweb chart.

## [2.27.5] - 2026-11-25
### Fixed
- **All 12 Spiderweb Axes Now Show Goal Targets (Conforming with Duration Breakdown)**:
  - Updated [`get_power_spiderweb_profile()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/power_profile_service.py), [`set_active_spiderweb_goal()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/power_profile_service.py), and [`sync_spiderweb_goal_from_program()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/power_profile_service.py) to expand `target_envelope` across all 13 durations via [`_fill_intermediate_peaks()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/power_profile_service.py) so previously saved 5-axis goals immediately populate goal targets and gaps on `15s`, `30s`, `2m`, `3m`, `10m`, `15m`, `30m`, and `45m` instead of showing `(No goal)`.

## [2.27.4] - 2026-11-25
### Changed
- **Spiderweb Timeframe Pills (`30D` / `60D` / `90D` / `All-Time`) & `vs Prior | vs Goal` Delta Toggle**:
  - Simplified `#spiderwebTimeframeGroup` labels in [`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html) to `30D`, `60D`, `90D`, and `All-Time`.
  - Added `#spiderwebDeltaGroup` (`vs Prior` | `vs Goal`) in [`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html) and wired [`syncSpiderwebDeltaToggleUI()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) + [`renderSpiderwebSvg()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) (`v=170`) so `30D`/`60D`/`90D` can toggle parenthetical gaps between `vs Prior` and `vs Goal`, while `All-Time` automatically locks to `vs Goal`.

## [2.27.3] - 2026-11-25
### Fixed
- **All-Time PRs Spiderweb View Now Compares All-Time PRs vs. Goal**:
  - Updated [`get_power_spiderweb_profile()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/power_profile_service.py) so selecting `All-Time PRs` (`timeframe="all_time"`) plots your **All-Time PRs** as the primary polygon (`cur_envelope`), computes goal gaps and progress directly against your All-Time PRs, and uses **Last 30 Days** as the reference baseline.
  - Updated [`renderSpiderwebSvg()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) (`v=169`) so `All-Time PRs` displays All-Time PR wattage on line 1 and the gap to your Active Goal (or `(+XW vs 30d)` when no goal is set) on line 2.

## [2.27.2] - 2026-11-25
### Changed
- **Intuitive Spiderweb Color Scheme & Consistent `Absolute W + (Gap)` Labels**:
  - Replaced the mixed `delta · w/kg` perimeter labels in [`renderSpiderwebSvg()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) (`v=168`) with a consistent 2-line format on all 12 axes: **absolute tested wattage** (`534 W`) and a **parenthetical gap** to the relevant metric (`(+18W)` vs. prior period, `(-14W vs PR)` / `(PR ✓)` on All-Time PRs, or `(-15W to goal)` / `(✓ +5W)` when an Active Goal is set).
  - De-conflicted polygon vs. zone colors: changed the Baseline polygon and legend dot ([`style.css`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/css/style.css) `v=74`) to **Slate (`#64748B`)**, updated the outer zone arc ring in [`RADAR_DURATIONS`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/power_profile_service.py) to **Indigo** (`Anaerobic 15s–1m`), **Teal** (`VO2 Max 2m–10m`), and **Amber** (`Threshold 15m–60m`), and added an inline `#spiderwebZoneKey` legend in [`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html).

## [2.27.1] - 2026-11-25
### Fixed
- **Missing Vertical Gap Between Today's Training and AI Coach Daily Debrief Cards**:
  - Added matching `margin-bottom: 0.85rem` on mobile (`<= 768px`) and `margin-bottom: 1.5rem` on desktop (`> 768px`) to `.workout-stage` (`#workoutStageSection`) in [`style.css`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/css/style.css) (`v=74`) so **Today's Training** and **AI Coach Daily Debrief & Forward Outlook** have the same clean vertical separation as adjacent `.card` tiles in both expanded and collapsed states.
  - Added `margin-bottom: 1.5rem` to `.telemetry-grid` on desktop (with `margin-bottom: 0` on mobile so it does not double-stack with `.card`'s `0.85rem` bottom margin) and aligned `.main-view-pane` with the JS tab switcher's `display: block` layout to prevent flex-gap collapse/layout jumps.

## [2.27.0] - 2026-11-25
### Added
- **12-Axis Strava Power Skills Spiderweb (`15s` – `60m`)**:
  - Expanded [`strava_activity_mmp_peaks`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/database.py) and [`MMP_WINDOWS`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/strava_service.py) to compute and cache all 12 Strava Power Skills durations (`15s`, `30s`, `1m`, `2m`, `3m`, `5m`, `10m`, `15m`, `20m`, `30m`, `45m`, `60m`) plus `5s`, with automatic local recomputation from cached streams.
  - Expanded [`RADAR_DURATIONS`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/power_profile_service.py) and [`get_power_spiderweb_profile()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/power_profile_service.py) to a 12-axis model grouped into **Anaerobic** (`15s–1m`), **VO2 Max** (`2m–10m`), and **Threshold** (`15m–60m`), with log-time interpolation fallback for non-streamed rides.
  - Upgraded [`renderSpiderwebSvg()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) (`v=167`) to render the 12-spoke radar chart with the color-coded outer zone arc ring (Blue / Green / Orange), duration pills, and non-overlapping perimeter wattage readouts.
  - Added 12-axis Spiderweb verification in [`test_stream_mmp_spiderweb.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/tests/test_stream_mmp_spiderweb.py).

## [2.26.1] - 2026-11-25
### Fixed
- **Fueling Plan Packing Checklist Consistency & Mobile Readiness Pill Overflow**:
  - Fixed [`generate_fueling_plan()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/fueling_service.py) so the Jersey Pocket & Bike Packing Checklist is derived 1:1 from the exact Hour-by-Hour Feeding Protocol and fluid/sodium totals instead of independent heuristic fractions. Eliminated phantom gels and excess drink mix on single-bottle/low-carb rides (e.g., a 60-minute `35g` carb ride now packs strictly `1x 750ml Cycling Water Bottle` + `Carb Drink Mix (35g carbs)` with no extra `25g` gel), omitted carb mix on `<45m` `0g` hydration-only rides, reconciled window carb rounding, and computed bottle counts from exact ml targets (`total_fluid_ml / 750`).
  - Fixed a mobile UI overflow glitch on `#fuelingRecoveryPills` (and `#modalReplaceRecoveryPills`) in [`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html) and [`style.css`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/css/style.css) (`v=73`) where the `Yesterday: XX TSS` readiness pill spilled past the right border of the Optimal Glycogen Readiness card on narrow viewports.
  - Added regression coverage in [`test_fueling_service.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/tests/test_fueling_service.py) verifying exact carb-sum parity across `target_rates`, `hourly_timeline`, and `packing_checklist` across durations, intensities, and recovery states.

## [2.26.0] - 2026-11-24
### Added
- **Exact 1-Hz Strava Stream MMP Peaks & Rate-Limit-Safe Background Sync for Power Spiderweb**:
  - Added user-isolated `strava_activity_mmp_peaks` SQLite cache table in [`database.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/database.py) storing exact 1-Hz Mean Maximal Power (`5s`, `30s`, `1m`, `5m`, `20m`, `60m`) per activity.
  - Added [`compute_mmp_peaks_from_streams()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/strava_service.py), [`sync_missing_power_streams()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/strava_service.py), [`trigger_power_stream_backfill_async()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/strava_service.py), and [`get_strava_stream_backfill_status()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/strava_service.py) in [`strava_service.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/strava_service.py) to compute exact 1-Hz MMP peaks (zero-padding pauses) from local cached streams first and fetch missing `/activities/{id}/streams` in the background while honoring Strava `X-ReadRateLimit-Usage` headers and HTTP `429` cooldowns.
  - Wired cached MMP peaks into [`calculate_activity_peak_powers()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/power_profile_service.py) and [`get_power_spiderweb_profile()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/power_profile_service.py) so the Power Spiderweb upgrades from modeled estimates to exact stream-computed peaks as rides sync.
  - Added `GET /api/power/spiderweb/streams/status` and `POST /api/power/spiderweb/streams/sync` in [`power.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/power.py), plus a live progress pill, progress bar, rate-limit cooldown indicator, and auto-refresh polling on `#cardPowerSpiderweb` in [`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html) and [`app.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) (`v=166`).
  - Added unit and isolation tests in [`test_stream_mmp_spiderweb.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/tests/test_stream_mmp_spiderweb.py).

## [2.25.2] - 2026-11-24
### Fixed
- **Structured ERG-Mode Detection on Indoor Interval Workouts (VI > 1.05)**:
  - Fixed a bug in [`analyze_execution_nuances()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/debrief_analytics.py) where indoor Zwift/ERG interval workouts with whole-ride Variability Index above `1.05` (e.g. `1.08` from warmup/work/recovery steps) were misclassified as `is_erg_like = False` and `"Stochastic"`, causing the AI debrief to claim the athlete rode *"without ERG lock"* and misattribute prescribed block wattage differences to power fade.
  - Added [`_detect_erg_stream_steadiness()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/debrief_analytics.py) in [`compute_stream_analytics()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/debrief_analytics.py) to measure within-block 20-second power Coefficient of Variation (`median CV <= 0.055`), accurately distinguishing ERG-locked structured interval workouts from non-ERG free rides/races.
  - Updated [`call_gemini_coach_review()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/review_coach.py) with an explicit `CRITICAL ERG-MODE RULE` and `NP` vs. `avg` block wattage clarification so ERG-mode debriefs evaluate fatigue via cadence stability, HR drift, and aerobic decoupling rather than power compliance.
  - Added regression coverage in [`test_four_pillar_debrief.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/tests/test_four_pillar_debrief.py) for structured ERG workouts (`VI 1.08`) vs. non-ERG free rides.

## [2.25.1] - 2026-11-24
### Fixed
- **Strava Training Load (7 Days) Zeroed-Out Display Bug on Cached Debrief Loads**:
  - Fixed a regression from v2.25.0 where sticky cache hits in [`generate_ai_review_and_outlook()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/review_coach.py) attached a partial `strava` object (`{"recent_activities": [...]}` without `weekly_stats`), causing `loadDebrief()` to overwrite the live dashboard's 7-day Strava Training Load card with zeros (`0 hrs`, `0` TSS, `0.0 mi`, `0 ft`) while leaving the status badges intact.
  - Added [`_build_cached_strava_payload()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/review_coach.py) so cached debrief responses include complete, user-scoped `weekly_stats` (with XSS mirrored) and `strain_systems` computed locally from SQLite with zero external API calls.
  - Hardened [`renderStrava()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) and [`loadDebrief()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) (`v=165`) to guard against partial `strava` payloads and merge updates without clobbering existing `weekly_stats` or `strain_systems`.
  - Added regression coverage in [`test_sticky_ride_debrief.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/tests/test_sticky_ride_debrief.py) verifying full Strava `weekly_stats` preservation and multi-user isolation across debrief cache hits.

## [2.25.0] - 2026-11-23
### Added
- **Non-Circular 4-Pillar Ride Debrief & Long-Term Goal Tracking**:
  - Added [`debrief_analytics.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/debrief_analytics.py) to evaluate every completed session across four orthogonal, physiology-first dimensions instead of circular ERG-mode NP compliance:
    1. **Physiological Response**: Efficiency Factor (`NP / avg HR`) vs. your personal 60-day intensity-matched cycling baseline, stream-computed Aerobic Decoupling (`Pw:Hr` cardiac drift), HR % of max, WHOOP strain, and next-day recovery reaction.
    2. **Readiness & Strategic Fit**: Compares actual session load against an independent physiological readiness ceiling (WHOOP recovery, 14-day personal HRV baseline, sleep performance, acute 7-day load, and weekly rest directives) regardless of workout edits or Zwift pushes.
    3. **Execution Nuances**: Variability Index (`VI`), automatic ERG-locked indoor ride detection, planned duration completion %, 1st-vs-2nd half power/cadence/HR fade, discrete work-interval fade (`>=85% FTP` blocks), and 3-tier XSS / `W'bal` anaerobic signature.
    4. **Long-Term Goal Progress**: Macrocycle phase & strain-mix alignment, weekday-pace-adjusted weekly TSS trajectory with this ride's share %, FTP gap (`current → target`), upcoming event countdown, and 42-day power profile trends.
  - Added user-isolated `strava_activity_streams` SQLite cache table in [`database.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/database.py) and [`get_or_fetch_activity_streams()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/strava_service.py) for cached `time`/`watts`/`heartrate`/`cadence` telemetry.
  - Added the 2×2 `#debriefPillarsGrid` UI with semantic status pills, metric chips, and a weekly goal progress bar in [`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html), [`style.css`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/css/style.css) (`v=72`), and [`app.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) (`v=164`).
  - Added unit and integration tests covering ERG anti-circularity, personal EF/HRV baseline isolation, stream decoupling, interval fade, long-term goal progress, and Gemini 4-pillar synthesis in [`test_four_pillar_debrief.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/tests/test_four_pillar_debrief.py).

### Changed
- **Anti-Circular Gemini Coach Debrief & Cache Refresh**:
  - Upgraded [`call_gemini_coach_review()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/review_coach.py) to ingest all four pillars' telemetry, explicitly suppress rubber-stamp ERG praise, and return concise per-pillar coaching notes (`pillar_notes`) overlaid onto the 4-pillar cards.
  - Bumped `DEBRIEF_CACHE_VERSION` from `2` to `3` so previously cached debriefs automatically refresh to the new 4-pillar format, and ensured sticky cache hits retain lightweight `strava.recent_activities`.

## [2.24.1] - 2026-11-23
### Changed
- **Moved Forecast Accuracy Backtest Button to Settings**:
  - Removed `#btnOpenForecastAccuracy` from `#debriefTabOutlook` on the Daily Training page and placed it in a dedicated **3-Day Forecast Accuracy Backtest** card inside `#settingsModal` right below **Coaching Preferences & Weekly Schedule** ([`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html)).
  - Updated [`openForecastAccuracyModal()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) (`v=163`) to cleanly close `#settingsModal` before opening `#modalForecastAccuracy`.

## [2.24.0] - 2026-11-23
### Changed
- **Promoted Calibrated Hybrid 3-Branch + Personal Baseline Model to Live 3-Day Forecast**:
  - Added [`predict_3day_recovery_hybrid()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/review_coach.py) and `_load_athlete_recovery_baseline_context()` in [`review_coach.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/review_coach.py) and promoted it as the active live recovery engine in [`build_preference_aligned_outlook_days()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/review_coach.py).
  - Refined the `Heavy Load Today` and unlogged `>=13.5` strain branches to a calibrated `-10` to `-12` strain-scaled drop with a `36%` Yellow floor (eliminating false-Red zone flips while preserving full-rest `82%` rebounds, strain-gated `Standard` bias elimination, and personal 21-day baseline reversion on Days +2/+3).
  - Wired [`forecast_backtest_service.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/forecast_backtest_service.py) directly to [`predict_3day_recovery_hybrid()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/review_coach.py) as the single source of truth, promoting Active Live Hybrid metrics to the primary KPI strip while preserving Legacy 3-Branch v1 for side-by-side comparison in [`app.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) (`v=162`) and [`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html).

## [2.23.0] - 2026-11-23
### Changed
- **Calibrated Hybrid 3-Branch + Personal Baseline Shadow Candidate**:
  - Replaced the over-damped linear ridge candidate in [`forecast_backtest_service.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/forecast_backtest_service.py) with [`predict_hybrid_candidate_3day()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/forecast_backtest_service.py), keeping Day +1's nonlinear 3-branch step response while calibrating strain-scaled heavy drops (`-12` to `-19`, `30%` floor), full-rest rebounds (up to `82%` cap with mean-rebound floor from extreme lows), strain-gated `Standard` days (`<8.5` easy rebound, `8.5–13.4` neutral mean-pull, `>=13.5` unlogged strain dip), and personal 21-day baseline mean reversion + weekday load on Days +2 and +3.
  - Fixed `_generate_diagnostic_insights()` banner logic so Candidate comparisons accurately reflect both Day +1 and All-3d outcomes and use truthful wording (`reducing` vs. `increasing`) for bias and False-Green rate; updated the calibration strip in [`app.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) (`v=161`).

## [2.22.0] - 2026-11-23
### Added
- **Candidate Personalized Strain + HRV Recovery Model (Shadow Backtest)**:
  - Added a strictly leak-free walk-forward **Personalized Strain + HRV Mean-Reverting Candidate Model** inside [`forecast_backtest_service.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/forecast_backtest_service.py) using Bayesian-shrunk ridge regression toward sports-science priors (`_fit_prior_ridge`, `_predict_candidate_3day`), anchored to each athlete's rolling 21-day personal recovery mean, continuous WHOOP strain, cycling load duration, HRV vs. 14-day baseline, 2-day stacked strain, and weekday schedule propagation for Days +2 and +3 (leaving the live 3-day forecast untouched).
  - Updated `#modalForecastAccuracy` in [`app.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) (`v=160`) with a **Candidate vs. Current Head-to-Head Scorecard**, **Learned Personal Profile** strip, 3-line Day +1 chart (**Actual WHOOP** vs. **Candidate Model** vs. **Current Heuristic**), `D+1 Bias` column in the Models vs. Baselines table, Candidate MAE/Bias columns in the Regime Breakdown & Recent Predictions log, and a **Candidate / Current** Confusion Matrix toggle.
  - Clarified Red-day diagnostic messaging (Branch 1's 38% floor vs. Branches 2 & 3) and added strict zero-future-leakage and candidate metric tests in [`test_forecast_backtest.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/tests/test_forecast_backtest.py).

## [2.21.0] - 2026-11-23
### Added
- **3-Day WHOOP Recovery Forecast Backtest & Accuracy Analyzer**:
  - Extracted pure [`predict_3day_recovery_heuristic()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/review_coach.py) with identical 3-branch logic so live forecasts and backtests share a single source of truth with zero behavioral change.
  - Added [`run_recovery_forecast_backtest()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/forecast_backtest_service.py) to replay historical `whoop_metrics` and `strava_activities` walk-forward across Day +1, +2, and +3, computing MAE, RMSE, bias, WHOOP zone accuracy, Forecast Confirmation rate, workout intensity tier match, 3-branch delta audit, 3×3 zone confusion matrix, honest benchmark baselines (Rolling 7d Personal Mean, 50/50 Mean-Reversion, Persistence), and Pearson feature correlations.
  - Added paginated [`backfill_whoop_history()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/whoop_service.py) (up to 180 days) and `GET /api/review/forecast-accuracy` ([`review.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/review.py)) with strict multi-user isolation and guest privacy guard.
  - Added the **📊 Forecast Accuracy Backtest** button and interactive `#modalForecastAccuracy` report modal (KPI cards, diagnostic insights, Day +1 Predicted vs. Actual canvas chart, baseline & branch tables, confusion matrix, feature correlation bars, and recent prediction log) in [`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html) and [`app.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) (`v=159`).
  - Added unit and API integration test coverage across all 3 heuristic branches, multi-user isolation, and backtest metrics in [`test_forecast_backtest.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/tests/test_forecast_backtest.py).

## [2.20.0] - 2026-11-21
### Changed
- **Persistent Outdoor Route Cache, Incremental Sync & Fast Paginated Grid**:
  - Added persistent `outdoor_routes_cache` table in [`database.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/database.py) and [`sync_outdoor_routes_cache()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/workout_archive_service.py) so precomputed route summaries and SVG thumbnails are saved in `fitness.db` and only new Strava rides are processed incrementally.
  - Stripped heavy `map_points` arrays from `GET /api/workouts/archive` (~90% smaller payload) and added on-demand `GET /api/workouts/archive/outdoor/{ride_id}` ([`workouts.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/workouts.py)) to load GPS coordinates only when inspecting a route.
  - Added session caching across tab switches, a **🔄 Sync New** incremental check button (`?sync=true`), single delegated grid click handling, and **36-card pagination with Show More** in [`app.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) (`v=158`).

## [2.19.6] - 2026-11-21
### Fixed
- **Outdoor Route Inspect Button & Modal Stacking Context**:
  - Moved `#modalOutdoorRouteInspector` to the root level after `</main>` with `z-index: 9999` in [`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html) (`app.js?v=157`).
  - Added [`openOutdoorRouteInspectorById()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) with a direct `onclick` handler on every **🗺️ Inspect** button and wrapped Leaflet map initialization in `try/catch` so the modal always opens reliably.

## [2.19.5] - 2026-11-20
### Changed
- **Route Inspector Modal Pop-up (Preserves Scroll Position)**:
  - Converted the Outdoor **Route Inspector** into a modal pop-up (`#modalOutdoorRouteInspector` in [`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html), [`app.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) `v=156`) with an `×` close button (`#btnCloseOutdoorRouteModal`), backdrop click, and `Escape` key support so inspecting any route keeps your exact scroll position in the list.
  - Hid the right-hand indoor editor panel in **Outdoor Routes** mode so route cards span the full grid width.

## [2.19.4] - 2026-11-20
### Fixed
- **Outdoor Route Inspector Leaflet Map Container & Tile Layer**:
  - Added `#archiveOutdoorLeafletMap` inside `#archiveOutdoorMapWrap` (`display:block`) in [`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html) (`app.js?v=155`) and initialized `L.map` with `center`, `zoom`, and [`getTileLayerConfig()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) (matching Daily Training's Google Maps / terrain tiles) in [`openOutdoorRouteInspector()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js).

## [2.19.3] - 2026-11-20
### Fixed
- **Outdoor Route Terrain Filter, Inspect Scroll & Leaflet Map Background**:
  - Restored `archiveState.outdoorTerrain` filtering in [`renderArchiveGrid()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) (`app.js?v=154`) with on-the-fly `ft/mi` fallback so **Flat / Rolling / Hilly** pills filter immediately.
  - Updated [`openOutdoorRouteInspector()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) to render an interactive **Leaflet** map (`#archiveOutdoorLeafletMap` in [`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html)) with CartoDB Voyager street/terrain tiles and route polyline (falling back to SVG if no GPS points), and to expand & scroll the Route Inspector into view on mobile when tapping **🗺️ Inspect** or a route card.

## [2.19.2] - 2026-11-20
### Fixed
- **Outdoor Route Card Button & Settings Cleanup**:
  - Replaced the remaining **📡 Send to Garmin** button on outdoor route cards in [`renderArchiveGrid()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) (`app.js?v=153`) with **🟠 Open in Strava ↗** and removed `#settingsGarminCard` from [`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html).

## [2.19.1] - 2026-11-20
### Added
- **Flat / Rolling / Hilly Terrain Filter Pills**:
  - Added **⛰️ Terrain** preset pills (`All`, `Flat`, `Rolling`, `Hilly`) to the Outdoor Routes archive ([`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html), [`app.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) `v=152`).
  - Added `climbing_ft_per_mile`, `terrain_type` (`flat` `<30 ft/mi`, `rolling` `30–65 ft/mi`, `hilly` `>65 ft/mi`), and `terrain` filtering in [`get_archived_outdoor_routes()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/workout_archive_service.py) and [`GET /api/workouts/archive`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/workouts.py).

## [2.19.0] - 2026-11-20
### Changed
- **Open in Strava Workflow for Outdoor Routes (Replaces Shaky Garmin Login)**:
  - Replaced **📡 Send to Garmin** on outdoor route cards and in the Route Inspector ([`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html), [`app.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) `v=151`) with **🟠 Open in Strava ↗**, linking directly to `https://www.strava.com/activities/{id}` so you can create/star a Strava route (which syncs to Garmin automatically) while keeping **⬇️ .GPX** export in the Route Inspector.
  - Removed the Garmin Connect login card from Settings and the Garmin entry from the navbar Connections dropdown ([`dashboard.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/dashboard.py)).

## [2.18.6] - 2026-11-20
### Fixed
- **Restore `outdoor_routes` in `GET /api/workouts/archive`**:
  - Restored [`get_archived_outdoor_routes()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/workout_archive_service.py) call and `outdoor_routes` response field in [`get_workout_archive_and_library()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/workouts.py) (`GET /api/workouts/archive`), which was inadvertently dropped and caused the **Outdoor Routes** tab to always receive `outdoor_routes: undefined`.
  - Added HTTP endpoint regression test [`test_archive_http_endpoint_returns_outdoor_routes()`](file:///home/antigravity/adambperry-lgtm/PowerSync/tests/test_outdoor_archive_garmin.py).

## [2.18.5] - 2026-11-20
### Fixed
- **Outdoor Routes Strava Backfill Fallback & Cache-Busting**:
  - Updated [`get_archived_outdoor_routes()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/workout_archive_service.py) to fetch up to `200` Strava activities and trigger [`trigger_strava_full_backfill_async()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/strava_service.py) even when recent `strava_activities` rows are all indoor/Zwift rides.
  - Bumped `style.css?v=72` and `app.js?v=150` in [`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html) so mobile browsers immediately receive all `v2.18.x` updates, and added a **🔄 Sync Strava Routes** button in the Outdoor Routes empty state.

## [2.18.4] - 2026-11-20
### Fixed
- **Ride Debrief Normalized Power (NP) Labels & Coach Copy**:
  - Updated [`renderAiCoachTodayCard()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) and [`renderDebrief()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) (`app.js?v=150`) plus [`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html) to relabel the Ride Debrief power metric from **Avg Power** to **Norm. Power**, label the Full Debrief card as **NP vs Target** with `W NP` units, and tag multi-session breakdown pills with `W NP`.
  - Updated [`build_daily_review_and_outlook_local()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/review_coach.py) fallback debrief copy to report `{act_watts}W NP` instead of `{act_watts}W avg`, and updated [`call_gemini_coach_review()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/review_coach.py) so single-session, multi-session, and target wattage values are explicitly tagged `W NP` with a guardrail against calling NP "average power".
  - Bumped `DEBRIEF_CACHE_VERSION` in [`app/services/review_coach.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/review_coach.py) so previously cached debriefs auto-refresh with corrected NP wording, and split `today_completed_activity` power keys in [`app/services/coach_chat_service.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_chat_service.py) into `normalized_power_watts` and `avg_power_watts`.

## [2.18.3] - 2026-11-20
### Added
- **Garmin Connect in Connections Dropdown & Session Token Import**:
  - Added **Garmin** (`#badgeGarmin`) to the navbar **Connections Indicator Dropdown** ([`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html), [`dashboard.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/dashboard.py), [`app.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js)) so its live connection state appears alongside Whoop, Strava, Wyze, Apple Health, Zwift, and Gemini.
  - Added **Paste Garmin Session Token** (`token_data`) support to [`connect_garmin()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/garmin_service.py) and `#settingsGarminCard` with clear cloud-IP block diagnostics when Garmin SSO rejects logins from Railway's cloud IP.

## [2.18.2] - 2026-11-20
### Fixed
- **Outdoor Routes Archive `map: null` Crash & Auto-Sync Fallback**:
  - Fixed `AttributeError` in [`get_archived_outdoor_routes()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/workout_archive_service.py), [`get_candidate_outdoor_rides()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/outdoor_coach.py), and [`fetch_activity_gpx_data()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/garmin_service.py) when any Strava activity in `strava_activities` has `"map": null` in `raw_json` (which previously caused `/api/workouts/archive` to fail and show `0 OF 0 OUTDOOR ROUTES`).
  - Aligned outdoor route detection with [`is_cycling_sport()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/strain_model_service.py) / [`_is_indoor_ride()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/ride_history_service.py), added automatic Strava activity fetch if `strava_activities` is empty for the user, and triggered [`loadWorkoutArchive()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) when toggling to **Outdoor Routes** if empty.

## [2.18.1] - 2026-11-20
### Fixed
- **Outdoor Recommendation Inherits Today's Scheduled / Active Workout Duration**:
  - Updated [`generate_outdoor_recommendation()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/workouts.py) (`OutdoorRecommendRequest.duration_min: Optional[int] = None`), [`build_outdoor_ride_recommendation()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/outdoor_coach.py), and [`switchTrainingMode()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) so switching to **Outdoor Ride** inherits today's Coach-scheduled or active workout duration (e.g. `90 min`) instead of defaulting to `60 min`.

## [2.18.0] - 2026-11-20
### Added
- **Outdoor Routes in Workout Archive & Time/Distance Preset Search**:
  - Added an **Indoor Workouts | Outdoor Routes** pill toggle in `#viewArchiveContainer` ([`index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html), [`app.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js)) to keep indoor structured workouts and prior outdoor rides cleanly separated.
  - Added [`get_archived_outdoor_routes()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/workout_archive_service.py) querying all user-scoped outdoor rides from `strava_activities` with SVG route previews, duration, distance (mi/km), elevation gain (ft/m), NP, and TSS.
  - Added preset **Time** (`< 45m`, `45–75m`, `75–90m`, `90–120m`, `2h+`) and **Distance** (`< 15 mi`, `15–25 mi`, `25–40 mi`, `40–60 mi`, `60+ mi`) filter pills plus sorting (`Most Recent`, `Longest Time`, `Longest Distance`, `Most Climbing`).
- **1-Click Garmin Connect Course Push & GPX Export**:
  - Created [`app/services/garmin_service.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/garmin_service.py) using `garminconnect` with per-user session token persistence, optional 2FA/MFA support, high-resolution Strava GPS/altitude stream upgrade (with `summary_polyline` fallback), `.gpx` generation, and 1-click upload to **Garmin Connect Courses**.
  - Added Garmin Connect login card in Settings (`POST /api/settings/garmin/connect`, `POST /api/settings/garmin/disconnect`) and Route Inspector actions (`POST /api/workouts/archive/push-garmin`, `GET /api/workouts/archive/outdoor/{ride_id}/download-gpx`).

### Fixed
- **Outdoor Ride Recommendation Duration Range Matching**:
  - Updated [`get_candidate_outdoor_rides()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/outdoor_coach.py) to evaluate up to 300 historical outdoor rides (instead of 40) so older 90+ minute rides are never excluded.
  - Updated [`build_outdoor_ride_recommendation()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/outdoor_coach.py) to parse duration ranges (such as `75-90 minute`) and prioritize in-window rides over shorter out-of-window rides.

## [2.17.14] - 2026-11-20
### Fixed
- **Fueling Protocol Timeline & Packing Checklist Cleanup**:
  - Updated [`generate_fueling_plan()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/fueling_service.py) to fold short `<= 15`-minute tails (e.g. `63` min) into the previous hour instead of creating a tiny `Hour 2 (60–63 min)` card with a full hour of food.
  - Aligned all hour labels, `Min X–Y` / `Min Z` ride-clock timestamps, and item carbohydrate totals so every item sums to the hour's carb target.
  - Restricted `2x Electrolyte Salt Capsules` in the packing checklist to very hot and humid outdoor rides (`temp >= 82°F` & `humidity >= 60%`, or `temp >= 88°F`), and fixed singular/plural bottle, gel, and scoop labels.

## [2.17.13] - 2026-11-20
### Fixed
- **Clean Plain-Text `W'` Formatting & Anaerobic Battery Context**:
  - Updated [`build_system_prompt()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_chat_service.py), [`clean_model_output()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_chat_service.py), and [`formatCoachMarkdown()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) (`app.js?v=149`) to forbid and strip raw LaTeX wrappers like `$W'$` and `$W'_{bal}$` into plain text (`W'`, `W'bal`).
  - Clarified in the coach prompt that `w_prime_anaerobic_capacity_kj` (`20.0` kJ default) is a configured baseline setting so the coach doesn't assume an unusually large anaerobic battery on unrelated questions.

## [2.17.12] - 2026-11-20
### Changed
- **Gemini Latency & Model Tuning**:
  - Switched primary Coach Chat model in [`call_gemini_api()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_chat_service.py) and [`app/routers/chat.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/chat.py) to **`gemini-2.5-flash`** (with `gemini-3-flash-preview`, `gemini-flash-latest`, and `gemini-2.5-flash-lite` fallbacks), eliminating cold-start `ReadTimeout` stalls on `gemini-3.8-flash`.
  - Configured `thinkingConfig: {"thinkingBudget": 0}` on Gemini 2.5 / `gemini-flash-latest` models (with automatic HTTP 400 fallback) and `thinkingLevel: "low"` on Gemini 3 preview models.
  - Compacted athlete snapshot JSON, capped chat history window to 10 turns (1,200 chars/turn), and tuned `maxOutputTokens` to `2048` for fast 2–5s responses.

## [2.17.11] - 2026-11-20
### Fixed
- **Longer Duration Fallback & Gemini Timeout Resilience**:
  - Updated [`generate_sports_science_fallback_response()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_chat_service.py) duration adaptation so requests like `"go longer, 75-90 minutes today"` prescribe the requested duration (`75+` min) instead of the hardcoded `30–45` minute response.
  - Enabled `thinkingConfig: {"thinkingLevel": "low"}` on `gemini-3.8-flash` and lowered per-model timeout to `14s` in [`call_gemini_api()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_chat_service.py) so fallback models are reached well within the `40s` budget.

## [2.17.10] - 2026-11-20
### Changed
- **Plain-English Copy Throughout UI & AI Coach**:
  - Replaced `"telemetry"` with plain-English phrasing (`"training data"`, `"ride data"`, `"Ride Details"`, `"latest numbers"`, `"Reviewing your training data..."`) across [`app/static/index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html), [`app/static/js/app.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) (`v=148`), [`app/services/coach_chat_service.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_chat_service.py), and [`app/services/coach_tools.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_tools.py).

## [2.17.9] - 2026-11-20
### Fixed
- **`whoop_metrics` Column Name Fix in Plan Clear & Travel-Week Clear**:
  - Fixed `IndexError: No item with that key` in [`execute_clear_plan()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/plan_service.py) and [`execute_clear_travel_recovery_week()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/plan_service.py) by reading `hrv_rmssd` and `sleep_performance` (the actual `whoop_metrics` columns) instead of `hrv` and `sleep_score`.

## [2.17.8] - 2026-11-20
### Fixed
- **Prevent False Auto-Scheduled Workouts & Mistaken Travel/Recovery Week Activation**:
  - Tightened [`build_sports_science_action()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_chat_service.py), [`handle_coach_chat()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_chat_service.py), and [`parse_chat_schedule_directives()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/forecast_service.py) so casual questions, negations, and error/glitch reports no longer auto-schedule a 45-minute workout or activate `travel_recovery_week_active`.
  - Updated [`execute_clear_plan()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/plan_service.py) to respect the `is_recovery_week` flag instead of unconditionally setting `travel_recovery_week_active = True`.
- **Clear Travel & Recovery Week Tag Support**:
  - Added [`execute_clear_travel_recovery_week()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/plan_service.py), the `clear_travel_recovery_week` Gemini tool in [`app/services/coach_tools.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_tools.py), and chat/action routing in [`app/routers/chat.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/chat.py) so athletes can clear a mistaken Travel & Recovery Week tag via chat and immediately restore normal daily workouts and 3-day forecasts.
- **Coach Chat Timeout & HTTP Error Diagnostics**:
  - Reduced [`call_gemini_api()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_chat_service.py) overall deadline to `40s` (`20s` per request) and moved fallback conversation memory distillation into a background daemon thread so `/api/chat` never hits Railway's 60s proxy timeout.
  - Updated [`app/static/js/app.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) (`v=147`) to refresh the dashboard on `cleared_travel_week` and surface actual HTTP error details instead of the misleading `"Connection error contacting coach engine"` message.

## [2.17.7] - 2026-11-19
### Changed
- **Gemini `gemini-3.8-flash` Paid-Tier Upgrade**:
  - Upgraded primary Gemini model to **`gemini-3.8-flash`** across [`app/services/coach_chat_service.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_chat_service.py), [`app/routers/chat.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/chat.py), and [`app/services/review_coach.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/review_coach.py), with `gemini-flash-latest`, `gemini-3.1-pro-preview`, `gemini-3-flash-preview`, and `gemini-3.5-flash-lite` as fallbacks.

## [2.17.6] - 2026-11-19
### Fixed
- **Low-Thinking Latency & Multi-Model Error Trace**:
  - Set `thinkingConfig: {"thinkingLevel": "low"}` for `gemini-3-flash-preview` and `gemini-3.1-flash-lite` in [`call_gemini_api()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_chat_service.py) to eliminate 20s+ hidden thinking delays.
  - Raised per-request timeout to `35s` (`55s` overall deadline) and frontend `sendCoachMessage()` timeout to `65s` (`app.js?v=146` in [`app/static/index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html)).
  - Recorded errors across attempted models in `_LAST_GEMINI_ERROR_BY_USER` for clear diagnostics.

## [2.17.5] - 2026-11-19
### Fixed
- **Gemini `ReadTimeout` Budget Expansion**:
  - Increased [`call_gemini_api()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_chat_service.py) overall deadline from `32s` to `48s` (`22s` per HTTP request) and frontend `sendCoachMessage()` timeout from `45s` to `60s` (`app.js?v=145` in [`app/static/index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html)) so `gemini-3.1-flash-lite` has enough time to finish after earlier Flash fallbacks.

## [2.17.4] - 2026-11-19
### Fixed
- **Flash-Lite 500-RPD Fallback & Exact Error Diagnostics**:
  - Added `gemini-3.5-flash-lite` to `models_to_try` in [`call_gemini_api()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_chat_service.py) and removed the early `429` break so Free-Tier keys that exhaust the 20-RPD Flash quota still reach `gemini-3.5-flash-lite` and `gemini-3.1-flash-lite` (500 RPD).
  - Tracked per-user `_LAST_GEMINI_ERROR_BY_USER` and surfaced the exact HTTP status/error message in the offline fallback notice and [`POST /api/chat/test-connection`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/chat.py).

## [2.17.3] - 2026-11-19
### Fixed
- **AI Coach Chat Hang on "Analyzing telemetry..."**:
  - Added a 32-second overall deadline (`15s` per request) in [`call_gemini_api()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_chat_service.py), trimmed `models_to_try` to active Free-Tier Flash models, removed the slow `ListModels` fallback loop, and added early exit after 2 HTTP 429 rate-limit responses so chat never hangs for 100+ seconds.
  - Moved `maybe_update_conversation_memory()` to a background daemon thread in [`handle_coach_chat()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_chat_service.py).
  - Added a 45-second `AbortController` timeout and `!res.ok` check to `sendCoachMessage()` in [`app/static/js/app.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) (`app.js?v=144` in [`app/static/index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html)).

## [2.17.2] - 2026-11-19
### Fixed
- **AI Coach Tool-Calling Loop & Weekly Analysis Fallback**:
  - Fixed [`call_gemini_api()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_chat_service.py) exiting the tool-calling loop after `max_tool_turns = 3` without synthesizing a final text response when Gemini invoked tools across 3 turns (e.g. `"analyze my week so far"`). Increased `max_tool_turns` to `5` and omitted `tools` on the final turn to force synthesis.
  - Capped the `ListModels` fallback in [`call_gemini_api()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_chat_service.py) to 3 Flash models to avoid burning Free Tier RPM quotas.
  - Added a weekly training summary branch to [`generate_sports_science_fallback_response()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_chat_service.py) and a clear notice when Gemini falls back to offline telemetry mode.

## [2.17.1] - 2026-11-19
### Changed
- **Gemini `gemini-flash-latest` Default Model**:
  - Updated `_CACHED_WORKING_MODEL` and `models_to_try` in [`app/services/coach_chat_service.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_chat_service.py), [`app/routers/chat.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/chat.py), and [`app/services/review_coach.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/review_coach.py) to use `gemini-flash-latest` as the primary Gemini model while retaining `gemini-3.8-flash` and `gemini-3-flash-preview` as automatic fallbacks.

## [2.17.0] - 2026-11-19
### Added
- **Per-Connection Enable/Disable Toggles**:
  - Added user-scoped `enabled_connections` settings helpers (`CONNECTION_KEYS`, `get_enabled_connections()`, `set_enabled_connections()`) in [`app/database.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/database.py) and `POST /api/settings/connections/toggle` in [`app/routers/settings.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/settings.py).
  - Updated [`GET /api/dashboard`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/dashboard.py) to skip auto-syncing and querying disabled integrations (e.g., skipping Apple Health when Whoop is enabled, or skipping Whoop when Apple Health is enabled) and return `enabled` flags in `integrations`.
  - Added **Enabled** toggle switches to every integration card in Settings (`AI Coach Engine`, `Strava`, `Whoop`, `Wyze Smart Scale`, `Apple Health`, `Zwift`) in [`app/static/index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html), [`app/static/css/style.css`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/css/style.css?v=71), and [`app/static/js/app.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js?v=143).
  - Updated `renderIntegrations()` in [`app/static/js/app.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) so the top **Connections** dropdown and `X/Y` status badge only display and count **enabled** connections.

## [2.16.0] - 2026-11-18
### Added
- **Apple Health Integration (Auto-Export Webhook Push & Manual Entry)**:
  - Added user-scoped `apple_health_records` table in [`app/database.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/database.py) storing HRV (SDNN), Resting HR, Sleep duration/stages, Body Weight (`weight_lbs`, `weight_kg`), Body Fat %, VO2 Max, Active Energy, and Readiness Score.
  - Added [`app/services/apple_health_service.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/apple_health_service.py) and [`app/routers/apple_health.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/apple_health.py) supporting per-user personal Bearer webhook tokens (`POST /api/apple-health/ingest`), **Health Auto Export (iOS)** REST API JSON payloads, **Apple Shortcuts** flat JSON payloads, token rotation (`POST /api/apple-health/token/regenerate`), and manual biometric entry (`POST /api/apple-health/manual`).
  - Integrated Apple Health into [`GET /api/dashboard`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/dashboard.py) as an automatic Readiness & Recovery fallback when Whoop is not connected, and synced recorded body weight into the athlete profile.
  - Added the **Apple Health** card in Settings (`app/static/index.html`, `app/static/js/app.js?v=142`) and the top **Connections** dropdown (`#badgeAppleHealth`) with copyable Webhook URL & Bearer token, step-by-step iPhone setup guides for Health Auto Export and Apple Shortcuts, and an inline Manual Biometric Entry form.

## [2.15.5] - 2026-11-18
### Fixed
- **Wyze Connections Dropdown & Dashboard Summary Resolution**:
  - Fixed [`get_wyze_scale_summary()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/wyze_service.py) in [`app/services/wyze_service.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/wyze_service.py) to accept the `limit` parameter passed by [`GET /api/dashboard`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/dashboard.py) and [`compile_athlete_context()`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_chat_service.py) and include the structured `latest` object expected by the frontend (`#badgeWyze`, `#cardAthlete`, and `#wyzeScaleSummaryBox`). Previously, passing `limit=14` in `app/routers/dashboard.py` raised a `TypeError` caught by a fallback block that forced `integrations.wyze.connected = False` in the top Connections dropdown.
  - Updated [`POST /api/settings`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/settings.py) and [`GET /api/dashboard`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/dashboard.py) to automatically authenticate and sync with Wyze Cloud when all four Wyze credentials (`wyze_email`, `wyze_password`, `wyze_key_id`, `wyze_api_key`) are saved via **Save Settings**.

## [2.15.4] - 2026-11-18
### Removed
- **Recent Workouts (Strava) Card from Daily Training Tab**:
  - Removed the redundant `#cardRecentWorkouts` table and its collapsible/render logic from the Daily Training view (`app/static/index.html`, `app/static/js/app.js?v=141`, `app/static/css/style.css?v=70`), keeping workout and ride logs centralized in the dedicated **Ride History** tab.

## [2.15.3] - 2026-11-18
### Fixed
- **Ride Log & Heatmap Pop-Up Inspector Modal**:
  - Updated `#modalRideInspector` in `app/static/index.html` to use PowerSync's `.modal-overlay`, `.modal-dialog`, and `.modal-close` classes (instead of undefined `.modal-backdrop`/`.modal-card` classes) and toggled `.open` in `openRideInspectorModal()` / `closeRideInspectorModal()` (`app/static/js/app.js`) so clicking any ride in the Ride Log, Heatmap, Scatter Plot, or Breakthrough pills opens a centered overlay pop-up.
  - Bumped `app.js?v=140` in `app/static/index.html`.

## [2.15.2] - 2026-11-18
### Changed
- **Ride Log Distances in Miles**:
  - Updated `renderHistoryRideTable()` and `openRideInspectorModal()` in `app/static/js/app.js` to display ride distances in miles (`mi`) instead of kilometers (`km`), with a `0.621371` fallback for any previously cached IndexedDB entries.
  - Bumped `app.js?v=139` in `app/static/index.html`.

## [2.15.1] - 2026-11-18
### Changed
- **Sticky Daily Ride Debrief Caching**:
  - Updated `generate_ai_review_and_outlook()` in [`app/services/review_coach.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/review_coach.py) to persist the generated ride debrief in user-scoped `cached_daily_debrief` settings keyed by local calendar date and evaluated activity IDs (`today_iso|latest_id|day_activity_ids`), so reloading the tab returns the existing debrief immediately without re-analyzing the ride.
  - Cache automatically invalidates when a new activity is synced, when the local calendar date rolls over, or when explicitly regenerating via `POST /api/review/regenerate` (`force_refresh=True`) in [`app/routers/review.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/review.py).
  - Updated `loadDebrief()`, background Strava auto-sync, and `triggerDebriefAnalysis()` in [`app/static/js/app.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js) (`app.js?v=138`) to coalesce concurrent debrief requests, keep Ride Debrief sticky for the rest of the day, and automatically switch to Ride Debrief when a newly synced activity is detected.

## [2.15.0] - 2026-11-18
### Added
- **Wyze Smart Scale Cloud API Integration & Apple ID Setup Guide**:
  - Added [`app/services/wyze_service.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/wyze_service.py) implementing native Wyze Cloud authentication (`https://auth-prod.api.wyze.com/api/user/login` with triple-MD5 password hashing, Developer `Key ID` + `API Key`, token refresh, and optional RFC 6238 TOTP / 6-digit 2FA) and dual-service scale telemetry discovery across both Wyze Pluto (`Scale S`, `Scale X`, `Scale Ultra`, `BodyScan`) and Classic Scale (`JA.SC`, `JA.SC2`) services.
  - Added `wyze_scale_records` table (strictly scoped by `(user_id, id)`) in [`app/database.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/database.py) storing normalized weight (`weight_lbs`, `weight_kg`) and body composition (`body_fat_pct`, `body_water_pct`, `muscle_mass_lbs`/`kg`, `lean_body_mass_lbs`/`kg`, `bone_mass_lbs`/`kg`, `bmi`, `bmr`, `visceral_fat`, `metabolic_age`, `protein_pct`).
  - Added `POST /api/auth/wyze/connect`, `POST /api/auth/sync/wyze`, `GET /api/auth/wyze/records`, and `POST /api/auth/disconnect/wyze` in [`app/routers/auth.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/auth.py), plus automatic 15-minute dashboard sync in [`app/routers/dashboard.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/routers/dashboard.py).
  - Added the **⚖️ Wyze Smart Scale Integration** card in Settings ([`app/static/index.html`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/index.html), [`app/static/js/app.js`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/static/js/app.js)) including a collapsible **🍎 Apple ID Login Setup Guide** explaining how Apple Sign-In users set an API password on their Apple ID email and generate a Wyze Developer API key without affecting Apple Sign-In in the Wyze mobile app.
- **Dual-Unit Weight Architecture (`lbs` in UI, `W/kg` for Power References)**:
  - Added `get_athlete_weight_kg()`, `get_athlete_weight_lbs()`, `set_athlete_weight_kg()`, and `set_athlete_weight_lbs()` in [`app/database.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/database.py) and unified weight resolution across [`app/services/power_profile_service.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/power_profile_service.py), [`app/services/ride_history_service.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/ride_history_service.py), [`app/services/fueling_service.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/fueling_service.py), and [`app/services/coach_chat_service.py`](file:///home/antigravity/adambperry-lgtm/PowerSync/app/services/coach_chat_service.py).
  - Updated **Athlete Power Profile & Training Zones** (`#cardAthlete`), **Connections Dropdown** (`#badgeWyze`), and **Athlete Fitness Signature** in Settings to display weight in **`lbs`** alongside live **`W/kg`** power-to-weight ratios.

## [2.14.0] - 2026-11-18
### Added
- **Coach FTP Test Readiness & Timing Advisor**:
  - Added `app/services/ftp_test_service.py` (`evaluate_ftp_test_readiness`, `build_ftp_test_workout`, `record_ftp_test_result`) to analyze 4 physiological pillars: **Block Timing & Staleness**, **Progress / eFTP Breakthrough Signals**, **Whoop Physiological Readiness**, and **48h Fatigue Clearance** (`high_xss` & yesterday's TSS).
  - Scans Today + next 3 days against weekly schedule preferences and `coach_forecast_plan` to pinpoint the optimal test window and select the best protocol (**Coggan 20-Min Standard FTP Test** for 55m+ slots or **Progressive Ramp Test** for 35–45m weekday slots), with deferrals during event tapers (`<=7d`), deload weeks, or recent tests (`<14d`).
  - Added `GET /api/power/ftp-test-readiness` and `POST /api/power/ftp-test-record` in `app/routers/power.py`, included `ftp_test_readiness` in `GET /api/dashboard`, added `get_ftp_test_readiness` tool in `app/services/coach_tools.py`, and added FTP/Ramp test generation via `user_note` in `app/services/ai_coach.py`.
  - Added the **Coach FTP Test Readiness** panel in `cardAthlete` and the **Prime FTP Test Window** banner in Today's Training (`app/static/index.html`, `app/static/js/app.js?v=136`) with 1-click workout loading and result logging.

## [2.13.0] - 2026-11-18
### Added
- **Local IndexedDB Ride History Persistence & Incremental Refresh Sync**:
  - Added browser-side `IndexedDB` (`PowerSyncRideHistoryDB`) caching in `app/static/js/app.js` keyed by `user_id:range:env` so opening the **Ride History** tab or switching filters renders immediately from the local database without re-fetching.
  - Updated `GET /api/history/analytics` in `app/routers/history.py` with `sync=true` to incrementally pull newer Strava activities (`fetch_recent_strava_activities`) and Whoop metrics (`fetch_latest_whoop_metrics`) when clicking **↻ Refresh**, updating the local IndexedDB cache seamlessly.
  - Bumped `app.js?v=135` in `app/static/index.html`.

## [2.12.2] - 2026-11-18
### Fixed
- **Volume & Strain Distribution 3-Tier Strain Fix**:
  - Updated `app/services/ride_history_service.py` to read `low_xss`, `high_xss`, and `peak_xss` (instead of `low_strain`/`high_strain`/`peak_strain`) from `calculate_activity_strain()` and pass `max_watts` from `raw_json` so the **3-Tier Strain** toggle in **Volume & Strain Distribution** and the **Single-Ride Inspector** render actual Low/High/Peak mechanical strain.

## [2.12.1] - 2026-11-18
### Fixed
- **Google Maps Base Tiles for Ride History Heatmap & Inspector**:
  - Switched `renderHistoryHeatmap()` and `openRideInspectorModal()` in `app/static/js/app.js` from CartoDB tiles to PowerSync's existing `getTileLayerConfig()` Google Maps tile layer (`https://mt{s}.google.com/vt/lyrs=...`) so the Ride History heatmap and ride mini-map render without requiring an external Carto/map API key.
  - Bumped `app.js?v=134` in `app/static/index.html`.

## [2.12.0] - 2026-11-18
### Added
- **Ride History & Explorer Tab (4th Top-Level Navbar Tab)**:
  - Added `Ride History` (`#history`, `tabMainViewHistory`) to the main navbar switcher in `app/static/index.html`, `app/static/css/style.css`, and `app/static/js/app.js` with responsive mobile sizing.
  - Built `app/services/ride_history_service.py` and `app/routers/history.py` (`GET /api/history/analytics`, `GET /api/history/ride/{ride_id}`) strictly scoped by `user_id` with guest privacy protection.
  - **7 Baseline-Inspired Analytics Modules**: Period in Sport Recap, Range-Aware KPI Strip with prior-period deltas (`7D`, `30D`, `90D`, `YTD`, `1Y`, `All Time` + `All / Outdoor / Indoor` filters), Volume & 3-Tier Strain Distribution chart, Training Load & Readiness PMC (`CTL`/`ATL`/`TSB` with Whoop Recovery % overlay), Recovery × Performance Correlation Matrix & Efficiency Factor scatter plot, Mean Maximal Power (MMP) Curve & Breakthroughs, Leaflet Geographic "One Map" Ride Heatmap, and Searchable/Sortable Historical Ride Log with Single-Ride Inspector modal.
  - Bumped `app.js?v=133` in `app/static/index.html`.

## [2.11.14] - 2026-11-18
### Fixed
- **Outdoor Ride Briefing & Route Analysis Blank State**:
  - Updated `recommend_outdoor_ride()` in `app/services/outdoor_coach.py` to generate tailored `ai_rationale` and `coaching_tips` for all alternative route options (`alternatives`) as well as `primary_match`, plus added a client-side fallback in `selectOutdoorOption()` (`app/static/js/app.js`) so selecting Option 2, 3, or 4 never leaves **Ride Briefing • Route Analysis** blank.
- **Outdoor Ride Header & Route Map Thumbnail Cleanup**:
  - Restyled `.outdoor-header-thumb-card` (`🗺️ Route Map`) in `app/static/css/style.css` with a crisp white card surface (`#FFFFFF`), subtle border, and compact sizing, removed the redundant `▲ Collapse Tile` button from `#outdoorContainer` (`app/static/index.html`), and bumped `style.css?v=69` and `app.js?v=132`.

## [2.11.13] - 2026-11-18
### Fixed
- **Fueling Plan Preview Alignment**:
  - Updated `app/routers/workouts.py` (`_attach_fueling_preview`) to compute and attach `carbs_per_hour_g` via `generate_fueling_plan()` on every indoor workout option and outdoor route option returned by `/api/workouts/recommend`, `/api/workouts/current`, and `/api/workouts/outdoor-recommendation`.
  - Replaced hardcoded duration-only `carbPreview` approximations in `renderWorkoutOptions()` and `renderOutdoorOptions()` (`app/static/js/app.js`) with `formatCarbPreview()`, displaying the exact backend `carbs_per_hour_g` (with a matching fallback to `generate_fueling_plan()`'s Jeukendrup/ACSM brackets).
  - Bumped `app.js?v=131` in `app/static/index.html`.

## [2.11.12] - 2026-11-17
### Changed
- **Removed Redundant Top Bar on Workout Archive Tab**:
  - Updated `switchMainView()` in `app/static/js/app.js` to hide `.dashboard-toolbar` (`Workout Archive & Customizer`) when on the `archive` view, since both Archive & Customizer panels now have their own dedicated Collapse/Expand controls.
  - Bumped `app.js?v=130` in `app/static/index.html`.

## [2.11.11] - 2026-11-17
### Changed
- **Guaranteed Archiving for All Zwift Pushes**:
  - Audited and hardened all four Zwift push paths (`POST /api/workouts/push-intervals-icu`, `POST /api/workouts/archive/push-zwift`, `app/routers/chat.py`, and `send_workout_to_zwift` in `app/services/coach_tools.py`) so every workout pushed to Zwift is permanently archived under a date-scoped or custom `user_id`-isolated record in `workouts`.

## [2.11.10] - 2026-11-17
### Fixed
- **Workout Archive Duration Filter**:
  - Added an **All Durations** default option to `#archiveLibraryDuration` (labeled `Duration:`) and updated `renderArchiveGrid()` in `app/static/js/app.js` so selecting a specific duration (e.g. `45 min`) both scales Coach Library templates to that duration and filters archived workouts to match within ±5 minutes.
  - Bumped `app.js?v=129` in `app/static/index.html`.

## [2.11.9] - 2026-11-17
### Changed
- **Archive Cleanup (Removed Strava Auto-Import)**:
  - Removed the experimental `strava_activities` import from `get_archived_workouts()` in `app/services/workout_archive_service.py` and reverted the completed-ride badge in `app/static/js/app.js`, keeping the Archive focused cleanly on PowerSync structured/custom/scheduled workouts.
  - Preserved the `v2.11.7` date-scoping fix in `save_scheduled_workout()` so daily pushed workouts never overwrite each other going forward.

## [2.11.8] - 2026-11-17
### Fixed
- **Spiderweb Axis Click Popup on Initial Load**:
  - Assigned `currentSpiderwebData = data` inside `renderPowerSpiderweb()` in `app/static/js/app.js` so clicking any wattage number or vertex on initial dashboard load (before switching timeframe tabs) opens `#spiderwebAxisModal`.
  - Added `pointer-events="all"` to the SVG label hit target `<rect>` for reliable click/tap handling across all browsers, and bumped `app.js?v=128`.

## [2.11.7] - 2026-11-17
### Fixed
- **Workout Archive Preservation & Completed Ride History**:
  - Date-scoped transient daily workout IDs (`workout_primary`, `workout_alt_*`, `workout_custom_replaced`) inside `save_scheduled_workout()` (`app/database.py`) so pushing or modifying a workout on a new day never overwrites prior days' workouts in SQLite.
  - Updated `get_archived_workouts()` in `app/services/workout_archive_service.py` to also surface completed cycling rides from `strava_activities` with synthesized editable Warmup / Main / Cooldown intervals, Coggan NP/IF/TSS, and 3-tier XSS so past Zwift/Strava rides can be revisited, customized, saved, and re-pushed to Zwift.
  - Updated `renderArchiveGrid()` in `app/static/js/app.js` with `🚴 Completed` badges for synced rides and bumped `app.js?v=127` in `app/static/index.html`.

## [2.11.6] - 2026-11-17
### Changed
- **Strava 64-Bit Identifier & `id_str` Compatibility**:
  - Added `extract_strava_id()` in `app/services/strava_service.py` to prefer Strava's string `id_str` field over numeric `id` (with string fallback) for both Activities and Athletes, preparing for Strava's June 1, 2027 64-bit ID rollout without JavaScript IEEE-754 precision loss.
  - Updated `exchange_strava_code()` and `refresh_strava_token()` to normalize and preserve `athlete.id_str` inside `strava_tokens`.
  - Updated `_upsert_strava_activities()`, `app/services/coach_tools.py`, `app/services/outdoor_coach.py`, `app/services/review_coach.py`, `app/services/plan_service.py`, and `app/routers/dashboard.py` to consistently resolve and emit string IDs (`id_str` / `str(id)`).
  - Added unit tests in `tests/test_strava_64bit_ids.py` covering 64-bit activity and athlete IDs.

## [2.11.5] - 2026-11-17
### Changed
- **Workout Archive & Customizer Collapsible Panels**:
  - Removed the separate top-spanning header card (`#cardWorkoutArchiveHeader`) and unified the search bar, duration selector, filter pills, and workout grid inside a single collapsible **Workout Archive & Library** panel (`#cardWorkoutArchive`).
  - Added **Collapse / Expand** buttons (`#btnToggleArchiveLibrary` and `#btnToggleArchiveEditor`) to both the **Workout Archive & Library** panel and the **Workout Customizer** panel (`#archiveEditorPanel`), and wired them into the master `Collapse All` / `Expand All` toolbar toggle.
  - Bumped `app.js?v=126` in `app/static/index.html`.

## [2.11.4] - 2026-11-17
### Fixed
- **Workout Duration Pill Adjustment (`#durPillGroup`) Reverting to 45m**:
  - Updated `build_adaptive_workout_local()` and `build_workout_bundle()` in `app/services/ai_coach.py` (`has_explicit_duration` flag) so explicit duration pill selections (`0m Rest`, `30m`, `35m`, `45m`, `60m`, `75m`, `90m`) override the default 45-minute weekday entry in `coach_forecast_plan`, travel/rest day defaults, and completed-ride locks instead of snapping back to `45m`.
  - Added `rebuild_workout_for_duration()` in `app/services/workout_catalog.py` and updated `build_express_*` builders so primary, scheduled, and alternative workouts (`workout_alt_express`, `workout_alt_base`, `workout_alt_flush`) dynamically scale their interval blocks, titles, ZWO XML, and TSS to the exact selected duration.
  - Updated `POST /api/workouts/generate` in `app/routers/workouts.py` to scale and persist scheduled workouts (`save_scheduled_workout`) and update `coach_forecast_plan` when the user explicitly selects a new duration pill.
  - Fixed a missing `get_setting` import in `build_workout_bundle()` when generating `0m Rest` options and preserved `0` duration in `save_scheduled_workout()`.
  - Bumped `app.js?v=125` in `app/static/index.html`.

## [2.11.3] - 2026-11-16
### Fixed
- **iPhone 3-Tab View Switcher Clipping**:
  - Updated `.main-view-tabs-container` and `.main-view-tab-btn` inside `@media (max-width: 640px)` in `app/static/css/style.css` (`width: 100%`, `min-width: 0`, `font-size: 0.67rem`, compact padding/icon sizing) so all three tabs (**Daily Training**, **Long-Term Analysis**, **Workout Archive**) fit cleanly within 375px–430px iPhone viewports without clipping off either side.
  - Bumped `style.css?v=68` in `app/static/index.html`.

## [2.11.2] - 2026-11-16
### Removed
- **Monthly Mini-Spiderweb Cards**:
  - Removed `#spiderwebTimelineGrid` (all monthly mini-spiderweb cards) and the `.timeline-view-switcher` toggle buttons from `app/static/index.html`, keeping the clean 3-Line Power Duration Curve progression chart in `#timelineCurveChartWrap`.

## [2.11.1] - 2026-11-16
### Changed
- **Full-Width Power Spiderweb & Click-to-Inspect Popup**:
  - Removed the right-side phenotype and duration cards from `.spiderweb-main-layout` (`app/static/index.html`) and switched `.spiderweb-main-layout` to a single full-width column (`1fr`) with `.spiderweb-svg-wrapper` expanded up to `860px` (`app/static/css/style.css`) so the spiderweb graphic and numbers scale significantly larger.
  - Added click and keyboard handlers on all spiderweb axis numbers/labels and vertex dots (`renderSpiderwebSvg()` in `app/static/js/app.js`) that open `#spiderwebAxisModal` with full energy-system, period comparison, All-Time PR, benchmark ceiling, and active goal details.
  - Bumped `style.css?v=67` and `app.js?v=124` in `app/static/index.html`.

## [2.11.0] - 2026-11-16
### Added
- **All-Time Paginated Strava History Backfill & Background Sync**:
  - Added `sync_all_strava_activities()`, `get_strava_sync_status()`, and `trigger_strava_full_backfill_async()` in `app/services/strava_service.py` to paginate through `/athlete/activities?per_page=200&page=N` across an athlete's full Strava history, with per-user incremental sync watermarks (`strava_backfill_complete`, `strava_last_synced_epoch`), 401 token refresh, and 429 rate-limit handling.
  - Scheduled automatic background all-time backfill on Strava OAuth connection (`app/routers/auth.py`) and on first Power Spiderweb load for existing connected accounts (`app/services/power_profile_service.py`).
  - Added `POST /api/auth/sync/strava/full` and `GET /api/auth/sync/strava/status` endpoints in `app/routers/auth.py`.
  - Added a **🔄 Sync All-Time** button (`#btnSyncStravaFull`) in the Power Spiderweb header (`app/static/index.html`) with live progress polling and automatic Spiderweb refresh (`app/static/js/app.js`).
  - Bumped `app.js?v=123` in `app/static/index.html`.

## [2.10.2] - 2026-11-16
### Changed
- **Power Spiderweb Graphic & Label Readability**:
  - Widened the left radar panel in `.spiderweb-main-layout` (`minmax(420px, 1.15fr) 1fr`) and increased `.spiderweb-svg-wrapper` `max-width` to `600px` in `app/static/css/style.css`.
  - Expanded `#spiderwebSvg` `viewBox` to `0 0 600 455` in `app/static/index.html` and scaled up the radar radius (`110` → `142`), vertex markers, polygon stroke widths, percentage ring ticks (`9px` → `11px`), and axis wattage/W/kg/delta/goal labels (`8.5–11px` → `11–14px`) in `renderSpiderwebSvg()` (`app/static/js/app.js`).
  - Bumped cache-busting query strings (`style.css?v=66`, `app.js?v=122`) in `app/static/index.html`.

## [2.10.1] - 2026-11-15
### Fixed
- **Workout Archive Tab Visibility & Navbar Overflow**:
  - Removed the `max-width: 440px` cap on `.main-view-tabs-container` in `app/static/css/style.css` (which clipped the new **Workout Archive** tab behind the **Connections** button) and added a responsive wrap breakpoint (`@media (max-width: 1320px)`) so all three tabs stay cleanly visible on all desktop, laptop, and mobile viewports.
  - Bumped cache-busting query strings (`style.css?v=65`, `app.js?v=121`) in `app/static/index.html`.

## [2.10.0] - 2026-11-15
### Added
- **Workout Archive & Library Tab (`#tabMainViewArchive` / `#viewArchiveContainer`)**:
  - Added a dedicated third top-level navigation tab to browse all prior/saved workouts alongside the 19-workout structured Coach Library (Sweet Spot, Tempo, VO2 Max, Endurance Base, Express).
  - Supports live keyword search, category/zone filtering, library duration preview scaling (35–120 min), mini SVG power profile sparklines, and one-click Zwift push or deletion.
- **Interactive Workout Customizer & Coggan Metrics Engine (`app/services/workout_archive_service.py`)**:
  - Added an interactive interval editor with live high-DPI power profile canvas, Coggan NP / IF / TSS calculation, 3-tier XSS strain tracking, quick intensity scaling (`-10%` to `+10%`), duration reconciliation, step reordering/addition/deletion, `.zwo` export, and direct Zwift push via Intervals.icu.
  - Added backend endpoints `/api/workouts/archive`, `/api/workouts/archive/preview`, `/api/workouts/archive/save`, `/api/workouts/archive/{workout_id}`, `/api/workouts/archive/push-zwift`, and `/api/workouts/archive/download-zwo`.
- **AI Coach Agent Tools (`app/services/coach_tools.py`)**:
  - Added `search_workout_archive_and_library`, `customize_and_save_workout`, and `send_workout_to_zwift` Gemini function-calling tools so the AI Coach can search your archive/library, customize workouts, save them, and push them directly to Zwift from chat.

## [2.9.9] - 2026-11-15
### Fixed
- **Workout Option Card Active Badge Overlap**:
  - Added `padding-right: 4.6rem` and `flex-wrap: wrap` to `.workout-option-card.active .workout-option-badge` in `app/static/css/style.css` so long phenotype/target labels (e.g., `ROULEUR / TT SPECIALIST TARGET`) wrap cleanly without overlapping the `✓ Active` pill.

## [2.9.8] - 2026-11-15
### Fixed
- **Desktop 3-Column Telemetry Card Title Squeezing**:
  - Moved the status badges (`#whoopDateBadge`, `#formStatusBadge`, `#badgeCardGeminiStatus`) into `.card-header-left` alongside each card's title (matching `#powerSpiderwebHeader` and `#programCardHeader`), leaving only the `Collapse`/`Expand` button in `.card-header-actions`.
  - Prevents 3-column desktop cards (~310px wide) from squeezing `Strava Training Load (7 Days)` and `Ride Briefing` into 1-character-wide vertical text while keeping `Collapse` pinned top-right and eliminating dead space on both desktop and mobile.

## [2.9.7] - 2026-11-13
### Fixed
- **Long-Term Program & Spiderweb Mobile Header Grid**:
  - Replaced flex `display: contents` ordering on `#powerSpiderwebHeader` and `#programCardHeader` with a 2-column CSS Grid (`minmax(0, 1fr) auto`) on mobile, and grouped the 4 program action buttons in `.program-action-btns` as a clean 2x2 full-width row below the title/description so text is never squeezed into a narrow column.

## [2.9.6] - 2026-11-13
### Fixed
- **All-Time PRs Collapsed Summary Chip Accuracy**:
  - Fixed `renderPowerSpiderweb()` in `app/static/js/app.js` displaying the 30-day `current_watts` instead of `all_time_pr_watts` in the collapsed summary chips (`5s`, `5m`, `20m`) when the **All-Time PRs** tab is selected, which had made PRs appear lower than 90-day bests.
- **Long-Term Analysis Mobile Card Header Alignment**:
  - Hidden `#spiderwebTimeframeGroup` and `#cardProgram` action buttons when their parent cards are collapsed, aligned `.card-header-left` icons to the top, and pinned `Collapse`/`Expand` buttons to the top-right on mobile viewports.

## [2.9.5] - 2026-11-13
### Fixed
- **Mobile UI Tightening & Dead Space Elimination**:
  - Removed the redundant `Sync Whoop` button (`#btnSyncWhoop`) from the **Whoop Biometrics** card header and fixed `.telemetry-grid` header wrapping (`min-width: 0`, `flex-wrap: nowrap`) so **Whoop Biometrics**, **Strava Training Load (7 Days)**, and **Ride Debrief / Briefing** headers stay on a single compact row with zero dead space.
  - Fixed the **Connected Services** dropdown (`#connectionsDropdownMenu`) clipping off the left edge of narrow mobile viewports by anchoring it within the navbar bounds (`left: 0.75rem; right: 0.75rem;`).
  - Allowed `#coachCardPreHeading` (`.section-eyebrow`) to wrap cleanly without stranding separator dots, tightened card/container padding and gaps, and aligned `.workout-stage-header` so the Collapse/Expand button never wraps below collapsed summaries.

## [2.9.4] - 2026-11-13
### Fixed
- **Initial-Load Ride Debrief Persistence**:
  - Fixed `loadWorkout()` in `app/static/js/app.js` unconditionally setting `state.activeCoachView = "prescribed"` on initial page load, which had been overriding the automatic **Ride Debrief** view whenever a completed ride existed for today.
  - `loadWorkout()` now only switches `state.activeCoachView` to `"prescribed"` when the user explicitly requests a duration, intensity, or note adjustment.

## [2.9.3] - 2026-11-13
### Changed
- **Automatic Top-Right Ride Debrief Mode**:
  - Updated `renderAiCoachTodayCard()` in `app/static/js/app.js` so the top-right panel automatically switches from **Ride Briefing** to **Ride Debrief** once a ride has been detected for today (`isCompletedToday === true`), unless the athlete explicitly switches back to the Ride Briefing view.
  - Updated the card header (`#coachCardTitle`) dynamically between `"Ride Debrief"` and `"Ride Briefing"`, preserved the `"Full Debrief ↓"` jump link in debrief mode, and fixed Duration metric text color (`var(--text-primary)`) for crisp contrast in the light theme.

## [2.9.2] - 2026-11-13
### Fixed
- **Whole-Ride Normalized Power Target Alignment**:
  - Updated `resolve_day_prescribed_target` in `app/services/review_coach.py` via `_estimate_workout_np_and_work_pct()` to calculate the expected whole-ride Normalized Power (Coggan 30-second rolling NP) across **all** prescribed intervals (`Warmup`, `Cooldown`, `Ramp`, `SteadyState`, `Rest`, and `Repeats` blocks) instead of only averaging main work blocks.
  - Eliminates the systematic upward bias where "Power vs Target" showed a higher wattage than what an exact ERG ride actually produces once warmup, cooldown, and recovery valleys are included, while preserving the primary training zone label (e.g., `Zone 3 Tempo`, `VO2 Max`) from the work intervals.

## [2.9.1] - 2026-11-13
### Fixed
- **Exact Zwift & Intervals.icu Target Wattage Precision**:
  - Fixed 1-watt under-target drops (e.g., 200W prescribed in PowerSync appearing as 199W in Zwift) caused by Python banker's rounding (`round()`) vs. frontend `Math.round()`, Intervals.icu text-step integer `%` truncation, and stale cached `.zwo` / Intervals.icu payloads.
  - Updated `_calculate_zwo_power` in `app/services/zwift_service.py` to use half-up rounding (`math.floor(x + 0.5)`) matching `app.js` and a `+0.25W` compensation offset.
  - Updated `generate_intervals_icu_text` to emit precision-compensated 2-decimal percentages when athlete FTP is provided, and updated `push_to_intervals_icu` and `/api/workouts/download-zwo` to always regenerate `.zwo` and Intervals.icu text using the athlete's current FTP.

## [2.9.0] - 2026-11-13
### Added
- **Persistent AI Coach Conversation Memory**:
  - Added `coach_chat_messages` and `coach_conversation_memory` SQLite tables in `app/database.py`, strictly scoped by `user_id` for complete multi-user isolation.
  - Persists every athlete and AI coach message (including `proposed_action` cards, `executed_tools` pills, provider, and model metadata) across browser reloads, sessions, and devices.
  - Added automatic long-term memory distillation (`distill_conversation_memory` / `maybe_update_conversation_memory` in `app/services/coach_chat_service.py`) that summarizes older turns beyond the active 14-message context window into durable coaching notes (injuries, goals, schedule constraints, and preferences) and injects them into `build_system_prompt`.
  - Added `GET /api/chat/history`, `DELETE /api/chat/history`, and `DELETE /api/chat/memory` endpoints in `app/routers/chat.py`.
  - Updated the Coach Chat drawer (`app/static/js/app.js` and `app/static/index.html`) to automatically restore persisted conversation history on open, preserve long-term memory when clearing the visible chat transcript, and provide a `🧠` memory inspection/reset control.

## [2.8.0] - 2026-11-12
### Security & Privacy
- **Strict Multi-User Privacy & Unauthenticated Data Lockdown**:
  - Addressed critical data leakage where unauthenticated visitors or incognito sessions received private athlete data (Whoop biometrics, Strava rides, training plans, AI debriefs).
  - Enforced strict session boundaries: unauthenticated visitors (`usr_guest`) receive zero personal telemetry across all endpoints (`/api/dashboard`, `/api/workouts/*`, `/api/review/*`, `/api/power/*`, `/api/chat/*`).
  - Purged all `usr_guest` fallback queries that fell back to `usr_default` across all backend services (`review_coach`, `strava_service`, `plan_service`, `power_profile_service`, `coach_chat_service`, `forecast_service`).
  - Disabled anonymous auto-login: terminated frontend automated invocation of `/api/auth/primary-login` when visiting unauthenticated, and restricted primary login to explicitly authorized environments.

### Added
- **Unauthenticated Welcome & Sign-In Gate**:
  - Implemented modern `#unauthenticatedGate` portal displayed immediately to visitors not signed in.
  - Features clear security messaging, seamless Email sign-in, Google OAuth, and developer environment demo profile switching.
  - Automatically conceals private telemetry tiles, daily debriefs, workout prescription cards, spiderweb power envelopes, and toolbar actions until the athlete authenticates.

### Fixed
- **Cross-User Syncing & Cache Mirroring**:
  - Prevented guest sessions from duplicating Strava activities, Whoop biometrics, coach chat plans, or target training profiles into other user accounts.
  - Standardized ASGI test server host resolution (`testserver`) within production route guards.

---

## [2.7.2] - 2026-11-12
### Fixed
- **Spiderweb Active Goal & Target Planner Progress Synchronization**:
  - Eliminated the bug where the All-Time PRs spiderweb displayed `0% progress` despite the Target Changes & Goal Planner showing high completion (e.g. 96.8% readiness).
  - Resolved the mathematical flaw in `get_power_spiderweb_profile` where `all_time` set `prev_envelope` identical to `cur_envelope` (`cur_w == prev_w`), creating an artificial zero initial-to-remaining gap difference `((gap - gap) / gap = 0%)`.
  - Replaced the flawed period-delta formula with the unified continuous archetype readiness model, guaranteeing that `active_goal.progress_pct` on the spiderweb header banner perfectly matches `completion_pct` on the Target Changes & Goal Planner cards.
- **Continuous Archetype Readiness Metric**:
  - Evaluates athlete power against archetype envelope targets across all 5 durations (5s, 1m, 5m, 20m, 60m) with 2.5× weighting on phenotype signature axes and 1.0× on supporting axes.
  - Duration-specific goals evaluate current duration power directly against target wattage (`(cur_w / target_w) * 100.0`).
  - Removed artificial ceilings, allowing completed goals to properly indicate 100% achievement.
- **Active Goal Planner Badge Harmonization**:
  - Updated Target Planner phenotype cards so the active goal badge displays `🎯 Active Goal (${p.completion_pct}% Readiness • ${p.total_delta_watts}W gap)` or `🎯 Active Goal (100% Achieved)`, creating complete UI consistency.

---

## [2.7.1] - 2026-11-11
### Added
- **Canonical Coggan 7-Zone Power Ribbon**:
  - Implemented the full, standard Coggan 7-Zone Power System across the athlete dashboard and backend (`get_coggan_power_zones`):
    - **Zone 1 Active Recovery** (< 55% FTP, < 138W at 250W FTP)
    - **Zone 2 Endurance** (56–75% FTP, 140–188W)
    - **Zone 3 Tempo** (76–90% FTP, 190–225W)
    - **Zone 4 Lactate Threshold** (91–105% FTP, 228–262W)
    - **Zone 5 VO2 Max** (106–120% FTP, 265–300W)
    - **Zone 6 Anaerobic Capacity** (121–150% FTP, 302–375W)
    - **Zone 7 Neuromuscular Power** (> 150% FTP, > 375W up to Peak Sprint Power 1050W)
  - Added dedicated **Sweet Spot Sub-Zone Callout Banner** (88–94% FTP, 220–235W) properly framing Sweet Spot as the high-density aerobic bridge between upper Tempo (Z3) and lower Threshold (Z4).
  - Modernized `athlete-zones-preview-grid` with a responsive, color-coded 7-card grid with physiological focus descriptors, distinct theme border accents, and full light/dark mode support.
  - Updated the Live Workout Interface canvas legend and section breakdown classes to render all 7 Coggan zones plus Sweet Spot without truncation.

### Fixed
- **Missing Zone 3 and Threshold Power Gap (234–264W)**:
  - Eliminated the UI bug where the athlete power strip only displayed 3 zones (Z2, "Z4 Sweet Spot", and Z5), which mistakenly skipped Zone 3 Tempo entirely and created a 32-watt void between Sweet Spot (233W) and VO2 Max (265W).
- **Prescribed Ride Zone Fidelity Verification**:
  - Audited workout generation and Zwift `.zwo` export engines to confirm that all interval targets are derived directly from explicit percentages of athlete FTP ($P_{\text{target}} = \text{FTP} \times \%_{\text{target}}$) and $W'$, mathematically confirming that athlete prescribed workouts were never compromised by the incomplete 3-tile UI display.

---

## [2.7.0] - 2026-11-11
### Fixed
- **Physiological Monotonicity & Steady-State Interval Power Floor**:
  - Eliminated the backwards downward duration capping formula (`min(p_1m * 0.88, est_5m)`) that artificially degraded steady-state and ERG-mode trainer workouts lacking an all-out sprint (such as 14-minute blocks at 215W+) down to 163W at 1 minute and 143W at 5 minutes.
  - Enforced fundamental cycling physics and mathematical monotonicity ($P(5s) \ge P(30s) \ge P(1m) \ge P(5m) \ge P(20m) \ge P(60m)$): a shorter duration can never yield lower maximum power than a longer sustained duration.
  - Established empirical power floors anchored to normalized power ($NP$), average power, and interval lap telemetry: sustained efforts (e.g. 14 minutes at 215W+) now correctly propagate to all shorter durations ($5m \ge 215\text{W}$, $1m \ge 225\text{W}$, $30s \ge 235\text{W}$, $5s \ge 245\text{W}$).

---

## [2.6.9] - 2026-11-11
### Fixed
- **Ride Count Consistency in Mini-Spiderwebs**:
  - Eliminated contradictory ride counts on monthly timeline cards where the header previously reported total mixed workouts while the footer reported cycling rides (e.g. November showing "6 rides" in header and "1 rides" in footer; October showing "26 rides" and "25 rides").
  - Synchronized header and footer to display canonical cycling ride counts (`X rides · Y.Zh`), clearly distinguishing non-cycling sessions as `+N cross` without inflating the ride count.
- **Indoor Cycling Classification & Power Telemetry**:
  - Enhanced `is_cycling_sport` to properly identify indoor cycling sessions, smart trainer workouts, and virtual rides that Strava/Garmin/Wahoo categorize as generic "Workout" or "IndoorCycling".
  - Incorporated power meter telemetry validation: activities with recorded mechanical power (`average_watts > 0`, `weighted_average_watts > 0`, `kilojoules > 0`, or `device_watts: True`) that are not explicitly non-cycling (run, swim, walk, gym) are accurately classified as cycling rides.
  - Refined non-cycling keyword matching with word-boundary regex to prevent false negatives on cycling titles.
- **Interval Block Peak Power Extraction**:
  - Enhanced `calculate_activity_peak_powers` to analyze sustained interval blocks (e.g. 10–25 minute efforts such as 3x14m @ 215W+), ensuring intervals accurately populate 5m VO2 Max and 20m Threshold power envelopes.
- **Live Strava Auto-Sync on Spiderweb Access**:
  - Added auto-sync check to `get_power_spiderweb_profile` ensuring newly completed Strava/Zwift rides are ingested and analyzed immediately when opening the Power Spiderweb.

---

## [2.6.8] - 2026-11-11
### Fixed
- **Mini-Spiderweb Text Bubble Overflow & Format Redesign**:
  - Resolved horizontal border overflow where narrow card containers caused 2-column duration wattage pills to spill outside the card border.
  - Redesigned monthly timeline cards with a balanced vertical hierarchy:
    - **Hero Mini-Spiderweb Centerpiece**: Dedicated centered 105px radar canvas (`viewBox="0 0 160 110"`) featuring 5 labeled duration spokes (`5s`, `1m`, `5m`, `20m`, `60m`), concentric capacity guide rings, monthly power polygon, and interactive vertex node tooltips.
    - **Full-Width 5-Column Power Strip (`.timeline-power-strip`)**: Positioned cleanly below the radar, displaying all 5 durations in a structured grid with stacked duration labels and bold wattage values that strictly respect card boundaries.
    - **Robust Container Clipping**: Applied `overflow: hidden`, `min-width: 0`, and `box-sizing: border-box` to `.spiderweb-timeline-card` and inner cells to guarantee zero border overflow across all screen resolutions and zoom levels.

---

## [2.6.7] - 2026-11-11
### Added
- **Visual 3-Line Power Duration Curve (PDC) Progression Chart**:
  - Transformed the Power Spiderweb "Power Curve Progress Over Time" section from text numbers into an interactive, multi-series Power Duration Curve chart (`#powerCurveTimelineSvg`).
  - Renders 3 distinct physiological power curves across 5 key benchmark durations (`5s`, `1m`, `5m`, `20m`, `60m`):
    - **Current Period**: Cobalt Blue (`#0052FF`) curve with gradient area shading and prominent peak wattage callouts.
    - **Previous Period**: Slate Purple (`#8B5CF6`) dashed comparison curve showing macrocycle adaptation trajectory.
    - **All-Time PR / Target Envelope**: Speed Orange (`#FF5E00`) benchmark ceiling illustrating headroom to career bests and target envelope.
  - Native inline SVG rendering with wattage grid lines, duration labels, and full dark / Speed & Summit light theme support.
- **Monthly Mini-Spiderweb Snapshots (Compact Phenotype Radars)**:
  - Rendered native 5-axis SVG mini-radar charts inside each monthly card, normalizing peak power across durations to visually expose phenotypic shape changes over time.
  - Redesigned monthly cards pairing mini-spiderweb polygons with duration wattage pills, total cycling hours, workout counts, and cumulative TSS.
- **Interactive Timeline View Switcher**:
  - Added a dedicated view toggle bar (`.timeline-view-switcher`) allowing athletes to toggle between:
    - `📊 All`: Combined 3-line PDC curve and monthly mini-spiderwebs.
    - `📈 3-Line Curve`: Focused multi-period power duration curve comparison.
    - `🕸️ Mini-Spiderwebs`: Compact monthly phenotype radar cards.

---

## [2.6.6] - 2026-11-11
### Added
- **Rider Type Change Macrocycle Reset Confirmation**:
  - Prompt athlete confirmation before resetting the periodization macrocycle block upon rider type or target changes across the Fitness Profile Target Planner and Settings modal.
  - Granular Choice: Clicking 'OK' resets the block timeline to Week 1 (Base Phase, 8-week adaptation cycle); clicking 'Cancel' adopts the new rider type / target envelope while preserving the existing macrocycle block schedule without disruption.
  - Added `reset_block` parameter support to `POST /api/power/spiderweb/goal` and `POST /api/settings`.

---

## [2.6.5] - 2026-11-11
### Added
- **Macrocycle Block Timeline Reset on Goal Activation**:
  - Automatically resets the periodization macrocycle block timeline to Week 1 (`Base Phase`, 8-week / 56-day duration) whenever an athlete selects or updates a Rider Type or Spiderweb Goal absent a specific scheduled event.
  - Eliminated trailing block expiration where newly activated training goals inherited countdowns from prior expired blocks (e.g. 8 days remaining).
  - Added 1-click **🔄 Reset Block** action button (`#btnResetProgramBlock`) in the Long-Term Program card and `POST /api/program/reset-block` endpoint to allow manual macrocycle recalibration at any time.
  - Enhanced `update_program_goal` to automatically recalculate start and target dates for phenotype blocks.

---

## [2.6.4] - 2026-11-11
### Added
- **Unified Rider Type Target Envelope & Periodization Integration**:
  - Elevated all 6 Rider Types (`PURSUITER`, `CLIMBER`, `ROULEUR`, `PUNCHEUR`, `SPRINTER`, `ALL_ROUNDER`) to first-class goal definitions across the Long-Term Goal Setting engine and Settings modal.
  - Introduced bidirectional synchronization between the Power Spiderweb / Fitness Profile Target Planner and the Long-Term Fitness Goal & Periodization card (`#cardProgram`).
  - Added visible 5-axis target envelope chip display in the Long-Term Program card (`#programEnvelopeStrip`), surfacing target wattages across all durations (`5s`, `1m`, `5m`, `20m`, `60m`).
  - Implemented `update_program_goal` service function to seamlessly synchronize rider types, weekly load baselines, and spiderweb envelopes.

### Changed
- **Phenotype Adaptation Macrocycle Absent a Specific Event**:
  - Resolved conflict between the target planner and the macrocycle card: when no specific race/event is scheduled, the macrocycle transitions from arbitrary event taper into a structured 4-phase **Phenotype Adaptation & Specialization Macrocycle**:
    1. Base Phase (Aerobic Base & Muscular Durability)
    2. Build Phase (Threshold & Progressive Power Density)
    3. Specialty Phase (Signature Weapon Development for target Rider Type)
    4. Mastery & Benchmark Test (`4. Mastery & Test`: 5-Axis Target Envelope Testing & Breakthrough Validation).
  - When an event is scheduled (via `target_plans`), the macrocycle automatically pivots Phase 4 to `4. Taper & Fresh` with race openers and freshness priming.
  - Dynamically drives long-term Target FTP from the spiderweb 20-minute target (`max(current_ftp + 5, round(target_envelope['20m'] * 0.95))`) rather than static legacy offsets.

---

## [2.6.3] - 2026-11-11
### Fixed
- **Scientific Coggan Elite Benchmark Ceiling Calibration**:
  - Replaced legacy artificial benchmark caps (e.g. 60m capped at `0.96 * FTP` / 240W, 20m at `1.08 * FTP` / 260W) with genuine Coggan Category 1 / Elite physiological W/kg standards scaled by athlete body mass (`5s: 20.5 W/kg`, `1m: 9.6 W/kg`, `5m: 6.1 W/kg`, `20m: 5.0 W/kg`, `60m: 4.6 W/kg`).
  - Enforced dynamic physiological boundary protections: benchmark ceilings and Tier 3 targets (`calculate_spiderweb_target_changes`) now dynamically evaluate against athlete current bests and all-time PRs (`max(coggan_elite, cur_watts * 1.15, all_time_pr * 1.10)`).
  - Guaranteed monotonic progression across duration target tiers (`Current Best < Tier 1 (+5%) < Tier 2 (+10%) < Tier 3 Benchmark Ceiling`), eliminating inverted targets where Tier 3 displayed lower wattages than current bests.
  - Aligned Tier 3 duration planner cards in `app/static/js/app.js` with crisp, accessible high-contrast styling (`#7C3AED` accent pill and wattage readout).

---

## [2.6.2] - 2026-11-11
### Changed
- **Long-Term Fitness Goal & Periodization Color Palette Alignment**:
  - Aligned `.program-card` / `#cardProgram` with the modern Speed & Summit light palette (`#F4F7FA` card background, `#DCE4EE` borders, soft `rgba(17, 22, 37, 0.035)` elevation), eliminating dark navy backgrounds and high-contrast color clashes.
  - Replaced legacy dark phase badges (`color: #c4b5fd`, dark purple background) with crisp high-contrast cobalt blue accents (`background: rgba(0, 82, 255, 0.08)`, `color: #0052FF`, `border: 1px solid rgba(0, 82, 255, 0.22)`).
  - Modernized the Macrocycle Periodization timeline track with clean `#E2E8F0` tracks and a cohesive Speed & Summit gradient fill (`linear-gradient(90deg, #0052FF 0%, #00C896 60%, #FF5E00 100%)`).
  - Restyled program stat boxes (`.program-stat-box`) with clean white backgrounds (`#FFFFFF`) and dedicated `.program-stat-box-target` styling for the Target FTP metric (subtle `#FF5E00` accent border, soft orange wash, and bright Speed Orange wattage value).
  - Updated timeline phase column states and info typography for optimal contrast and readability across light theme modes.

---

## [2.6.1] - 2026-11-11
### Added
- **Cross-Training Physiological Load Analysis**:
  - Implemented `is_cycling_sport` helper classifying activities into cycling vs. cross-training disciplines (running, swimming, weight training, rowing, hiking, etc.).
  - Added dedicated cross-training strain evaluation in `calculate_activity_strain`: converts cardiovascular load (Strava Relative Effort / Suffer Score, heart rate intensity, duration) into aerobic training strain (Low XSS and Total XSS) and systemic fatigue.
  - Sparing Cycling $W'$: Cross-training activities accurately accumulate training load and fatigue without depleting cycling-specific pedal $W'$ balance or triggering false sprint/glycolytic depletion warnings.

### Fixed
- **Cycling Power Telemetry Isolation & PR Breakthrough Protection**:
  - Strictly blocked non-cycling power telemetry (e.g. Stryd/Garmin running watts, gym power meter outputs) from cycling fitness assessment and analytics.
  - Refined `calculate_activity_peak_powers()` to immediately return 0W across all durations for non-cycling activities.
  - Filtered `get_power_spiderweb_profile()` so that the 5-axis power radar envelope, monthly timeline power bars, and Coggan phenotype classification are calculated strictly from cycling activities.
  - Guaranteed that PR Breakthroughs in the Breakthroughs feed (`recent_breakthroughs`) only scan authentic cycling rides, preventing non-cycling workouts (like runs or gym sessions) from logging cycling power PRs.
  - Updated Sports Science Debrief (`build_daily_review_and_outlook_local`) so cross-training days provide holistic conditioning debriefs without comparing running or gym watts against cycling FTP.

---

## [2.6.0] - 2026-11-11
### Added
- **Unified Multi-Axis Coggan Phenotype Profiling Engine**:
  - Replaced the order-dependent `if/elif` waterfall with a scientific, multi-axis power profile classification model (`classify_athlete_phenotype`).
  - Evaluates relative energy system strengths across all 5 durations (5s sprint, 1m glycolytic, 5m VO2 Max, 20m threshold, 60m stamina) against Coggan power profiling principles, preventing premature cascade trapping (e.g. labeling an athlete as Puncheur when their true physiological strength is Pursuiter or All-Rounder).
  - Evaluates standard deviation and spread across normalized energy systems to identify true All-Rounder equilibrium vs. specialist dominance.
  - Returns continuous phenotype affinity scores and readiness percentages (0–100%) for all archetypes.

### Changed
- **Transformation Target Overload & 0W Gap Elimination**:
  - Eliminated the defect where transformation goals into existing capabilities generated a 0W gap and marked goals as 100% achieved immediately.
  - Implemented progressive adaptation overload (+5% stimulus on archetype signature axes when current fitness is already at or near baseline) so transformation goals always provide real, actionable training stimuli.
  - Updated transformation cards in the UI (`renderPlannerPhenotypeView`) to display `🎯 Current Classification (X% Match)` for the active archetype and clear progressive readiness for transformation goals.

### Fixed
- **Physiological Duration Gating & Activity Peak Power Accuracy**:
  - Refined `calculate_activity_peak_powers()` to enforce strict minimum moving times (e.g. 20m and 60m require genuine ride durations of at least 15m and 50m respectively), preventing artificial peak power generation on short rides.
  - Integrated power meter `device_watts`, `max_watts` adherence, and interval lap / segment peak extraction from activity telemetry.
  - Replaced uncalibrated all-out sprint assumptions with intensity-modulated Morton CP / $W'$ contribution.

---

## [2.5.7] - 2026-11-11
### Removed
- **Directeur Sportif Static In-Ride Pacing Bottom Sheet**:
  - Removed the simulated in-ride pacing bottom sheet (`#dsCoachingBottomSheet`, *"DIRECTEUR SPORTIVE • LIVE PACING INSIGHT"*) from the indoor workout stage. Since in-ride telemetry is not live during pre-ride planning and prescription, the static alert ("burning matches early...") was non-functional and confusing.
  - Cleaned up bottom sheet DOM elements, event listeners in `app/static/js/app.js`, and associated CSS rules from `app/static/css/style.css`.

---

## [2.5.6] - 2026-11-11
### Fixed
- **Debrief Workout Timeline Accuracy & Past Session Attribution**:
  - Corrected temporal attribution in the Sports-Science Assessment debrief so older workouts (e.g. from several days ago or last week) are never falsely described as "yesterday" or linked as immediate day-after causes of today's Whoop recovery score.
  - Enforced strict timeline directives in `call_gemini_coach_review` (`app/services/review_coach.py`), explicitly separating today's baseline recovery from past session dates (e.g. Wednesday, Nov 4 / 6 Days Ago) and forbidding "yesterday" hallucination when reviewing older sessions.
  - Implemented automated timeline post-processing to replace any hallucinated "yesterday" phrases in coach debriefs with accurate date and relative day labels.
  - Enhanced debrief activity metadata and subtitles in `app/static/js/app.js` to format friendly date displays (e.g. "Wednesday, Nov 4 (6 Days Ago)") for single and multi-session historical reviews.

---

## [2.5.5] - 2026-11-11
### Changed
- **Renamed "AI Race Briefing" to "Ride Briefing"**:
  - Updated the top telemetry directive card title (`#coachCardTitle`), tooltip and accessible labels from "AI Race Briefing" to "Ride Briefing" across the dashboard.
  - Updated pre-ride briefing banner headers in both the Indoor Structured Workout view and Outdoor Route Match preview from "AI Race Briefing" to "Ride Briefing".

---

## [2.5.4] - 2026-11-11
### Fixed
- **Telemetry Card Header Layout & Overlap Prevention**:
  - Enforced `flex-wrap: nowrap` on `.card-header-left` so card icons and titles are never severed across different lines.
  - Implemented resilient `.telemetry-grid .card-title` font sizing (`0.92rem !important`) and min-width boundaries on the title box, preventing titles like "Strava Training Load (7 Days)" from being crushed down into narrow vertical stacks.
  - Styled `.card-header-actions` to wrap cleanly to line 2 on narrow containers without overlapping or invading the title boundaries.
  - Added text-overflow protection and ellipsis clipping (`max-width: 170px`) with full-title hover tooltips for long status badges such as `Supercompensated / Fresh`.
- **AI Race Briefing Narrative Overflow & Footer Collision Fix**:
  - Replaced unconstrained `max-height: 85px` on `.telemetry-grid #coachCardNarrative` with `overflow-y: auto`, `box-sizing: border-box`, and a discrete 4px custom scrollbar. Long coach directives (such as detailed forward forecast confirmations) scroll smoothly inside the white narrative bubble without overflowing onto footer jump links or buttons.
  - Standardized `.coach-card-footer` and `#coachCardFooterSubtext` with flexible text truncation and ellipsis handling to prevent coach badges from colliding with action links.

---

## [2.5.3] - 2026-11-11
### Changed
- **Default Opening Tab Set to "Daily Training" View**:
  - Updated `initMainViewSwitcher()` in `app/static/js/app.js` so the dashboard always opens on the **Daily Training (`daily`)** tab by default on page load or refresh, rather than restoring a previously cached `analysis` tab from `localStorage` or `#analysis` URL hash.

---

## [2.5.2] - 2026-11-11
### Changed
- **Restored "PowerSync" Application Name**:
  - Changed the application brand name back to **PowerSync** across the top navigation bar, page title, PWA metadata, Coach Chat drawer, modals, version footer, and local launcher files (`PowerSync.html` and `AeroSync.html`), while retaining the "Speed & Summit" UI design system and typography.

---

## [2.5.1] - 2026-11-10
### Fixed & Improved
- **iPhone & Mobile Viewport Formatting & Responsive Layout**:
  - Fixed a duplicated CSS rule and stray closing brace inside `@media (max-width: 768px)` in `app/static/css/style.css` that prematurely closed the mobile media query and caused 3-column desktop grid rules to leak onto narrow iPhone screens.
  - Compacted the top `.navbar` on iPhone screens (`<= 600px`) into a sleek 2-row header: `.brand` and compact icon/badge `.nav-actions` on Row 1, and the full-width `Daily Training` / `Long-Term Analysis` view switcher on Row 2.
  - Configured `.telemetry-grid` (Whoop Recovery, Strava Load, AI Race Briefing) to stack cleanly as full-width cards on iPhone viewports (`<= 600px`), and updated 3-tab `.mode-tabs` (`#debriefTabGroup` and `#planSourceTabs`) to render in a balanced 3-column grid instead of wrapping an orphaned 3rd tab onto a second row.
  - Embedded the **Dynamic Coaching Bottom Sheet (`#dsCoachingBottomSheet`)** directly inside the Live Workout Interface beneath the power zone canvas so it never collides with the floating Coach Chat FAB on mobile screens, complete with animated 4-bar Cobalt-to-Orange wave indicators.
- **Mobile Coach Chat & 3-Tier Strain Light-Theme Contrast**:
  - Replaced hardcoded dark-mode `!important` mobile backgrounds in `.coach-chat-header`, `.coach-chat-input-bar`, `.pull-to-reload-content`, and `.chat-workout-action-card` with Ice Frost (`#F4F7FA`) and Pure White (`#FFFFFF`) surfaces and Midnight Carbon (`#111625`) text, and styled user chat bubbles in Electric Cobalt Blue (`#0052FF`) with crisp white text.
  - Updated 3-Tier Strain (`.strain-total-badge`, `.strain-tier-val`) and $W'$ Anaerobic Battery labels (`.battery-meter-label`) from white (`#fff`) to Midnight Carbon (`#111625`) and Electric Cobalt Blue (`#0052FF`) for full legibility on light card backgrounds.

---

## [2.5.0] - 2026-11-10
### Changed & Added
- **VeloMetrics AI Brand Identity & Value Proposition**:
  - Rebranded the application UI to **VeloMetrics AI** with the brand essence *"Data-driven training meets human passion. Your personalized AI coach for every pedal stroke."*
- **"Speed & Summit" High-Contrast Color Palette**:
  - Transitioned the dashboard to a crisp, high-tech light-first palette: **Pure White (`#FFFFFF`)** primary background, **Ice Frost (`#F4F7FA`)** card and activity containers, **Electric Cobalt Blue (`#0052FF`)** primary brand/navigation and active metrics, **Sunset Orange (`#FF5E00`)** high-energy calls-to-action and peak power alerts, **Midnight Carbon (`#111625`)** headers and key metrics, **Slate Gray (`#64748B`)** secondary labels/units, and **Mint Teal (`#00C896`)** recovery and goal completion indicators.
- **Geometric Typography & Custom Cycling Iconography**:
  - Paired **Outfit** (`Bold`/`Black` weights) for headlines and big wattage/telemetry readouts with **Inter** (`Regular`/`Medium` weights) for high-legibility body copy and dense post-ride analytics.
  - Added custom SVG iconography combining crisp, rounded line icons for navigation with solid Sunset Orange (`#FF5E00`) lightning bolt accents, cadence dials, wattage meters, elevation profiles, and an AI wave pulse icon.
- **Directeur Sportif (DS) AI UI Elements & Live Workout Interface**:
  - Added pulsing dual-tone gradient rings (`#0052FF` fading into `#FF5E00`) around live coaching insights and AI avatars.
  - Styled pre-ride AI **"Race Briefing" Cards** on an Ice Frost (`#F4F7FA`) surface with a subtle Electric Cobalt Blue (`#0052FF`) border and Sunset Orange (`#FF5E00`) highlights on Target FTP and interval wattage targets.
  - Updated live workout interval bars to transition smoothly from cool blue (Recovery/Endurance) to Sunset Orange (Sweet Spot/Threshold/VO2 Max) and added a sleek Dynamic Coaching Bottom Sheet (`"AI Coach: You're burning matches early. Ease back 15 watts on this climb to save legs for the final interval."`).

---

## [2.4.5] - 2026-11-10
### Fixed & Security Hardening
- **Settings Route Authentication Enforcement (`/api/settings`)**:
  - Placed `/api/settings` and all `/api/settings/coaching-preferences*` endpoints behind mandatory session authentication (`require_authenticated_user`), returning `HTTP 401 Unauthorized` (`WWW-Authenticate: Bearer`) to unauthenticated requests.
  - Eliminated exposure of masked API key substrings (`gemini_api_key_masked`, `google_maps_api_key_masked`, `intervals_icu_api_key_masked`) and raw OAuth client IDs (`strava_client_id`, `whoop_client_id`, `google_client_id`) from `/api/settings` and `/api/auth/google/status` responses, returning only boolean configuration flags.
  - Prevented `get_all_settings()` from populating global environment fallback secrets (`GLOBAL_ENV_KEYS`) when queried under unauthenticated guest contexts (`usr_guest`).
- **Diagnostic & Key Management Endpoint Hardening**:
  - Restricted `/api/auth/debug-headers`, `/api/auth/lock-owner`, `/api/auth/disconnect/{service}`, `/api/chat/save-key`, and `/api/chat/test-connection` to authenticated sessions and removed internal environment/mount diagnostics from `/api/auth/debug-headers`.
  - Redacted `owner_email` from `/api/auth/owner-status` for unauthenticated visitors.
  - Updated frontend settings modal and startup flow to prompt sign-in before requesting `/api/settings`.

---

## [2.4.4] - 2026-11-09
### Changed
- **Header Branding & Subtitle**:
  - Updated the navbar branding subtitle from "Adaptive Coach & Zwift Sync" to "AI Cycling Coach".

---

## [2.4.3] - 2026-11-01
### Hardened & Fixed
- **Backend Code Audit & Null Safety Remediation**:
  - Resolved `UnboundLocalError` in `apply_chat_action_endpoint` across `schedule_workout`, `schedule_upcoming_plan`, and `clear_upcoming_plan`, enabling seamless execution of all coach proposal cards in Coach Chat.
  - Hardened database and calculation services against nullable fields (`moving_time_sec`, `distance_meters`, `suffer_score`, `recovery_score`), preventing 500 crashes and `TypeError` exceptions during workout generation and sync.
  - Replaced UTC `datetime.date.today()` with timezone-aware `get_athlete_date(user_id)` in target plans and scheduled workout checks to prevent premature date rollover for athletes in US timezones.
- **Strict Multi-User Isolation in Coach Tools**:
  - Removed unauthorized fallbacks to `usr_default` across Strava activity details, high-res stream proxies, and Whoop biometric timelines, ensuring complete data privacy across authenticated athlete accounts.
  - Handled nullable arguments in `execute_coach_tool` dispatcher (`days_back`, `limit`, `days`) to guard against `None` inputs from LLM tool calls.
- **Gemini Multi-Turn API Alternation Compliance**:
  - Bundled parallel function response parts into a single user turn (`{"role": "user", "parts": fn_resp_parts}`), strictly abiding by Gemini API multi-turn alternation constraints and eliminating HTTP 400 Bad Request interruptions.
- **Frontend & UI/UX Polish**:
  - Added `requestAnimationFrame` redraw triggers for SVG spiderweb rendering, HTML5 workout graph canvas, and Leaflet outdoor map on tab switches, preventing collapsed 320px canvases.
  - Implemented `.expand()` and `.collapse()` methods on collapsible card controllers for smooth cross-pane anchor navigation.
  - Enhanced accessibility with 44x44px minimum touch targets on all modal close buttons and refined contrast for form inputs and labels in light mode.

---

## [2.4.2] - 2026-11-01
### Added & Fixed
- **Segmented Main Dashboard View Switcher**:
  - Prominent high-contrast toggle at top of the dashboard separating **Daily Training & Execution** (Whoop readiness, Strava training load, AI Coach directive, Today's Workout stage with Zwift sync & fueling, 3-Day Forward Forecast, Daily Debrief, and Recent Workouts feed) from **Long-Term Performance & Strategy** (Power Spiderweb & Fitness Profile, Macrocycle Fitness Goal & Periodization, and Athlete Power Profile & Coggan Zones).
  - Preserves view selection in `localStorage` (`powersync_main_view`) and URL hash (`#daily` vs `#analysis`).
  - Cross-tab jump links automatically switch view panes with smooth fade-in transitions.
  - Dynamically scopes the master "Expand All / Collapse All" button to expand and collapse only visible cards within the active view pane.
- **Authoritative Evening Workout Timezone Resolution**:
  - Overrides inaccurate Strava/Watopia UTC timestamps by directly converting UTC `start_date` into the athlete's configured local timezone (`America/New_York`) for all virtual/indoor rides (Zwift, TrainerRoad, etc.).
  - Workouts completed in local evening hours (9-10 PM) permanently remain on the evening date they occurred (e.g. October 27th), preventing them from rolling over into the next day (October 28th).
  - Recent Workouts feed correctly displays the true local calendar date.
- **Daily Training Slate & Debrief Harmony**:
  - The Coach Sports-Science assessment accurately debriefs yesterday's evening session against yesterday's scheduled caps (e.g. Tuesday 45m cap).
  - Today's prescribed workout stays fresh and unblocked, preventing false "Daily Target Achieved — Rest & Recovery" blocks on high-recovery mornings.

---

## [2.4.1] - 2026-11-01
### Added
- **Spiderweb Category Target Improvement Explorer**:
  - Displays what target wattage and W/kg changes are needed across each duration category (5s Sprint, 1m Anaerobic, 5m VO2 Max, 20m Threshold, 60m Stamina) across three progressive milestone tiers: Progressive (+5%), Transformative Leap (+10%), and Benchmark Ceiling (Elite).
  - Outlines physiological energy system stimulus, adaptations, and prescribed interval workouts for each category.
- **Rider Type Transformation Analysis**:
  - Detailed 5-axis gap analysis showing exact target envelope requirements to transform the athlete's phenotype into Puncheur, Rouleur, Climber, Sprinter, Pursuiter, or All-Rounder.
  - Highlights met vs pending wattage gaps with readiness completion percentages.
- **Active Spiderweb Training Goal Setting & 3rd Radar Polygon**:
  - One-click goal setting from any duration tier or rider type archetype, saved per athlete in database.
  - Renders a 3rd distinct glowing emerald dashed polygon (`#10b981`) on the Power Spiderweb radar chart with diamond vertex markers and legend indicators.
  - Live progress tracking banner displaying percentage of wattage gap closed and remaining watts to target.
- **AI Coach Integration & Gemini Tool Calling**:
  - Daily adaptive workout recommendations and sports-science debriefs incorporate the active spiderweb goal, prioritizing the appropriate energy system on green recovery days.
  - Added Gemini function calling tools `get_active_spiderweb_goal` and `set_spiderweb_goal` so athletes can inspect or set spiderweb goals dynamically in Coach Chat.

---

## [2.4.0] - 2026-11-01
### Added
- **Interactive Power Spiderweb Radar & Progress Over Time (Strava & Xert Signature Model)**:
  - **5-Axis Physiological Power Spiderweb**: Pure vanilla SVG radar chart mapping athlete power across 5 core energy system durations: 5s Sprint (Neuromuscular), 1m Anaerobic (Glycolytic), 5m VO2 Max (Maximal Aerobic Power ceiling), 20m Threshold (Lactate Equilibrium / Critical Power), and 60m Stamina (Aerobic Endurance).
  - **Dual-Period Overlay Comparison**: Directly overlays current training period (glowing cyan polygon) against baseline periods (translucent dashed violet polygon) with dynamic percentage normalization against benchmark physiology ceilings.
  - **Interactive Multi-Window Timeframe Selectors**: One-click switching between `30D vs Prior 30D`, `60D vs Prior 60D`, `90D vs Season`, and `All-Time PRs`.
  - **Rider Phenotype Classification**: Classifies athlete rider archetype (`Sprinter`, `Puncheur`, `Pursuiter`, `Rouleur`, `Climber`, `All-Rounder`), identifying primary physiological strengths and targeted growth opportunities.
  - **Duration Metrics Grid & Delta Chips**: Responsive metric cards displaying current Watts, Watts/kg, benchmark progress bar, prior period comparisons, and delta chips (`+W`, `+%`).
  - **Historical Power Progression Grid & PR Breakthroughs Feed**: Chronological monthly peak power envelope progression tracking training volume (TSS & hours) alongside an automated milestone breakthrough tracker highlighting new power PR records.
  - **Full Dashboard Integration**: Registered in collapsible tile manager with localStorage state memory and bundled into `/api/dashboard` for instant render.

---

## [2.3.3] - 2026-10-30
### Added & Fixed
- **Updated Schedule Target Fidelity in Coach Analysis**: Enhanced `review_coach.py` with `resolve_day_prescribed_target()` to evaluate completed workouts against the specific prescribed session and updated schedule (e.g. Zone 2 Aerobic Base, Active Recovery Flush, or scheduled workouts) rather than blindly assuming Sweet Spot / VO2 Max (90% FTP) whenever Whoop recovery is in the green. Pacing compliance, target zone, and target watts now accurately reflect the updated schedule, awarding `Execution Bullseye` (🎯 Target Mastered) for adhering to prescribed lower-effort work.
- **Gemini Debrief Guidance Guardrail**: Instructed Gemini LLM debrief generation to honor prescribed lower-effort rides and evaluate fidelity against that target rather than falsely diagnosing "Conservative Pacing" or headroom.
- **Automatic Strava Feed Syncing & Expanded History**: Integrated continuous background auto-sync for Strava into `loadDashboard()` and `loadDebrief()` (matching Whoop's 60s auto-refresh cadence) and on window focus/tab return. Expanded the Recent Workouts table from 5 to 15 activities and ensured real-time DOM re-rendering so freshly completed Strava workouts populate the bottom table automatically.
- **Dual-Write Guest / Default Strava Sync Isolation**: Enhanced `fetch_recent_strava_activities` and `/api/auth/sync/strava` with guest account fallback and dual-user synchronization so both sessions stay fully populated.

---

## [2.3.2] - 2026-10-30
### Added & Fixed
- **Multi-Day Weekend Chat Directives & Multi-Clause Intent Parsing**: Enhanced Coach Chat and forecast service to parse multi-day weekend directives simultaneously (e.g. "50 miles tomorrow and resting sunday"). Robust regex boundary parsing separates athlete intent from complaint clauses ("but it still has..."), staging distinct plans for both Saturday and Sunday in a single message.
- **3-Day Forecast UI Reactive Refresh & Badges**: Prioritized `💬 Coach Scheduled` badges over generic athlete notes in the 3-day forecast outlook. Automatically reloads the forecast in the DOM immediately upon chat plan confirmation and drawer close without requiring manual browser reloads.
- **T-1 Race Taper Leadup Protection**: Isolated pre-race leadup tapers so casual upcoming weekend rides or group rides do not hijack or truncate today's prescribed Friday session into a 30-minute neuromuscular primer.
- **Universal Daytime Strain Corroboration**: Unified `has_substantial_ride` across all workout endpoints (`workouts.py`, `outdoor_coach.py`, `ai_coach.py`), guaranteeing that fresh morning 0.0 strain baselines (such as 95% Whoop recovery) are never erroneously locked out into "Daily Target Achieved — Rest & Recovery" by evening workouts or uncorroborated activity records.

---

## [2.3.1] - 2026-10-29
### Added & Fixed
- **Coach Chat 3-Day Forecast Dynamic Adjustment**: Discussing upcoming rides or schedule changes in Coach Chat (e.g. 50-mile Saturday ride, tomorrow threshold over-unders, or Friday rest day) automatically adapts the 3-day forward forecast outlook cards and interval breakdowns with '💬 Coach Scheduled' badges and fatigue decay modeling.
- **Upcoming Plan Persistence**: Staged and confirmed Coach Chat plans are permanently stored in `coach_upcoming_plans` and seamlessly override future forecast day archetypes while preserving athlete weekly preferences.
- **Strava True start_date_local Prioritization**: Enhanced `resolve_strava_local_start` to prioritize Strava's true `start_date_local` and `utc_offset` over generic UTC server conversions, ensuring evening rides (9-10 PM) stay permanently anchored to the evening date they occurred.
- **Morning Training Slate Physiological Guardrail**: Prevented workouts from falsely blocking morning training when Whoop daytime strain is 0.0 with green recovery, ensuring 95% recovery slates receive their proper prescribed session.
- **Auto-Timezone Calibration**: Automatically extracts athlete timezone from synced Strava activities if unconfigured.

---

## [2.3.0] - 2026-10-29
### Added & Fixed
- **Google Gemini Function Calling & Live Tool Engine**: Enabled native tool calling (`tools=[...]`) inside the PowerSync Coach Chat. Google Gemini models dynamically invoke backend tools to inspect live Strava and Whoop metrics with zero guesswork.
- **Granular Strava Lap & Split Telemetry**: Added `get_strava_activity_details` tool to inspect workout interval laps, average/normalized watts, cadence, and 3-tier XSS strain (Low, High, Peak) for any ride (`latest`, `yesterday`, or numeric ID).
- **Peak Power Curve & Aerobic Decoupling**: Added `get_strava_activity_streams_and_power_curve` tool calculating sliding window peak wattage (5s, 15s, 1m, 5m, 20m) and heart rate aerobic decoupling (cardiac drift) from second-by-second activity streams.
- **Historical Workout Search**: Added `search_strava_activities` tool allowing natural query matching (e.g. "my sweet spot rides", "climbing workouts") across the athlete's Strava database.
- **Multi-Day Whoop Recovery Correlation**: Added `get_whoop_biometrics_timeline` tool retrieving multi-day Whoop recovery, HRV, resting heart rate, sleep performance, and strain trends.
- **Interactive UI Tool Execution Badges**: Rendered animated tool badges in the Coach Chat window showing the athlete the exact tool invoked and telemetry analyzed.

---

## [2.2.10] - 2026-10-28
### Added & Fixed
- **Zero-Dependency Database Migration**: Resolved circular import between `database.py` and `strava_service.py` during app startup, guaranteeing that SQLite migrations execute on startup and convert all historical UTC Strava activity timestamps to local time.
- **Strava Re-sync Local Start Update**: Fixed `ON CONFLICT` clause in `fetch_recent_strava_activities` to update `start_date`, ensuring re-syncing Strava records always syncs and preserves local timestamps.
- **VirtualRide Timezone Normalization**: Enhanced timestamp resolution to reliably convert Strava UTC start times for Zwift virtual rides into the athlete's local time zone (`America/New_York`), preventing evening rides from rolling over to the next morning.
- **Clean Daily Training Slate Guarantee**: Ensured yesterday evening workouts are excluded from today's completed activities, unlocking fresh prescriptions for 95% Whoop recovery.

---

## [2.2.9] - 2026-10-28
### Added & Fixed
- **Evening Workout Timezone Alignment**: Strava activities recorded during evening hours (e.g. 9:00 PM – 10:00 PM) are now mapped directly to the athlete's local calendar date using `start_date_local` and timezone conversion, preventing UTC timestamps from rolling evening workouts into the following morning.
- **Clean Daily Training Slate**: Resolved bug where yesterday evening's workout led the AI Coach to assume today's training was already completed, incorrectly locking "Today's Training" into "Daily Target Achieved — Rest & Recovery".
- **Eliminated Rolling 20-Hour Window**: Removed the legacy 20-hour window heuristic in the workout generator that conflated prior night rides with today's training session, ensuring workout prescriptions strictly reflect the current calendar day and morning Whoop recovery.
- **Automated Database Local Timestamp Migration**: Automatically updates all existing Strava activity records in SQLite to the athlete's local ISO start times upon startup.

---

## [2.2.8] - 2026-10-25
### Added & Fixed
- **Whoop Auto-Sync on Dashboard Load**: Automatically syncs and updates the athlete's latest Whoop recovery, sleep, and strain metrics in the background upon opening the dashboard and at 15-minute intervals. Eliminates the need for manual button clicks.
- **Permanent Biometric Storage & Persistence**: Biometrics from Whoop (Recovery %, Sleep Performance %, HRV, RHR, Day Strain) are stored in SQLite and retained across browser exits, tab closes, device restarts, and mobile PWA sessions until overwritten by the next sync.
- **Accurate Physiological Date & Timezone Resolution**: Correctly aligns Whoop recovery and sleep records to the athlete's local calendar day using their configured timezone and wake-up timestamps, resolving false "Yesterday" badges and perpetual re-sync prompts.
- **Single-Owner Session Persistence**: Personal deployments automatically establish persistent 30-day authenticated sessions and provide seamless biometric fallbacks for unauthenticated visits, preventing the app from reverting to guest demo mode or dropping connected integrations.
- **OAuth Session Continuity**: Whoop and Strava OAuth callbacks now issue persistent 30-day session cookies and tokens, ensuring browser redirects immediately transition into authenticated sessions.

---

## [2.2.7] - 2026-10-23
### Added
- **Collective Multi-Workout Daily Assessment**: When an athlete logs multiple rides in a single calendar day (e.g. main Sweet Spot session followed by a post-ride cooldown spin, or morning commute + evening intervals), the AI Coach assessment automatically groups and evaluates all sessions collectively rather than evaluating only the most recent cooldown spin.
- **Coggan 4th-Power Normalized Power Aggregation**: Implemented 4th-power weighting ($\left(\sum NP_i^4 t_i / \sum t_i\right)^{1/4}$) across multi-session training days to preserve the physiological intensity of the primary workout rather than dragging average power down to cooldown recovery levels.
- **Additive Training Load Summation**: Sums power-based TSS, suffer score, distance, elevation gain, and 3-tier XSS (Low, High, Peak strain) across all daily sessions for true aggregate systemic strain and accurate forward fatigue decay modeling.
- **Primary Effort Target Compliance**: Identifies primary vs secondary/cooldown sessions so compliance scoring and verdicts evaluate fidelity against the prescribed workout target zone, ensuring athletes are rewarded with high execution scores (e.g. "Execution Bullseye") rather than penalized for spinning easy to clear lactate.
- **Session Breakdown UI Badges**: Added responsive session pills directly beneath the Daily Debrief heading displaying individual workout duration, watts, and TSS for each session completed.
- **Collective LLM Coach Prompting**: Updated Google Gemini 2.5 Flash coach prompt with detailed session-by-session telemetry and strict directives to assess the day's training collectively, explicitly recognizing active recovery flushes.

---

## [2.2.6] - 2026-10-21
### Added
- **Clickable 3-Day Forecast Workout Previews**: Clicking on any forecast day card in the 3-day forward training forecast launches a high-fidelity Workout Preview Modal displaying the full session preview, projected readiness score, duration, and target strain metrics.
- **Dynamic Interval Canvas Profile**: Embeds an interactive, high-DPI interval profile canvas within the modal, color-coding progressive ramp warmups, work intervals, recovery valleys, and cooldown ramps according to physiological power zones, with 100% FTP threshold line reference and exact target watts.
- **Structured Step-by-Step Interval Breakdown**: Displays every step of the workout with interval name, duration (minutes and seconds), power target (% FTP and calculated Watts based on athlete FTP), and recommended cadence (RPM).
- **Target Date Zwift Sync & Coach Chat Integration**: Added a 1-click `🚀 Push to Zwift for This Day` button to stage upcoming rides directly to Zwift/Intervals.icu ahead of time, plus a `💬 Edit in Coach Chat` shortcut with pre-populated prompt.

---

## [2.2.5] - 2026-10-21
### Fixed
- **Mobile Settings Modal Form Grid & Date Input Alignment**: Fixed an issue on mobile devices (e.g. iPhone Safari / PWA) where the Target Event Date input and adjacent fields in the Settings modal blew out past the right boundary of the cyan card container onto the modal backdrop.
- **Responsive Layout Stacking**: Introduced `.settings-form-grid` which cleanly stacks fields to 1 column on screens $\le 768\text{px}$ and protects grid cells with `min-width: 0`, preventing WebKit intrinsic content sizing from expanding tracks past card boundaries.
- **iOS Safari Native Date Picker Polish**: Added `appearance: none`, `color-scheme: dark`, and left-aligned text styling (`::-webkit-date-and-time-value`) for seamless native input presentation.

---

## [2.2.4] - 2026-10-21
### Fixed
- **Zwift ERG Target Wattage Precision Calibration**: Fixed an issue where interval target wattages on Zwift appeared 1-2 watts lower than in the PowerSync dashboard. Zwift's C++ ERG game engine integer-truncates floating-point power ratios (e.g. `(int)(275 * 0.89) = 244W` instead of `245W`, and `round(91.5%, 2) = 0.91 -> 250W` instead of `252W`). Calibrated `.zwo` export using target-watt centering (`_calculate_zwo_power`), guaranteeing 100% exact integer watt matching between PowerSync and Zwift ERG mode across all athlete FTPs.
- **User-Scoped Intervals.icu Sync**: Added explicit `user_id` scoping in `push_to_zwift_via_intervals` to ensure the active athlete's exact FTP and API credentials are used for calendar synchronization.

---

## [2.2.3] - 2026-10-21
### Changed
- **Direct GPX Route Uploader**: Converted the workout controls bar below the profile canvas into a dedicated, clean Route Uploader (`🗺️ Upload Route (.gpx)`). Uploading a `.gpx` file immediately parses distance and elevation and applies the route pacing plan directly to the workout stage without requiring a manual regeneration click.
- **Removed Legacy 'Adapt / Plan Ride' Text Input**: Removed the legacy text box and button that triggered coarse keyword pattern matching instead of nuanced interval editing.
- **Conversational Coach Chat Alignment**: Unified all natural language interval modifications (e.g. extending surges, custom step durations, rest valley adjustments) into the Gemini AI Coach Chat (`💬 Edit in Coach Chat`), which accurately contextualizes existing intervals and provides 1-click workout updates.

---

## [2.2.2] - 2026-10-21
### Fixed
- **Automated Morning Whoop Refresh & Continuous Biometric Heartbeat**: Fixed an issue where morning Whoop recovery scores stopped auto-refreshing when opening the app. Added 15-minute recency sync tracking (`last_whoop_sync_timestamp`), unfinalized recovery auto-sync (re-syncs if morning sleep/recovery is missing or zero), and integrated automatic sync across Dashboard, Workout generation, and client boot.
- **Explicit Multi-User Whoop Token Isolation**: Fixed missing user ID scoping in `dashboard.py` and `workouts.py` to ensure connected Whoop tokens consistently resolve for the active athlete.

---

## [2.2.1] - 2026-10-20
### Fixed
- **Athlete Timezone Continuity & Evening UTC Offset Normalization**: Fixed an issue where cloud servers executing in UTC (00:00+ UTC, or after 8:00 PM EDT) flipped calendar days prematurely, causing today's sessions to be evaluated as "Yesterday" and projecting the 3-day forecast starting from Day +2 (e.g. Oct 22 instead of Oct 21).
- **Client Timezone Auto-Discovery & Context Binding**: Added automatic browser client timezone discovery via an `X-Timezone` HTTP header interceptor (`Intl.DateTimeFormat().resolvedOptions().timeZone`), bound to request lifecycle contextvars and stored in athlete settings.
- **Unified Local Timezone Utility**: Replaced all naive `datetime.date.today()` calls across all routers, services, and strain analyzers with timezone-aware `get_athlete_date()` and `get_athlete_now()`. Set `ENV TZ=America/New_York` in container definition.

---

## [2.2.0] - 2026-10-20
### Added
- **3-Day Forecast & Daily Workout Integration**: Forward 3-day forecast plans are persisted in database storage (`coach_forecast_plan`). When morning recovery matches projected assumptions, the daily workout selector confirms and prescribes the exact promised session (`⭐ Coach's Choice • Forecast Confirmed`). If recovery drops into the red, the coach adaptively explains the physiological pivot.
- **Dynamic Workout Catalog & Anti-Repetition Engine**: Replaced static sweet spot over-unders with an extensive catalog of diverse archetypes across Sweet Spot, Threshold, VO2 Max, Tempo, and Endurance Base (Sustained Blocks, Criss-Cross Surges, Pyramid Power Density, Microbursts, Over-Unders). Anti-repetition history tracking prevents identical workouts on consecutive sessions (e.g. Wednesday vs. Friday).
- **Auto-Syncing Strava & Completed Workout Protection**: Added automatic live syncing for Strava activities on dashboard and workout load. Completed daily rides now transition Today's Training into `✅ Daily Target Achieved — Rest & Recovery` and prevent scheduled workouts from overwriting completed sessions.
- **3-Tier Physiological Strain Engine (XSS & W'bal)**: Integrated Morton/Skiba Critical Power and $W'$ anaerobic battery depletion modeling, partitioning mechanical and autonomic stress into Low (Aerobic), High (Glycolytic), and Peak (Sprint) strain tiers.

### Changed
- **Mobile Layout & iPhone PWA Polish**: Redesigned the 3-Tier Strain card header to eliminate multi-line text squishing on mobile screens, cleaned up battery meter typography, and added bottom safe-area scroll clearance to prevent floating coach action buttons from obstructing debrief content.
- **True Power-Based TSS & HR Telemetry**: Fixed cardiovascular load calculation to derive true power-based Training Stress Score ($TSS = \frac{t \times NP \times IF}{FTP \times 3600} \times 100$) and populate actual average/max heart rate from Strava streams.

---

## [2.1.0] - 2026-10-16
### Added
- **Full Multi-User Database Isolation**: Scoped all settings, biometric histories, Strava activities, training plans, and forecast caches by user session ID with automatic data migration and dev-account switching.
- **Natural Language Workout Customization**: Direct chat instructions dynamically adapt workouts, recalculate TSS/XSS, and generate exportable .zwo / Intervals.icu workouts.

### Changed
- **Unified 5-Level Typography & Card Accents**: Coherent typographic hierarchy and gradient accent bars across all tiles.

---

## [2.0.0] - 2026-10-15
### Added
- **24/7 Cloud Deployment on Railway**: Docker containerized backend accessible 24/7 at powersync.up.railway.app with automated health checks.
- **Persistent Volume Storage**: SQLite fitness database backed by persistent Railway volume (`/app/data/fitness.db`), preserving biometric trends, Strava activities, and tokens across redeployments.
- **Streamlined 1-Click Connect Cards**: Replaced developer credential input fields with clean 1-click Connect & Disconnect cards for Strava and Whoop.
- **Secure Cloud Environment Secrets**: Gemini API key, Strava/Whoop client credentials, and biometrics seamlessly loaded from Railway environment variables with alias normalization.
- **Permanent High-Contrast Dark Theme**: Locked-in high-contrast carbon aesthetic optimized for indoor pain caves, OLED displays, and low-light training rooms.
- **Persistent Weekly Schedule Engine**: Custom day-by-day duration rules, progressive wattage ramp warmup/cooldown invariants, and Saturday dedicated rest directives.
- **Dynamic OAuth Domain Resolution**: Intelligent multi-environment redirect host resolution matching active browser domains.

---

## [1.5.1] - 2026-10-12
### Added
- **Clickable Interval Profile**: Click any section, ramp, or steady bar on the workout canvas to inspect its exact power targets (Watts & % FTP), duration, timeline, and zone.
- **Spotlight Highlighting**: Selected section is emphasized with a glowing border and top target indicator badge, subtly dimming other segments.
- **Section Power Inspector Card**: Detailed telemetry card showing Target Power (scaled to athlete FTP), Duration & Elapsed Timing, Target Cadence (RPM), and Zone metadata.
- **Keyboard & Step Navigation**: Step through sections using ◀ Prev / Next ▶ buttons or Left/Right arrow keys.
- **Collapsible Section Breakdown Table**: View and click through all interval blocks in a structured, sortable overview table.

---

## [1.5.0] - 2026-10-12
### Added
- **AI Coach Daily Debrief**: Evaluates completed workouts against daily Whoop recovery prescriptions and macrocycle targets with Execution Compliance Scoring (0-100%).
- **3-Day Forward Outlook**: Sports-science projection of recovery zones, workout durations, target TSS, and physiological focuses modeled on acute fatigue decay ($\tau \approx 3.0$ days).
- **Tonight's Recovery Directive**: Tailored sleep targets (factoring sleep debt), glycogen replenishment guidelines, and hydration protocols for autonomic restoration.
- **Interactive GPS Route Map**: Embedded high-contrast dark route map with Leaflet tiles, glowing course polyline, and start/finish flags for outdoor rides.
- **Instant Alternative Route Switching**: Zero-latency instantaneous switching between alternative outdoor routes with live course map rendering.

---

## [1.4.0] - 2026-10-12
### Added
- **Outdoor Ride Recommender**: Analyzes your Strava outdoor ride history and suggests prior routes matching your current Whoop recovery and target time.
- **On-the-Bike Execution Plan**: Power ceiling on climbs (% FTP), cadence focus, and terrain management tailored to your daily readiness.
- **Dual-Load Modeling**: Factors trailing 7-day Whoop strain average and peak strain days ($\ge 14.0$) alongside Strava cycling volume.
- **Mode Switcher**: Seamlessly toggle between Indoor Structured Workouts (Zwift/Apple TV) and Outdoor Route Matches.
- **Direct Strava Link**: 1-click route launcher to inspect GPS tracks, elevation profiles, and segments on Strava.

---

## [1.3.1] - 2026-10-11
### Added
- **All 3 Whoop Rings**: Real-time Recovery, Day Strain (0-21.0), and Sleep Performance (%) rings.
- **Dynamic Zone Reactive Styling**: Green, Yellow, and Red zones with signature Whoop cyan and purple accents.
- **Secondary Biometrics**: Real-time HRV rMSSD, Resting Heart Rate, and sleep duration integration.

---

## [1.3.0] - 2026-10-11
### Added
- **Alternative Workouts Generator**: Generates 3 daily options (Coach's Choice, Low-Strain Base, 35m Express).
- **Interactive Workout Switcher**: 1-click option switching updating intervals, profile chart, and Zwift export.
- **Long-Term Periodization Program**: Tracks Base/Build/Peak/Taper phases and event countdown.
- **Weekly TSS Compliance & Target FTP**: Tracks progress against Strava actual training load and target watts.
- **Custom Goal Configuration**: Set target dates, FTP goals, and weekly TSS in Settings modal.

---

## [1.2.4] - 2026-10-11
### Added
- Upgraded Whoop to active v2 endpoints (`/v2/recovery`, `/v2/activity/sleep`, `/v2/cycle`).
- Added high-entropy CSRF state protection for Whoop OAuth.
- Added dedicated 'Sync Whoop' manual trigger to dashboard.
- Live recovery, sleep, and strain integration.

---

## [1.2.0] - 2026-10-11
### Added
- Custom PowerSync biometric lightning app icon and favicon.
- Strava OAuth handshake and activity history synchronization.
- Enabled outbound socket support for real-time cloud data polling.

---

## [1.1.0] - 2026-10-11
### Added
- 1-click cloud sync to Zwift via free Intervals.icu bridge.
- Native `.zwo` XML file generator with power interval steps.
- Real-time interactive Canvas interval profile graph with power zone colors.

---

## [1.0.0] - 2026-10-11
### Added
- Anti-Xert high-signal, low-clutter responsive dashboard.
- Adaptive Coggan sports-science engine & Gemini AI prompt generator.
- SQLite local data layer.
