// PowerSync Core Utilities ES Module (zero-build native ESM)

export const clientTz =
  typeof Intl !== "undefined" && Intl.DateTimeFormat
    ? Intl.DateTimeFormat().resolvedOptions().timeZone
    : "America/New_York";

export function getLocalDateIso(d = new Date()) {
  const dt = d instanceof Date ? d : new Date(d);
  return `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, "0")}-${String(dt.getDate()).padStart(2, "0")}`;
}

export function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (ch) =>
    ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    }[ch])
  );
}

export function formatRelativeTime(tsMs) {
  if (!tsMs || Number.isNaN(Number(tsMs))) return "";
  const diffSec = Math.max(0, Math.floor((Date.now() - Number(tsMs)) / 1000));
  if (diffSec < 45) return "just now";
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return `${diffMin}m ago`;
  const diffHr = Math.floor(diffMin / 60);
  if (diffHr < 24) return `${diffHr}h ago`;
  const diffDays = Math.floor(diffHr / 24);
  return `${diffDays}d ago`;
}

export function installApiFetchInterceptor() {
  if (typeof window === "undefined") return;

  if (
    (window.navigator && window.navigator.standalone) ||
    (window.matchMedia && window.matchMedia("(display-mode: standalone)").matches)
  ) {
    document.documentElement.classList.add("is-standalone-app");
  }

  if (window.__powersyncFetchInstalled) return;
  window.__powersyncFetchInstalled = true;

  const originalFetch = window.fetch.bind(window);
  window.fetch = async function (...args) {
    let [resource, config] = args;
    const token = localStorage.getItem("powersync_token");
    if (typeof resource === "string" && (resource.startsWith("/api") || resource.startsWith("/"))) {
      config = config || {};
      config.headers = config.headers || {};
      if (config.headers instanceof Headers) {
        if (token && !config.headers.has("Authorization")) {
          config.headers.set("Authorization", `Bearer ${token}`);
        }
        if (clientTz && !config.headers.has("X-Timezone")) {
          config.headers.set("X-Timezone", clientTz);
        }
      } else if (Array.isArray(config.headers)) {
        if (token && !config.headers.some(([k]) => k.toLowerCase() === "authorization")) {
          config.headers.push(["Authorization", `Bearer ${token}`]);
        }
        if (clientTz && !config.headers.some(([k]) => k.toLowerCase() === "x-timezone")) {
          config.headers.push(["X-Timezone", clientTz]);
        }
      } else {
        if (token && !config.headers["Authorization"] && !config.headers["authorization"]) {
          config.headers["Authorization"] = `Bearer ${token}`;
        }
        if (clientTz && !config.headers["X-Timezone"] && !config.headers["x-timezone"]) {
          config.headers["X-Timezone"] = clientTz;
        }
      }
    }
    return originalFetch(resource, config);
  };
}
