// PowerSync Unified Modal & Toast Controller ES Module (Modern Web Guidance)

let toastHideTimer = null;

export function showToast(message, durationOrType = 4000, maybeDuration) {
  const bannerToast = document.getElementById("bannerToast");
  if (!bannerToast) return;

  let duration = 4000;
  let variant = "info";

  if (typeof durationOrType === "string") {
    const normalized = durationOrType.toLowerCase();
    if (normalized === "error" || normalized === "danger") variant = "error";
    else if (normalized === "success") variant = "success";
    else variant = "info";
    if (typeof maybeDuration === "number" && Number.isFinite(maybeDuration) && maybeDuration > 0) {
      duration = maybeDuration;
    } else {
      duration = variant === "error" ? 5000 : 4000;
    }
  } else if (typeof durationOrType === "number" && Number.isFinite(durationOrType) && durationOrType > 0) {
    duration = durationOrType;
  }

  if (toastHideTimer) {
    clearTimeout(toastHideTimer);
    toastHideTimer = null;
  }

  bannerToast.textContent = String(message ?? "");
  bannerToast.classList.remove("toast-error", "toast-success", "toast-info");
  bannerToast.classList.add(`toast-${variant}`, "is-visible");
  bannerToast.style.display = "block";

  toastHideTimer = setTimeout(() => {
    bannerToast.classList.remove("is-visible");
    bannerToast.style.display = "none";
    toastHideTimer = null;
  }, duration);
}

function _resolveModalElement(elOrId) {
  if (!elOrId) return null;
  return typeof elOrId === "string" ? document.getElementById(elOrId) : elOrId;
}

export function openModalDialog(elOrId) {
  const el = _resolveModalElement(elOrId);
  if (!el) return;
  if (typeof HTMLDialogElement !== "undefined" && el instanceof HTMLDialogElement) {
    el.style.display = "";
    el.classList.add("open", "active");
    if (!el.open) {
      try {
        el.showModal();
      } catch (err) {
        console.warn("showModal fallback:", err);
      }
    }
  } else {
    el.classList.add("open", "active");
  }
}

export function closeModalDialog(elOrId) {
  const el = _resolveModalElement(elOrId);
  if (!el) return;
  if (typeof HTMLDialogElement !== "undefined" && el instanceof HTMLDialogElement) {
    el.classList.remove("open", "active");
    el.style.display = "";
    if (el.open) {
      try {
        el.close();
      } catch (_) {}
    }
  } else {
    el.classList.remove("open", "active");
  }
}

export function initNativeModalDialogs({ onRideInspectorClose } = {}) {
  if (typeof document === "undefined") return;
  const dialogs = document.querySelectorAll("dialog.modal-overlay");
  const supportsClosedBy = typeof HTMLDialogElement !== "undefined" && "closedBy" in HTMLDialogElement.prototype;
  const isOutsideDialog = (e, dialog) => {
    const r = dialog.getBoundingClientRect();
    return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
  };

  dialogs.forEach((dialog) => {
    if (dialog.dataset.nativeDialogInit === "1") return;
    dialog.dataset.nativeDialogInit = "1";

    // Sync classes & reset returnValue whenever browser closes dialog (Esc, closedby="any", or close())
    dialog.addEventListener("close", () => {
      dialog.classList.remove("open", "active");
      dialog.style.display = "";
      dialog.returnValue = "";
      if (dialog.id === "modalRideInspector" && typeof onRideInspectorClose === "function") {
        onRideInspectorClose();
      }
    });

    // Safari / legacy fallback for light-dismiss when closedby="any" is unsupported
    if (!supportsClosedBy && dialog.getAttribute("closedby") === "any") {
      let pressedOutside = false;
      dialog.addEventListener("pointerdown", (e) => {
        pressedOutside = dialog.open && isOutsideDialog(e, dialog);
      });
      dialog.addEventListener("pointerup", (e) => {
        if (pressedOutside && dialog.open && isOutsideDialog(e, dialog)) {
          dialog.close();
        }
        pressedOutside = false;
      });
    }

    // Bridge any legacy classList.add("open") / style.display toggles into native showModal()/close()
    let syncing = false;
    const observer = new MutationObserver(() => {
      if (syncing) return;
      syncing = true;
      try {
        const wantsOpen = dialog.classList.contains("open") || dialog.classList.contains("active");
        if (dialog.style.display) {
          dialog.style.display = "";
        }
        if (wantsOpen && !dialog.open) {
          dialog.showModal();
        } else if (!wantsOpen && dialog.open) {
          dialog.close();
        }
      } catch (_) {
      } finally {
        syncing = false;
      }
    });
    observer.observe(dialog, { attributes: true, attributeFilter: ["class", "style"] });
  });
}
