/* Operator dashboard. Small, read-mostly, and key-protected when configured. */
(function () {
  "use strict";

  const JOB_LABELS = {
    scoring: "Scoring",
    ncc_ingest: "NCC incidents",
    tower_ingest: "Cell towers",
    retention: "Retention"
  };

  document.addEventListener("DOMContentLoaded", function () {
    const NW = window.NetWatch;
    const gate = document.getElementById("admin-gate");
    const gateForm = document.getElementById("admin-key-form");
    const keyInput = document.getElementById("admin-key");
    const dashboard = document.getElementById("admin-dashboard");
    const errorBox = document.getElementById("admin-error");
    const warning = document.getElementById("admin-warning");
    const summary = document.getElementById("admin-summary");
    const serverTime = document.getElementById("server-time");
    const syncBody = document.getElementById("sync-body");
    const recentBody = document.getElementById("recent-body");
    const jobMessage = document.getElementById("job-message");
    let key = sessionStorage.getItem("netwatch_admin_key") || "";

    function showError(message) {
      errorBox.textContent = message;
      errorBox.hidden = false;
    }

    function clearError() {
      errorBox.hidden = true;
      errorBox.textContent = "";
    }

    function showGate() {
      gate.hidden = false;
      dashboard.hidden = true;
      setTimeout(() => keyInput.focus(), 30);
    }

    function headers() {
      return key ? { "X-Admin-Key": key } : {};
    }

    function setText(selector, value) {
      const el = document.querySelector(selector);
      if (el) el.textContent = String(value);
    }

    function kvList(target, entries) {
      target.replaceChildren();
      entries.forEach(([label, value]) => {
        const li = document.createElement("li");
        const span = document.createElement("span");
        span.textContent = label;
        const strong = document.createElement("strong");
        strong.textContent = String(value);
        li.append(span, strong);
        target.appendChild(li);
      });
    }

    function renderSync(lastSync) {
      syncBody.replaceChildren();
      Object.keys(JOB_LABELS).forEach((job) => {
        const row = document.createElement("tr");
        const entry = lastSync ? lastSync[job] : null;
        const cells = [];
        const jobCell = document.createElement("td");
        jobCell.innerHTML = "<strong></strong>";
        jobCell.querySelector("strong").textContent = JOB_LABELS[job];
        cells.push(jobCell);

        const statusCell = document.createElement("td");
        if (entry) {
          const pill = document.createElement("span");
          pill.className = "status-pill status-pill--" + (entry.status || "unknown");
          pill.textContent = entry.status || "unknown";
          statusCell.appendChild(pill);
        } else {
          statusCell.textContent = "never";
        }
        cells.push(statusCell);

        const timeCell = document.createElement("td");
        timeCell.textContent = entry && entry.finished_at ? NW.formatAgo(entry.finished_at) : "Not available";
        if (entry && entry.finished_at) timeCell.title = NW.formatDateTime(entry.finished_at);
        cells.push(timeCell);

        const recordsCell = document.createElement("td");
        recordsCell.textContent = entry ? String(entry.records_processed || 0) : "Not available";
        cells.push(recordsCell);

        const errorCell = document.createElement("td");
        errorCell.textContent = entry && entry.error ? entry.error : "None";
        errorCell.title = entry && entry.error ? entry.error : "";
        cells.push(errorCell);

        cells.forEach((cell) => row.appendChild(cell));
        syncBody.appendChild(row);
      });
    }

    function renderRecent(rows) {
      recentBody.replaceChildren();
      if (!rows || !rows.length) {
        const row = document.createElement("tr");
        const cell = document.createElement("td");
        cell.colSpan = 5;
        cell.textContent = "No reports yet.";
        row.appendChild(cell);
        recentBody.appendChild(row);
        return;
      }
      rows.forEach((report) => {
        const row = document.createElement("tr");
        const carrier = document.createElement("td");
        carrier.innerHTML = "<strong></strong>";
        carrier.querySelector("strong").textContent = report.carrier + (report.is_seed ? " · demo" : "");
        row.appendChild(carrier);

        const issue = document.createElement("td");
        issue.textContent = report.issue_type === "working"
          ? "Working normally"
          : report.issue_type.replace(/_/g, " ");
        row.appendChild(issue);

        const area = document.createElement("td");
        area.textContent = report.area_name || "Not available";
        row.appendChild(area);

        const channel = document.createElement("td");
        channel.textContent = report.source_channel + (report.is_retrospective ? " · retro" : "");
        row.appendChild(channel);

        const occurred = document.createElement("td");
        occurred.textContent = NW.formatAgo(report.occurred_at);
        occurred.title = NW.formatDateTime(report.occurred_at);
        row.appendChild(occurred);

        recentBody.appendChild(row);
      });
    }

    function render(status, recent) {
      clearError();
      gate.hidden = true;
      dashboard.hidden = false;

      if (!status.admin_key_required) {
        warning.hidden = false;
        warning.textContent =
          "ADMIN_API_KEY is not configured. This dashboard and its job triggers are open to anyone who can reach this host. Set it before a public deployment.";
      } else {
        warning.hidden = true;
      }

      summary.textContent =
        status.real_report_count + " real report" + (status.real_report_count === 1 ? "" : "s") +
        " · " + status.seed_report_count + " seed · " +
        (status.demo_seed_active ? "demo seed is being served" : "seed is not being served") + ".";
      serverTime.textContent = "Server time: " + NW.formatDateTime(status.server_time);

      document.querySelectorAll("[data-stat]").forEach((el) => {
        el.textContent = String(status[el.getAttribute("data-stat")] ?? "Not available");
      });

      kvList(
        document.getElementById("carrier-list"),
        Object.entries(status.reports_by_carrier || {}).map(([name, count]) => [name, count])
      );
      kvList(
        document.getElementById("issue-list"),
        Object.entries(status.reports_by_issue_type || {}).map(([name, count]) => [
          name === "working" ? "Working normally" : name.replace(/_/g, " "),
          count
        ])
      );
      kvList(document.getElementById("data-state-list"), [
        ["Demo mode", status.demo_mode ? "on" : "off"],
        ["Demo seed active", status.demo_seed_active ? "yes" : "no"],
        ["Seed reports", status.seed_report_count],
        ["Real reports", status.real_report_count],
        ["Admin key", status.admin_key_required ? "set" : "not set"],
      ]);
      kvList(document.getElementById("context-list"), [
        ["Towers", status.total_towers],
        ["Active incidents", status.active_incidents],
        ["Scored cells", status.scored_cells],
        ["Channels", Object.entries(status.reports_by_channel || {}).map(([k, v]) => k + " " + v).join(" · ") || "Not available"],
      ]);

      renderSync(status.last_sync || {});
      renderRecent(recent);
    }

    async function load() {
      clearError();
      try {
        const [status, recent] = await Promise.all([
          NW.api("/api/v1/admin/status", { headers: headers() }),
          NW.api("/api/v1/admin/recent-reports?limit=25", { headers: headers() }),
        ]);
        render(status, recent);
      } catch (error) {
        if (error.status === 401) {
          sessionStorage.removeItem("netwatch_admin_key");
          key = "";
          showGate();
          return;
        }
        showError(NW.errorText(error));
      }
    }

    gateForm.addEventListener("submit", function (event) {
      event.preventDefault();
      const entered = keyInput.value.trim();
      if (!entered) return;
      key = entered;
      sessionStorage.setItem("netwatch_admin_key", key);
      load();
    });

    document.getElementById("refresh-status").addEventListener("click", load);

    document.querySelectorAll("[data-job]").forEach((button) => {
      button.addEventListener("click", async function () {
        const job = button.getAttribute("data-job");
        button.disabled = true;
        jobMessage.textContent = "Starting " + job + "…";
        try {
          const result = await NW.api("/api/v1/admin/jobs/" + job + "/run", {
            method: "POST",
            headers: headers(),
          });
          jobMessage.textContent = result.message || "Job started.";
          setTimeout(load, 1800);
          setTimeout(load, 7000);
        } catch (error) {
          if (error.status === 401) {
            showGate();
          } else {
            jobMessage.textContent = NW.errorText(error);
          }
        } finally {
          button.disabled = false;
        }
      });
    });

    if (key) load();
    else {
      // If no key is configured, the API will answer without one.
      load();
    }
  });
})();
