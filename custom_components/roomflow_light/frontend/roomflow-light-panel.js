/* RoomFlow Light editor panel: entry module that loads the helper modules and defines the element. */

const query = new URL(import.meta.url).search;

// The helper modules load in the background so that the element is defined as soon as this module
// has run; Home Assistant may create the panel before a top-level await would have finished.
let h, s;
let NODE_W, NODE_H, autoLayout, boundingBox, clampScale, clipToRect, fitView;
let MAX_DAYTIMES, activeDaytimes, lightSource, sourceDaytimes, captureSetting, completeRoom, completeSun, completePhases,
  defaultStage, kelvinToRgb, sunSettingAt, copyDaytime, defaultDaytime, defaultLightSetting, effectiveEntities, floorList,
  floorOfArea, initialFloor, parseImport, roomWarnings, suggestRooms, timelineSegments, uniqueId, validateConfig;
let translator, describeLog;
let styles;

const modulesReady = Promise.all(
  ["dom.js", "layout.js", "model.js", "i18n.js", "styles.js"].map((name) => import(`./${name}${query}`)),
).then(([dom, layout, model, i18n, stylesModule]) => {
  ({ h, s } = dom);
  ({ NODE_W, NODE_H, autoLayout, boundingBox, clampScale, clipToRect, fitView } = layout);
  ({
    MAX_DAYTIMES, activeDaytimes, lightSource, sourceDaytimes, captureSetting, completeRoom, completeSun, completePhases,
    defaultStage, kelvinToRgb, sunSettingAt, copyDaytime, defaultDaytime, defaultLightSetting, effectiveEntities, floorList,
    floorOfArea, initialFloor, parseImport, roomWarnings, suggestRooms, timelineSegments, uniqueId, validateConfig,
  } = model);
  ({ translator, describeLog } = i18n);
  styles = stylesModule;
});

const STATES = ["idle", "warmup", "active", "hold"];
const STATE_KEYS = { idle: "legendIdle", warmup: "legendWarmup", active: "legendActive", hold: "legendHold" };
const DRAG_THRESHOLD = 4;
const POLL_MS = 2000;
const FLOOR_STORAGE_KEY = "roomflow_light.floor";

// Unsaved edits survive a navigation inside Home Assistant (the element is destroyed then).
let pendingDraft = null;

const edgeKey = (e) => `${e.from}|${e.to}`;
const clone = (value) => JSON.parse(JSON.stringify(value));
const truncate = (text, max) => (text.length > max ? `${text.slice(0, max - 1)}…` : text);

function readStoredFloor() {
  try {
    return localStorage.getItem(FLOOR_STORAGE_KEY) || "";
  } catch (_err) {
    return "";
  }
}

const ADVANCED_STORAGE_KEY = "roomflow_light.advanced";

function readAdvanced() {
  try {
    return localStorage.getItem(ADVANCED_STORAGE_KEY) === "1";
  } catch (_err) {
    return false;
  }
}

function storeAdvanced(value) {
  try {
    localStorage.setItem(ADVANCED_STORAGE_KEY, value ? "1" : "0");
  } catch (_err) {
    // The choice then simply is not remembered.
  }
}

function formatMinute(minute) {
  return `${String(Math.floor(minute / 60)).padStart(2, "0")}:${String(minute % 60).padStart(2, "0")}`;
}

function storeFloor(id) {
  try {
    localStorage.setItem(FLOOR_STORAGE_KEY, id);
  } catch (_err) {
    // Storage may be unavailable (private mode); the floor then simply is not remembered.
  }
}

class RoomFlowLightPanel extends HTMLElement {
  constructor() {
    super();
    this._root = this.attachShadow({ mode: "open" });
    this._hass = null;
    this._narrow = false;
    this._cfg = null;
    this._baseline = "";
    this._disc = null;
    this._status = { rooms: {} };
    this._sun = [360, 1080];
    this._floors = [];
    this._floor = "";
    this._sel = null;
    this._views = {};
    this._dtSel = {};
    this._stageSel = { sun: null, phases: null };
    this._stageEls = {};
    this._advanced = readAdvanced();
    this._previewMinute = null;
    this._previewTimer = null;
    this._open = {
      gLights: true, gTriggers: true, gBright: false, gProtect: false, relations: true, log: false,
      preview: false, phases: true, sun: false, general: true,
    };
    this._ptrs = new Map();
    this._drag = null;
    this._pinch = null;
    this._ready = false;
    this._loading = false;
    this._timer = null;
    this._toastTimer = null;
    this._copyOpen = false;
    this._beforeUnload = (e) => {
      if (this._dirty()) {
        e.preventDefault();
        e.returnValue = "";
      }
    };
  }

  // ----- Home Assistant element interface -----

  set hass(value) {
    this._hass = value;
    if (translator) this._t = translator(value.language);
    if (this._menu) this._menu.hass = value;
    if (this.isConnected && !this._ready && !this._loading) this._load();
  }

  get hass() {
    return this._hass;
  }

  set narrow(value) {
    this._narrow = !!value;
    this.toggleAttribute("narrow", this._narrow);
    if (this._menu) this._menu.narrow = this._narrow;
  }

  set panel(_value) {}

  set route(_value) {}

  connectedCallback() {
    window.addEventListener("beforeunload", this._beforeUnload);
    this._timer = setInterval(() => this._poll(), POLL_MS);
    if (this._hass && !this._ready && !this._loading) this._load();
  }

  disconnectedCallback() {
    window.removeEventListener("beforeunload", this._beforeUnload);
    clearInterval(this._timer);
    clearTimeout(this._toastTimer);
    this._resizeObserver?.disconnect();
    if (this._ready && this._dirty()) pendingDraft = { cfg: clone(this._cfg), baseline: this._baseline };
    this._ready = false;
    this._root.replaceChildren();
  }

  // ----- data -----

  _dirty() {
    return !!this._cfg && JSON.stringify(this._cfg) !== this._baseline;
  }

  _complete(config) {
    const cfg = clone(config);
    cfg.settings = { enabled: true, blocker_entity: "", transition: 1, ...(cfg.settings || {}) };
    cfg.edges = Array.isArray(cfg.edges) ? cfg.edges : [];
    cfg.sun = completeSun(cfg.sun);
    cfg.phases = completePhases(cfg.phases);
    cfg.rooms = Object.fromEntries(Object.entries(cfg.rooms || {}).map(([id, r]) => [id, completeRoom(r)]));
    return cfg;
  }

  async _load() {
    this._loading = true;
    try {
      await modulesReady;
      this._t = translator(this._hass.language);
      const data = await this._hass.callWS({ type: "roomflow_light/get_state" });
      this._cfg = this._complete(data.config);
      this._baseline = JSON.stringify(this._cfg);
      let restored = false;
      if (pendingDraft && pendingDraft.baseline === this._baseline) {
        this._cfg = pendingDraft.cfg;
        restored = true;
      }
      pendingDraft = null;
      this._disc = data.discovery;
      this._status = data.status || { rooms: {} };
      this._sun = data.sun || this._sun;
      this._floors = floorList(this._disc, this._t("unknownFloor"));
      this._floor = initialFloor(this._disc, this._cfg, this._floors, readStoredFloor());
      this._sel = null;
      this._build();
      this._ready = true;
      if (restored) this._toast(this._t("draftRestored"));
    } catch (err) {
      const label = this._t ? this._t("loadFailed") : "Loading failed";
      const box = document.createElement("div");
      box.style.padding = "24px";
      box.textContent = `${label}: ${err.message || err.code || err}`;
      this._root.replaceChildren(box);
    } finally {
      this._loading = false;
    }
  }

  async _poll() {
    if (!this._ready || document.hidden || this._drag || this._pinch) return;
    try {
      this._status = await this._hass.callWS({ type: "roomflow_light/status" });
      this._renderGraph();
      this._syncPills();
      if (!this._sel) this._refreshOverview();
      if (this._sel?.kind === "room" && this._open.log) this._refreshLog();
    } catch (_err) {
      // A missed poll is harmless; the next one retries.
    }
  }

  /** Validate first; problems are shown in a dialog before anything is stored. */
  _save() {
    const items = validateConfig(this._cfg, this._disc, this._hass.states);
    if (items.length) this._showCheck(items);
    else this._store();
  }

  _closeCheck() {
    this._checkEl?.remove();
    this._checkEl = null;
  }

  _showCheck(items) {
    const t = this._t;
    this._closeCheck();
    const errors = items.filter((i) => i.level === "error");
    const warnings = items.filter((i) => i.level === "warning");
    const text = (item) => {
      const params = { ...item.params };
      for (const key of ["from", "to"]) if (params[key]) params[key] = this._areaName(params[key]);
      return t(item.key, params);
    };
    const list = (entries) => h("ul", { class: "issues" }, entries.map((item) => h("li", {},
      h("span", {}, item.room ? h("b", {}, `${this._areaName(item.room)}: `) : null, text(item)),
      item.room
        ? h("button", { onclick: () => { this._closeCheck(); this._openRoom(item.room, item.section); } }, t("checkGoto"))
        : null)));
    this._checkEl = h("div", { class: "overlay", onclick: (e) => { if (e.target === e.currentTarget) this._closeCheck(); } },
      h("div", { class: "dialog", role: "dialog", "aria-modal": "true", "aria-label": t("checkTitle") },
        h("h2", {}, t("checkTitle")),
        errors.length ? h("div", {}, h("p", { class: "hint" }, t("checkErrors")), list(errors)) : null,
        warnings.length ? h("div", {}, h("p", { class: "hint" }, t("checkWarnings")), list(warnings)) : null,
        h("div", { class: "actions" },
          h("button", { onclick: () => this._closeCheck() }, t("checkBack")),
          errors.length ? null : h("button", { class: "primary", onclick: () => { this._closeCheck(); this._store(); } }, t("checkSaveAnyway")))));
    this._root.querySelector(".app").append(this._checkEl);
  }

  async _store() {
    try {
      const result = await this._hass.callWS({ type: "roomflow_light/save_config", config: this._cfg });
      this._cfg = this._complete(result.config);
      this._baseline = JSON.stringify(this._cfg);
      this._toast(this._t("saved"));
      this._afterChange(true);
    } catch (err) {
      this._toast(`${this._t("saveFailed")}: ${err.message || err.code || err}`, true);
    }
  }

  // ----- model accessors -----

  _name(entityId) {
    return this._hass.states[entityId]?.attributes?.friendly_name || this._disc.names?.[entityId] || entityId;
  }

  _areaName(id) {
    return this._disc.areas[id]?.name || id;
  }

  _peek(id) {
    return this._cfg.rooms[id] || completeRoom({});
  }

  _mut(id) {
    if (!this._cfg.rooms[id]) this._cfg.rooms[id] = completeRoom({});
    return this._cfg.rooms[id];
  }

  _floorRooms() {
    return Object.keys(this._disc.areas)
      .filter((id) => floorOfArea(this._disc, id) === this._floor)
      .sort((a, b) => this._areaName(a).localeCompare(this._areaName(b)));
  }

  _floorName(areaId) {
    const floorId = floorOfArea(this._disc, areaId);
    return this._floors.find((f) => f.id === floorId)?.name || "";
  }

  _selectedDaytime(roomId) {
    const room = this._peek(roomId);
    return room.daytimes.find((d) => d.id === this._dtSel[roomId]) || room.daytimes[0];
  }

  // ----- shell -----

  _build() {
    const t = this._t;
    this._menu = h("ha-menu-button");
    this._menu.hass = this._hass;
    this._menu.narrow = this._narrow;

    this._floorSelect = h("select", { onchange: (e) => this._setFloor(e.target.value), "aria-label": t("floor") });
    this._tidyBtn = h("button", { onclick: () => this._tidy(), title: t("tidyTitle") }, t("tidy"));
    this._saveBtn = h("button", { class: "primary", onclick: () => this._save() }, t("save"));

    this._svg = s("svg", { class: "graph" });
    this._world = s("g");
    this._temp = s("g");
    this._svg.append(
      s("defs", {},
        ...[["ah", "ah"], ["ahs", "ahs"], ["ahf", "ahf"], ["ahg", "ahg"]].map(([id, cls]) =>
          s("marker", { id, viewBox: "0 0 12 12", refX: 11, refY: 6, markerWidth: 12, markerHeight: 12, markerUnits: "userSpaceOnUse", orient: "auto" },
            s("path", { d: "M1 1 L11 6 L1 11 z", class: cls })))),
      this._world,
      this._temp,
    );
    this._svg.addEventListener("pointerdown", (e) => this._pointerDown(e));
    this._svg.addEventListener("pointermove", (e) => this._pointerMove(e));
    this._svg.addEventListener("pointerup", (e) => this._pointerUp(e));
    this._svg.addEventListener("pointercancel", (e) => this._pointerUp(e, true));
    this._svg.addEventListener("wheel", (e) => this._wheel(e), { passive: false });

    this._emptyNote = h("div", { class: "empty", hidden: true }, t("noRoomsOnFloor"));
    this._canvas = h("div", { class: "canvas" },
      this._svg,
      this._emptyNote,
      h("div", { class: "legend" },
        STATES.map((st) => h("span", {}, h("i", { style: `background:${{ idle: "var(--line)", warmup: "var(--warn)", active: "#fbc02d", hold: "#26a69a" }[st]}` }), t(STATE_KEYS[st])))),
      h("div", { class: "zoom" },
        h("button", { title: t("zoomIn"), "aria-label": t("zoomIn"), onclick: () => this._zoomBy(1.25) }, "+"),
        h("button", { title: t("zoomOut"), "aria-label": t("zoomOut"), onclick: () => this._zoomBy(0.8) }, "−"),
        h("button", { title: t("fit"), "aria-label": t("fit"), onclick: () => this._fit() }, "⤢")),
    );
    this._side = h("aside", { class: "side" });
    this._toastEl = h("div", { class: "toast", hidden: true });

    const app = h("div", { class: "app" },
      h("div", { class: "bar" },
        this._menu,
        h("h1", {}, t("title")),
        h("label", { class: "floor" }, h("span", {}, t("floor")), this._floorSelect),
        this._tidyBtn,
        this._saveBtn),
      h("div", { class: "main" }, this._canvas, this._side),
      this._toastEl);
    this._root.replaceChildren(h("style", {}, styles.STYLES), app);

    this._fillFloorSelect();
    this._renderSide();
    this._renderGraph();
    this._syncPills();
    this._fitted = false;
    this._resizeObserver?.disconnect();
    this._resizeObserver = new ResizeObserver(() => {
      if (!this._fitted && this._svg.clientWidth > 0 && this._svg.clientHeight > 100) {
        this._fitted = true;
        this._fit();
      }
    });
    this._resizeObserver.observe(this._svg);
  }

  _fillFloorSelect() {
    this._floorSelect.replaceChildren(
      ...this._floors.map((f) => h("option", { value: f.id, selected: f.id === this._floor }, f.name)));
    this._floorSelect.value = this._floor;
    this._floorSelect.parentElement.hidden = this._floors.length < 2;
  }

  _syncPills() {
    if (!this._saveBtn) return;
    const dirty = this._dirty();
    this._saveBtn.disabled = !dirty;
    this._saveBtn.classList.toggle("dot", dirty);
    this._saveBtn.title = dirty ? this._t("unsaved") : "";
    this._syncRoomPill();
  }

  _toast(message, error = false) {
    this._toastEl.textContent = message;
    this._toastEl.className = error ? "toast error" : "toast";
    this._toastEl.hidden = false;
    clearTimeout(this._toastTimer);
    this._toastTimer = setTimeout(() => (this._toastEl.hidden = true), error ? 6000 : 2800);
  }

  /** Called after every edit: refresh dirty state and the graph; `side` also rebuilds the sidebar. */
  _afterChange(side = false) {
    this._syncPills();
    this._renderGraph();
    if (side) this._renderSide();
  }

  // ----- floors, selection, view -----

  _setFloor(id) {
    this._floor = id;
    storeFloor(id);
    this._sel = null;
    this._renderSide();
    this._renderGraph();
    this._fit();
  }

  _select(sel, scroll = false) {
    this._sel = sel;
    this._copyOpen = false;
    this._renderSide();
    this._renderGraph();
    if (scroll && sel && window.matchMedia("(max-width: 800px)").matches) {
      this._side.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }

  get _view() {
    return (this._views[this._floor] ||= { x: 0, y: 0, scale: 1 });
  }

  _applyView() {
    const v = this._view;
    this._world.setAttribute("transform", `scale(${v.scale}) translate(${-v.x} ${-v.y})`);
    this._temp.setAttribute("transform", this._world.getAttribute("transform"));
  }

  _fit() {
    const rects = this._visibleRects();
    const width = this._svg.clientWidth;
    const height = this._svg.clientHeight;
    this._views[this._floor] = fitView(boundingBox(rects), width, height);
    this._applyView();
  }

  _visibleRects() {
    const pos = this._positions();
    return Object.values(pos).map((p) => ({ x: p.x, y: p.y, w: NODE_W, h: NODE_H + 40 }));
  }

  _local(e) {
    const rect = this._svg.getBoundingClientRect();
    return { x: e.clientX - rect.left, y: e.clientY - rect.top };
  }

  _world2(p) {
    const v = this._view;
    return { x: v.x + p.x / v.scale, y: v.y + p.y / v.scale };
  }

  _zoomAt(point, factor) {
    const v = this._view;
    const scale = clampScale(v.scale * factor);
    const wx = v.x + point.x / v.scale;
    const wy = v.y + point.y / v.scale;
    this._views[this._floor] = { x: wx - point.x / scale, y: wy - point.y / scale, scale };
    this._applyView();
  }

  _zoomBy(factor) {
    this._zoomAt({ x: this._svg.clientWidth / 2, y: this._svg.clientHeight / 2 }, factor);
  }

  _wheel(e) {
    e.preventDefault();
    this._zoomAt(this._local(e), Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0015)));
  }

  // ----- layout -----

  /** Positions of all rooms of the floor; rooms without stored coordinates are placed below the others. */
  _positions() {
    const ids = this._floorRooms();
    const pos = {};
    const missing = [];
    for (const id of ids) {
      const room = this._cfg.rooms[id];
      if (room && room.x !== null && room.y !== null && room.x !== undefined && room.y !== undefined) {
        pos[id] = { x: room.x, y: room.y };
      } else {
        missing.push(id);
      }
    }
    if (missing.length) {
      const placed = boundingBox(Object.values(pos).map((p) => ({ x: p.x, y: p.y, w: NODE_W, h: NODE_H })));
      const top = placed ? placed.y + placed.h + 60 : 0;
      const left = placed ? placed.x : 0;
      const auto = autoLayout(missing, this._cfg.edges);
      for (const id of missing) pos[id] = { x: left + auto[id].x, y: top + auto[id].y };
    }
    return pos;
  }

  _tidy() {
    const ids = this._floorRooms();
    if (!ids.length) return;
    const auto = autoLayout(ids, this._cfg.edges);
    for (const id of ids) {
      const room = this._mut(id);
      room.x = auto[id].x;
      room.y = auto[id].y;
    }
    this._afterChange();
    this._fit();
  }

  // ----- graph -----

  _coarse() {
    return window.matchMedia("(pointer: coarse)").matches;
  }

  _renderGraph() {
    if (!this._world) return;
    const t = this._t;
    const ids = this._floorRooms();
    const onFloor = new Set(ids);
    const pos = this._positions();
    const sel = this._sel;
    const nodes = [];
    const edges = [];
    const stubs = new Map();

    const center = (id) => ({ x: pos[id].x + NODE_W / 2, y: pos[id].y + NODE_H / 2 });
    const reverse = (e) => this._cfg.edges.some((o) => o.from === e.to && o.to === e.from);

    for (const e of this._cfg.edges) {
      const selected = sel?.kind === "edge" && sel.id === edgeKey(e);
      const dormant = !e.enabled || !this._cfg.rooms[e.from]?.enabled || !this._cfg.rooms[e.to]?.enabled;
      const cls = `edge${dormant ? " off" : ""}${e.follow ? " follow" : e.full_brightness ? " full" : ""}${selected ? " sel" : ""}`;
      const marker = selected ? "ahs" : e.follow ? "ahg" : e.full_brightness ? "ahf" : "ah";
      const fromHere = onFloor.has(e.from);
      const toHere = onFloor.has(e.to);
      if (fromHere && toHere) {
        let a = center(e.from);
        let b = center(e.to);
        const p1 = clipToRect(a, b);
        const p2 = clipToRect(b, a);
        let ox = 0;
        let oy = 0;
        if (reverse(e)) {
          const len = Math.hypot(b.x - a.x, b.y - a.y) || 1;
          ox = (-(b.y - a.y) / len) * 9;
          oy = ((b.x - a.x) / len) * 9;
        }
        const d = `M${p1.x + ox} ${p1.y + oy} L${p2.x + ox} ${p2.y + oy}`;
        edges.push(s("g", { class: cls, "data-kind": "edge", "data-id": edgeKey(e) },
          s("path", { class: "line", d, "marker-end": `url(#${marker})` }),
          s("path", { class: "hit", d })));
      } else if (fromHere || toHere) {
        const here = fromHere ? e.from : e.to;
        const other = fromHere ? e.to : e.from;
        const label = `${fromHere ? "→" : "←"} ${truncate(this._areaName(other), 16)}`;
        const chipW = Math.max(56, label.length * 6.6 + 14);
        const offset = stubs.get(here) || 0;
        stubs.set(here, offset + chipW + 8);
        const x = pos[here].x + 28 + offset;
        const y1 = pos[here].y + NODE_H;
        const y2 = y1 + 34;
        const d = fromHere ? `M${x} ${y1} L${x} ${y2}` : `M${x} ${y2} L${x} ${y1}`;
        edges.push(s("g", { class: cls, "data-kind": "edge", "data-id": edgeKey(e) },
          s("path", { class: "line", d, "marker-end": `url(#${marker})` }),
          s("path", { class: "hit", d }),
          s("g", { class: "chip", transform: `translate(${x - 14} ${y2 + 2})` },
            s("rect", { width: chipW, height: 20, rx: 10 }),
            s("text", { x: 9, y: 14 }, label),
            s("title", {}, `${this._areaName(other)} (${this._floorName(other)})`))));
      }
    }

    for (const id of ids) {
      const room = this._cfg.rooms[id];
      const enabled = !!room?.enabled;
      const status = enabled ? this._status.rooms?.[id] : null;
      const st = status?.state || "idle";
      const area = this._disc.areas[id];
      const view = this._peek(id);
      const lights = enabled ? effectiveEntities(view, area, "lights").length : area.lights.length;
      const sensors = enabled ? effectiveEntities(view, area, "motion").length : area.motion.length;
      const warnings = roomWarnings(id, this._cfg, this._disc, this._hass.states);
      const selected = sel?.kind === "room" && sel.id === id;
      const coarse = this._coarse();
      const g = s("g", {
        class: `node state-${st}${enabled ? "" : " off"}${selected ? " sel" : ""}`,
        "data-kind": "node",
        "data-id": id,
        transform: `translate(${pos[id].x} ${pos[id].y})`,
      },
      s("rect", { width: NODE_W, height: NODE_H, rx: 12 }),
      s("text", { class: "name", x: 12, y: 27 }, truncate(area.name, enabled ? 18 : 22)),
      s("text", { class: "sub", x: 12, y: 49 }, `💡 ${lights}   ·   👁 ${sensors}`),
      status?.motion ? s("circle", { class: "motion", cx: NODE_W - 16, cy: 16, r: 5 }) : null,
      status?.locked ? s("text", { class: "tag", x: NODE_W - 12, y: 49 }, "🔒") : null,
      view.paused && enabled ? s("text", { class: "tag", x: NODE_W - 12, y: 49 }, "⏸") : null,
      warnings.length && enabled
        ? s("g", { transform: `translate(${NODE_W - 16} ${NODE_H - 18})`, style: status?.locked || view.paused ? "display:none" : "" },
          s("circle", { class: "badge", r: 9 }), s("text", { class: "badge-text", y: 4 }, "!"))
        : null);
      nodes.push(g);
      nodes.push(s("g", { class: "port", "data-kind": "port", "data-id": id, transform: `translate(${pos[id].x + NODE_W} ${pos[id].y + NODE_H / 2})` },
        s("circle", { class: "hit", r: coarse ? 28 : 16 }),
        s("circle", { class: "dot", r: coarse ? 11 : 7 })));
    }

    this._world.replaceChildren(...edges, ...nodes);
    this._emptyNote.hidden = ids.length > 0;
    this._tidyBtn.disabled = ids.length === 0;
    this._applyView();
  }

  // ----- pointer handling (pan, node drag, connect, pinch) -----

  _pointerDown(e) {
    if (e.pointerType === "mouse" && e.button !== 0) return;
    this._ptrs.set(e.pointerId, this._local(e));
    this._svg.setPointerCapture(e.pointerId);
    if (this._ptrs.size === 2) {
      const [a, b] = [...this._ptrs.values()];
      this._drag = null;
      this._temp.replaceChildren();
      this._pinch = {
        dist: Math.hypot(a.x - b.x, a.y - b.y) || 1,
        mid: { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 },
        view: { ...this._view },
      };
      return;
    }
    const target = e.target.closest?.("[data-kind]");
    const kind = target?.dataset.kind;
    const id = target?.dataset.id;
    const p = this._local(e);
    this._drag = {
      kind: kind === "port" ? "connect" : kind === "node" ? "node" : kind === "edge" ? "edge" : "pan",
      id,
      start: p,
      moved: false,
      view: { ...this._view },
      origin: kind === "node" ? this._positions()[id] : null,
    };
  }

  _pointerMove(e) {
    if (!this._ptrs.has(e.pointerId)) return;
    const p = this._local(e);
    this._ptrs.set(e.pointerId, p);

    if (this._pinch) {
      if (this._ptrs.size < 2) return;
      const [a, b] = [...this._ptrs.values()];
      const dist = Math.hypot(a.x - b.x, a.y - b.y) || 1;
      const mid = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
      const start = this._pinch;
      const scale = clampScale(start.view.scale * (dist / start.dist));
      const wx = start.view.x + start.mid.x / start.view.scale;
      const wy = start.view.y + start.mid.y / start.view.scale;
      this._views[this._floor] = { x: wx - mid.x / scale, y: wy - mid.y / scale, scale };
      this._applyView();
      return;
    }

    const drag = this._drag;
    if (!drag) return;
    const dx = p.x - drag.start.x;
    const dy = p.y - drag.start.y;
    if (!drag.moved && Math.hypot(dx, dy) < DRAG_THRESHOLD) return;
    drag.moved = true;

    if (drag.kind === "pan") {
      this._views[this._floor] = { ...drag.view, x: drag.view.x - dx / drag.view.scale, y: drag.view.y - dy / drag.view.scale };
      this._applyView();
    } else if (drag.kind === "node") {
      const room = this._mut(drag.id);
      room.x = drag.origin.x + dx / drag.view.scale;
      room.y = drag.origin.y + dy / drag.view.scale;
      this._afterChange();
    } else if (drag.kind === "connect") {
      const from = this._positions()[drag.id];
      const to = this._world2(p);
      const target = this._nodeAt(e);
      this._temp.replaceChildren(
        s("path", { class: "ghost", d: `M${from.x + NODE_W} ${from.y + NODE_H / 2} L${to.x} ${to.y}` }));
      this._root.querySelectorAll(".node.sel").forEach((n) => n.classList.remove("sel"));
      if (target && target !== drag.id) this._root.querySelector(`.node[data-id="${CSS.escape(target)}"]`)?.classList.add("sel");
    }
  }

  _nodeAt(e) {
    const el = this._root.elementFromPoint(e.clientX, e.clientY);
    return el?.closest?.("[data-kind=node],[data-kind=port]")?.dataset.id || null;
  }

  _pointerUp(e, cancelled = false) {
    this._ptrs.delete(e.pointerId);
    if (this._pinch) {
      if (this._ptrs.size < 2) this._pinch = null;
      this._drag = null;
      return;
    }
    const drag = this._drag;
    this._drag = null;
    this._temp.replaceChildren();
    if (!drag || cancelled) {
      this._renderGraph();
      return;
    }

    if (drag.kind === "node") {
      if (drag.moved) {
        const room = this._mut(drag.id);
        room.x = Math.round(room.x / 10) * 10;
        room.y = Math.round(room.y / 10) * 10;
        this._afterChange();
      } else {
        this._select({ kind: "room", id: drag.id }, true);
      }
    } else if (drag.kind === "edge") {
      if (!drag.moved) this._select({ kind: "edge", id: drag.id }, true);
    } else if (drag.kind === "connect") {
      const target = drag.moved ? this._nodeAt(e) : null;
      if (target && target !== drag.id) this._connect(drag.id, target);
      else this._renderGraph();
    } else if (!drag.moved) {
      this._select(null);
    }
  }

  // ----- relations -----

  _newEdge(from, to) {
    return { from, to, enabled: true, timeout: 20, full_brightness: false, warmup_dim: null, sensors: [], follow: false, use_daytimes: false, daytimes: [] };
  }

  _connect(from, to) {
    this._mut(from);
    this._mut(to);
    if (!this._cfg.edges.some((e) => e.from === from && e.to === to)) this._cfg.edges.push(this._newEdge(from, to));
    this._syncPills();
    this._select({ kind: "edge", id: `${from}|${to}` }, true);
  }

  _edge(key) {
    return this._cfg.edges.find((e) => edgeKey(e) === key);
  }

  _removeEdge(key) {
    this._cfg.edges = this._cfg.edges.filter((e) => edgeKey(e) !== key);
  }

  // ----- sidebar building blocks -----

  /** Info button that shows or hides a short explanation; also available as tooltip. */
  _info(text) {
    const box = h("small", { class: "help", hidden: true }, text);
    const button = h("button", {
      type: "button", class: "info", title: text, "aria-label": this._t("help"),
      onclick: (e) => {
        e.preventDefault();
        e.stopPropagation();
        box.hidden = !box.hidden;
      },
    }, "ⓘ");
    return [button, box];
  }

  _check(label, checked, onChange, hint = "", disabled = false, help = "") {
    const [button, box] = help ? this._info(help) : [null, null];
    return h("label", { class: "check" },
      h("input", { type: "checkbox", checked, disabled, onchange: (e) => onChange(e.target.checked) }),
      h("span", {}, label, button, hint ? h("small", {}, hint) : null, box));
  }

  _field(label, control, hint = "", help = "") {
    const [button, box] = help ? this._info(help) : [null, null];
    return h("label", { class: "field" }, h("span", { class: "lbl" }, label, button), control, hint ? h("small", {}, hint) : null, box);
  }

  _number(value, onChange, { min, max, step, placeholder, disabled } = {}) {
    return h("input", {
      type: "number", min, max, step, placeholder, disabled,
      value: value === null || value === undefined ? "" : value,
      onchange: (e) => onChange(e.target.value === "" ? null : Number(e.target.value)),
    });
  }

  _dropdown(options, value, onChange) {
    return h("select", { onchange: (e) => onChange(e.target.value) },
      options.map(([val, label]) => h("option", { value: val, selected: val === value }, label)));
  }

  _section(key, title, ...body) {
    return h("details", { open: this._open[key], ontoggle: (e) => {
        this._open[key] = e.target.open;
        if (key === "log" && e.target.open) this._refreshLog();
      } },
      h("summary", {}, title), h("div", { class: "body" }, ...body));
  }

  // ----- sidebar -----

  _renderSide() {
    if (!this._side) return;
    const top = this._side.scrollTop;
    const sel = this._sel;
    let content;
    if (sel?.kind === "room") content = this._sideRoom(sel.id);
    else if (sel?.kind === "edge" && this._edge(sel.id)) content = this._sideEdge(this._edge(sel.id));
    else content = this._sideGlobal();
    this._side.replaceChildren(...content.filter(Boolean));
    this._side.scrollTop = top;
  }

  _head(title, extra) {
    return h("div", { class: "head" },
      h("button", { class: "icon", title: this._t("settings"), "aria-label": this._t("settings"), onclick: () => this._select(null) }, "←"),
      h("h2", {}, title), extra);
  }

  // ----- sidebar: global -----

  _sideGlobal() {
    const t = this._t;
    const cfg = this._cfg;
    const settings = cfg.settings;
    const blockerStates = Object.keys(this._hass.states)
      .filter((id) => /^(input_boolean|binary_sensor|switch)\./.test(id))
      .sort((a, b) => this._name(a).localeCompare(this._name(b)));

    const suggestions = suggestRooms(this._disc, cfg);
    const picked = new Set(suggestions);

    const fileInput = h("input", { type: "file", accept: "application/json,.json", hidden: true, onchange: (e) => this._import(e.target.files[0]) });

    return [
      h("div", { class: "head" }, h("h2", {}, t("globalTitle"))),
      h("p", { class: "hint" }, this._coarse() ? t("hintTouch") : t("hint")),
      this._overviewSection(),
      this._section("phases", t("phasesTitle"), this._stageBox("phases")),
      this._section("sun", t("sunTitle"), this._stageBox("sun")),
      suggestions.length
        ? h("div", { class: "warnings", style: "border-color:var(--accent);background:var(--card)" },
          h("b", {}, t("setupTitle")),
          h("p", { class: "hint" }, t("setupText")),
          ...suggestions.map((id) => this._check(`${this._areaName(id)}${this._floorName(id) ? ` (${this._floorName(id)})` : ""}`, true, (on) => (on ? picked.add(id) : picked.delete(id)))),
          h("div", { class: "actions" }, h("button", { class: "primary", onclick: () => this._applySetup([...picked]) }, t("setupApply"))))
        : !Object.values(cfg.rooms).some((r) => r.enabled)
          ? h("p", { class: "hint" }, t("setupNone"))
          : null,
      this._section("general", t("general"),
        this._check(t("globalEnabled"), settings.enabled, (v) => { settings.enabled = v; this._afterChange(); }),
        this._field(t("blocker"), this._dropdown(
          [["", t("noBlocker")], ...blockerStates.map((id) => [id, `${this._name(id)} (${id})`])],
          settings.blocker_entity, (v) => { settings.blocker_entity = v; this._afterChange(); })),
        this._field(t("transition"), this._number(settings.transition, (v) => { settings.transition = v ?? 1; this._afterChange(); }, { min: 0, max: 300, step: 0.5 })),
        h("h3", {}, t("backup")),
        h("div", { class: "actions" },
          h("button", { onclick: () => this._export() }, t("export")),
          h("button", { onclick: () => fileInput.click() }, t("import")),
          fileInput)),
    ];
  }

  // ----- sidebar: shared stages (sun simulation) and phases (global daytimes) -----

  _stageBox(kind) {
    this._stageEls[kind] = h("div", {});
    this._refreshStages(kind);
    return this._stageEls[kind];
  }

  /** Editor for the sun stages (`kind` "sun", gliding) or the global phases (`kind` "phases", stepwise). */
  _refreshStages(kind) {
    const t = this._t;
    const sunKind = kind === "sun";
    const list = () => (sunKind ? this._cfg.sun.stages : this._cfg.phases);
    const stages = list();
    if (!stages.some((st) => st.id === this._stageSel[kind])) this._stageSel[kind] = stages[0].id;
    const stage = stages.find((st) => st.id === this._stageSel[kind]);
    const mut = () => list().find((st) => st.id === stage.id);
    const changed = (structural = true) => {
      this._syncPills();
      if (structural) this._refreshStages(kind);
    };
    const light = stage.light;
    const setLight = (key, value, structural = false) => { mut().light[key] = value; changed(structural); };
    const rgbOf = (l) => (l.color_mode === "color" ? [1, 3, 5].map((i) => parseInt(l.color.slice(i, i + 2), 16)) : kelvinToRgb(l.kelvin));

    const stops = [];
    for (let minute = 0; minute <= 1440; minute += sunKind ? 30 : 10) {
      const point = sunSettingAt(stages, this._sun, minute % 1440, sunKind);
      const [r, g, b] = point.rgb;
      const level = point.on ? 0.12 + 0.88 * (point.brightness / 100) : 0;
      stops.push(`rgba(${r},${g},${b},${level.toFixed(2)}) ${(minute / 14.4).toFixed(1)}%`);
    }
    const now = new Date();
    const preview = h("div", { class: "sunbar", role: "img", "aria-label": t("sunPreview"), style: `background-color:#222;background-image:linear-gradient(90deg,${stops.join(",")})` },
      h("div", { class: "now", style: `left:${(now.getHours() * 60 + now.getMinutes()) / 14.4}%` }));
    const ticks = h("div", { class: "ticks" }, ...[0, 6, 12, 18, 24].map((hour) => h("span", { style: `left:${(hour / 24) * 100}%` }, `${hour}`)));

    const tabs = h("div", { class: "tabs" },
      ...stages.map((st) => h("button", {
        class: st.id === stage.id ? "sel" : "", onclick: () => { this._stageSel[kind] = st.id; this._refreshStages(kind); },
      }, st.name)),
      h("button", {
        class: "add", title: t(sunKind ? "addStage" : "addPhase"), "aria-label": t(sunKind ? "addStage" : "addPhase"), disabled: stages.length >= MAX_DAYTIMES,
        onclick: () => {
          const used = new Set(stages.map((st) => st.id));
          const fresh = defaultStage({ id: uniqueId(used, "st"), name: t(sunKind ? "newStage" : "newPhase") });
          stages.push(fresh);
          this._stageSel[kind] = fresh.id;
          changed();
        },
      }, "+"));

    const startControl = stage.mode === "time"
      ? this._field(t("daytimeStart"), h("input", { type: "time", value: stage.start, onchange: (e) => { if (e.target.value) { mut().start = e.target.value; changed(); } } }))
      : this._field(t("offset"), this._number(stage.offset, (v) => { mut().offset = Math.max(-360, Math.min(360, v ?? 0)); changed(); }, { min: -360, max: 360 }));
    const brightnessOut = h("output", {}, `${light.brightness} %`);
    const kelvinOut = h("output", {}, `${light.kelvin} K`);
    const swatch = h("span", { class: "swatch" });
    const paintSwatch = () => { const [r, g, b] = rgbOf(light); swatch.style.background = `rgb(${r},${g},${b})`; };
    paintSwatch();

    const colorModes = sunKind ? [["temp", t("colorTemp")], ["color", t("colorColor")]] : [["none", t("colorKeep")], ["temp", t("colorTemp")], ["color", t("colorColor")]];
    const lightFields = [];
    if (sunKind) {
      lightFields.push(this._check(t("stageOnoff"), light.on, (v) => setLight("on", v), "", false, t("helpStageOnoff")));
    } else {
      lightFields.push(this._check(t("phaseOn"), light.on, (v) => setLight("on", v, true)));
      lightFields.push(this._check(t("keepBrightness"), light.keep_brightness, (v) => setLight("keep_brightness", v, true), "", !light.on, t("helpKeepBrightness")));
    }
    if (sunKind || (light.on && !light.keep_brightness)) {
      lightFields.push(h("div", { class: "field" }, h("span", { class: "lbl" }, t("brightness")),
        h("div", { class: "sliderrow" },
          h("input", { type: "range", min: 1, max: 100, value: light.brightness,
            oninput: (e) => { mut().light.brightness = Number(e.target.value); brightnessOut.textContent = `${e.target.value} %`; this._syncPills(); },
            onchange: () => this._refreshStages(kind) }),
          brightnessOut)));
    }
    if (sunKind || light.on) {
      lightFields.push(this._field(t("colorMode"), this._dropdown(colorModes, light.color_mode, (v) => setLight("color_mode", v, true))));
      if (light.color_mode === "temp") {
        lightFields.push(h("div", { class: "field" }, h("span", { class: "lbl" }, t("kelvin")),
          h("div", { class: "sliderrow" },
            h("input", { type: "range", min: 1500, max: 6500, step: 50, value: light.kelvin,
              oninput: (e) => { mut().light.kelvin = Number(e.target.value); kelvinOut.textContent = `${e.target.value} K`; paintSwatch(); this._syncPills(); },
              onchange: () => this._refreshStages(kind) }),
            kelvinOut, swatch)));
      } else if (light.color_mode === "color") {
        lightFields.push(h("div", { class: "field" }, h("div", { class: "row" },
          h("input", { type: "color", value: light.color, onchange: (e) => setLight("color", e.target.value, true) }), swatch)));
      }
    }

    this._stageEls[kind].replaceChildren(
      h("p", { class: "hint" }, t(sunKind ? "sunHint" : "phasesHint")),
      h("small", {}, t("sunPreview")), preview, ticks, tabs,
      this._field(t("daytimeName"), h("input", { type: "text", maxLength: 40, value: stage.name, onchange: (e) => { mut().name = e.target.value.trim() || stage.name; changed(); } })),
      h("div", { class: "grid2" },
        this._field(t("startMode"), this._dropdown(
          [["time", t("modeTime")], ["sunrise", t("modeSunrise")], ["sunset", t("modeSunset")]], stage.mode,
          (v) => { mut().mode = v; changed(); })),
        startControl,
        this._field(t("daytimeWait"), this._number(Math.round((stage.wait / 60) * 10) / 10, (v) => { mut().wait = Math.max(1, (v ?? 1) * 60); changed(false); }, { min: 0.1, step: 0.5 }), "", t("helpWaitAfter")),
        this._field(t("daytimeWarmup"), this._number(stage.warmup_dim, (v) => { mut().warmup_dim = Math.max(0, Math.min(100, v ?? 0)); changed(false); }, { min: 0, max: 100 }), t("daytimeWarmupHint")),
        this._field(t("daytimeTransition"), this._number(stage.transition, (v) => { mut().transition = v; changed(false); }, { min: 0, max: 300, step: 0.5, placeholder: "—" }), t("daytimeTransitionHint"))),
      h("h3", {}, t(sunKind ? "stageLight" : "phaseLight")),
      ...lightFields,
      h("div", { class: "actions" },
        h("button", { class: "danger", disabled: stages.length <= 1, onclick: () => {
          const remaining = stages.filter((st) => st.id !== stage.id);
          if (sunKind) this._cfg.sun.stages = remaining; else this._cfg.phases = remaining;
          this._stageSel[kind] = remaining[0].id;
          changed();
        } }, t(sunKind ? "removeStage" : "removePhase"))));
  }

  _overviewSection() {
    this._overviewBox = h("div", { class: "overview" });
    this._refreshOverview();
    return h("div", {}, h("h3", {}, this._t("overview")), h("p", { class: "hint" }, this._t("overviewHint")), this._overviewBox);
  }

  /** Rebuild the live overview of all controlled rooms; cheap enough to run on every status poll. */
  _refreshOverview() {
    if (!this._overviewBox) return;
    const t = this._t;
    const levels = new Map(this._disc.floors.map((f) => [f.id, f.level ?? 0]));
    const ids = Object.keys(this._cfg.rooms)
      .filter((id) => this._cfg.rooms[id].enabled && this._disc.areas[id])
      .sort((a, b) =>
        (levels.get(floorOfArea(this._disc, a)) ?? -99) - (levels.get(floorOfArea(this._disc, b)) ?? -99)
        || this._areaName(a).localeCompare(this._areaName(b)));
    if (!ids.length) {
      this._overviewBox.replaceChildren(h("p", { class: "hint" }, t("overviewEmpty")));
      return;
    }
    this._overviewBox.replaceChildren(...ids.map((id) => {
      const st = this._status.rooms?.[id] || {};
      const flags = [
        st.lights_on ? ["💡", t("flagLights")] : null,
        st.motion ? ["🚶", t("flagMotion")] : null,
        st.held ? ["📺", t("flagHeld")] : null,
        st.locked ? ["🔒", t("flagLocked")] : null,
        st.override ? ["✋", t("flagOverride")] : null,
        st.paused ? ["⏸", t("flagPaused")] : null,
      ].filter(Boolean);
      const floor = this._floorName(id);
      return h("button", { class: "ov", onclick: () => this._openRoom(id) },
        h("div", { class: "ov-top" },
          h("b", {}, this._areaName(id)),
          floor ? h("small", {}, floor) : null,
          h("span", { class: `pill ${st.state || ""}` }, t(STATE_KEYS[st.state] || "legendIdle"))),
        h("div", { class: "ov-mid" },
          st.daytime ? h("small", {}, st.daytime) : null,
          st.lux !== null && st.lux !== undefined ? h("small", {}, `${Math.round(st.lux)} lx`) : null,
          ...flags.map(([icon, title]) => h("span", { title, "aria-label": title }, icon))),
        h("small", { class: "ov-last" }, st.last
          ? `${String(st.last.t).slice(11, 16)} · ${this._logText(st.last)}`
          : t("overviewNothing")));
    }));
  }

  /** Jump to a room, switching to its floor first. */
  _openRoom(id, section = "") {
    const floor = floorOfArea(this._disc, id);
    if (floor !== this._floor) {
      this._floor = floor;
      storeFloor(floor);
      this._fillFloorSelect();
    }
    if (section) {
      const group = { entities: "gLights", daytimes: "gLights", lamps: "gLights", lux: "gBright", comfort: "gBright",
        hold: "gTriggers", buttons: "gTriggers", relations: "relations" }[section] || section;
      this._open[group] = true;
      if (["hold", "buttons", "comfort"].includes(section) && !this._advanced) {
        this._advanced = true;
        storeAdvanced(true);
      }
    }
    this._select({ kind: "room", id }, true);
    this._fit();
  }

  _applySetup(ids) {
    for (const id of ids) this._mut(id).enabled = true;
    this._toast(this._t("setupDone"));
    this._afterChange(true);
    this._fit();
  }

  _export() {
    const blob = new Blob([JSON.stringify(this._cfg, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = h("a", { href: url, download: "roomflow-light-config.json" });
    this._root.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  async _import(file) {
    if (!file) return;
    try {
      const parsed = parseImport(await file.text());
      this._cfg = this._complete(parsed);
      this._floor = initialFloor(this._disc, this._cfg, this._floors, this._floor);
      this._fillFloorSelect();
      this._sel = null;
      this._toast(this._t("importDone"));
      this._afterChange(true);
      this._fit();
    } catch (_err) {
      this._toast(this._t("importFailed"), true);
    }
  }

  // ----- sidebar: edge -----

  _sideEdge(edge) {
    const t = this._t;
    const key = edgeKey(edge);
    const change = (fn) => { fn(); this._afterChange(); };
    const opposite = this._cfg.edges.find((e) => e.from === edge.to && e.to === edge.from);
    const motion = effectiveEntities(this._peek(edge.from), this._disc.areas[edge.from] || { motion: [] }, "motion");

    return [
      this._head(`${this._areaName(edge.from)} → ${this._areaName(edge.to)}`),
      h("p", { class: "hint" }, t("edge")),
      !this._cfg.rooms[edge.from]?.enabled || !this._cfg.rooms[edge.to]?.enabled
        ? h("p", { class: "hint" }, `⚠ ${t("edgeInactive")}`)
        : null,
      this._check(t("edgeEnabled"), edge.enabled, (v) => change(() => (edge.enabled = v))),
      this._check(t("edgeFollow"), edge.follow, (v) => { edge.follow = v; this._afterChange(true); }, "", false, t("helpFollow")),
      edge.follow
        ? h("p", { class: "hint" }, t("edgeFollowHint", { source: this._areaName(edge.from), target: this._areaName(edge.to) }))
        : null,
      edge.follow
        ? null
        : this._field(t("timeout"), this._number(edge.timeout, (v) => change(() => (edge.timeout = v ?? 20)), { min: 1, max: 3600 }), "", t("helpTimeout")),
      edge.follow ? null : this._check(t("fullBrightness"), edge.full_brightness, (v) => { edge.full_brightness = v; this._afterChange(true); }),
      edge.follow || edge.full_brightness
        ? null
        : this._field(t("edgeDim"), this._number(edge.warmup_dim, (v) => change(() => (edge.warmup_dim = v)), { min: 0, max: 100, placeholder: "—" }), t("edgeDimHint"), t("helpWarmup")),
      this._edgeDaytimes(edge),
      motion.length
        ? h("div", {},
          h("h3", {}, t("edgeSensors")),
          ...motion.map((id) => this._check(this._name(id), edge.sensors.includes(id), (v) =>
            change(() => { edge.sensors = v ? [...edge.sensors, id] : edge.sensors.filter((s2) => s2 !== id); }),
          id)),
          h("p", { class: "hint" }, t("edgeSensorsHint")))
        : null,
      h("div", { class: "actions" },
        opposite
          ? h("button", { onclick: () => { this._removeEdge(edgeKey(opposite)); this._afterChange(true); } }, t("removeReverse"))
          : h("button", { onclick: () => { this._cfg.edges.push(this._newEdge(edge.to, edge.from)); this._afterChange(true); } }, t("addReverse")),
        opposite
          ? null
          : h("button", { onclick: () => { const oldFrom = edge.from; edge.from = edge.to; edge.to = oldFrom; this._select({ kind: "edge", id: edgeKey(edge) }); } }, t("reverse")),
        h("button", { class: "danger", onclick: () => { this._removeEdge(key); this._select(null); } }, t("remove"))),
    ];
  }

  /** Option to restrict the relation to selected daytimes of the target room. */
  _edgeDaytimes(edge) {
    const t = this._t;
    const options = activeDaytimes(this._cfg, this._peek(edge.to));
    if (options.length < 2) return null;
    const known = new Set(options.map((d) => d.id));
    const current = (edge.daytimes || []).filter((id) => known.has(id));
    return h("div", {},
      this._check(t("edgeUseDaytimes"), !!edge.use_daytimes, (on) => {
        edge.use_daytimes = on;
        if (on && !current.length) edge.daytimes = options.map((d) => d.id);
        this._afterChange(true);
      }),
      edge.use_daytimes
        ? h("div", {},
          h("h3", {}, t("edgeDaytimes", { target: this._areaName(edge.to) })),
          ...options.map((d) => this._check(d.name, current.includes(d.id), (on) => {
            const next = on ? [...current, d.id] : current.filter((id) => id !== d.id);
            edge.daytimes = options.filter((o) => next.includes(o.id)).map((o) => o.id);
            this._afterChange(true);
          }, "", current.includes(d.id) && current.length === 1)),
          h("p", { class: "hint" }, t("edgeDaytimesHint")))
        : null);
  }

  // ----- sidebar: room -----

  _sideRoom(id) {
    const t = this._t;
    const area = this._disc.areas[id];
    const room = this._peek(id);
    const status = room.enabled ? this._status.rooms?.[id] : null;
    const adv = this._advanced;
    const out = [];

    this._pill = h("span", { class: `pill ${status?.state || ""}` }, status ? t(STATE_KEYS[status.state] || "legendIdle") : "");
    out.push(this._head(area.name, status ? this._pill : null));
    out.push(this._check(t("roomEnabled"), room.enabled, (v) => { this._mut(id).enabled = v; this._afterChange(true); }));
    if (!room.enabled) out.push(h("p", { class: "hint" }, t("roomPrepare")));

    const warnings = roomWarnings(id, this._cfg, this._disc, this._hass.states);
    if (warnings.length) {
      out.push(h("div", { class: "warnings" }, ...warnings.map((w) => h("p", {}, `⚠ ${t(`warn_${w.code}`, w.params)}`))));
    }
    out.push(this._check(t("roomPaused"), room.paused, (v) => { this._mut(id).paused = v; this._afterChange(true); }));
    out.push(this._modeSwitch());

    out.push(this._section("gLights", t("gLights"),
      this._lightingBox(id),
      h("h3", {}, t("secLamps")), this._lampsForm(id),
      h("h3", {}, t("lights")), this._entityList(id, "lights"),
      this._section("preview", t("timeTravelTitle"), this._timeTravel(id))));
    out.push(this._section("gTriggers", t("gTriggers"),
      h("h3", { style: "margin-top:4px" }, t("motion")), this._entityList(id, "motion"),
      adv ? h("h3", {}, t("holdTitle")) : null, adv ? this._holdList(id) : null,
      adv ? h("h3", {}, t("secButtons")) : null, adv ? this._buttonsForm(id) : null));
    out.push(this._section("gBright", t("gBright"), this._luxForm(id), adv ? this._daylightForm(id) : null));
    out.push(this._section("gProtect", t("gProtect"),
      this._optionsForm(id), adv ? this._protectFields(id) : null, adv ? this._manualPrewarn(id) : null));
    out.push(this._section("relations", t("relations"), this._relations(id)));

    if (room.enabled) {
      this._logBox = h("ul", { class: "log" });
      out.push(this._section("log", t("log"), h("p", { class: "hint" }, t("logHint")), this._logBox));
      if (this._open.log) this._refreshLog();
    }
    return out;
  }

  /** Switch between the short room page and the one with all options. */
  _modeSwitch() {
    const t = this._t;
    return h("div", { class: "seg2", role: "group" },
      ...[[false, "modeSimple"], [true, "modeAdvanced"]].map(([value, key]) => h("button", {
        class: this._advanced === value ? "sel" : "",
        onclick: () => { this._advanced = value; storeAdvanced(value); this._renderSide(); },
      }, t(key))));
  }

  /** Slider over the day that shows what each light of the room would do at that time (computed by the integration). */
  _timeTravel(id) {
    const t = this._t;
    const now = new Date();
    if (this._previewMinute === null) this._previewMinute = now.getHours() * 60 + now.getMinutes();
    const list = h("div", { class: "preview-list" });
    const label = h("output", {}, formatMinute(this._previewMinute));
    const refresh = async () => {
      try {
        const { preview } = await this._hass.callWS({
          type: "roomflow_light/preview_at", config: this._cfg, room_id: id, minute: this._previewMinute,
        });
        list.replaceChildren(...(preview ? [
          h("small", {}, `${preview.daytime} · ${t("daytimeWait")}: ${Math.round(preview.wait / 60)} min`),
          ...preview.lights.map((l) => this._previewRow(l)),
        ] : [h("p", { class: "hint" }, t("previewNone"))]));
      } catch (err) {
        list.replaceChildren(h("p", { class: "hint" }, `${t("loadFailed")}: ${err.message || err.code || err}`));
      }
    };
    const slider = h("input", {
      type: "range", min: 0, max: 1435, step: 5, value: this._previewMinute,
      oninput: (e) => {
        this._previewMinute = Number(e.target.value);
        label.textContent = formatMinute(this._previewMinute);
        clearTimeout(this._previewTimer);
        this._previewTimer = setTimeout(refresh, 150);
      },
    });
    refresh();
    return h("div", {},
      h("p", { class: "hint" }, t("previewHint")),
      h("div", { class: "sliderrow" }, slider, label), list);
  }

  _previewRow(light) {
    const t = this._t;
    let text;
    let background = "transparent";
    if (!light.change) text = t("previewUnchanged");
    else if (!light.on) text = t("previewOff");
    else {
      const parts = [light.keep_brightness ? t("previewKeepBrightness") : `${light.brightness} %`];
      if (light.color_mode === "temp") parts.push(`${light.kelvin} K`);
      if (light.color_mode === "color") parts.push(light.color);
      text = parts.join(" · ");
      const [r, g, b] = light.color_mode === "color"
        ? [1, 3, 5].map((i) => parseInt(light.color.slice(i, i + 2), 16))
        : light.color_mode === "temp" ? kelvinToRgb(light.kelvin) : [255, 240, 200];
      background = `rgb(${r},${g},${b})`;
    }
    return h("div", { class: "row preview-row" },
      h("span", { class: "swatch", style: `background:${background}` }),
      h("span", { class: "grow" }, h("b", {}, this._name(light.entity_id)), h("small", {}, text)));
  }

  /** Choice between the room's own daytimes and the shared sun simulation, followed by the matching editor. */
  _lightingBox(id) {
    const t = this._t;
    const room = this._peek(id);
    const picker = this._field(t("lightingMode"), this._dropdown(
      [["global", t("modeGlobal")], ["sun", t("modeSun")], ["own", t("modeOwn")]], room.mode,
      (v) => { this._mut(id).mode = v; this._afterChange(true); }));
    if (room.mode === "own") return h("div", {}, picker, this._daytimesBox(id));
    const sun = room.mode === "sun";
    const usesOwn = Object.values(room.light_rules || {}).some((r) => r.source === "own");
    return h("div", {}, picker,
      h("p", { class: "hint" }, t(sun ? "roomSunNote" : "roomGlobalNote")),
      h("div", { class: "actions" }, h("button", { onclick: () => { this._open[sun ? "sun" : "phases"] = true; this._select(null); } }, t(sun ? "roomSunEdit" : "roomGlobalEdit"))),
      usesOwn ? h("div", {}, h("h3", {}, t("lampOwnTitle")), h("p", { class: "hint" }, t("lampOwnNote")), this._daytimesBox(id)) : null);
  }

  /** Per light: which source of daytimes it follows and in which periods it is on. */
  _lampsForm(id) {
    const t = this._t;
    const room = this._peek(id);
    const lights = effectiveEntities(room, this._disc.areas[id], "lights");
    const modeName = (mode) => t({ global: "modeGlobal", sun: "modeSun", own: "modeOwn" }[mode]);
    const rule = (entity) => ({ source: "inherit", off: [], looks: {}, ...(room.light_rules?.[entity] || {}) });
    const save = (entity, next) => {
      const target = this._mut(id);
      target.light_rules ||= {};
      if (next.source === "inherit" && !next.off.length && !Object.keys(next.looks).length) delete target.light_rules[entity];
      else target.light_rules[entity] = next;
      this._afterChange(true);
    };
    if (!lights.length) return h("p", { class: "hint" }, t("noLights"));
    return h("div", {},
      h("p", { class: "hint" }, t("lampsHint")),
      ...lights.map((entity) => {
        const current = rule(entity);
        const source = lightSource(room, entity);
        const periods = source === "own" ? [] : sourceDaytimes(this._cfg, room, source);
        const withLooks = (periodId, look) => {
          const looks = { ...current.looks };
          if (look) looks[periodId] = look; else delete looks[periodId];
          save(entity, { ...current, looks });
        };
        return h("div", { class: "card-row" },
          h("b", { title: entity }, this._name(entity)),
          this._field(t("lampSource"), this._dropdown(
            [["inherit", t("lampInherit", { mode: modeName(room.mode) })], ["global", modeName("global")], ["sun", modeName("sun")], ["own", modeName("own")]],
            current.source, (v) => save(entity, { ...current, source: v }))),
          source === "own"
            ? h("p", { class: "hint" }, t("lampOwnHint"))
            : h("div", {},
              h("span", { class: "lbl" }, t("lampOnIn")),
              ...periods.map((p) => {
                const isOff = current.off.includes(p.id);
                const look = current.looks[p.id];
                return h("div", { class: "period" },
                  this._check(p.name, !isOff, (on) =>
                    save(entity, { ...current, off: on ? current.off.filter((x) => x !== p.id) : [...current.off, p.id] })),
                  isOff ? null : this._check(t("lampOwnLook"), !!look, (on) => withLooks(p.id, on
                    ? { brightness: p.light.brightness, color_mode: p.light.color_mode, kelvin: p.light.kelvin, color: p.light.color, keep_brightness: false }
                    : null)),
                  look && !isOff ? this._lookEditor(look, (patch) => withLooks(p.id, { ...look, ...patch })) : null);
              })));
      }));
  }

  /** Brightness and colour controls for a per-period override of one light; changes apply when released. */
  _lookEditor(look, patch) {
    const t = this._t;
    const brightnessOut = h("output", {}, `${look.brightness} %`);
    const kelvinOut = h("output", {}, `${look.kelvin} K`);
    return h("div", { class: "opts" },
      this._check(t("keepBrightness"), look.keep_brightness, (v) => patch({ keep_brightness: v })),
      look.keep_brightness ? null : h("div", { class: "field" }, h("span", { class: "lbl" }, t("brightness")),
        h("div", { class: "sliderrow" },
          h("input", { type: "range", min: 1, max: 100, value: look.brightness,
            oninput: (e) => { brightnessOut.textContent = `${e.target.value} %`; },
            onchange: (e) => patch({ brightness: Number(e.target.value) }) }),
          brightnessOut)),
      this._field(t("colorMode"), this._dropdown([["none", t("colorKeep")], ["temp", t("colorTemp")], ["color", t("colorColor")]], look.color_mode, (v) => patch({ color_mode: v }))),
      look.color_mode === "temp"
        ? h("div", { class: "field" }, h("span", { class: "lbl" }, t("kelvin")),
          h("div", { class: "sliderrow" },
            h("input", { type: "range", min: 1500, max: 6500, step: 50, value: look.kelvin,
              oninput: (e) => { kelvinOut.textContent = `${e.target.value} K`; },
              onchange: (e) => patch({ kelvin: Number(e.target.value) }) }),
            kelvinOut))
        : null,
      look.color_mode === "color"
        ? h("div", { class: "field" }, h("input", { type: "color", value: look.color, onchange: (e) => patch({ color: e.target.value }) }))
        : null);
  }

  _syncRoomPill() {
    const status = this._sel?.kind === "room" ? this._status.rooms?.[this._sel.id] : null;
    if (this._pill && status) {
      this._pill.className = `pill ${status.state}`;
      this._pill.textContent = this._t(STATE_KEYS[status.state] || "legendIdle");
    }
  }

  /** Readable text of a decision log entry; area ids in parameters become room names. */
  _logText(entry) {
    const params = { ...entry.params };
    if (params.source) params.source = this._areaName(params.source);
    for (const key of ["sensor", "entity", "light"]) {
      if (params[key]) params[key] = this._name(params[key]);
    }
    return describeLog({ ...entry, params }, this._t);
  }

  async _refreshLog() {
    if (this._sel?.kind !== "room" || !this._logBox) return;
    const id = this._sel.id;
    try {
      const { log } = await this._hass.callWS({ type: "roomflow_light/get_log", room_id: id });
      if (this._sel?.id !== id || !this._logBox) return;
      const t = this._t;
      this._logBox.replaceChildren(...(log.length
        ? log.map((entry) => {
          return h("li", {}, h("time", {}, String(entry.t).slice(11, 19)), h("span", {}, this._logText(entry)));
        })
        : [h("li", {}, h("span", {}), h("span", { class: "hint" }, t("logEmpty")))]));
    } catch (_err) {
      // The log is a convenience; ignore transient failures.
    }
  }

  _entityList(id, kind) {
    const t = this._t;
    const room = this._peek(id);
    const area = this._disc.areas[id];
    const extraKey = kind === "lights" ? "extra_lights" : "extra_motion";
    const extra = new Set(room[extraKey]);
    const all = [...new Set([...area[kind], ...room[extraKey]])];
    const listId = `cand-${kind}`;

    const candidates = Object.keys(this._hass.states)
      .filter((e) => (kind === "lights" ? e.startsWith("light.") : e.startsWith("binary_sensor.")) && !all.includes(e))
      .sort((a, b) => this._name(a).localeCompare(this._name(b)));
    const input = h("input", { type: "text", placeholder: t("addEntity") });
    input.setAttribute("list", listId);
    const add = () => {
      const value = input.value.trim().split(" ").pop().replace(/[()]/g, "");
      if (!this._hass.states[value]) {
        this._toast(t("warn_unknownEntity", { entity: value }), true);
        return;
      }
      const target = this._mut(id);
      target.excluded = target.excluded.filter((e) => e !== value);
      if (!target[extraKey].includes(value) && !area[kind].includes(value)) target[extraKey].push(value);
      this._afterChange(true);
    };

    return h("div", {},
      all.length ? null : h("p", { class: "hint" }, kind === "lights" ? t("noLights") : ""),
      ...all.map((entity) => h("div", { class: "ent" },
        this._check(h("span", { title: entity }, this._name(entity)), !room.excluded.includes(entity), (on) => {
          const target = this._mut(id);
          target.excluded = on ? target.excluded.filter((e) => e !== entity) : [...target.excluded, entity];
          this._afterChange(true);
        }, extra.has(entity) ? t("extra") : ""),
        extra.has(entity)
          ? h("button", { class: "icon", title: "×", onclick: () => {
            const target = this._mut(id);
            target[extraKey] = target[extraKey].filter((e) => e !== entity);
            this._afterChange(true);
          } }, "×")
          : null)),
      h("div", { class: "row", style: "margin-top:8px" },
        input,
        h("datalist", { id: listId }, candidates.map((e) => h("option", { value: `${this._name(e)} (${e})` }))),
        h("button", { onclick: add }, "+")));
  }

  _luxForm(id) {
    const t = this._t;
    const room = this._peek(id);
    const area = this._disc.areas[id];
    const mut = () => this._mut(id);
    const sensors = [...new Set([...area.lux, ...Object.keys(this._hass.states).filter((e) =>
      e.startsWith("sensor.") && this._hass.states[e].attributes?.device_class === "illuminance")])];
    return h("div", {},
      this._check(t("useLux"), room.use_lux, (v) => { mut().use_lux = v; this._afterChange(true); }),
      room.use_lux
        ? h("div", {},
          this._field(t("luxSensor"), this._dropdown([["", t("auto")], ...sensors.map((e) => [e, `${this._name(e)} (${e})`])], room.lux_sensor,
            (v) => { mut().lux_sensor = v; this._afterChange(); })),
          this._field(t("luxCutoff"), this._number(room.lux_cutoff, (v) => { mut().lux_cutoff = v ?? 0; this._afterChange(); }, { min: 0 })),
          this._advanced ? this._check(t("sunOff"), room.sun_off, (v) => { mut().sun_off = v; this._afterChange(true); }) : null,
          this._advanced && room.sun_off
            ? h("div", { class: "grid2" },
              this._field(t("luxOff"), this._number(room.lux_off, (v) => { mut().lux_off = v ?? 0; this._afterChange(); }, { min: 0 })),
              this._field(t("sunOffDelay"), this._number(Math.round(room.sun_off_delay / 60), (v) => { mut().sun_off_delay = (v ?? 0) * 60; this._afterChange(); }, { min: 0 })))
            : null)
        : null);
  }

  _optionsForm(id) {
    const t = this._t;
    const room = this._peek(id);
    const mut = () => this._mut(id);
    return h("div", {},
      this._advanced ? this._check(t("forceScene"), room.force_scene_change, (v) => { mut().force_scene_change = v; this._afterChange(); }) : null,
      this._advanced ? this._check(t("takeover"), room.manual_takeover, (v) => { mut().manual_takeover = v; this._afterChange(); }) : null,
      this._field(t("lockout"), this._number(Math.round(room.lockout / 60), (v) => { mut().lockout = (v ?? 0) * 60; this._afterChange(); }, { min: 0, max: 60 }), "", t("helpLockout")));
  }

  /** Datalist-backed input for adding an entity; `onAdd` receives the entity id. */
  _entityAdder(listId, prefixes, taken, onAdd, placeholder) {
    const t = this._t;
    const candidates = Object.keys(this._hass.states)
      .filter((e) => prefixes.some((p) => e.startsWith(p)) && !taken.includes(e))
      .sort((a, b) => this._name(a).localeCompare(this._name(b)));
    const input = h("input", { type: "text", placeholder });
    input.setAttribute("list", listId);
    const add = () => {
      const value = input.value.trim().split(" ").pop().replace(/[()]/g, "");
      if (!this._hass.states[value]) {
        this._toast(t("warn_unknownEntity", { entity: value }), true);
        return;
      }
      onAdd(value);
    };
    return h("div", { class: "row", style: "margin-top:8px" },
      input,
      h("datalist", { id: listId }, candidates.map((e) => h("option", { value: `${this._name(e)} (${e})` }))),
      h("button", { onclick: add }, "+"));
  }

  _holdList(id) {
    const t = this._t;
    const room = this._peek(id);
    const mut = () => this._mut(id);
    const guessWhen = (entity) =>
      ["door", "window", "opening", "garage_door", "lock"].includes(this._hass.states[entity]?.attributes?.device_class) ? "off" : "on";
    return h("div", {},
      h("p", { class: "hint" }, t("holdIntro")),
      ...room.hold_entities.map((hold, index) => h("div", { class: "ent" },
        h("div", { class: "grow" },
          h("span", { title: hold.entity_id }, this._name(hold.entity_id)),
          this._dropdown([["on", t("holdWhenOn")], ["off", t("holdWhenOff")]], hold.when,
            (v) => { mut().hold_entities[index].when = v; this._afterChange(); })),
        h("button", { class: "icon", title: t("removeItem"), onclick: () => { mut().hold_entities.splice(index, 1); this._afterChange(true); } }, "×"))),
      this._entityAdder("cand-hold",
        ["media_player.", "binary_sensor.", "switch.", "input_boolean.", "cover.", "lock.", "person."],
        room.hold_entities.map((x) => x.entity_id),
        (entity) => { mut().hold_entities.push({ entity_id: entity, when: guessWhen(entity) }); this._afterChange(true); },
        t("holdAdd")));
  }

  _protectFields(id) {
    const t = this._t;
    const room = this._peek(id);
    const mut = () => this._mut(id);
    return h("div", {},
      this._field(t("maxOn"), this._number(Math.round(room.max_on / 60), (v) => { mut().max_on = (v ?? 0) * 60; this._afterChange(); }, { min: 0, max: 1440 }), "", t("helpMaxOn")),
      this._field(t("stuckAfter"), this._number(Math.round(room.stuck_after / 60), (v) => { mut().stuck_after = (v ?? 0) * 60; this._afterChange(); }, { min: 0, max: 1440 }), "", t("helpStuck")));
  }

  _manualPrewarn(id) {
    const t = this._t;
    const room = this._peek(id);
    const mut = () => this._mut(id);
    return h("div", {},
      this._check(t("respectManual"), room.respect_manual, (v) => { mut().respect_manual = v; this._afterChange(); }, "", false, t("helpRespectManual")),
      this._field(t("prewarn"), this._number(room.prewarn, (v) => { mut().prewarn = v ?? 0; this._afterChange(true); }, { min: 0, max: 120 }), "", t("helpPrewarn")),
      room.prewarn > 0
        ? this._field(t("prewarnPct"), this._number(room.prewarn_pct, (v) => { mut().prewarn_pct = v ?? 20; this._afterChange(); }, { min: 1, max: 100 }))
        : null);
  }

  _daylightForm(id) {
    const t = this._t;
    const room = this._peek(id);
    const mut = () => this._mut(id);
    return h("div", {},
      h("h3", {}, t("daylightTitle")),
      this._check(t("daylight"), room.daylight, (v) => { mut().daylight = v; this._afterChange(true); }, "", false, t("helpDaylight")),
      room.daylight
        ? h("div", { class: "grid2" },
          this._field(t("compLow"), this._number(room.comp_lux_low, (v) => { mut().comp_lux_low = v ?? 0; this._afterChange(); }, { min: 0 })),
          this._field(t("compHigh"), this._number(room.comp_lux_high, (v) => { mut().comp_lux_high = v ?? 0; this._afterChange(); }, { min: 1 })),
          this._field(t("compMin"), this._number(room.comp_min_pct, (v) => { mut().comp_min_pct = v ?? 30; this._afterChange(); }, { min: 1, max: 100 })))
        : null,
      this._field(t("blend"), this._number(room.blend, (v) => { mut().blend = v ?? 0; this._afterChange(); }, { min: 0, max: 720 }), "", t("helpBlend")));
  }

  _buttonsForm(id) {
    const t = this._t;
    const room = this._peek(id);
    const mut = () => this._mut(id);
    const eventSelect = (button, index, key) => {
      const types = this._hass.states[button.entity_id]?.attributes?.event_types || [];
      return this._dropdown([["", types.length ? "—" : t("buttonNoEvents")], ...types.map((e) => [e, e])], button[key],
        (v) => { mut().buttons[index][key] = v; this._afterChange(); });
    };
    return h("div", {},
      h("p", { class: "hint" }, t("buttonsIntro")),
      ...room.buttons.map((button, index) => h("div", { class: "card-row" },
        h("div", { class: "row" },
          h("b", { class: "grow", title: button.entity_id }, this._name(button.entity_id)),
          h("button", { class: "icon", title: t("removeItem"), onclick: () => { mut().buttons.splice(index, 1); this._afterChange(true); } }, "×")),
        button.entity_id.startsWith("event.")
          ? h("div", { class: "grid2" },
            this._field(t("buttonShort"), eventSelect(button, index, "short_event")),
            this._field(t("buttonLong"), eventSelect(button, index, "long_event")))
          : h("p", { class: "hint" }, t("buttonPlainHint")),
        this._field(t("buttonLongAction"), this._dropdown([["all_off", t("buttonAll")], ["room_off", t("buttonRoom")]], button.long_action,
          (v) => { mut().buttons[index].long_action = v; this._afterChange(); })))),
      this._entityAdder("cand-buttons", ["event.", "button.", "input_button.", "binary_sensor.", "switch."],
        room.buttons.map((b) => b.entity_id),
        (entity) => { mut().buttons.push({ entity_id: entity, short_event: "", long_event: "", long_action: "all_off" }); this._afterChange(true); },
        t("buttonAdd")));
  }

  _relations(id) {
    const t = this._t;
    const edges = this._cfg.edges;
    const enabledRooms = Object.keys(this._disc.areas)
      .filter((other) => other !== id)
      .sort((a, b) => this._areaName(a).localeCompare(this._areaName(b)));
    const label = (other) => {
      const floor = this._floorName(other);
      const notes = [];
      if (floor && floorOfArea(this._disc, other) !== this._floor) notes.push(floor);
      if (!this._cfg.rooms[other]?.enabled) notes.push(t("inactiveSuffix"));
      return notes.length ? `${this._areaName(other)} (${notes.join(", ")})` : this._areaName(other);
    };
    const outgoing = edges.filter((e) => e.from === id);
    const incoming = edges.filter((e) => e.to === id);
    const chip = (e, other, arrow) => h("button", { onclick: () => this._select({ kind: "edge", id: edgeKey(e) }, true) }, `${arrow} ${label(other)}`);
    const picker = (title, taken, make) => h("div", { class: "field" },
      this._dropdown([["", title], ...enabledRooms.filter((o) => !taken.has(o)).map((o) => [o, label(o)])], "", (value) => {
        if (!value) return;
        const edge = make(value);
        if (!edges.some((e) => e.from === edge.from && e.to === edge.to)) edges.push(edge);
        this._select({ kind: "edge", id: edgeKey(edge) }, true);
      }));

    return h("div", {},
      h("div", { class: "chips" }, ...outgoing.map((e) => chip(e, e.to, "→")), ...incoming.map((e) => chip(e, e.from, "←"))),
      !outgoing.length && !incoming.length ? h("p", { class: "hint" }, t("none")) : null,
      picker(t("relOut"), new Set(outgoing.map((e) => e.to)), (o) => this._newEdge(id, o)),
      picker(t("relIn"), new Set(incoming.map((e) => e.from)), (o) => this._newEdge(o, id)));
  }

  // ----- sidebar: daytimes and scenes -----

  _daytimesBox(roomId) {
    this._dtRoom = roomId;
    this._dtBox = h("div", {});
    this._refreshDaytimes();
    return this._dtBox;
  }

  _refreshDaytimes() {
    const id = this._dtRoom;
    const t = this._t;
    const room = this._peek(id);
    const dt = this._selectedDaytime(id);
    const hue = (daytimeId) => (room.daytimes.findIndex((d) => d.id === daytimeId) * 67 + 30) % 360;
    const mut = () => {
      const target = this._mut(id);
      return target.daytimes.find((d) => d.id === dt.id);
    };
    const changed = (structural = true) => {
      this._syncPills();
      this._renderGraph();
      if (structural) this._refreshDaytimes();
    };

    const segments = timelineSegments(room.daytimes, this._sun);
    const now = new Date();
    const nowMin = now.getHours() * 60 + now.getMinutes();
    const timeline = h("div", { class: "timeline" },
      ...segments.map((seg) => h("div", {
        class: `seg${seg.id === dt.id ? " sel" : ""}`,
        title: seg.name,
        style: `left:${seg.from / 14.4}%;width:${(seg.to - seg.from) / 14.4}%;--hue:${hue(seg.id)}`,
        onclick: () => { this._dtSel[id] = seg.id; this._refreshDaytimes(); },
      }, seg.to - seg.from >= 150 ? truncate(seg.name, 14) : "")),
      h("div", { class: "now", title: t("now"), style: `left:${nowMin / 14.4}%` }));
    const ticks = h("div", { class: "ticks" }, ...[0, 6, 12, 18, 24].map((hour) => h("span", { style: `left:${(hour / 24) * 100}%` }, `${hour}`)));

    const tabs = h("div", { class: "tabs" },
      ...room.daytimes.map((d) => h("button", {
        class: d.id === dt.id ? "sel" : "", style: `--hue:${hue(d.id)}`,
        onclick: () => { this._dtSel[id] = d.id; this._refreshDaytimes(); },
      }, h("i"), d.name)),
      h("button", {
        class: "add", title: t("addDaytime"), "aria-label": t("addDaytime"), disabled: room.daytimes.length >= MAX_DAYTIMES,
        onclick: () => {
          const target = this._mut(id);
          const used = new Set(target.daytimes.map((d) => d.id));
          const fresh = defaultDaytime({ id: uniqueId(used), name: t("newDaytime"), start: "12:00", wait: 300, warmup_dim: 30 });
          for (const light of effectiveEntities(target, this._disc.areas[id], "lights")) fresh.lights[light] = defaultLightSetting();
          target.daytimes.push(fresh);
          this._dtSel[id] = fresh.id;
          changed();
        },
      }, "+"));

    const lights = effectiveEntities(room, this._disc.areas[id], "lights");
    const startControl = dt.mode === "time"
      ? this._field(t("daytimeStart"), h("input", { type: "time", value: dt.start, onchange: (e) => { if (e.target.value) { mut().start = e.target.value; changed(); } } }))
      : this._field(t("offset"), this._number(dt.offset, (v) => { mut().offset = Math.max(-360, Math.min(360, v ?? 0)); changed(); }, { min: -360, max: 360 }));

    this._dtBox.replaceChildren(
      h("p", { class: "hint" }, t("sceneHint")),
      timeline, ticks, tabs,
      this._field(t("daytimeName"), h("input", { type: "text", maxLength: 40, value: dt.name, onchange: (e) => { mut().name = e.target.value.trim() || dt.name; changed(); } })),
      h("div", { class: "grid2" },
        this._field(t("startMode"), this._dropdown(
          [["time", t("modeTime")], ["sunrise", t("modeSunrise")], ["sunset", t("modeSunset")]], dt.mode,
          (v) => { mut().mode = v; changed(); })),
        startControl,
        this._field(t("daytimeWait"), this._number(Math.round((dt.wait / 60) * 10) / 10, (v) => { mut().wait = Math.max(1, (v ?? 1) * 60); changed(false); }, { min: 0.1, step: 0.5 }), "", t("helpWaitAfter")),
        this._field(t("daytimeWarmup"), this._number(dt.warmup_dim, (v) => { mut().warmup_dim = Math.max(0, Math.min(100, v ?? 0)); changed(false); }, { min: 0, max: 100 }), t("daytimeWarmupHint")),
        this._field(t("daytimeTransition"), this._number(dt.transition, (v) => { mut().transition = v; changed(false); }, { min: 0, max: 300, step: 0.5, placeholder: "—" }), t("daytimeTransitionHint"))),
      lights.length ? h("h3", {}, t("lights")) : h("p", { class: "hint" }, t("noLights")),
      ...lights.map((light) => this._lightCard(id, dt, light, changed)),
      h("div", { class: "actions" },
        h("button", { title: t("captureTitle"), disabled: !lights.length, onclick: () => this._capture(id, dt, lights, changed) }, t("capture")),
        h("button", { title: t("previewTitle"), disabled: !lights.length, onclick: () => this._preview(id, dt, lights) }, t("preview")),
        h("button", { title: t("onOffOnlyTitle"), disabled: !lights.length, onclick: () => {
          const target = this._mut(id).daytimes.find((d) => d.id === dt.id);
          for (const light of lights) {
            target.lights[light] = { ...defaultLightSetting(), keep_brightness: true, color_mode: "none" };
          }
          changed();
        } }, t("onOffOnly")),
        h("button", { title: t("copyTitle"), onclick: () => { this._copyOpen = !this._copyOpen; this._refreshDaytimes(); } }, t("copyTo")),
        h("button", { class: "danger", disabled: room.daytimes.length <= 1, onclick: () => {
          const target = this._mut(id);
          target.daytimes = target.daytimes.filter((d) => d.id !== dt.id);
          this._dtSel[id] = target.daytimes[0].id;
          changed();
        } }, t("removeDaytime"))),
      this._copyOpen ? this._copyBox(id, dt) : null);
  }

  _capabilities(entity) {
    const attrs = this._hass.states[entity]?.attributes || {};
    const modes = attrs.supported_color_modes || [];
    const unknown = !modes.length;
    return {
      dim: unknown || modes.some((m) => m !== "onoff"),
      temp: unknown || modes.includes("color_temp"),
      color: unknown || modes.some((m) => ["hs", "xy", "rgb", "rgbw", "rgbww"].includes(m)),
      effects: Array.isArray(attrs.effect_list) ? attrs.effect_list : [],
      kmin: attrs.min_color_temp_kelvin || 2000,
      kmax: attrs.max_color_temp_kelvin || 6500,
    };
  }

  _lightCard(roomId, dt, entity, changed) {
    const t = this._t;
    const caps = this._capabilities(entity);
    const setting = dt.lights[entity] || defaultLightSetting();
    const mut = () => {
      const target = this._mut(roomId).daytimes.find((d) => d.id === dt.id);
      target.lights[entity] ||= defaultLightSetting();
      return target.lights[entity];
    };
    const modeOptions = [["none", t("colorKeep")]];
    if (caps.temp) modeOptions.push(["temp", t("colorTemp")]);
    if (caps.color) modeOptions.push(["color", t("colorColor")]);

    const out = h("output", {}, `${setting.brightness} %`);
    const body = [];
    if (setting.change) {
      body.push(this._check(t("sceneOn"), setting.on, (v) => { mut().on = v; changed(); }));
      if (setting.on) {
        if (caps.dim) {
          body.push(this._check(t("keepBrightness"), setting.keep_brightness, (v) => { mut().keep_brightness = v; changed(); }, "", false, t("helpKeepBrightness")));
        }
        if (caps.dim && !setting.keep_brightness) {
          body.push(h("div", { class: "field" }, h("span", { class: "lbl" }, t("brightness")),
            h("div", { class: "sliderrow" },
              h("input", { type: "range", min: 1, max: 100, value: setting.brightness,
                oninput: (e) => { mut().brightness = Number(e.target.value); out.textContent = `${e.target.value} %`; this._syncPills(); },
                onchange: () => this._syncPills() }),
              out)));
        }
        if (modeOptions.length > 1) {
          body.push(this._field(t("colorMode"), this._dropdown(modeOptions, setting.color_mode, (v) => { mut().color_mode = v; changed(); })));
          if (setting.color_mode === "temp") {
            const kelvinOut = h("output", {}, `${setting.kelvin} K`);
            body.push(h("div", { class: "field" }, h("span", { class: "lbl" }, t("kelvin")),
              h("div", { class: "sliderrow" },
                h("input", { type: "range", min: caps.kmin, max: caps.kmax, step: 50, value: setting.kelvin,
                  oninput: (e) => { mut().kelvin = Number(e.target.value); kelvinOut.textContent = `${e.target.value} K`; this._syncPills(); } }),
                kelvinOut)));
          }
          if (setting.color_mode === "color") {
            body.push(h("div", { class: "field" }, h("input", { type: "color", value: setting.color, onchange: (e) => { mut().color = e.target.value; this._syncPills(); } })));
          }
        }
        if (caps.effects.length) {
          body.push(this._field(t("effect"), this._dropdown([["", t("noEffect")], ...caps.effects.map((e) => [e, e])], setting.effect, (v) => { mut().effect = v; this._syncPills(); })));
        }
      }
    }
    return h("div", { class: "light" },
      h("div", { class: "title" }, h("b", { title: entity }, this._name(entity))),
      this._check(t("sceneChange"), setting.change, (v) => { mut().change = v; changed(); }),
      body.length ? h("div", { class: "opts" }, ...body) : null);
  }

  _capture(roomId, dt, lights, changed) {
    const target = this._mut(roomId).daytimes.find((d) => d.id === dt.id);
    for (const entity of lights) {
      const captured = captureSetting(this._hass.states[entity]);
      if (captured) target.lights[entity] = { ...captured, change: true };
    }
    this._toast(this._t("captured"));
    changed();
  }

  async _preview(roomId, dt, lights) {
    const payload = {};
    for (const entity of lights) payload[entity] = dt.lights[entity] || defaultLightSetting();
    const message = { type: "roomflow_light/preview_scene", room_id: roomId, lights: payload };
    if (typeof dt.transition === "number") message.transition = dt.transition;
    try {
      await this._hass.callWS(message);
      this._toast(this._t("previewDone"));
    } catch (err) {
      this._toast(err.message || String(err), true);
    }
  }

  _copyBox(roomId, dt) {
    const t = this._t;
    const targets = Object.keys(this._disc.areas)
      .filter((other) => other !== roomId)
      .sort((a, b) => this._areaName(a).localeCompare(this._areaName(b)));
    const picked = new Set();
    return h("div", { class: "copybox" },
      h("b", {}, t("copyRooms")),
      ...targets.map((other) => this._check(`${this._areaName(other)}${this._floorName(other) ? ` (${this._floorName(other)})` : ""}${this._cfg.rooms[other]?.enabled ? "" : ` – ${t("inactiveSuffix")}`}`, false,
        (on) => (on ? picked.add(other) : picked.delete(other)))),
      h("p", { class: "hint" }, t("copyHint")),
      h("button", { class: "primary", onclick: () => {
        if (!picked.size) {
          this._toast(t("copyNone"), true);
          return;
        }
        let count = 0;
        for (const other of picked) {
          const room = this._mut(other);
          if (room.daytimes.length >= MAX_DAYTIMES) continue;
          const lights = effectiveEntities(room, this._disc.areas[other], "lights");
          room.daytimes.push(copyDaytime(dt, lights, uniqueId(new Set(room.daytimes.map((d) => d.id)))));
          count += 1;
        }
        this._copyOpen = false;
        this._toast(t("copyDone", { count }));
        this._syncPills();
        this._refreshDaytimes();
      } }, t("copyDo")));
  }
}

if (!customElements.get("roomflow-light-panel")) customElements.define("roomflow-light-panel", RoomFlowLightPanel);
