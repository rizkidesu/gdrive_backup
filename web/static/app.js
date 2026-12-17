(function () {
  "use strict";

  const THEME_KEY = "backup_ui_theme";
  const rootEl = document.documentElement;
  const themeButtons = document.querySelectorAll(".js-theme-toggle");
  const devModeToggle = document.getElementById("dev-mode-toggle");
  const devModeLabel = document.getElementById("dev-mode-label");
  const navToggle = document.getElementById("nav-toggle");
  const siteSidebar = document.getElementById("site-sidebar");
  const sidebarBackdrop = document.getElementById("sidebar-backdrop");
  const siteNav = document.getElementById("site-nav");
  const navLinks = document.querySelectorAll("#site-nav .nav-link");
  const logoutBtn = document.getElementById("logout-btn");

  const loginView = document.getElementById("login-view");
  const appView = document.getElementById("app-view");
  const loginForm = document.getElementById("login-form");
  const loginPassword = document.getElementById("login-password");
  const loginError = document.getElementById("login-error");
  const defaultPwBanner = document.getElementById("default-pw-banner");

  const heroRunNowBtn = document.getElementById("hero-run-now-btn");
  const heroRefreshBtn = document.getElementById("hero-refresh-btn");

  const kpiDriveDot = document.getElementById("kpi-drive-dot");
  const kpiDriveValue = document.getElementById("kpi-drive-value");
  const kpiDriveSub = document.getElementById("kpi-drive-sub");
  const kpiCronValue = document.getElementById("kpi-cron-value");
  const kpiCronSub = document.getElementById("kpi-cron-sub");
  const kpiProjectsValue = document.getElementById("kpi-projects-value");
  const kpiProjectsSub = document.getElementById("kpi-projects-sub");
  const kpiLastValue = document.getElementById("kpi-last-value");
  const kpiLastSub = document.getElementById("kpi-last-sub");

  const driveBadge = document.getElementById("drive-status-badge");
  const activeRemoteReadout = document.getElementById("active-remote-readout");
  const devRemoteReadout = document.getElementById("dev-remote-readout");
  const registeredRemotesReadout = document.getElementById("registered-remotes-readout");
  const quotaReadout = document.getElementById("quota-readout");
  const archiveTargetPill = document.getElementById("archive-target-pill");
  const driveFeedback = document.getElementById("drive-feedback");
  const openOauthBtn = document.getElementById("open-oauth-btn");
  const testRemoteBtn = document.getElementById("test-remote-btn");
  const disconnectRemoteBtn = document.getElementById("disconnect-remote-btn");

  const settingsForm = document.getElementById("settings-form");
  const settingsFeedback = document.getElementById("settings-feedback");
  const saveSettingsBtn = document.getElementById("save-settings-btn");
  const cfgSimpleTime = document.getElementById("cfg-simple-time");
  const cfgSimpleFolder = document.getElementById("cfg-simple-folder");
  const cfgRemote = document.getElementById("cfg-remote");
  const cfgArchive = document.getElementById("cfg-archive");
  const cfgCron = document.getElementById("cfg-cron");
  const cfgBwlimit = document.getElementById("cfg-bwlimit");
  const cfgGzip = document.getElementById("cfg-gzip");
  const cfgTrash = document.getElementById("cfg-trash");
  const cfgExcludes = document.getElementById("cfg-excludes");

  const projectsState = document.getElementById("projects-state");
  const projectsList = document.getElementById("projects-list");

  const jobBadge = document.getElementById("job-status-badge");
  const runNowBtn = document.getElementById("run-now-btn");
  const runDryBtn = document.getElementById("run-dry-btn");
  const refreshBtn = document.getElementById("refresh-btn");
  const jobFeedback = document.getElementById("job-feedback");
  const lastTimeVal = document.getElementById("last-time-val");
  const lastModeVal = document.getElementById("last-mode-val");
  const lastSizeVal = document.getElementById("last-size-val");
  const lastMsgVal = document.getElementById("last-msg-val");
  const logState = document.getElementById("log-state");
  const logOutput = document.getElementById("log-output");

  const oauthDialog = document.getElementById("oauth-dialog");
  const oauthCloseBtn = document.getElementById("oauth-close-btn");
  const oauthStartForm = document.getElementById("oauth-start-form");
  const oauthRemoteName = document.getElementById("oauth-remote-name");
  const oauthScope = document.getElementById("oauth-scope");
  const oauthEnvBanner = document.getElementById("oauth-env-banner");
  const oauthEnvDevDetail = document.getElementById("oauth-env-dev-detail");
  const oauthGenerateBtn = document.getElementById("oauth-generate-btn");
  const oauthStep2 = document.getElementById("oauth-step-2");
  const oauthStatusBox = document.getElementById("oauth-status-box");
  const oauthOpenLink = document.getElementById("oauth-open-link");
  const oauthCallbackForm = document.getElementById("oauth-callback-form");
  const callbackUrlInput = document.getElementById("callback-url-input");

  const confirmDialog = document.getElementById("confirm-dialog");
  const confirmCancelBtn = document.getElementById("confirm-cancel-btn");
  const confirmProceedBtn = document.getElementById("confirm-proceed-btn");

  const devPinDialog = document.getElementById("dev-pin-dialog");
  const devPinCancelBtn = document.getElementById("dev-pin-cancel-btn");
  const devPinForm = document.getElementById("dev-pin-form");
  const devPinInput = document.getElementById("dev-pin-input");
  const devPinError = document.getElementById("dev-pin-error");
  const devPinSubmitBtn = document.getElementById("dev-pin-submit-btn");

  let oauthPollTimer = null;
  let jobPollTimer = null;
  let currentDriveRemote = "";
  let currentTargetRemoteName = "";
  let lastTriggerEl = null;

  function pad2(n) {
    return String(n).padStart(2, "0");
  }

  function parseCronToTime(cronStr) {
    const m = String(cronStr || "").trim().match(/^(\d{1,2})\s+(\d{1,2})\s+\*\s+\*\s+\*$/);
    if (!m) return "";
    const min = Number(m[1]);
    const hour = Number(m[2]);
    if (min < 0 || min > 59 || hour < 0 || hour > 23) return "";
    return pad2(hour) + ":" + pad2(min);
  }

  function formatCronHuman(cronStr) {
    const timeVal = parseCronToTime(cronStr);
    if (timeVal) {
      return "Setiap hari, " + timeVal;
    }
    return cronStr ? "Jadwal khusus (" + cronStr + ")" : "-";
  }

  function extractFolderName(remoteSpec) {
    const raw = String(remoteSpec || "").trim();
    if (!raw) return "-";
    const colonIdx = raw.indexOf(":");
    const pathPart = colonIdx >= 0 ? raw.slice(colonIdx + 1) : raw;
    const cleaned = pathPart.replace(/^\/+|\/+$/g, "");
    if (!cleaned) return "(Folder utama)";
    const parts = cleaned.split("/");
    return parts[parts.length - 1] || cleaned;
  }

  function replaceFolderInRemote(remoteSpec, newFolder) {
    const folder = String(newFolder || "").trim().replace(/^\/+|\/+$/g, "");
    if (!folder) return remoteSpec;
    const raw = String(remoteSpec || "").trim();
    if (!raw || !raw.includes(":")) {
      return "gdrive:" + folder;
    }
    const colonIdx = raw.indexOf(":");
    const remotePrefix = raw.slice(0, colonIdx + 1);
    const pathPart = raw.slice(colonIdx + 1);
    const hasLeadingSlash = pathPart.startsWith("/");
    const parts = pathPart.replace(/^\/+|\/+$/g, "").split("/").filter(Boolean);
    if (parts.length <= 1) {
      return remotePrefix + (hasLeadingSlash ? "/" : "") + folder;
    }
    parts[parts.length - 1] = folder;
    return remotePrefix + (hasLeadingSlash ? "/" : "") + parts.join("/");
  }

  function applyTheme(theme) {
    const chosen = theme === "light" ? "light" : "dark";
    rootEl.setAttribute("data-theme", chosen);
    themeButtons.forEach((btn) => {
      btn.setAttribute("aria-pressed", chosen === "dark" ? "true" : "false");
      btn.textContent = chosen === "dark" ? "Mode terang" : "Mode gelap";
    });
    try {
      localStorage.setItem(THEME_KEY, chosen);
    } catch (_) {
      // Ignore storage failures in restricted contexts.
    }
  }

  function initTheme() {
    let saved = "dark";
    try {
      saved = localStorage.getItem(THEME_KEY) || "dark";
    } catch (_) {
      saved = "dark";
    }
    applyTheme(saved);
  }

  themeButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      const next = rootEl.getAttribute("data-theme") === "dark" ? "light" : "dark";
      applyTheme(next);
    });
  });

  function applyDevMode(enabled) {
    const isOn = Boolean(enabled);
    rootEl.setAttribute("data-dev-mode", isOn ? "true" : "false");
    if (devModeToggle) {
      devModeToggle.setAttribute("aria-pressed", isOn ? "true" : "false");
    }
    if (devModeLabel) {
      devModeLabel.textContent = isOn ? "Mode Developer: Aktif" : "Mode Developer: Mati";
    }
  }

  function isDevModeActive() {
    return rootEl.getAttribute("data-dev-mode") === "true";
  }

  if (devModeToggle) {
    devModeToggle.addEventListener("click", async () => {
      if (isDevModeActive()) {
        try {
          await api("/api/dev-mode/lock", { method: "POST", body: "{}" });
          applyDevMode(false);
          await loadState();
        } catch (err) {
          showAlert(jobFeedback, "danger", err.message);
        }
        return;
      }
      if (devPinDialog) {
        lastTriggerEl = devModeToggle;
        hideAlert(devPinError);
        devPinInput.value = "";
        devPinDialog.showModal();
        devPinInput.focus();
      }
    });
  }

  if (devPinCancelBtn && devPinDialog) {
    devPinCancelBtn.addEventListener("click", () => {
      devPinDialog.close();
      if (lastTriggerEl) lastTriggerEl.focus();
    });
  }

  if (devPinForm && devPinDialog) {
    devPinForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      hideAlert(devPinError);
      devPinSubmitBtn.disabled = true;
      try {
        await api("/api/dev-mode/unlock", {
          method: "POST",
          body: JSON.stringify({ pin: devPinInput.value.trim() }),
        });
        devPinDialog.close();
        await loadState();
      } catch (err) {
        showAlert(devPinError, "danger", err.message);
      } finally {
        devPinSubmitBtn.disabled = false;
      }
    });
  }

  function setSidebarOpen(open) {
    if (!siteSidebar || !navToggle) return;
    siteSidebar.classList.toggle("is-open", open);
    navToggle.setAttribute("aria-expanded", open ? "true" : "false");
    if (sidebarBackdrop) {
      sidebarBackdrop.hidden = !open;
    }
  }

  function syncNavForViewport() {
    if (!siteNav) return;
    if (appView.hidden) {
      setSidebarOpen(false);
      return;
    }
    if (window.innerWidth > 960) {
      setSidebarOpen(false);
    }
  }

  if (navToggle) {
    navToggle.addEventListener("click", () => {
      const nextOpen = navToggle.getAttribute("aria-expanded") !== "true";
      setSidebarOpen(nextOpen);
    });
  }

  if (sidebarBackdrop) {
    sidebarBackdrop.addEventListener("click", () => setSidebarOpen(false));
  }

  navLinks.forEach((link) => {
    link.addEventListener("click", () => {
      navLinks.forEach((item) => item.classList.remove("is-active"));
      link.classList.add("is-active");
      if (window.innerWidth <= 960) {
        setSidebarOpen(false);
      }
    });
  });

  window.addEventListener("resize", syncNavForViewport);

  if (cfgSimpleTime) {
    cfgSimpleTime.addEventListener("change", () => {
      const val = cfgSimpleTime.value;
      if (!val || !val.includes(":")) return;
      const parts = val.split(":");
      const hh = parseInt(parts[0], 10);
      const mm = parseInt(parts[1], 10);
      if (Number.isFinite(hh) && Number.isFinite(mm)) {
        cfgCron.value = mm + " " + hh + " * * *";
      }
    });
  }

  if (cfgSimpleFolder) {
    cfgSimpleFolder.addEventListener("input", () => {
      cfgRemote.value = replaceFolderInRemote(cfgRemote.value, cfgSimpleFolder.value);
    });
  }

  if (cfgCron) {
    cfgCron.addEventListener("input", () => {
      const parsed = parseCronToTime(cfgCron.value);
      if (cfgSimpleTime && parsed) {
        cfgSimpleTime.value = parsed;
      }
    });
  }

  if (cfgRemote) {
    cfgRemote.addEventListener("input", () => {
      if (cfgSimpleFolder) {
        const folder = extractFolderName(cfgRemote.value);
        cfgSimpleFolder.value = folder === "-" || folder === "(Folder utama)" ? "" : folder;
      }
    });
  }

  async function api(url, options) {
    const opts = Object.assign({ credentials: "same-origin" }, options || {});
    opts.headers = Object.assign(
      { "Content-Type": "application/json", "X-Requested-With": "fetch" },
      opts.headers || {}
    );
    const resp = await fetch(url, opts);
    let data = {};
    try {
      data = await resp.json();
    } catch (_) {
      data = {};
    }
    if (!resp.ok) {
      const err = new Error(data.error || "Permintaan gagal (" + resp.status + ").");
      err.status = resp.status;
      throw err;
    }
    return data;
  }

  function showAlert(el, kind, message) {
    el.className = "alert alert-" + kind;
    el.textContent = message;
    el.hidden = false;
  }

  function hideAlert(el) {
    el.hidden = true;
    el.textContent = "";
  }

  function formatBytes(bytes) {
    const n = Number(bytes || 0);
    if (!Number.isFinite(n) || n <= 0) return "0 B";
    const units = ["B", "KiB", "MiB", "GiB", "TiB"];
    let idx = 0;
    let val = n;
    while (val >= 1024 && idx < units.length - 1) {
      val /= 1024;
      idx += 1;
    }
    return (idx === 0 ? val : val.toFixed(1)) + " " + units[idx];
  }

  function createFolderIcon() {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("width", "16");
    svg.setAttribute("height", "16");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("fill", "none");
    svg.setAttribute("stroke", "currentColor");
    svg.setAttribute("stroke-width", "1.8");
    svg.setAttribute("stroke-linecap", "round");
    svg.setAttribute("stroke-linejoin", "round");
    svg.setAttribute("aria-hidden", "true");
    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    path.setAttribute("d", "M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z");
    svg.appendChild(path);
    return svg;
  }

  function formatModeLabel(mode) {
    if (mode === "live") return "Backup Langsung";
    if (mode === "dry-run") return "Simulasi";
    return mode || "-";
  }

  function renderState(state) {
    applyDevMode(Boolean(state.dev_mode));
    defaultPwBanner.hidden = !state.using_default_password;
    if (state.oauth_env_configured) {
      oauthEnvBanner.className = "alert alert-ok";
      oauthEnvBanner.textContent = "Koneksi Google siap digunakan.";
      oauthEnvBanner.hidden = false;
      if (oauthEnvDevDetail) {
        oauthEnvDevDetail.textContent = "Client ID (.env): " + state.oauth_env_client_id;
      }
      oauthGenerateBtn.disabled = false;
    } else {
      oauthEnvBanner.className = "alert alert-warn";
      oauthEnvBanner.textContent = "Koneksi Google belum diatur oleh Admin IT.";
      oauthEnvBanner.hidden = false;
      if (oauthEnvDevDetail) {
        oauthEnvDevDetail.textContent = "GOOGLE_CLIENT_ID & GOOGLE_CLIENT_SECRET belum diisi di .env.";
      }
      oauthGenerateBtn.disabled = true;
    }

    const remotes = state.remotes || [];
    const settings = state.settings || {};
    const remoteSpec = settings.RCLONE_REMOTE || "";
    currentTargetRemoteName = remoteSpec.includes(":") ? remoteSpec.split(":")[0] : "";

    const friendlyFolder = extractFolderName(remoteSpec);
    activeRemoteReadout.textContent = friendlyFolder;
    if (devRemoteReadout) devRemoteReadout.textContent = remoteSpec || "-";
    if (registeredRemotesReadout) {
      registeredRemotesReadout.textContent = remotes.length
        ? remotes.map((r) => r.name + " (" + r.type + ")").join(", ")
        : "Belum ada remote tersimpan";
    }
    if (archiveTargetPill) {
      archiveTargetPill.textContent = settings.ARCHIVE_NAME || "projects-backup.tar.gz";
    }

    const driveRemote = remotes.find((r) => r.type === "drive");
    currentDriveRemote = driveRemote ? driveRemote.name : "";

    if (driveRemote) {
      driveBadge.className = "status-badge status-ok";
      driveBadge.textContent = "Tersambung";
      disconnectRemoteBtn.hidden = false;
      if (kpiDriveDot) kpiDriveDot.className = "status-dot dot-ok";
      if (kpiDriveValue) kpiDriveValue.textContent = "Tersambung";
      if (kpiDriveSub) kpiDriveSub.textContent = "Siap mencadangkan";
    } else if (remotes.length > 0) {
      driveBadge.className = "status-badge status-warn";
      driveBadge.textContent = "Mode uji lokal";
      disconnectRemoteBtn.hidden = true;
      if (kpiDriveDot) kpiDriveDot.className = "status-dot dot-warn";
      if (kpiDriveValue) kpiDriveValue.textContent = "Mode Uji Lokal";
      if (kpiDriveSub) kpiDriveSub.textContent = "Belum ke Google Drive";
    } else {
      driveBadge.className = "status-badge status-danger";
      driveBadge.textContent = "Belum tersambung";
      disconnectRemoteBtn.hidden = true;
      if (kpiDriveDot) kpiDriveDot.className = "status-dot dot-danger";
      if (kpiDriveValue) kpiDriveValue.textContent = "Belum Tersambung";
      if (kpiDriveSub) kpiDriveSub.textContent = "Klik Sambungkan Google Drive";
    }

    cfgRemote.value = remoteSpec;
    cfgArchive.value = settings.ARCHIVE_NAME || "";
    cfgCron.value = settings.CRON_SCHEDULE || "";
    cfgBwlimit.value = settings.BWLIMIT || "";
    cfgGzip.value = String(settings.GZIP_LEVEL || "1");
    cfgTrash.value = String(settings.RCLONE_DRIVE_USE_TRASH || "false");
    cfgExcludes.value = settings.EXCLUDE_PATTERNS || "";

    if (cfgSimpleTime) {
      const parsedTime = parseCronToTime(settings.CRON_SCHEDULE);
      if (parsedTime) cfgSimpleTime.value = parsedTime;
    }
    if (cfgSimpleFolder) {
      cfgSimpleFolder.value = friendlyFolder === "-" || friendlyFolder === "(Folder utama)" ? "" : friendlyFolder;
    }

    if (kpiCronValue) kpiCronValue.textContent = formatCronHuman(settings.CRON_SCHEDULE);
    if (kpiCronSub) kpiCronSub.textContent = "Berjalan otomatis";

    const projects = state.projects || [];
    projectsList.textContent = "";
    const totalItems = projects.reduce((acc, p) => acc + Number(p.item_count || 0), 0);
    if (kpiProjectsValue) kpiProjectsValue.textContent = projects.length + " folder";
    if (kpiProjectsSub) kpiProjectsSub.textContent = totalItems + " file digabung jadi 1";

    if (projects.length === 0) {
      projectsState.textContent = "Belum ada folder kerja yang terpasang.";
      projectsState.hidden = false;
      projectsList.hidden = true;
    } else {
      projectsState.hidden = true;
      projectsList.hidden = false;
      for (const p of projects) {
        const li = document.createElement("li");
        const nameWrap = document.createElement("span");
        nameWrap.className = "project-name-wrap";
        nameWrap.appendChild(createFolderIcon());

        const nameSpan = document.createElement("span");
        nameSpan.className = "mono-val";
        nameSpan.textContent = p.name;
        nameWrap.appendChild(nameSpan);

        const metaSpan = document.createElement("span");
        metaSpan.className = p.readable ? "status-badge status-ok" : "status-badge status-danger";
        metaSpan.textContent = p.readable ? p.item_count + " item" : "Tidak terbaca";

        li.appendChild(nameWrap);
        li.appendChild(metaSpan);
        projectsList.appendChild(li);
      }
    }

    const job = state.job || {};
    const last = job.last;
    if (runNowBtn) runNowBtn.disabled = Boolean(job.running);
    if (runDryBtn) runDryBtn.disabled = Boolean(job.running);
    if (heroRunNowBtn) heroRunNowBtn.disabled = Boolean(job.running);

    if (job.running) {
      jobBadge.className = "status-badge status-warn";
      jobBadge.textContent = "Sedang berjalan";
      if (kpiLastValue) kpiLastValue.textContent = "Sedang berjalan";
      if (kpiLastSub) kpiLastSub.textContent = "Mohon tunggu sebentar";
      scheduleJobPoll();
    } else if (!last) {
      jobBadge.className = "status-badge status-neutral";
      jobBadge.textContent = "Belum ada riwayat";
      if (kpiLastValue) kpiLastValue.textContent = "Belum ada";
      if (kpiLastSub) kpiLastSub.textContent = "-";
      stopJobPoll();
    } else if (last.state === "success") {
      jobBadge.className = "status-badge status-ok";
      jobBadge.textContent = "Berhasil";
      if (kpiLastValue) kpiLastValue.textContent = "Berhasil";
      if (kpiLastSub) {
        const sizeLabel = last.bytes ? formatBytes(last.bytes) : "-";
        kpiLastSub.textContent = (last.finished_at || last.started_at || "-") + " | " + sizeLabel;
      }
      stopJobPoll();
    } else {
      jobBadge.className = "status-badge status-danger";
      jobBadge.textContent = "Gagal";
      if (kpiLastValue) kpiLastValue.textContent = "Gagal";
      if (kpiLastSub) kpiLastSub.textContent = last.finished_at || last.started_at || "-";
      stopJobPoll();
    }

    lastTimeVal.textContent = last ? (last.finished_at || last.started_at || "-") : "-";
    lastModeVal.textContent = last ? formatModeLabel(last.mode) : "-";
    lastSizeVal.textContent = last && last.bytes ? formatBytes(last.bytes) : "-";
    lastMsgVal.textContent = last ? (last.message || "-") : "Belum ada backup yang dijalankan.";

    if (job.log) {
      logState.hidden = true;
      logOutput.hidden = false;
      logOutput.textContent = job.log;
    } else {
      logOutput.hidden = true;
      logState.hidden = false;
      logState.textContent = "Catatan teknis belum tersedia.";
    }
  }

  async function loadState() {
    try {
      const state = await api("/api/state");
      renderState(state);
    } catch (err) {
      if (err.status === 401) {
        setLoggedOut();
      } else {
        projectsState.textContent = "Gagal memuat data: " + err.message;
        projectsState.hidden = false;
      }
    }
  }

  function setLoggedIn() {
    loginView.hidden = true;
    appView.hidden = false;
    if (logoutBtn) logoutBtn.hidden = false;
    syncNavForViewport();
    loadState();
  }

  function setLoggedOut() {
    stopOAuthPoll();
    stopJobPoll();
    setSidebarOpen(false);
    appView.hidden = true;
    if (logoutBtn) logoutBtn.hidden = true;
    loginView.hidden = false;
    loginPassword.value = "";
  }

  loginForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    hideAlert(loginError);
    try {
      await api("/api/login", {
        method: "POST",
        body: JSON.stringify({ password: loginPassword.value }),
      });
      setLoggedIn();
    } catch (err) {
      showAlert(loginError, "danger", err.message);
    }
  });

  if (logoutBtn) {
    logoutBtn.addEventListener("click", async () => {
      try {
        await api("/api/logout", { method: "POST", body: "{}" });
      } catch (_) {
        // Proceed to client logout even on transient error.
      }
      setLoggedOut();
    });
  }

  function stopOAuthPoll() {
    if (oauthPollTimer) {
      clearInterval(oauthPollTimer);
      oauthPollTimer = null;
    }
  }

  function stopJobPoll() {
    if (jobPollTimer) {
      clearInterval(jobPollTimer);
      jobPollTimer = null;
    }
  }

  function scheduleJobPoll() {
    if (jobPollTimer) return;
    jobPollTimer = setInterval(loadState, 2000);
  }

  openOauthBtn.addEventListener("click", () => {
    lastTriggerEl = openOauthBtn;
    oauthStep2.hidden = true;
    oauthOpenLink.hidden = true;
    callbackUrlInput.value = "";
    oauthDialog.showModal();
  });

  async function closeOauthDialog() {
    stopOAuthPoll();
    try {
      await api("/api/oauth/cancel", { method: "POST", body: "{}" });
    } catch (_) {
      // Ignore cancel cleanup errors.
    }
    if (oauthDialog.open) oauthDialog.close();
    if (lastTriggerEl) lastTriggerEl.focus();
  }

  oauthCloseBtn.addEventListener("click", closeOauthDialog);
  oauthDialog.addEventListener("cancel", (e) => {
    e.preventDefault();
    closeOauthDialog();
  });

  oauthStartForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    oauthStep2.hidden = false;
    oauthOpenLink.hidden = true;
    showAlert(oauthStatusBox, "warn", "Menyiapkan tautan login Google...");
    try {
      const data = await api("/api/oauth/start", {
        method: "POST",
        body: JSON.stringify({
          remote_name: oauthRemoteName.value.trim(),
          scope: oauthScope.value,
        }),
      });
      oauthOpenLink.href = data.auth_url;
      oauthOpenLink.hidden = false;
      showAlert(oauthStatusBox, "warn", "Klik tombol di bawah untuk login ke akun Google, lalu izinkan akses.");
      stopOAuthPoll();
      oauthPollTimer = setInterval(async () => {
        try {
          const st = await api("/api/oauth/status");
          if (st.phase === "connected") {
            stopOAuthPoll();
            showAlert(oauthStatusBox, "ok", st.message || "Google Drive berhasil tersambung.");
            oauthOpenLink.hidden = true;
            await loadState();
          } else if (st.phase === "error") {
            stopOAuthPoll();
            showAlert(oauthStatusBox, "danger", st.message || "Gagal menyambungkan Google Drive.");
          }
        } catch (_) {
          stopOAuthPoll();
        }
      }, 1500);
    } catch (err) {
      showAlert(oauthStatusBox, "danger", err.message);
    }
  });

  oauthCallbackForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/oauth/callback-url", {
        method: "POST",
        body: JSON.stringify({ callback_url: callbackUrlInput.value.trim() }),
      });
      showAlert(oauthStatusBox, "warn", "Tautan diterima. Menyelesaikan koneksi...");
    } catch (err) {
      showAlert(oauthStatusBox, "danger", err.message);
    }
  });

  testRemoteBtn.addEventListener("click", async () => {
    const target = currentDriveRemote || currentTargetRemoteName;
    if (!target) {
      showAlert(driveFeedback, "warn", "Belum ada akun Google Drive yang tersambung.");
      return;
    }
    hideAlert(driveFeedback);
    testRemoteBtn.disabled = true;
    try {
      const res = await api("/api/remotes/test", {
        method: "POST",
        body: JSON.stringify({ remote_name: target }),
      });
      const q = res.quota || {};
      if (q.total) {
        const info = "Terpakai " + formatBytes(q.used || 0) + " dari " + formatBytes(q.total);
        quotaReadout.textContent = info;
        showAlert(driveFeedback, "ok", "Koneksi Google Drive berjalan baik. " + info + ".");
      } else {
        quotaReadout.textContent = "Tersambung dengan baik";
        showAlert(driveFeedback, "ok", "Koneksi Google Drive berjalan baik.");
      }
    } catch (err) {
      quotaReadout.textContent = "Gagal memeriksa";
      showAlert(driveFeedback, "danger", err.message);
    } finally {
      testRemoteBtn.disabled = false;
    }
  });

  disconnectRemoteBtn.addEventListener("click", () => {
    if (!currentDriveRemote) return;
    lastTriggerEl = disconnectRemoteBtn;
    confirmDialog.showModal();
  });

  confirmCancelBtn.addEventListener("click", () => {
    confirmDialog.close();
    if (lastTriggerEl) lastTriggerEl.focus();
  });

  confirmProceedBtn.addEventListener("click", async () => {
    confirmDialog.close();
    if (!currentDriveRemote) return;
    try {
      await api("/api/remotes/disconnect", {
        method: "POST",
        body: JSON.stringify({ remote_name: currentDriveRemote }),
      });
      showAlert(driveFeedback, "ok", "Koneksi Google Drive telah diputus.");
      await loadState();
    } catch (err) {
      showAlert(driveFeedback, "danger", err.message);
    }
  });

  settingsForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    hideAlert(settingsFeedback);
    if (!isDevModeActive() && cfgSimpleFolder && !cfgSimpleFolder.value.trim()) {
      showAlert(settingsFeedback, "danger", "Nama folder di Google Drive tidak boleh kosong.");
      cfgSimpleFolder.focus();
      return;
    }
    const payload = {
      RCLONE_REMOTE: cfgRemote.value.trim(),
      ARCHIVE_NAME: cfgArchive.value.trim(),
      CRON_SCHEDULE: cfgCron.value.trim(),
      BWLIMIT: cfgBwlimit.value.trim(),
      GZIP_LEVEL: cfgGzip.value,
      RCLONE_DRIVE_USE_TRASH: cfgTrash.value,
      EXCLUDE_PATTERNS: cfgExcludes.value.trim(),
    };
    const origText = saveSettingsBtn ? saveSettingsBtn.textContent : "";
    if (saveSettingsBtn) {
      saveSettingsBtn.disabled = true;
      saveSettingsBtn.textContent = "Menyimpan...";
    }
    try {
      await api("/api/settings", { method: "POST", body: JSON.stringify(payload) });
      showAlert(settingsFeedback, "ok", "Pengaturan dan jadwal backup berhasil disimpan.");
      await loadState();
    } catch (err) {
      showAlert(settingsFeedback, "danger", err.message);
    } finally {
      if (saveSettingsBtn) {
        saveSettingsBtn.disabled = false;
        saveSettingsBtn.textContent = origText;
      }
    }
  });

  async function triggerBackup(dryRun) {
    hideAlert(jobFeedback);
    try {
      await api("/api/backup/run", {
        method: "POST",
        body: JSON.stringify({ dry_run: dryRun }),
      });
      showAlert(jobFeedback, "warn", dryRun ? "Simulasi backup dimulai..." : "Backup sedang berjalan...");
      scheduleJobPoll();
      await loadState();
    } catch (err) {
      showAlert(jobFeedback, "danger", err.message);
    }
  }

  if (runNowBtn) runNowBtn.addEventListener("click", () => triggerBackup(false));
  if (runDryBtn) runDryBtn.addEventListener("click", () => triggerBackup(true));
  if (refreshBtn) refreshBtn.addEventListener("click", loadState);
  if (heroRunNowBtn) heroRunNowBtn.addEventListener("click", () => triggerBackup(false));
  if (heroRefreshBtn) heroRefreshBtn.addEventListener("click", loadState);

  initTheme();
  applyDevMode(false);
  api("/api/auth-status")
    .then((res) => {
      if (res.authenticated) {
        setLoggedIn();
      } else {
        setLoggedOut();
      }
    })
    .catch(() => setLoggedOut());
})();
