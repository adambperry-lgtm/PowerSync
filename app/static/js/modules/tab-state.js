// PowerSync Tab Navigation & Cross-Tab Cache Invalidation ES Module

export const VALID_MAIN_VIEWS = ["daily", "analysis", "archive", "history"];

export function parseHashToMainView(hashStr) {
  const h = String(hashStr || "").trim().toLowerCase();
  if (!h || h === "#") return null;
  if (h.includes("analysis") || h.includes("spiderweb") || h.includes("program") || h.includes("athlete")) {
    return "analysis";
  }
  if (h.includes("archive") || h.includes("library")) {
    return "archive";
  }
  if (h.includes("history")) {
    return "history";
  }
  if (h.includes("daily") || h.includes("today")) {
    return "daily";
  }
  return null;
}

export function resolveInitialMainView(storageKey = "powersync_main_view") {
  try {
    const fromHash = parseHashToMainView(window.location.hash);
    if (fromHash && VALID_MAIN_VIEWS.includes(fromHash)) {
      return fromHash;
    }
  } catch (_) {}

  try {
    const saved = localStorage.getItem(storageKey);
    if (saved && VALID_MAIN_VIEWS.includes(saved)) {
      return saved;
    }
  } catch (_) {}

  return "daily";
}

export function clearHistoryIndexedDbCache() {
  return new Promise((resolve) => {
    try {
      if (typeof indexedDB === "undefined") {
        resolve(false);
        return;
      }
      const req = indexedDB.open("PowerSyncRideHistoryDB", 1);
      req.onupgradeneeded = (e) => {
        const db = e.target.result;
        if (!db.objectStoreNames.contains("analytics_cache")) {
          db.createObjectStore("analytics_cache", { keyPath: "cache_key" });
        }
      };
      req.onsuccess = (e) => {
        try {
          const db = e.target.result;
          if (!db.objectStoreNames.contains("analytics_cache")) {
            resolve(false);
            return;
          }
          const tx = db.transaction("analytics_cache", "readwrite");
          tx.objectStore("analytics_cache").clear();
          tx.oncomplete = () => resolve(true);
          tx.onerror = () => resolve(false);
        } catch (_) {
          resolve(false);
        }
      };
      req.onerror = () => resolve(false);
    } catch (_) {
      resolve(false);
    }
  });
}

export function createTabStateManager() {
  const dirty = {
    daily: false,
    analysis: false,
    archive: false,
    history: false,
  };

  return {
    invalidate(targets = {}, callbacks = {}) {
      if (targets.daily) {
        dirty.daily = true;
      }
      if (targets.analysis) {
        dirty.analysis = true;
        if (typeof callbacks.onInvalidateAnalysis === "function") {
          callbacks.onInvalidateAnalysis();
        }
      }
      if (targets.archive) {
        dirty.archive = true;
        if (typeof callbacks.onInvalidateArchive === "function") {
          callbacks.onInvalidateArchive();
        }
      }
      if (targets.history) {
        dirty.history = true;
        if (typeof callbacks.onInvalidateHistory === "function") {
          callbacks.onInvalidateHistory();
        }
        clearHistoryIndexedDbCache().catch(() => {});
      }
    },
    isDirty(view) {
      return Boolean(dirty[view]);
    },
    consume(view) {
      const wasDirty = Boolean(dirty[view]);
      if (Object.prototype.hasOwnProperty.call(dirty, view)) {
        dirty[view] = false;
      }
      return wasDirty;
    },
    getSnapshot() {
      return { ...dirty };
    },
  };
}
