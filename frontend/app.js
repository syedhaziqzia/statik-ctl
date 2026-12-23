/* Statik — Vanilla JS Visual Workspace & Local Process Switchboard */

(() => {
  "use strict";

  const POLL_INTERVAL_MS = 2000;
  const SPARKLINE_MAX_POINTS = 24;
  const MAX_LOG_LINES_TOTAL = 800;
  const SVG_NS = "http://www.w3.org/2000/svg";

  const state = {
    workspaces: [],
    activeWorkspaceId: null,
    statuses: new Map(), // nodeId -> NodeStatusOut
    pendingState: new Map(), // nodeId -> "starting" | "stopping"
    telemetry: new Map(), // nodeId -> { cpu: number[], ram: number[] }
    logs: [], // { nodeId, nodeName, seq, timestamp, stream, line }
    logFilter: "all",
    eventSources: new Map(), // nodeId -> EventSource
    sseOpenCount: 0,
    pollTimer: null,
    panX: 0,
    panY: 0,
    zoom: 1,
    isPanning: false,
    panStart: null,
    dragging: null,
    lastScan: null,
    layoutSaveTimer: null,
  };

  // DOM References
  const el = {
    workspaceSelect: document.getElementById("workspace-select"),
    demoBadge: document.getElementById("workspace-demo-badge"),
    summaryDot: document.getElementById("summary-dot"),
    summaryText: document.getElementById("summary-text"),
    btnOpenScan: document.getElementById("btn-open-scan"),
    btnEmptyScan: document.getElementById("btn-empty-scan"),
    btnFitView: document.getElementById("btn-fit-view"),
    btnBoot: document.getElementById("btn-boot-workspace"),
    btnShutdown: document.getElementById("btn-shutdown-workspace"),
    canvasViewport: document.getElementById("canvas-viewport"),
    canvasStage: document.getElementById("canvas-stage"),
    wiresLayer: document.getElementById("wires-layer"),
    nodesLayer: document.getElementById("nodes-layer"),
    canvasEmpty: document.getElementById("canvas-empty"),
    rootPill: document.getElementById("workspace-root-pill"),
    layoutSavePill: document.getElementById("layout-save-pill"),
    logDrawer: document.getElementById("log-drawer"),
    logResizeHandle: document.getElementById("log-resize-handle"),
    btnToggleDrawer: document.getElementById("btn-toggle-drawer"),
    logTabs: document.getElementById("log-tabs"),
    logOutput: document.getElementById("log-output"),
    sseIndicator: document.getElementById("sse-indicator"),
    sseLabel: document.getElementById("sse-label"),
    chkAutoscroll: document.getElementById("chk-autoscroll"),
    btnClearLogs: document.getElementById("btn-clear-logs"),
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
    if (status.state === "starting") return "starting";
    if (status.running || status.state === "running") return "running";
    return "stopped";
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
    const w = 232;
    const h = 30;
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
    const ramArea = ramPts.length > 1
      ? `M ${ramPts[0][0]},${h} L ${ramPts.map((p) => `${p[0]},${p[1]}`).join(" L ")} L ${ramPts[ramPts.length - 1][0]},${h} Z`
      : "";
    const lastCpu = cpuPts.length ? cpuPts[cpuPts.length - 1] : null;

    return `
      <line x1="0" y1="${h - 1}" x2="${w}" y2="${h - 1}" stroke="#1f1f1f" stroke-width="1" />
      <line x1="0" y1="${Math.round(h / 2)}" x2="${w}" y2="${Math.round(h / 2)}" stroke="#181818" stroke-width="1" stroke-dasharray="2 3" />
      ${ramArea ? `<path d="${ramArea}" fill="rgba(161, 161, 170, 0.10)" />` : ""}
      ${ramPts.length > 1 ? `<polyline points="${toPolyline(ramPts)}" fill="none" stroke="#71717a" stroke-width="1.25" stroke-dasharray="3 2" stroke-linejoin="round" />` : ""}
      ${cpuPts.length > 1 ? `<polyline points="${toPolyline(cpuPts)}" fill="none" stroke="#f5f5f5" stroke-width="1.5" stroke-linejoin="round" stroke-linecap="round" />` : ""}
      ${lastCpu ? `<circle cx="${lastCpu[0]}" cy="${lastCpu[1]}" r="2.2" fill="#fafafa" />` : ""}
    `;
  }

  /* -------------------- Workspace Loading & Rendering -------------------- */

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
    el.workspaceSelect.innerHTML = "";
    for (const ws of state.workspaces) {
      const opt = document.createElement("option");
      opt.value = ws.id;
      opt.textContent = ws.name;
      el.workspaceSelect.appendChild(opt);
    }
    if (state.activeWorkspaceId) {
      el.workspaceSelect.value = state.activeWorkspaceId;
    }
  }

  function selectWorkspace(workspaceId) {
    state.activeWorkspaceId = workspaceId;
    if (workspaceId) {
      el.workspaceSelect.value = workspaceId;
    }

    closeAllEventSources();
    state.logs = [];
    state.logFilter = "all";

    const ws = activeWorkspace();
    el.demoBadge.classList.toggle("hidden", !(ws && ws.is_demo));
    el.rootPill.textContent = ws && ws.root_path ? ws.root_path : "";
    el.rootPill.classList.toggle("hidden", !(ws && ws.root_path));

    renderNodes();
    renderWires();
    renderLogTabs();
    renderLogLines();
    fitCanvasToNodes();

    if (ws) {
      pollAllStatuses();
      connectAllEventSources();
    } else {
      updateSummaryBar();
    }
  }

  function applyStageTransform() {
    el.canvasStage.style.transform = `translate(${state.panX}px, ${state.panY}px) scale(${state.zoom})`;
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

    const pad = 52;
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

  /* -------------------- Node Cards -------------------- */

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

      card.innerHTML = `
        <div class="node-header" data-drag-handle="true">
          <div class="node-title-wrap">
            <span class="status-dot" data-role="dot"></span>
            <span class="node-name" title="${escapeAttr(node.name)}">${escapeHtml(node.name)}</span>
          </div>
          <span class="node-kind">${escapeHtml(node.kind || "service")}</span>
        </div>

        <div class="node-body">
          <div class="node-badges" data-role="badges"></div>

          <div class="sparkline-box">
            <div class="sparkline-header">
              <span>CPU / RAM</span>
              <span class="sparkline-metrics" data-role="metrics">
                <span class="spark-stat"><span class="spark-swatch spark-swatch-cpu"></span><span class="spark-val" data-role="cpu">--%</span></span>
                <span class="spark-stat"><span class="spark-swatch spark-swatch-ram"></span><span class="spark-val" data-role="ram">-- MB</span></span>
              </span>
            </div>
            <svg class="sparkline-svg" viewBox="0 0 232 30" preserveAspectRatio="none" data-role="sparkline"></svg>
          </div>

          <div class="node-error-banner hidden" data-role="error"></div>
        </div>

        <div class="node-footer">
          <div class="node-controls">
            <button type="button" class="node-btn node-btn-start" data-action="start">Start</button>
            <button type="button" class="node-btn" data-action="stop">Stop</button>
            <button type="button" class="node-btn" data-action="restart">Restart</button>
          </div>
          <button type="button" class="node-btn node-btn-logs" data-action="logs" title="Filter logs for this service">Logs</button>
        </div>
      `;

      bindNodeCardEvents(card, node);
      el.nodesLayer.appendChild(card);
      updateNodeCardUI(node);
    }
  }

  function updateNodeCardUI(node) {
    const card = el.nodesLayer.querySelector(`.node-card[data-node-id="${CSS.escape(node.id)}"]`);
    if (!card) return;

    const status = state.statuses.get(node.id);
    const vState = getVisualState(node.id);
    const running = Boolean(status && status.running);
    const busy = state.pendingState.has(node.id);

    card.classList.remove("state-running", "state-starting", "state-error", "state-stopped");
    card.classList.add(`state-${vState}`);

    const dot = card.querySelector('[data-role="dot"]');
    dot.className = `status-dot ${vState}`;

    // Badges: Port + PID + Uptime
    const badgesEl = card.querySelector('[data-role="badges"]');
    const badges = [];

    if (node.port != null) {
      const conflict = Boolean(status && status.port_conflict);
      if (running && !conflict) {
        badges.push(
          `<a class="metric-badge port-link" href="http://127.0.0.1:${node.port}" target="_blank" rel="noopener noreferrer" title="Open http://127.0.0.1:${node.port}">:${node.port}</a>`
        );
      } else {
        badges.push(
          `<span class="metric-badge ${conflict ? "conflict" : ""}" title="${conflict ? "Port conflict detected" : "Configured port"}">:${node.port}${conflict ? " CONFLICT" : ""}</span>`
        );
      }
    } else {
      badges.push(`<span class="metric-badge">WORKER</span>`);
    }

    if (running && status && status.pid) {
      badges.push(`<span class="metric-badge pid-active">PID ${status.pid}</span>`);
    } else {
      badges.push(`<span class="metric-badge">PID —</span>`);
    }

    if (running && status && status.uptime_seconds != null) {
      badges.push(`<span class="metric-badge">${formatUptime(status.uptime_seconds)}</span>`);
    }

    badgesEl.innerHTML = badges.join("");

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

    // Buttons
    const btnStart = card.querySelector('[data-action="start"]');
    const btnStop = card.querySelector('[data-action="stop"]');
    const btnRestart = card.querySelector('[data-action="restart"]');

    btnStart.disabled = running || busy;
    btnStop.disabled = !running || busy;
    btnRestart.disabled = busy;
  }

  function bindNodeCardEvents(card, node) {
    const header = card.querySelector('[data-drag-handle="true"]');

    header.addEventListener("pointerdown", (e) => {
      if (e.button !== 0) return;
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

    // Control buttons
    card.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-action]");
      if (!btn) return;
      const action = btn.dataset.action;
      if (action === "start") startNode(node.id);
      else if (action === "stop") stopNode(node.id);
      else if (action === "restart") restartNode(node.id);
      else if (action === "logs") focusNodeLogs(node.id);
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
    if (s1 === "running" && s2 === "running") return "running";
    if (s1 === "running" || s2 === "running") return "running";
    return "stopped";
  }

  function getNodeRect(node) {
    const card = el.nodesLayer.querySelector(`.node-card[data-node-id="${CSS.escape(node.id)}"]`);
    const width = card ? card.offsetWidth : 278;
    const height = card ? card.offsetHeight : 186;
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
        // Horizontal Bezier connection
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
        // Vertical Bezier connection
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

      if (edge.label) {
        // Exact cubic Bezier midpoint at t = 0.5
        const mx = 0.125 * x1 + 0.375 * cx1 + 0.375 * cx2 + 0.125 * x2;
        const my = 0.125 * y1 + 0.375 * cy1 + 0.375 * cy2 + 0.125 * y2;
        const pillW = Math.max(46, edge.label.length * 6.8 + 16);
        const pillH = 20;

        const rect = document.createElementNS(SVG_NS, "rect");
        rect.setAttribute("class", "wire-label-bg");
        rect.setAttribute("x", String(mx - pillW / 2));
        rect.setAttribute("y", String(my - pillH / 2));
        rect.setAttribute("width", String(pillW));
        rect.setAttribute("height", String(pillH));
        rect.setAttribute("rx", "10");
        g.appendChild(rect);

        const text = document.createElementNS(SVG_NS, "text");
        text.setAttribute("class", "wire-label-text");
        text.setAttribute("x", String(mx));
        text.setAttribute("y", String(my));
        text.textContent = edge.label;
        g.appendChild(text);
      }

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
  }

  async function bootWorkspace() {
    const ws = activeWorkspace();
    if (!ws) return;
    el.btnBoot.disabled = true;
    for (const node of ws.nodes) {
      if (node.auto_start) state.pendingState.set(node.id, "starting");
    }
    for (const node of ws.nodes) updateNodeCardUI(node);
    renderWires();

    try {
      const res = await apiFetch(`/api/workspaces/${encodeURIComponent(ws.id)}/boot`, {
        method: "POST",
      });
      if (res.failed > 0) {
        const failedNames = res.results.filter((r) => !r.ok).map((r) => `${r.name}: ${r.error}`).join("; ");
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
    if (!ws) return;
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

  /* -------------------- SSE Log Drawer -------------------- */

  function closeAllEventSources() {
    for (const es of state.eventSources.values()) {
      try {
        es.close();
      } catch {
        // Ignore close errors
      }
    }
    state.eventSources.clear();
    state.sseOpenCount = 0;
    updateSseBadge();
  }

  function connectAllEventSources() {
    const ws = activeWorkspace();
    if (!ws) return;

    for (const node of ws.nodes) {
      const url = `/api/nodes/${encodeURIComponent(node.id)}/logs?tail=80&follow=true`;
      const es = new EventSource(url);
      let isOpen = false;

      es.onopen = () => {
        if (!isOpen) {
          isOpen = true;
          state.sseOpenCount += 1;
          updateSseBadge();
        }
      };

      es.addEventListener("log", (ev) => {
        try {
          const entry = JSON.parse(ev.data);
          appendLogEntry(node, entry);
        } catch {
          // Ignore malformed frame
        }
      });

      es.onerror = () => {
        if (isOpen) {
          isOpen = false;
          state.sseOpenCount = Math.max(0, state.sseOpenCount - 1);
          updateSseBadge();
        }
      };

      state.eventSources.set(node.id, es);
    }
  }

  function updateSseBadge() {
    const live = state.sseOpenCount > 0;
    el.sseIndicator.classList.toggle("live", live);
    el.sseLabel.textContent = live ? `SSE · ${state.sseOpenCount}` : "SSE";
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

    if (state.logFilter === "all" || state.logFilter === record.nodeId) {
      const emptyEl = el.logOutput.querySelector(".log-empty");
      if (emptyEl) emptyEl.remove();
      el.logOutput.appendChild(createLogLineElement(record));
      if (el.chkAutoscroll.checked) {
        el.logOutput.scrollTop = el.logOutput.scrollHeight;
      }
    }

    updateLogTabCounts();
  }

  function createLogLineElement(record) {
    const row = document.createElement("div");
    row.className = `log-line stream-${record.stream}`;
    row.innerHTML = `
      <span class="log-ts">${escapeHtml(formatTime(record.timestamp))}</span>
      <span class="log-node" title="${escapeAttr(record.nodeName)}">${escapeHtml(record.nodeName)}</span>
      <span class="log-stream">${escapeHtml(record.stream)}</span>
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
    const filtered = state.logFilter === "all"
      ? state.logs
      : state.logs.filter((l) => l.nodeId === state.logFilter);

    if (!filtered.length) {
      el.logOutput.innerHTML = `<div class="log-empty">No logs captured yet for this filter.</div>`;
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
    el.logDrawer.classList.remove("collapsed");
    el.btnToggleDrawer.setAttribute("aria-expanded", "true");
    setLogFilter(nodeId);
  }

  function setLogFilter(filterId) {
    state.logFilter = filterId;
    for (const tab of el.logTabs.querySelectorAll(".log-tab")) {
      tab.classList.toggle("active", tab.dataset.filter === filterId);
    }
    renderLogLines();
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

    const stacks = result.detected && result.detected.stacks.length
      ? result.detected.stacks
      : ["custom"];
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

  /* -------------------- Canvas Pan & Drawer Resize -------------------- */

  function bindGlobalEvents() {
    el.workspaceSelect.addEventListener("change", () => {
      selectWorkspace(el.workspaceSelect.value);
    });

    el.btnBoot.addEventListener("click", bootWorkspace);
    el.btnShutdown.addEventListener("click", shutdownWorkspace);
    el.btnFitView.addEventListener("click", fitCanvasToNodes);

    el.btnOpenScan.addEventListener("click", openScanModal);
    el.btnEmptyScan.addEventListener("click", openScanModal);
    el.btnCloseScan.addEventListener("click", closeScanModal);
    el.btnCancelScan.addEventListener("click", closeScanModal);
    el.scanForm.addEventListener("submit", runFolderScan);
    el.btnImportScan.addEventListener("click", importScannedWorkspace);

    el.scanModal.addEventListener("click", (e) => {
      if (e.target === el.scanModal) closeScanModal();
    });

    window.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && !el.scanModal.classList.contains("hidden")) {
        closeScanModal();
      }
    });

    // Log drawer tabs & controls
    el.logTabs.addEventListener("click", (e) => {
      const tab = e.target.closest(".log-tab");
      if (!tab) return;
      setLogFilter(tab.dataset.filter);
    });

    el.btnClearLogs.addEventListener("click", clearLogs);

    el.btnToggleDrawer.addEventListener("click", () => {
      const collapsed = el.logDrawer.classList.toggle("collapsed");
      el.btnToggleDrawer.setAttribute("aria-expanded", String(!collapsed));
    });

    // Resize bottom log drawer
    let resizingDrawer = false;
    el.logResizeHandle.addEventListener("pointerdown", (e) => {
      resizingDrawer = true;
      el.logDrawer.classList.remove("collapsed");
      el.logDrawer.classList.add("resizing");
      el.logResizeHandle.setPointerCapture(e.pointerId);
    });

    el.logResizeHandle.addEventListener("pointermove", (e) => {
      if (!resizingDrawer) return;
      const maxH = Math.max(180, window.innerHeight - 200);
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

    // Canvas background panning
    el.canvasViewport.addEventListener("pointerdown", (e) => {
      if (e.button !== 0) return;
      if (e.target.closest(".node-card") || e.target.closest(".empty-card")) return;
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
