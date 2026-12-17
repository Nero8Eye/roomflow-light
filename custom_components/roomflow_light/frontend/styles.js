/* Stylesheet of the editor panel (rendered inside its shadow root). */

export const STYLES = `
:host {
  display: block;
  height: 100vh;
  height: 100dvh;
  overflow: auto;
  background: var(--primary-background-color, #fafafa);
  color: var(--primary-text-color, #212121);
  font-family: var(--paper-font-body1_-_font-family, Roboto, sans-serif);
  font-size: 14px;
  --accent: var(--primary-color, #03a9f4);
  --line: var(--divider-color, #e0e0e0);
  --card: var(--card-background-color, #fff);
  --muted: var(--secondary-text-color, #727272);
  --warn: #ff9800;
  --ok: #43a047;
}
* { box-sizing: border-box; }
.app { display: flex; flex-direction: column; height: 100vh; height: 100dvh; min-height: 480px; }

.bar {
  display: flex; align-items: center; gap: 8px; flex-wrap: wrap;
  padding: 8px 16px; min-height: 56px;
  background: var(--app-header-background-color, var(--card));
  color: var(--app-header-text-color, var(--primary-text-color));
  border-bottom: 1px solid var(--line);
}
.bar h1 { margin: 0; font-size: 20px; font-weight: 500; flex: 1; min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.bar .floor { display: flex; align-items: center; gap: 6px; }
.bar .floor span { color: var(--muted); }
.bar ha-menu-button { display: none; margin-left: -8px; }
:host([narrow]) .bar ha-menu-button { display: inline-block; }

button {
  font: inherit; cursor: pointer; color: var(--primary-text-color);
  background: var(--card); border: 1px solid var(--line); border-radius: 8px;
  padding: 8px 14px; min-height: 36px;
}
button:hover:not(:disabled) { border-color: var(--accent); }
button:disabled { opacity: .45; cursor: default; }
button.primary { background: var(--accent); border-color: var(--accent); color: var(--text-primary-color, #fff); }
button.danger { color: var(--error-color, #db4437); }
button.icon { padding: 4px 10px; min-width: 36px; }
button.dot::after { content: " ●"; color: var(--warn); }

input[type=text], input[type=number], input[type=time], select {
  font: inherit; color: var(--primary-text-color); background: var(--card);
  border: 1px solid var(--line); border-radius: 8px; padding: 7px 10px; min-height: 36px; max-width: 100%;
}
input[type=color] { width: 56px; height: 36px; padding: 2px; border: 1px solid var(--line); border-radius: 8px; background: var(--card); }
input[type=range] { width: 100%; accent-color: var(--accent); }
input:focus, select:focus, button:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }

.main { flex: 1; min-height: 0; display: grid; grid-template-columns: minmax(0, 1fr) 440px; grid-template-rows: minmax(0, 1fr); }
.canvas { position: relative; min-height: 320px; overflow: hidden; background:
  radial-gradient(circle, var(--line) 1px, transparent 1px) 0 0 / 24px 24px; }
.graph { width: 100%; height: 100%; display: block; touch-action: none; user-select: none; -webkit-user-select: none; cursor: grab; }
.graph:active { cursor: grabbing; }

.zoom { position: absolute; right: 12px; bottom: 12px; display: flex; flex-direction: column; gap: 6px; }
.zoom button { width: 40px; height: 40px; padding: 0; font-size: 18px; box-shadow: 0 1px 3px rgba(0,0,0,.2); }
.legend { position: absolute; left: 12px; bottom: 12px; display: flex; flex-wrap: wrap; gap: 4px 12px; max-width: calc(100% - 80px);
  background: var(--card); border: 1px solid var(--line); border-radius: 8px; padding: 6px 10px; font-size: 12px; color: var(--muted); }
.legend i { display: inline-block; width: 10px; height: 10px; border-radius: 50%; margin-right: 4px; vertical-align: -1px; }
.empty[hidden] { display: none; }
.empty { position: absolute; inset: 0; display: grid; place-items: center; color: var(--muted); pointer-events: none; text-align: center; padding: 24px; }

.node rect { fill: var(--card); stroke: var(--line); stroke-width: 2; }
.node { cursor: pointer; }
.node.off { opacity: .55; }
.node.state-warmup rect { stroke: var(--warn); fill: color-mix(in srgb, var(--warn) 14%, var(--card)); }
.node.state-active rect { stroke: #fbc02d; fill: color-mix(in srgb, #fbc02d 20%, var(--card)); }
.node.state-hold rect { stroke: #26a69a; fill: color-mix(in srgb, #26a69a 16%, var(--card)); }
.node.sel rect { stroke: var(--accent); stroke-width: 3.5; }
.node text { fill: var(--primary-text-color); pointer-events: none; }
.node .name { font-size: 14px; font-weight: 600; }
.node .sub { font-size: 11.5px; fill: var(--muted); }
.node .motion { fill: var(--ok); }
.node .badge { fill: var(--warn); }
.node .badge-text { fill: #fff; font-size: 11px; font-weight: 700; text-anchor: middle; }
.node .tag { font-size: 11px; fill: var(--muted); text-anchor: end; }
.port .dot { fill: var(--accent); stroke: var(--card); stroke-width: 2; }
.port .hit { fill: transparent; cursor: crosshair; }
.edge .line { fill: none; stroke: var(--muted); stroke-width: 2.5; }
.edge .hit { fill: none; stroke: transparent; stroke-width: 26; cursor: pointer; }
.edge.off .line { stroke-dasharray: 6 6; opacity: .6; }
.edge.full .line { stroke: var(--warn); }
.edge.follow .line { stroke: var(--ok); stroke-width: 3.5; }
.edge.sel .line { stroke: var(--accent); stroke-width: 4; }
.edge .chip rect { fill: var(--card); stroke: var(--line); }
.edge.sel .chip rect { stroke: var(--accent); }
.edge .chip text { font-size: 11.5px; fill: var(--primary-text-color); }
.edge { cursor: pointer; }
.ghost { stroke: var(--accent); stroke-width: 3; stroke-dasharray: 4 4; fill: none; pointer-events: none; }
.ah { fill: var(--muted); } .ahs { fill: var(--accent); } .ahf { fill: var(--warn); } .ahg { fill: var(--ok); }

.side { overflow: auto; border-left: 1px solid var(--line); background: var(--primary-background-color); padding: 12px 16px 48px; min-height: 0; }
.side h2 { margin: 0; font-size: 18px; font-weight: 500; flex: 1; min-width: 0; }
.side h3 { margin: 18px 0 8px; font-size: 14px; font-weight: 600; }
.head { display: flex; align-items: center; gap: 8px; margin-bottom: 8px; }
.pill { font-size: 12px; padding: 2px 10px; border-radius: 12px; background: var(--line); color: var(--muted); white-space: nowrap; }
.pill.warmup { background: color-mix(in srgb, var(--warn) 25%, var(--card)); color: var(--primary-text-color); }
.pill.active { background: color-mix(in srgb, #fbc02d 35%, var(--card)); color: var(--primary-text-color); }
.pill.hold { background: color-mix(in srgb, #26a69a 25%, var(--card)); color: var(--primary-text-color); }
.hint { color: var(--muted); font-size: 12.5px; line-height: 1.45; margin: 6px 0; }
small { color: var(--muted); font-size: 12px; }

details { border: 1px solid var(--line); border-radius: 12px; background: var(--card); margin: 10px 0; }
details > summary { cursor: pointer; padding: 12px 14px; font-weight: 600; list-style: none; display: flex; align-items: center; gap: 8px; min-height: 44px; }
details > summary::-webkit-details-marker { display: none; }
details > summary::before { content: "▸"; color: var(--muted); transition: transform .15s; }
details[open] > summary::before { transform: rotate(90deg); }
details > .body { padding: 0 14px 14px; }

.field { display: flex; flex-direction: column; gap: 4px; margin: 10px 0; }
.field .lbl { font-size: 12.5px; color: var(--muted); }
.check { display: flex; align-items: flex-start; gap: 10px; margin: 8px 0; cursor: pointer; line-height: 1.35; min-height: 28px; }
.check input { width: 20px; height: 20px; margin: 0; flex: none; accent-color: var(--accent); }
.check small { display: block; }
.grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 0 12px; }
.row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.actions { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 14px; }
.warnings { border: 1px solid var(--warn); background: color-mix(in srgb, var(--warn) 12%, var(--card)); border-radius: 12px; padding: 8px 14px; margin: 10px 0; }
.warnings p { margin: 4px 0; }
.ent { display: flex; align-items: center; gap: 8px; }
.ent .check { flex: 1; min-width: 0; margin: 4px 0; }
.ent small { word-break: break-all; }
.chips { display: flex; flex-wrap: wrap; gap: 6px; margin: 6px 0; }
.chips button { border-radius: 16px; padding: 4px 12px; min-height: 32px; }

.timeline { position: relative; height: 34px; border-radius: 8px; overflow: hidden; background: var(--line); margin-top: 6px; }
.timeline .seg { position: absolute; top: 0; bottom: 0; display: grid; place-items: center; font-size: 12px; overflow: hidden; white-space: nowrap;
  background: hsl(var(--hue) 60% 62% / .55); border-right: 1px solid var(--card); cursor: pointer; }
.timeline .seg.sel { background: hsl(var(--hue) 65% 55% / .95); color: #fff; font-weight: 600; }
.timeline .now { position: absolute; top: 0; bottom: 0; width: 2px; background: var(--primary-text-color); pointer-events: none; }
.ticks { position: relative; height: 16px; font-size: 11px; color: var(--muted); }
.ticks span { position: absolute; transform: translateX(-50%); }
.ticks span:first-child { transform: none; } .ticks span:last-child { transform: translateX(-100%); }
.tabs { display: flex; flex-wrap: wrap; gap: 6px; margin: 10px 0; }
.tabs button { border-radius: 16px; padding: 4px 12px; min-height: 34px; }
.tabs button.sel { background: var(--accent); border-color: var(--accent); color: var(--text-primary-color, #fff); }
.tabs button i { display: inline-block; width: 9px; height: 9px; border-radius: 50%; margin-right: 6px; background: hsl(var(--hue) 65% 55%); }

.light { border: 1px solid var(--line); border-radius: 10px; padding: 8px 12px; margin: 8px 0; background: var(--primary-background-color); }
.light .title { display: flex; justify-content: space-between; gap: 8px; align-items: baseline; }
.light .title b { font-weight: 600; }
.light .opts { margin-top: 6px; }
.sliderrow { display: grid; grid-template-columns: 1fr 64px; gap: 10px; align-items: center; }
.sliderrow output { text-align: right; color: var(--muted); }
.copybox { border: 1px dashed var(--line); border-radius: 10px; padding: 8px 12px; margin-top: 12px; }

.log { list-style: none; margin: 0; padding: 0; max-height: 320px; overflow: auto; }
.log li { display: grid; grid-template-columns: 64px 1fr; gap: 8px; padding: 6px 0; border-bottom: 1px solid var(--line); font-size: 13px; }
.log li time { color: var(--muted); font-variant-numeric: tabular-nums; }
.toast { position: fixed; left: 50%; bottom: 24px; transform: translateX(-50%); background: #323232; color: #fff; padding: 10px 18px; border-radius: 8px;
  z-index: 10; max-width: calc(100vw - 32px); box-shadow: 0 2px 8px rgba(0,0,0,.35); }
.toast.error { background: var(--error-color, #c62828); }
.toast[hidden] { display: none; }

@media (max-width: 800px) {
  .bar { padding: 6px 12px; gap: 6px; }
  .bar h1 { font-size: 18px; flex: 1 1 auto; }
  .bar .floor { flex: 1 1 auto; order: 5; }
  .bar .floor select { flex: 1; min-width: 0; }
  .app { height: auto; min-height: 100%; }
  .main { display: flex; flex-direction: column; }
  .canvas { height: 46vh; min-height: 280px; flex: none; border-bottom: 1px solid var(--line); }
  .side { border-left: 0; overflow: visible; padding: 12px 12px 72px; }
  .legend { display: none; }
  input[type=text], input[type=number], input[type=time], select, button { min-height: 44px; font-size: 16px; }
  .zoom button { width: 44px; height: 44px; }
  .grid2 { grid-template-columns: 1fr; }
}

.info { background: none; border: 0; padding: 0 4px; margin-left: 4px; min-height: 0; cursor: pointer; color: var(--accent); font-size: 14px; }
.help { display: block; margin-top: 4px; line-height: 1.4; }
.help[hidden] { display: none; }
.grow { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 4px; }
.card-row { border: 1px solid var(--line); border-radius: 10px; padding: 8px 10px; margin: 8px 0; }
.overview { display: flex; flex-direction: column; gap: 8px; }
.ov { display: flex; flex-direction: column; gap: 4px; text-align: left; width: 100%; padding: 10px 12px; height: auto; }
.ov-top, .ov-mid { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.ov-top .pill { margin-left: auto; }
.ov-last { overflow-wrap: anywhere; }
.overlay { position: fixed; inset: 0; background: rgba(0,0,0,.45); display: flex; align-items: center; justify-content: center; z-index: 20; padding: 16px; }
.dialog { background: var(--card); color: var(--primary-text-color); border-radius: 14px; padding: 18px; max-width: 560px; width: 100%; max-height: 80vh; overflow: auto; }
.dialog h2 { margin: 0 0 8px; font-size: 18px; font-weight: 500; }
.issues { list-style: none; margin: 6px 0 12px; padding: 0; display: flex; flex-direction: column; gap: 8px; }
.issues li { display: flex; gap: 10px; align-items: flex-start; justify-content: space-between; border: 1px solid var(--line); border-radius: 10px; padding: 8px 10px; }

.sunbar { position: relative; height: 28px; border-radius: 8px; background: #222; margin: 6px 0 0; overflow: hidden; }
.sunbar .now { position: absolute; top: 0; bottom: 0; width: 2px; background: var(--primary-text-color); }
.swatch { display: inline-block; width: 28px; height: 28px; border-radius: 50%; border: 1px solid var(--line); flex: none; }

.seg2 { display: flex; border: 1px solid var(--line); border-radius: 10px; overflow: hidden; margin: 8px 0; }
.seg2 button { flex: 1; border: 0; border-radius: 0; background: var(--card); min-height: 36px; }
.seg2 button.sel { background: var(--accent); color: #fff; }
.period { border-left: 3px solid var(--line); padding-left: 10px; margin: 6px 0; }
.preview-row { padding: 4px 0; }
.preview-row small { display: block; }
`;
