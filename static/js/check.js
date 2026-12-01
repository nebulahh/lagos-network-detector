/* Check result: verdict first, evidence second, provenance always. */
(function () {
  "use strict";

  const RISK_LABELS = {
    high: "High reported risk",
    medium: "Medium reported risk",
    low: "Low reported risk",
    unknown: "Not enough data"
  };

  const CONFIDENCE_LABELS = {
    high: "High",
    medium: "Medium",
    low: "Low",
    insufficient: "Insufficient evidence"
  };

  function iconFor(data) {
    if (data.has_official_outage) return "shield";
    if (data.not_enough_data) return "signal-low";
    if (data.risk_level === "high") return "signal-off";
    if (data.risk_level === "medium") return "signal-low";
    if (data.classification === "structural") return "layers";
    if (data.risk_level === "low") return "signal";
    return "signal-low";
  }

  function verdictFor(data) {
    if (data.has_official_outage) return "Official outage active.";
    if (data.not_enough_data) return "Not enough data yet.";
    if (data.risk_level === "high") return data.carrier_display + " may not work here.";
    if (data.risk_level === "medium") return data.carrier_display + " may struggle here.";
    return "No strong problem reported for " + data.carrier_display + " here.";
  }

  function typeFor(data) {
    if (data.has_official_outage) {
      if (data.structural_history) {
        return "An NCC outage is active. Reports also show recurring problems in this area.";
      }
      return "An NCC outage is active. The incident may affect service in this area.";
    }
    if (data.not_enough_data) {
      return "Fewer than three nearby reports. There is not enough information to set a risk level.";
    }
    if (data.classification === "structural") {
      return "Reports of problems appear across several weeks.";
    }
    if (data.classification === "mostly_working") {
      return "Recent reports say service was working normally.";
    }
    if (data.classification === "temporary") {
      return "Reports of problems have increased recently.";
    }
    return "Not enough data to classify this yet.";
  }

  function meterFor(data) {
    if (data.has_official_outage) return 5;
    if (data.not_enough_data) return 0;
    if (data.risk_level === "high") return 5;
    if (data.risk_level === "medium") return 3;
    if (data.risk_level === "low") return 1;
    return 0;
  }

  document.addEventListener("DOMContentLoaded", function () {
    const NW = window.NetWatch;
    const form = document.getElementById("check-form");
    if (!form) return;

    const areaInput = document.getElementById("check-area");
    const latInput = document.getElementById("check-lat");
    const lonInput = document.getElementById("check-lon");
    const locateBtn = document.getElementById("check-locate");
    const locationNote = document.getElementById("check-location-note");
    const empty = document.getElementById("result-empty");
    const loading = document.getElementById("result-loading");
    const errorBox = document.getElementById("result-error");
    const content = document.getElementById("result-content");
    const region = document.getElementById("result-region");
    const submitBtn = document.getElementById("check-submit");
    const template = document.getElementById("result-template");
    let busy = false;

    function setState(state) {
      empty.hidden = state !== "empty";
      loading.hidden = state !== "loading";
      errorBox.hidden = state !== "error";
      content.hidden = state !== "content";
      region.setAttribute("aria-busy", state === "loading" ? "true" : "false");
    }

    function clearError() {
      errorBox.textContent = "";
      errorBox.hidden = true;
    }

    function showError(message, suggestions) {
      errorBox.replaceChildren();
      const p = document.createElement("p");
      p.textContent = message;
      errorBox.appendChild(p);
      if (suggestions && suggestions.length) {
        const label = document.createElement("p");
        label.className = "field-hint";
        label.textContent = "Try one of these:";
        errorBox.appendChild(label);
        const wrap = document.createElement("div");
        wrap.className = "empty-chips";
        suggestions.slice(0, 5).forEach((suggestion) => {
          const button = document.createElement("button");
          button.type = "button";
          button.className = "chip-button";
          button.textContent = suggestion.name;
          button.addEventListener("click", function () {
            areaInput.value = suggestion.name;
            latInput.value = "";
            lonInput.value = "";
            runCheck();
          });
          wrap.appendChild(button);
        });
        errorBox.appendChild(wrap);
      }
      setState("error");
      errorBox.scrollIntoView({ behavior: "smooth", block: "center" });
    }

    function updateUrl(area, carrier, lat, lon) {
      const params = new URLSearchParams();
      params.set("carrier", carrier);
      if (lat != null && lon != null) {
        params.set("lat", Number(lat).toFixed(3));
        params.set("lon", Number(lon).toFixed(3));
      } else if (area) {
        params.set("area_name", area);
      }
      try {
        window.history.replaceState(null, "", "/coverage.html?" + params.toString());
      } catch (_error) {
        /* non-fatal */
      }
    }

    function renderResult(data) {
      const fragment = template.content.cloneNode(true);
      const card = fragment.querySelector("#result-card");
      card.classList.add("risk-" + (data.risk_level || "unknown"));
      if (data.has_official_outage) card.classList.add("is-official");
      if (data.is_demo) card.classList.add("is-demo");

      const iconUse = card.querySelector("[data-icon-wrap] use");
      if (iconUse) iconUse.setAttribute("href", "/icons.svg#" + iconFor(data));

      card.querySelector("[data-carrier]").textContent = data.carrier_display;
      card.querySelector("[data-area]").textContent = data.area_name;
      card.querySelector("[data-verdict]").textContent = verdictFor(data);
      card.querySelector("[data-type]").textContent = typeFor(data);

      const riskBadge = card.querySelector("[data-risk-badge]");
      riskBadge.textContent = data.has_official_outage ? "Official outage" : RISK_LABELS[data.risk_level] || "Unknown";
      riskBadge.classList.add("badge--risk");
      if (data.not_enough_data) {
        riskBadge.classList.remove("badge--risk");
        riskBadge.classList.add("badge--muted");
      }

      const confidenceBadge = card.querySelector("[data-confidence-badge]");
      confidenceBadge.textContent = "Confidence: " + (CONFIDENCE_LABELS[data.confidence] || data.confidence);

      if (data.is_demo) {
        const demoBadge = card.querySelector("[data-demo-badge]");
        demoBadge.hidden = false;
        demoBadge.textContent = "Simulated data";
      }

      const bars = card.querySelectorAll("[data-meter] span");
      const filled = meterFor(data);
      bars.forEach((bar, index) => bar.classList.toggle("on", index < filled));

      const count = Number(data.report_count) || 0;
      card.querySelector("[data-count]").textContent = count === 0 ? "None yet" : count + (count === 1 ? " report" : " reports");
      card.querySelector("[data-working-count]").textContent = data.working_report_count == null
        ? "Update the app"
        : String(data.working_report_count);
      card.querySelector("[data-problem-count]").textContent = data.problem_report_count == null
        ? "Update the app"
        : String(data.problem_report_count);
      card.querySelector("[data-latest]").textContent = data.latest_report_at ? NW.formatAgo(data.latest_report_at) : "No reports";
      card.querySelector("[data-confidence]").textContent = CONFIDENCE_LABELS[data.confidence] || data.confidence;
      card.querySelector("[data-coverage]").textContent = data.coverage_note || "";

      const incidentPanel = card.querySelector("[data-incident]");
      const noIncident = card.querySelector("[data-no-incident]");
      if (data.active_incident) {
        incidentPanel.hidden = false;
        noIncident.hidden = true;
        const incident = data.active_incident;
        card.querySelector("[data-incident-title]").textContent = incident.title || incident.affected_area;
        card.querySelector("[data-incident-cause]").textContent = incident.cause || "Not provided";
        card.querySelector("[data-incident-started]").textContent = incident.started_at
          ? NW.formatDateTime(incident.started_at)
          : "Not provided";
        card.querySelector("[data-incident-eta]").textContent = incident.expected_restoration
          ? NW.formatDateTime(incident.expected_restoration)
          : "Not provided by NCC";
      } else {
        incidentPanel.hidden = true;
        noIncident.hidden = false;
        const noText = noIncident.querySelector("span");
        if (noText) noText.textContent = "No official NCC outage listed for this area.";
      }

      const towerWrap = card.querySelector("[data-tower-wrap]");
      const towerText = card.querySelector("[data-tower]");
      if (data.tower_context_note) {
        towerWrap.hidden = false;
        towerText.textContent = data.tower_context_note;
      } else {
        towerWrap.hidden = true;
      }

      const reportLink = card.querySelector("[data-report-link]");
      const params = new URLSearchParams();
      if (data.area_name) params.set("area", data.area_name);
      params.set("carrier", data.carrier);
      reportLink.href = "/report.html?" + params.toString();

      const copyButton = card.querySelector("[data-copy-link]");
      copyButton.addEventListener("click", async function () {
        const ok = await NW.copyText(window.location.href);
        NW.toast(ok ? "Link copied." : "Could not copy the link.");
      });

      card.querySelector("[data-provenance]").textContent =
        (data.attribution || "Cell tower data from OpenCellID, licensed under CC BY-SA 4.0.") +
        " Official incidents from the NCC Major Outages Portal.";
      card.querySelector("[data-scored]").textContent = data.last_scored_at
        ? "Data refreshed " + NW.formatAgo(data.last_scored_at) + "."
        : "Scores refresh every 15 minutes.";

      content.replaceChildren(fragment);
      content.hidden = false;
      setState("content");
      region.hidden = false;

      const heading = content.querySelector("[data-verdict]");
      if (heading) heading.focus({ preventScroll: true });
      content.scrollIntoView({ behavior: "smooth", block: "start" });
      document.title = data.carrier_display + " in " + data.area_name + ": NetWatch Lagos";
    }

    async function runCheck() {
      if (busy) return;
      clearError();

      const carrier = NW.selectedCarrier();
      if (!carrier) {
        showError("Choose a carrier first.");
        return;
      }

      const lat = latInput.value.trim();
      const lon = lonInput.value.trim();
      const area = areaInput.value.trim();
      if (!area && (!lat || !lon)) {
        showError("Enter an area, or tap the pin to check near you.");
        if (!area) areaInput.focus();
        return;
      }

      const params = new URLSearchParams();
      params.set("carrier", carrier);
      if (lat && lon) {
        params.set("lat", Number(lat).toFixed(3));
        params.set("lon", Number(lon).toFixed(3));
      } else {
        params.set("area_name", area);
      }

      busy = true;
      submitBtn.disabled = true;
      content.replaceChildren();
      content.hidden = true;
      setState("loading");
      region.hidden = false;
      loading.scrollIntoView({ behavior: "smooth", block: "start" });

      try {
        const data = await NW.api("/api/v1/check?" + params.toString());
        updateUrl(area, carrier, lat && lon ? lat : null, lat && lon ? lon : null);
        renderResult(data);
      } catch (error) {
        if (error.status === 404 && error.suggestions && error.suggestions.length) {
          showError(error.message, error.suggestions);
        } else if (error.status === 404) {
          showError("We couldn't find that area in Lagos. Try a nearby area.");
        } else {
          showError(NW.errorText(error));
        }
      } finally {
        busy = false;
        submitBtn.disabled = false;
      }
    }

    form.addEventListener("submit", function (event) {
      event.preventDefault();
      runCheck();
    });

    areaInput.addEventListener("input", function () {
      if (latInput.value || lonInput.value) {
        latInput.value = "";
        lonInput.value = "";
        locationNote.textContent = "Using the area name. Or tap the pin to check near you.";
      }
    });

    locateBtn.addEventListener("click", function () {
      if (!navigator.geolocation) {
        locationNote.textContent = "Location is not available in this browser. Pick an area instead.";
        return;
      }
      locateBtn.disabled = true;
      locateBtn.classList.add("is-locating");
      locationNote.textContent = "Finding your location…";
      navigator.geolocation.getCurrentPosition(
        function (position) {
          locateBtn.disabled = false;
          locateBtn.classList.remove("is-locating");
          latInput.value = position.coords.latitude.toFixed(3);
          lonInput.value = position.coords.longitude.toFixed(3);
          areaInput.value = "";
          locationNote.textContent = "Using your current location, rounded to about 110m.";
          locateBtn.setAttribute("aria-pressed", "true");
        },
        function () {
          locateBtn.disabled = false;
          locateBtn.classList.remove("is-locating");
          locationNote.textContent = "We couldn't get your location. Pick an area instead.";
        },
        { enableHighAccuracy: false, timeout: 12000, maximumAge: 60000 }
      );
    });

    NW.$$("[data-demo-check]").forEach((button) => {
      button.addEventListener("click", function () {
        const parts = button.getAttribute("data-demo-check").split("|");
        areaInput.value = parts[0] || "";
        latInput.value = "";
        lonInput.value = "";
        NW.selectCarrier(parts[1] || "MTN");
        runCheck();
      });
    });

    // Auto-run for shared/deep links.
    const paramArea = NW.getParam("area_name") || NW.getParam("area");
    const paramCarrier = NW.getParam("carrier");
    const paramLat = NW.getParam("lat");
    const paramLon = NW.getParam("lon");
    if (paramCarrier) NW.selectCarrier(paramCarrier);
    if (paramArea) {
      areaInput.value = paramArea;
    } else if (paramLat && paramLon) {
      latInput.value = paramLat;
      lonInput.value = paramLon;
      locationNote.textContent = "Using a shared location, rounded to about 110m.";
    }
    if (paramCarrier && (paramArea || (paramLat && paramLon))) {
      runCheck();
    } else {
      setState("empty");
    }
  });
})();
