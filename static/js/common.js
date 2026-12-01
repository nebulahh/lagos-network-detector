/* Shared utilities for NetWatch Lagos. Vanilla JS, no dependencies. */
(function () {
  "use strict";

  const NW = {};
  let metaPromise = null;

  class ApiError extends Error {
    constructor(message, status, detail, code, suggestions) {
      super(message);
      this.name = "ApiError";
      this.status = status;
      this.detail = detail;
      this.code = code;
      this.suggestions = suggestions || [];
    }
  }

  NW.ApiError = ApiError;
  NW.$ = (selector, root) => (root || document).querySelector(selector);
  NW.$$ = (selector, root) => Array.from((root || document).querySelectorAll(selector));

  NW.api = async function (path, options) {
    const opts = Object.assign({}, options || {});
    const headers = Object.assign({ Accept: "application/json" }, opts.headers || {});
    if (opts.body && typeof opts.body !== "string") {
      headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(opts.body);
    }
    opts.headers = headers;
    if (!opts.signal && typeof AbortSignal !== "undefined" && AbortSignal.timeout) {
      opts.signal = AbortSignal.timeout(20000);
    }

    let response;
    try {
      response = await fetch(path, opts);
    } catch (error) {
      throw new ApiError(
        "We couldn't reach NetWatch. Check your connection and try again.",
        0,
        null,
        "NETWORK"
      );
    }

    const text = await response.text();
    let body = null;
    if (text) {
      try {
        body = JSON.parse(text);
      } catch (_error) {
        body = { detail: text.slice(0, 300) };
      }
    }

    if (!response.ok) {
      let message = "Something went wrong. Please try again.";
      let detail = body ? body.detail : null;
      let code = body ? body.code : null;
      let suggestions = [];
      if (detail && typeof detail === "object" && !Array.isArray(detail)) {
        message = detail.message || message;
        code = detail.code || code;
        suggestions = detail.suggestions || [];
      } else if (Array.isArray(detail)) {
        message = detail
          .map((item) => (item && item.msg ? item.msg : "Please check the form."))
          .join(" ");
      } else if (typeof detail === "string") {
        message = detail;
      }
      throw new ApiError(message, response.status, detail, code, suggestions);
    }
    return body;
  };

  NW.errorText = function (error) {
    if (!error) return "Something went wrong. Please try again.";
    if (error.name === "ApiError") {
      if (error.status === 429) {
        return error.message || "Too many reports. Please wait a little while.";
      }
      if (error.status === 401) return "That admin key was not accepted.";
      return error.message;
    }
    return "Something went wrong. Please try again.";
  };

  NW.getParam = function (name) {
    return new URLSearchParams(window.location.search).get(name);
  };

  NW.debounce = function (fn, wait) {
    let timer;
    return function () {
      const args = arguments;
      clearTimeout(timer);
      timer = setTimeout(() => fn.apply(null, args), wait);
    };
  };

  NW.hide = (el) => { if (el) el.hidden = true; };
  NW.show = (el) => { if (el) el.hidden = false; };

  NW.setLoading = function (button, loading, label) {
    if (!button) return;
    const text = button.querySelector(".btn-label");
    button.classList.toggle("is-loading", Boolean(loading));
    button.disabled = Boolean(loading);
    if (text && label) text.textContent = label;
    else if (text && !loading && button.dataset.defaultLabel) {
      text.textContent = button.dataset.defaultLabel;
    }
  };

  NW.formatAgo = function (iso) {
    if (!iso) return "no reports yet";
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return "unknown";
    const seconds = Math.max(0, Math.floor((Date.now() - date.getTime()) / 1000));
    if (seconds < 90) return "just now";
    if (seconds < 3600) return Math.floor(seconds / 60) + "m ago";
    if (seconds < 86400) return Math.floor(seconds / 3600) + "h ago";
    if (seconds < 86400 * 30) return Math.floor(seconds / 86400) + "d ago";
    return NW.formatDate(iso);
  };

  NW.formatDateTime = function (iso) {
    if (!iso) return "Not available";
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return "Not available";
    try {
      return new Intl.DateTimeFormat("en-NG", {
        day: "numeric",
        month: "short",
        hour: "2-digit",
        minute: "2-digit",
        timeZone: "Africa/Lagos",
      }).format(date) + " WAT";
    } catch (_error) {
      return date.toLocaleString();
    }
  };

  NW.formatDate = function (iso) {
    if (!iso) return "Not available";
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return "Not available";
    try {
      return new Intl.DateTimeFormat("en-NG", {
        day: "numeric",
        month: "short",
        year: "numeric",
        timeZone: "Africa/Lagos",
      }).format(date);
    } catch (_error) {
      return date.toDateString();
    }
  };

  NW.initCarrierChips = function (scope) {
    const root = scope || document;
    NW.$$(".carrier-chip", root).forEach((chip) => {
      const input = chip.querySelector('input[type="radio"]');
      if (!input) return;
      const sync = () => {
        const row = chip.parentElement;
        if (row) {
          NW.$$(".carrier-chip", row).forEach((sibling) => {
            const siblingInput = sibling.querySelector('input[type="radio"]');
            sibling.classList.toggle("is-selected", Boolean(siblingInput && siblingInput.checked));
          });
        }
      };
      input.addEventListener("change", sync);
      chip.addEventListener("keydown", (event) => {
        if (event.key === " " || event.key === "Enter") {
          event.preventDefault();
          input.checked = true;
          input.dispatchEvent(new Event("change", { bubbles: true }));
        }
      });
      sync();
    });
  };

  NW.selectCarrier = function (carrier) {
    const input = document.querySelector('.carrier-chip input[value="' + carrier + '"]');
    if (!input) return;
    input.checked = true;
    input.dispatchEvent(new Event("change", { bubbles: true }));
  };

  NW.selectedCarrier = function () {
    const input = document.querySelector('.carrier-row input[name="carrier"]:checked');
    return input ? input.value : null;
  };

  NW.populateAreaLists = function (areas) {
    const list = document.getElementById("area-list");
    if (!list) return;
    list.replaceChildren();
    areas.forEach((area) => {
      const option = document.createElement("option");
      option.value = area.name;
      list.appendChild(option);
    });
  };

  NW.loadAreas = async function () {
    try {
      const areas = await NW.api("/api/v1/areas?limit=100");
      if (Array.isArray(areas) && areas.length) {
        NW.areas = areas;
        NW.populateAreaLists(areas);
        return areas;
      }
    } catch (_error) {
      /* The form still works with free text; the API resolves it. */
    }
    const fallback = [
      "Ikeja", "Agege", "Surulere", "Yaba", "Oshodi", "Lekki Phase 1", "Ajah",
      "Alimosho", "Apapa", "Lagos Island", "Victoria Island", "Ikorodu",
      "Ikoyi", "Mushin", "Festac Town", "Gbagada", "Maryland", "Ogba",
    ].map((name) => ({ name }));
    NW.areas = fallback;
    NW.populateAreaLists(fallback);
    return fallback;
  };

  NW.loadMeta = function () {
    if (!metaPromise) {
      metaPromise = NW.api("/api/v1/meta").then((meta) => {
        NW.meta = meta;
        return meta;
      });
    }
    return metaPromise;
  };

  NW.initMetaUI = async function () {
    try {
      const meta = await NW.loadMeta();
      const banners = NW.$$("#demo-banner");
      banners.forEach((banner) => {
        banner.hidden = !meta.demo_mode;
        if (meta.demo_mode && meta.demo_seed_active) {
          const span = banner.querySelector("span");
          if (span) {
            span.textContent = "Demo mode. Showing simulated reports for illustration. Not live coverage.";
          }
        } else if (meta.demo_mode) {
          const span = banner.querySelector("span");
          if (span) {
            span.textContent = "Demo mode is on. Real reports exist, so simulated reports are ignored.";
          }
        }
      });

      const status = document.getElementById("meta-status");
      if (status) {
        const bits = [];
        if (meta.demo_mode) bits.push("Demo data may be shown and is labelled.");
        const ncc = meta.last_sync && meta.last_sync.ncc_ingest;
        if (ncc && ncc.finished_at) {
          bits.push(
            ncc.status === "error"
              ? "NCC sync failed " + NW.formatAgo(ncc.finished_at) + ". Showing the last saved data."
              : "NCC outage data synced " + NW.formatAgo(ncc.finished_at) + "."
          );
        } else {
          bits.push("NCC outage data has not synced yet.");
        }
        const tower = meta.last_sync && meta.last_sync.tower_ingest;
        if (tower && tower.finished_at) {
          bits.push("Tower data " + NW.formatAgo(tower.finished_at) + ".");
        }
        status.textContent = bits.join(" ");
      }

      const privacyLink = document.querySelector("[data-privacy-email]");
      if (privacyLink && meta.privacy_contact_email) {
        privacyLink.textContent = meta.privacy_contact_email;
        privacyLink.href = "mailto:" + meta.privacy_contact_email;
      }
    } catch (_error) {
      /* Metadata is optional; the product remains usable. */
    }
  };

  NW.copyText = async function (text) {
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(text);
        return true;
      }
    } catch (_error) {
      /* fall through */
    }
    try {
      const area = document.createElement("textarea");
      area.value = text;
      area.setAttribute("readonly", "");
      area.style.position = "fixed";
      area.style.opacity = "0";
      document.body.appendChild(area);
      area.select();
      const ok = document.execCommand("copy");
      area.remove();
      return ok;
    } catch (_error) {
      return false;
    }
  };

  NW.toast = function (message) {
    const existing = document.querySelector(".toast");
    if (existing) existing.remove();
    const toast = document.createElement("div");
    toast.className = "toast";
    toast.setAttribute("role", "status");
    toast.textContent = message;
    document.body.appendChild(toast);
    setTimeout(() => toast.classList.add("toast--show"), 20);
    setTimeout(() => {
      toast.classList.remove("toast--show");
      setTimeout(() => toast.remove(), 250);
    }, 2800);
  };

  NW.init = async function () {
    NW.$$("[data-year]").forEach((el) => { el.textContent = String(new Date().getFullYear()); });
    NW.initCarrierChips(document);
    NW.loadAreas();
    await NW.initMetaUI();
  };

  document.addEventListener("DOMContentLoaded", () => { NW.init(); });
  window.NetWatch = NW;
})();
