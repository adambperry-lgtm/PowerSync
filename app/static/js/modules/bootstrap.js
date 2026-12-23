// PowerSync ES Module Bootstrap
// Loads ahead of deferred app.js to install API interceptor and expose shared modular helpers.

import {
  clientTz,
  getLocalDateIso,
  escapeHtml,
  formatRelativeTime,
  installApiFetchInterceptor,
} from "./core.js";
import {
  showToast,
  openModalDialog,
  closeModalDialog,
  initNativeModalDialogs,
} from "./modal-toast.js";
import {
  VALID_MAIN_VIEWS,
  parseHashToMainView,
  resolveInitialMainView,
  clearHistoryIndexedDbCache,
  createTabStateManager,
} from "./tab-state.js";
import {
  isProductionAuthMode,
  applyProductionAuthSurface,
  renderDynamicCoachQuickPrompts,
  initCoachQuickPromptsDelegation,
  updateTodayGlanceStrip,
  initTodayGlanceStrip,
  updateSyncFreshnessDisplay,
  initUnifiedSyncControl,
  initContextualCoachTriggers,
} from "./ui-cohesion.js";

installApiFetchInterceptor();

const PowerSyncModules = {
  clientTz,
  getLocalDateIso,
  escapeHtml,
  formatRelativeTime,
  installApiFetchInterceptor,
  showToast,
  openModalDialog,
  closeModalDialog,
  initNativeModalDialogs,
  VALID_MAIN_VIEWS,
  parseHashToMainView,
  resolveInitialMainView,
  clearHistoryIndexedDbCache,
  createTabStateManager,
  isProductionAuthMode,
  applyProductionAuthSurface,
  renderDynamicCoachQuickPrompts,
  initCoachQuickPromptsDelegation,
  updateTodayGlanceStrip,
  initTodayGlanceStrip,
  updateSyncFreshnessDisplay,
  initUnifiedSyncControl,
  initContextualCoachTriggers,
};

if (typeof window !== "undefined") {
  window.PowerSyncModules = PowerSyncModules;
  window.getLocalDateIso = getLocalDateIso;
  window.escapeHtml = escapeHtml;
  window.formatRelativeTime = formatRelativeTime;
  window.showToast = showToast;
  window.openModalDialog = openModalDialog;
  window.closeModalDialog = closeModalDialog;
}

export default PowerSyncModules;
