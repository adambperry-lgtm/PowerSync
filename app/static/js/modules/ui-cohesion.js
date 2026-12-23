// PowerSync UX Cohesiveness Module: Production Auth Surface, Dynamic Coach Prompts,
// Today at a Glance Strip, Unified Sync Pill & Contextual Ask Coach Triggers

import { escapeHtml as defaultEscapeHtml, formatRelativeTime } from "./core.js";

export function isProductionAuthMode(primaryOwnerInfo, currentAthleteUser) {
  if (primaryOwnerInfo && primaryOwnerInfo.is_production !== undefined) {
    return Boolean(primaryOwnerInfo.is_production);
  }
  if (currentAthleteUser && currentAthleteUser.is_production !== undefined) {
    return Boolean(currentAthleteUser.is_production);
  }
  try {
    const host = String(window.location.hostname || "").toLowerCase();
    return !(host === "localhost" || host === "127.0.0.1" || host === "::1" || host === "" || host.endsWith(".local"));
  } catch (_) {
    return false;
  }
}

export function applyProductionAuthSurface(primaryOwnerInfo, currentAthleteUser, isGoogleOauthConfigured) {
  if (typeof document === "undefined") return false;
  const inProd = isProductionAuthMode(primaryOwnerInfo, currentAthleteUser);

  const gateEmailForm = document.getElementById("formGateEmailLogin");
  const gateSandboxSection = document.getElementById("gateSandboxSection");
  const gateGoogleSection = document.getElementById("gateGoogleSection");
  const btnGateGoogle = document.getElementById("btnGateGoogleSignIn");

  if (gateEmailForm) gateEmailForm.style.display = inProd ? "none" : "flex";
  if (gateSandboxSection) gateSandboxSection.style.display = inProd ? "none" : "block";
  if (gateGoogleSection) {
    gateGoogleSection.style.display = inProd || isGoogleOauthConfigured ? "block" : "none";
  }
  if (btnGateGoogle) {
    btnGateGoogle.classList.toggle("btn-google-primary-cta", inProd);
  }

  const authEmailCard = document.getElementById("authEmailCard");
  const authQuickAthletesCard = document.getElementById("authQuickAthletesCard");
  const authGoogleCard = document.getElementById("authGoogleCard");
  const authGoogleOptionalLabel = document.getElementById("authGoogleOptionalLabel");

  if (authEmailCard) authEmailCard.style.display = inProd ? "none" : "flex";
  if (authQuickAthletesCard) authQuickAthletesCard.style.display = inProd ? "none" : "flex";
  if (authGoogleOptionalLabel) {
    authGoogleOptionalLabel.textContent = inProd
      ? "Sign in with your Google Account"
      : "Optional: Sign in with Google Account";
  }
  if (authGoogleCard) {
    authGoogleCard.style.borderTop = inProd ? "none" : "1px solid var(--border-color)";
    authGoogleCard.style.paddingTop = inProd ? "0" : "0.85rem";
  }

  return inProd;
}

export function renderDynamicCoachQuickPrompts({ state, escapeHtml = defaultEscapeHtml } = {}) {
  const container = document.getElementById("coachQuickPrompts");
  if (!container) return;

  const st = state || {};
  const w = st.currentWorkout || st.todayPrescribed || (st.dashboard && st.dashboard.today_prescribed) || null;
  const whoop = st.whoop || (st.dashboard && st.dashboard.whoop) || null;
  const prog = st.program || (st.dashboard && st.dashboard.program) || null;
  const strava = st.strava || (st.dashboard && st.dashboard.strava) || null;

  const isRestDay = Boolean(
    w && (Number(w.duration_minutes) === 0 || String(w.option_type || "").toLowerCase() === "rest")
  );
  const dur = w && Number(w.duration_minutes) > 0 ? Number(w.duration_minutes) : Number(st.currentDuration || 60);
  const workoutTitle = (w && w.title ? String(w.title).trim() : "") || "today's workout";
  const tss = w && w.estimated_tss != null ? Math.round(Number(w.estimated_tss)) : null;

  const workoutPillLabel = isRestDay
    ? "🛌 Adapt rest day"
    : `🚴 Break down ${dur}m session`;
  const workoutPillPrompt = isRestDay
    ? "Today looks like a rest day — what light mobility or recovery work should I do, and am I ready to ride tomorrow?"
    : `Can you break down how to execute "${workoutTitle}" (${dur}m${tss ? `, ~${tss} TSS` : ""}) and suggest any pacing adjustments?`;

  const modeLabel = st.trainingMode === "outdoor" ? "outdoor ride" : "indoor session";
  const fuelingPillLabel = isRestDay ? "🥗 Recovery nutrition" : `🥪 Fuel ${dur}m ${st.trainingMode === "outdoor" ? "outdoor" : "indoor"}`;
  const fuelingPillPrompt = isRestDay
    ? "What is the best off-the-bike recovery nutrition and hydration focus for today's rest day?"
    : `What is my optimal carb, fluid, and sodium fueling strategy for today's ${dur}-minute ${modeLabel} ("${workoutTitle}")?`;

  const recScore =
    whoop && whoop.recovery_score != null ? Math.round(Number(whoop.recovery_score)) : null;
  const hrvVal =
    whoop && whoop.hrv_rmssd != null ? Math.round(Number(whoop.hrv_rmssd)) : null;
  const recPillLabel = recScore != null ? `🧬 ${recScore}% Recovery & HRV` : "🧬 Recovery & HRV";
  const recPillPrompt =
    recScore != null
      ? `How should I interpret my ${recScore}% Whoop recovery${hrvVal != null ? ` (${hrvVal} ms HRV)` : ""} and 7-day trend for today's intensity?`
      : "How is my Whoop recovery and HRV trending, and what intensity ceiling should I respect today?";

  const weeklyTarget = Math.round(
    Number((prog && (prog.weekly_xss_target || prog.weekly_tss_target)) || 360)
  );
  const weeklyActualRaw =
    (prog && prog.weekly_tss_actual != null ? prog.weekly_tss_actual : null) ??
    (strava && strava.weekly_tss != null ? strava.weekly_tss : null);
  const weeklyActual = weeklyActualRaw != null ? Math.round(Number(weeklyActualRaw)) : null;
  const pacingLabel =
    weeklyActual != null ? `🔮 ${weeklyActual}/${weeklyTarget} TSS Week` : `🔮 ${weeklyTarget} TSS Week`;
  const pacingPrompt =
    weeklyActual != null
      ? `I'm at ${weeklyActual} of my ${weeklyTarget} weekly TSS target — how is my pacing looking for the rest of the week?`
      : `How is my weekly training load pacing toward my ${weeklyTarget} weekly target?`;

  const pills = [
    { label: workoutPillLabel, prompt: workoutPillPrompt },
    { label: fuelingPillLabel, prompt: fuelingPillPrompt },
    { label: recPillLabel, prompt: recPillPrompt },
    { label: pacingLabel, prompt: pacingPrompt },
  ];

  container.innerHTML = pills
    .map(
      (p) =>
        `<button type="button" class="quick-prompt-pill" data-prompt="${escapeHtml(p.prompt)}">${escapeHtml(p.label)}</button>`
    )
    .join("");
}

export function initCoachQuickPromptsDelegation(onPromptSelect) {
  const container = document.getElementById("coachQuickPrompts");
  if (!container || container.dataset.delegated === "1") return;
  container.dataset.delegated = "1";
  container.addEventListener("click", (e) => {
    const pill = e.target.closest(".quick-prompt-pill");
    if (!pill) return;
    const prompt = pill.dataset.prompt;
    if (prompt && typeof onPromptSelect === "function") {
      onPromptSelect(prompt);
    }
  });
}

export function updateTodayGlanceStrip({ state } = {}) {
  const strip = document.getElementById("todayGlanceStrip");
  if (!strip) return;

  const st = state || {};
  const whoop = st.whoop || (st.dashboard && st.dashboard.whoop) || null;
  const w = st.currentWorkout || st.todayPrescribed || (st.dashboard && st.dashboard.today_prescribed) || null;

  const dotEl = document.getElementById("glanceRecoveryDot");
  const recTextEl = document.getElementById("glanceRecoveryText");
  const recBadgeEl = document.getElementById("glanceRecoveryBadge");

  if (whoop && whoop.recovery_score != null) {
    const rec = Math.round(Number(whoop.recovery_score));
    if (recTextEl) recTextEl.textContent = `${rec}% Recovery`;
    if (dotEl) {
      dotEl.className = rec >= 67 ? "dot green" : rec >= 34 ? "dot amber" : "dot red";
    }
    if (recBadgeEl) {
      recBadgeEl.classList.remove("is-green", "is-amber", "is-red");
      recBadgeEl.classList.add(rec >= 67 ? "is-green" : rec >= 34 ? "is-amber" : "is-red");
    }
  } else {
    if (recTextEl) recTextEl.textContent = "Recovery --";
    if (dotEl) dotEl.className = "dot gray";
    if (recBadgeEl) recBadgeEl.classList.remove("is-green", "is-amber", "is-red");
  }

  const titleEl = document.getElementById("glanceWorkoutTitle");
  const metaEl = document.getElementById("glanceWorkoutMeta");
  if (w) {
    const isRest = Number(w.duration_minutes) === 0 || String(w.option_type || "").toLowerCase() === "rest";
    if (titleEl) titleEl.textContent = w.title || "Today's Workout";
    if (metaEl) {
      if (isRest) {
        metaEl.textContent = "Rest / Active Recovery";
      } else {
        const parts = [];
        if (w.duration_minutes) parts.push(`${w.duration_minutes}m`);
        if (w.estimated_tss != null) parts.push(`~${Math.round(Number(w.estimated_tss))} TSS`);
        if (w.focus_area) parts.push(w.focus_area);
        metaEl.textContent = parts.join(" · ");
      }
    }
  }

  const durSelect = document.getElementById("glanceDurationSelect");
  if (durSelect) {
    const targetDur = String(st.currentDuration || (w && w.duration_minutes) || 60);
    if ([...durSelect.options].some((opt) => opt.value === targetDur)) {
      durSelect.value = targetDur;
    }
  }

  const modeBtn = document.getElementById("btnGlanceModeToggle");
  if (modeBtn) {
    const isOutdoor = st.trainingMode === "outdoor";
    modeBtn.textContent = isOutdoor ? "🏠 Indoor" : "🌲 Outdoor";
    modeBtn.title = isOutdoor ? "Switch to Indoor Structured Workout" : "Switch to Outdoor Ride Recommendation";
  }

  const zwiftBtn = document.getElementById("btnGlancePushZwift");
  if (zwiftBtn) {
    const pushed = Boolean(w && (w.pushed_to_zwift || w.synced_to_zwift));
    const isRest = Boolean(w && (Number(w.duration_minutes) === 0 || String(w.option_type || "").toLowerCase() === "rest"));
    zwiftBtn.textContent = pushed ? "✓ Sent to Zwift" : "🚀 Push to Zwift";
    zwiftBtn.classList.toggle("is-sent", pushed);
    zwiftBtn.disabled = isRest;
  }
}

export function initTodayGlanceStrip({
  getState,
  onDurationChange,
  onToggleMode,
  onPushZwift,
  onAskCoach,
} = {}) {
  const durSelect = document.getElementById("glanceDurationSelect");
  if (durSelect && durSelect.dataset.wired !== "1") {
    durSelect.dataset.wired = "1";
    durSelect.addEventListener("change", () => {
      const minutes = parseInt(durSelect.value, 10);
      if (!Number.isNaN(minutes) && typeof onDurationChange === "function") {
        onDurationChange(minutes);
      }
    });
  }

  const modeBtn = document.getElementById("btnGlanceModeToggle");
  if (modeBtn && modeBtn.dataset.wired !== "1") {
    modeBtn.dataset.wired = "1";
    modeBtn.addEventListener("click", () => {
      if (typeof onToggleMode === "function") onToggleMode();
    });
  }

  const zwiftBtn = document.getElementById("btnGlancePushZwift");
  if (zwiftBtn && zwiftBtn.dataset.wired !== "1") {
    zwiftBtn.dataset.wired = "1";
    zwiftBtn.addEventListener("click", () => {
      if (typeof onPushZwift === "function") onPushZwift();
    });
  }

  const askBtn = document.getElementById("btnGlanceAskCoach");
  if (askBtn && askBtn.dataset.wired !== "1") {
    askBtn.dataset.wired = "1";
    askBtn.addEventListener("click", () => {
      if (typeof onAskCoach !== "function") return;
      const st = typeof getState === "function" ? getState() : {};
      const w = st && st.currentWorkout;
      const rec = st && st.whoop && st.whoop.recovery_score != null ? `${Math.round(Number(st.whoop.recovery_score))}% recovery` : "my current recovery";
      const prompt = w
        ? `Based on ${rec}, should I execute "${w.title}" (${w.duration_minutes}m) as prescribed today or adjust the duration/intensity?`
        : `Based on ${rec}, what is my best training focus today?`;
      onAskCoach(prompt);
    });
  }
}

let _syncFreshnessInterval = null;
let _lastKnownSyncMeta = { lastSyncTs: 0, whoopTs: 0, stravaTs: 0, isSyncing: false };

export function updateSyncFreshnessDisplay({ lastSyncTs, whoopTs, stravaTs, isSyncing } = {}) {
  if (lastSyncTs !== undefined) _lastKnownSyncMeta.lastSyncTs = Number(lastSyncTs) || 0;
  if (whoopTs !== undefined) _lastKnownSyncMeta.whoopTs = Number(whoopTs) || 0;
  if (stravaTs !== undefined) _lastKnownSyncMeta.stravaTs = Number(stravaTs) || 0;
  if (isSyncing !== undefined) _lastKnownSyncMeta.isSyncing = Boolean(isSyncing);

  const btnQuick = document.getElementById("btnQuickSyncAll");
  const iconQuick = document.getElementById("quickSyncIcon");
  const labelQuick = document.getElementById("quickSyncLabel");
  const btnDropdown = document.getElementById("btnDropdownSyncAll");
  const hintEl = document.getElementById("connectionsSyncFreshnessHint");

  if (btnQuick) {
    btnQuick.disabled = _lastKnownSyncMeta.isSyncing;
    btnQuick.classList.toggle("is-syncing", _lastKnownSyncMeta.isSyncing);
  }
  if (iconQuick) {
    iconQuick.classList.toggle("is-syncing", _lastKnownSyncMeta.isSyncing);
  }
  if (btnDropdown) {
    btnDropdown.disabled = _lastKnownSyncMeta.isSyncing;
    btnDropdown.textContent = _lastKnownSyncMeta.isSyncing ? "↻ Syncing..." : "↻ Sync All";
  }

  if (_lastKnownSyncMeta.isSyncing) {
    if (labelQuick) labelQuick.textContent = "Syncing...";
    if (hintEl) hintEl.textContent = "Refreshing connected services...";
    return;
  }

  const refTs = _lastKnownSyncMeta.lastSyncTs || Math.max(_lastKnownSyncMeta.whoopTs || 0, _lastKnownSyncMeta.stravaTs || 0);
  if (refTs > 0) {
    const rel = formatRelativeTime(refTs);
    if (labelQuick) labelQuick.textContent = `Synced ${rel === "just now" ? "now" : rel}`;
    const parts = [];
    if (_lastKnownSyncMeta.whoopTs > 0) parts.push(`Whoop ${formatRelativeTime(_lastKnownSyncMeta.whoopTs)}`);
    if (_lastKnownSyncMeta.stravaTs > 0) parts.push(`Strava ${formatRelativeTime(_lastKnownSyncMeta.stravaTs)}`);
    if (hintEl) {
      hintEl.textContent = parts.length ? parts.join(" · ") : `Synced ${rel}`;
    }
  } else {
    if (labelQuick) labelQuick.textContent = "Sync";
    if (hintEl) hintEl.textContent = "Tap any service to manage in Settings";
  }
}

export function initUnifiedSyncControl({ onRunSyncAll } = {}) {
  const btnQuick = document.getElementById("btnQuickSyncAll");
  if (btnQuick && btnQuick.dataset.wired !== "1") {
    btnQuick.dataset.wired = "1";
    btnQuick.addEventListener("click", (e) => {
      e.stopPropagation();
      if (typeof onRunSyncAll === "function") onRunSyncAll();
    });
  }

  const btnDropdown = document.getElementById("btnDropdownSyncAll");
  if (btnDropdown && btnDropdown.dataset.wired !== "1") {
    btnDropdown.dataset.wired = "1";
    btnDropdown.addEventListener("click", (e) => {
      e.stopPropagation();
      if (typeof onRunSyncAll === "function") onRunSyncAll();
    });
  }

  if (!_syncFreshnessInterval) {
    _syncFreshnessInterval = setInterval(() => {
      if (!_lastKnownSyncMeta.isSyncing && _lastKnownSyncMeta.lastSyncTs > 0) {
        updateSyncFreshnessDisplay();
      }
    }, 30000);
  }
}

export function initContextualCoachTriggers({ getState, getSpiderwebData, onAskCoach } = {}) {
  const btnBriefing = document.getElementById("btnBriefingAskCoach");
  if (btnBriefing && btnBriefing.dataset.wired !== "1") {
    btnBriefing.dataset.wired = "1";
    btnBriefing.addEventListener("click", (e) => {
      e.stopPropagation();
      if (typeof onAskCoach !== "function") return;
      const st = typeof getState === "function" ? getState() : {};
      const w = st && st.currentWorkout;
      const rec = st && st.whoop && st.whoop.recovery_score != null ? Math.round(Number(st.whoop.recovery_score)) : null;
      const prompt = w
        ? `Let's review my Ride Briefing for "${w.title}" (${w.duration_minutes}m${w.estimated_tss != null ? `, ~${w.estimated_tss} TSS` : ""})${rec != null ? ` with ${rec}% recovery` : ""}. How should I pace the main efforts?`
        : "Can you walk me through today's Ride Briefing and optimal pacing strategy?";
      onAskCoach(prompt);
    });
  }

  const btnSpiderweb = document.getElementById("btnSpiderwebAskCoach");
  if (btnSpiderweb && btnSpiderweb.dataset.wired !== "1") {
    btnSpiderweb.dataset.wired = "1";
    btnSpiderweb.addEventListener("click", (e) => {
      e.stopPropagation();
      if (typeof onAskCoach !== "function") return;
      const sw = typeof getSpiderwebData === "function" ? getSpiderwebData() : null;
      const pheno = sw && sw.phenotype ? sw.phenotype : null;
      const growth = pheno && pheno.growth_focus ? pheno.growth_focus : "my weakest power duration";
      const label = pheno && pheno.title ? pheno.title : "current rider profile";
      const prompt = `Looking at my Power Spiderweb (${label}), my biggest growth opportunity is ${growth}. What workouts over the next 2–4 weeks will move this needle most effectively?`;
      onAskCoach(prompt);
    });
  }
}
