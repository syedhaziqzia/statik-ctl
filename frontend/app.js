/* Statik — Vanilla JS Visual Workspace & Local Process Switchboard */

(() => {
  "use strict";

  const POLL_INTERVAL_MS = 2000;
  const SPARKLINE_MAX_POINTS = 24;
  const MAX_LOG_LINES_TOTAL = 800;
  const MIN_ZOOM = 0.35;
  const MAX_ZOOM = 1.85;
  const ZOOM_STEP = 0.15;
  const SVG_NS = "http://www.w3.org/2000/svg";
  const ERROR_LOG_PATTERN = /(error|exception|traceback|conflict|crashed|failed)/i;

  const state = {
    workspaces: [],
    activeWorkspaceId: null,
    statuses: new Map(), // nodeId -> NodeStatusOut
    pendingState: new Map(), // nodeId -> "starting" | "stopping"
    telemetry: new Map(), // nodeId -> { cpu: number[], ram: number[] }
    logs: [], // { nodeId, nodeName, seq, timestamp, stream, line }
    logFilter: "all",
    logSearch: "",
    logErrorsOnly: false,
    eventSources: new Map(), // nodeId -> { es, isOpen }
    sseOpenCount: 0,
    pollTimer: null,
    panX: 0,
    panY: 0,
    zoom: 1,
    isPanning: false,
    panStart: null,
    dragging: null,
    connectMode: false,
    connectSourceId: null,
    pendingEdge: null, // { sourceId, targetId }
    inspectorOpen: false,
    inspectorMode: "edit", // "edit" | "create"
    editingNodeId: null, // null = create mode, string = edit mode
    deleteConfirmArmed: false,
    inlinePortNodeId: null,
    inlinePortSaving: false,
    renamingWorkspace: false,
    renameSaving: false,
    workspaceMenuOpen: false,
    workspaceMenuFocusIndex: -1,
    confirmAction: null, // async () => void
    lastScan: null,
    layoutSaveTimer: null,
  };

  // DOM References
  const el = {
    // Topbar & Workspace Cluster
    workspaceDropdown: document.getElementById("workspace-dropdown"),
    workspaceDropdownTrigger: document.getElementById("workspace-dropdown-trigger"),
    workspaceDropdownLabel: document.getElementById("workspace-dropdown-label"),
    workspaceDropdownMenu: document.getElementById("workspace-dropdown-menu"),
    workspaceRenameWrap: document.getElementById("workspace-rename-wrap"),
    workspaceRenameInput: document.getElementById("workspace-rename-input"),
    btnSaveRename: document.getElementById("btn-save-rename"),
    demoBadge: document.getElementById("workspace-demo-badge"),
    btnRenameWorkspace: document.getElementById("btn-rename-workspace"),
    btnNewWorkspace: document.getElementById("btn-new-workspace"),
    btnDeleteWorkspace: document.getElementById("btn-delete-workspace"),
    newWorkspacePopover: document.getElementById("new-workspace-popover"),
    newWorkspaceForm: document.getElementById("new-workspace-form"),
    newWorkspaceName: document.getElementById("new-workspace-name"),
    newWorkspaceRoot: document.getElementById("new-workspace-root"),
    newWorkspaceError: document.getElementById("new-workspace-error"),
    btnCloseNewWorkspace: document.getElementById("btn-close-new-workspace"),
    btnCancelNewWorkspace: document.getElementById("btn-cancel-new-workspace"),
    btnCreateWorkspace: document.getElementById("btn-create-workspace"),
    summaryDot: document.getElementById("summary-dot"),
    summaryText: document.getElementById("summary-text"),
    btnAddNode: document.getElementById("btn-add-node"),
    btnEmptyAddNode: document.getElementById("btn-empty-add-node"),
    btnOpenScan: document.getElementById("btn-open-scan"),
    btnEmptyScan: document.getElementById("btn-empty-scan"),
    btnBoot: document.getElementById("btn-boot-workspace"),
    btnShutdown: document.getElementById("btn-shutdown-workspace"),

    // Canvas & Floating Toolbar
    canvasViewport: document.getElementById("canvas-viewport"),
    canvasStage: document.getElementById("canvas-stage"),
    wiresLayer: document.getElementById("wires-layer"),
    nodesLayer: document.getElementById("nodes-layer"),
    canvasEmpty: document.getElementById("canvas-empty"),
    connectBanner: document.getElementById("connect-mode-banner"),
    connectBannerText: document.getElementById("connect-banner-text"),
    btnCancelConnect: document.getElementById("btn-cancel-connect"),
    canvasToolbar: document.getElementById("canvas-toolbar"),
    btnConnectMode: document.getElementById("btn-connect-mode"),
    btnZoomOut: document.getElementById("btn-zoom-out"),
    canvasZoomReadout: document.getElementById("canvas-zoom-readout"),
    btnZoomIn: document.getElementById("btn-zoom-in"),
    btnFitView: document.getElementById("btn-fit-view"),
    btnShortcuts: document.getElementById("btn-shortcuts"),
    shortcutsPopover: document.getElementById("shortcuts-popover"),
    btnCloseShortcuts: document.getElementById("btn-close-shortcuts"),
    rootPill: document.getElementById("workspace-root-pill"),
    layoutSavePill: document.getElementById("layout-save-pill"),

    // Right-Side Node Inspector Drawer
    nodeInspector: document.getElementById("node-inspector"),
    inspectorTitle: document.getElementById("inspector-title"),
    inspectorStatusPill: document.getElementById("inspector-status-pill"),
    btnCloseInspector: document.getElementById("btn-close-inspector"),
    inspectorQuickActions: document.getElementById("inspector-quick-actions"),
    btnInspectorStart: document.getElementById("btn-inspector-start"),
    btnInspectorStop: document.getElementById("btn-inspector-stop"),
    btnInspectorRestart: document.getElementById("btn-inspector-restart"),
    btnInspectorLogs: document.getElementById("btn-inspector-logs"),
    nodeForm: document.getElementById("node-form"),
    nodeNameInput: document.getElementById("node-name-input"),
    nodeKindInput: document.getElementById("node-kind-input"),
    nodeCommandInput: document.getElementById("node-command-input"),
    nodeCwdInput: document.getElementById("node-cwd-input"),
    nodePortInput: document.getElementById("node-port-input"),
    nodeHealthUrlInput: document.getElementById("node-health-url-input"),
    nodeEnvInput: document.getElementById("node-env-input"),
    nodeAutostartInput: document.getElementById("node-autostart-input"),
    nodeAutorestartInput: document.getElementById("node-autorestart-input"),
    nodeFormError: document.getElementById("node-form-error"),
    inspectorConnections: document.getElementById("inspector-connections"),
    inspectorConnectionsCount: document.getElementById("inspector-connections-count"),
    inspectorEdgesList: document.getElementById("inspector-edges-list"),
    inspectorConnectRow: document.getElementById("inspector-connect-row"),
    inspectorConnectTarget: document.getElementById("inspector-connect-target"),
    inspectorConnectLabel: document.getElementById("inspector-connect-label"),
    btnInspectorConnect: document.getElementById("btn-inspector-connect"),
    inspectorConnectEmpty: document.getElementById("inspector-connect-empty"),
    inspectorDeleteWrap: document.getElementById("inspector-delete-wrap"),
    btnDeleteNode: document.getElementById("btn-delete-node"),
    inspectorDeleteConfirm: document.getElementById("inspector-delete-confirm"),
    btnConfirmDeleteNode: document.getElementById("btn-confirm-delete-node"),
    btnCancelDeleteNode: document.getElementById("btn-cancel-delete-node"),
    btnCancelNode: document.getElementById("btn-cancel-node"),
    btnSaveNode: document.getElementById("btn-save-node"),

    // Bottom Log Drawer
    logDrawer: document.getElementById("log-drawer"),
    logResizeHandle: document.getElementById("log-resize-handle"),
    drawerHeader: document.getElementById("drawer-header"),
    btnToggleDrawer: document.getElementById("btn-toggle-drawer"),
    logCountPill: document.getElementById("log-count-pill"),
    logTabs: document.getElementById("log-tabs"),
    logOutput: document.getElementById("log-output"),
    logSearchInput: document.getElementById("log-search-input"),
    btnClearLogSearch: document.getElementById("btn-clear-log-search"),
    btnLogErrors: document.getElementById("btn-log-errors"),
    btnCopyLogs: document.getElementById("btn-copy-logs"),
    sseIndicator: document.getElementById("sse-indicator"),
    sseLabel: document.getElementById("sse-label"),
    chkAutoscroll: document.getElementById("chk-autoscroll"),
    btnClearLogs: document.getElementById("btn-clear-logs"),

    // Edge modal
    edgeModal: document.getElementById("edge-modal-backdrop"),
    edgeModalRoute: document.getElementById("edge-modal-route"),
    edgeForm: document.getElementById("edge-form"),
    edgeLabelInput: document.getElementById("edge-label-input"),
    edgeKindInput: document.getElementById("edge-kind-input"),
    edgeFormError: document.getElementById("edge-form-error"),
    btnCloseEdge: document.getElementById("btn-close-edge"),
    btnCancelEdge: document.getElementById("btn-cancel-edge"),
    btnSaveEdge: document.getElementById("btn-save-edge"),

    // Confirm modal
    confirmModal: document.getElementById("confirm-modal-backdrop"),
    confirmTitle: document.getElementById("confirm-modal-title"),
    confirmMessage: document.getElementById("confirm-modal-message"),
    btnCloseConfirm: document.getElementById("btn-close-confirm"),
    btnCancelConfirm: document.getElementById("btn-cancel-confirm"),
    btnAcceptConfirm: document.getElementById("btn-accept-confirm"),

    // Scan modal
    scanModal: document.getElementById("scan-modal-backdrop"),
    scanForm: document.getElementById("scan-form"),
    scanPathInput: document.getElementById("scan-path-input"),
    scanNameInput: document.getElementById("scan-name-input"),
    scanError: document.getElementById("scan-error"),
    scanPreview: document.getElementById("scan-preview"),
    scanStacks: document.getElementById("scan-stacks"),
    scanGitRow: document.getElementById("scan-git-row"),
    scanGitValue: document.getElementById("scan-git-value"),
    scanEnvRow: document.getElementById("scan-env-row"),
    scanEnvValue: document.getElementById("scan-env-value"),
    scanNodesCount: document.getElementById("scan-nodes-count"),
    scanNodesList: document.getElementById("scan-nodes-list"),
    btnRunScan: document.getElementById("btn-run-scan"),
    btnImportScan: document.getElementById("btn-import-scan"),
    btnCloseScan: document.getElementById("btn-close-scan"),
    btnCancelScan: document.getElementById("btn-cancel-scan"),

    toastContainer: document.getElementById("toast-container"),
  };

  /* -------------------- Utilities -------------------- */

  async function apiFetch(url, options = {}) {
    const config = {
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    };
    const res = await fetch(url, config);
    let data = null;
    try {
      data = await res.json();
    } catch {
      data = null;
    }
    if (!res.ok) {
      const msg = (data && (data.error || data.detail)) || `Request failed (${res.status})`;
      const err = new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
      err.status = res.status;
      err.code = data && data.code ? data.code : `HTTP_${res.status}`;
      throw err;
    }
    return data;
  }

  function showToast(message, type = "info") {
    const node = document.createElement("div");
    node.className = `toast ${type === "error" ? "error" : ""}`;
    node.textContent = message;
    el.toastContainer.appendChild(node);
    window.setTimeout(() => {
      node.remove();
    }, 3400);
  }

  function activeWorkspace() {
    return state.workspaces.find((w) => w.id === state.activeWorkspaceId) || null;
  }

  function getVisualState(nodeId) {
    const pending = state.pendingState.get(nodeId);
    if (pending === "starting") return "starting";
    const status = state.statuses.get(nodeId);
    if (!status) return "stopped";
    if (status.port_conflict || status.state === "conflict" || status.state === "crashed") {
      return "error";
    }
    if (status.state === "starting" || status.health_status === "starting") {
      return "starting";
    }
    if (status.health_status === "unhealthy") {
      return "error";
    }
    if (status.running || status.state === "running") return "running";
    return "stopped";
  }

  function getStatusPillMeta(nodeId) {
    const vState = getVisualState(nodeId);
    const status = state.statuses.get(nodeId);
    if (vState === "running") {
      return { text: "RUNNING", cls: "status-pill-running" };
    }
    if (vState === "starting") {
      return { text: "STARTING", cls: "status-pill-starting" };
    }
    if (vState === "error") {
      const isConflict = Boolean(status && (status.port_conflict || status.state === "conflict"));
      return { text: isConflict ? "CONFLICT" : "ERROR", cls: "status-pill-error" };
    }
    return { text: "IDLE", cls: "status-pill-idle" };
  }

  function formatTime(isoString) {
    if (!isoString) return "--:--:--";
    const dt = new Date(isoString);
    if (Number.isNaN(dt.getTime())) return "--:--:--";
    return dt.toTimeString().slice(0, 8);
  }

  function formatUptime(seconds) {
    if (seconds == null || Number.isNaN(seconds)) return "";
    const s = Math.max(0, Math.floor(seconds));
    if (s < 60) return `${s}s`;
    const m = Math.floor(s / 60);
    const rem = s % 60;
    if (m < 60) return `${m}m ${rem}s`;
    const h = Math.floor(m / 60);
    return `${h}h ${m % 60}m`;
  }

  function recordTelemetry(nodeId, status) {
    if (!state.telemetry.has(nodeId)) {
      state.telemetry.set(nodeId, { cpu: [], ram: [] });
    }
    const series = state.telemetry.get(nodeId);
    const cpu = status && status.running && typeof status.cpu_percent === "number" ? status.cpu_percent : 0;
    const ram = status && status.running && typeof status.memory_mb === "number" ? status.memory_mb : 0;

    series.cpu.push(cpu);
    series.ram.push(ram);
    if (series.cpu.length > SPARKLINE_MAX_POINTS) series.cpu.shift();
    if (series.ram.length > SPARKLINE_MAX_POINTS) series.ram.shift();
  }

  function buildSparklineMarkup(nodeId) {
    const series = state.telemetry.get(nodeId) || { cpu: [], ram: [] };
    const w = 240;
    const h = 28;
    const padY = 3;

    const makePoints = (values, minMax) => {
      if (!values.length) return [];
      const maxVal = Math.max(minMax, ...values);
      const step = values.length > 1 ? w / (SPARKLINE_MAX_POINTS - 1) : 0;
      const offsetX = w - (values.length - 1) * step;
      return values.map((v, i) => {
        const x = values.length === 1 ? w : offsetX + i * step;
        const ratio = Math.min(1, Math.max(0, v / maxVal));
        const y = h - padY - ratio * (h - padY * 2);
        return [Number(x.toFixed(1)), Number(y.toFixed(1))];
      });
    };

    const cpuPts = makePoints(series.cpu, 10);
    const ramPts = makePoints(series.ram, 64);

    const toPolyline = (pts) => pts.map((p) => `${p[0]},${p[1]}`).join(" ");
    const ramArea =
      ramPts.length > 1
        ? `M ${ramPts[0][0]},${h} L ${ramPts.map((p) => `${p[0]},${p[1]}`).join(" L ")} L ${ramPts[ramPts.length - 1][0]},${h} Z`
        : "";
    const lastCpu = cpuPts.length ? cpuPts[cpuPts.length - 1] : null;

    return `
      <line x1="0" y1="${h - 1}" x2="${w}" y2="${h - 1}" stroke="#1f1f22" stroke-width="1" />
      <line x1="0" y1="${Math.round(h / 2)}" x2="${w}" y2="${Math.round(h / 2)}" stroke="#18181b" stroke-width="1" stroke-dasharray="2 3" />
      ${ramArea ? `<path d="${ramArea}" fill="rgba(161, 161, 170, 0.10)" />` : ""}
      ${ramPts.length > 1 ? `<polyline points="${toPolyline(ramPts)}" fill="none" stroke="#71717a" stroke-width="1.2" stroke-dasharray="3 2" stroke-linejoin="round" />` : ""}
      ${cpuPts.length > 1 ? `<polyline points="${toPolyline(cpuPts)}" fill="none" stroke="#f5f5f5" stroke-width="1.45" stroke-linejoin="round" stroke-linecap="round" />` : ""}
      ${lastCpu ? `<circle cx="${lastCpu[0]}" cy="${lastCpu[1]}" r="2.1" fill="#fafafa" />` : ""}
    `;
  }

  function parseEnvLines(text) {
    const env = {};
    const lines = String(text || "").split(/\r?\n/);
    for (let i = 0; i < lines.length; i += 1) {
      const raw = lines[i].trim();
      if (!raw || raw.startsWith("#")) continue;
      const eqIdx = raw.indexOf("=");
      if (eqIdx <= 0) {
        throw new Error(`Invalid env line ${i + 1}: expected KEY=VALUE`);
      }
      const key = raw.slice(0, eqIdx).trim();
      const val = raw.slice(eqIdx + 1);
      if (!key) {
        throw new Error(`Invalid env line ${i + 1}: variable name cannot be empty`);
      }
      env[key] = val;
    }
    return env;
  }

  function formatEnvLines(envObj) {
    if (!envObj || typeof envObj !== "object") return "";
    return Object.entries(envObj)
      .map(([k, v]) => `${k}=${v == null ? "" : String(v)}`)
      .join("\n");
  }

  function isFormElementFocused(target) {
    if (!target || !(target instanceof Element)) return false;
    const tag = target.tagName;
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return true;
    return target.isContentEditable;
  }

  function isBlockingModalOpen() {
    return (
      !el.confirmModal.classList.contains("hidden") ||
      !el.edgeModal.classList.contains("hidden") ||
      !el.scanModal.classList.contains("hidden")
    );
  }

  /* -------------------- Reusable Confirm Modal -------------------- */

  function openConfirmModal({ title, message, confirmLabel = "Delete", onConfirm }) {
    state.confirmAction = onConfirm;
    el.confirmTitle.textContent = title;
    el.confirmMessage.textContent = message;
    el.btnAcceptConfirm.textContent = confirmLabel;
    el.btnAcceptConfirm.disabled = false;
    el.confirmModal.classList.remove("hidden");
    el.btnAcceptConfirm.focus();
  }

  function closeConfirmModal() {
    state.confirmAction = null;
    el.confirmModal.classList.add("hidden");
  }

  async function acceptConfirmModal() {
    if (typeof state.confirmAction !== "function") {
      closeConfirmModal();
      return;
    }
    const fn = state.confirmAction;
    el.btnAcceptConfirm.disabled = true;
    try {
      await fn();
      closeConfirmModal();
    } catch (err) {
      el.btnAcceptConfirm.disabled = false;
      showToast(err.message || "Action failed.", "error");
    }
  }

  /* -------------------- Workspace Loading, Rename & Creation -------------------- */

  async function loadWorkspaces(preferredId = null) {
    try {
      const list = await apiFetch("/api/workspaces");
      state.workspaces = Array.isArray(list) ? list : [];
      renderWorkspaceSelect();

      let nextId = preferredId || state.activeWorkspaceId;
      if (!nextId || !state.workspaces.some((w) => w.id === nextId)) {
        nextId = state.workspaces.length ? state.workspaces[0].id : null;
      }
      selectWorkspace(nextId);
    } catch (err) {
      showToast(`Failed to load workspaces: ${err.message}`, "error");
    }
  }

  function renderWorkspaceSelect() {
    const activeWs = activeWorkspace();
    el.workspaceDropdownLabel.textContent = activeWs
      ? activeWs.name
      : state.workspaces.length
        ? state.workspaces[0].name
        : "No workspaces";

    el.workspaceDropdownMenu.innerHTML = "";
    state.workspaces.forEach((ws, idx) => {
      const isActive = ws.id === state.activeWorkspaceId;
      const item = document.createElement("button");
      item.type = "button";
      item.className = `ws-dropdown-item${isActive ? " active" : ""}`;
      item.setAttribute("role", "option");
      item.setAttribute("aria-selected", String(isActive));
      item.dataset.workspaceId = ws.id;
      item.dataset.index = String(idx);

      const nameSpan = document.createElement("span");
      nameSpan.className = "ws-dropdown-item-name";
      nameSpan.textContent = ws.name;
      item.appendChild(nameSpan);

      const metaSpan = document.createElement("span");
      metaSpan.className = "ws-dropdown-item-meta";
      if (ws.is_demo) {
        const demoPill = document.createElement("span");
        demoPill.className = "ws-dropdown-demo-pill";
        demoPill.textContent = "DEMO";
        metaSpan.appendChild(demoPill);
      }
      const checkSpan = document.createElement("span");
      checkSpan.className = "ws-dropdown-check";
      checkSpan.setAttribute("aria-hidden", "true");
      checkSpan.textContent = isActive ? "✓" : "";
      metaSpan.appendChild(checkSpan);
      item.appendChild(metaSpan);

      item.addEventListener("mouseenter", () => {
        setWorkspaceMenuFocus(idx, false);
      });
      item.addEventListener("click", (e) => {
        e.stopPropagation();
        closeWorkspaceDropdown(false);
        if (ws.id !== state.activeWorkspaceId) {
          selectWorkspace(ws.id);
        }
      });

      el.workspaceDropdownMenu.appendChild(item);
    });

    updateWorkspaceClusterControls();
  }

  function setWorkspaceMenuFocus(index, scrollIntoView = true) {
    const items = el.workspaceDropdownMenu.querySelectorAll(".ws-dropdown-item");
    if (!items.length) {
      state.workspaceMenuFocusIndex = -1;
      return;
    }
    const len = items.length;
    const nextIdx = ((index % len) + len) % len;
    state.workspaceMenuFocusIndex = nextIdx;
    items.forEach((node, i) => {
      node.classList.toggle("focused", i === nextIdx);
    });
    if (scrollIntoView) {
      items[nextIdx].scrollIntoView({ block: "nearest" });
    }
  }

  function openWorkspaceDropdown() {
    if (state.renamingWorkspace || !state.workspaces.length) return;
    closeNewWorkspacePopover();
    closeShortcutsPopover();
    state.workspaceMenuOpen = true;
    el.workspaceDropdown.classList.add("open");
    el.workspaceDropdownMenu.classList.remove("hidden");
    el.workspaceDropdownTrigger.setAttribute("aria-expanded", "true");
    const activeIdx = state.workspaces.findIndex((w) => w.id === state.activeWorkspaceId);
    setWorkspaceMenuFocus(activeIdx >= 0 ? activeIdx : 0, true);
  }

  function closeWorkspaceDropdown(returnFocus = false) {
    if (!state.workspaceMenuOpen) return;
    state.workspaceMenuOpen = false;
    state.workspaceMenuFocusIndex = -1;
    el.workspaceDropdown.classList.remove("open");
    el.workspaceDropdownMenu.classList.add("hidden");
    el.workspaceDropdownTrigger.setAttribute("aria-expanded", "false");
    for (const node of el.workspaceDropdownMenu.querySelectorAll(".ws-dropdown-item.focused")) {
      node.classList.remove("focused");
    }
    if (returnFocus) {
      el.workspaceDropdownTrigger.focus();
    }
  }

  function toggleWorkspaceDropdown() {
    if (state.workspaceMenuOpen) {
      closeWorkspaceDropdown(false);
    } else {
      openWorkspaceDropdown();
    }
  }

  function updateWorkspaceClusterControls() {
    const ws = activeWorkspace();
    const canDelete = state.workspaces.length > 1 && Boolean(ws);
    el.btnDeleteWorkspace.disabled = !canDelete;
    el.btnDeleteWorkspace.title = canDelete
      ? "Delete current workspace"
      : "At least one workspace must remain";
    el.btnRenameWorkspace.disabled = !ws;
  }

  function selectWorkspace(workspaceId) {
    state.activeWorkspaceId = workspaceId;
    closeWorkspaceDropdown(false);
    renderWorkspaceSelect();

    cancelWorkspaceRename();
    closeNewWorkspacePopover();
    closeInspector();
    state.inlinePortNodeId = null;
    state.inlinePortSaving = false;
    setConnectMode(false);
    closeAllEventSources();
    state.logs = [];
    state.logFilter = "all";
    state.logSearch = "";
    el.logSearchInput.value = "";
    el.btnClearLogSearch.classList.add("hidden");

    const ws = activeWorkspace();
    el.demoBadge.classList.toggle("hidden", !(ws && ws.is_demo));
    el.rootPill.textContent = ws && ws.root_path ? ws.root_path : "";
    el.rootPill.classList.toggle("hidden", !(ws && ws.root_path));
    el.btnAddNode.disabled = !ws;
    el.btnConnectMode.disabled = !ws || ws.nodes.length < 2;
    updateWorkspaceClusterControls();

    renderNodes();
    renderWires();
    renderLogTabs();
    renderLogLines();
    updateLogCountPill();
    fitCanvasToNodes();

    if (ws) {
      pollAllStatuses();
      connectAllEventSources();
    } else {
      updateSummaryBar();
    }
  }

  /* Inline Workspace Rename */

  function startWorkspaceRename() {
    const ws = activeWorkspace();
    if (!ws) return;
    closeWorkspaceDropdown(false);
    closeNewWorkspacePopover();
    state.renamingWorkspace = true;
    state.renameSaving = false;
    el.workspaceDropdown.classList.add("hidden");
    el.workspaceRenameWrap.classList.remove("hidden");
    el.workspaceRenameInput.disabled = false;
    el.btnSaveRename.disabled = false;
    el.workspaceRenameInput.value = ws.name || "";
    el.workspaceRenameInput.focus();
    el.workspaceRenameInput.select();
  }

  function cancelWorkspaceRename() {
    state.renamingWorkspace = false;
    state.renameSaving = false;
    el.workspaceRenameWrap.classList.add("hidden");
    el.workspaceDropdown.classList.remove("hidden");
  }

  async function saveWorkspaceRename() {
    if (!state.renamingWorkspace || state.renameSaving) return;
    const ws = activeWorkspace();
    if (!ws) {
      cancelWorkspaceRename();
      return;
    }

    const nextName = el.workspaceRenameInput.value.trim();
    if (!nextName) {
      showToast("Workspace name cannot be empty.", "error");
      el.workspaceRenameInput.focus();
      return;
    }

    if (nextName === ws.name) {
      cancelWorkspaceRename();
      return;
    }

    state.renameSaving = true;
    el.workspaceRenameInput.disabled = true;
    el.btnSaveRename.disabled = true;

    try {
      const updated = await apiFetch(`/api/workspaces/${encodeURIComponent(ws.id)}`, {
        method: "PUT",
        body: JSON.stringify({ name: nextName }),
      });
      ws.name = updated.name;
      ws.updated_at = updated.updated_at;
      renderWorkspaceSelect();
      cancelWorkspaceRename();
      showToast(`Renamed workspace to "${updated.name}".`);
    } catch (err) {
      state.renameSaving = false;
      el.workspaceRenameInput.disabled = false;
      el.btnSaveRename.disabled = false;
      el.workspaceRenameInput.focus();
      showToast(err.message || "Could not rename workspace.", "error");
    }
  }

  /* New Workspace Quick Popover */

  function openNewWorkspacePopover() {
    closeWorkspaceDropdown(false);
    cancelWorkspaceRename();
    closeShortcutsPopover();
    el.newWorkspaceName.value = "";
    el.newWorkspaceRoot.value = "";
    el.newWorkspaceError.textContent = "";
    el.newWorkspaceError.classList.add("hidden");
    el.btnCreateWorkspace.disabled = false;
    el.newWorkspacePopover.classList.remove("hidden");
    el.btnNewWorkspace.setAttribute("aria-expanded", "true");
    el.newWorkspaceName.focus();
  }

  function closeNewWorkspacePopover() {
    el.newWorkspacePopover.classList.add("hidden");
    el.btnNewWorkspace.setAttribute("aria-expanded", "false");
  }

  async function submitNewWorkspace(e) {
    e.preventDefault();
    const name = el.newWorkspaceName.value.trim();
    const rootPath = el.newWorkspaceRoot.value.trim();

    el.newWorkspaceError.classList.add("hidden");
    if (!name) {
      el.newWorkspaceError.textContent = "Workspace name is required.";
      el.newWorkspaceError.classList.remove("hidden");
      el.newWorkspaceName.focus();
      return;
    }

    el.btnCreateWorkspace.disabled = true;
    try {
      const created = await apiFetch("/api/workspaces", {
        method: "POST",
        body: JSON.stringify({
          name,
          root_path: rootPath,
          description: "",
          nodes: [],
          edges: [],
        }),
      });
      closeNewWorkspacePopover();
      await loadWorkspaces(created.id);
      showToast(`Created workspace "${created.name}".`);
    } catch (err) {
      el.newWorkspaceError.textContent = err.message || "Could not create workspace.";
      el.newWorkspaceError.classList.remove("hidden");
    } finally {
      el.btnCreateWorkspace.disabled = false;
    }
  }

  function promptDeleteWorkspace() {
    const ws = activeWorkspace();
    if (!ws || state.workspaces.length <= 1) return;

    openConfirmModal({
      title: "Delete Workspace",
      message: `Delete workspace "${ws.name}" and stop any running services? This cannot be undone.`,
      confirmLabel: "Delete Workspace",
      onConfirm: async () => {
        await apiFetch(`/api/workspaces/${encodeURIComponent(ws.id)}`, { method: "DELETE" });
        const fallback = state.workspaces.find((w) => w.id !== ws.id);
        showToast(`Deleted workspace "${ws.name}".`);
        await loadWorkspaces(fallback ? fallback.id : null);
      },
    });
  }

  /* -------------------- Canvas Pan & Zoom -------------------- */

  function applyStageTransform() {
    el.canvasStage.style.transform = `translate(${state.panX}px, ${state.panY}px) scale(${state.zoom})`;
    const gridSize = Math.max(12, Math.round(24 * state.zoom));
    el.canvasViewport.style.backgroundSize = `${gridSize}px ${gridSize}px`;
    el.canvasViewport.style.backgroundPosition = `${state.panX}px ${state.panY}px`;
    if (el.canvasZoomReadout) {
      el.canvasZoomReadout.textContent = `${Math.round(state.zoom * 100)}%`;
    }
    if (el.btnZoomOut) {
      el.btnZoomOut.disabled = state.zoom <= MIN_ZOOM + 0.001;
    }
    if (el.btnZoomIn) {
      el.btnZoomIn.disabled = state.zoom >= MAX_ZOOM - 0.001;
    }
  }

  function zoomCanvasAt(targetZoom, anchorX, anchorY) {
    const clamped = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, targetZoom));
    const nextZoom = Number(clamped.toFixed(3));
    if (Math.abs(nextZoom - state.zoom) < 0.0005) return;

    const worldX = (anchorX - state.panX) / state.zoom;
    const worldY = (anchorY - state.panY) / state.zoom;
    state.zoom = nextZoom;
    state.panX = Math.round(anchorX - worldX * state.zoom);
    state.panY = Math.round(anchorY - worldY * state.zoom);
    applyStageTransform();
  }

  function zoomCanvasStep(delta) {
    const rect = el.canvasViewport.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    zoomCanvasAt(state.zoom + delta, rect.width / 2, rect.height / 2);
  }

  function resetCanvasZoom() {
    const rect = el.canvasViewport.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    zoomCanvasAt(1, rect.width / 2, rect.height / 2);
  }

  function fitCanvasToNodes() {
    const ws = activeWorkspace();
    if (!ws || !ws.nodes.length) {
      state.panX = 0;
      state.panY = 0;
      state.zoom = 1;
      applyStageTransform();
      return;
    }

    const rect = el.canvasViewport.getBoundingClientRect();
    if (!rect.width || !rect.height) return;

    let minX = Infinity;
    let minY = Infinity;
    let maxX = -Infinity;
    let maxY = -Infinity;

    for (const node of ws.nodes) {
      const r = getNodeRect(node);
      minX = Math.min(minX, r.x);
      minY = Math.min(minY, r.y);
      maxX = Math.max(maxX, r.x + r.w);
      maxY = Math.max(maxY, r.y + r.h);
    }

    const pad = 56;
    const contentW = Math.max(1, maxX - minX);
    const contentH = Math.max(1, maxY - minY);
    const scaleX = (rect.width - pad * 2) / contentW;
    const scaleY = (rect.height - pad * 2) / contentH;
    const zoom = Math.min(1, Math.max(0.55, Math.min(scaleX, scaleY)));

    state.zoom = Number(zoom.toFixed(3));
    state.panX = Math.round((rect.width - contentW * state.zoom) / 2 - minX * state.zoom);
    state.panY = Math.round((rect.height - contentH * state.zoom) / 2 - minY * state.zoom);
    applyStageTransform();
  }

  /* -------------------- Shortcuts Popover -------------------- */

  function toggleShortcutsPopover() {
    const isOpen = !el.shortcutsPopover.classList.contains("hidden");
    if (isOpen) {
      closeShortcutsPopover();
    } else {
      closeNewWorkspacePopover();
      el.shortcutsPopover.classList.remove("hidden");
      el.btnShortcuts.classList.add("active");
      el.btnShortcuts.setAttribute("aria-expanded", "true");
    }
  }

  function closeShortcutsPopover() {
    el.shortcutsPopover.classList.add("hidden");
    el.btnShortcuts.classList.remove("active");
    el.btnShortcuts.setAttribute("aria-expanded", "false");
  }

  /* -------------------- Connect Mode & Edges -------------------- */

  function setConnectMode(enabled) {
    const ws = activeWorkspace();
    const canConnect = Boolean(ws && ws.nodes.length >= 2);
    state.connectMode = Boolean(enabled && canConnect);
    state.connectSourceId = null;

    if (state.connectMode && state.inlinePortNodeId) {
      closeInlinePort(state.inlinePortNodeId);
    }

    el.btnConnectMode.classList.toggle("active", state.connectMode);
    el.btnConnectMode.setAttribute("aria-pressed", String(state.connectMode));
    el.canvasViewport.classList.toggle("connect-mode", state.connectMode);
    el.connectBanner.classList.toggle("hidden", !state.connectMode);

    updateConnectBanner();
    syncConnectHighlights();
  }

  function updateConnectBanner() {
    if (!state.connectMode) return;
    const ws = activeWorkspace();
    if (state.connectSourceId && ws) {
      const src = ws.nodes.find((n) => n.id === state.connectSourceId);
      const srcName = src ? src.name : "selected node";
      el.connectBannerText.textContent = `Source: "${srcName}" — click a target service node to connect.`;
    } else {
      el.connectBannerText.textContent = "Connect mode: click a source service node, then click a target node.";
    }
  }

  function syncConnectHighlights() {
    for (const card of el.nodesLayer.querySelectorAll(".node-card")) {
      const isSource = state.connectMode && card.dataset.nodeId === state.connectSourceId;
      card.classList.toggle("connect-source", isSource);
    }
  }

  function syncSelectedCardHighlight() {
    const selectedId =
      state.inspectorOpen && state.inspectorMode === "edit" ? state.editingNodeId : null;
    for (const card of el.nodesLayer.querySelectorAll(".node-card")) {
      card.classList.toggle("selected", Boolean(selectedId && card.dataset.nodeId === selectedId));
    }
  }

  function handleNodeClickInConnectMode(nodeId) {
    if (!state.connectSourceId) {
      state.connectSourceId = nodeId;
      updateConnectBanner();
      syncConnectHighlights();
      return;
    }

    if (state.connectSourceId === nodeId) {
      state.connectSourceId = null;
      updateConnectBanner();
      syncConnectHighlights();
      return;
    }

    openEdgeModal(state.connectSourceId, nodeId);
  }

  function openEdgeModal(sourceId, targetId) {
    const ws = activeWorkspace();
    if (!ws) return;
    const src = ws.nodes.find((n) => n.id === sourceId);
    const dst = ws.nodes.find((n) => n.id === targetId);
    if (!src || !dst) return;

    state.pendingEdge = { sourceId, targetId };
    el.edgeModalRoute.textContent = `${src.name} → ${dst.name}`;
    el.edgeLabelInput.value = "calls";
    el.edgeKindInput.value = "dependency";
    el.edgeFormError.textContent = "";
    el.edgeFormError.classList.add("hidden");
    el.btnSaveEdge.disabled = false;
    el.edgeModal.classList.remove("hidden");
    el.edgeLabelInput.focus();
    el.edgeLabelInput.select();
  }

  function closeEdgeModal() {
    state.pendingEdge = null;
    el.edgeModal.classList.add("hidden");
  }

  async function submitEdgeForm(e) {
    e.preventDefault();
    const ws = activeWorkspace();
    if (!ws || !state.pendingEdge) return;

    const { sourceId, targetId } = state.pendingEdge;
    const label = el.edgeLabelInput.value.trim();
    const kind = el.edgeKindInput.value || "dependency";

    el.edgeFormError.classList.add("hidden");
    el.btnSaveEdge.disabled = true;

    try {
      const created = await apiFetch(`/api/workspaces/${encodeURIComponent(ws.id)}/edges`, {
        method: "POST",
        body: JSON.stringify({
          source_node_id: sourceId,
          target_node_id: targetId,
          label,
          kind,
        }),
      });
      ws.edges.push(created);
      closeEdgeModal();
      setConnectMode(false);
      renderWires();
      renderInspectorConnections();

      const src = ws.nodes.find((n) => n.id === sourceId);
      const dst = ws.nodes.find((n) => n.id === targetId);
      showToast(`Connected "${src ? src.name : sourceId}" → "${dst ? dst.name : targetId}".`);
    } catch (err) {
      el.edgeFormError.textContent = err.message;
      el.edgeFormError.classList.remove("hidden");
    } finally {
      el.btnSaveEdge.disabled = false;
    }
  }

  function promptDeleteEdge(edge) {
    const ws = activeWorkspace();
    if (!ws) return;
    const src = ws.nodes.find((n) => n.id === edge.source_node_id);
    const dst = ws.nodes.find((n) => n.id === edge.target_node_id);
    const srcName = src ? src.name : edge.source_node_id;
    const dstName = dst ? dst.name : edge.target_node_id;
    const labelText = edge.label ? `"${edge.label}" ` : "";

    openConfirmModal({
      title: "Remove Wire",
      message: `Remove connection ${labelText}(${srcName} → ${dstName})?`,
      confirmLabel: "Remove Wire",
      onConfirm: async () => {
        await removeEdgeById(edge.id);
      },
    });
  }

  async function removeEdgeById(edgeId) {
    const ws = activeWorkspace();
    if (!ws) return;
    const edge = ws.edges.find((ed) => ed.id === edgeId);
    await apiFetch(`/api/edges/${encodeURIComponent(edgeId)}`, { method: "DELETE" });
    ws.edges = ws.edges.filter((ed) => ed.id !== edgeId);
    renderWires();
    renderInspectorConnections();

    if (edge) {
      const src = ws.nodes.find((n) => n.id === edge.source_node_id);
      const dst = ws.nodes.find((n) => n.id === edge.target_node_id);
      showToast(`Removed connection ${src ? src.name : edge.source_node_id} → ${dst ? dst.name : edge.target_node_id}.`);
    }
  }

  /* -------------------- Right-Side Node Inspector Drawer (Non-Blocking) -------------------- */

  function ensureKindOption(kindValue) {
    const val = kindValue || "service";
    const exists = Array.from(el.nodeKindInput.options).some((opt) => opt.value === val);
    if (!exists) {
      const opt = document.createElement("option");
      opt.value = val;
      opt.textContent = val;
      el.nodeKindInput.appendChild(opt);
    }
    el.nodeKindInput.value = val;
  }

  function resetDeleteConfirm() {
    state.deleteConfirmArmed = false;
    el.btnDeleteNode.classList.remove("hidden");
    el.inspectorDeleteConfirm.classList.add("hidden");
    el.btnConfirmDeleteNode.disabled = false;
  }

  function openInspector(node = null) {
    const ws = activeWorkspace();
    if (!ws) return;

    if (state.inlinePortNodeId) {
      closeInlinePort(state.inlinePortNodeId);
    }
    closeNewWorkspacePopover();
    setConnectMode(false);
    resetDeleteConfirm();

    state.inspectorOpen = true;
    state.inspectorMode = node ? "edit" : "create";
    state.editingNodeId = node ? node.id : null;

    el.nodeFormError.textContent = "";
    el.nodeFormError.classList.add("hidden");
    el.btnSaveNode.disabled = false;

    if (node) {
      el.inspectorTitle.textContent = node.name || "Edit Node";
      el.inspectorQuickActions.classList.remove("hidden");
      el.inspectorConnections.classList.remove("hidden");
      el.inspectorDeleteWrap.classList.remove("hidden");
      el.btnSaveNode.textContent = "Save Changes";

      el.nodeNameInput.value = node.name || "";
      ensureKindOption(node.kind || "service");
      el.nodeCommandInput.value = node.command || "";
      el.nodeCwdInput.value = node.cwd || "";
      el.nodePortInput.value = node.port != null ? String(node.port) : "";
      el.nodeHealthUrlInput.value = node.health_url || "";
      el.nodeEnvInput.value = formatEnvLines(node.env);
      el.nodeAutostartInput.checked = node.auto_start !== false;
      el.nodeAutorestartInput.checked = Boolean(node.auto_restart);

      syncInspectorLiveHeader();
      renderInspectorConnections();
    } else {
      el.inspectorTitle.textContent = "New Service Node";
      el.inspectorStatusPill.textContent = "NEW";
      el.inspectorStatusPill.className = "status-pill status-pill-idle";
      el.inspectorQuickActions.classList.add("hidden");
      el.inspectorConnections.classList.add("hidden");
      el.inspectorDeleteWrap.classList.add("hidden");
      el.btnSaveNode.textContent = "Create Node";

      el.nodeNameInput.value = "";
      ensureKindOption("service");
      el.nodeCommandInput.value = "";
      el.nodeCwdInput.value = ws.root_path || "";
      el.nodePortInput.value = "";
      el.nodeHealthUrlInput.value = "";
      el.nodeEnvInput.value = "";
      el.nodeAutostartInput.checked = true;
      el.nodeAutorestartInput.checked = false;
    }

    el.nodeInspector.classList.add("open");
    el.nodeInspector.setAttribute("aria-hidden", "false");
    syncSelectedCardHighlight();

    if (!node) {
      el.nodeNameInput.focus();
    }
  }

  function closeInspector() {
    state.inspectorOpen = false;
    state.editingNodeId = null;
    resetDeleteConfirm();
    el.nodeInspector.classList.remove("open");
    el.nodeInspector.setAttribute("aria-hidden", "true");
    syncSelectedCardHighlight();
  }

  function syncInspectorLiveHeader() {
    if (!state.inspectorOpen || state.inspectorMode !== "edit" || !state.editingNodeId) return;
    const ws = activeWorkspace();
    const node = ws ? ws.nodes.find((n) => n.id === state.editingNodeId) : null;
    if (!node) return;

    el.inspectorTitle.textContent = node.name || "Edit Node";
    const pill = getStatusPillMeta(node.id);
    el.inspectorStatusPill.textContent = pill.text;
    el.inspectorStatusPill.className = `status-pill ${pill.cls}`;

    const status = state.statuses.get(node.id);
    const active = Boolean(status && (status.running || status.state === "starting"));
    const busy = state.pendingState.has(node.id);

    el.btnInspectorStart.classList.toggle("hidden", active);
    el.btnInspectorStop.classList.toggle("hidden", !active);
    el.btnInspectorRestart.classList.toggle("hidden", !active);
    el.btnInspectorStart.disabled = busy;
    el.btnInspectorStop.disabled = busy;
    el.btnInspectorRestart.disabled = busy;
  }

  function renderInspectorConnections() {
    if (!state.inspectorOpen || state.inspectorMode !== "edit" || !state.editingNodeId) return;
    const ws = activeWorkspace();
    if (!ws) return;
    const nodeId = state.editingNodeId;

    const touching = ws.edges.filter(
      (ed) => ed.source_node_id === nodeId || ed.target_node_id === nodeId
    );
    el.inspectorConnectionsCount.textContent = String(touching.length);

    if (!touching.length) {
      el.inspectorEdgesList.innerHTML = `<div class="inspector-edges-empty">No connections yet.</div>`;
    } else {
      el.inspectorEdgesList.innerHTML = touching
        .map((edge) => {
          const isOut = edge.source_node_id === nodeId;
          const peerId = isOut ? edge.target_node_id : edge.source_node_id;
          const peer = ws.nodes.find((n) => n.id === peerId);
          const peerName = peer ? peer.name : peerId;
          const dirText = isOut ? "→" : "←";
          const labelHtml = edge.label
            ? `<span class="inspector-edge-label" title="${escapeAttr(edge.label)}">${escapeHtml(edge.label)}</span>`
            : "";

          return `
            <div class="inspector-edge-item">
              <div class="inspector-edge-info">
                <span class="edge-dir-pill" title="${isOut ? "Outgoing dependency" : "Incoming dependency"}">${dirText}</span>
                <span class="inspector-edge-peer" title="${escapeAttr(peerName)}">${escapeHtml(peerName)}</span>
                ${labelHtml}
              </div>
              <button
                type="button"
                class="inspector-edge-remove"
                data-remove-edge-id="${escapeAttr(edge.id)}"
                title="Remove connection"
                aria-label="Remove connection with ${escapeAttr(peerName)}"
              >
                <svg width="11.5" height="11.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                  <line x1="18" y1="6" x2="6" y2="18"></line>
                  <line x1="6" y1="6" x2="18" y2="18"></line>
                </svg>
              </button>
            </div>
          `;
        })
        .join("");
    }

    const peers = ws.nodes.filter((n) => n.id !== nodeId);
    const hasPeers = peers.length > 0;
    el.inspectorConnectRow.classList.toggle("hidden", !hasPeers);
    el.inspectorConnectEmpty.classList.toggle("hidden", hasPeers);

    if (hasPeers) {
      const prevTarget = el.inspectorConnectTarget.value;
      el.inspectorConnectTarget.innerHTML = `<option value="">+ Connect to...</option>`;
      for (const p of peers) {
        const opt = document.createElement("option");
        opt.value = p.id;
        opt.textContent = p.name;
        el.inspectorConnectTarget.appendChild(opt);
      }
      if (prevTarget && peers.some((p) => p.id === prevTarget)) {
        el.inspectorConnectTarget.value = prevTarget;
      }
    }
  }

  async function addInspectorConnection() {
    const ws = activeWorkspace();
    if (!ws || !state.editingNodeId) return;
    const targetId = el.inspectorConnectTarget.value;
    if (!targetId) {
      el.inspectorConnectTarget.focus();
      return;
    }

    const label = el.inspectorConnectLabel.value.trim() || "calls";
    el.btnInspectorConnect.disabled = true;

    try {
      const created = await apiFetch(`/api/workspaces/${encodeURIComponent(ws.id)}/edges`, {
        method: "POST",
        body: JSON.stringify({
          source_node_id: state.editingNodeId,
          target_node_id: targetId,
          label,
          kind: "dependency",
        }),
      });
      ws.edges.push(created);
      el.inspectorConnectTarget.value = "";
      el.inspectorConnectLabel.value = "";
      renderWires();
      renderInspectorConnections();

      const targetNode = ws.nodes.find((n) => n.id === targetId);
      showToast(`Connected to "${targetNode ? targetNode.name : targetId}".`);
    } catch (err) {
      showToast(err.message || "Could not create connection.", "error");
    } finally {
      el.btnInspectorConnect.disabled = false;
    }
  }

  function computeNewNodeCoords(ws) {
    if (!ws || !ws.nodes.length) {
      return { x: 80, y: 110 };
    }
    let rightmost = ws.nodes[0];
    for (const n of ws.nodes) {
      if (n.x > rightmost.x) rightmost = n;
    }
    return {
      x: Math.round(rightmost.x + 340),
      y: Math.round(rightmost.y),
    };
  }

  async function submitNodeForm(e) {
    e.preventDefault();
    const ws = activeWorkspace();
    if (!ws) return;

    el.nodeFormError.classList.add("hidden");

    const name = el.nodeNameInput.value.trim();
    const kind = el.nodeKindInput.value || "service";
    const command = el.nodeCommandInput.value.trim();
    const cwd = el.nodeCwdInput.value.trim() || ws.root_path || "";
    const portRaw = el.nodePortInput.value.trim();
    const healthUrlRaw = el.nodeHealthUrlInput.value.trim();
    const autoStart = Boolean(el.nodeAutostartInput.checked);
    const autoRestart = Boolean(el.nodeAutorestartInput.checked);

    if (!name) {
      el.nodeFormError.textContent = "Service name is required.";
      el.nodeFormError.classList.remove("hidden");
      el.nodeNameInput.focus();
      return;
    }

    if (!command) {
      el.nodeFormError.textContent = "Command is required.";
      el.nodeFormError.classList.remove("hidden");
      el.nodeCommandInput.focus();
      return;
    }

    let port = null;
    if (portRaw !== "") {
      const parsedPort = Number(portRaw);
      if (!Number.isInteger(parsedPort) || parsedPort < 1 || parsedPort > 65535) {
        el.nodeFormError.textContent = "Port must be an integer between 1 and 65535.";
        el.nodeFormError.classList.remove("hidden");
        el.nodePortInput.focus();
        return;
      }
      port = parsedPort;
    }

    let env = {};
    try {
      env = parseEnvLines(el.nodeEnvInput.value);
    } catch (parseErr) {
      el.nodeFormError.textContent = parseErr.message;
      el.nodeFormError.classList.remove("hidden");
      el.nodeEnvInput.focus();
      return;
    }

    const healthUrl = healthUrlRaw !== "" ? healthUrlRaw : null;

    el.btnSaveNode.disabled = true;

    try {
      if (state.inspectorMode === "edit" && state.editingNodeId) {
        const nodeId = state.editingNodeId;
        const updated = await apiFetch(`/api/nodes/${encodeURIComponent(nodeId)}`, {
          method: "PUT",
          body: JSON.stringify({
            name,
            kind,
            command,
            cwd,
            port,
            env,
            auto_start: autoStart,
            health_url: healthUrl,
            auto_restart: autoRestart,
          }),
        });

        const idx = ws.nodes.findIndex((n) => n.id === nodeId);
        if (idx !== -1) {
          ws.nodes[idx] = { ...ws.nodes[idx], ...updated };
        }
        for (const rec of state.logs) {
          if (rec.nodeId === nodeId) rec.nodeName = updated.name;
        }

        renderNodes();
        renderWires();
        renderLogTabs();
        renderLogLines();
        syncInspectorLiveHeader();
        renderInspectorConnections();
        await pollAllStatuses();
        showToast(`Saved "${updated.name}".`);
      } else {
        const coords = computeNewNodeCoords(ws);
        const created = await apiFetch(`/api/workspaces/${encodeURIComponent(ws.id)}/nodes`, {
          method: "POST",
          body: JSON.stringify({
            name,
            kind,
            command,
            cwd,
            port,
            env,
            x: coords.x,
            y: coords.y,
            auto_start: autoStart,
            health_url: healthUrl,
            auto_restart: autoRestart,
          }),
        });

        ws.nodes.push(created);
        el.btnConnectMode.disabled = ws.nodes.length < 2;
        closeInspector();
        renderNodes();
        renderWires();
        renderLogTabs();
        connectNodeEventSource(created);
        fitCanvasToNodes();
        await pollAllStatuses();
        showToast(`Added "${created.name}".`);
      }
    } catch (err) {
      el.nodeFormError.textContent = err.message;
      el.nodeFormError.classList.remove("hidden");
    } finally {
      el.btnSaveNode.disabled = false;
    }
  }

  function armDeleteNodeConfirm() {
    state.deleteConfirmArmed = true;
    el.btnDeleteNode.classList.add("hidden");
    el.inspectorDeleteConfirm.classList.remove("hidden");
    el.btnConfirmDeleteNode.focus();
  }

  async function executeDeleteEditingNode() {
    const ws = activeWorkspace();
    if (!ws || !state.editingNodeId) return;
    const node = ws.nodes.find((n) => n.id === state.editingNodeId);
    if (!node) return;

    el.btnConfirmDeleteNode.disabled = true;
    try {
      await apiFetch(`/api/nodes/${encodeURIComponent(node.id)}`, { method: "DELETE" });
      closeNodeEventSource(node.id);
      state.statuses.delete(node.id);
      state.telemetry.delete(node.id);
      state.pendingState.delete(node.id);
      state.logs = state.logs.filter((l) => l.nodeId !== node.id);
      if (state.logFilter === node.id) state.logFilter = "all";

      ws.nodes = ws.nodes.filter((n) => n.id !== node.id);
      ws.edges = ws.edges.filter(
        (ed) => ed.source_node_id !== node.id && ed.target_node_id !== node.id
      );
      el.btnConnectMode.disabled = ws.nodes.length < 2;
      if (ws.nodes.length < 2) setConnectMode(false);

      closeInspector();
      renderNodes();
      renderWires();
      renderLogTabs();
      renderLogLines();
      updateLogCountPill();
      updateSummaryBar();
      showToast(`Deleted "${node.name}".`);
    } catch (err) {
      el.btnConfirmDeleteNode.disabled = false;
      showToast(err.message || "Could not delete node.", "error");
    }
  }

  /* -------------------- Elevated Service Node Cards -------------------- */

  function renderNodes() {
    const ws = activeWorkspace();
    el.nodesLayer.innerHTML = "";

    const hasNodes = Boolean(ws && ws.nodes.length);
    el.canvasEmpty.classList.toggle("hidden", hasNodes);
    if (!hasNodes) return;

    for (const node of ws.nodes) {
      const card = document.createElement("article");
      card.className = "node-card";
      card.dataset.nodeId = node.id;
      card.style.left = `${node.x}px`;
      card.style.top = `${node.y}px`;

      const cmdText = (node.command || "").trim();
      const cmdDisplay = cmdText || "No command configured";
      const cmdClass = cmdText ? "node-cmd-text" : "node-cmd-text empty";

      card.innerHTML = `
        <div class="node-header" data-drag-handle="true">
          <div class="node-title-wrap">
            <span class="status-dot" data-role="dot"></span>
            <span class="node-name" title="${escapeAttr(node.name)}">${escapeHtml(node.name)}</span>
          </div>
          <span class="status-pill status-pill-idle" data-role="status-pill">IDLE</span>
        </div>

        <div class="node-body" data-role="body">
          <div class="node-cmd-row" title="${escapeAttr(cmdDisplay)}">
            <span class="node-cmd-prompt" aria-hidden="true">$</span>
            <span class="${cmdClass}">${escapeHtml(cmdDisplay)}</span>
            <span class="node-kind">${escapeHtml(node.kind || "service")}</span>
          </div>

          <div class="node-badges" data-role="badges">
            <div class="node-port-slot" data-role="port-slot"></div>
            <div class="node-status-badges" data-role="status-badges"></div>
          </div>

          <div class="sparkline-box">
            <div class="sparkline-header">
              <span>CPU / RAM</span>
              <span class="sparkline-metrics" data-role="metrics">
                <span class="spark-stat"><span class="spark-swatch spark-swatch-cpu"></span><span class="spark-val" data-role="cpu">--%</span></span>
                <span class="spark-stat"><span class="spark-swatch spark-swatch-ram"></span><span class="spark-val" data-role="ram">-- MB</span></span>
              </span>
            </div>
            <svg class="sparkline-svg" viewBox="0 0 240 28" preserveAspectRatio="none" data-role="sparkline"></svg>
          </div>

          <div class="node-error-banner hidden" data-role="error"></div>
        </div>

        <div class="node-footer">
          <div class="node-controls">
            <button type="button" class="node-btn node-btn-start" data-action="start">
              <svg width="9.5" height="9.5" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
                <polygon points="6 3 20 12 6 21 6 3"></polygon>
              </svg>
              <span>Start</span>
            </button>
            <button type="button" class="node-btn hidden" data-action="stop">
              <svg width="9" height="9" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
                <rect x="4" y="4" width="16" height="16" rx="2"></rect>
              </svg>
              <span>Stop</span>
            </button>
            <button type="button" class="node-btn hidden" data-action="restart">
              <svg width="10.5" height="10.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                <polyline points="23 4 23 10 17 10"></polyline>
                <path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"></path>
              </svg>
              <span>Restart</span>
            </button>
          </div>
          <div class="node-meta-actions">
            <button type="button" class="node-btn node-btn-icon node-btn-edit" data-action="edit" title="Inspect &amp; edit service node" aria-label="Edit service node">
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                <path d="M12 20h9"></path>
                <path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z"></path>
              </svg>
            </button>
            <button type="button" class="node-btn node-btn-icon node-btn-logs" data-action="logs" title="Open logs for this service" aria-label="Open logs for this service">
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                <polyline points="4 17 10 11 4 5"></polyline>
                <line x1="12" y1="19" x2="20" y2="19"></line>
              </svg>
            </button>
          </div>
        </div>
      `;

      bindNodeCardEvents(card, node);
      el.nodesLayer.appendChild(card);
      updateNodeCardUI(node);
    }

    syncConnectHighlights();
    syncSelectedCardHighlight();
  }

  function renderNodePortSlot(card, node) {
    const portSlot = card.querySelector('[data-role="port-slot"]');
    if (!portSlot) return;

    if (state.inlinePortNodeId === node.id) {
      portSlot.innerHTML = `
        <div class="port-inline-editor" data-role="port-editor">
          <span class="port-inline-prefix" aria-hidden="true">:</span>
          <input
            type="number"
            class="port-inline-input"
            min="1"
            max="65535"
            inputmode="numeric"
            placeholder="none"
            aria-label="Port number for ${escapeAttr(node.name)}"
            value="${node.port != null ? escapeAttr(String(node.port)) : ""}"
          />
          <button
            type="button"
            class="port-inline-save"
            data-action="save-port"
            title="Save port (Enter)"
            aria-label="Save port"
          >
            <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <polyline points="20 6 9 17 4 12"></polyline>
            </svg>
          </button>
        </div>
      `;

      const editor = portSlot.querySelector('[data-role="port-editor"]');
      const input = portSlot.querySelector(".port-inline-input");
      const saveBtn = portSlot.querySelector('[data-action="save-port"]');

      editor.addEventListener("pointerdown", (e) => e.stopPropagation());
      editor.addEventListener("click", (e) => e.stopPropagation());

      saveBtn.addEventListener("pointerdown", (e) => {
        e.preventDefault();
        e.stopPropagation();
      });
      saveBtn.addEventListener("mousedown", (e) => {
        e.preventDefault();
        e.stopPropagation();
      });
      saveBtn.addEventListener("click", (e) => {
        e.preventDefault();
        e.stopPropagation();
        saveInlinePort(node.id, input.value);
      });

      input.addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          e.stopPropagation();
          saveInlinePort(node.id, input.value);
        } else if (e.key === "Escape") {
          e.preventDefault();
          e.stopPropagation();
          closeInlinePort(node.id);
        }
      });

      input.addEventListener("input", () => {
        editor.classList.remove("invalid");
      });

      input.addEventListener("blur", () => {
        if (!state.inlinePortSaving && state.inlinePortNodeId === node.id) {
          closeInlinePort(node.id);
        }
      });

      input.focus();
      input.select();
      return;
    }

    const status = state.statuses.get(node.id);
    const running = Boolean(status && status.running);
    const conflict = Boolean(status && status.port_conflict);

    if (node.port != null) {
      const safePort = escapeAttr(String(node.port));
      const portBtnTitle = conflict
        ? "Port conflict detected — click to change port"
        : "Click to change port";
      const openLinkHtml =
        running && !conflict
          ? `<a class="metric-badge port-open-link" href="http://127.0.0.1:${safePort}" target="_blank" rel="noopener noreferrer" title="Open http://127.0.0.1:${safePort}" aria-label="Open http://127.0.0.1:${safePort}"><svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="7" y1="17" x2="17" y2="7"></line><polyline points="7 7 17 7 17 17"></polyline></svg></a>`
          : "";

      portSlot.innerHTML = `
        <span class="port-badge-group">
          <button
            type="button"
            class="metric-badge port-badge-btn${conflict ? " conflict" : ""}"
            data-action="edit-port"
            title="${escapeAttr(portBtnTitle)}"
            aria-label="Change port ${safePort}"
          >:${escapeHtml(String(node.port))}${conflict ? " CONFLICT" : ""}</button>${openLinkHtml}
        </span>
      `;
    } else {
      portSlot.innerHTML = `
        <button
          type="button"
          class="metric-badge port-badge-btn port-badge-empty"
          data-action="edit-port"
          title="Click to change port"
          aria-label="Set port for ${escapeAttr(node.name)}"
        >+ port</button>
      `;
    }
  }

  function openInlinePort(nodeId) {
    if (state.connectMode) return;
    const ws = activeWorkspace();
    if (!ws) return;

    if (state.inlinePortNodeId && state.inlinePortNodeId !== nodeId) {
      closeInlinePort(state.inlinePortNodeId);
    }

    const node = ws.nodes.find((n) => n.id === nodeId);
    if (!node) return;
    const card = el.nodesLayer.querySelector(`.node-card[data-node-id="${CSS.escape(nodeId)}"]`);
    if (!card) return;

    state.inlinePortNodeId = nodeId;
    state.inlinePortSaving = false;
    renderNodePortSlot(card, node);
  }

  function closeInlinePort(nodeId) {
    const targetId = nodeId || state.inlinePortNodeId;
    state.inlinePortNodeId = null;
    state.inlinePortSaving = false;

    if (!targetId) return;
    const ws = activeWorkspace();
    if (!ws) return;
    const node = ws.nodes.find((n) => n.id === targetId);
    const card = el.nodesLayer.querySelector(`.node-card[data-node-id="${CSS.escape(targetId)}"]`);
    if (node && card) {
      renderNodePortSlot(card, node);
    }
  }

  async function saveInlinePort(nodeId, rawValue) {
    if (state.inlinePortSaving) return;
    const ws = activeWorkspace();
    if (!ws) return;
    const node = ws.nodes.find((n) => n.id === nodeId);
    if (!node) return;
    const card = el.nodesLayer.querySelector(`.node-card[data-node-id="${CSS.escape(nodeId)}"]`);

    const trimmed = String(rawValue == null ? "" : rawValue).trim();
    let nextPort = null;
    if (trimmed !== "") {
      const parsed = Number(trimmed);
      if (!Number.isInteger(parsed) || parsed < 1 || parsed > 65535) {
        if (card) {
          const editor = card.querySelector('[data-role="port-editor"]');
          const input = card.querySelector(".port-inline-input");
          if (editor) editor.classList.add("invalid");
          if (input) {
            input.focus();
            input.select();
          }
        }
        showToast("Port must be an integer between 1 and 65535.", "error");
        return;
      }
      nextPort = parsed;
    }

    state.inlinePortSaving = true;
    const inputEl = card ? card.querySelector(".port-inline-input") : null;
    const saveBtn = card ? card.querySelector('[data-action="save-port"]') : null;
    if (inputEl) inputEl.disabled = true;
    if (saveBtn) saveBtn.disabled = true;

    try {
      const updated = await apiFetch(`/api/nodes/${encodeURIComponent(nodeId)}`, {
        method: "PUT",
        body: JSON.stringify({ port: nextPort }),
      });

      Object.assign(node, updated);
      state.inlinePortNodeId = null;
      state.inlinePortSaving = false;
      updateNodeCardUI(node);

      // Keep Inspector port input synced if this node is open
      if (
        state.inspectorOpen &&
        state.inspectorMode === "edit" &&
        state.editingNodeId === nodeId &&
        document.activeElement !== el.nodePortInput
      ) {
        el.nodePortInput.value = updated.port != null ? String(updated.port) : "";
      }

      await pollAllStatuses();

      const status = state.statuses.get(nodeId);
      const isRunning = Boolean(status && status.running);
      if (updated.port != null) {
        showToast(
          isRunning
            ? `Port updated to :${updated.port} for "${node.name}" (restart to apply).`
            : `Port updated to :${updated.port} for "${node.name}".`
        );
      } else {
        showToast(`Cleared port for "${node.name}".`);
      }
    } catch (err) {
      state.inlinePortSaving = false;
      if (inputEl) {
        inputEl.disabled = false;
        inputEl.focus();
      }
      if (saveBtn) saveBtn.disabled = false;
      showToast(err.message || "Could not update port.", "error");
    }
  }

  function updateNodeCardUI(node) {
    const card = el.nodesLayer.querySelector(`.node-card[data-node-id="${CSS.escape(node.id)}"]`);
    if (!card) return;

    const status = state.statuses.get(node.id);
    const vState = getVisualState(node.id);
    const running = Boolean(status && status.running);
    const active = Boolean(status && (status.running || status.state === "starting"));
    const busy = state.pendingState.has(node.id);

    card.classList.remove("state-running", "state-starting", "state-error", "state-stopped");
    card.classList.add(`state-${vState}`);

    const dot = card.querySelector('[data-role="dot"]');
    dot.className = `status-dot ${vState}`;

    const pillEl = card.querySelector('[data-role="status-pill"]');
    if (pillEl) {
      const pill = getStatusPillMeta(node.id);
      pillEl.textContent = pill.text;
      pillEl.className = `status-pill ${pill.cls}`;
    }

    // Port slot (preserve active inline editor during 2s polling)
    if (state.inlinePortNodeId !== node.id) {
      renderNodePortSlot(card, node);
    }

    // Status Badges: PID + Uptime + Health + Auto-Restart
    const statusBadgesEl = card.querySelector('[data-role="status-badges"]');
    const badges = [];

    if (running && status && status.pid) {
      badges.push(`<span class="metric-badge pid-active">PID ${escapeHtml(String(status.pid))}</span>`);
    } else {
      badges.push(`<span class="metric-badge">PID —</span>`);
    }

    if (running && status && status.uptime_seconds != null) {
      badges.push(`<span class="metric-badge">${formatUptime(status.uptime_seconds)}</span>`);
    }

    // HTTP Health Check badge
    const healthUrl = (status && status.health_url) || node.health_url || null;
    if (healthUrl) {
      const hStatus = (status && status.health_status) || "none";
      if (hStatus === "healthy") {
        badges.push(
          `<span class="metric-badge health-badge health-healthy" title="Health check passing (${escapeAttr(healthUrl)})">HEALTHY</span>`
        );
      } else if (hStatus === "starting") {
        badges.push(
          `<span class="metric-badge health-badge health-starting" title="Waiting for health check (${escapeAttr(healthUrl)})">STARTING</span>`
        );
      } else if (hStatus === "unhealthy") {
        badges.push(
          `<span class="metric-badge health-badge health-unhealthy" title="Health check failing (${escapeAttr(healthUrl)})">UNHEALTHY</span>`
        );
      } else {
        badges.push(
          `<span class="metric-badge health-badge health-none" title="Health probe configured: ${escapeAttr(healthUrl)}">HEALTH</span>`
        );
      }
    }

    // Auto-Restart badge
    const autoRestart =
      status && typeof status.auto_restart === "boolean"
        ? status.auto_restart
        : Boolean(node.auto_restart);
    const restartCount =
      status && typeof status.restart_count === "number" ? status.restart_count : 0;

    if (autoRestart || restartCount > 0) {
      if (restartCount > 0) {
        badges.push(
          `<span class="metric-badge auto-restart-badge has-restarts" title="Auto-restart enabled (${restartCount} ${restartCount === 1 ? "restart" : "restarts"})">↻${restartCount}</span>`
        );
      } else {
        badges.push(
          `<span class="metric-badge auto-restart-badge" title="Auto-restart on crash enabled">AUTO</span>`
        );
      }
    }

    statusBadgesEl.innerHTML = badges.join("");

    // Telemetry text & sparkline
    const cpuEl = card.querySelector('[data-role="cpu"]');
    const ramEl = card.querySelector('[data-role="ram"]');
    const sparkEl = card.querySelector('[data-role="sparkline"]');

    if (running && status && typeof status.cpu_percent === "number") {
      cpuEl.textContent = `${status.cpu_percent.toFixed(1)}%`;
    } else {
      cpuEl.textContent = "0.0%";
    }

    if (running && status && typeof status.memory_mb === "number") {
      ramEl.textContent = `${status.memory_mb.toFixed(1)} MB`;
    } else {
      ramEl.textContent = "0.0 MB";
    }

    sparkEl.innerHTML = buildSparklineMarkup(node.id);

    // Error banner
    const errEl = card.querySelector('[data-role="error"]');
    let errText = "";
    if (status && status.port_conflict) {
      const owner = status.port_owner_pid
        ? ` (PID ${status.port_owner_pid}${status.port_owner_name ? ` ${status.port_owner_name}` : ""})`
        : "";
      errText = `Port ${status.port} already in use${owner}`;
    } else if (status && status.state === "crashed" && status.last_error) {
      errText = status.last_error;
    }

    errEl.textContent = errText;
    errEl.classList.toggle("hidden", !errText);

    // Contextual footer buttons: Start when stopped/error; Stop + Restart when running/starting
    const btnStart = card.querySelector('[data-action="start"]');
    const btnStop = card.querySelector('[data-action="stop"]');
    const btnRestart = card.querySelector('[data-action="restart"]');

    btnStart.classList.toggle("hidden", active);
    btnStop.classList.toggle("hidden", !active);
    btnRestart.classList.toggle("hidden", !active);

    btnStart.disabled = busy;
    btnStop.disabled = busy;
    btnRestart.disabled = busy;
  }

  function bindNodeCardEvents(card, node) {
    const header = card.querySelector('[data-drag-handle="true"]');

    header.addEventListener("pointerdown", (e) => {
      if (e.button !== 0) return;
      if (state.connectMode) {
        e.stopPropagation();
        return;
      }
      e.stopPropagation();
      card.classList.add("dragging");
      header.setPointerCapture(e.pointerId);
      state.dragging = {
        node,
        card,
        pointerId: e.pointerId,
        startClientX: e.clientX,
        startClientY: e.clientY,
        origX: node.x,
        origY: node.y,
        moved: false,
      };
    });

    header.addEventListener("pointermove", (e) => {
      if (!state.dragging || state.dragging.node.id !== node.id) return;
      const dx = (e.clientX - state.dragging.startClientX) / state.zoom;
      const dy = (e.clientY - state.dragging.startClientY) / state.zoom;
      if (Math.abs(dx) > 2 || Math.abs(dy) > 2) {
        state.dragging.moved = true;
      }
      node.x = Math.round(state.dragging.origX + dx);
      node.y = Math.round(state.dragging.origY + dy);
      card.style.left = `${node.x}px`;
      card.style.top = `${node.y}px`;
      renderWires();
    });

    const finishDrag = async (e) => {
      if (!state.dragging || state.dragging.node.id !== node.id) return;
      const wasMoved = state.dragging.moved;
      card.classList.remove("dragging");
      try {
        header.releasePointerCapture(e.pointerId);
      } catch {
        // Ignore if capture was already released
      }
      state.dragging = null;
      if (wasMoved) {
        await persistLayout();
      }
    };

    header.addEventListener("pointerup", finishDrag);
    header.addEventListener("pointercancel", finishDrag);

    // Control buttons, body click -> Inspector, & Connect-mode selection
    card.addEventListener("click", (e) => {
      if (state.connectMode) {
        e.preventDefault();
        e.stopPropagation();
        handleNodeClickInConnectMode(node.id);
        return;
      }

      const btn = e.target.closest("[data-action]");
      if (btn) {
        const action = btn.dataset.action;
        if (action === "edit-port") {
          e.stopPropagation();
          openInlinePort(node.id);
        } else if (action === "start") {
          e.stopPropagation();
          startNode(node.id);
        } else if (action === "stop") {
          e.stopPropagation();
          stopNode(node.id);
        } else if (action === "restart") {
          e.stopPropagation();
          restartNode(node.id);
        } else if (action === "edit") {
          e.stopPropagation();
          openInspector(node);
        } else if (action === "logs") {
          e.stopPropagation();
          focusNodeLogs(node.id);
        }
        return;
      }

      // Clicking card body (not drag handle / port box / links / footer) opens Right-Side Inspector
      if (
        e.target.closest('[data-drag-handle="true"]') ||
        e.target.closest('[data-role="port-slot"]') ||
        e.target.closest(".port-inline-editor") ||
        e.target.closest(".port-open-link") ||
        e.target.closest(".node-footer") ||
        e.target.closest("a")
      ) {
        return;
      }

      if (e.target.closest('[data-role="body"]')) {
        e.stopPropagation();
        openInspector(node);
      }
    });
  }

  async function persistLayout() {
    const ws = activeWorkspace();
    if (!ws) return;
    try {
      await apiFetch(`/api/workspaces/${encodeURIComponent(ws.id)}/layout`, {
        method: "PUT",
        body: JSON.stringify({
          nodes: ws.nodes.map((n) => ({ id: n.id, x: n.x, y: n.y })),
        }),
      });
      el.layoutSavePill.classList.remove("hidden");
      window.clearTimeout(state.layoutSaveTimer);
      state.layoutSaveTimer = window.setTimeout(() => {
        el.layoutSavePill.classList.add("hidden");
      }, 1800);
    } catch (err) {
      showToast(`Could not save layout: ${err.message}`, "error");
    }
  }

  /* -------------------- SVG Bezier Wires -------------------- */

  function computeWireState(edge) {
    const s1 = getVisualState(edge.source_node_id);
    const s2 = getVisualState(edge.target_node_id);
    if (s1 === "error" || s2 === "error") return "error";
    if (s1 === "starting" || s2 === "starting") return "starting";
    if (s1 === "running" || s2 === "running") return "running";
    return "stopped";
  }

  function getNodeRect(node) {
    const card = el.nodesLayer.querySelector(`.node-card[data-node-id="${CSS.escape(node.id)}"]`);
    const width = card ? card.offsetWidth : 288;
    const height = card ? card.offsetHeight : 220;
    return { x: node.x, y: node.y, w: width, h: height };
  }

  function renderWires() {
    const ws = activeWorkspace();
    el.wiresLayer.innerHTML = "";
    if (!ws || !ws.edges.length) return;

    const nodeMap = new Map(ws.nodes.map((n) => [n.id, n]));

    for (const edge of ws.edges) {
      const src = nodeMap.get(edge.source_node_id);
      const dst = nodeMap.get(edge.target_node_id);
      if (!src || !dst) continue;

      const r1 = getNodeRect(src);
      const r2 = getNodeRect(dst);

      const c1x = r1.x + r1.w / 2;
      const c1y = r1.y + r1.h / 2;
      const c2x = r2.x + r2.w / 2;
      const c2y = r2.y + r2.h / 2;

      const dx = c2x - c1x;
      const dy = c2y - c1y;

      let x1, y1, x2, y2, cx1, cy1, cx2, cy2;

      if (Math.abs(dx) >= Math.abs(dy) * 0.75) {
        if (dx >= 0) {
          x1 = r1.x + r1.w;
          y1 = c1y;
          x2 = r2.x;
          y2 = c2y;
        } else {
          x1 = r1.x;
          y1 = c1y;
          x2 = r2.x + r2.w;
          y2 = c2y;
        }
        const bend = Math.max(56, Math.min(180, Math.abs(x2 - x1) * 0.48));
        const dir = x2 >= x1 ? 1 : -1;
        cx1 = x1 + dir * bend;
        cy1 = y1;
        cx2 = x2 - dir * bend;
        cy2 = y2;
      } else {
        if (dy >= 0) {
          x1 = c1x;
          y1 = r1.y + r1.h;
          x2 = c2x;
          y2 = r2.y;
        } else {
          x1 = c1x;
          y1 = r1.y;
          x2 = c2x;
          y2 = r2.y + r2.h;
        }
        const bend = Math.max(48, Math.min(150, Math.abs(y2 - y1) * 0.48));
        const dir = y2 >= y1 ? 1 : -1;
        cx1 = x1;
        cy1 = y1 + dir * bend;
        cx2 = x2;
        cy2 = y2 - dir * bend;
      }

      const d = `M ${x1} ${y1} C ${cx1} ${cy1}, ${cx2} ${cy2}, ${x2} ${y2}`;
      const wireState = computeWireState(edge);

      const g = document.createElementNS(SVG_NS, "g");
      g.setAttribute("class", `wire-group state-${wireState}`);

      const basePath = document.createElementNS(SVG_NS, "path");
      basePath.setAttribute("class", "wire-base");
      basePath.setAttribute("d", d);
      g.appendChild(basePath);

      const flowPath = document.createElementNS(SVG_NS, "path");
      flowPath.setAttribute("class", "wire-flow");
      flowPath.setAttribute("d", d);
      g.appendChild(flowPath);

      const dot1 = document.createElementNS(SVG_NS, "circle");
      dot1.setAttribute("class", "wire-endpoint");
      dot1.setAttribute("cx", String(x1));
      dot1.setAttribute("cy", String(y1));
      dot1.setAttribute("r", "3.5");
      g.appendChild(dot1);

      const dot2 = document.createElementNS(SVG_NS, "circle");
      dot2.setAttribute("class", "wire-endpoint");
      dot2.setAttribute("cx", String(x2));
      dot2.setAttribute("cy", String(y2));
      dot2.setAttribute("r", "3.5");
      g.appendChild(dot2);

      // Exact cubic Bezier midpoint at t = 0.5 — interactive pill to delete edge
      const mx = 0.125 * x1 + 0.375 * cx1 + 0.375 * cx2 + 0.125 * x2;
      const my = 0.125 * y1 + 0.375 * cy1 + 0.375 * cy2 + 0.125 * y2;
      const displayLabel = (edge.label || "").trim();

      const labelGroup = document.createElementNS(SVG_NS, "g");
      labelGroup.setAttribute("class", "wire-label-group");
      labelGroup.setAttribute("data-edge-id", edge.id);

      const title = document.createElementNS(SVG_NS, "title");
      title.textContent = displayLabel
        ? `${displayLabel} — click to remove wire`
        : "Click to remove wire";
      labelGroup.appendChild(title);

      if (displayLabel) {
        const pillW = Math.max(58, displayLabel.length * 6.8 + 26);
        const pillH = 20;

        const rect = document.createElementNS(SVG_NS, "rect");
        rect.setAttribute("class", "wire-label-bg");
        rect.setAttribute("x", String(mx - pillW / 2));
        rect.setAttribute("y", String(my - pillH / 2));
        rect.setAttribute("width", String(pillW));
        rect.setAttribute("height", String(pillH));
        rect.setAttribute("rx", "10");
        labelGroup.appendChild(rect);

        const text = document.createElementNS(SVG_NS, "text");
        text.setAttribute("class", "wire-label-text");
        text.setAttribute("x", String(mx - 4));
        text.setAttribute("y", String(my));
        text.textContent = displayLabel;
        labelGroup.appendChild(text);

        const closeGlyph = document.createElementNS(SVG_NS, "text");
        closeGlyph.setAttribute("class", "wire-label-close");
        closeGlyph.setAttribute("x", String(mx + pillW / 2 - 9));
        closeGlyph.setAttribute("y", String(my));
        closeGlyph.textContent = "×";
        labelGroup.appendChild(closeGlyph);
      } else {
        const pillW = 22;
        const pillH = 18;

        const rect = document.createElementNS(SVG_NS, "rect");
        rect.setAttribute("class", "wire-label-bg");
        rect.setAttribute("x", String(mx - pillW / 2));
        rect.setAttribute("y", String(my - pillH / 2));
        rect.setAttribute("width", String(pillW));
        rect.setAttribute("height", String(pillH));
        rect.setAttribute("rx", "9");
        labelGroup.appendChild(rect);

        const closeGlyph = document.createElementNS(SVG_NS, "text");
        closeGlyph.setAttribute("class", "wire-label-close");
        closeGlyph.setAttribute("x", String(mx));
        closeGlyph.setAttribute("y", String(my));
        closeGlyph.textContent = "×";
        labelGroup.appendChild(closeGlyph);
      }

      labelGroup.addEventListener("pointerdown", (e) => {
        e.stopPropagation();
      });
      labelGroup.addEventListener("click", (e) => {
        e.stopPropagation();
        promptDeleteEdge(edge);
      });

      g.appendChild(labelGroup);
      el.wiresLayer.appendChild(g);
    }
  }

  /* -------------------- Process Actions & Polling -------------------- */

  async function pollAllStatuses() {
    const ws = activeWorkspace();
    if (!ws || !ws.nodes.length) {
      updateSummaryBar();
      return;
    }

    await Promise.all(
      ws.nodes.map(async (node) => {
        try {
          const st = await apiFetch(`/api/nodes/${encodeURIComponent(node.id)}/status`);
          state.statuses.set(node.id, st);
          recordTelemetry(node.id, st);
          updateNodeCardUI(node);
        } catch {
          // Transient polling errors are ignored silently to keep console clean
        }
      })
    );

    renderWires();
    updateSummaryBar();
    updateLogTabDots();
    syncInspectorLiveHeader();
  }

  function updateSummaryBar() {
    const ws = activeWorkspace();
    const total = ws ? ws.nodes.length : 0;
    let running = 0;
    let hasError = false;

    if (ws) {
      for (const n of ws.nodes) {
        const vs = getVisualState(n.id);
        if (vs === "running") running += 1;
        if (vs === "error") hasError = true;
      }
    }

    el.summaryText.textContent = `${running} / ${total} running`;
    el.summaryDot.className = `summary-dot ${hasError ? "error" : running > 0 ? "active" : ""}`;
  }

  async function startNode(nodeId) {
    state.pendingState.set(nodeId, "starting");
    refreshNodeAndWires(nodeId);
    try {
      const st = await apiFetch(`/api/nodes/${encodeURIComponent(nodeId)}/start`, { method: "POST" });
      state.statuses.set(nodeId, st);
      recordTelemetry(nodeId, st);
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      state.pendingState.delete(nodeId);
      await pollAllStatuses();
    }
  }

  async function stopNode(nodeId) {
    state.pendingState.set(nodeId, "stopping");
    refreshNodeAndWires(nodeId);
    try {
      const st = await apiFetch(`/api/nodes/${encodeURIComponent(nodeId)}/stop`, { method: "POST" });
      state.statuses.set(nodeId, st);
      recordTelemetry(nodeId, st);
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      state.pendingState.delete(nodeId);
      await pollAllStatuses();
    }
  }

  async function restartNode(nodeId) {
    state.pendingState.set(nodeId, "starting");
    refreshNodeAndWires(nodeId);
    try {
      await apiFetch(`/api/nodes/${encodeURIComponent(nodeId)}/stop`, { method: "POST" });
      const st = await apiFetch(`/api/nodes/${encodeURIComponent(nodeId)}/start`, { method: "POST" });
      state.statuses.set(nodeId, st);
      recordTelemetry(nodeId, st);
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      state.pendingState.delete(nodeId);
      await pollAllStatuses();
    }
  }

  function refreshNodeAndWires(nodeId) {
    const ws = activeWorkspace();
    if (!ws) return;
    const node = ws.nodes.find((n) => n.id === nodeId);
    if (node) updateNodeCardUI(node);
    renderWires();
    updateLogTabDots();
    syncInspectorLiveHeader();
  }

  async function bootWorkspace() {
    const ws = activeWorkspace();
    if (!ws || el.btnBoot.disabled) return;
    el.btnBoot.disabled = true;
    for (const node of ws.nodes) {
      if (node.auto_start) state.pendingState.set(node.id, "starting");
    }
    for (const node of ws.nodes) updateNodeCardUI(node);
    renderWires();
    syncInspectorLiveHeader();

    try {
      const res = await apiFetch(`/api/workspaces/${encodeURIComponent(ws.id)}/boot`, {
        method: "POST",
      });
      if (res.failed > 0) {
        const failedNames = res.results
          .filter((r) => !r.ok)
          .map((r) => `${r.name}: ${r.error}`)
          .join("; ");
        showToast(`Booted ${res.succeeded}, failed ${res.failed} — ${failedNames}`, "error");
      } else {
        showToast(`Workspace booted (${res.succeeded} running).`);
      }
    } catch (err) {
      showToast(`Boot failed: ${err.message}`, "error");
    } finally {
      for (const node of ws.nodes) state.pendingState.delete(node.id);
      el.btnBoot.disabled = false;
      await pollAllStatuses();
    }
  }

  async function shutdownWorkspace() {
    const ws = activeWorkspace();
    if (!ws || el.btnShutdown.disabled) return;
    el.btnShutdown.disabled = true;
    try {
      const res = await apiFetch(`/api/workspaces/${encodeURIComponent(ws.id)}/shutdown`, {
        method: "POST",
      });
      showToast(`Workspace shut down (${res.succeeded} stopped).`);
    } catch (err) {
      showToast(`Shutdown failed: ${err.message}`, "error");
    } finally {
      el.btnShutdown.disabled = false;
      await pollAllStatuses();
    }
  }

  /* -------------------- Collapsible SSE Log Drawer -------------------- */

  function setLogDrawerCollapsed(collapsed) {
    el.logDrawer.classList.toggle("collapsed", Boolean(collapsed));
    el.btnToggleDrawer.setAttribute("aria-expanded", String(!collapsed));
    if (!collapsed && el.chkAutoscroll.checked) {
      el.logOutput.scrollTop = el.logOutput.scrollHeight;
    }
  }

  function toggleLogDrawer() {
    const isCollapsed = el.logDrawer.classList.contains("collapsed");
    setLogDrawerCollapsed(!isCollapsed);
  }

  function closeNodeEventSource(nodeId) {
    const entry = state.eventSources.get(nodeId);
    if (!entry) return;
    try {
      entry.es.close();
    } catch {
      // Ignore close errors
    }
    if (entry.isOpen) {
      state.sseOpenCount = Math.max(0, state.sseOpenCount - 1);
    }
    state.eventSources.delete(nodeId);
    updateSseBadge();
  }

  function closeAllEventSources() {
    for (const entry of state.eventSources.values()) {
      try {
        entry.es.close();
      } catch {
        // Ignore close errors
      }
    }
    state.eventSources.clear();
    state.sseOpenCount = 0;
    updateSseBadge();
  }

  function connectNodeEventSource(node) {
    closeNodeEventSource(node.id);
    const url = `/api/nodes/${encodeURIComponent(node.id)}/logs?tail=80&follow=true`;
    const es = new EventSource(url);
    const handle = { es, isOpen: false };

    es.onopen = () => {
      if (!handle.isOpen) {
        handle.isOpen = true;
        state.sseOpenCount += 1;
        updateSseBadge();
      }
    };

    es.addEventListener("log", (ev) => {
      try {
        const entry = JSON.parse(ev.data);
        const ws = activeWorkspace();
        const currentNode = (ws && ws.nodes.find((n) => n.id === node.id)) || node;
        appendLogEntry(currentNode, entry);
      } catch {
        // Ignore malformed frame
      }
    });

    es.onerror = () => {
      if (handle.isOpen) {
        handle.isOpen = false;
        state.sseOpenCount = Math.max(0, state.sseOpenCount - 1);
        updateSseBadge();
      }
    };

    state.eventSources.set(node.id, handle);
  }

  function connectAllEventSources() {
    const ws = activeWorkspace();
    if (!ws) return;

    for (const node of ws.nodes) {
      connectNodeEventSource(node);
    }
  }

  function updateSseBadge() {
    const live = state.sseOpenCount > 0;
    el.sseIndicator.classList.toggle("live", live);
    el.sseLabel.textContent = live ? `SSE · ${state.sseOpenCount}` : "SSE";
  }

  function isErrorLogRecord(record) {
    if (record.stream === "stderr") return true;
    return ERROR_LOG_PATTERN.test(record.line || "");
  }

  function matchesLogFilters(record) {
    if (state.logFilter !== "all" && record.nodeId !== state.logFilter) {
      return false;
    }
    if (state.logErrorsOnly && !isErrorLogRecord(record)) {
      return false;
    }
    if (state.logSearch) {
      const q = state.logSearch.toLowerCase();
      const inLine = (record.line || "").toLowerCase().includes(q);
      const inNode = (record.nodeName || "").toLowerCase().includes(q);
      if (!inLine && !inNode) return false;
    }
    return true;
  }

  function getFilteredLogs() {
    return state.logs.filter(matchesLogFilters);
  }

  function updateLogCountPill() {
    if (!el.logCountPill) return;
    const total = state.logs.length;
    const isFiltered = state.logFilter !== "all" || state.logErrorsOnly || Boolean(state.logSearch);
    if (isFiltered) {
      const shown = getFilteredLogs().length;
      el.logCountPill.textContent = `${shown} / ${total}`;
    } else {
      el.logCountPill.textContent = String(total);
    }
  }

  function appendLogEntry(node, entry) {
    const record = {
      nodeId: node.id,
      nodeName: node.name,
      seq: entry.seq,
      timestamp: entry.timestamp,
      stream: entry.stream || "stdout",
      line: entry.line || "",
    };

    // Deduplicate on reconnect by (nodeId, seq)
    const exists = state.logs.some((l) => l.nodeId === record.nodeId && l.seq === record.seq);
    if (exists) return;

    state.logs.push(record);
    if (state.logs.length > MAX_LOG_LINES_TOTAL) {
      state.logs.splice(0, state.logs.length - MAX_LOG_LINES_TOTAL);
    }

    if (matchesLogFilters(record)) {
      const emptyEl = el.logOutput.querySelector(".log-empty");
      if (emptyEl) emptyEl.remove();
      el.logOutput.appendChild(createLogLineElement(record));
      if (el.chkAutoscroll.checked && !el.logDrawer.classList.contains("collapsed")) {
        el.logOutput.scrollTop = el.logOutput.scrollHeight;
      }
    }

    updateLogTabCounts();
    updateLogCountPill();
  }

  function getStreamPillMeta(stream) {
    if (stream === "stderr") return { label: "ERR", cls: "pill-err" };
    if (stream === "system") return { label: "SYS", cls: "pill-sys" };
    return { label: "OUT", cls: "pill-out" };
  }

  function createLogLineElement(record) {
    const row = document.createElement("div");
    row.className = `log-line stream-${record.stream}`;
    const pill = getStreamPillMeta(record.stream);
    row.innerHTML = `
      <span class="log-ts">${escapeHtml(formatTime(record.timestamp))}</span>
      <span class="log-node" title="${escapeAttr(record.nodeName)}">${escapeHtml(record.nodeName)}</span>
      <span class="log-stream-pill ${pill.cls}">${pill.label}</span>
      <span class="log-msg">${escapeHtml(record.line)}</span>
    `;
    return row;
  }

  function renderLogTabs() {
    const ws = activeWorkspace();
    el.logTabs.innerHTML = "";

    const allTab = document.createElement("button");
    allTab.type = "button";
    allTab.className = `log-tab ${state.logFilter === "all" ? "active" : ""}`;
    allTab.dataset.filter = "all";
    allTab.setAttribute("role", "tab");
    allTab.innerHTML = `<span>All</span><span class="log-tab-count" data-count-for="all">0</span>`;
    el.logTabs.appendChild(allTab);

    if (ws) {
      for (const node of ws.nodes) {
        const tab = document.createElement("button");
        tab.type = "button";
        tab.className = `log-tab ${state.logFilter === node.id ? "active" : ""}`;
        tab.dataset.filter = node.id;
        tab.setAttribute("role", "tab");
        tab.innerHTML = `
          <span class="log-tab-dot ${getVisualState(node.id)}" data-tab-dot="${escapeAttr(node.id)}"></span>
          <span>${escapeHtml(node.name)}</span>
          <span class="log-tab-count" data-count-for="${escapeAttr(node.id)}">0</span>
        `;
        el.logTabs.appendChild(tab);
      }
    }

    updateLogTabCounts();
  }

  function updateLogTabDots() {
    const ws = activeWorkspace();
    if (!ws) return;
    for (const node of ws.nodes) {
      const dot = el.logTabs.querySelector(`[data-tab-dot="${CSS.escape(node.id)}"]`);
      if (dot) dot.className = `log-tab-dot ${getVisualState(node.id)}`;
    }
  }

  function updateLogTabCounts() {
    const allCount = el.logTabs.querySelector('[data-count-for="all"]');
    if (allCount) allCount.textContent = String(state.logs.length);

    const counts = new Map();
    for (const l of state.logs) {
      counts.set(l.nodeId, (counts.get(l.nodeId) || 0) + 1);
    }

    const ws = activeWorkspace();
    if (!ws) return;
    for (const node of ws.nodes) {
      const badge = el.logTabs.querySelector(`[data-count-for="${CSS.escape(node.id)}"]`);
      if (badge) badge.textContent = String(counts.get(node.id) || 0);
    }
  }

  function renderLogLines() {
    el.logOutput.innerHTML = "";
    const filtered = getFilteredLogs();
    updateLogCountPill();

    if (!filtered.length) {
      const emptyMsg =
        state.logSearch || state.logErrorsOnly
          ? "No logs match the current search or error filter."
          : "No logs captured yet for this filter.";
      el.logOutput.innerHTML = `<div class="log-empty">${emptyMsg}</div>`;
      return;
    }

    const frag = document.createDocumentFragment();
    for (const record of filtered) {
      frag.appendChild(createLogLineElement(record));
    }
    el.logOutput.appendChild(frag);
    if (el.chkAutoscroll.checked) {
      el.logOutput.scrollTop = el.logOutput.scrollHeight;
    }
  }

  function focusNodeLogs(nodeId) {
    setLogDrawerCollapsed(false);
    setLogFilter(nodeId);
  }

  function setLogFilter(filterId) {
    state.logFilter = filterId;
    for (const tab of el.logTabs.querySelectorAll(".log-tab")) {
      tab.classList.toggle("active", tab.dataset.filter === filterId);
    }
    renderLogLines();
  }

  function toggleLogErrorsOnly() {
    state.logErrorsOnly = !state.logErrorsOnly;
    el.btnLogErrors.classList.toggle("active", state.logErrorsOnly);
    el.btnLogErrors.setAttribute("aria-pressed", String(state.logErrorsOnly));
    setLogDrawerCollapsed(false);
    renderLogLines();
  }

  async function copyVisibleLogs() {
    const filtered = getFilteredLogs();
    if (!filtered.length) {
      showToast("No visible log lines to copy.");
      return;
    }

    const payload = filtered
      .map((r) => `[${formatTime(r.timestamp)}] [${r.nodeName}] [${r.stream}] ${r.line}`)
      .join("\n");

    try {
      if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
        await navigator.clipboard.writeText(payload);
      } else {
        const ta = document.createElement("textarea");
        ta.value = payload;
        ta.setAttribute("readonly", "");
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        document.execCommand("copy");
        ta.remove();
      }
      showToast(`Copied ${filtered.length} log ${filtered.length === 1 ? "line" : "lines"}`);
    } catch {
      showToast("Could not access clipboard.", "error");
    }
  }

  function clearLogs() {
    if (state.logFilter === "all") {
      state.logs = [];
    } else {
      state.logs = state.logs.filter((l) => l.nodeId !== state.logFilter);
    }
    updateLogTabCounts();
    renderLogLines();
  }

  /* -------------------- Folder Scan Modal -------------------- */

  function openScanModal() {
    if (state.inlinePortNodeId) {
      closeInlinePort(state.inlinePortNodeId);
    }
    closeNewWorkspacePopover();
    closeShortcutsPopover();
    setConnectMode(false);
    state.lastScan = null;
    el.scanPathInput.value = "";
    el.scanNameInput.value = "";
    el.scanError.textContent = "";
    el.scanError.classList.add("hidden");
    el.scanPreview.classList.add("hidden");
    el.btnImportScan.disabled = true;
    el.scanModal.classList.remove("hidden");
    el.scanPathInput.focus();
  }

  function closeScanModal() {
    el.scanModal.classList.add("hidden");
  }

  async function runFolderScan(e) {
    e.preventDefault();
    const rawPath = el.scanPathInput.value.trim();
    const nameOverride = el.scanNameInput.value.trim() || null;

    el.scanError.classList.add("hidden");
    el.scanPreview.classList.add("hidden");
    el.btnImportScan.disabled = true;

    if (!rawPath) {
      el.scanError.textContent = "Please enter a local directory path to scan.";
      el.scanError.classList.remove("hidden");
      return;
    }

    el.btnRunScan.disabled = true;
    el.btnRunScan.textContent = "Scanning…";

    try {
      const result = await apiFetch("/api/workspaces/scan", {
        method: "POST",
        body: JSON.stringify({
          path: rawPath,
          name: nameOverride,
          create_workspace: false,
        }),
      });
      state.lastScan = { path: rawPath, name: nameOverride, result };
      renderScanPreview(result);
      el.btnImportScan.disabled = false;
    } catch (err) {
      el.scanError.textContent = err.message;
      el.scanError.classList.remove("hidden");
    } finally {
      el.btnRunScan.disabled = false;
      el.btnRunScan.textContent = "Scan";
    }
  }

  function renderScanPreview(result) {
    el.scanPreview.classList.remove("hidden");

    const stacks =
      result.detected && result.detected.stacks.length ? result.detected.stacks : ["custom"];
    el.scanStacks.innerHTML = stacks
      .map((s) => `<span class="pill pill-muted">${escapeHtml(s)}</span>`)
      .join("");

    const git = result.detected && result.detected.git;
    if (git && git.present) {
      el.scanGitRow.classList.remove("hidden");
      el.scanGitValue.textContent = git.branch ? `git (${git.branch})` : "git repo";
    } else {
      el.scanGitRow.classList.add("hidden");
    }

    const envFiles = (result.detected && result.detected.env_files) || [];
    if (envFiles.length) {
      el.scanEnvRow.classList.remove("hidden");
      const allKeys = envFiles.flatMap((f) => f.keys || []);
      el.scanEnvValue.textContent = allKeys.length
        ? `${envFiles.length} file(s) · ${allKeys.slice(0, 4).join(", ")}${allKeys.length > 4 ? "…" : ""}`
        : `${envFiles.length} file(s)`;
    } else {
      el.scanEnvRow.classList.add("hidden");
    }

    const nodes = result.nodes || [];
    el.scanNodesCount.textContent = `${nodes.length} ${nodes.length === 1 ? "node" : "nodes"}`;
    if (!nodes.length) {
      el.scanNodesList.innerHTML = `<div class="muted" style="font-size:12px;">No runnable services detected — workspace will be imported empty.</div>`;
    } else {
      el.scanNodesList.innerHTML = nodes
        .map(
          (n) => `
            <div class="scan-node-item">
              <div class="scan-node-info">
                <span class="scan-node-name">${escapeHtml(n.name)}</span>
                <span class="scan-node-cmd" title="${escapeAttr(n.command)}">${escapeHtml(n.command)}</span>
              </div>
              <span class="node-kind">${escapeHtml(n.port ? `:${n.port}` : n.kind)}</span>
            </div>
          `
        )
        .join("");
    }
  }

  async function importScannedWorkspace() {
    if (!state.lastScan) return;
    el.btnImportScan.disabled = true;
    el.btnImportScan.textContent = "Importing…";

    try {
      const payload = {
        path: state.lastScan.path,
        name: el.scanNameInput.value.trim() || state.lastScan.name || null,
        create_workspace: true,
      };
      const res = await apiFetch("/api/workspaces/scan", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      closeScanModal();
      const createdId = res.workspace ? res.workspace.id : null;
      await loadWorkspaces(createdId);
      showToast(`Imported workspace "${res.workspace ? res.workspace.name : res.suggested_name}".`);
    } catch (err) {
      el.scanError.textContent = err.message;
      el.scanError.classList.remove("hidden");
    } finally {
      el.btnImportScan.disabled = false;
      el.btnImportScan.textContent = "Import Workspace";
    }
  }

  /* -------------------- Global Events, Shortcuts, Pan & Drawer Resize -------------------- */

  function bindGlobalEvents() {
    // Workspace Cluster (Custom Rounded Dropdown)
    el.workspaceDropdownTrigger.addEventListener("click", (e) => {
      e.stopPropagation();
      toggleWorkspaceDropdown();
    });

    el.workspaceDropdownTrigger.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        e.stopPropagation();
        if (!state.workspaceMenuOpen) {
          openWorkspaceDropdown();
        } else {
          setWorkspaceMenuFocus(state.workspaceMenuFocusIndex + (e.key === "ArrowDown" ? 1 : -1));
        }
      } else if (e.key === "Enter" || e.key === " ") {
        if (state.workspaceMenuOpen) {
          e.preventDefault();
          e.stopPropagation();
          const chosen = state.workspaces[state.workspaceMenuFocusIndex];
          closeWorkspaceDropdown(true);
          if (chosen && chosen.id !== state.activeWorkspaceId) {
            selectWorkspace(chosen.id);
          }
        }
      } else if (e.key === "Escape" && state.workspaceMenuOpen) {
        e.preventDefault();
        e.stopPropagation();
        closeWorkspaceDropdown(true);
      }
    });

    el.btnRenameWorkspace.addEventListener("click", () => {
      if (state.renamingWorkspace) {
        cancelWorkspaceRename();
      } else {
        startWorkspaceRename();
      }
    });

    el.btnSaveRename.addEventListener("pointerdown", (e) => {
      e.preventDefault();
      e.stopPropagation();
    });
    el.btnSaveRename.addEventListener("mousedown", (e) => {
      e.preventDefault();
      e.stopPropagation();
    });
    el.btnSaveRename.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      saveWorkspaceRename();
    });

    el.workspaceRenameInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        e.stopPropagation();
        saveWorkspaceRename();
      } else if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        cancelWorkspaceRename();
      }
    });

    el.workspaceRenameInput.addEventListener("blur", () => {
      if (state.renamingWorkspace && !state.renameSaving) {
        cancelWorkspaceRename();
      }
    });

    el.btnNewWorkspace.addEventListener("click", (e) => {
      e.stopPropagation();
      const isOpen = !el.newWorkspacePopover.classList.contains("hidden");
      if (isOpen) closeNewWorkspacePopover();
      else openNewWorkspacePopover();
    });

    el.btnCloseNewWorkspace.addEventListener("click", closeNewWorkspacePopover);
    el.btnCancelNewWorkspace.addEventListener("click", closeNewWorkspacePopover);
    el.newWorkspaceForm.addEventListener("submit", submitNewWorkspace);

    el.btnDeleteWorkspace.addEventListener("click", promptDeleteWorkspace);

    // Topbar Right & Empty State Actions
    el.btnAddNode.addEventListener("click", () => openInspector(null));
    el.btnEmptyAddNode.addEventListener("click", () => openInspector(null));
    el.btnOpenScan.addEventListener("click", openScanModal);
    el.btnEmptyScan.addEventListener("click", openScanModal);
    el.btnBoot.addEventListener("click", bootWorkspace);
    el.btnShutdown.addEventListener("click", shutdownWorkspace);

    // Floating Canvas Toolbar
    el.btnConnectMode.addEventListener("click", () => {
      setConnectMode(!state.connectMode);
    });
    el.btnCancelConnect.addEventListener("click", () => {
      setConnectMode(false);
    });
    el.btnZoomOut.addEventListener("click", () => zoomCanvasStep(-ZOOM_STEP));
    el.btnZoomIn.addEventListener("click", () => zoomCanvasStep(ZOOM_STEP));
    el.canvasZoomReadout.addEventListener("click", resetCanvasZoom);
    el.btnFitView.addEventListener("click", fitCanvasToNodes);
    el.btnShortcuts.addEventListener("click", (e) => {
      e.stopPropagation();
      toggleShortcutsPopover();
    });
    el.btnCloseShortcuts.addEventListener("click", closeShortcutsPopover);

    // Close popovers on outside click
    document.addEventListener("click", (e) => {
      if (state.workspaceMenuOpen && !el.workspaceDropdown.contains(e.target)) {
        closeWorkspaceDropdown(false);
      }
      if (
        !el.newWorkspacePopover.classList.contains("hidden") &&
        !el.newWorkspacePopover.contains(e.target) &&
        !el.btnNewWorkspace.contains(e.target)
      ) {
        closeNewWorkspacePopover();
      }
      if (
        !el.shortcutsPopover.classList.contains("hidden") &&
        !el.shortcutsPopover.contains(e.target) &&
        !el.btnShortcuts.contains(e.target)
      ) {
        closeShortcutsPopover();
      }
    });

    // Right-Side Node Inspector Events
    el.btnCloseInspector.addEventListener("click", closeInspector);
    el.btnCancelNode.addEventListener("click", closeInspector);
    el.nodeForm.addEventListener("submit", submitNodeForm);

    el.btnInspectorStart.addEventListener("click", () => {
      if (state.editingNodeId) startNode(state.editingNodeId);
    });
    el.btnInspectorStop.addEventListener("click", () => {
      if (state.editingNodeId) stopNode(state.editingNodeId);
    });
    el.btnInspectorRestart.addEventListener("click", () => {
      if (state.editingNodeId) restartNode(state.editingNodeId);
    });
    el.btnInspectorLogs.addEventListener("click", () => {
      if (state.editingNodeId) focusNodeLogs(state.editingNodeId);
    });

    el.btnDeleteNode.addEventListener("click", armDeleteNodeConfirm);
    el.btnCancelDeleteNode.addEventListener("click", resetDeleteConfirm);
    el.btnConfirmDeleteNode.addEventListener("click", executeDeleteEditingNode);

    el.inspectorEdgesList.addEventListener("click", async (e) => {
      const btn = e.target.closest("[data-remove-edge-id]");
      if (!btn) return;
      const edgeId = btn.dataset.removeEdgeId;
      btn.disabled = true;
      try {
        await removeEdgeById(edgeId);
      } catch (err) {
        btn.disabled = false;
        showToast(err.message || "Could not remove connection.", "error");
      }
    });

    el.btnInspectorConnect.addEventListener("click", addInspectorConnection);
    el.inspectorConnectLabel.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        e.stopPropagation();
        addInspectorConnection();
      }
    });

    // Edge modal events
    el.btnCloseEdge.addEventListener("click", closeEdgeModal);
    el.btnCancelEdge.addEventListener("click", closeEdgeModal);
    el.edgeForm.addEventListener("submit", submitEdgeForm);
    el.edgeModal.addEventListener("click", (e) => {
      if (e.target === el.edgeModal) closeEdgeModal();
    });

    // Confirm modal events
    el.btnCloseConfirm.addEventListener("click", closeConfirmModal);
    el.btnCancelConfirm.addEventListener("click", closeConfirmModal);
    el.btnAcceptConfirm.addEventListener("click", acceptConfirmModal);
    el.confirmModal.addEventListener("click", (e) => {
      if (e.target === el.confirmModal) closeConfirmModal();
    });

    // Scan modal events
    el.btnCloseScan.addEventListener("click", closeScanModal);
    el.btnCancelScan.addEventListener("click", closeScanModal);
    el.scanForm.addEventListener("submit", runFolderScan);
    el.btnImportScan.addEventListener("click", importScannedWorkspace);
    el.scanModal.addEventListener("click", (e) => {
      if (e.target === el.scanModal) closeScanModal();
    });

    // Keyboard Shortcuts & Escape Priority Chain
    window.addEventListener("keydown", (e) => {
      if (state.workspaceMenuOpen) {
        if (e.key === "Escape") {
          e.preventDefault();
          closeWorkspaceDropdown(true);
          return;
        }
        if (e.key === "ArrowDown" || e.key === "ArrowUp") {
          e.preventDefault();
          setWorkspaceMenuFocus(state.workspaceMenuFocusIndex + (e.key === "ArrowDown" ? 1 : -1));
          return;
        }
        if (e.key === "Enter") {
          e.preventDefault();
          const chosen = state.workspaces[state.workspaceMenuFocusIndex];
          closeWorkspaceDropdown(true);
          if (chosen && chosen.id !== state.activeWorkspaceId) {
            selectWorkspace(chosen.id);
          }
          return;
        }
        return;
      }

      if (e.key === "Escape") {
        if (!el.confirmModal.classList.contains("hidden")) {
          closeConfirmModal();
        } else if (!el.edgeModal.classList.contains("hidden")) {
          closeEdgeModal();
        } else if (!el.scanModal.classList.contains("hidden")) {
          closeScanModal();
        } else if (!el.newWorkspacePopover.classList.contains("hidden")) {
          closeNewWorkspacePopover();
        } else if (state.renamingWorkspace) {
          cancelWorkspaceRename();
        } else if (!el.shortcutsPopover.classList.contains("hidden")) {
          closeShortcutsPopover();
        } else if (state.inlinePortNodeId) {
          closeInlinePort(state.inlinePortNodeId);
        } else if (state.connectMode) {
          setConnectMode(false);
        } else if (state.inspectorOpen) {
          closeInspector();
        }
        return;
      }

      // Safely ignore shortcuts while typing in inputs/textareas/selects or with modifiers
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      if (isFormElementFocused(e.target)) return;
      if (isBlockingModalOpen()) return;

      const key = e.key.toLowerCase();
      if (key === "n") {
        e.preventDefault();
        openInspector(null);
      } else if (key === "s") {
        e.preventDefault();
        openScanModal();
      } else if (key === "c") {
        e.preventDefault();
        if (!el.btnConnectMode.disabled) {
          setConnectMode(!state.connectMode);
        }
      } else if (key === "f") {
        e.preventDefault();
        fitCanvasToNodes();
      } else if (key === "l") {
        e.preventDefault();
        toggleLogDrawer();
      } else if (key === "b") {
        e.preventDefault();
        bootWorkspace();
      } else if (e.key === "?") {
        e.preventDefault();
        toggleShortcutsPopover();
      }
    });

    // Log drawer header, tabs, search, errors filter, copy, clear
    el.btnToggleDrawer.addEventListener("click", (e) => {
      e.stopPropagation();
      toggleLogDrawer();
    });

    el.drawerHeader.addEventListener("click", (e) => {
      if (
        e.target.closest(".log-tab") ||
        e.target.closest(".drawer-header-right") ||
        e.target.closest("#btn-toggle-drawer")
      ) {
        return;
      }
      toggleLogDrawer();
    });

    el.logTabs.addEventListener("click", (e) => {
      const tab = e.target.closest(".log-tab");
      if (!tab) return;
      e.stopPropagation();
      setLogDrawerCollapsed(false);
      setLogFilter(tab.dataset.filter);
    });

    el.logSearchInput.addEventListener("input", () => {
      state.logSearch = el.logSearchInput.value.trim();
      el.btnClearLogSearch.classList.toggle("hidden", !el.logSearchInput.value);
      if (state.logSearch && el.logDrawer.classList.contains("collapsed")) {
        setLogDrawerCollapsed(false);
      }
      renderLogLines();
    });

    el.btnClearLogSearch.addEventListener("click", () => {
      el.logSearchInput.value = "";
      state.logSearch = "";
      el.btnClearLogSearch.classList.add("hidden");
      renderLogLines();
      el.logSearchInput.focus();
    });

    el.btnLogErrors.addEventListener("click", toggleLogErrorsOnly);
    el.btnCopyLogs.addEventListener("click", copyVisibleLogs);
    el.btnClearLogs.addEventListener("click", clearLogs);

    // Resize bottom log drawer
    let resizingDrawer = false;
    el.logResizeHandle.addEventListener("pointerdown", (e) => {
      resizingDrawer = true;
      setLogDrawerCollapsed(false);
      el.logDrawer.classList.add("resizing");
      el.logResizeHandle.setPointerCapture(e.pointerId);
    });

    el.logResizeHandle.addEventListener("pointermove", (e) => {
      if (!resizingDrawer) return;
      const maxH = Math.max(180, window.innerHeight - 180);
      const nextH = Math.min(maxH, Math.max(110, window.innerHeight - e.clientY));
      el.logDrawer.style.height = `${nextH}px`;
    });

    const endResize = (e) => {
      if (!resizingDrawer) return;
      resizingDrawer = false;
      el.logDrawer.classList.remove("resizing");
      try {
        el.logResizeHandle.releasePointerCapture(e.pointerId);
      } catch {
        // Ignore
      }
    };
    el.logResizeHandle.addEventListener("pointerup", endResize);
    el.logResizeHandle.addEventListener("pointercancel", endResize);

    // Smooth mouse-wheel zooming anchored to cursor
    el.canvasViewport.addEventListener(
      "wheel",
      (e) => {
        if (
          e.target.closest(".port-inline-editor") ||
          e.target.closest(".canvas-toolbar") ||
          e.target.closest(".shortcuts-popover") ||
          e.target.closest(".empty-card")
        ) {
          return;
        }
        e.preventDefault();
        const rect = el.canvasViewport.getBoundingClientRect();
        const anchorX = e.clientX - rect.left;
        const anchorY = e.clientY - rect.top;
        const delta = Math.max(-180, Math.min(180, e.deltaY));
        const factor = Math.exp(-delta * 0.0014);
        zoomCanvasAt(state.zoom * factor, anchorX, anchorY);
      },
      { passive: false }
    );

    // Canvas background panning
    el.canvasViewport.addEventListener("pointerdown", (e) => {
      if (e.button !== 0) return;
      if (
        e.target.closest(".node-card") ||
        e.target.closest(".empty-card") ||
        e.target.closest(".wire-label-group") ||
        e.target.closest(".connect-banner") ||
        e.target.closest(".canvas-toolbar") ||
        e.target.closest(".shortcuts-popover")
      ) {
        return;
      }
      if (state.inlinePortNodeId) {
        closeInlinePort(state.inlinePortNodeId);
      }
      state.isPanning = true;
      state.panStart = { x: e.clientX - state.panX, y: e.clientY - state.panY };
      el.canvasViewport.classList.add("panning");
      el.canvasViewport.setPointerCapture(e.pointerId);
    });

    el.canvasViewport.addEventListener("pointermove", (e) => {
      if (!state.isPanning || !state.panStart) return;
      state.panX = Math.round(e.clientX - state.panStart.x);
      state.panY = Math.round(e.clientY - state.panStart.y);
      applyStageTransform();
    });

    const endPan = (e) => {
      if (!state.isPanning) return;
      state.isPanning = false;
      state.panStart = null;
      el.canvasViewport.classList.remove("panning");
      try {
        el.canvasViewport.releasePointerCapture(e.pointerId);
      } catch {
        // Ignore
      }
    };
    el.canvasViewport.addEventListener("pointerup", endPan);
    el.canvasViewport.addEventListener("pointercancel", endPan);

    window.addEventListener("resize", () => {
      renderWires();
    });

    window.addEventListener("beforeunload", () => {
      if (state.pollTimer) window.clearInterval(state.pollTimer);
      closeAllEventSources();
    });
  }

  /* -------------------- HTML Escaping -------------------- */

  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function escapeAttr(str) {
    return escapeHtml(str);
  }

  /* -------------------- Boot -------------------- */

  async function init() {
    bindGlobalEvents();
    await loadWorkspaces();
    state.pollTimer = window.setInterval(() => {
      pollAllStatuses();
    }, POLL_INTERVAL_MS);
  }

  init();
})();
