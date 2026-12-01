/* Report form: quick, no account, with a real location fallback. */
(function () {
  "use strict";

  const ISSUE_LABELS = {
    working: "Working normally",
    no_signal: "No signal",
    no_data: "No data",
    both: "No signal or data",
    weak: "Slow / weak"
  };

  document.addEventListener("DOMContentLoaded", function () {
    const NW = window.NetWatch;
    const form = document.getElementById("report-form");
    if (!form) return;

    const areaInput = document.getElementById("report-area");
    const locateBtn = document.getElementById("locate-btn");
    const locationStatus = document.getElementById("location-status");
    const locationBox = document.querySelector(".location-box");
    const earlierWrap = document.getElementById("earlier-wrap");
    const occurredInput = document.getElementById("occurred-at");
    const errorBox = document.getElementById("form-error");
    const submitBtn = document.getElementById("submit-report");
    const success = document.getElementById("report-success");
    const successSummary = document.getElementById("success-summary");
    const successCheck = document.getElementById("success-check");
    const another = document.getElementById("report-another");
    const submitLabel = submitBtn.querySelector(".btn-label");
    const defaultSubmitLabel = submitLabel.textContent;

    let coords = null;
    let submitting = false;
    let lastResult = null;

    function toLocalInput(date) {
      const pad = (n) => String(n).padStart(2, "0");
      return (
        date.getFullYear() + "-" + pad(date.getMonth() + 1) + "-" + pad(date.getDate()) +
        "T" + pad(date.getHours()) + ":" + pad(date.getMinutes())
      );
    }

    function setEarlierDefaults() {
      const now = new Date();
      const yesterday = new Date(now.getTime() - 24 * 60 * 60 * 1000);
      occurredInput.max = toLocalInput(now);
      occurredInput.min = toLocalInput(yesterday);
      if (!occurredInput.value) {
        occurredInput.value = toLocalInput(new Date(now.getTime() - 60 * 60 * 1000));
      }
    }

    function syncIssueCards() {
      NW.$$(".issue-card", form).forEach((card) => {
        const input = card.querySelector('input[type="radio"]');
        card.classList.toggle("is-selected", Boolean(input && input.checked));
      });
    }

    function syncWhen() {
      NW.$$(".segment", form).forEach((segment) => {
        const input = segment.querySelector('input[type="radio"]');
        segment.classList.toggle("is-selected", Boolean(input && input.checked));
      });
      const isEarlier = Boolean(form.querySelector('input[name="when"]:checked[value="earlier"]'));
      earlierWrap.hidden = !isEarlier;
      if (isEarlier) setEarlierDefaults();
    }

    NW.$$(".issue-card input", form).forEach((input) => input.addEventListener("change", syncIssueCards));
    NW.$$('input[name="when"]', form).forEach((input) => input.addEventListener("change", syncWhen));
    syncIssueCards();
    syncWhen();
    setEarlierDefaults();

    function showError(message) {
      errorBox.textContent = message;
      errorBox.hidden = false;
      errorBox.scrollIntoView({ behavior: "smooth", block: "center" });
    }

    function clearError() {
      errorBox.hidden = true;
      errorBox.textContent = "";
    }

    function clearCoords(message) {
      coords = null;
      locationBox.classList.remove("is-located");
      locationStatus.classList.remove("is-good");
      locateBtn.setAttribute("aria-pressed", "false");
      if (message) locationStatus.textContent = message;
    }

    areaInput.addEventListener("input", function () {
      if (coords) clearCoords("Using the area name. Your exact location will not be stored.");
    });

    locateBtn.addEventListener("click", function () {
      if (!navigator.geolocation) {
        clearCoords("Location is not available in this browser. Pick an area instead.");
        areaInput.focus();
        return;
      }
      locateBtn.disabled = true;
      locateBtn.classList.add("is-locating");
      locationStatus.textContent = "Finding your location…";
      navigator.geolocation.getCurrentPosition(
        function (position) {
          locateBtn.disabled = false;
          locateBtn.classList.remove("is-locating");
          coords = {
            lat: position.coords.latitude,
            lon: position.coords.longitude
          };
          areaInput.value = "";
          locationBox.classList.add("is-located");
          locationStatus.classList.add("is-good");
          locateBtn.setAttribute("aria-pressed", "true");
          const accuracy = position.coords.accuracy
            ? " (±" + Math.round(position.coords.accuracy) + "m)"
            : "";
          locationStatus.textContent =
            "Location added" + accuracy + ". We store it rounded to about 110m.";
        },
        function (error) {
          locateBtn.disabled = false;
          locateBtn.classList.remove("is-locating");
          const message =
            error && error.code === 1
              ? "Location permission was denied. Pick an area instead."
              : "We couldn't get your location. Pick an area instead.";
          clearCoords(message);
          areaInput.focus();
        },
        { enableHighAccuracy: false, timeout: 12000, maximumAge: 60000 }
      );
    });

    function buildOccurredAt() {
      const isEarlier = Boolean(form.querySelector('input[name="when"]:checked[value="earlier"]'));
      if (!isEarlier) return null;
      if (!occurredInput.value) {
        throw new Error("Enter an approximate time, or switch to Now.");
      }
      const occurred = new Date(occurredInput.value);
      if (Number.isNaN(occurred.getTime())) {
        throw new Error("That time doesn't look right. Enter it again.");
      }
      const now = new Date();
      if (occurred.getTime() > now.getTime() + 60 * 1000) {
        throw new Error("The time cannot be in the future.");
      }
      if (now.getTime() - occurred.getTime() > 24 * 60 * 60 * 1000 + 60 * 1000) {
        throw new Error("Reports can look back at most 24 hours. Choose a more recent time.");
      }
      return occurred.toISOString();
    }

    async function resolveArea(areaName) {
      try {
        return await NW.api("/api/v1/areas/resolve?q=" + encodeURIComponent(areaName));
      } catch (error) {
        if (error.status === 404) {
          const detail = error.detail;
          let message = "We couldn't find that area in Lagos. Try a nearby area.";
          if (detail && detail.suggestions && detail.suggestions.length) {
            message += " Did you mean " + detail.suggestions.slice(0, 3).map((s) => s.name).join(", ") + "?";
          }
          throw new Error(message);
        }
        throw error;
      }
    }

    form.addEventListener("submit", async function (event) {
      event.preventDefault();
      if (submitting) return;
      clearError();

      const carrier = NW.selectedCarrier();
      const issueInput = form.querySelector('input[name="issue_type"]:checked');
      if (!carrier) {
        showError("Choose your carrier first.");
        return;
      }
      if (!issueInput) {
        showError("Choose how the service was: working, no signal, no data, both, or slow/weak.");
        document.querySelector(".issue-grid").scrollIntoView({ behavior: "smooth", block: "center" });
        return;
      }

      let lat = coords ? coords.lat : null;
      let lon = coords ? coords.lon : null;
      let areaName = null;

      if (!coords) {
        areaName = areaInput.value.trim();
        if (!areaName) {
          showError("Use your current location or pick an area.");
          areaInput.focus();
          return;
        }
      }

      let occurredAt;
      try {
        occurredAt = buildOccurredAt();
      } catch (error) {
        showError(error.message);
        return;
      }

      submitting = true;
      submitBtn.disabled = true;
      submitBtn.classList.add("is-loading");
      submitLabel.textContent = "Sending…";

      try {
        if (!coords) {
          const resolved = await resolveArea(areaName);
          lat = resolved.lat;
          lon = resolved.lon;
          areaName = resolved.name;
        }

        const payload = {
          carrier: carrier,
          issue_type: issueInput.value,
          lat: lat,
          lon: lon
        };
        if (areaName && !coords) payload.area_name = areaName;
        if (occurredAt) payload.occurred_at = occurredAt;

        const report = await NW.api("/api/v1/reports", {
          method: "POST",
          body: payload
        });

        lastResult = report;
        const issueLabel = ISSUE_LABELS[report.issue_type] || report.issue_type;
        successSummary.textContent =
          report.carrier + " · " + issueLabel + " · " + (report.area_name || "your area") +
          ". Recorded " + (report.is_retrospective ? "as an earlier report" : "just now") + ".";
        const checkParams = new URLSearchParams();
        if (report.area_name) checkParams.set("area_name", report.area_name);
        checkParams.set("carrier", report.carrier);
        successCheck.href = "/coverage.html?" + checkParams.toString();
        form.hidden = true;
        success.hidden = false;
        success.scrollIntoView({ behavior: "smooth", block: "start" });
        const heading = success.querySelector("h2");
        if (heading) {
          heading.setAttribute("tabindex", "-1");
          heading.focus({ preventScroll: true });
        }
      } catch (error) {
        showError(NW.errorText(error));
      } finally {
        submitting = false;
        submitBtn.disabled = false;
        submitBtn.classList.remove("is-loading");
        submitLabel.textContent = defaultSubmitLabel;
      }
    });

    another.addEventListener("click", function () {
      success.hidden = true;
      form.hidden = false;
      form.reset();
      coords = null;
      lastResult = null;
      locationBox.classList.remove("is-located");
      locationStatus.classList.remove("is-good");
      locationStatus.textContent =
        "We ask only when you tap. Your location is rounded before storage.";
      locateBtn.setAttribute("aria-pressed", "false");
      occurredInput.value = "";
      setEarlierDefaults();
      syncIssueCards();
      syncWhen();
      clearError();
      window.scrollTo({ top: 0, behavior: "smooth" });
      document.getElementById("report-area").focus({ preventScroll: true });
    });

    // Deep links from a check result.
    const paramArea = NW.getParam("area") || NW.getParam("area_name");
    const paramCarrier = NW.getParam("carrier");
    const paramIssue = NW.getParam("issue");
    if (paramArea) areaInput.value = paramArea;
    if (paramCarrier) NW.selectCarrier(paramCarrier);
    if (paramIssue) {
      const issue = form.querySelector('input[name="issue_type"][value="' + paramIssue + '"]');
      if (issue) {
        issue.checked = true;
        syncIssueCards();
      }
    }
    if (paramArea || paramCarrier) {
      document.getElementById("main").scrollIntoView({ block: "start" });
    }
  });
})();
