/* Asset slots overlay: development only, no dependencies.
 *
 * Shows watermarked Envato previews in place of a page's own images. Click a slot to open its strip
 * (Images, Position, Colour, Scrim, Effects, Compare, Lock, Envato). Loaded from the local helper
 * (slots.py serve) by a script tag that exists only in development. It never runs off localhost,
 * never copies a preview (the browser loads each one straight from Envato's host), and writes only
 * through the helper. Live link: any image that is not a slot gets a "Find options" chip, and a slot's
 * Images drawer a "Find more" field. Both send a request to the helper, which a Claude session
 * listening with `slots.py wait` answers; the overlay shows its progress and picks up the results. All CSS is scoped under the asp- prefix. Data from the slot file reaches the page
 * only through textContent and attributes, never as markup.
 *
 * The slots panel: a slim tab on the left edge opens a 360 px drawer (Slots, Activity, License) that pushes the page right
 * by moving html's left margin, frame for frame with the drawer. See the comment above the panel's code. On a phone it is a
 * bottom sheet that does not push. Everything it changes on the page is put back when it closes or on asp-teardown.
 *
 * The License tab lists every locked, accepted or licensed slot with a status that is only ever what really happened (Ready, Opened,
 * Downloaded, In place). Open only opens the item's Envato page in a new tab; the helper swaps in the file the person downloaded. This
 * script never fetches anything from Envato.
 */
(function () {
  'use strict';
  var host = location.hostname;
  if (host !== 'localhost' && host !== '127.0.0.1') return;
  var me = document.currentScript;
  if (!me || !me.src) return;
  var BASE = new URL(me.src).origin;
  var NS = 'http://www.w3.org/2000/svg';

  /* everything the overlay holds on the page (listeners on window, document, page elements and media queries, timers,
     observers, fetches) is recorded here so teardown can let go of all of it and a fresh load starts clean */
  var OFF = [], TMR = {}, OBS = [], down = false, ABORT = window.AbortController ? new AbortController() : null;
  function on(target, type, fn, opts) { target.addEventListener(type, fn, opts); OFF.push([target, type, fn, opts]); }
  var setTimeout = function (fn, ms) {
    if (down) return 0;
    var id = window.setTimeout(function () { delete TMR[id]; fn(); }, ms);
    TMR[id] = 't';
    return id;
  };
  var setInterval = function (fn, ms) { if (down) return 0; var id = window.setInterval(fn, ms); TMR[id] = 'i'; return id; };
  var clearTimeout = function (id) { delete TMR[id]; window.clearTimeout(id); };
  var clearInterval = function (id) { delete TMR[id]; window.clearInterval(id); };
  var fetch = function (url, o) { o = o || {}; if (ABORT && !o.signal) o.signal = ABORT.signal; return window.fetch(url, o); };
  function releasePage() {
    down = true;
    OFF.splice(0).forEach(function (r) { r[0].removeEventListener(r[1], r[2], r[3]); });
    Object.keys(TMR).forEach(function (id) { if (TMR[id] === 'i') window.clearInterval(+id); else window.clearTimeout(+id); });
    TMR = {};
    OBS.splice(0).forEach(function (o) { o.disconnect(); });
    if (ABORT) ABORT.abort();
  }

  var slots = {};          // id -> slot as the helper has it
  var E = {};              // id -> entry on this page {el, id, kind, mbox, hud, img, t}
  var seen = new WeakSet();
  var active = null, tool = null, compare = false, leaveTimer = 0;
  var gen = 0, endTimer = 0, endHandler = null, leaving = 0;   // leaving: the gen of a tool switch whose old pane is still fading or whose drawer is closing
  var saveTimer = 0, pending = {};
  var SW = [['#23272E', 'Charcoal'], ['#1B1E23', 'Warm dark'], ['#C1B065', 'Gold'], ['#98873D', 'Gold edge'], ['#FFFFFF', 'White'], ['#EFF0F2', 'Surface']];
  var HEXRE = /^#[0-9A-Fa-f]{6}$/;
  var DEF = { fit: 'cover', zoom: 100, flip: false, radius: 0, focus: { x: 50, y: 50 },
    mono: false, sat: 100, bright: 100, contrast: 100, warmth: 0, tone: 'none', tint: '#C1B065', tintStrength: 40, duoS: '#23272E', duoH: '#C1B065',
    scrimOn: false, scrimAngle: 180, scrimStrength: 60, scrimReach: 60, opacity: 100, blur: 0, vignette: 0 };
  var KEYS = {
    position: ['fit', 'zoom', 'flip', 'radius', 'focus'],
    colour: ['mono', 'sat', 'bright', 'contrast', 'warmth', 'tone', 'tint', 'tintStrength', 'duoS', 'duoH'],
    scrim: ['scrimOn', 'scrimAngle', 'scrimStrength', 'scrimReach'],
    effects: ['opacity', 'blur', 'vignette']
  };
  var TOOL_NAMES = { images: 'Images', search: 'Search', position: 'Position', colour: 'Colour', scrim: 'Scrim', effects: 'Effects' };
  var EASE_OUT = 'cubic-bezier(0.23, 1, 0.32, 1)', EASE_DRAWER = 'cubic-bezier(0.32, 0.72, 0, 1)';
  var DUR = { open: 220, close: 200, swap: 240, resize: 200, out: 80, item: 140, stagger: 20 };
  var DRW = { open: 280, close: 240, swap: 200, fadeOut: 120, fadeIn: 180, row: 160, stagger: 30 };   // the side panel
  var DW = 360;            // the side panel's width, and how far it pushes the page
  var html = document.documentElement;
  var clone = function (o) { return JSON.parse(JSON.stringify(o)); };

  /* ---------- the look: the slot file's look and crop, as the flat model the controls use ---------- */
  function pickv(v, d) { return v === undefined || v === null ? d : v; }
  function fromSlot(s) {
    var L = s.look || {}, tn = L.tone || {}, sc = L.scrim || {}, ef = L.effects || {}, c = s.crop || {};
    return {
      fit: L.fit === 'fit' ? 'contain' : 'cover', zoom: Math.round(pickv(c.zoom, 1) * 100), flip: !!L.flip, radius: pickv(L.radius, 0),
      focus: { x: pickv(c.x, 50), y: pickv(c.y, 50) },
      mono: !!L.bw, sat: pickv(L.saturation, 100), bright: pickv(L.brightness, 100), contrast: pickv(L.contrast, 100), warmth: pickv(L.warmth, 0),
      tone: tn.mode === 'duotone' ? 'duo' : (tn.mode || 'none'), tint: pickv(tn.tint, DEF.tint), tintStrength: pickv(tn.strength, DEF.tintStrength),
      duoS: pickv(tn.shadows, DEF.duoS), duoH: pickv(tn.highlights, DEF.duoH),
      scrimOn: !!sc.on, scrimAngle: pickv(sc.angle, DEF.scrimAngle), scrimStrength: pickv(sc.strength, DEF.scrimStrength), scrimReach: pickv(sc.reach, DEF.scrimReach),
      opacity: pickv(ef.opacity, 100), blur: pickv(ef.blur, 0), vignette: pickv(ef.vignette, 0)
    };
  }
  function toLook(t) {
    return { fit: t.fit === 'contain' ? 'fit' : 'fill', flip: !!t.flip, radius: t.radius, bw: !!t.mono,
      saturation: t.sat, brightness: t.bright, contrast: t.contrast, warmth: t.warmth,
      tone: { mode: t.tone === 'duo' ? 'duotone' : t.tone, tint: t.tint, strength: t.tintStrength, shadows: t.duoS, highlights: t.duoH },
      scrim: { on: !!t.scrimOn, angle: t.scrimAngle, strength: t.scrimStrength, reach: t.scrimReach },
      effects: { opacity: t.opacity, blur: t.blur, vignette: t.vignette } };
  }

  /* ---------- styles ---------- */
  var css = [
    '.asp-slot{outline:2px solid transparent;outline-offset:3px;transition:outline-color .15s ease}',
    '@media (hover:hover) and (pointer:fine){.asp-slot:hover{outline-color:rgba(46,125,230,.45)}}',
    '.asp-slot:focus-visible{outline:2px solid #2E7DE6;outline-offset:3px}',
    '[data-asp-fk]:focus-visible{outline:2px solid #EEF1F5;outline-offset:2px;box-shadow:0 0 0 4px rgba(27,30,35,.9)}',
    '.asp-slot.asp-sel{outline:2px solid #2E7DE6;outline-offset:3px}',
    '.asp-slot.asp-sel.asp-locked{outline-color:#B3A35C}',
    '.asp-bgk{isolation:isolate}',
    '.asp-mbox{position:absolute;overflow:hidden;pointer-events:none;z-index:0}',
    '.asp-bgk > .asp-mbox{inset:0;z-index:-1}',
    '.asp-mbox > img{width:100%;height:100%;display:block;object-fit:cover}',
    '.asp-l{position:absolute;inset:0;pointer-events:none}',
    '.asp-hud{position:absolute;pointer-events:none;z-index:3}',
    '.asp-bgk > .asp-hud{inset:0}',
    '.asp-pos,.asp-pos *{cursor:crosshair!important}',
    '.asp-puck{position:absolute;z-index:2;width:28px;height:28px;margin:-14px 0 0 -14px;border-radius:50%;border:1.5px solid #fff;box-shadow:0 0 0 1px rgba(0,0,0,.45),0 2px 8px rgba(0,0,0,.35),inset 0 0 0 1px rgba(0,0,0,.25);pointer-events:none;opacity:0;transform:scale(.85);transition:opacity 140ms ease-out,transform 180ms cubic-bezier(0.23,1,0.32,1)}',
    '.asp-puck::before,.asp-puck::after{content:"";position:absolute;left:50%;top:50%;background:#fff;box-shadow:0 0 0 .5px rgba(0,0,0,.35)}',
    '.asp-puck::before{width:10px;height:1.5px;margin:-.75px 0 0 -5px}',
    '.asp-puck::after{width:1.5px;height:10px;margin:-5px 0 0 -.75px}',
    '.asp-hud.asp-pos .asp-puck{opacity:1;transform:scale(1)}',
    '.asp-hud.asp-pos .asp-puck.asp-drag{transform:scale(1.12)}',
    '.asp-orig{position:absolute;left:10px;top:10px;z-index:3;padding:4px 8px;border-radius:999px;background:rgba(27,30,35,.86);color:#EEF1F5;font:600 11px/1 system-ui,-apple-system,"Segoe UI",sans-serif;letter-spacing:.02em;box-shadow:0 0 0 1px rgba(238,241,245,.14);pointer-events:none;opacity:0;transition:opacity 140ms ease-out}',
    '.asp-hud.asp-compare .asp-orig{opacity:1}',
    '.asp-hud.asp-compare .asp-puck{opacity:0!important}',
    '.asp-mbox.asp-compare > img{filter:none!important;transform:none!important;object-fit:cover!important;object-position:50% 50%!important}',
    '.asp-mbox.asp-compare{opacity:1!important;clip-path:none!important}',
    '.asp-mbox.asp-compare .asp-l{display:none!important}',
    '@media (prefers-reduced-motion:reduce){.asp-puck{transition:opacity 120ms linear;transform:none!important}}',
    '@media (max-width:640px){body.asp-sheet-open::after{content:"";display:block;height:75vh}}',

    '#asp-root{--bg:#1B1E23;--ink:#EEF1F5;--ink2:#C3C8D0;--mute:#9BA1AA;--hair:rgba(238,241,245,.08);--line:rgba(238,241,245,.12);--fill:rgba(238,241,245,.05);--hov:rgba(238,241,245,.07);--on:rgba(238,241,245,.13);--gold:#C1B065;--focus:#7DB8FF;--ease-out:cubic-bezier(0.23,1,0.32,1);--ease-drawer:cubic-bezier(0.32,0.72,0,1);position:absolute;top:0;left:0;width:0;height:0;z-index:2147483000;font-family:system-ui,-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;font-size:12px;line-height:1.35;color:var(--ink);text-align:left;letter-spacing:normal;-webkit-font-smoothing:antialiased}',
    '#asp-root *,#asp-root *::before,#asp-root *::after{box-sizing:border-box}',
    '#asp-root button,#asp-root a,#asp-root input{font:inherit;color:inherit;margin:0;-webkit-tap-highlight-color:transparent}',
    '#asp-root button{border:0;background:transparent;padding:0;cursor:pointer}',
    '#asp-root :focus{outline:none}',
    '#asp-root :focus-visible{outline:2px solid var(--focus);outline-offset:1px}',
    '#asp-root [hidden]{display:none!important}',
    '#asp-root svg{width:18px;height:18px;flex:none;fill:none;stroke:currentColor;stroke-width:1.5;stroke-linecap:round;stroke-linejoin:round}',
    '#asp-root .asp-defs{position:absolute;width:0;height:0;overflow:hidden}',
    '#asp-root .asp-strip{position:absolute;z-index:2;width:min(368px,calc(100vw - 24px));opacity:0;transform:translateY(-4px);transition:opacity 160ms var(--ease-out),transform 200ms var(--ease-out),width 220ms var(--ease-drawer)}',
    '#asp-root .asp-strip[data-state="open"]{opacity:1;transform:none}',
    '#asp-root .asp-strip[data-slide="1"]{transition:opacity 160ms var(--ease-out),transform 200ms var(--ease-out),width 220ms var(--ease-drawer),left 220ms var(--ease-drawer)}',
    '#asp-root .asp-strip[data-state="leave"]{transition-duration:120ms,120ms}',
    '#asp-root .asp-panel{display:flex;flex-direction:column;background:var(--bg);border:1px solid rgba(238,241,245,.1);border-radius:12px;box-shadow:0 1px 2px rgba(0,0,0,.2),0 8px 20px -6px rgba(0,0,0,.32),0 24px 48px -18px rgba(0,0,0,.4)}',
    '#asp-root .asp-row{display:flex;align-items:center;gap:2px;padding:5px}',
    '#asp-root .asp-b{position:relative;display:inline-flex;align-items:center;justify-content:center;flex:none;width:30px;height:30px;border-radius:8px;color:var(--ink2);transition:background-color 120ms ease,color 120ms ease,transform 120ms var(--ease-out)}',
    '#asp-root .asp-b:active{transform:scale(.94)}',
    '#asp-root .asp-b[aria-pressed="true"],#asp-root .asp-b[aria-expanded="true"]{background:var(--on);color:#fff}',
    '#asp-root .asp-sep{flex:none;width:1px;height:16px;margin:0 4px;background:var(--line)}',
    '#asp-root .asp-mw{display:none;position:relative;flex:none}',
    '#asp-root .asp-menu{position:absolute;right:0;bottom:calc(100% + 8px);z-index:3;min-width:176px;padding:4px;border-radius:10px;background:#262A31;border:1px solid var(--line);box-shadow:0 8px 24px rgba(0,0,0,.4);opacity:0;visibility:hidden;transform:translateY(4px) scale(.97);transform-origin:100% 100%;transition:opacity 120ms ease,transform 160ms var(--ease-out),visibility 0s linear 160ms}',
    '#asp-root .asp-menu[data-open="1"]{opacity:1;visibility:visible;transform:none;transition-delay:0s}',
    '#asp-root .asp-mi{display:flex;align-items:center;gap:10px;width:100%;height:40px;padding:0 10px;border-radius:7px;color:var(--ink2);font-size:13px;text-align:left;transition:background-color 120ms ease,color 120ms ease}',
    '#asp-root .asp-mi svg{flex:none;width:20px;height:20px}',
    '#asp-root .asp-mi:hover,#asp-root .asp-mi:focus-visible{background:var(--hov);color:var(--ink)}',
    '#asp-root .asp-mi[aria-checked="true"]{color:#fff}',
    '#asp-root .asp-mt{flex:1}',
    '#asp-root .asp-ms{color:var(--mute);font-size:11px}',
    '#asp-root .asp-mi[aria-checked="true"] .asp-cmpfill{opacity:.6}',
    '#asp-root .asp-mi[data-act="lock"][aria-checked="true"] .asp-lkb{fill-opacity:1}',
    '#asp-root .asp-mi[data-act="lock"][aria-checked="false"] .asp-shk{transform:translate(2.5px,-1.5px) rotate(14deg);transform-origin:15.75px 10.75px}',
    '@media (prefers-reduced-motion:reduce){#asp-root .asp-menu{transition:opacity 120ms linear,visibility 0s linear 120ms;transform:none}}',
    '#asp-root .asp-cmpfill{fill:currentColor;stroke:none;opacity:0;transition:opacity 140ms ease}',
    '#asp-root [data-act="compare"][aria-pressed="true"] .asp-cmpfill{opacity:.6}',
    '#asp-root .asp-lkb{fill:currentColor;fill-opacity:0;transition:fill-opacity 140ms ease}',
    '#asp-root [data-act="lock"][aria-pressed="true"] .asp-lkb{fill-opacity:1}',
    '#asp-root .asp-shk{transition:transform 180ms var(--ease-out)}',
    '#asp-root [data-act="lock"][aria-pressed="false"] .asp-shk{transform:translate(2.5px,-1.5px) rotate(14deg);transform-origin:15.75px 10.75px}',
    '#asp-root .asp-env{position:relative;display:inline-flex;align-items:center;gap:3px;flex:none;height:24px;margin-left:auto;padding:0 6px 0 9px;border-radius:999px;background:var(--gold);color:#1B1E23;font-size:12px;font-weight:600;line-height:1;text-decoration:none;white-space:nowrap;transition:background-color 120ms ease,transform 120ms var(--ease-out),padding 0s}',
    '#asp-root .asp-env svg{width:14px;height:14px;stroke-width:1.75;transition:transform 160ms var(--ease-out)}',
    '#asp-root .asp-env:active{transform:scale(.96)}',
    '#asp-root .asp-env .asp-dot{display:none;width:5px;height:5px;margin-right:2px;border-radius:50%;background:#1B1E23}',
    '#asp-root .asp-env[data-dl="1"]{padding-left:7px}',
    '#asp-root .asp-env[data-dl="1"] .asp-dot{display:block;animation:asp-pulse 1.4s ease-in-out infinite}',
    '@keyframes asp-pulse{50%{opacity:.35}}',
    '#asp-root .asp-tip{position:fixed;z-index:5;pointer-events:none;max-width:232px;padding:5px 8px;border-radius:6px;background:#EEF1F5;color:#1B1E23;font-size:12px;font-weight:500;line-height:1.35;white-space:nowrap;opacity:0;transform:translateY(2px);transition:opacity 125ms ease-out,transform 125ms var(--ease-out);box-shadow:0 4px 12px rgba(0,0,0,.25)}',
    '#asp-root .asp-tip.asp-wrap{white-space:normal}',
    '#asp-root .asp-tip.asp-on{opacity:1;transform:none}',
    '#asp-root .asp-tip.asp-instant{transition:none}',
    '@media (prefers-reduced-motion:reduce){#asp-root .asp-tip{transition:none;transform:none}}',
    '#asp-root .asp-ibl{display:none}',
    '#asp-root .asp-info{position:relative;display:inline-flex;align-items:center;justify-content:center;flex:none;width:18px;height:18px;border-radius:50%;color:var(--mute);transition:color 120ms ease}',
    '#asp-root .asp-info svg{width:14px;height:14px}',
    '#asp-root .asp-info::after{content:"";position:absolute;inset:-7px}',
    '#asp-root .asp-rst svg{width:15px;height:15px}',
    '#asp-root .asp-g.asp-gr{grid-template-columns:repeat(3,minmax(0,1fr)) auto}',
    '#asp-root .asp-gr > .asp-rst{align-self:end;margin-bottom:-4px}',
    '.asp-pvh{position:absolute;pointer-events:none;z-index:3}',
    '.asp-bgk > .asp-pvh{inset:0}',
    '.asp-pv{position:absolute;right:8px;bottom:8px;padding:3px 7px;border-radius:999px;background:rgba(27,30,35,.6);color:#C3C8D0;font:500 10.5px/1 system-ui,-apple-system,"Segoe UI",sans-serif;letter-spacing:.02em;box-shadow:0 0 0 1px rgba(238,241,245,.1);pointer-events:auto;cursor:default;transition:opacity 140ms ease-out}',
    '.asp-pvh.asp-pos .asp-pv{pointer-events:none}',
    '.asp-pvh.asp-compare .asp-pv{opacity:0;pointer-events:none}',
    '#asp-root .asp-exp{height:0;overflow:hidden;display:flow-root;visibility:hidden}',
    '#asp-root .asp-exp-in{padding:10px 12px 12px;border-top:1px solid var(--hair)}',
    '#asp-root .asp-g{display:grid;grid-template-columns:repeat(var(--c,2),minmax(0,1fr));gap:10px 16px}',
    '#asp-root .asp-c{min-width:0}',
    '#asp-root .asp-ch{display:flex;align-items:baseline;justify-content:space-between;gap:8px;font-size:12px;line-height:16px;color:var(--mute)}',
    '#asp-root .asp-ch output{color:var(--ink2);font-variant-numeric:tabular-nums;text-align:right}',
    '@media (max-width:640px){#asp-root .asp-ch{flex-direction:column;align-items:flex-start;justify-content:flex-start;gap:0}#asp-root .asp-ch output{text-align:left}}',
    '#asp-root .asp-line{display:flex;align-items:center;gap:8px;min-height:24px}',
    '#asp-root .asp-line + .asp-line,#asp-root .asp-g + .asp-line,#asp-root .asp-line + .asp-g,#asp-root .asp-line + .asp-c,#asp-root .asp-sec{margin-top:10px}',
    '#asp-root .asp-sec > .asp-line + .asp-line,#asp-root .asp-sec > .asp-line + .asp-c{margin-top:8px}',
    '#asp-root .asp-lb{flex:none;min-width:64px;color:var(--mute)}',
    '#asp-root .asp-grow{flex:1}',
    '#asp-root input[type="range"]{--p:50%;-webkit-appearance:none;appearance:none;display:block;width:100%;height:18px;margin:0;padding:0;background:transparent;cursor:pointer}',
    '#asp-root input[type="range"]::-webkit-slider-runnable-track{height:2px;border-radius:1px;background:linear-gradient(to right,rgba(238,241,245,.7) var(--p),rgba(238,241,245,.14) var(--p))}',
    '#asp-root input[type="range"]::-webkit-slider-thumb{-webkit-appearance:none;width:12px;height:12px;margin-top:-5px;border:0;border-radius:50%;background:#EEF1F5;box-shadow:0 0 0 2px var(--bg),0 1px 2px rgba(0,0,0,.5);transition:transform 120ms var(--ease-out)}',
    '#asp-root input[type="range"]:active::-webkit-slider-thumb{transform:scale(1.15)}',
    '#asp-root input[type="range"]::-moz-range-track{height:2px;border-radius:1px;background:rgba(238,241,245,.14)}',
    '#asp-root input[type="range"]::-moz-range-progress{height:2px;border-radius:1px;background:rgba(238,241,245,.7)}',
    '#asp-root input[type="range"]::-moz-range-thumb{width:12px;height:12px;border:0;border-radius:50%;background:#EEF1F5;box-shadow:0 0 0 2px var(--bg)}',
    '#asp-root input[type="range"]:focus-visible{outline-offset:0;border-radius:4px}',
    '#asp-root input[type="range"]:disabled{opacity:.35;cursor:not-allowed}',
    '#asp-root .asp-seg{display:inline-flex;gap:2px;padding:2px;border-radius:7px;background:var(--fill);box-shadow:inset 0 0 0 1px var(--hair)}',
    '#asp-root .asp-seg button{height:22px;padding:0 9px;border-radius:5px;color:var(--ink2);font-size:12px;font-weight:500;white-space:nowrap;transition:background-color 120ms ease,color 120ms ease}',
    '#asp-root .asp-seg button[aria-pressed="true"],#asp-root .asp-seg button[aria-checked="true"]{background:rgba(238,241,245,.16);color:#fff}',
    '#asp-root .asp-swi{display:flex;align-items:center;justify-content:space-between;gap:8px;width:100%;min-height:24px;color:var(--ink2);font-size:12px;border-radius:6px}',
    '#asp-root .asp-trk{position:relative;flex:none;width:26px;height:16px;border-radius:999px;background:rgba(238,241,245,.18);transition:background-color 160ms ease}',
    '#asp-root .asp-trk::after{content:"";position:absolute;left:2px;top:2px;width:12px;height:12px;border-radius:50%;background:#EEF1F5;box-shadow:0 1px 2px rgba(0,0,0,.4);transition:transform 180ms var(--ease-out),background-color 160ms ease}',
    '#asp-root .asp-swi[aria-checked="true"] .asp-trk{background:#EEF1F5}',
    '#asp-root .asp-swi[aria-checked="true"] .asp-trk::after{transform:translateX(10px);background:#1B1E23}',
    '#asp-root .asp-sws{display:flex;align-items:center;flex-wrap:wrap;gap:7px}',
    '#asp-root .asp-sws button{position:relative;width:18px;height:18px;border-radius:50%;box-shadow:inset 0 0 0 1px rgba(238,241,245,.25);transition:box-shadow 120ms ease,transform 120ms var(--ease-out)}',
    '#asp-root .asp-sws button::after{content:"";position:absolute;inset:-4px}',
    '#asp-root .asp-sws button:active{transform:scale(.9)}',
    '#asp-root .asp-sws button[aria-pressed="true"]{box-shadow:inset 0 0 0 1px rgba(238,241,245,.25),0 0 0 2px var(--bg),0 0 0 3.25px #EEF1F5}',
    '#asp-root .asp-ib{display:inline-flex;align-items:center;justify-content:center;flex:none;width:26px;height:26px;border-radius:7px;color:var(--ink2);transition:background-color 120ms ease,color 120ms ease,transform 120ms var(--ease-out)}',
    '#asp-root .asp-ib svg{width:16px;height:16px}',
    '#asp-root .asp-ib:active:not(:disabled){transform:scale(.92)}',
    '#asp-root .asp-ib[aria-pressed="true"]{background:var(--on);color:#fff}',
    '#asp-root .asp-ib:disabled{opacity:.3;cursor:not-allowed}',
    '#asp-root .asp-tx{height:24px;padding:0 7px;border-radius:6px;color:var(--ink2);font-size:12px;font-weight:500;transition:background-color 120ms ease,color 120ms ease}',
    '#asp-root .asp-tx[aria-pressed="true"]{background:var(--on);color:#fff}',
    '#asp-root .asp-foot{display:flex;align-items:center;justify-content:space-between;gap:8px;margin:10px -4px 0 0;padding-top:8px;border-top:1px solid var(--hair);color:var(--mute)}',
    '#asp-root .asp-foot > span{display:inline-flex;align-items:center;min-width:0}',
    '#asp-root .asp-hd{margin-bottom:8px}',
    '#asp-root .asp-cnt{font-weight:600;font-variant-numeric:tabular-nums}',
    '#asp-root .asp-seg .asp-nm{margin-left:4px;color:var(--mute);font-variant-numeric:tabular-nums}',
    '#asp-root .asp-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;max-height:clamp(132px,calc(100vh - 300px),272px);margin:-3px;padding:3px;overflow-y:auto;overscroll-behavior:contain;scrollbar-width:thin;scrollbar-color:rgba(238,241,245,.2) transparent}',
    '#asp-root .asp-tile{position:relative;aspect-ratio:3/2;border-radius:7px}',
    '#asp-root .asp-try{position:absolute;inset:0;display:block;width:100%;border-radius:7px;overflow:hidden;background:#2A2E35;box-shadow:0 0 0 1px rgba(255,255,255,.1);transition:box-shadow 140ms ease,transform 120ms var(--ease-out)}',
    '#asp-root .asp-try img{display:block;width:100%;height:100%;object-fit:cover}',
    '#asp-root .asp-try:active:not(:disabled){transform:scale(.97)}',
    '#asp-root .asp-try:disabled:not([aria-pressed="true"]) img{opacity:.3}',
    '#asp-root .asp-tile[data-on="1"] .asp-try{box-shadow:0 0 0 1.5px var(--bg),0 0 0 3px #EEF1F5}',
    '#asp-root .asp-rsn{position:absolute;left:4px;bottom:4px;max-width:calc(100% - 28px);padding:2px 6px;border-radius:999px;background:rgba(27,30,35,.82);color:#EEF1F5;font-size:10px;font-weight:500;line-height:13px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;pointer-events:none}',
    '#asp-root .asp-onp{position:absolute;right:4px;bottom:4px;display:none;align-items:center;justify-content:center;padding:2px 4px;border-radius:999px;background:#EEF1F5;color:#1B1E23;pointer-events:none}',
    '#asp-root .asp-onp svg{width:11px;height:11px;stroke-width:2}',
    '#asp-root .asp-tile[data-on="1"] .asp-onp{display:inline-flex}',
    '#asp-root .asp-tact{position:absolute;top:4px;display:inline-flex;align-items:center;justify-content:center;width:24px;height:24px;border-radius:7px;background:rgba(27,30,35,.86);color:#EEF1F5;box-shadow:0 0 0 1px rgba(238,241,245,.14);transition:opacity 120ms ease,background-color 120ms ease,color 120ms ease,transform 120ms var(--ease-out)}',
    '#asp-root .asp-tact::after{content:"";position:absolute;inset:-4px}',
    '#asp-root .asp-tact svg{width:14px;height:14px;stroke-width:1.75}',
    '#asp-root .asp-tact:active:not(:disabled){transform:scale(.96)}',
    '#asp-root .asp-tact:disabled{opacity:.4}',
    '#asp-root .asp-pin{right:4px}',
    '#asp-root .asp-pin svg{transition:fill-opacity 140ms ease}',
    '#asp-root .asp-pin[aria-pressed="true"]{background:#EEF1F5;color:#1B1E23}',
    '#asp-root .asp-pin[aria-pressed="true"] svg{fill:currentColor}',
    '#asp-root .asp-x{left:4px;opacity:0}',
    '#asp-root .asp-tile:focus-within .asp-x{opacity:1}',
    '#asp-root .asp-x:disabled{opacity:0}',
    '#asp-root .asp-tile:focus-within .asp-x:disabled,#asp-root .asp-tile:hover .asp-x:disabled{opacity:.4}',
    '#asp-root .asp-empty{grid-column:1/-1;padding:28px 12px;color:var(--mute);text-align:center}',
    '#asp-root .asp-empty b{display:block;margin-bottom:2px;color:var(--ink2);font-weight:500}',
    '#asp-root .asp-rml{gap:2px;margin:2px -4px 0 0;color:var(--mute)}',
    '#asp-root .asp-rmt{min-width:0;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}',
    '#asp-root .asp-rml b{color:var(--ink2);font-weight:500}',
    '#asp-root .asp-rml .asp-tx{display:inline-flex;align-items:center;gap:5px;flex:none}',
    '#asp-root .asp-rml .asp-tx svg{width:14px;height:14px}',
    '#asp-root .asp-rml .asp-tx:disabled{opacity:.4}',
    '#asp-root .asp-kf{display:flex;align-items:center;gap:8px;margin-top:8px;padding-top:10px;border-top:1px solid var(--hair)}',
    '#asp-root .asp-btn{display:inline-flex;align-items:center;justify-content:center;gap:6px;height:28px;padding:0 11px;border-radius:8px;background:var(--fill);box-shadow:inset 0 0 0 1px var(--line);color:var(--ink);font-size:12px;font-weight:600;white-space:nowrap;transition:background-color 120ms ease,box-shadow 120ms ease,transform 120ms var(--ease-out)}',
    '#asp-root .asp-btn svg{width:15px;height:15px}',
    '#asp-root .asp-btn:active:not([aria-disabled="true"]){transform:scale(.96)}',
    '#asp-root .asp-btn[aria-disabled="true"]{opacity:.45;cursor:not-allowed}',
    '#asp-root .asp-btn[aria-expanded="true"]{background:var(--on);box-shadow:inset 0 0 0 1px rgba(238,241,245,.34)}',
    '@media (hover:hover) and (pointer:fine){',
    '#asp-root .asp-tile:hover .asp-x{opacity:1}',
    '#asp-root .asp-tact:hover:not(:disabled){background:#EEF1F5;color:#1B1E23}',
    '#asp-root .asp-btn:hover:not([aria-disabled="true"]){background:var(--hov);box-shadow:inset 0 0 0 1px rgba(238,241,245,.24)}',
    '}',
    '@media (hover:none){#asp-root .asp-x{opacity:1}}',
    '@media (prefers-reduced-motion:reduce){#asp-root .asp-try:active,#asp-root .asp-tact:active,#asp-root .asp-btn:active{transform:none!important}}',
    '@media (max-width:640px){#asp-root .asp-grid{max-height:none}#asp-root .asp-tact{width:28px;height:28px}#asp-root .asp-x{opacity:1}#asp-root .asp-x:disabled{opacity:.4}}',
    '#asp-root .asp-capl{display:flex;align-items:center;gap:8px;height:26px;margin-top:8px}',
    '#asp-root .asp-capt{min-width:0;overflow:hidden;white-space:nowrap;text-overflow:ellipsis;color:var(--ink2)}',
    '#asp-root .asp-capt b{color:var(--ink);font-weight:500}',
    '#asp-root .asp-nav{display:flex;align-items:center;flex:none;margin-right:-4px}',
    '#asp-root .asp-n{min-width:52px;text-align:center;color:var(--ink2);font-variant-numeric:tabular-nums}',
    '#asp-root .asp-scr{display:flex;align-items:center;gap:16px}',
    '#asp-root .asp-dialw{display:flex;flex-direction:column;align-items:center;gap:4px;flex:none}',
    '#asp-root .asp-dial{position:relative;width:52px;height:52px;border-radius:50%;background:var(--fill);box-shadow:inset 0 0 0 1px var(--line);cursor:grab;touch-action:none}',
    '#asp-root .asp-dial:active{cursor:grabbing}',
    '#asp-root .asp-dial:focus-visible{outline-offset:2px}',
    '#asp-root .asp-dial i{position:absolute;left:50%;top:50%;width:1px;height:4px;margin:-2px 0 0 -.5px;background:var(--mute)}',
    '#asp-root .asp-hand{position:absolute;inset:0;pointer-events:none}',
    '#asp-root .asp-hand::before{content:"";position:absolute;left:50%;top:9px;width:1.5px;height:17px;margin-left:-.75px;border-radius:1px;background:rgba(238,241,245,.55)}',
    '#asp-root .asp-hand::after{content:"";position:absolute;left:50%;top:5px;width:8px;height:8px;margin-left:-4px;border-radius:50%;background:#EEF1F5;box-shadow:0 0 0 2px var(--bg)}',
    '#asp-root .asp-deg{color:var(--ink2);font-variant-numeric:tabular-nums}',
    '#asp-root .asp-col{flex:1;min-width:0;display:grid;gap:8px}',
    '#asp-root .asp-off .asp-scr{opacity:.5;transition:opacity 140ms ease}',
    '#asp-root .asp-corner{position:fixed;right:10px;top:10px;padding:4px 8px;border-radius:6px;background:rgba(27,30,35,.88);color:#C3C8D0;font-size:11px;font-weight:500;box-shadow:0 0 0 1px rgba(238,241,245,.08)}',
    '#asp-root .asp-corner[data-bad="1"]{color:#FFD7D7;box-shadow:0 0 0 1px rgba(255,140,140,.5)}',
    '@media (hover:hover) and (pointer:fine){',
    '#asp-root .asp-b:hover:not([aria-pressed="true"]):not([aria-expanded="true"]),#asp-root .asp-ib:hover:not(:disabled):not([aria-pressed="true"]),#asp-root .asp-tx:hover:not([aria-pressed="true"]){background:var(--hov);color:#fff}',
    '#asp-root .asp-seg button:hover:not([aria-pressed="true"]):not([aria-checked="true"]){color:#fff}',
    '#asp-root .asp-env:hover{background:#CBBB72}',
    '#asp-root .asp-env:hover svg{transform:translate(1px,-1px)}',
    '}',
    '@media (prefers-reduced-motion:reduce){',
    '#asp-root .asp-strip,#asp-root .asp-strip[data-state]{transform:none!important;transition:opacity 140ms linear!important}',
    '#asp-root .asp-shk,#asp-root .asp-trk::after{transition:none}',
    '#asp-root .asp-b:active,#asp-root .asp-ib:active,#asp-root .asp-env:active{transform:none!important}',
    '#asp-root .asp-env[data-dl="1"] .asp-dot{animation:none}',
    '}',
    '@media (max-width:640px){',
    '#asp-root .asp-strip{position:fixed;left:0!important;right:0;bottom:0;top:auto!important;width:auto;display:flex;flex-direction:column;opacity:1;background:var(--bg);border-top:1px solid rgba(238,241,245,.1);border-radius:14px 14px 0 0;box-shadow:0 -10px 30px rgba(0,0,0,.3);padding:0 0 env(safe-area-inset-bottom);transform:translateY(100%);transition:transform 260ms var(--ease-drawer)}',
    '#asp-root .asp-strip[data-state="open"]{transform:none}',
    '#asp-root .asp-strip[data-state="leave"]{transition-duration:200ms}',
    '#asp-root .asp-panel{background:transparent;border:0;border-radius:0;box-shadow:none}',
    '#asp-root .asp-exp{order:0}',
    '#asp-root .asp-row{order:1;padding:6px 10px 8px 6px}',
    '#asp-root .asp-b{width:34px;height:34px}',
    '#asp-root .asp-row > [data-act="compare"],#asp-root .asp-row > [data-act="lock"],#asp-root .asp-row > .asp-ds{display:none}',
    '#asp-root .asp-mw{display:block}',
    '#asp-root .asp-env{height:28px;padding:0 8px 0 11px}',
    // Next.js shows a small development button at the bottom left; the sheet floats above it.
    '#asp-root.asp-devgap .asp-strip{bottom:64px;left:8px!important;right:8px;border:1px solid rgba(238,241,245,.1);border-radius:14px;padding-bottom:0}',
    '#asp-root .asp-exp-in{max-height:52vh;overflow-y:auto;overscroll-behavior:contain;padding:12px 14px;border-top:0;border-bottom:1px solid var(--hair)}',
    '#asp-root .asp-rst{width:auto;gap:5px;padding:0 9px}',
    '#asp-root .asp-rst .asp-ibl{display:inline;font-size:12px;font-weight:500}',
    '#asp-root .asp-corner{right:8px;top:8px}',
    '}',
    '#asp-root .asp-lockn{margin:0 0 8px;color:var(--mute)}',
    '@media (min-width:641px){#asp-root .asp-strip[data-wide="1"]{width:min(720px,calc(100vw - 24px))}}',
    '#asp-root{--warn:#E8A15A}',
    '#asp-root .asp-sch{display:grid;grid-template-columns:minmax(0,1fr) 200px;gap:0 20px;width:min(694px,calc(100vw - 50px))}',
    '#asp-root .asp-sform{display:grid;grid-template-columns:76px minmax(0,1fr);gap:12px;align-items:start;min-width:0}',
    '#asp-root .asp-sl{display:flex;align-items:center;min-height:26px;color:var(--mute);line-height:16px}',
    '#asp-root .asp-sl.asp-lf{min-height:32px}',
    '#asp-root .asp-sl.asp-lq{min-height:18px;margin-top:10px}',
    '#asp-root .asp-sl.asp-lp{min-height:22px}',
    '#asp-root .asp-sbr{padding-right:10px}',
    '#asp-root .asp-sin{flex:1;min-width:0;height:30px;border:0;padding:0;background:transparent;font-size:12px;color:var(--ink)}',
    '#asp-root .asp-sin::placeholder{color:var(--mute);opacity:1}',
    '#asp-root .asp-sin:focus-visible{outline:none}',
    '#asp-root .asp-snum{flex:none;color:var(--mute);font-variant-numeric:tabular-nums}',
    '#asp-root .asp-snum[data-over="1"],#asp-root .asp-slen[data-over="1"]{color:var(--warn)}',
    '#asp-root .asp-sel,#asp-root .asp-pks{appearance:none;-webkit-appearance:none;height:26px;max-width:220px;padding:0 24px 0 8px;border:0;border-radius:7px;background:var(--fill) url("data:image/svg+xml,%3Csvg xmlns=\'http://www.w3.org/2000/svg\' viewBox=\'0 0 24 24\' fill=\'none\' stroke=\'%23C3C8D0\' stroke-width=\'1.8\' stroke-linecap=\'round\' stroke-linejoin=\'round\'%3E%3Cpath d=\'m7 10 5 5 5-5\'/%3E%3C/svg%3E") no-repeat right 5px center/14px;box-shadow:inset 0 0 0 1px var(--line);color:var(--ink);font:inherit;font-weight:500;cursor:pointer}',
    '#asp-root .asp-sel option,#asp-root .asp-pks option{background:#22262C;color:#EEF1F5}',
    '#asp-root .asp-sel:disabled,#asp-root .asp-pks:disabled{opacity:.45}',
    '#asp-root .asp-avoid{color:var(--mute);min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}',
    '#asp-root .asp-chips{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}',
    '#asp-root .asp-chips:empty{display:none}',
    '#asp-root .asp-chip{display:inline-flex;align-items:center;height:22px;padding:0 8px;border-radius:6px;background:transparent;box-shadow:inset 0 0 0 1px rgba(238,241,245,.3);color:var(--ink);font-weight:500;white-space:nowrap;max-width:100%;overflow:hidden;text-overflow:ellipsis}',
    '#asp-root .asp-qbox{padding:10px 12px;border-radius:8px;background:var(--fill);box-shadow:inset 0 0 0 1px var(--hair)}',
    '#asp-root .asp-qtx{min-height:18px;font-size:13px;line-height:18px;color:#fff;overflow-wrap:anywhere}',
    '#asp-root .asp-qtx .asp-s{color:var(--ink2);text-decoration:underline dotted rgba(238,241,245,.5);text-underline-offset:3px}',
    '#asp-root .asp-qtx .asp-e{color:var(--warn)}',
    '#asp-root .asp-qtx .asp-hint{color:var(--mute)}',
    '#asp-root .asp-meter{height:2px;margin:9px 0 7px;border-radius:1px;background:rgba(238,241,245,.14);overflow:hidden}',
    '#asp-root .asp-meter i{display:block;height:100%;background:rgba(238,241,245,.7);transform-origin:left;transition:transform 160ms var(--ease-out),background-color 160ms ease}',
    '#asp-root .asp-meter[data-over="1"] i{background:var(--warn)}',
    '#asp-root .asp-leg{display:flex;align-items:center;gap:12px;color:var(--mute);font-size:11px}',
    '#asp-root .asp-leg span{display:inline-flex;align-items:center;gap:5px}',
    '#asp-root .asp-leg em{width:8px;height:8px;border-radius:2px;background:#fff}',
    '#asp-root .asp-leg u{width:12px;height:0;border-top:1px dotted var(--ink2)}',
    '#asp-root .asp-slen{font-variant-numeric:tabular-nums}',
    '#asp-root .asp-swarn{margin-top:6px;color:var(--warn);font-size:11px}',
    '#asp-root .asp-crit{display:contents}',
    '#asp-root .asp-pills{display:flex;flex-wrap:wrap;gap:6px;min-width:0}',
    '#asp-root .asp-pill{display:inline-flex;align-items:center;height:22px;padding:0 9px;border-radius:999px;background:transparent;box-shadow:inset 0 0 0 1px rgba(238,241,245,.2);color:var(--ink2);font-size:12px;font-weight:500;white-space:nowrap;transition:background-color 120ms ease,color 120ms ease,box-shadow 120ms ease}',
    '#asp-root .asp-pill[aria-pressed="true"]{background:rgba(238,241,245,.16);box-shadow:inset 0 0 0 1px rgba(238,241,245,.4);color:#fff}',
    '#asp-root .asp-pill:disabled{opacity:.4}',
    '#asp-root .asp-cnote{padding-top:3px;color:var(--mute);line-height:16px}',
    '@media (hover:hover) and (pointer:fine){#asp-root .asp-pill:hover:not([aria-pressed="true"]):not(:disabled){color:#fff}}',
    '#asp-root .asp-sside{display:flex;flex-direction:column;gap:8px;padding-left:20px;border-left:1px solid var(--hair);min-width:0}',
    '#asp-root .asp-sside .asp-btn{width:100%;height:32px}',
    '#asp-root .asp-sside .asp-btn[hidden]{display:none}',
    '#asp-root .asp-btn.asp-pri{background:#EEF1F5;color:#1B1E23;box-shadow:none}',
    '#asp-root .asp-hist{display:flex;flex-direction:column;gap:4px;margin-top:6px;min-width:0}',
    '#asp-root .asp-hist[hidden]{display:none}',
    '#asp-root .asp-hh{min-height:0;padding-top:0}',
    '#asp-root .asp-hl{display:flex;flex-direction:column;gap:2px;max-height:132px;overflow-y:auto}',
    '#asp-root .asp-he{display:flex;flex-direction:column;align-items:flex-start;gap:1px;width:100%;min-width:0;padding:5px 8px;border-radius:7px;background:transparent;text-align:left;color:var(--ink);transition:background-color 120ms ease}',
    '#asp-root .asp-he:disabled{opacity:.45;cursor:not-allowed}',
    '#asp-root .asp-he:hover:not(:disabled){background:var(--hov)}',
    '#asp-root .asp-hq{display:block;width:100%;overflow:hidden;white-space:nowrap;text-overflow:ellipsis;font-size:12px;font-weight:600}',
    '#asp-root .asp-hm{display:block;color:var(--mute);font-size:11px}',
    '#asp-root .asp-snote{margin:auto 0 0;padding-top:8px;color:var(--mute);font-size:11px;line-height:1.4}',
    '@media (hover:hover) and (pointer:fine){#asp-root .asp-btn.asp-pri:hover:not([aria-disabled="true"]){background:#fff}}',
    '@media (max-width:640px){#asp-root .asp-sch{width:auto;grid-template-columns:minmax(0,1fr)}#asp-root .asp-sform{grid-template-columns:minmax(0,1fr);gap:6px}#asp-root .asp-sl,#asp-root .asp-sl.asp-lf,#asp-root .asp-sl.asp-lq,#asp-root .asp-sl.asp-lp{min-height:0;margin-top:0;padding-top:6px}#asp-root .asp-sside{padding:14px 0 0;margin-top:14px;border-left:0;border-top:1px solid var(--hair)}#asp-root .asp-sin{font-size:16px}#asp-root .asp-sel{max-width:none}}',
    '#asp-root .asp-pane :disabled{cursor:not-allowed}',
    '#asp-root .asp-pane .asp-ib:disabled,#asp-root .asp-pane .asp-tx:disabled,#asp-root .asp-pane .asp-swi:disabled,#asp-root .asp-pane .asp-seg button:disabled,#asp-root .asp-pane .asp-sws button:disabled{opacity:.4}',
    '#asp-root .asp-frow{display:flex;align-items:center;gap:8px;height:40px;padding:5px 5px 5px 11px}',
    '#asp-root .asp-frow > svg{width:16px;height:16px;color:var(--ink2)}',
    '#asp-root .asp-ft{color:var(--ink);font-weight:600}',
    '#asp-root .asp-fid{min-width:0;overflow:hidden;white-space:nowrap;text-overflow:ellipsis;color:var(--mute);font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:11px}',
    '#asp-root .asp-frow .asp-ib{margin-left:auto}',
    '#asp-root .asp-strip[data-mode="find"] .asp-row,#asp-root .asp-strip[data-mode="find"] .asp-shd{display:none}',
    '#asp-root .asp-shd{display:flex;align-items:center;gap:8px;padding:8px 10px 2px 12px;min-width:0}',
    '#asp-root .asp-snm{flex:1 1 auto;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:600;color:var(--ink)}',
    '#asp-root .asp-pkw{flex:0 1 auto;min-width:0;display:inline-flex}',
    '#asp-root .asp-pkw[data-lk="1"] .asp-pks{pointer-events:none}',
    '#asp-root .asp-pks{max-width:170px}',
    '#asp-root .asp-simg{display:flex;align-items:center;gap:8px;flex-wrap:wrap}',
    '#asp-root .asp-simg .asp-sn{color:var(--mute);font-variant-numeric:tabular-nums}',
    '#asp-root .asp-simg .asp-sh{flex-basis:100%;color:var(--mute);font-size:12px}',
    '.asp-pgst{position:absolute;left:8px;top:8px;max-width:calc(100% - 16px);box-sizing:border-box;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;padding:3px 7px;border-radius:999px;background:rgba(27,30,35,.78);color:#EEF1F5;font:500 10.5px/1 system-ui,-apple-system,"Segoe UI",sans-serif;box-shadow:0 0 0 1px rgba(238,241,245,.14);opacity:0;visibility:hidden;transition:opacity 140ms ease-out,visibility 0s linear 140ms;pointer-events:none}',
    '.asp-pvh.asp-sty .asp-pgst{opacity:1;visibility:visible;transition:opacity 140ms ease-out}',
    '.asp-pvh.asp-pkon .asp-pgst{background:#2E7DE6;color:#fff}',
    '.asp-pvh.asp-pkon .asp-pgst::before{content:"\\2713 ";font-weight:700}',
    '.asp-mbox.asp-dim{filter:saturate(.2) brightness(.55)}',
    '.asp-slot.asp-pk{cursor:pointer}',
    '.asp-slot.asp-pkoff{cursor:not-allowed}',
    '#asp-root .asp-strip:not([data-mode="find"]) .asp-frow{display:none}',
    '#asp-root .asp-badge{position:absolute;top:-5px;right:-9px;z-index:1;height:15px;padding:0 4px;border-radius:999px;background:#EEF1F5;color:#1B1E23;font-size:10px;font-weight:600;line-height:15px;white-space:nowrap;box-shadow:0 0 0 2px var(--bg);pointer-events:none}',
    '#asp-root .asp-fr{margin-top:8px}',
    '#asp-root .asp-fr.asp-fr0{margin-top:0}',
    '#asp-root .asp-sfd{display:flex;align-items:center;gap:8px;height:32px;padding:0 3px 0 10px;border-radius:8px;background:var(--fill);box-shadow:inset 0 0 0 1px var(--line);transition:box-shadow 120ms ease}',
    '#asp-root .asp-sfd:focus-within{box-shadow:inset 0 0 0 1px rgba(238,241,245,.36)}',
    '#asp-root .asp-in{flex:1;min-width:0;height:30px;border:0;padding:0;background:transparent;font-size:12px;color:var(--ink)}',
    '#asp-root .asp-in::placeholder{color:var(--mute);opacity:1}',
    '#asp-root .asp-in:focus-visible{outline:none}',
    '#asp-root .asp-send{display:inline-flex;align-items:center;justify-content:center;flex:none;width:26px;height:26px;border-radius:6px;background:#EEF1F5;color:#1B1E23;transition:transform 120ms var(--ease-out),background-color 120ms ease}',
    '#asp-root .asp-send svg{width:15px;height:15px;stroke-width:2}',
    '#asp-root .asp-send:active{transform:scale(.92)}',
    '#asp-root .asp-stat{display:flex;align-items:center;gap:8px;height:32px;padding:0 3px 0 10px;border-radius:8px;background:var(--fill);box-shadow:inset 0 0 0 1px var(--hair);color:var(--ink2)}',
    '#asp-root .asp-stat > svg{width:14px;height:14px;stroke-width:2;color:#6FC49A}',
    '#asp-root .asp-stx{flex:1;min-width:0;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}',
    '#asp-root .asp-stat .asp-ib{width:26px;height:26px}',
    '#asp-root .asp-ind{position:relative;flex:none;width:10px;height:10px}',
    '#asp-root .asp-ind::before{content:"";position:absolute;border-radius:50%}',
    '#asp-root .asp-ind[data-ph="sent"]::before{inset:2px;background:#EEF1F5;animation:asp-pulse 1s ease-in-out infinite}',
    '#asp-root .asp-ind[data-ph="search"]::before{inset:0;border:1.5px solid rgba(238,241,245,.2);border-top-color:#EEF1F5;animation:asp-spin .7s linear infinite}',
    '@keyframes asp-spin{to{transform:rotate(360deg)}}',
    '#asp-root .asp-qn{display:flex;align-items:center;gap:7px;height:32px;padding:0 2px;color:var(--mute)}',
    '#asp-root .asp-qn svg{width:14px;height:14px}',
    '#asp-root .asp-qn span{min-width:0;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}',
    '#asp-root .asp-qn b{color:var(--ink2);font-weight:500}',
    '#asp-root .asp-typ{margin-top:10px}',
    '#asp-root .asp-conn{position:relative;flex:none;width:6px;height:6px;border-radius:50%;background:#6B717A;transition:background-color 200ms ease,box-shadow 200ms ease}',
    '#asp-root[data-conn="on"] .asp-conn{background:#6FC49A;box-shadow:0 0 0 3px rgba(111,196,154,.14)}',
    '#asp-root .asp-sfd .asp-conn::after{content:"";position:absolute;inset:-7px}',
    '#asp-root .asp-sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}',
    '@media (hover:hover) and (pointer:fine){',
    '#asp-root .asp-send:hover{background:#fff}',
    '}',
    '@media (prefers-reduced-motion:reduce){',
    '#asp-root .asp-ind[data-ph="search"]::before{animation:asp-pulse 1.4s ease-in-out infinite}',
    '#asp-root .asp-send:active{transform:none}',
    '}',
    '@media (max-width:640px){',
    '#asp-root .asp-frow{order:1;height:48px;padding:6px 10px 8px 14px}',
    '#asp-root .asp-in{font-size:16px}',
    '#asp-root .asp-sfd,#asp-root .asp-stat,#asp-root .asp-qn{height:36px}',
    '#asp-root .asp-send{width:30px;height:30px}',
    '}',
    '#asp-root .asp-fchip{position:fixed;z-index:1;display:inline-flex;align-items:center;gap:5px;height:24px;padding:0 10px 0 8px;border-radius:999px;background:rgba(27,30,35,.92);color:#EEF1F5;font:500 12px/1 system-ui,-apple-system,"Segoe UI",sans-serif;white-space:nowrap;box-shadow:0 0 0 1px rgba(238,241,245,.14),0 4px 12px rgba(0,0,0,.25);cursor:pointer;animation:asp-chipin 140ms var(--ease-out)}',
    '#asp-root .asp-fchip svg{width:13px;height:13px;stroke-width:1.75}',
    '@keyframes asp-chipin{from{opacity:0;transform:translateY(-2px)}}',
    '#asp-root .asp-fbox{position:fixed;z-index:0;pointer-events:none;outline:1.5px dashed rgba(46,125,230,.55);outline-offset:3px;border-radius:2px}',
    '#asp-root .asp-stat[data-bad="1"]{box-shadow:inset 0 0 0 1px rgba(255,140,140,.45)}',
    '#asp-root .asp-stat[data-bad="1"] > svg{color:#FF9B9B}',
    '@media (hover:hover) and (pointer:fine){#asp-root .asp-fchip:hover{background:#2A2E35}#asp-root .asp-fchip{width:28px;height:28px;padding:0;gap:0;justify-content:center}#asp-root .asp-fchip svg{width:15px;height:15px}#asp-root .asp-fchip .asp-ibl{display:none}}',
    '@media (hover:hover) and (pointer:fine){#asp-root .asp-info:hover{color:#fff}}',
    '@media (prefers-reduced-motion:reduce){#asp-root .asp-fchip{animation:none}}',
    '@property --asp-push{syntax:"<length>";inherits:true;initial-value:0px}',
    'html.asp-dw{margin-left:calc(var(--asp-ml,0px) + var(--asp-push,0px))!important;overflow-x:hidden!important;overflow-anchor:none!important;transition:--asp-push 240ms cubic-bezier(0.23,1,0.32,1)}',
    'html.asp-dw.asp-dwo{--asp-push:' + DW + 'px;transition:--asp-push 280ms cubic-bezier(0.32,0.72,0,1)}',
    'html.asp-dw [data-asp-fx]{margin-left:calc(var(--asp-fxm,0px) + var(--asp-push,0px))!important;transition:none!important}',
    'html.asp-dw [data-asp-fw]{max-width:calc(var(--asp-fxw,100vw) - var(--asp-push,0px))!important}',
    '@media (prefers-reduced-motion:reduce){html.asp-dw,html.asp-dw.asp-dwo{transition:none}}',
    '#asp-root .asp-drw ol,#asp-root .asp-drw ul{list-style:none;margin:0;padding:0}',
    '#asp-root .asp-drw p{margin:0}',
    '#asp-root .asp-drw button{text-align:inherit}',
    '#asp-root .asp-rail{position:fixed;left:0;top:50%;width:36px;height:140px;margin-top:-70px;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:8px;padding:0;border-radius:0 10px 10px 0;background:var(--bg);color:var(--ink2);box-shadow:0 0 0 1px rgba(238,241,245,.1),0 4px 14px rgba(0,0,0,.22);transform-origin:0 50%;transition:background-color 120ms ease,color 120ms ease,transform 120ms var(--ease-out)}',
    '#asp-root .asp-rail svg{width:16px;height:16px}',
    '#asp-root .asp-rail:active{transform:scale(.97)}',
    '#asp-root .asp-rail-n{font-size:12px;font-weight:600;color:var(--ink);font-variant-numeric:tabular-nums;line-height:1}',
    '#asp-root .asp-rail-l{display:inline-flex;align-items:center;justify-content:center;min-width:20px;height:18px;padding:0 5px;border-radius:999px;background:var(--gold);color:#1B1E23;font-size:11px;font-weight:700;font-variant-numeric:tabular-nums;line-height:1}',
    '#asp-root .asp-rail-sep{width:14px;height:1px;background:var(--line)}',
    '#asp-root .asp-drw{position:fixed;left:0;top:0;bottom:0;width:' + DW + 'px;display:flex;flex-direction:column;background:var(--bg);box-shadow:inset -1px 0 0 rgba(238,241,245,.1);transform:translateX(calc(var(--asp-push,0px) - ' + DW + 'px));visibility:hidden}',
    '#asp-root .asp-drw.asp-on,#asp-root .asp-drw.asp-vis{visibility:visible}',
    '#asp-root .asp-dhd{flex:none;display:flex;align-items:center;gap:10px;height:56px;padding:0 8px 0 16px}',
    '#asp-root .asp-dti{flex:1;min-width:0;display:grid;gap:2px}',
    '#asp-root .asp-dtl{display:flex;align-items:baseline;gap:8px;min-width:0}',
    '#asp-root .asp-dti h2{margin:0;padding:0;font-size:13px;font-weight:600;line-height:1.2;letter-spacing:normal;text-transform:none;color:var(--ink)}',
    '#asp-root .asp-dconn{display:inline-flex;align-items:center;gap:7px;width:fit-content;max-width:100%;height:18px;color:var(--mute);font-size:11.5px;white-space:nowrap}',
    '#asp-root .asp-dconn .asp-conn{margin:0 0 0 1px}',
    '#asp-root .asp-dconn-t{overflow:hidden;text-overflow:ellipsis}',
    '#asp-root .asp-dx{display:inline-flex;align-items:center;justify-content:center;flex:none;width:32px;height:32px;border-radius:8px;color:var(--ink2);transition:background-color 120ms ease,color 120ms ease,transform 120ms var(--ease-out)}',
    '#asp-root .asp-dx svg{width:16px;height:16px}',
    '#asp-root .asp-dx:active{transform:scale(.92)}',
    '#asp-root .asp-tabs{flex:none;position:relative;display:grid;grid-template-columns:repeat(4,1fr);margin:0 12px 8px;padding:3px;border-radius:9px;background:var(--fill);box-shadow:inset 0 0 0 1px var(--hair)}',
    '#asp-root .asp-tind{position:absolute;left:3px;top:3px;bottom:3px;width:calc((100% - 6px) / 4);border-radius:6px;background:rgba(238,241,245,.12);box-shadow:0 1px 2px rgba(0,0,0,.25);transition:transform 200ms var(--ease-out)}',
    '#asp-root .asp-tab{position:relative;z-index:1;display:inline-flex;align-items:center;justify-content:center;gap:5px;height:30px;padding:0 4px;white-space:nowrap;border-radius:6px;color:var(--mute);font-size:12.5px;font-weight:500;transition:color 140ms ease}',
    '#asp-root .asp-tab[aria-selected="true"]{color:#fff}',
    '#asp-root .asp-tab > svg{width:14px;height:14px;margin-left:-1px}',
    '#asp-root .asp-tn{min-width:18px;height:16px;padding:0 5px;border-radius:999px;background:rgba(238,241,245,.08);color:var(--ink2);font-size:11px;font-weight:600;line-height:16px;text-align:center;font-variant-numeric:tabular-nums;transition:background-color 140ms ease,color 140ms ease}',
    '#asp-root .asp-tab[aria-selected="true"] .asp-tn{background:rgba(238,241,245,.14);color:#fff}',
    '#asp-root .asp-tn.asp-gold{background:var(--gold);color:#1B1E23}',
    '#asp-root .asp-sty{display:grid;gap:0}',
    '#asp-root .asp-sintro{margin:2px 4px 10px;color:var(--mute);line-height:1.45}',
    '#asp-root .asp-snewrow{display:flex;margin:0 4px 10px}',
    '#asp-root .asp-snewrow .asp-lbb{height:30px;padding:0 12px}',
    '#asp-root .asp-snewrow svg{width:14px;height:14px}',
    '#asp-root .asp-snewp{margin:0 4px 10px;padding:10px;border-radius:9px;background:var(--fill);box-shadow:inset 0 0 0 1px var(--hair);display:grid;gap:10px}',
    '#asp-root .asp-snewp[hidden],#asp-root .asp-snp2[hidden]{display:none}',
    '#asp-root .asp-stl{list-style:none;margin:0;padding:0;display:grid}',
    '#asp-root .asp-strw{display:grid;grid-template-columns:32px minmax(0,1fr) auto;align-items:center;gap:10px;width:100%;padding:8px 6px;border-radius:9px;text-align:left;transition:background-color 120ms ease}',
    '#asp-root .asp-stile{display:inline-flex;align-items:center;justify-content:center;width:32px;height:32px;border-radius:8px;background:var(--fill);box-shadow:inset 0 0 0 1px var(--line);color:var(--ink2)}',
    '#asp-root .asp-stile svg{width:16px;height:16px}',
    '#asp-root .asp-stb{display:grid;gap:2px;min-width:0}',
    '#asp-root .asp-stn{display:flex;align-items:center;gap:6px;min-width:0;color:var(--ink);font-weight:600}',
    '#asp-root .asp-stnt{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}',
    '#asp-root .asp-sdef{flex:none;height:16px;padding:0 6px;border-radius:999px;background:rgba(238,241,245,.14);color:#fff;font-size:10.5px;font-weight:600;line-height:16px}',
    '#asp-root .asp-stm{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--mute);font-size:12px}',
    '#asp-root .asp-stc{flex:none;color:var(--mute);font-size:12px;font-variant-numeric:tabular-nums}',
    '#asp-root .asp-sbar{display:flex;align-items:center;justify-content:space-between;gap:8px;margin:0 0 8px;min-height:30px}',
    '#asp-root .asp-sback{display:inline-flex;align-items:center;gap:3px;height:30px;padding:0 10px 0 4px;border-radius:8px;color:var(--ink2);font-weight:600}',
    '#asp-root .asp-sback svg{width:16px;height:16px}',
    '#asp-root .asp-fsave{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:#8FD6B1;font-size:12px}',
    '#asp-root .asp-fsave[data-bad="1"]{color:#F0A0A0;white-space:normal}',
    '#asp-root [data-v="edit"]{display:grid;gap:12px;padding:0 4px}',
    '#asp-root [data-v="edit"][hidden],#asp-root [data-v="list"][hidden]{display:none}',
    '#asp-root .asp-sxr{display:grid;gap:5px;min-width:0}',
    '#asp-root .asp-fl{color:var(--mute);font-size:12px;font-weight:500}',
    '#asp-root .asp-fi{width:100%;height:32px;padding:0 9px;border:0;border-radius:7px;background:rgba(0,0,0,.25);box-shadow:inset 0 0 0 1px var(--line);color:var(--ink);font-weight:500;transition:box-shadow 120ms ease}',
    '#asp-root .asp-fi:focus-visible{outline:0;box-shadow:inset 0 0 0 1px rgba(125,184,255,.7)}',
    '#asp-root .asp-fi[aria-invalid="true"]{box-shadow:inset 0 0 0 1px #F0A0A0}',
    '#asp-root .asp-ferr{color:#F0A0A0;font-size:12px}',
    '#asp-root .asp-ferr[hidden]{display:none}',
    '#asp-root .asp-fixed{display:inline-flex;align-items:center;gap:7px;align-self:start;height:30px;padding:0 11px 0 9px;border-radius:8px;background:var(--fill);box-shadow:inset 0 0 0 1px var(--hair);color:var(--mute);cursor:default}',
    '#asp-root .asp-fixed svg{width:15px;height:15px}',
    '#asp-root .asp-spills{display:grid;gap:12px}',
    '#asp-root .asp-sact{display:flex;gap:8px;flex-wrap:nowrap;margin-top:2px}',
    '#asp-root .asp-sact [data-sa="rm"]{min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}',   /* the confirm text never wraps the row (a wrap would step the height) */
    '#asp-root .asp-sact .asp-lbb{height:32px}',
    '#asp-root .asp-sact [aria-disabled="true"]{opacity:.45;cursor:default}',
    '#asp-root .asp-sdanger{background:transparent;box-shadow:inset 0 0 0 1px rgba(240,160,160,.4);color:#F0A0A0}',
    '#asp-root .asp-sdanger[data-arm="1"]{background:rgba(240,160,160,.14)}',
    '#asp-root .asp-sty button:focus-visible{outline:2px solid rgba(125,184,255,.7);outline-offset:1px}',
    '@media (hover:hover) and (pointer:fine){#asp-root .asp-strw:hover{background:var(--hov)}}',
    '#asp-root .asp-dsc{flex:1 1 auto;min-height:0;overflow-y:auto;overscroll-behavior:contain;border-top:1px solid var(--hair);scrollbar-width:thin;scrollbar-color:rgba(238,241,245,.18) transparent}',
    '#asp-root .asp-panes{display:grid}',
    '#asp-root .asp-panes.asp-anim{overflow:hidden}',
    '#asp-root .asp-dpane{grid-area:1/1;align-self:start;min-width:0;padding:8px 8px 16px}',
    '#asp-root .asp-pcap{display:flex;align-items:center;justify-content:space-between;gap:8px;height:28px;padding:0 8px;color:var(--mute);font-size:11.5px}',
    '#asp-root .asp-srow{position:relative;display:grid;grid-template-columns:72px minmax(0,1fr) 16px;align-items:center;gap:12px;width:100%;padding:8px;border-radius:9px;text-align:left;transition:background-color 120ms ease}',
    '#asp-root .asp-slist li + li .asp-srow::before{content:"";position:absolute;left:8px;right:8px;top:-1px;height:1px;background:var(--hair)}',
    '#asp-root .asp-srow[aria-current="true"]{background:var(--on)}',
    '#asp-root .asp-srow[aria-current="true"]::after{content:"";position:absolute;left:0;top:12px;bottom:12px;width:2px;border-radius:2px;background:var(--focus)}',
    '#asp-root .asp-srow > svg{width:14px;height:14px;color:var(--mute)}',
    '#asp-root .asp-srow:disabled{cursor:default;opacity:.55}',
    '#asp-root .asp-sth{position:relative;display:block;width:72px;aspect-ratio:3/2;border-radius:5px;overflow:hidden;background:#2A2E35;box-shadow:0 0 0 1px var(--hair)}',
    '#asp-root .asp-sth img{display:block;width:100%;height:100%;object-fit:cover}',
    '#asp-root .asp-sm{min-width:0;display:grid;gap:3px}',
    '#asp-root .asp-spl{color:var(--mute);font-size:11px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}',
    '#asp-root .asp-sti{color:var(--ink);font-size:12.5px;font-weight:500;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}',
    '#asp-root .asp-smeta{display:flex;align-items:center;gap:6px;min-width:0;color:var(--mute);font-size:11px;white-space:nowrap}',
    '#asp-root .asp-chp{display:inline-flex;align-items:center;gap:4px;height:18px;padding:0 7px;border-radius:999px;font-size:11px;font-weight:500;white-space:nowrap;background:rgba(238,241,245,.08);color:var(--ink2);transition:background-color 200ms ease,color 200ms ease}',
    '#asp-root .asp-chp svg{width:11px;height:11px;stroke-width:2.25}',
    '#asp-root .asp-chp[data-k="locked"]{background:rgba(238,241,245,.1);color:var(--ink)}',
    '#asp-root .asp-chp[data-k="blue"]{background:rgba(125,184,255,.14);color:#A9CEFF}',
    '#asp-root .asp-chp[data-k="green"]{background:rgba(111,196,154,.16);color:#8FD6B1}',
    '#asp-root .asp-chp[data-k="warn"]{background:rgba(230,140,90,.15);color:#F0B08C}',
    '#asp-root .asp-chp[data-k="mute"]{background:transparent;box-shadow:inset 0 0 0 1px var(--line);color:var(--mute)}',
    '#asp-root .asp-chp .asp-pd{width:5px;height:5px;border-radius:50%;background:currentColor;animation:asp-pulse 1.2s ease-in-out infinite}',
    '#asp-root .asp-ar{display:grid;gap:4px;padding:10px 8px;border-radius:9px}',
    '#asp-root .asp-ar + .asp-ar{box-shadow:0 -1px 0 var(--hair)}',
    '#asp-root .asp-art{display:flex;align-items:center;gap:8px;min-width:0}',
    '#asp-root .asp-art time{flex:none;color:var(--mute);font-size:11px;font-variant-numeric:tabular-nums}',
    '#asp-root .asp-art code{flex:1;min-width:0;font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:11px;color:var(--ink2);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}',
    '#asp-root .asp-arb{color:var(--ink);font-size:12.5px;line-height:1.4;overflow-wrap:anywhere}',
    '#asp-root .asp-arq{display:flex;align-items:baseline;gap:6px;color:var(--mute);font-size:11.5px;line-height:1.4}',
    '#asp-root .asp-arq svg{width:12px;height:12px;position:relative;top:2px}',
    '#asp-root .asp-arq b{color:var(--ink2);font-weight:500}',
    '#asp-root .asp-arq.asp-err{color:#F2CDB4}',
    '#asp-root .asp-dempty{display:grid;justify-items:center;gap:10px;padding:32px 20px;color:var(--mute);text-align:center;line-height:1.5}',
    '#asp-root .asp-dempty svg{width:22px;height:22px;color:var(--ink2)}',
    '#asp-root .asp-dempty p{max-width:260px}',
    '#asp-root .asp-lic{display:block}',
    '#asp-root .asp-lproj{display:flex;align-items:center;gap:6px;margin:4px 4px 0;height:36px;padding:0 3px 0 10px;border-radius:8px;background:var(--fill);box-shadow:inset 0 0 0 1px var(--hair)}',
    '#asp-root .asp-lb{flex:none;color:var(--mute)}',
    '#asp-root .asp-lnm{flex:1;min-width:0;overflow:hidden;white-space:nowrap;text-overflow:ellipsis;color:var(--ink);font-weight:500}',
    '#asp-root .asp-lin{flex:1;min-width:0;height:26px;padding:0 7px;border:0;border-radius:6px;background:rgba(0,0,0,.25);box-shadow:inset 0 0 0 1px rgba(125,184,255,.55);color:var(--ink);font-weight:500}',
    '#asp-root .asp-lin:focus-visible{outline:none}',
    '#asp-root .asp-lib{display:inline-flex;align-items:center;justify-content:center;flex:none;width:28px;height:28px;border-radius:6px;color:var(--ink2);transition:background-color 120ms ease,color 120ms ease,transform 120ms var(--ease-out)}',
    '#asp-root .asp-lib svg{width:14px;height:14px}',
    '#asp-root .asp-lib:active{transform:scale(.92)}',
    '#asp-root .asp-lcopy{display:inline-flex;align-items:center;justify-content:center;flex:none;width:28px;height:28px;padding:0;border-radius:6px;color:var(--ink2);font-weight:500;transition:background-color 120ms ease,color 120ms ease,transform 120ms var(--ease-out)}',
    '#asp-root .asp-lcopy svg{width:14px;height:14px}',
    '#asp-root .asp-lcopy:active{transform:scale(.96)}',
    '#asp-root .asp-lcopy[data-done="1"]{color:#8FD6B1}',
    '#asp-root .asp-lcopy .asp-ck,#asp-root .asp-lcopy[data-done="1"] .asp-cp{display:none}',
    '#asp-root .asp-lcopy[data-done="1"] .asp-ck{display:inline}',
    '#asp-root .asp-sc{display:inline-flex;align-items:center;gap:4px;font-variant-numeric:tabular-nums}',
    '#asp-root .asp-sc svg{width:12px;height:12px}',
    '#asp-root .asp-lib:disabled,#asp-root .asp-lcopy:disabled{opacity:.4;cursor:default}',
    '#asp-root .asp-lwatch{display:flex;align-items:center;gap:8px;height:30px;margin-top:6px;padding:0 8px;color:var(--mute)}',
    '#asp-root .asp-ldot{flex:none;width:6px;height:6px;border-radius:50%;background:#6FC49A;box-shadow:0 0 0 3px rgba(111,196,154,.14);animation:asp-pulse 1.6s ease-in-out infinite}',
    '#asp-root .asp-lwatch[data-on="0"] .asp-ldot{background:var(--mute);box-shadow:none;animation:none}',
    '#asp-root .asp-lwt{min-width:0;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}',
    '#asp-root .asp-lic-list{margin:0}',
    '#asp-root .asp-lr{display:grid;grid-template-columns:64px minmax(0,1fr) auto;align-items:center;gap:11px;padding:8px;border-radius:9px}',
    '#asp-root .asp-lr + .asp-lr{box-shadow:0 -1px 0 var(--hair)}',
    '#asp-root .asp-lth{position:relative;display:block;width:64px;aspect-ratio:3/2;border-radius:5px;overflow:hidden;background:#2A2E35;box-shadow:0 0 0 1px var(--hair)}',
    '#asp-root .asp-lth img{display:block;width:100%;height:100%;object-fit:cover}',
    '#asp-root .asp-lm{min-width:0;display:grid;gap:2px}',
    '#asp-root .asp-lpl{color:var(--mute);font-size:11px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}',
    '#asp-root .asp-lti{color:var(--ink);font-size:12.5px;font-weight:500;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}',
    '#asp-root .asp-lcd{display:flex;align-items:center;gap:6px;min-width:0;height:16px;font-size:11px;color:var(--mute)}',
    '#asp-root .asp-lcd code{flex:none;font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:11px;color:var(--ink2)}',
    '#asp-root .asp-lx{min-width:0;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}',
    '#asp-root .asp-lx[data-k="nf"]{color:#F0B08C}',
    '#asp-root .asp-la{display:flex;flex-direction:column;align-items:flex-end;gap:6px}',
    '#asp-root .asp-lchip{display:inline-flex;align-items:center;gap:4px;height:20px;padding:0 8px;border-radius:999px;font-size:11px;font-weight:500;white-space:nowrap;background:rgba(238,241,245,.08);color:var(--ink2);transition:background-color 200ms ease,color 200ms ease}',
    '#asp-root .asp-lchip svg{width:12px;height:12px;stroke-width:2.25}',
    '#asp-root .asp-lchip[data-st="opened"]{background:rgba(125,184,255,.14);color:#A9CEFF}',
    '#asp-root .asp-lchip[data-st="downloaded"]{background:rgba(193,176,101,.17);color:#D8C987}',
    '#asp-root .asp-lchip[data-st="placed"]{background:rgba(111,196,154,.16);color:#8FD6B1}',
    '#asp-root .asp-lchip[data-st="notfound"]{background:rgba(230,140,90,.15);color:#F0B08C}',
    '#asp-root .asp-lbtn{display:inline-flex;align-items:center;justify-content:center;gap:3px;height:24px;min-width:62px;padding:0 8px 0 9px;border-radius:6px;background:var(--fill);box-shadow:inset 0 0 0 1px var(--line);color:var(--ink);font-weight:500;white-space:nowrap;transition:background-color 120ms ease,color 120ms ease,box-shadow 120ms ease,transform 120ms var(--ease-out)}',
    '#asp-root .asp-lbtn svg{width:13px;height:13px;stroke-width:1.75}',
    '#asp-root .asp-lbtn:active:not(:disabled){transform:scale(.96)}',
    '#asp-root .asp-lbtn:disabled{opacity:.5;cursor:default}',
    '#asp-root .asp-lr[data-st="placed"] .asp-lbtn{color:var(--ink2);box-shadow:inset 0 0 0 1px var(--hair);background:transparent}',
    '#asp-root .asp-lnote{margin:6px 4px 0;padding:8px 10px;border-radius:8px;background:rgba(230,140,90,.09);box-shadow:inset 0 0 0 1px rgba(230,140,90,.24);color:#F2CDB4;font-size:12px;line-height:1.45}',
    '#asp-root .asp-lft{position:sticky;bottom:0;z-index:1;display:flex;align-items:center;justify-content:flex-end;gap:8px;margin:10px 0 0;padding:12px 4px 8px;border-top:1px solid var(--hair);background:var(--bg)}',
    '#asp-root.asp-devgap .asp-lft{padding-bottom:56px}',
    '#asp-root.asp-devgap .asp-dpane:not(#asp-p2){padding-bottom:56px}',
    '#asp-root .asp-lmsg{flex:1;min-width:0;color:var(--ink2)}',
    '#asp-root .asp-lbb{display:inline-flex;align-items:center;justify-content:center;gap:5px;height:32px;padding:0 13px;border-radius:8px;font-weight:600;white-space:nowrap;transition:background-color 120ms ease,color 120ms ease,opacity 120ms ease,transform 120ms var(--ease-out)}',
    '#asp-root .asp-lbb svg{width:14px;height:14px;stroke-width:1.9}',
    '#asp-root .asp-lbb:active:not(:disabled){transform:scale(.97)}',
    '#asp-root .asp-lbb:disabled{opacity:.4;cursor:not-allowed}',
    '#asp-root .asp-lsec{background:var(--fill);box-shadow:inset 0 0 0 1px var(--line);color:var(--ink)}',
    '#asp-root .asp-lpri{background:var(--gold);color:#1B1E23}',
    '#asp-root .asp-tn.asp-ok{background:rgba(111,196,154,.16);color:#8FD6B1}',
    '#asp-root .asp-rail-l[data-done="1"]{background:rgba(111,196,154,.16);color:#8FD6B1}',
    '#asp-root .asp-dx:focus-visible,#asp-root .asp-tab:focus-visible,#asp-root .asp-srow:focus-visible{outline-offset:-2px}',
    '@media (hover:hover) and (pointer:fine){',
    '#asp-root .asp-rail:hover{background:#23272E;color:#fff}',
    '#asp-root .asp-dx:hover{background:var(--hov);color:#fff}',
    '#asp-root .asp-tab:hover:not([aria-selected="true"]){color:var(--ink)}',
    '#asp-root .asp-srow:hover:not([aria-current="true"]):not(:disabled){background:var(--hov)}',
    '}',
    '@media (prefers-reduced-motion:reduce){',
    '#asp-root .asp-drw,#asp-root .asp-drw.asp-on,#asp-root .asp-tind{transition:none!important}',
    '#asp-root .asp-rail:active,#asp-root .asp-dx:active{transform:none!important}',
    '#asp-root .asp-chp .asp-pd{animation:none}',
    '}',
    '@media (max-width:640px){',
    '#asp-root .asp-rail{top:auto;bottom:calc(12px + env(safe-area-inset-bottom));left:12px;width:auto;height:40px;margin:0;flex-direction:row;gap:10px;padding:0 14px 0 12px;border-radius:999px;transform-origin:0 100%}',
    '#asp-root.asp-devgap .asp-rail{bottom:calc(64px + env(safe-area-inset-bottom))}',
    '#asp-root.asp-open .asp-rail{opacity:0;pointer-events:none}',
    '#asp-root .asp-rail-sep{width:1px;height:14px}',
    '#asp-root .asp-drw{top:auto;right:0;width:auto;height:min(78vh,640px);border-radius:16px 16px 0 0;padding-bottom:env(safe-area-inset-bottom);box-shadow:0 -1px 0 rgba(238,241,245,.09),0 -10px 30px rgba(0,0,0,.3);transform:translateY(calc(100% + 48px));transition:transform 240ms var(--ease-out)}',
    '#asp-root .asp-drw.asp-on{transform:translateY(0);transition:transform 280ms var(--ease-drawer)}',
    '#asp-root .asp-dhd{position:relative;height:60px;padding:0 8px 0 16px}',
    '#asp-root .asp-dhd::before{content:"";position:absolute;left:50%;top:6px;width:36px;height:4px;margin-left:-18px;border-radius:2px;background:rgba(238,241,245,.18)}',
    '#asp-root .asp-dx{width:40px;height:40px}',
    '#asp-root .asp-tab{height:36px}',
    '}',
    '@media (hover:hover) and (pointer:fine){',
    '#asp-root .asp-lib:hover:not(:disabled),#asp-root .asp-lcopy:hover:not(:disabled){background:var(--hov);color:#fff}',
    '#asp-root .asp-lbtn:hover:not(:disabled){background:var(--hov);box-shadow:inset 0 0 0 1px rgba(238,241,245,.22)}',
    '#asp-root .asp-lsec:hover:not(:disabled){background:var(--hov)}',
    '#asp-root .asp-lpri:hover:not(:disabled){background:#CBBB72}',
    '}',
    '@media (prefers-reduced-motion:reduce){',
    '#asp-root .asp-ldot{animation:none}',
    '#asp-root .asp-lib:active,#asp-root .asp-lcopy:active,#asp-root .asp-lbtn:active,#asp-root .asp-lbb:active{transform:none!important}',
    '}',
    '@media (max-width:640px){',
    '#asp-root .asp-lproj{height:40px}',
    '#asp-root .asp-lin{height:30px}',
    '#asp-root .asp-lib{width:32px;height:32px}',
    '#asp-root .asp-lcopy{width:32px;height:32px}',
    '#asp-root .asp-lr{grid-template-columns:56px minmax(0,1fr) auto;gap:10px}',
    '#asp-root .asp-lth{width:56px}',
    '#asp-root .asp-lbtn{height:30px}',
    '#asp-root .asp-lft .asp-lbb{flex:1;height:40px}',
    '}'
  ].join('\n');

  /* ---------- static markup (constants only; slot data never goes through here) ---------- */
  function h(html) {
    var d = new DOMParser().parseFromString('<body>' + html, 'text/html');
    return document.importNode(d.body.firstChild, true);
  }
  var INFO = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8.25"/><path d="M12 11v5.25"/><circle cx="12" cy="7.9" r=".6" fill="currentColor"/></svg>';
  var PV_TEXT = 'Watermarked Envato preview, for choosing only. License it on Envato to get the clean file.';
  var ICON_CMP = '<svg viewBox="0 0 24 24"><path class="asp-cmpfill" d="M12 4.25h5a2.75 2.75 0 0 1 2.75 2.75v10a2.75 2.75 0 0 1-2.75 2.75h-5z"/><rect x="4.25" y="4.25" width="15.5" height="15.5" rx="2.75"/><path d="M12 2.5v19"/></svg>', ICON_LK = '<svg viewBox="0 0 24 24"><rect class="asp-lkb" x="5.25" y="10.75" width="13.5" height="9.5" rx="2.25"/><path class="asp-shk" d="M8.25 10.75V8a3.75 3.75 0 0 1 7.5 0v2.75"/></svg>';
  var ROOT_HTML = '<div id="asp-root">' +
    '<svg class="asp-defs" aria-hidden="true" focusable="false"><defs><linearGradient id="asp-gs" x1="0" y1="0" x2="0" y2="1"><stop offset=".2" stop-color="currentColor" stop-opacity="0"/><stop offset="1" stop-color="currentColor" stop-opacity=".85"/></linearGradient></defs></svg>' +
    '<div class="asp-strip" hidden><div class="asp-panel">' +
    '<div class="asp-frow"><svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="6"/><path d="M15.5 15.5L20 20"/></svg><span class="asp-ft">Find options</span><span class="asp-fid"></span>' +
    '<button type="button" class="asp-ib" data-act="close" aria-label="Close"><svg viewBox="0 0 24 24"><path d="M7 7l10 10M17 7L7 17"/></svg></button></div>' +
    '<div class="asp-shd"><span class="asp-snm"></span><span class="asp-pkw"><select class="asp-pks" aria-label="Style of this image"></select></span></div>' +
    '<div class="asp-row" role="toolbar" aria-label="Slot tools">' +
    '<button type="button" class="asp-b" data-tool="images" data-tip="Images" aria-label="Images" aria-expanded="false" aria-controls="asp-exp"><svg viewBox="0 0 24 24"><rect x="3.5" y="5" width="17" height="14" rx="2.5"/><circle cx="9" cy="10" r="1.5"/><path d="M20.5 15l-4.25-4.25L8.5 18.5"/></svg><span class="asp-badge" hidden></span></button>' +
    '<button type="button" class="asp-b" data-tool="search" data-tip="Search" aria-label="Search" aria-expanded="false" aria-controls="asp-exp"><svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="6.5"/><path d="M15.75 15.75L20.5 20.5"/></svg></button>' +
    '<button type="button" class="asp-b" data-tool="position" data-tip="Position" aria-label="Position" aria-expanded="false" aria-controls="asp-exp"><svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="6.5"/><circle cx="12" cy="12" r="1.25" fill="currentColor" stroke="none"/><path d="M12 2.75v3M12 18.25v3M2.75 12h3M18.25 12h3"/></svg></button>' +
    '<button type="button" class="asp-b" data-tool="colour" data-tip="Colour" aria-label="Colour" aria-expanded="false" aria-controls="asp-exp"><svg viewBox="0 0 24 24"><path d="M12 3.5c3.25 3.6 6 6.9 6 10.25a6 6 0 0 1-12 0C6 10.4 8.75 7.1 12 3.5z"/><path d="M9.25 14.25a2.9 2.9 0 0 0 2.5 2.75"/></svg></button>' +
    '<button type="button" class="asp-b" data-tool="scrim" data-tip="Scrim" aria-label="Scrim" aria-expanded="false" aria-controls="asp-exp"><svg viewBox="0 0 24 24"><rect x="4" y="4" width="16" height="16" rx="3" fill="url(#asp-gs)" stroke="none"/><rect x="4" y="4" width="16" height="16" rx="3"/></svg></button>' +
    '<button type="button" class="asp-b" data-tool="effects" data-tip="Effects" aria-label="Effects" aria-expanded="false" aria-controls="asp-exp"><svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="4" stroke-dasharray="2 2.2"/></svg></button>' +
    '<span class="asp-sep asp-ds" aria-hidden="true"></span>' +
    '<button type="button" class="asp-b" data-act="compare" data-tip="Compare with original" aria-label="Compare with original" aria-pressed="false">' + ICON_CMP + '</button>' +
    '<span class="asp-sep asp-ds" aria-hidden="true"></span>' +
    '<button type="button" class="asp-b" data-act="lock" data-tip="Lock" aria-label="Lock this image" aria-pressed="false">' + ICON_LK + '</button>' +
    '<span class="asp-mw"><button type="button" class="asp-b asp-mbtn" data-more data-tip="More" aria-label="More" aria-haspopup="menu" aria-expanded="false" aria-controls="asp-menu"><svg viewBox="0 0 24 24"><circle cx="5.5" cy="12" r="1.6" fill="currentColor" stroke="none"/><circle cx="12" cy="12" r="1.6" fill="currentColor" stroke="none"/><circle cx="18.5" cy="12" r="1.6" fill="currentColor" stroke="none"/></svg></button>' +
    '<div class="asp-menu" id="asp-menu" role="menu" aria-label="More tools">' +
    '<button type="button" class="asp-mi" role="menuitemcheckbox" aria-checked="false" data-act="compare" tabindex="-1">' + ICON_CMP + '<span class="asp-mt">Compare</span><span class="asp-ms"></span></button>' +
    '<button type="button" class="asp-mi" role="menuitemcheckbox" aria-checked="false" data-act="lock" tabindex="-1">' + ICON_LK + '<span class="asp-mt">Lock</span><span class="asp-ms"></span></button>' +
    '</div></span>' +
    '<span class="asp-sep" aria-hidden="true"></span>' +
    '<a class="asp-env" data-act="download" href="#" target="_blank" rel="noopener noreferrer" data-tip="Open on Envato to license and download. Watermarked preview, for choosing only." aria-label="Envato: open on Envato to license and download (new tab). Watermarked preview, for choosing only."><span class="asp-dot" aria-hidden="true"></span>Envato<svg viewBox="0 0 24 24"><path d="M7.5 16.5l9-9M9 7.5h7.5V15"/></svg></a>' +
    '</div>' +
    '<div class="asp-exp" id="asp-exp" role="region" aria-label="Tool settings" inert><div class="asp-exp-in"></div></div>' +
    '</div></div>' +
    '<div class="asp-tip" aria-hidden="true"></div>' +
    '<button type="button" class="asp-rail" aria-expanded="false" aria-controls="asp-drw"><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3.5" y="5" width="17" height="14" rx="2.5"/><circle cx="9" cy="10" r="1.5"/><path d="M20.5 15l-4.25-4.25L8.5 18.5"/></svg><span class="asp-rail-n"></span><span class="asp-rail-l" hidden></span><span class="asp-rail-sep" aria-hidden="true"></span><span class="asp-conn" aria-hidden="true"></span></button>' +
    '<div class="asp-drw" id="asp-drw" role="dialog" aria-modal="false" aria-labelledby="asp-dh" inert>' +
    '<div class="asp-dhd"><div class="asp-dti"><div class="asp-dtl"><h2 id="asp-dh">Asset slots</h2></div><span class="asp-dconn" role="img"><span class="asp-conn" aria-hidden="true"></span><span class="asp-dconn-t" aria-hidden="true"></span></span></div>' +
    '<button type="button" class="asp-dx" data-dact="close" aria-label="Close asset slots (Escape)"><svg viewBox="0 0 24 24"><path d="M7 7l10 10M17 7L7 17"/></svg></button></div>' +
    '<div class="asp-tabs" role="tablist" aria-label="Asset slots views"><span class="asp-tind" aria-hidden="true"></span>' +
    '<button type="button" class="asp-tab" role="tab" id="asp-t0" aria-controls="asp-p0" aria-selected="true" tabindex="0">Slots <span class="asp-tn" data-n="slots">0</span></button>' +
    '<button type="button" class="asp-tab" role="tab" id="asp-t1" aria-controls="asp-p1" aria-selected="false" tabindex="-1">Activity <span class="asp-tn" data-n="act">0</span></button>' +
    '<button type="button" class="asp-tab" role="tab" id="asp-t2" aria-controls="asp-p2" aria-selected="false" tabindex="-1">License <span class="asp-tn" data-n="lic">0</span></button>' +
    '<button type="button" class="asp-tab" role="tab" id="asp-t3" aria-controls="asp-p3" aria-selected="false" tabindex="-1">Styles <span class="asp-tn" data-n="sty">0</span></button></div>' +
    '<div class="asp-dsc"><div class="asp-panes">' +
    '<div class="asp-dpane" id="asp-p0" role="tabpanel" aria-labelledby="asp-t0"><ul class="asp-slist" aria-label="Slots"></ul></div>' +
    '<div class="asp-dpane" id="asp-p1" role="tabpanel" aria-labelledby="asp-t1" hidden><ol class="asp-alist" aria-label="Requests to Claude"></ol></div>' +
    '<div class="asp-dpane" id="asp-p2" role="tabpanel" aria-labelledby="asp-t2" hidden><div class="asp-lic" id="asp-lic">' +
    '<div class="asp-lproj" data-r hidden><span class="asp-lb">License project</span><button type="button" class="asp-info" data-tap data-tip="Envato asks for a project name when you download. Use the same one each time." aria-label="Envato asks for a project name when you download. Use the same one each time.">' + INFO + '</button><span class="asp-lnm"></span>' +
    '<input class="asp-lin" type="text" maxlength="80" spellcheck="false" autocomplete="off" aria-label="License project name" hidden>' +
    '<button type="button" class="asp-lib" data-lact="edit" aria-label="Edit the project name" disabled><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14.5 5.5l4 4M5 19l.9-3.6L16.2 5.1a1.9 1.9 0 0 1 2.7 0l.1.1a1.9 1.9 0 0 1 0 2.7L8.6 18.1z"/></svg></button>' +
    '<button type="button" class="asp-lcopy" data-lact="copy" data-tip="Copy project name" aria-label="Copy the project name" disabled><svg class="asp-ck" viewBox="0 0 24 24" aria-hidden="true"><path d="M5.5 12.5l4.25 4.25L18.5 7.5"/></svg><svg class="asp-cp" viewBox="0 0 24 24" aria-hidden="true"><rect x="8.5" y="8.5" width="11" height="11" rx="2.25"/><path d="M15.5 8.5V6.75a2.25 2.25 0 0 0-2.25-2.25h-6.5A2.25 2.25 0 0 0 4.5 6.75v6.5a2.25 2.25 0 0 0 2.25 2.25H8.5"/></svg></button></div>' +
    '<div class="asp-lwatch" data-r data-on="0" hidden><span class="asp-ldot" aria-hidden="true"></span><span class="asp-lwt"></span></div>' +
    '<ol class="asp-lic-list" aria-label="Images to license" hidden></ol>' +
    '<div class="asp-lnote" role="alert" hidden></div>' +
    '<div class="asp-lft" hidden><span class="asp-lmsg" role="status" hidden></span><button type="button" class="asp-lbb asp-lsec" data-lact="all">Open all</button><button type="button" class="asp-lbb asp-lpri" data-lact="next">Open next<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7.5 16.5l9-9M9 7.5h7.5V15"/></svg></button></div>' +
    '<input type="file" class="asp-lfile" accept=".jpg,.jpeg,.png,.webp,.tif,.tiff,image/jpeg,image/png,image/webp,image/tiff" tabindex="-1" aria-hidden="true" hidden>' +
    '<div class="asp-dempty asp-lic-empty" data-r hidden><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="9.5" r="5.5"/><path d="M9.25 14.25L8 20.5l4-2.25 4 2.25-1.25-6.25"/><path d="M9.75 9.5l1.5 1.5 3-3"/></svg><p>Lock a slot to add it here.</p></div></div></div>' +
    '<div class="asp-dpane" id="asp-p3" role="tabpanel" aria-labelledby="asp-t3" hidden></div>' +
    '</div></div></div>' +
    '<button type="button" class="asp-fchip" hidden aria-label="Find options for this image" data-tip="Find options for this image"><svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="6"/><path d="M15.5 15.5L20 20"/></svg><span class="asp-ibl">Find options</span></button>' +
    '<div class="asp-fbox" hidden></div>' +
    '<div class="asp-corner" role="status" data-bad="0" hidden></div>' +
    '<div class="asp-sr" aria-live="polite"></div>' +
    '</div>';

  var root, strip, row, env, exp, expIn, tip, defs, corner, frow, chip, fbox, sr;
  var mq = matchMedia('(max-width: 640px)');
  var reduce = matchMedia('(prefers-reduced-motion: reduce)');
  var isPhone = function () { return mq.matches; };
  var q = function (sel, el) { return (el || root).querySelector(sel); };
  var cur = function () { return active && E[active]; };

  /* ---------- drawing a slot: CSS treatments plus one SVG duotone filter per slot ---------- */
  var hexv = function (hx) { return [1, 3, 5].map(function (i) { return (parseInt(hx.slice(i, i + 2), 16) / 255).toFixed(4); }); };
  function svgEl(name, attrs) {
    var n = document.createElementNS(NS, name);
    Object.keys(attrs || {}).forEach(function (k) { n.setAttribute(k, attrs[k]); });
    return n;
  }
  function makeDuo(id) {
    var f = svgEl('filter', { id: 'asp-duo-' + id, 'color-interpolation-filters': 'sRGB' });
    f.appendChild(svgEl('feColorMatrix', { type: 'matrix', values: '.2126 .7152 .0722 0 0 .2126 .7152 .0722 0 0 .2126 .7152 .0722 0 0 0 0 0 1 0' }));
    var ct = svgEl('feComponentTransfer');
    ['feFuncR', 'feFuncG', 'feFuncB'].forEach(function (n) { ct.appendChild(svgEl(n, { type: 'table', tableValues: '0 1' })); });
    f.appendChild(ct);
    defs.appendChild(f);
  }
  function scrimBg(t) {
    if (!t.scrimOn) return 'none';
    var a = t.scrimStrength / 100, r = t.scrimReach, k = 'rgba(35,39,46,';
    return 'linear-gradient(' + ((t.scrimAngle + 180) % 360) + 'deg,' + k + a + ') 0%,' + k + (a * 0.55).toFixed(3) + ') ' + (r * 0.45).toFixed(1) + '%,' + k + '0) ' + r + '%)';
  }
  function draw(id) {
    var e = E[id], s = slots[id], t = e.t, c = s.candidates[s.index];
    if (!c) return;
    var img = e.img, duo = t.tone === 'duo';
    var want = (s.state === 'licensed' && licUrl[id]) || c.img;   // a licensed file that loaded replaces the preview for good
    if (img.getAttribute('src') !== want) img.setAttribute('src', want);
    img.alt = c.title;
    img.style.objectFit = t.fit;
    img.style.objectPosition = t.focus.x + '% ' + t.focus.y + '%';
    img.style.transformOrigin = t.focus.x + '% ' + t.focus.y + '%';
    img.style.transform = 'scale(' + (t.zoom / 100) + ') scaleX(' + (t.flip ? -1 : 1) + ')';
    img.style.filter = 'saturate(' + t.sat + '%) brightness(' + t.bright + '%) contrast(' + t.contrast + '%)' +
      (t.mono && !duo ? ' grayscale(1)' : '') + (duo ? ' url(#asp-duo-' + id + ')' : '') + (t.blur ? ' blur(' + t.blur + 'px)' : '');
    if (duo) {
      var sh = hexv(t.duoS), hi = hexv(t.duoH);
      document.getElementById('asp-duo-' + id).querySelectorAll('feComponentTransfer > *').forEach(function (f, i) { f.setAttribute('tableValues', sh[i] + ' ' + hi[i]); });
    }
    var m = e.mbox;
    m.style.opacity = t.opacity / 100;
    m.style.clipPath = t.radius ? 'inset(0 round ' + t.radius + 'px)' : 'none';
    var w = e.warm;
    w.style.background = t.warmth >= 0 ? 'rgb(255,140,40)' : 'rgb(40,120,255)'; w.style.mixBlendMode = 'soft-light'; w.style.opacity = Math.abs(t.warmth) / 100 * 0.6;
    var ti = e.tint;
    ti.style.display = t.tone === 'tint' ? 'block' : 'none'; ti.style.background = t.tint; ti.style.mixBlendMode = 'color'; ti.style.opacity = t.tintStrength / 100;
    e.scrim.style.background = scrimBg(t);
    e.vig.style.background = t.vignette ? 'radial-gradient(ellipse at center, rgba(0,0,0,0) 45%, rgba(0,0,0,' + (t.vignette / 100) + ') 100%)' : 'none';
    e.puck.style.left = t.focus.x + '%'; e.puck.style.top = t.focus.y + '%';
    var pos = active === id && tool === 'position' && !compare && s.state === 'draft';
    e.el.classList.toggle('asp-locked', s.state !== 'draft');
    e.el.classList.toggle('asp-pos', pos); e.hud.classList.toggle('asp-pos', pos); e.pvh.classList.toggle('asp-pos', pos);
    e.pvh.hidden = s.state === 'licensed';
  }
  function syncBox(e) {
    if (e.kind !== 'img' || !e.el.isConnected) return;
    var st = { left: e.el.offsetLeft + 'px', top: e.el.offsetTop + 'px', width: e.el.offsetWidth + 'px', height: e.el.offsetHeight + 'px' };
    Object.assign(e.mbox.style, st); Object.assign(e.hud.style, st); Object.assign(e.pvh.style, st);
  }
  function setCompare(e, on) {
    [e.el, e.mbox, e.hud, e.pvh].forEach(function (n) { n.classList.toggle('asp-compare', on); });
  }

  /* ---------- the strip ---------- */
  function renderStrip() {
    var e = cur(); if (!e) return;
    var s = slots[active], c = s.candidates[s.index];
    row.querySelectorAll('[data-tool]').forEach(function (b) { b.setAttribute('aria-expanded', String(b.dataset.tool === tool)); });
    var cb = q('[data-act="compare"]', row);
    cb.setAttribute('aria-pressed', String(compare));
    cb.dataset.tip = compare ? 'Showing the original' : 'Compare with original';
    var lk = q('[data-act="lock"]', row), locked = s.state !== 'draft';
    lk.setAttribute('aria-pressed', String(locked));
    lk.dataset.tip = locked ? 'Unlock' : 'Lock';
    lk.setAttribute('aria-label', locked ? 'Unlock this image' : 'Lock this image');
    var mc = q('.asp-mi[data-act="compare"]'), ml = q('.asp-mi[data-act="lock"]');
    mc.setAttribute('aria-checked', String(compare)); mc.querySelector('.asp-ms').textContent = compare ? 'Original shown' : '';
    ml.setAttribute('aria-checked', String(locked)); ml.querySelector('.asp-ms').textContent = locked ? 'Locked' : '';
    ml.querySelector('.asp-mt').textContent = locked ? 'Unlock' : 'Lock';
    if (c && /^https:\/\/elements\.envato\.com\//.test(c.link)) env.href = c.link;
    var dl = s.state === 'accepted';
    env.dataset.dl = dl ? '1' : '0';
    env.dataset.tip = dl ? 'Opened on Envato: waiting for the download. Watermarked preview, for choosing only.' : 'Open on Envato to license and download. Watermarked preview, for choosing only.';
    if (tipFor === env) tip.textContent = env.dataset.tip;
    updateBadge();
    paintPicker();
    place();
  }
  function place() {
    var anchor = active ? E[active].el : (fctx && fctx.el);
    if (!anchor || isPhone()) { strip.style.left = ''; strip.style.top = ''; return; }
    var r = anchor.getBoundingClientRect(), o = root.getBoundingClientRect();
    var vw = document.documentElement.clientWidth, w = Math.min(strip.dataset.wide === '1' ? 720 : 368, vw - 24), rowH = (active ? row : frow).offsetHeight || 44;
    var minLeft = Math.max(Math.max(0, html.getBoundingClientRect().left), rail.getBoundingClientRect().right) + 12;   // never under the drawer or the tab
    var left = Math.max(minLeft, Math.min(r.left, vw - w - 12));
    var top = r.bottom + 8;   // always below the image: the page scrolls to make room (reveal), the strip never moves over it
    strip.style.left = (left - o.left) + 'px';
    strip.style.top = (top - o.top) + 'px';
  }

  /* Keep the strip (and its default drawer) in view below the image. Fits with the whole image: show both with
     16 px of margin. Does not fit: the strip's bottom sits 16 px above the window's bottom and the image's top is cut. */
  function reveal(el) {
    if (isPhone() || !el) return;
    var r = el.getBoundingClientRect(), ih = window.innerHeight, bottom = r.bottom + 8 + strip.offsetHeight, d = 0;
    var fits = bottom - r.top + 32 <= ih;
    if (fits && r.top < 16) d = r.top - 16;
    else if (bottom > ih - 16) d = bottom - (ih - 16);
    if (d) window.scrollBy({ top: d, behavior: reduce.matches ? 'auto' : 'smooth' });
  }

  /* ---------- drawers ---------- */
  var I = {
    prev: '<svg viewBox="0 0 24 24"><path d="M14.5 6.5L9 12l5.5 5.5"/></svg>',
    next: '<svg viewBox="0 0 24 24"><path d="M9.5 6.5L15 12l-5.5 5.5"/></svg>',
    plus: '<svg viewBox="0 0 24 24"><path d="M12 5.5v13M5.5 12h13"/></svg>',
    pin: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 4h10v16l-5-3.500L7 20z"/></svg>',
    eye: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 12s3.500-6 9-6 9 6 9 6-3.500 6-9 6-9-6-9-6z"/><circle cx="12" cy="12" r="2.500"/></svg>',
    undo: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 8h7a4.500 4.500 0 0 1 0 9H9"/><path d="m11 5-3 3 3 3"/></svg>',
    flip: '<svg viewBox="0 0 24 24"><path d="M12 3.5v17" stroke-dasharray="1.5 2.5"/><path d="M9 7.5L4 17h5z"/><path d="M15 7.5l5 9.5h-5z"/></svg>'
  };
  var rng = function (k, label, min, max, step) { return '<div class="asp-c" data-r><div class="asp-ch"><span>' + label + '</span><output data-o="' + k + '"></output></div><input type="range" data-k="' + k + '" min="' + min + '" max="' + max + '" step="' + (step || 1) + '" aria-label="' + label + '"></div>'; };
  var seg = function (label, k, opts) { return '<div class="asp-seg" role="group" aria-label="' + label + '">' + opts.map(function (o) { return '<button type="button" data-set="' + k + ':' + o[0] + '">' + o[1] + '</button>'; }).join('') + '</div>'; };
  function swatches() {
    var out = SW.filter(function (w) { return HEXRE.test(w[0]); });
    return out;
  }
  var sws = function (label, k) { return '<div class="asp-sws" role="group" aria-label="' + label + '">' + swatches().map(function (w) { return '<button type="button" data-set="' + k + ':' + w[0] + '" data-sw="' + w[0] + '" aria-label="' + w[1] + '"></button>'; }).join('') + '</div>'; };
  var RST = '<button type="button" class="asp-ib asp-rst" data-act="reset" data-tip="Reset to defaults" aria-label="Reset"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12a7 7 0 1 0 2.2-5.1"/><path d="M5 4.5v3.4h3.4"/></svg><span class="asp-ibl" aria-hidden="true">Reset</span></button>';
  var foot = function (extra) { return '<div class="asp-foot" data-r>' + (extra || '') + '<span></span>' + RST + '</div>'; };
  var info = function (text) { return '<button type="button" class="asp-info" data-tap data-tip="' + text + '" aria-label="' + text + '">' + INFO + '</button>'; };

  var PANES = {
    images: function () {
      var f = function (k, label) { return '<button type="button" data-flt="' + k + '" aria-pressed="false">' + label + '<span class="asp-nm"></span></button>'; };
      return '<div class="asp-line asp-hd" data-r><b class="asp-cnt"></b>' + info(TIP_INFO) + '<span class="asp-grow"></span>' +
        '<span class="asp-seg" role="group" aria-label="Show">' + f('all', 'All') + f('kept', 'Kept') + f('rest', 'Not kept') + '</span></div>' +
        '<div class="asp-grid" role="list" aria-label="Images for this slot"><div class="asp-empty" hidden><b></b><span></span></div></div><div class="asp-fr" data-r hidden></div>' +
        '<div class="asp-line asp-capl" data-r><span class="asp-capt asp-grow"></span><span class="asp-nav">' +
        '<button type="button" class="asp-ib" data-act="prev" data-tip="Previous image" aria-label="Previous image">' + I.prev + '</button><span class="asp-n"></span>' +
        '<button type="button" class="asp-ib" data-act="next" data-tip="Next image" aria-label="Next image">' + I.next + '</button></span></div>' +
        '<div class="asp-line asp-rml" data-r><span class="asp-rmt asp-grow" data-tip="' + TIP_REMOVED + '"></span>' +
        '<button type="button" class="asp-tx" data-act="undo" data-tip="Put back the last removal (Z)">' + I.undo + 'Undo</button>' +
        '<button type="button" class="asp-tx" data-act="restoreall" data-tip="Put back every removed image">Restore all</button></div>' +
        '<div class="asp-kf" data-r><button type="button" class="asp-btn" data-act="clear" aria-disabled="true"><span class="asp-clr"></span></button><span class="asp-grow"></span>' +
        '<button type="button" class="asp-btn" data-act="more" aria-expanded="false" aria-controls="asp-exp">' + I.search + 'Search again</button></div>';
    },
    search: function () {
      var seg = KINDS3.map(function (k) { return '<button type="button" role="radio" data-kind="' + k[0] + '" aria-checked="false" tabindex="-1">' + k[1] + '</button>'; }).join('');
      return '<div class="asp-sch"><div class="asp-sform">' +
        '<span class="asp-sl" id="asp-skl">Kind</span><div class="asp-line" data-r><div class="asp-seg" role="radiogroup" aria-labelledby="asp-skl">' + seg + '</div>' + info(TIP_KIND) + '</div>' +
        '<label class="asp-sl asp-lf" for="asp-sin">This image</label><div class="asp-sfd asp-sbr" data-r><input class="asp-sin" id="asp-sin" type="text" autocomplete="off" spellcheck="false" placeholder="Say what this image shows"><span class="asp-snum" data-tip="Characters used of the brief limit"></span></div>' +
        '<label class="asp-sl" for="asp-ssel">Style</label><div data-r><div class="asp-line"><select class="asp-sel" id="asp-ssel"></select><span class="asp-avoid"></span></div><div class="asp-chips"></div></div>' +
        '<span class="asp-sl asp-lq">Searching for</span><div class="asp-qbox" data-r><div class="asp-qtx" aria-live="polite"></div><div class="asp-meter"><i></i></div>' +
        '<div class="asp-leg"><span><em></em>Yours</span><span><u></u>From the style</span><span class="asp-grow"></span><span class="asp-slen"></span></div><div class="asp-swarn" hidden></div></div>' +
        '<div class="asp-crit"></div>' +
        '</div><div class="asp-sside"><div class="asp-sst" data-r hidden></div>' +
        '<button type="button" class="asp-btn asp-pri" data-act="send" id="asp-sgo" data-r>' + I.search + 'Search again</button>' +
        '<button type="button" class="asp-btn" data-act="like" id="asp-slike" data-r></button>' +
        '<div class="asp-hist" hidden><span class="asp-sl asp-hh"></span><div class="asp-hl" role="list"></div></div>' +
        '<p class="asp-snote">Claude runs the search and adds what it finds to this image. An image holds up to 60.</p></div></div>';
    },
    position: function () {
      return '<div class="asp-g">' + rng('zoom', 'Zoom', 100, 300, 5) + rng('radius', 'Radius', 0, 48, 1) + '</div>' +
        '<div class="asp-line" data-r>' + seg('Fit', 'fit', [['cover', 'Fill'], ['contain', 'Fit']]) +
        '<span class="asp-grow"></span><button type="button" class="asp-ib" data-set="flip:toggle" aria-label="Flip horizontally" data-tip="Flip horizontally">' + I.flip + '</button>' + info('Drag the puck or click the image') + RST + '</div>';
    },
    colour: function () {
      return '<div class="asp-line" data-r><button type="button" class="asp-swi" role="switch" data-set="mono:toggle"><span>Black and white</span><span class="asp-trk" aria-hidden="true"></span></button></div>' +
        '<div class="asp-g">' + rng('sat', 'Saturation', 0, 200, 5) + rng('bright', 'Brightness', 50, 150, 1) + rng('contrast', 'Contrast', 50, 150, 1) + rng('warmth', 'Warmth', -100, 100, 5) + '</div>' +
        '<div class="asp-line" data-r>' + seg('Tone', 'tone', [['none', 'None'], ['tint', 'Tint'], ['duo', 'Duotone']]) + '<span class="asp-grow"></span>' + RST + '</div>' +
        '<div class="asp-sec" data-when="tint"><div class="asp-line">' + sws('Tint colour', 'tint') + '</div>' + rng('tintStrength', 'Strength', 0, 100, 5) + '</div>' +
        '<div class="asp-sec" data-when="duo"><div class="asp-line"><span class="asp-lb">Shadows</span>' + sws('Shadows colour', 'duoS') + '</div><div class="asp-line"><span class="asp-lb">Highlights</span>' + sws('Highlights colour', 'duoH') + '</div></div>';
    },
    scrim: function () {
      var ticks = ''; [0, 90, 180, 270].forEach(function (a) { ticks += '<i style="transform:rotate(' + a + 'deg) translateY(-21px)"></i>'; });
      return '<div class="asp-scr"><div class="asp-dialw" data-r><div class="asp-dial" role="slider" tabindex="0" aria-label="Scrim direction, dark end" aria-valuemin="0" aria-valuemax="359">' + ticks + '<span class="asp-hand"></span></div><span class="asp-deg"></span></div>' +
        '<div class="asp-col">' + rng('scrimStrength', 'Strength', 0, 100, 5) + rng('scrimReach', 'Reach', 10, 100, 5) + '</div></div>' +
        foot('<button type="button" class="asp-tx" data-act="scrimoff" aria-pressed="false">Off</button>');
    },
    effects: function () {
      return '<div class="asp-g asp-gr" style="--c:3">' + rng('opacity', 'Opacity', 0, 100, 1) + rng('blur', 'Blur', 0, 20, 1) + rng('vignette', 'Vignette', 0, 100, 5) + RST + '</div>';
    }
  };
  var FMT = { zoom: function (v) { return v + '%'; }, sat: function (v) { return v + '%'; }, bright: function (v) { return v + '%'; }, contrast: function (v) { return v + '%'; },
    opacity: function (v) { return v + '%'; }, tintStrength: function (v) { return v + '%'; }, scrimStrength: function (v) { return v + '%'; }, scrimReach: function (v) { return v + '%'; },
    vignette: function (v) { return v + '%'; }, blur: function (v) { return v + 'px'; }, radius: function (v) { return v + 'px'; }, warmth: function (v) { return (v > 0 ? '+' : '') + v; } };

  function syncPane() {
    var e = cur(); if (!e) return;
    var s = slots[active], t = e.t, p = expIn, draft = s.state === 'draft';
    p.querySelectorAll('input[data-k]').forEach(function (i) {
      if (document.activeElement !== i) i.value = t[i.dataset.k];
      i.style.setProperty('--p', ((i.value - i.min) / (i.max - i.min) * 100) + '%');
    });
    p.querySelectorAll('output[data-o]').forEach(function (o) { var k = o.dataset.o; o.textContent = (FMT[k] || String)(t[k]); });
    p.querySelectorAll('[data-set]').forEach(function (b) {
      var i = b.dataset.set.indexOf(':'), k = b.dataset.set.slice(0, i), v = b.dataset.set.slice(i + 1);
      var on = v === 'toggle' ? !!t[k] : String(t[k]).toLowerCase() === v.toLowerCase();
      b.setAttribute(b.getAttribute('role') === 'switch' ? 'aria-checked' : 'aria-pressed', String(on));
    });
    p.querySelectorAll('[data-sw]').forEach(function (b) { b.style.background = b.dataset.sw; });
    p.querySelectorAll('[data-when]').forEach(function (el) { el.hidden = t.tone !== el.dataset.when; });
    if (gridEl()) { syncGrid(); refreshCurate(); }
    var locked = !draft;
    if (q('[data-pane="search"]', p)) syncSearch();
    p.querySelectorAll('input[data-k],[data-set],[data-act="reset"],[data-act="scrimoff"]').forEach(function (b) { b.disabled = locked; });
    var ln = q('.asp-lockn', p); if (ln) ln.hidden = !locked;
    var dial = q('.asp-dial', p);
    if (dial) {
      dial.setAttribute('aria-disabled', String(locked)); dial.tabIndex = locked ? -1 : 0; dial.style.opacity = locked ? '.4' : ''; dial.style.cursor = locked ? 'not-allowed' : '';
      dial.setAttribute('aria-valuenow', t.scrimAngle);
      dial.setAttribute('aria-valuetext', t.scrimAngle + ' degrees');
      q('.asp-hand', dial).style.transform = 'rotate(' + t.scrimAngle + 'deg)';
      q('.asp-deg', p).textContent = t.scrimAngle + '°';
      q('[data-act="scrimoff"]', p).setAttribute('aria-pressed', String(!t.scrimOn));
      q('.asp-pane', expIn).classList.toggle('asp-off', !t.scrimOn);
    }
  }

  /* ---------- drawer motion ----------
     .asp-exp animates height only. It has no padding, border or margin of its own and the panel has no
     gap, so nothing is left over at 0 and nothing vanishes after the motion ends: all of that padding lives
     in .asp-exp-in, inside the animating element. Every from and to height is read with
     getBoundingClientRect (fractions kept), and the end value equals the auto height it hands over to. */
  var pane = function () { return expIn.firstElementChild; };
  function renderPane(name) {
    expIn.textContent = '';
    var p = h('<div class="asp-pane" data-pane="' + name + '"><p class="asp-lockn" hidden>Locked</p>' + PANES[name]() + '</div>');
    expIn.appendChild(p);
    exp.setAttribute('aria-label', TOOL_NAMES[name]);
    if (name === 'images') buildThumbs();
    if (name === 'search') initSearch();
    syncPane();
    if (name === 'images' && curC(slots[active])) scrollToTile(curC(slots[active]).id, false);
  }
  function showExp() { exp.style.visibility = 'visible'; exp.inert = false; }
  function hideExp() { strip.dataset.wide = ''; exp.style.transition = 'none'; exp.style.height = '0px'; exp.style.visibility = 'hidden'; exp.inert = true; expIn.textContent = ''; }
  function freeze() {
    var hh = exp.getBoundingClientRect().height;
    clearTimeout(endTimer);
    if (endHandler) { exp.removeEventListener('transitionend', endHandler); endHandler = null; }
    exp.style.transition = 'none';
    exp.style.height = hh + 'px';
    void exp.offsetWidth;
    return hh;
  }
  function animateHeight(to, dur, ease, my, done) {
    // this call is the animation that runs last, so it is the one that must settle the drawer: a resize started
    // while the caller was preparing (a pane redraw calling softReflow) has bumped gen since the caller read it,
    // and with the stale value fin would return early and leave the drawer at a fixed height
    my = gen;
    // an animation still running is replaced: drop its listener and timer, or its stale handler would later
    // remove this one's and the drawer would never settle back to auto
    if (endHandler) { exp.removeEventListener('transitionend', endHandler); endHandler = null; }
    clearTimeout(endTimer);
    var fin = function () {
      if (endHandler) { exp.removeEventListener('transitionend', endHandler); endHandler = null; }
      clearTimeout(endTimer);
      if (my !== gen) return;
      exp.style.transition = 'none';
      done();
    };
    endHandler = function (ev) { if (ev.target === exp && ev.propertyName === 'height') fin(); };
    exp.addEventListener('transitionend', endHandler);
    endTimer = setTimeout(fin, dur + 100);
    exp.style.transition = 'height ' + dur + 'ms ' + ease;
    exp.style.height = to + 'px';
  }
  var settle = function () { exp.style.height = 'auto'; };
  function ripple(els) {
    if (reduce.matches) return;
    els = els || (pane() ? pane().querySelectorAll('[data-r]') : []);
    Array.prototype.forEach.call(els, function (el, i) {
      el.animate([{ opacity: 0, transform: 'translateY(3px)' }, { opacity: 1, transform: 'translateY(0)' }],
        { duration: DUR.item, delay: Math.min(i, 10) * DUR.stagger, easing: EASE_OUT, fill: 'backwards' });
    });
  }
  function fadeOut(my, then) {
    var p = pane();
    if (!p) { if (then) then(); return; }
    var from = getComputedStyle(p).opacity;
    p.getAnimations({ subtree: true }).forEach(function (a) { a.cancel(); });
    var a = p.animate([{ opacity: from }, { opacity: 0 }], { duration: DUR.out, easing: 'ease-out', fill: 'forwards' });
    a.onfinish = function () { if (my === gen && then) then(); };
  }
  var toolBtn = function (name) { return q('[data-tool="' + name + '"]', row); };
  function focusFirst() { var f = expIn.querySelector('.asp-sin:not(:disabled)') || expIn.querySelector("button:not(:disabled),input:not(:disabled),[tabindex='0']"); if (f) f.focus({ preventScroll: true }); }
  /* A drawer that would open past the bottom of the window scrolls the page just enough to show it. */
  function keepInView(targetH) {
    var sr = strip.getBoundingClientRect();
    var bottom = sr.bottom - expIn.parentNode.getBoundingClientRect().height + targetH;
    var over = bottom - (window.innerHeight - 16);
    if (over > 0 && !isPhone()) window.scrollBy({ top: over, behavior: reduce.matches ? 'auto' : 'smooth' });
  }
  var slideTimer = 0;
  function setTool(next, opts) {
    opts = opts || {};
    if (!active) return;
    if (next === tool && !opts.force) next = null;
    var my = ++gen, prev = tool;
    tool = next;
    var wide = next === 'search' ? '1' : '';
    if (wide !== strip.dataset.wide && !reduce.matches && !opts.instant && !isPhone()) {
      // the strip's left edge eases with its width (same time and curve), so the right edge never leads or lags it
      strip.dataset.slide = '1';
      clearTimeout(slideTimer);
      slideTimer = setTimeout(function () { delete strip.dataset.slide; }, 320);
    }
    strip.dataset.wide = wide;
    place();
    if (next === 'search') loadStyles().catch(function () {});
    if (next === 'images') ms(active).fresh = 0;
    updateBadge();
    hideCap(true);
    row.querySelectorAll('[data-tool]').forEach(function (b) { b.setAttribute('aria-expanded', String(b.dataset.tool === tool)); });
    draw(active);
    if (!next && prev && expIn.contains(document.activeElement)) toolBtn(prev).focus({ preventScroll: true });
    if (reduce.matches || opts.instant) {
      freeze();
      if (next) { showExp(); renderPane(next); settle(); if (!reduce.matches && opts.ripple) ripple(); if (opts.kbd) focusFirst(); }
      else hideExp();
      return;
    }
    // the first Search open waits (at most 400 ms) for the styles, so the drawer eases once to its full height
    // and does not ease to a short pane and then again to the full one when they arrive
    if (next === 'search' && !SEARCH.styles && SEARCH.loading) {
      freeze();                                        // the old pane keeps its height while the strip widens under it
      var ran = false, run = function () { if (ran || my !== gen) return; ran = true; swap(next, opts, my); };
      SEARCH.loading.then(run, run);
      setTimeout(run, 400);
      return;
    }
    swap(next, opts, my);
  }
  function swap(next, opts, my) {
    var from = freeze();
    if (next && (!pane() || from < 1)) {
      showExp(); renderPane(next);
      keepInView(expIn.getBoundingClientRect().height);
      animateHeight(expIn.getBoundingClientRect().height, DUR.open, EASE_OUT, my, settle);
      ripple();
      if (opts.kbd) focusFirst();
    } else if (!next) {
      leaving = my;
      fadeOut(my);
      animateHeight(0, DUR.close, EASE_OUT, my, function () { leaving = 0; hideExp(); });
    } else {
      showExp();
      leaving = my;
      fadeOut(my, function () {
        leaving = 0;
        renderPane(next);
        keepInView(expIn.getBoundingClientRect().height);
        animateHeight(expIn.getBoundingClientRect().height, DUR.swap, EASE_DRAWER, my, settle);
        ripple();
        if (opts.kbd) focusFirst();
      });
    }
  }
  /* the same drawer changes size (Tone sections shown or hidden): ease the height, ripple what appeared */
  function resizePane() {
    var vis = function () { return Array.prototype.filter.call(expIn.querySelectorAll('[data-when]'), function (el) { return !el.hidden; }); };
    var before = vis();
    if (reduce.matches || (leaving && leaving === gen)) { syncPane(); return; }   // mid-switch: the switch carries the height
    var my = ++gen;
    freeze();
    syncPane();
    var shown = vis().filter(function (el) { return before.indexOf(el) < 0; });
    animateHeight(expIn.getBoundingClientRect().height, DUR.resize, EASE_DRAWER, my, settle);
    shown.forEach(function (el) { ripple(el.children); });
  }

  /* ---------- images: the shortlist ----------
     Click a thumbnail to try it on the page. The bookmark keeps it; the X takes it out of this slot. Clear the rest takes out
     everything not kept. A removal is one request to the helper, which keeps the full record privately so Undo and Restore all
     work after a reload. Every change that adds, hides or removes tiles goes through curateChange: the tiles glide to their new
     places and the drawer's height eases to its new natural height, so nothing steps after the motion stops. */
  var WHYTXT = { author: 'Same author', series: 'Matches style', terms: 'Matches style' };
  var TIP_INFO = 'Click an image to try it on the page. The bookmark keeps it. Clear the rest removes everything you have not kept.';
  var TIP_REMOVED = 'Removed images are hidden from this slot only and never come back in a later search. Undo brings them back.';
  var capHover = null;
  var gridEl = function () { return q('.asp-grid', expIn); };
  var tileEl = function (id) { var g = gridEl(); return g && q('.asp-tile[data-id="' + id + '"]', g); };
  var byId = function (s, id) { for (var i = 0; i < s.candidates.length; i++) if (s.candidates[i].id === id) return s.candidates[i]; return null; };
  var curC = function (s) { return s.candidates[s.index] || null; };
  var inFilter = function (c) { var f = ms(active).flt; return f === 'all' || (f === 'kept') === !!c.kept; };
  var shownIn = function (s) { return s.candidates.filter(inFilter); };
  function tally(s) { var k = 0; s.candidates.forEach(function (c) { if (c.kept) k++; }); return { all: s.candidates.length, kept: k, rest: s.candidates.length - k }; }
  function makeTile(c) {
    var d = h('<div class="asp-tile" role="listitem" data-r><button type="button" class="asp-try" aria-pressed="false" tabindex="-1"><img alt="" draggable="false"></button>' +
      '<span class="asp-onp" aria-hidden="true">' + I.eye + '</span><span class="asp-rsn" hidden></span>' +
      '<button type="button" class="asp-tact asp-pin" aria-pressed="false" tabindex="-1" data-tip="Keep (K)">' + I.pin + '</button>' +
      '<button type="button" class="asp-tact asp-x" tabindex="-1" data-tip="Remove from this slot (Delete)">' + I.x + '</button></div>');
    d.dataset.id = c.id;
    var im = q('img', d); im.referrerPolicy = 'no-referrer'; im.setAttribute('src', c.img);
    return d;
  }
  function syncTile(d, c, s) {
    var on = curC(s) === c, lk = s.state !== 'draft', who = c.title + (c.author ? ' by ' + c.author : '');
    d.dataset.on = on ? '1' : '0'; d.dataset.kept = c.kept ? '1' : '0';
    var t = q('.asp-try', d), rs = q('.asp-rsn', d), pin = q('.asp-pin', d), x = q('.asp-x', d);
    t.setAttribute('aria-pressed', String(on)); t.disabled = lk;
    t.setAttribute('aria-label', who + (c.why && WHYTXT[c.why] ? ', ' + WHYTXT[c.why].toLowerCase() : '') + (on ? ', showing on the page' : ''));
    rs.hidden = !(c.why && WHYTXT[c.why]); rs.textContent = rs.hidden ? '' : WHYTXT[c.why];
    pin.setAttribute('aria-pressed', String(!!c.kept)); pin.disabled = lk;
    pin.setAttribute('aria-label', 'Keep ' + who); pin.dataset.tip = c.kept ? 'Kept (K to undo)' : 'Keep (K)';
    x.setAttribute('aria-label', 'Remove ' + who);
    x.disabled = lk || s.candidates.length < 2;
    x.dataset.tip = s.candidates.length < 2 ? 'Keep at least one image in the slot' : 'Remove from this slot (Delete)';
  }
  /* the tiles follow the slot's candidates: new ones made, gone ones dropped, the order kept, the filter applied */
  function syncGrid() {
    var s = slots[active], g = gridEl(), have = {}, want = {};
    Array.prototype.forEach.call(g.querySelectorAll('.asp-tile'), function (d) { have[d.dataset.id] = d; });
    s.candidates.forEach(function (c) { want[c.id] = 1; });
    Object.keys(have).forEach(function (id) { if (!want[id]) have[id].remove(); });
    var prev = null;
    s.candidates.forEach(function (c) {
      var d = have[c.id] || makeTile(c), ref = prev ? prev.nextSibling : g.firstChild;
      if (d !== ref) g.insertBefore(d, ref);
      d.hidden = !inFilter(c);
      syncTile(d, c, s);
      prev = d;
    });
    rove();
  }
  /* one tab stop for the grid: the tile that has focus, else the one showing, else the first */
  function rove(id) {
    var g = gridEl(); if (!g) return;
    var s = slots[active], tiles = Array.prototype.filter.call(g.querySelectorAll('.asp-tile'), function (d) { return !d.hidden; });
    var f = document.activeElement && document.activeElement.closest ? document.activeElement.closest('.asp-tile') : null;
    var at = (id && tileEl(id)) || (f && !f.hidden && f) || (curC(s) && tileEl(curC(s).id)) || tiles[0];
    if (at && at.hidden) at = tiles[0];
    Array.prototype.forEach.call(g.querySelectorAll('.asp-tile'), function (d) {
      Array.prototype.forEach.call(d.querySelectorAll('button'), function (b) { b.tabIndex = d === at ? 0 : -1; });
    });
  }
  function scrollToTile(id, smooth) {
    var g = gridEl(), d = tileEl(id);
    if (!g || !d || d.hidden) return;
    var tr = d.getBoundingClientRect(), gr = g.getBoundingClientRect(), y = g.scrollTop;
    if (tr.top < gr.top + 3) y += tr.top - gr.top - 3; else if (tr.bottom > gr.bottom - 3) y += tr.bottom - gr.bottom + 3; else return;
    g.scrollTo({ top: y, behavior: smooth && !reduce.matches ? 'smooth' : 'auto' });
  }
  function paintCap() {
    var c = capEl(), s = slots[active]; if (!c) return;
    if (capHover && s.candidates.indexOf(capHover) < 0) capHover = null;   // the one under the pointer was just removed
    var it = capHover || curC(s);
    c.textContent = '';
    if (!it) return;
    var b = document.createElement('b'); b.textContent = it.title;
    c.appendChild(b); c.appendChild(document.createTextNode(it.author ? ' by ' + it.author : ''));
  }
  var capEl = function () { return q('.asp-capt', expIn); };
  function showCap(th) { capHover = byId(slots[active], th.dataset.id); paintCap(); }
  function hideCap(force) { if (!capHover && !force) return; capHover = null; if (active && capEl()) paintCap(); }
  /* every number, label and disabled state in the drawer, from the slot */
  function refreshCurate() {
    var s = slots[active], t = tally(s), c = ms(active), lk = s.state !== 'draft', sh = shownIn(s), cc = curC(s);
    var cnt = q('.asp-cnt', expIn); if (!cnt) return;
    cnt.textContent = t.kept + ' kept of ' + t.all;
    Array.prototype.forEach.call(expIn.querySelectorAll('[data-flt]'), function (b) {
      b.setAttribute('aria-pressed', String(b.dataset.flt === c.flt)); q('.asp-nm', b).textContent = String(t[b.dataset.flt]);
    });
    var cl = q('[data-act="clear"]', expIn), none = t.kept === 0, off = lk || none || t.rest === 0;
    q('.asp-clr', cl).textContent = 'Clear the rest (' + t.rest + ')';
    cl.setAttribute('aria-disabled', String(off));
    cl.dataset.tip = lk ? 'Unlock this image to remove images' : none ? 'Keep at least one image first' : t.rest === 0 ? 'Everything here is kept' : 'Removes every image you have not kept. Undo brings them back';
    var ag = q('[data-act="more"]', expIn);
    ag.setAttribute('aria-expanded', String(c.fr === 'field')); ag.setAttribute('aria-disabled', String(lk || c.fr === 'status'));
    ag.dataset.tip = lk ? 'Unlock this image to search again' : 'Ask Claude for more images';
    paintCap();
    var at = cc ? sh.indexOf(cc) + 1 : 0, n = q('.asp-n', expIn);
    n.textContent = at + ' of ' + sh.length;
    expIn.querySelectorAll('[data-act="prev"],[data-act="next"]').forEach(function (b) { b.disabled = lk || sh.length < 1 || (sh.length < 2 && at === 1); });
    var rm = (s.removed || []).length, last = c.undo && c.undo.length ? c.undo[c.undo.length - 1].length : 1, rt = q('.asp-rmt', expIn);
    rt.textContent = '';
    if (rm) { var b = document.createElement('b'); b.textContent = rm + ' removed'; rt.appendChild(b); rt.appendChild(document.createTextNode(' from this slot')); } else rt.textContent = 'Nothing removed';
    q('[data-act="undo"]', expIn).disabled = lk || !rm;
    q('[data-act="restoreall"]', expIn).disabled = lk || rm <= last;
    var em = q('.asp-empty', expIn);
    em.hidden = sh.length > 0;
    if (!sh.length) { q('b', em).textContent = c.flt === 'kept' ? 'Nothing kept yet' : 'Nothing left to sort'; em.lastChild.textContent = c.flt === 'kept' ? 'Use the bookmark on an image, or press K.' : 'Every image is kept.'; }
  }
  function buildThumbs() { syncGrid(); renderFr(); }
  /* tiles glide to their new places (FLIP); the drawer's height eases from the old to the new natural height */
  function curateChange(fn) {
    var g = gridEl();
    reflow(function () {
      var first = new Map(), kids = Array.prototype.slice.call(g.children);
      kids.forEach(function (k) { first.set(k, k.getBoundingClientRect()); });
      fn();
      if (reduce.matches) return;
      Array.prototype.forEach.call(g.children, function (k) {
        var f = first.get(k), l = k.getBoundingClientRect();
        if (!l.width) return;
        if (!f || !f.width) { if (k.classList.contains('asp-tile')) k.animate([{ opacity: 0, transform: 'scale(.96)' }, { opacity: 1, transform: 'none' }], { duration: 180, easing: EASE_OUT }); return; }
        var dx = f.left - l.left, dy = f.top - l.top;
        if (dx || dy) k.animate([{ transform: 'translate(' + dx + 'px,' + dy + 'px)' }, { transform: 'none' }], { duration: 220, easing: EASE_OUT });
      });
    });
  }
  function copyText(text) {
    var fallback = function () {
      var ta = document.createElement('textarea'); ta.value = text; ta.setAttribute('readonly', '');
      ta.style.cssText = 'position:fixed;left:-9999px;top:0'; root.appendChild(ta); ta.select();
      try { document.execCommand('copy'); } catch (x) { /* nothing more to try */ }
      ta.remove();
    };
    try { navigator.clipboard.writeText(text).catch(fallback); } catch (x) { fallback(); }
  }
  /* "Search again" on the Images pane opens the Search tool, where the words, kind and style are set */
  function more() {
    if (slots[active].state !== 'draft') return;
    setTool('search', { kbd: true });
  }
  function setFilter(f) {
    var c = ms(active); if (c.flt === f) return;
    c.flt = f;
    curateChange(function () { syncGrid(); refreshCurate(); });
    var cc = curC(slots[active]); if (cc && inFilter(cc)) scrollToTile(cc.id, false);
  }
  function toggleKeep(id, focusNext) {
    var s = slots[active]; if (s.state !== 'draft') return;
    var c = byId(s, id); if (!c) return;
    if (c.kept) delete c.kept; else c.kept = true;
    send(active, c.kept ? { keep: [id] } : { unkeep: [id] });
    sr.textContent = c.kept ? 'Kept' : 'Not kept';
    var hide = !inFilter(c), nx = hide ? nextShown(id) : null;
    if (hide) curateChange(function () { syncGrid(); refreshCurate(); }); else { syncGrid(); refreshCurate(); }
    if (hide && nx && focusNext) focusTile(nx);
  }
  function nextShown(id) {
    var g = gridEl(), tiles = Array.prototype.filter.call(g.querySelectorAll('.asp-tile'), function (d) { return !d.hidden; });
    var i = tiles.indexOf(tileEl(id));
    var n = tiles[i + 1] || tiles[i - 1];
    return n ? n.dataset.id : null;
  }
  function focusTile(id, sel) { var d = tileEl(id); if (!d) return; rove(id); var b = q(sel || '.asp-try', d); if (b) b.focus({ preventScroll: true }); scrollToTile(id, true); }
  /* take these out of the slot. The one showing moves to the next that is left (else the last), as the helper does */
  function removeIds(ids, focusNext) {
    var s = slots[active]; if (s.state !== 'draft') return;
    ids = ids.filter(function (id) { return byId(s, id); });
    if (!ids.length) return;
    if (ids.length >= s.candidates.length) { sr.textContent = 'Keep at least one image in the slot'; return; }
    var old = s.candidates.map(function (c) { return c.id; }), cur = curC(s).id, moved = ids.indexOf(cur) > -1;
    var nxId = focusNext || null;
    s.candidates = s.candidates.filter(function (c) { return ids.indexOf(c.id) < 0; });
    s.removed = (s.removed || []).concat(ids);
    var left = s.candidates.map(function (c) { return c.id; }), idx;
    if (moved) {
      var after = old.slice(old.indexOf(cur) + 1).filter(function (id) { return ids.indexOf(id) < 0; });
      idx = after.length ? left.indexOf(after[0]) : left.length - 1;
    } else idx = left.indexOf(cur);
    s.index = idx;
    var c = ms(active); (c.undo = c.undo || []).push(ids);
    send(active, { remove: ids });
    sr.textContent = ids.length + (ids.length === 1 ? ' image removed' : ' images removed');
    curateChange(function () { syncGrid(); refreshCurate(); });
    if (moved) { draw(active); renderStrip(); renderList(); }
    if (nxId && tileEl(nxId)) focusTile(nxId);
    renderList();
  }
  function clearRest() {
    var s = slots[active];
    if (s.state !== 'draft' || !tally(s).kept) return;
    var ids = s.candidates.filter(function (c) { return !c.kept; }).map(function (c) { return c.id; });
    if (!ids.length) return;
    removeIds(ids);
    var u = q('[data-act="undo"]', expIn); if (u && !u.disabled) u.focus({ preventScroll: true });
  }
  /* put them back: the helper holds the records, so the answer is the slot as it now is */
  function restoreIds(ids, all) {
    var s = slots[active]; if (s.state !== 'draft' || !ids.length) return;
    var id = active, c = ms(id);
    if (all) c.undo = [];
    send(id, { restore: ids }, true);
    sr.textContent = ids.length + (ids.length === 1 ? ' image restored' : ' images restored');
  }
  function undo() {
    var s = slots[active]; if (!s || s.state !== 'draft' || !(s.removed || []).length) return;
    var c = ms(active);
    if (!(c.undo && c.undo.length)) {   /* after a reload the stack is empty: the helper knows the whole last removal */
      send(active, { restore_last: true }, true);
      sr.textContent = 'Last removal restored';
      return;
    }
    var ids = c.undo.pop();
    restoreIds(ids.filter(function (i) { return s.removed.indexOf(i) > -1; }), false);
  }
  function restoreAll() { var s = slots[active]; if (s && s.state === 'draft' && (s.removed || []).length) restoreIds(s.removed.slice(), true); }
  /* the slot as the helper has it: used after a restore, and to recover when a save did not go through */
  function adopt(id, n) {
    var s = slots[id]; if (!s || !n || !Array.isArray(n.candidates)) return;
    if (n.searches) s.searches = n.searches;
    s.candidates = n.candidates; s.removed = n.removed || []; s.index = Math.min(Math.max(0, n.index || 0), Math.max(0, n.candidates.length - 1));
    if (E[id]) draw(id);
    if (active === id) {
      renderStrip(); renderList();
      if (tool === 'search' && q('[data-pane="search"]', expIn)) softReflow(function () { paintHist(id); });
      if (tool === 'images' && gridEl()) {
        curateChange(function () { syncGrid(); refreshCurate(); });
        var cc = curC(s); if (cc) scrollToTile(cc.id, false);
      }
    }
  }
  /* one image to try: set it, and show it */
  function tryId(id) {
    var s = slots[active]; if (s.state !== 'draft') return;
    var i = s.candidates.indexOf(byId(s, id)); if (i < 0) return;
    pick(i);
  }
  /* previous and next walk the images the filter shows */
  function stepShown(d) {
    var s = slots[active], sh = shownIn(s); if (!sh.length) return;
    var cc = curC(s), i = sh.indexOf(cc), n;
    if (i > -1) n = sh[(i + d + sh.length) % sh.length];
    else if (d > 0) n = sh.filter(function (c) { return s.candidates.indexOf(c) > s.index; })[0] || sh[0];
    else { var bef = sh.filter(function (c) { return s.candidates.indexOf(c) < s.index; }); n = bef.length ? bef[bef.length - 1] : sh[sh.length - 1]; }
    pick(s.candidates.indexOf(n));
  }

  /* ---------- open and close the strip ---------- */
  function open(id, kbd) {
    if (active === id || !E[id]) return;
    if (fctx) closeFind(false, true);
    if (active) close(false, true);
    clearTimeout(leaveTimer);
    active = id; compare = false;
    loadStyles().catch(function () {});
    strip.dataset.mode = 'slot';
    hideChip(true); refreshListener();
    E[id].el.classList.add('asp-sel');
    root.classList.add('asp-open');
    strip.hidden = false; strip.dataset.state = 'enter';
    tool = null;
    renderStrip();
    setTool('images', { instant: true, ripple: true });
    renderStrip();
    void strip.offsetWidth;
    strip.dataset.state = 'open';
    reveal(E[id].el);
    if (isPhone()) {
      root.classList.toggle('asp-devgap', !!document.querySelector('nextjs-portal'));
      document.body.classList.add('asp-sheet-open');
      E[id].el.scrollIntoView({ block: 'start', behavior: reduce.matches ? 'auto' : 'smooth' });
    }
    if (kbd) row.querySelector('button').focus({ preventScroll: true });
    renderList();
  }
  function close(returnFocus, instant) {
    closeMenu(false);
    if (!active) return;
    var id = active, e = E[id];
    hideTip();
    compare = false;
    e.el.classList.remove('asp-sel'); setCompare(e, false);
    active = null; tool = null; gen++;
    freeze();
    draw(id);
    root.classList.remove('asp-open');
    document.body.classList.remove('asp-sheet-open');
    if (instant) { strip.hidden = true; strip.dataset.state = ''; hideExp(); }
    else { strip.dataset.state = 'leave'; leaveTimer = setTimeout(function () { strip.hidden = true; hideExp(); }, isPhone() ? 220 : 140); }
    if (returnFocus) e.el.focus({ preventScroll: true });
    renderList();
  }

  /* ---------- saving ---------- */
  function status(text, bad) { corner.textContent = text; corner.dataset.bad = bad ? '1' : '0'; corner.hidden = !text; }
  function queue(id, patch) {
    pending[id] = Object.assign(pending[id] || {}, patch);
    clearTimeout(saveTimer);
    saveTimer = setTimeout(flush, 300);
  }
  /* saves go one after another per slot, so a keep or a remove never overtakes the index sent just before it */
  var chain = {}, busy = {};
  function post(id, body, thenSlot) {
    var done = function () { busy[id] = Math.max(0, (busy[id] || 1) - 1); };
    busy[id] = (busy[id] || 0) + 1;
    chain[id] = (chain[id] || Promise.resolve()).then(function () {
      return fetch(BASE + '/api/slots/' + encodeURIComponent(id), {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body)
      }).then(function (r) { return r.json().then(function (j) { return [r.ok, j]; }); });
    }).then(function (res) {
      done();
      if (!res[0] || !res[1].ok) throw new Error(res[1] && res[1].error || 'not saved');
      status('');
      if (thenSlot) adopt(id, res[1].slot);
    }, function (err) { done(); throw err; }).catch(function (err) {
      status('Not saved: ' + err.message, true);
      return fetch(BASE + '/slots.json').then(function (r) { return r.json(); }).then(function (d) { if (d.slots && d.slots[id]) adopt(id, d.slots[id]); }).catch(function () { /* the next poll tries again */ });
    });
    return chain[id];
  }
  function flush() {
    var batch = pending; pending = {};
    Object.keys(batch).forEach(function (id) { post(id, batch[id]); });
  }
  /* a keep, unkeep, remove or restore: any look or index change waiting goes first, in order */
  function send(id, body, adoptAnswer) {
    clearTimeout(saveTimer);
    if (pending[id]) { var p = {}; p[id] = pending[id]; delete pending[id]; post(id, p[id]); }
    post(id, body, adoptAnswer);
  }
  function saveLook(id) {
    var t = E[id].t, s = slots[id];
    s.crop = { x: t.focus.x, y: t.focus.y, zoom: Math.round(t.zoom) / 100 };
    s.look = toLook(t);
    queue(id, { crop: s.crop, look: s.look });
  }

  /* ---------- state changes ---------- */
  function setVal(k, raw) {
    if (slots[active].state !== 'draft') return;
    var t = cur().t;
    if (raw === 'toggle') t[k] = !t[k];
    else if (typeof DEF[k] === 'number') t[k] = +raw;
    else t[k] = raw;
    if (k === 'scrimStrength' || k === 'scrimReach' || k === 'scrimAngle') t.scrimOn = true;
    draw(active); saveLook(active);
    if (k === 'tone') resizePane(); else syncPane();
  }
  function pick(i) {
    var s = slots[active]; if (s.state !== 'draft') return;
    var n = s.candidates.length;
    s.index = (i + n) % n;
    draw(active); renderStrip(); syncPane(); renderList();
    var cc = curC(s); if (cc) scrollToTile(cc.id, true);
    queue(active, { index: s.index });
  }
  function setState(st) {
    slots[active].state = st;
    draw(active); renderStrip(); renderList();
    if (expIn.firstElementChild) reflow(syncPane); else syncPane();
    queue(active, { state: st });
  }
  function act(a) {
    var s = active && slots[active];
    if (!s) return;
    switch (a) {
      case 'prev': case 'next': stepShown(a === 'next' ? 1 : -1); break;
      case 'more': if (s.state === 'draft') more(); break;
      case 'clear': clearRest(); break;
      case 'undo': undo(); break;
      case 'restoreall': restoreAll(); break;
      case 'compare': compare = !compare; setCompare(E[active], compare); draw(active); renderStrip(); break;
      case 'lock': setState(s.state === 'draft' ? 'locked' : 'draft'); break;
      case 'download': setState('accepted'); break;
      case 'scrimoff': if (s.state !== 'draft') break; cur().t.scrimOn = !cur().t.scrimOn; draw(active); saveLook(active); syncPane(); break;
      case 'reset': {
        if (s.state !== 'draft') break;
        var t = cur().t, toneBefore = t.tone;
        (KEYS[tool] || []).forEach(function (k) { t[k] = clone(DEF[k]); });
        draw(active); saveLook(active);
        if (t.tone !== toneBefore) resizePane(); else syncPane();
        break;
      }
    }
  }

  /* ---------- events ---------- */
  var tipTimer = 0, warmTimer = 0, warm = false, tipFor = null, lastPtr = 'mouse', escAt = 0;
  var TIPSEL = '#asp-root [data-tip],.asp-pv[data-tip]';
  var tipTarget = function (n) { return n && n.closest ? n.closest(TIPSEL) : null; };
  /* one tooltip for the whole overlay: any [data-tip] inside the overlay, and the Preview mark on the page */
  function showTip(b) {
    if (!root || !b || !b.dataset.tip || !b.isConnected) return;
    tipFor = b;
    tip.classList.toggle('asp-wrap', b.dataset.tip.length > 30);
    tip.classList.toggle('asp-instant', warm || reduce.matches);
    tip.textContent = b.dataset.tip;
    var r = b.getBoundingClientRect(), w = tip.offsetWidth, th = tip.offsetHeight, vw = document.documentElement.clientWidth, vh = window.innerHeight;
    var minL = drw.contains(b) ? 8 : Math.max(8, html.getBoundingClientRect().left + 8);   // never under the drawer
    tip.style.left = Math.max(minL, Math.min(r.left + r.width / 2 - w / 2, vw - w - 8)) + 'px';
    var top = r.top - th - 8;
    if (top < 8) top = r.bottom + 8;
    tip.style.top = Math.max(8, Math.min(top, vh - th - 8)) + 'px';
    tip.classList.add('asp-on'); warm = true;
  }
  function hideTip() { clearTimeout(tipTimer); if (!tip) return; tip.classList.remove('asp-on'); tipFor = null; }
  function wireTips() {
    on(document, 'pointerover', function (ev) {
      if (!root || ev.pointerType !== 'mouse') return;
      var b = tipTarget(ev.target);
      if (!b || b === tipFor) return;
      clearTimeout(tipTimer); clearTimeout(warmTimer);
      if (warm) showTip(b); else tipTimer = setTimeout(function () { showTip(b); }, 400);
    });
    on(document, 'pointerout', function (ev) {
      if (!root || ev.pointerType !== 'mouse') return;
      var b = tipTarget(ev.target);
      if (!b || tipTarget(ev.relatedTarget) === b) return;
      hideTip(); clearTimeout(warmTimer); warmTimer = setTimeout(function () { warm = false; }, 300);
    });
    on(document, 'pointerdown', function (ev) {
      if (!root) return;
      lastPtr = ev.pointerType || 'mouse';
      var t = ev.target.closest ? ev.target.closest('[data-tap],.asp-pv') : null;
      if (t && t === tipFor && lastPtr !== 'mouse') return;   // a tap on the open info mark toggles it in the click below
      hideTip();
    }, true);
    on(document, 'click', function (ev) {
      if (!root || !ev.target.closest) return;
      var b = ev.target.closest('#asp-root [data-tap],.asp-pv[data-tip]');
      if (!b || ev.detail === 0) return;
      if (lastPtr === 'mouse') { if (!b.classList.contains('asp-pv')) showTip(b); return; }
      if (tipFor === b && tip.classList.contains('asp-on')) hideTip(); else showTip(b);   // touch has no hover: a tap toggles
    }, true);
    on(document, 'focusin', function (ev) { var b = root && tipTarget(ev.target); if (b && b.matches(':focus-visible') && Date.now() - escAt > 150) showTip(b); });   // focus handed back by Escape stays quiet
    on(document, 'focusout', function (ev) { if (root && tipTarget(ev.target) === tipFor) hideTip(); });
    on(document, 'keydown', function (ev) { if (ev.key === 'Escape') { escAt = Date.now(); hideTip(); } });
    on(window, 'scroll', hideTip, { passive: true, capture: true });
  }
  var snapA = function (a) { a = ((Math.round(a) % 360) + 360) % 360; var ss = [0, 90, 180, 270, 360]; for (var i = 0; i < ss.length; i++) if (Math.abs(a - ss[i]) <= 4) return ss[i] % 360; return a; };
  var dialDrag = false;
  var dialAt = function (dial, ev) { var r = dial.getBoundingClientRect(); return snapA(Math.atan2(ev.clientX - (r.left + r.width / 2), -(ev.clientY - (r.top + r.height / 2))) * 180 / Math.PI); };

  /* the More menu (phone only): Compare and Lock live here when the row has no room for them. */
  function menuEl() { return q('.asp-menu'); }
  function menuBtn() { return q('.asp-mbtn'); }
  function closeMenu(refocus) {
    var m = menuEl(), b = menuBtn(); if (!m || m.dataset.open !== '1') return;
    m.dataset.open = '0'; b.setAttribute('aria-expanded', 'false');
    if (refocus) b.focus({ preventScroll: true });
  }
  function openMenu(first) {
    var m = menuEl(), b = menuBtn(); hideTip();
    m.dataset.open = '1'; b.setAttribute('aria-expanded', 'true');
    var items = m.querySelectorAll('.asp-mi'); items.forEach(function (i) { i.tabIndex = -1; });
    if (first !== null) { var it = items[first || 0]; it.tabIndex = 0; it.focus({ preventScroll: true }); }
  }
  function wireMenu() {
    strip.addEventListener('click', function (ev) {
      var mb = ev.target.closest('[data-more]');
      if (mb) { ev.preventDefault(); if (menuEl().dataset.open === '1') closeMenu(false); else openMenu(ev.detail === 0 ? 0 : null); return; }
      if (ev.target.closest('.asp-mi')) closeMenu(ev.detail === 0);
    }, true);
    strip.addEventListener('keydown', function (ev) {
      var m = menuEl(); if (!m || m.dataset.open !== '1') return;
      var items = Array.prototype.slice.call(m.querySelectorAll('.asp-mi')), i = items.indexOf(document.activeElement);
      if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); hideTip(); closeMenu(true); return; }
      if (ev.key === 'Tab') { closeMenu(false); return; }
      var to = { ArrowDown: i + 1, ArrowUp: i - 1, Home: 0, End: items.length - 1 }[ev.key];
      if (to === undefined || !items.length) return;
      ev.preventDefault();
      if (ev.key === 'ArrowDown' && i === items.length - 1) to = 0;
      if (ev.key === 'ArrowUp' && i <= 0) to = items.length - 1;
      items.forEach(function (n) { n.tabIndex = -1; }); items[to].tabIndex = 0; items[to].focus({ preventScroll: true });
    });
    on(document, 'pointerdown', function (ev) { if (root && !(ev.target.closest && ev.target.closest('.asp-mw'))) closeMenu(false); }, true);
    on(mq, 'change', function () { closeMenu(false); });
  }

  function wire() {
    wireMenu();
    strip.addEventListener('click', function (ev) {
      var ty = ev.target.closest('[data-type]');
      if (ty && fctx) { fctx.c.type = ty.dataset.type; ty.parentNode.querySelectorAll('[data-type]').forEach(function (b) { b.setAttribute('aria-pressed', String(b === ty)); }); return; }
      var la = ev.target.closest('[data-act="send"],[data-act="like"],[data-act="cancel"],[data-act="dismiss"],[data-act="close"]');
      if (la) { ev.preventDefault(); hideTip(); liveAct(la.dataset.act); return; }
      var tb = ev.target.closest('.asp-row [data-tool]');
      if (tb) { hideTip(); setTool(tb.dataset.tool, { kbd: ev.detail === 0 }); return; }
      var fb = ev.target.closest('[data-flt]');
      if (fb && active) { hideTip(); setFilter(fb.dataset.flt); return; }
      var tl = ev.target.closest('.asp-tile');
      if (tl && active) {
        hideTip();
        if (ev.target.closest('.asp-pin')) toggleKeep(tl.dataset.id, ev.detail === 0);
        else if (ev.target.closest('.asp-x')) removeIds([tl.dataset.id], ev.detail === 0 ? nextShown(tl.dataset.id) : null);
        else { rove(tl.dataset.id); tryId(tl.dataset.id); }
        return;
      }
      var ab = ev.target.closest('[data-act]');
      if (ab) {
        if (ab.getAttribute('aria-disabled') === 'true') { ev.preventDefault(); return; } if (ab.dataset.act !== 'download') ev.preventDefault(); hideTip(); act(ab.dataset.act); return; }
      var sb = ev.target.closest('[data-set]'); if (sb) { var i = sb.dataset.set.indexOf(':'); setVal(sb.dataset.set.slice(0, i), sb.dataset.set.slice(i + 1)); return; }
    });
    expIn.addEventListener('input', function (ev) { var k = ev.target.dataset && ev.target.dataset.k; if (k) setVal(k, ev.target.value); });
    expIn.addEventListener('pointerover', function (ev) { if (ev.pointerType !== 'mouse') return; var th = ev.target.closest('.asp-tile'); if (th) showCap(th); });
    expIn.addEventListener('pointerout', function (ev) { if (ev.target.closest('.asp-tile') && !(ev.relatedTarget && ev.relatedTarget.closest && ev.relatedTarget.closest('.asp-tile'))) hideCap(); });
    expIn.addEventListener('focusin', function (ev) { var th = ev.target.closest('.asp-tile'); if (th) { rove(th.dataset.id); if (ev.target.matches(':focus-visible')) showCap(th); } });
    expIn.addEventListener('focusout', function (ev) { if (ev.target.closest('.asp-tile')) hideCap(); });
    /* the grid by keyboard. Arrows move between thumbnails, Home and End to the first and last. Enter or Space on a thumbnail
       tries it (the button's own click). K keeps or unkeeps, Delete or Backspace removes, Z undoes the last removal. Nothing is
       taken while the focus is in a text field (the Find more field), or with Ctrl, Cmd or Alt held. */
    expIn.addEventListener('keydown', function (ev) {
      if (!active || tool !== 'images' || ev.defaultPrevented || ev.metaKey || ev.ctrlKey || ev.altKey) return;
      if (ev.target.closest && ev.target.closest('input,textarea,select,[contenteditable]')) return;
      var key = ev.key.length === 1 ? ev.key.toLowerCase() : ev.key, tl = ev.target.closest && ev.target.closest('.asp-tile'), g = gridEl();
      if (key === 'z' && !ev.shiftKey) { ev.preventDefault(); hideTip(); undo(); return; }
      if (!tl) return;
      var tiles = Array.prototype.filter.call(g.querySelectorAll('.asp-tile'), function (d) { return !d.hidden; }), i = tiles.indexOf(tl);
      var cols = getComputedStyle(g).gridTemplateColumns.split(' ').length;
      var to = { ArrowRight: i + 1, ArrowLeft: i - 1, ArrowDown: i + cols, ArrowUp: i - cols, Home: 0, End: tiles.length - 1 }[key];
      if (to !== undefined) { ev.preventDefault(); if (tiles[to]) focusTile(tiles[to].dataset.id); return; }
      if (key === 'k') { ev.preventDefault(); hideTip(); toggleKeep(tl.dataset.id, true); }
      else if (key === 'Delete' || key === 'Backspace') { ev.preventDefault(); hideTip(); removeIds([tl.dataset.id], nextShown(tl.dataset.id)); }
    });
    expIn.addEventListener('pointerdown', function (ev) { var d = ev.target.closest('.asp-dial'); if (!d || slots[active].state !== 'draft') return; ev.preventDefault(); d.focus({ preventScroll: true }); dialDrag = true; try { d.setPointerCapture(ev.pointerId); } catch (x) { /* synthetic */ } setVal('scrimAngle', dialAt(d, ev)); });
    expIn.addEventListener('pointermove', function (ev) { if (!dialDrag) return; var d = ev.target.closest('.asp-dial'); if (d) setVal('scrimAngle', dialAt(d, ev)); });
    ['pointerup', 'pointercancel'].forEach(function (n) { expIn.addEventListener(n, function () { dialDrag = false; }); });
    expIn.addEventListener('keydown', function (ev) {
      if (!ev.target.classList.contains('asp-dial') || slots[active].state !== 'draft') return;
      var a = cur().t.scrimAngle, st = ev.shiftKey ? 15 : 5;
      var m = { ArrowRight: a + st, ArrowUp: a + st, ArrowLeft: a - st, ArrowDown: a - st, Home: 0, End: 270, PageUp: a + 45, PageDown: a - 45 }[ev.key];
      if (m === undefined) return;
      ev.preventDefault(); setVal('scrimAngle', ((m % 360) + 360) % 360);
    });
    wireTips();
    /* click outside closes */
    on(document, 'pointerdown', function (ev) {
      var t = ev.target;
      if (fctx) {
        if (strip.contains(t) || fctx.el.contains(t) || t.closest('.asp-rail,.asp-drw') || t.closest('.asp-fchip')) return;
        if (!t.closest('[data-envato-slot]')) closeFind(false);
        return;
      }
      if (!active) return;
      if (strip.contains(t) || E[active].el.contains(t)) return;
      if (t.closest('[data-envato-slot]') || t.closest('.asp-rail,.asp-drw') || t.closest('.asp-corner')) return;
      close(false);
    }, true);
    /* Escape closes the nearest layer first. With the panel open and nothing else open, or the focus inside the panel, it closes
       the panel. Otherwise: the Find options strip, then a slot's tool drawer, then the slot's strip, and the panel last. */
    on(document, 'keydown', function (ev) {
      if (ev.key !== 'Escape' || !root) return;
      if (dOpen && (!(fctx || active) || drw.contains(document.activeElement))) { ev.preventDefault(); closeDrawer(true); return; }
      if (fctx) { ev.preventDefault(); closeFind(true); return; }
      if (!active) return;
      ev.preventDefault();
      if (tool) { var b = toolBtn(tool); setTool(null); b.focus({ preventScroll: true }); return; }
      close(true);
    });
    rail.addEventListener('click', function () { if (dOpen) closeDrawer(false); else openDrawer(); });
    drw.addEventListener('click', function (ev) {
      if (ev.target.closest('[data-dact="close"]')) { closeDrawer(true); return; }
      var tb = ev.target.closest('[role="tab"]'); if (tb) { select(tabs.indexOf(tb), false); return; }
      var rb = ev.target.closest('[data-slot]'); if (rb && !rb.disabled) goToSlot(rb.dataset.slot, ev.detail === 0);
    });
    tabsEl.addEventListener('keydown', function (ev) {
      var k = ev.key, i = curTab;
      if (k === 'ArrowRight') i = (curTab + 1) % 4; else if (k === 'ArrowLeft') i = (curTab + 3) % 4; else if (k === 'Home') i = 0; else if (k === 'End') i = 3; else return;
      ev.preventDefault(); select(i, true);
    });
    expIn.addEventListener('keydown', function (ev) {
      if (ev.key === 'Enter' && ev.target.classList && ev.target.classList.contains('asp-in')) { ev.preventDefault(); liveAct('send'); }
    });
    on(document, 'pointermove', function (ev) {
      if (ev.pointerType === 'touch') return;
      lastPt = [ev.clientX, ev.clientY];
      if (!moveQ) { moveQ = true; setTimeout(function () { moveQ = false; probe(lastPt[0], lastPt[1]); }, 40); }
    }, { passive: true });
    on(document, 'pointerdown', tapDown, true);
    on(document, 'click', tapClick, true);
    on(document, 'focusin', focusIn);
    on(document, 'focusout', focusOut);
    on(document, 'keydown', keyFind);
    on(window, 'asp-teardown', teardown);
    chip.addEventListener('pointerenter', function () { clearTimeout(chipTimer); });
    chip.addEventListener('pointerleave', function () { hideChip(); });
    chip.addEventListener('click', function () { if (chipEl) openFind(chipEl); });
    on(window, 'scroll', function () { if (chipEl) { if (kbEl) showChip(chipEl); else hideChip(true); } if (fctx) placeBox(fctx.el); }, { passive: true, capture: true });
    on(window, 'resize', function () { Object.keys(E).forEach(function (id) { syncBox(E[id]); }); place(); hideTip(); if (fctx) placeBox(fctx.el); });
    on(mq, 'change', function () { if (active) close(false, true); if (fctx) closeFind(false, true); if (dOpen) closeDrawer(false); });
  }
  /* ---------- the slots panel ----------
     A slim tab on the left edge (the rail) opens a drawer that PUSHES the page. The push is one registered
     custom property, --asp-push, on <html>. It is transitioned there once; the drawer's transform, the page's
     left margin (html) and the left margin of every fixed element anchored near the left edge are all
     calc()s of that one value, so on every frame the drawer's right edge equals the page's left edge, and they
     start in the same frame and land together. html's margin (not a wrapper, not a transform) is used because
     a real site has no wrapper to move, a transform on html or body would turn fixed headers into scrolling
     ones, and a margin is what makes the layout narrower by the drawer's width instead of shifting off screen. */
  var STATE_CHIP = { draft: ['Draft', ''], locked: ['Locked', 'locked'], accepted: ['Downloading', 'blue'], licensed: ['Licensed', 'green'] };
  var rail, drw, dsc, pbox, tind, tabsEl, tabs, dpanes, slotUl, alertUl;
  var dOpen = false, pushed = false, moving = false, afterMove = null, curTab = 0, fxList = [], fxAt = 0;
  var endFn = null, dEndTimer = 0, hGen = 0, hAnim = null, fades = [], trackUntil = 0, tracking = false, logSig = '';
  function mk(tag, cls, text) { var n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; }
  function pageEl(id) { return document.querySelector('[data-envato-slot="' + CSS.escape(id) + '"]'); }
  function toLicense() { return Object.keys(slots).filter(function (id) { var st = slots[id].state; return st === 'locked' || st === 'accepted'; }).length; }
  function chipNode(word, kind, icon) {
    var c = mk('span', 'asp-chp', word); c.dataset.k = kind || ''; c.dataset.w = word;
    if (icon) c.insertBefore(h(icon), c.firstChild);
    return c;
  }
  function railLabel() {
    var n = Object.keys(slots).length, lic = toLicense();
    rail.setAttribute('aria-label', 'Asset slots: ' + n + (n === 1 ? ' slot' : ' slots') + (licDone() ? ', all licensed' : lic ? ', ' + lic + ' to license' : '') + '. ' + (listening ? 'Claude is listening' : 'Not listening') + '. ' + (dOpen ? 'Close' : 'Open') + ' the panel');
  }
  function paintCounts() {
    var n = Object.keys(slots).length, lic = toLicense();
    q('.asp-rail-n').textContent = String(n);
    var done = licDone(), rl = q('.asp-rail-l'); rl.textContent = done ? '\u2713' : String(lic); rl.hidden = !lic && !done; rl.dataset.done = done ? '1' : '0';
    q('[data-n="slots"]').textContent = String(n);
    var ln = q('[data-n="lic"]'); ln.textContent = done ? 'Done' : String(lic); ln.className = 'asp-tn' + (done ? ' asp-ok' : lic ? ' asp-gold' : '');
    railLabel();
  }
  /* The Slots list: one keyed row per slot, updated in place, so a change never drops the focus or reloads a thumbnail */
  function buildRow(id) {
    var li = mk('li'), b = mk('button', 'asp-srow'), sm = mk('span', 'asp-sm'), mt = mk('span', 'asp-smeta');
    li.dataset.id = id; li.setAttribute('data-r', ''); b.type = 'button'; b.dataset.slot = id;
    var sc0 = mk('span', 'asp-sc'); sc0.setAttribute('role', 'img'); mt.appendChild(sc0);
    sm.appendChild(mk('span', 'asp-spl')); sm.appendChild(mk('span', 'asp-sti')); sm.appendChild(mt);
    b.appendChild(mk('span', 'asp-sth')); b.appendChild(sm); b.appendChild(h(I.chev));
    li.appendChild(b);
    return li;
  }
  function paintRow(li, id) {
    var s = slots[id], c = s.candidates[s.index], b = li.firstChild, th = q('.asp-sth', li), img = th.firstChild, mt = q('.asp-smeta', li);
    if (c) {
      if (!img) { img = document.createElement('img'); img.referrerPolicy = 'no-referrer'; img.alt = ''; img.draggable = false; th.appendChild(img); }
      var want = (s.state === 'licensed' && licUrl[id]) || c.img;
      if (img.getAttribute('src') !== want) img.setAttribute('src', want);
      var cr = s.crop || {}, o = pickv(cr.x, 50) + '% ' + pickv(cr.y, 50) + '%';
      img.style.objectPosition = o; img.style.transformOrigin = o; img.style.transform = 'scale(' + pickv(cr.zoom, 1) + ')';
    } else if (img) img.remove();
    q('.asp-spl', li).textContent = s.where || id;
    var ti = q('.asp-sti', li); ti.textContent = c ? c.title : 'No images yet'; if (c) ti.dataset.tip = c.title; else delete ti.dataset.tip;
    var w = STATE_CHIP[s.state] || [s.state, ''], old = q('.asp-chp', mt);
    if (!old || old.dataset.w !== w[0]) {
      var nc = chipNode(w[0], w[1], s.state === 'licensed' ? I.check : '');
      if (old) mt.replaceChild(nc, old); else mt.insertBefore(nc, mt.firstChild);
    }
    var n = s.candidates.length;
    var sc = q('.asp-sc', li);
    if (sc.dataset.n !== String(n)) {
      var cw = n + (n === 1 ? ' candidate' : ' candidates');
      sc.dataset.n = String(n); sc.textContent = ''; sc.appendChild(h(I.images)); sc.appendChild(document.createTextNode(String(n)));
      sc.setAttribute('aria-label', cw); sc.dataset.tip = cw;
    }
    var here = !!E[id] || (s.state === 'licensed' && !!pageEl(id));
    b.disabled = !here;
    b.dataset.tip = here ? id : id + ': not on this page';
    if (here) b.removeAttribute('aria-description'); else b.setAttribute('aria-description', 'Not on this page');
    b.setAttribute('aria-current', String(active === id));
  }
  function renderSlotRows() {
    var ids = Object.keys(slots), have = {};
    Array.prototype.forEach.call(slotUl.children, function (li) { have[li.dataset.id] = li; });
    ids.forEach(function (id, i) {
      var li = have[id] || buildRow(id);
      paintRow(li, id);
      if (slotUl.children[i] !== li) slotUl.insertBefore(li, slotUl.children[i] || null);
      delete have[id];
    });
    Object.keys(have).forEach(function (id) { have[id].remove(); });
  }
  function renderList() { renderSlotRows(); paintCounts(); renderLog(); renderLicense(); }
  /* ---------- the License tab (issue 83) ----------
     One row per slot that is locked or accepted (to license) or licensed (done). The statuses are only ever what
     really happened, as the helper reports them: Ready (nothing yet), Opened (the person pressed Open, which opens the
     item's Envato page in a new tab and nothing else), Downloaded (a file with the item code is in the watched folder)
     and In place (the helper swapped the file in, so the slot is licensed). No click advances a row past Opened, and
     nothing here fetches anything from Envato: the tool opens pages and reacts to files the person downloaded.
     The list is polled once a second while the tab is showing, which is also what keeps the helper's watcher awake.
     Height: every change that resizes the pane (rows, the note, the done message) eases .asp-panes, which has no padding,
     border or margin of its own; all the space lives inside the pane, so the motion ends on the number auto settles at. */
  var LCHIP = { ready: 'Ready', opened: 'Opened', downloaded: 'Downloaded', placed: 'In place', notfound: 'Not found' };
  var NOTFOUND_AFTER = 60;     // seconds after Opened with no file in sight: offer Choose file
  var MAX_PICK = 100 * 1024 * 1024;
  var lic = { loaded: false, failed: false, rows: {}, project: '', custom: false, folder: '', watching: false, problem: '', fetched: 0,
    noteText: '', editing: false, msg: {}, err: {}, busy: {}, sig: '' };
  var licUrl = {}, licTry = {}, licRun = false, licT = 0, licGen = 0, licDeferT = 0, licCopyT = 0, licPickId = '', licFetching = false, licEls = null;
  I.pencil = '<svg viewBox="0 0 24 24"><path d="M14.5 5.5l4 4M5 19l.9-3.6L16.2 5.1a1.9 1.9 0 0 1 2.7 0l.1.1a1.9 1.9 0 0 1 0 2.7L8.6 18.1z"/></svg>';
  I.ext = '<svg viewBox="0 0 24 24"><path d="M7.5 16.5l9-9M9 7.5h7.5V15"/></svg>';
  I.file = '<svg viewBox="0 0 24 24"><path d="M13.5 4.5H8A2.5 2.5 0 0 0 5.5 7v10A2.5 2.5 0 0 0 8 19.5h8a2.5 2.5 0 0 0 2.5-2.5V9.5z"/><path d="M13.5 4.5v5h5"/></svg>';

  var licIds = function () { return Object.keys(slots).filter(function (id) { var st = slots[id].state; return st === 'locked' || st === 'accepted' || st === 'licensed'; }); };
  function licDone() { var ids = licIds(); return ids.length > 0 && ids.every(function (id) { return slots[id].state === 'licensed'; }); }
  var licVisible = function () { return !!dOpen && curTab === 2 && !document.hidden; };
  var folderName = function () { return lic.folder ? lic.folder.replace(/\/+$/, '').split('/').pop() || lic.folder : 'the folder'; };
  function licAge(r) { return r.at ? (Date.now() - r.at) / 1000 : (r.opened_ago || 0) + (Date.now() - lic.fetched) / 1000; }
  /* what a row shows: its status and the line under the code */
  function licView(id) {
    var s = slots[id], r = lic.rows[id] || {}, st = s.state === 'licensed' ? 'placed' : (r.state || 'ready'), line = '', warn = false;
    if (st === 'opened' && !r.file && licAge(r) >= NOTFOUND_AFTER) st = 'notfound';
    if (lic.busy[id]) line = 'Sending the file';
    else if (lic.err[id]) { line = lic.err[id]; warn = true; }
    else if (st === 'placed') line = lic.msg[id] || '';
    else if (r.problem) { line = r.problem; warn = true; }
    else if (st === 'downloaded') line = 'Found in ' + folderName();
    else if (st === 'notfound') { line = lic.watching ? 'Not found in ' + folderName() : 'Not swapped in yet'; warn = true; }
    else if (st === 'opened') line = 'Waiting for the file';
    var choose = !lic.busy[id] && st !== 'placed' && (st === 'notfound' || !!lic.err[id] || (!!r.problem && !r.file) || (!!r.problem && st === 'downloaded'));
    return { st: st, line: line, warn: warn, choose: choose };
  }

  function buildLicRow(id) {
    var li = mk('li', 'asp-lr'), th = mk('span', 'asp-lth'), m = mk('div', 'asp-lm'), cd = mk('span', 'asp-lcd'), a = mk('div', 'asp-la');
    li.dataset.id = id; li.setAttribute('data-r', '');
    cd.appendChild(mk('code')); cd.appendChild(mk('span', 'asp-lx'));
    m.appendChild(mk('span', 'asp-lpl')); m.appendChild(mk('span', 'asp-lti')); m.appendChild(cd);
    a.appendChild(mk('span', 'asp-lchip')); a.appendChild(mk('span', 'asp-lbw'));
    li.appendChild(th); li.appendChild(m); li.appendChild(a);
    return li;
  }
  function paintLicRow(li, id, animate) {
    var s = slots[id], c = s.candidates[s.index], v = licView(id), th = q('.asp-lth', li), img = th.firstChild, chp = q('.asp-lchip', li), x = q('.asp-lx', li), bw = q('.asp-lbw', li);
    if (c) {
      if (!img) { img = document.createElement('img'); img.referrerPolicy = 'no-referrer'; img.alt = ''; img.draggable = false; th.appendChild(img); }
      var want = (s.state === 'licensed' && licUrl[id]) || c.img;
      if (img.getAttribute('src') !== want) img.setAttribute('src', want);
      var cr = s.crop || {}, o = pickv(cr.x, 50) + '% ' + pickv(cr.y, 50) + '%';
      img.style.objectPosition = o; img.style.transformOrigin = o; img.style.transform = 'scale(' + pickv(cr.zoom, 1) + ')';
    } else if (img) img.remove();
    q('.asp-lpl', li).textContent = s.where || id;
    var ti = q('.asp-lti', li); ti.textContent = c ? c.title : 'No image chosen'; if (c) ti.dataset.tip = c.title; else delete ti.dataset.tip;
    q('code', li).textContent = c ? c.id : '';
    var changed = chp.dataset.st !== v.st;
    li.dataset.st = v.st; chp.dataset.st = v.st;
    if (changed) {
      chp.textContent = LCHIP[v.st];
      if (v.st === 'placed') chp.insertBefore(h(I.check), chp.firstChild);
    }
    if (x.textContent !== v.line) x.textContent = v.line;
    x.dataset.k = v.warn ? 'nf' : '';
    var cur_ = q('.asp-lbtn', bw), kind = v.choose ? 'choose' : 'open', t = c ? c.title : id;
    if (!cur_ || cur_.dataset.lact !== kind) {
      var had = cur_ && cur_ === document.activeElement;
      bw.textContent = '';
      var b = mk('button', 'asp-lbtn'); b.type = 'button'; b.dataset.lact = kind;
      if (kind === 'choose') { b.setAttribute('aria-label', 'Choose the downloaded file for ' + t); b.appendChild(h(I.file)); b.appendChild(document.createTextNode('Choose file')); }
      else { b.setAttribute('aria-label', 'Open on Envato: ' + t + ' (new tab)'); b.appendChild(document.createTextNode('Open')); b.appendChild(h(I.ext)); }
      bw.appendChild(b);
      if (had) b.focus({ preventScroll: true });
    }
    q('.asp-lbtn', bw).disabled = !!lic.busy[id];
    if (changed && animate && !reduce.matches) {
      chp.animate([{ opacity: 0, filter: 'blur(2px)' }, { opacity: 1, filter: 'blur(0)' }], { duration: 180, easing: EASE_OUT });
      x.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 160, easing: 'ease-out' });
      if (v.st === 'placed') {
        var pth = q('path', chp);
        if (pth) { pth.style.strokeDasharray = 20; pth.animate([{ strokeDashoffset: 20 }, { strokeDashoffset: 0 }], { duration: 260, delay: 60, easing: EASE_OUT, fill: 'backwards' }); }
      }
    }
    if (s.state === 'licensed' && !licTry[id]) probeLicensed(id, false);
  }

  function morphPane(mutate) {
    if (!dOpen || reduce.matches || curTab !== 2) { mutate(); return; }
    var my = ++hGen, from = pbox.getBoundingClientRect().height;
    mutate();
    easeHeight(from, dpanes[2].getBoundingClientRect().height, my, null);
  }
  function renderLicense() {
    if (!licEls) return;
    var L = licEls, ids = licIds(), done = licDone(), show = lic.loaded && ids.length > 0;
    var sig = [ids.length, done ? 1 : 0, lic.loaded ? 1 : 0, lic.noteText ? 1 : 0, lic.watching ? 1 : 0, lic.problem ? 1 : 0].join('.');
    var structural = sig !== lic.sig;
    if (structural && hAnim && hAnim.playState === 'running' && licVisible()) { clearTimeout(licDeferT); licDeferT = setTimeout(renderLicense, 60); return; }   // after the motion that is running
    var run = function () {
      lic.sig = sig;
      L.empty.hidden = show || !(lic.loaded || lic.failed);
      q('p', L.empty).textContent = lic.failed && !lic.loaded ? 'The helper did not answer, so the list cannot be read yet.' : 'Lock a slot to add it here.';
      L.proj.hidden = L.list.hidden = !show;
      L.watch.hidden = !show || done;
      L.watch.dataset.on = lic.watching && !lic.problem ? '1' : '0';
      L.wt.textContent = lic.problem ? lic.problem : lic.watching ? 'Watching ' + folderName() : 'Not watching for downloads. Start the helper with --watch, or choose each file.';
      L.note.hidden = !lic.noteText; if (lic.noteText) L.note.textContent = lic.noteText;
      L.ft.hidden = !show;
      L.msg.hidden = !done;
      if (done) { L.msg.textContent = 'All ' + ids.length + ' in place'; L.msg.dataset.tip = 'The site can be built.'; L.msg.dataset.tap = ''; L.msg.setAttribute('aria-description', 'The site can be built.'); }
      L.all.hidden = L.next.hidden = done;
      var ready = ids.filter(function (id) { return licView(id).st === 'ready'; }).length;
      L.all.disabled = L.next.disabled = !ready;
      L.next.setAttribute('aria-label', ready ? 'Open next on Envato (new tab), ' + ready + ' ready' : 'Nothing left to open');
      if (!lic.editing) L.nm.textContent = lic.project;
      L.nm.hidden = lic.editing; L.inp.hidden = !lic.editing;
      L.edit.disabled = L.copy.disabled = !lic.loaded;
      L.edit.setAttribute('aria-label', lic.editing ? 'Save the project name' : 'Edit the project name');
      L.edit.textContent = ''; L.edit.appendChild(h(lic.editing ? I.check : I.pencil));
      var have = {};
      Array.prototype.forEach.call(L.list.children, function (li) { have[li.dataset.id] = li; });
      ids.forEach(function (id, i) {
        var li = have[id] || buildLicRow(id), fresh = !have[id];
        paintLicRow(li, id, !fresh && lic.loaded);
        if (L.list.children[i] !== li) L.list.insertBefore(li, L.list.children[i] || null);
        delete have[id];
      });
      Object.keys(have).forEach(function (id) { have[id].remove(); });
    };
    var focused = L.root.contains(document.activeElement) ? document.activeElement : null;
    if (structural && licVisible()) morphPane(run); else run();
    if (focused && !focused.isConnected && licVisible()) (!L.next.hidden && !L.next.disabled ? L.next : L.edit).focus({ preventScroll: true });
    paintCounts();
  }

  /* ---- reading the helper: once on opening the panel, then every second while the tab shows ---- */
  function licApply(j) {
    var rows = {}, placed = [];
    (j.rows || []).forEach(function (r) { rows[r.slot] = r; if (r.state === 'placed' && slots[r.slot] && slots[r.slot].state !== 'licensed') placed.push(r.slot); });
    lic.rows = rows; lic.loaded = true; lic.failed = false; lic.fetched = Date.now();
    lic.custom = !!j.custom; lic.folder = j.folder || ''; lic.watching = !!j.watching; lic.problem = j.problem || '';
    if (!lic.editing) lic.project = j.project || '';
    Object.keys(lic.err).forEach(function (id) { if (rows[id] && rows[id].state === 'placed') delete lic.err[id]; });
    if (placed.length) licPlaced(placed);
    renderLicense();
  }
  function licPlaced(ids) {
    if (licFetching) return;
    licFetching = true;
    fetch(BASE + '/slots.json').then(function (r) { return r.json(); }).then(function (data) {
      var inc = data.slots || {};
      ids.forEach(function (id) {
        var n = inc[id]; if (!n || n.state !== 'licensed' || !slots[id]) return;
        slots[id].state = 'licensed'; slots[id].file = n.file; slots[id].source = n.source; slots[id].licensed_at = n.licensed_at;
        licTry[id] = ''; probeLicensed(id, true);
      });
      renderList(); renderLicense();
    }).catch(function () { /* the next poll sees it again */ }).then(function () { licFetching = false; });
  }
  function licFetch() {
    return api('GET', '/api/license').then(licApply, function () { if (!lic.loaded) { lic.failed = true; renderLicense(); } });
  }
  function licTick() {
    var my = licGen;
    licFetch().then(function () { if (my === licGen && licRun) licT = setTimeout(licTick, 1000); });
  }
  function licSync() {
    if (licVisible()) { if (!licRun) { licRun = true; licTick(); } }
    else { licRun = false; clearTimeout(licT); licGen++; }
  }

  /* ---- the slot on the page, once its licensed file is in ---- */
  var licFileUrl = function (f) { f = String(f || '').replace(/^\/+/, ''); if (f.indexOf('public/') === 0) f = f.slice(7); return f ? '/' + f.split('/').map(encodeURIComponent).join('/') : ''; };
  function probeLicensed(id, live) {
    var s = slots[id], url = licFileUrl(s && s.file);
    if (!url || licTry[id] === 'pending') return;
    licTry[id] = 'pending';
    var im = new Image();
    im.onload = function () {
      licTry[id] = 'ok'; licUrl[id] = url;
      lic.msg[id] = '';
      var e = E[id];
      if (e) {
        draw(id);
        if (live && !reduce.matches) e.mbox.animate([{ filter: 'blur(3px)' }, { filter: 'blur(0)' }], { duration: 460, easing: EASE_OUT });
      }
      renderList(); renderLicense();
    };
    im.onerror = function () {
      licTry[id] = 'no';
      lic.msg[id] = E[id] || pageEl(id) ? 'Reload or restart the site to see it' : '';
      renderLicense();
    };
    im.src = url;
  }

  /* ---- opening Envato pages: one tab per row, never more than the person pressed ---- */
  var envUrl = function (id) { var s = slots[id], c = s && s.candidates[s.index]; return c && /^https:\/\/elements\.envato\.com\//.test(c.link) ? c.link : ''; };
  function openTab(url) {
    var w = null;
    try { w = window.open(url, '_blank'); } catch (x) { w = null; }
    if (!w || w.closed) return false;
    try { w.opener = null; } catch (x) { /* cross-origin already */ }
    return true;
  }
  function licMarkOpened(ids) {
    if (!ids.length) return;
    var now = Date.now();
    ids.forEach(function (id) { lic.rows[id] = Object.assign({}, lic.rows[id], { slot: id, state: 'opened', at: now }); delete lic.err[id]; });
    sr.textContent = ids.length === 1 ? 'Opened on Envato' : 'Opened ' + ids.length + ' on Envato';
    renderLicense();
    api('POST', '/api/license/opened', { slots: ids }).catch(function (err) { status('Not saved: ' + err.message, true); setTimeout(function () { status(''); }, 4000); });
  }
  var licReady = function () { return licIds().filter(function (id) { return licView(id).st === 'ready'; }); };
  function licOpen(ids, all) {
    var ok = [], blocked = 0;
    ids.forEach(function (id) { var u = envUrl(id); if (u && openTab(u)) ok.push(id); else blocked++; });
    lic.noteText = blocked ? (all ? 'Your browser blocked the extra tabs. Allow pop-ups for this site (the icon in the address bar), then press Open all again.' : 'Your browser blocked the new tab. Allow pop-ups for this site (the icon in the address bar), then press Open again.') : '';
    if (blocked) sr.textContent = 'Your browser blocked ' + blocked + (blocked === 1 ? ' tab' : ' tabs');
    licMarkOpened(ok);
    if (!ok.length) renderLicense();
  }

  /* ---- the project name, Copy, and Choose file ---- */
  function licSaveName() {
    var v = licEls.inp.value.trim().replace(/\s+/g, ' ');
    if (v === lic.project) { licEdit(false); return; }
    api('POST', '/api/license/project', { name: v }).then(function (j) {
      lic.project = j.project; lic.custom = !!j.custom; licEdit(false);
    }, function (err) { status('Name not saved: ' + err.message, true); setTimeout(function () { status(''); }, 4000); licEls.inp.focus(); });
  }
  function licEdit(on) {
    lic.editing = on;
    renderLicense();
    if (on) { licEls.inp.value = lic.project; licEls.inp.focus(); licEls.inp.select(); }
    else if (licEls.root.contains(document.activeElement) || document.activeElement === document.body) licEls.edit.focus({ preventScroll: true });
  }
  function licCopy() {
    var b = licEls.copy;
    copyText(lic.project);
    b.dataset.done = '1'; b.dataset.tip = 'Copied'; if (tipFor === b) tip.textContent = 'Copied';
    if (!reduce.matches) q('.asp-ck', b).animate([{ opacity: 0 }, { opacity: 1 }], { duration: 140, easing: 'ease-out' });
    sr.textContent = 'Copied: ' + lic.project;
    clearTimeout(licCopyT);
    licCopyT = setTimeout(function () { b.dataset.done = '0'; b.dataset.tip = 'Copy project name'; if (tipFor === b) tip.textContent = b.dataset.tip; }, 1600);
  }
  function licSend(id, file) {
    var ext = (/\.[A-Za-z0-9]+$/.exec(file.name) || [''])[0].toLowerCase();
    if (ext === '.zip') { lic.err[id] = 'That is a zip. Unzip it and choose the image inside.'; renderLicense(); return; }
    if (['.jpg', '.jpeg', '.png', '.webp', '.tif', '.tiff'].indexOf(ext) < 0) { lic.err[id] = 'Choose a JPEG, PNG, WebP or TIFF image.'; renderLicense(); return; }
    if (file.size > MAX_PICK) { lic.err[id] = 'That file is over ' + (MAX_PICK / 1048576) + ' MB.'; renderLicense(); return; }
    delete lic.err[id]; lic.busy[id] = true; renderLicense();
    fetch(BASE + '/api/slots/' + encodeURIComponent(id) + '/file?name=' + encodeURIComponent(file.name), { method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: file })
      .then(function (r) { return r.json().catch(function () { return {}; }).then(function (j) { if (!r.ok) throw new Error(j.error || ('HTTP ' + r.status)); return j; }); })
      .then(function () { delete lic.busy[id]; return licFetch(); }, function (err) { delete lic.busy[id]; lic.err[id] = err.message; renderLicense(); });
  }

  function buildLicense() {
    var L = licEls = { root: q('#asp-lic') };
    L.proj = q('.asp-lproj', L.root); L.nm = q('.asp-lnm', L.root); L.inp = q('.asp-lin', L.root); L.edit = q('[data-lact="edit"]', L.root); L.copy = q('[data-lact="copy"]', L.root);
    L.watch = q('.asp-lwatch', L.root); L.wt = q('.asp-lwt', L.root); L.list = q('.asp-lic-list', L.root); L.note = q('.asp-lnote', L.root);
    L.ft = q('.asp-lft', L.root); L.msg = q('.asp-lmsg', L.root); L.all = q('[data-lact="all"]', L.root); L.next = q('[data-lact="next"]', L.root);
    L.file = q('.asp-lfile', L.root); L.empty = q('.asp-lic-empty', L.root);
    L.root.addEventListener('click', function (ev) {
      var b = ev.target.closest('[data-lact]'); if (!b || b.disabled) return;
      var a = b.dataset.lact, li = b.closest('.asp-lr'), id = li && li.dataset.id;
      if (a === 'open' && id) { licOpen([id], false); return; }
      if (a === 'next') { var r = licReady()[0]; if (r) licOpen([r], false); return; }
      if (a === 'all') { var all = licReady(); if (all.length) licOpen(all, true); return; }
      if (a === 'choose' && id) { licPickId = id; L.file.value = ''; L.file.click(); return; }
      if (a === 'copy') { licCopy(); return; }
      if (a === 'edit') { if (lic.editing) licSaveName(); else licEdit(true); }
    });
    L.file.addEventListener('change', function () { var f = L.file.files && L.file.files[0], id = licPickId; licPickId = ''; if (f && id && slots[id]) licSend(id, f); });
    L.inp.addEventListener('keydown', function (ev) {
      if (ev.key === 'Enter') { ev.preventDefault(); ev.stopPropagation(); licSaveName(); }
      else if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); licEdit(false); }
    });
    on(document, 'visibilitychange', licSync);
  }

  /* the Activity list: the request log, as rows */
  function searched() { var i = h(I.search); i.setAttribute('role', 'img'); i.setAttribute('aria-label', 'Claude searched'); i.removeAttribute('aria-hidden'); return i; }
  function renderLog() {
    if (!alertUl) return;
    var items = reqs.map(function (r) {
      var lab = r.state === 'done' ? (r.added || 0) + ' added' : { pending: 'Sent', claimed: 'Searching', failed: 'Failed', cancelled: 'Cancelled' }[r.state] || r.state;
      return { created: r.created, slot: r.slot || (r.target ? 'new: ' + r.target.selector.split(' > ').pop() : ''), k: { done: 'green', claimed: 'blue', failed: 'warn' }[r.state] || 'mute',
        label: lab, brief: r.brief, q: r.state === 'done' ? (r.query || '') : '', err: r.state === 'failed' ? (r.message || 'Claude could not do that') : '', busy: r.state === 'claimed' };
    }).concat(localLog.map(function (l) { return { created: l.created, slot: l.slot, k: 'mute', label: l.label, brief: l.brief, q: '', err: '', busy: false }; }))
      .sort(function (a, b) { return a.created < b.created ? 1 : -1; }).slice(0, 20);
    q('[data-n="act"]').textContent = String(items.length);
    var sig = JSON.stringify(items);
    if (sig === logSig) return;
    logSig = sig;
    alertUl.textContent = '';
    if (!items.length) { var e = mk('li', 'asp-dempty', 'No requests yet'); alertUl.appendChild(e); return; }
    items.forEach(function (it) {
      var li = mk('li', 'asp-ar'), top = mk('div', 'asp-art'), t = mk('time'), d = new Date(it.created);
      li.setAttribute('data-r', '');
      t.textContent = isNaN(d) ? '' : d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
      top.appendChild(t); top.appendChild(mk('code', '', it.slot));
      var cn = chipNode(it.label, it.k, ''); if (it.busy) cn.insertBefore(mk('span', 'asp-pd'), cn.firstChild);
      top.appendChild(cn);
      li.appendChild(top);
      li.appendChild(mk('p', 'asp-arb', it.brief || '(from page)'));
      if (it.q) { var qn = mk('p', 'asp-arq'); qn.appendChild(searched()); qn.appendChild(mk('b', '', it.q)); li.appendChild(qn); }
      if (it.err) li.appendChild(mk('p', 'asp-arq asp-err', it.err));
      alertUl.appendChild(li);
    });
  }

  /* tab content changes ease the height of .asp-panes. It has no padding, border or margin; the padding is on the
     panes inside, so the height reaches its end value and nothing is left over: auto afterwards is the same number. */
  function easeHeight(from, to, my, done) {
    if (hAnim) hAnim.cancel();
    if (Math.abs(to - from) < 0.5) { pbox.style.height = ''; pbox.classList.remove('asp-anim'); if (done) done(); return; }
    pbox.classList.add('asp-anim');
    pbox.style.height = to + 'px';
    hAnim = pbox.animate([{ height: from + 'px' }, { height: to + 'px' }], { duration: DRW.swap, easing: EASE_DRAWER });
    hAnim.onfinish = function () { if (my !== hGen) return; hAnim = null; if (done) done(); pbox.style.height = ''; pbox.classList.remove('asp-anim'); };
  }
  function select(i, focus) {
    if (i === curTab) { if (focus) tabs[i].focus(); return; }
    var old = dpanes[curTab], nu = dpanes[i];
    tabs.forEach(function (t, k) { t.setAttribute('aria-selected', String(k === i)); t.tabIndex = k === i ? 0 : -1; });
    tind.style.transform = 'translateX(' + (i * 100) + '%)';
    if (focus) tabs[i].focus();
    curTab = i;
    licSync();
    if (i !== 3) styPickOff();
    styLabels();
    if (i === 3) styLoad();
    fades.forEach(function (f) { f.cancel(); }); fades = [];
    var my = ++hGen;
    if (!dOpen || reduce.matches) {
      dpanes.forEach(function (p, k) { p.hidden = k !== i; });
      if (hAnim) { hAnim.cancel(); hAnim = null; }
      pbox.style.height = ''; pbox.classList.remove('asp-anim'); dsc.scrollTop = 0;
      return;
    }
    var from = pbox.getBoundingClientRect().height;
    dpanes.forEach(function (p, k) { p.hidden = !(k === i || p === old); });
    dsc.scrollTop = 0;
    var to = nu.getBoundingClientRect().height;
    var fo = old.animate([{ opacity: 1 }, { opacity: 0 }], { duration: DRW.fadeOut, easing: 'ease-out', fill: 'forwards' });
    var fi = nu.animate([{ opacity: 0, transform: 'translateY(4px)' }, { opacity: 1, transform: 'none' }], { duration: DRW.fadeIn, delay: 40, easing: EASE_OUT, fill: 'backwards' });
    fades = [fo, fi];
    var finish = function () { if (my !== hGen) return; old.hidden = true; fo.cancel(); };
    fo.onfinish = function () { if (my === hGen && !hAnim) finish(); };
    easeHeight(from, to, my, finish);
  }
  function drwRipple() {
    if (reduce.matches) return;
    var els = [tabsEl].concat(Array.prototype.slice.call(dpanes[curTab].querySelectorAll('[data-r], .asp-pcap')));
    els.forEach(function (el, i) {
      el.animate([{ opacity: 0, transform: 'translateY(4px)' }, { opacity: 1, transform: 'none' }], { duration: DRW.row, delay: 60 + Math.min(i, 9) * DRW.stagger, easing: EASE_OUT, fill: 'backwards' });
    });
  }

  /* fixed elements, and absolute ones placed against the page's root: html's margin cannot move them (they are placed against the window or the initial containing block), so each one that is anchored
     to a left edge and lies at least partly under the drawer gets the same push as a margin. One that is as wide as
     the window also gets a narrower max-width, so it shrinks with the page. Elements left alone: those with no left
     offset (they sit where the flow puts them, so they already ride the margin), those wholly outside the drawer's
     strip, those off screen, and those fixed against a transformed parent (that parent moves them). */
  function leftIsAuto(el) { try { var v = el.computedStyleMap().get('left'); return !!v && v.value === 'auto'; } catch (x) { return false; } }
  /* the same walk answers for an absolute element: with no positioned ancestor (positioned = anything but static),
     its containing block is the page's root, so html's margin does not move it. One inside a positioned parent rides the page. */
  function fixedToWindow(el, abs) {
    for (var n = el.parentElement; n && n !== document.documentElement; n = n.parentElement) {
      var s = getComputedStyle(n);
      if (abs && s.position !== 'static') return false;
      if (s.transform !== 'none' || s.perspective !== 'none' || s.filter !== 'none' || (s.backdropFilter && s.backdropFilter !== 'none') || /paint|layout|strict|content/.test(s.contain) || /transform|filter|perspective/.test(s.willChange)) return false;
    }
    return true;
  }
  function markFixed() {
    fxAt = Date.now();
    var all = document.body.querySelectorAll('*'), n = Math.min(all.length, 6000), cw = html.clientWidth, i, el, cs, r;
    for (i = 0; i < n; i++) {
      el = all[i];
      if (el.hasAttribute('data-asp-fx') || root.contains(el)) continue;
      cs = getComputedStyle(el);
      if ((cs.position !== 'fixed' && cs.position !== 'absolute') || leftIsAuto(el)) continue;
      r = el.getBoundingClientRect();
      if (r.width < 1 || r.right <= 1 || r.left >= DW - 1 || !fixedToWindow(el, cs.position === 'absolute')) continue;
      el.setAttribute('data-asp-fx', ''); el.style.setProperty('--asp-fxm', cs.marginLeft);
      if (r.width >= cw - 2) { el.setAttribute('data-asp-fw', ''); el.style.setProperty('--asp-fxw', cs.width); }
      fxList.push(el);
    }
  }
  function unmarkFixed() {
    fxList.forEach(function (el) {
      el.removeAttribute('data-asp-fx'); el.removeAttribute('data-asp-fw');
      el.style.removeProperty('--asp-fxm'); el.style.removeProperty('--asp-fxw');
      if (!el.getAttribute('style')) el.removeAttribute('style');
    });
    fxList = [];
  }
  function pushOn() {
    if (!pushed) {
      markFixed();
      html.style.setProperty('--asp-ml', (parseFloat(getComputedStyle(html).marginLeft) || 0) + 'px');
      html.classList.add('asp-dw');
      void html.offsetWidth;
      pushed = true;
    }
    html.classList.add('asp-dwo');
  }
  function endPush() {
    if (!pushed) return;
    html.classList.remove('asp-dw', 'asp-dwo');
    html.style.removeProperty('--asp-ml');
    if (!html.getAttribute('style')) html.removeAttribute('style');
    unmarkFixed();
    pushed = false;
  }
  /* things that live in window coordinates or page coordinates outside the page's flow follow the page's edge on every frame of a push */
  function frameSync() {
    Object.keys(E).forEach(function (id) { syncBox(E[id]); });
    if (active || fctx) place();
    if (fctx) placeBox(fctx.el);
    if (chipEl && !chip.hidden) showChip(chipEl);
  }
  function track(ms) {
    trackUntil = performance.now() + ms + 80;
    if (tracking) return;
    tracking = true;
    (function f() {
      if (!root) { tracking = false; return; }
      frameSync();
      if (performance.now() < trackUntil) requestAnimationFrame(f); else tracking = false;
    })();
  }
  function settled() {
    if (active || fctx) place();
    var f = afterMove; afterMove = null;
    if (f) f();
  }
  /* the end of a slide is html's transitionend for --asp-push, with a timer as a backstop in case it never fires */
  function onEnd(fn, dur) {
    if (endFn) html.removeEventListener('transitionend', endFn);
    clearTimeout(dEndTimer);
    var fin = function () { html.removeEventListener('transitionend', endFn); clearTimeout(dEndTimer); endFn = null; fn(); };
    endFn = function (ev) { if (ev.target === html && ev.propertyName === '--asp-push') fin(); };
    html.addEventListener('transitionend', endFn);
    dEndTimer = setTimeout(fin, dur + 100);
  }
  function openDrawer() {
    if (dOpen || !root) return;
    dOpen = true;
    rail.setAttribute('aria-expanded', 'true'); railLabel();
    drw.inert = false; drw.classList.add('asp-vis');
    void drw.offsetWidth;
    drw.classList.add('asp-on');   // the drawer and the page start in the same frame, on the same curve and duration
    if (!isPhone()) {
      pushOn();
      if (!reduce.matches) { moving = true; onEnd(function () { moving = false; settled(); }, DRW.open); track(DRW.open); } else settled();
    }
    drwRipple();
    tabs[curTab].focus({ preventScroll: true });
    root.classList.toggle('asp-devgap', !!document.querySelector('nextjs-portal'));
    licFetch(); licSync(); styLabels();
  }
  function closeDrawer(returnFocus) {
    if (!dOpen) return;
    dOpen = false; styPickOff(); styLabels();
    rail.setAttribute('aria-expanded', 'false'); railLabel();
    var hadFocus = drw.contains(document.activeElement);
    drw.inert = true;
    licSync();
    drw.classList.remove('asp-on');
    html.classList.remove('asp-dwo');
    var done = function () { moving = false; if (!dOpen) { drw.classList.remove('asp-vis'); endPush(); } settled(); };
    if (reduce.matches) done();
    else { moving = !isPhone(); onEnd(done, DRW.close); track(DRW.close); }
    if (returnFocus || hadFocus) rail.focus({ preventScroll: true });
  }
  /* a row click: bring the slot into view and open its strip below it, beside the drawer */
  function goToSlot(id, kbd) {
    if (moving) { afterMove = function () { goToSlot(id, kbd); }; return; }
    if (isPhone() && dOpen) closeDrawer(false);
    var e = E[id];
    if (!e) { var el = pageEl(id); if (el) el.scrollIntoView({ block: 'center', behavior: reduce.matches ? 'auto' : 'smooth' }); return; }
    if (active === id) { place(); reveal(e.el); return; }
    open(id, kbd);
  }

  /* ---------- live link: find options, find more, the request log ---------- */
  I.search = '<svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="6"/><path d="M15.5 15.5L20 20"/></svg>';
  I.images = '<svg viewBox="0 0 24 24"><rect x="3.5" y="5" width="17" height="14" rx="2.5"/><circle cx="9" cy="10" r="1.5"/><path d="M20.5 15l-4.25-4.25L8.5 18.5"/></svg>';
  I.send = '<svg viewBox="0 0 24 24"><path d="M12 18.5v-13M6.5 11L12 5.5l5.5 5.5"/></svg>';
  I.x = '<svg viewBox="0 0 24 24"><path d="M7 7l10 10M17 7L7 17"/></svg>';
  I.check = '<svg viewBox="0 0 24 24"><path d="M5.5 12.5l4.25 4.25L18.5 7.5"/></svg>';
  I.chev = '<svg viewBox="0 0 24 24"><path d="M9.5 6.5l5.5 5.5-5.5 5.5"/></svg>';
  var TYPES = [['photo', 'Photo'], ['illustration', 'Illustration'], ['infographic', 'Infographic']];
  var KINDS3 = TYPES;
  var MS = {};                       // slot id -> its Find more state (fr: none, field, status, added, copied, failed, note)
  var FC = new WeakMap();            // page element -> its Find options state
  var fctx = null;                   // the open Find options strip: {el, c}
  var reqs = [], localLog = [], listening = false, pollT = 0, ctxByReq = {}, awaiting = {};
  var obs = null, styleEl = null, listenT = 0;
  var chipEl = null, kbEl = null, tapEl = null, chipTimer = 0, moveQ = false, lastPt = [0, 0], copiedTimer = 0;
  var squash = function (t) { return String(t || '').replace(/\s+/g, ' ').trim(); };
  var ms = function (id) { return MS[id] || (MS[id] = { flt: 'all', undo: [], fr: 'none', draft: '', fresh: 0, reqId: '', phase: '', lastQ: '', added: 0, msg: '', ph: 'More like 3, warmer, with people' }); };
  function slotType(id) { var t = String(slots[id].type || '').toLowerCase(); return /illus|vector/.test(t) ? 'illustration' : /info/.test(t) ? 'infographic' : 'photo'; }

  function api(method, path, body) {
    return fetch(BASE + path, { method: method, headers: body ? { 'Content-Type': 'application/json' } : {}, body: body ? JSON.stringify(body) : undefined })
      .then(function (r) { return r.json().catch(function () { return {}; }).then(function (j) { if (!r.ok) throw new Error(j.error || ('HTTP ' + r.status)); return j; }); });
  }

  /* the connection dot: is a Claude session listening? */
  function syncConn() {
    var text = listening ? 'Connected to your Claude session' : 'Claude session not listening: requests are copied instead';
    root.dataset.conn = listening ? 'on' : 'off';
    root.querySelectorAll('.asp-conn').forEach(function (d) { d.dataset.tip = text; d.setAttribute('aria-label', text); });
    var dc = q('.asp-dconn'), full = listening ? 'Claude is listening' : 'Not listening: requests are copied';
    dc.dataset.tip = full; dc.setAttribute('aria-label', full); q('.asp-dconn-t', dc).textContent = listening ? 'Listening' : 'Offline';
    railLabel();
  }
  function refreshListener() {
    return api('GET', '/api/listener').then(function (j) { listening = !!j.listening; syncConn(); return listening; },
      function () { listening = false; syncConn(); return false; });
  }

  /* what the person pointed at: a short robust CSS path and the text around it. All of it is data for Claude. */
  function cssPath(el) {
    var sel = '';
    [4, 12].some(function (depth) {
      var parts = [], n = el;
      while (n && n.nodeType === 1 && n !== document.body && parts.length < depth) {
        if (n.id && document.querySelectorAll('#' + CSS.escape(n.id)).length === 1) { parts.unshift('#' + CSS.escape(n.id)); sel = parts.join(' > '); return true; }
        var tag = n.tagName.toLowerCase(), p = n.parentElement;
        if (p) { var same = Array.prototype.filter.call(p.children, function (c) { return c.tagName === n.tagName; }); if (same.length > 1) tag += ':nth-of-type(' + (same.indexOf(n) + 1) + ')'; }
        parts.unshift(tag); n = n.parentElement;
      }
      sel = (n === document.body ? 'body > ' : '') + parts.join(' > ');
      try { return document.querySelectorAll(sel).length === 1; } catch (x) { return false; }
    });
    return sel.slice(0, 300);
  }
  function nearbyOf(el) {
    var heading = '', box = el, n = el, i;
    for (i = 0; i < 8 && n && n !== document.body; i++, n = n.parentElement) {
      var hd = n.querySelector && n.querySelector('h1,h2,h3');
      if (hd && !root.contains(hd)) { heading = hd.textContent; box = n; break; }
    }
    if (!heading) {
      var prev = null;
      document.querySelectorAll('h1,h2,h3').forEach(function (x) { if (x.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING) prev = x; });
      if (prev) heading = prev.textContent;
    }
    heading = squash(heading).slice(0, 120);
    var text = squash(box.innerText || box.textContent);
    if (heading && text.indexOf(heading) === 0) text = text.slice(heading.length).trim();
    return { heading: heading, text: (heading + (text ? ' | ' + text.slice(0, 280) : '')).slice(0, 560) };
  }
  function bgUrl(el) { var m = /url\(["']?([^"')]+)["']?\)/.exec(getComputedStyle(el).backgroundImage || ''); return m ? m[1] : ''; }
  function kindOf(el) { return el.tagName === 'IMG' ? 'img' : 'background'; }
  function srcOf(el) {
    var u = kindOf(el) === 'img' ? (el.currentSrc || el.getAttribute('src') || '') : bgUrl(el);
    if (/^data:/i.test(u)) return '';
    try { var a = new URL(u, location.href); u = a.origin === location.origin ? a.pathname + a.search : a.href; } catch (x) { /* keep it as it is */ }
    return u.length > 500 ? '' : u;
  }
  function targetOf(el) {
    var r = el.getBoundingClientRect();
    return { page: location.pathname, selector: cssPath(el), kind: kindOf(el), src: srcOf(el), alt: squash(el.getAttribute('alt') || el.getAttribute('aria-label')).slice(0, 200),
      nearby: nearbyOf(el).text, name: slotBase(el), width: Math.round(r.width), height: Math.round(r.height) };
  }
  /* a new slot's name: the closest heading above the image, else its alt text, slugged, never a bare tag, and not one a slot already has.
     slots.py makes the same name on its side (suggest) and also holds back names that open requests have taken. */
  var BARE = /^(a|article|aside|body|button|div|figure|footer|header|image|img|li|main|nav|p|picture|section|span|ul)$/;
  function slugOf(t) { var s = squash(t).toLowerCase().replace(/['\u2019]/g, '').replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, ''), c; if (s.length > 32) { c = s.slice(0, 33).lastIndexOf('-'); s = c >= 12 ? s.slice(0, c) : s.slice(0, 32); } return s.replace(/-+$/, ''); }
  function headingFor(el) {
    var n = el.parentElement, i, hs, pick;
    for (i = 0; i < 10 && n && n !== document.documentElement; i++, n = n.parentElement) {
      hs = Array.prototype.filter.call(n.querySelectorAll('h1,h2,h3,h4,h5,h6'), function (x) { return !root.contains(x) && !x.contains(el) && squash(x.textContent); });
      if (!hs.length) continue;
      pick = hs[0];
      hs.forEach(function (x) { if (x.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING) pick = x; });
      return pick.textContent;
    }
    return '';
  }
  function slotBase(el) {
    var c = [headingFor(el), el.getAttribute('alt'), el.getAttribute('aria-label')], i, s;
    for (i = 0; i < c.length; i++) { s = slugOf(c[i]); if (s && !BARE.test(s)) return s; }
    return '';
  }
  function shortName(el) {
    var base = slotBase(el), id = base, n = 2;
    if (!base) { for (n = 1; slots['image-' + n]; n++); return 'image-' + n; }
    while (slots[id]) id = base + '-' + n++;
    return id;
  }

  /* hovering any image that is not a slot: a dashed outline and a Find options chip */
  function candidate(el) {
    if (!el || el.nodeType !== 1 || el === document.body || el === document.documentElement || el.closest('[data-envato-slot],.asp-slot,.asp-mbox,.asp-hud,.asp-pvh')) return null;
    var url = el.tagName === 'IMG' ? (el.currentSrc || el.getAttribute('src') || '') : bgUrl(el);
    if (el.tagName !== 'IMG' && !/url\(/.test(getComputedStyle(el).backgroundImage || '')) return null;
    if (!url || /\.svg(\?|#|$)/i.test(url) || /^data:image\/svg/i.test(url)) return null;
    var r = el.getBoundingClientRect();
    return r.width >= 64 && r.height >= 64 ? el : null;
  }
  function probe(x, y) {
    if (!root || root.classList.contains('asp-open')) return;
    var stack = document.elementsFromPoint(x, y), i, c;
    for (i = 0; i < stack.length; i++) {
      if (root.contains(stack[i])) return;
      c = candidate(stack[i]);
      if (c) { if (c !== chipEl) { kbEl = null; showChip(c); } else clearTimeout(chipTimer); return; }
    }
    if (chipEl && !kbEl) hideChip();
  }
  function placeBox(el) {
    var r = el.getBoundingClientRect();
    fbox.style.left = r.left + 'px'; fbox.style.top = r.top + 'px'; fbox.style.width = r.width + 'px'; fbox.style.height = r.height + 'px'; fbox.hidden = false;
  }
  function showChip(el) {
    clearTimeout(chipTimer);
    chipEl = el; chip.hidden = false; placeBox(el);
    var r = el.getBoundingClientRect(), vw = document.documentElement.clientWidth, w = chip.offsetWidth || 100;
    chip.style.left = Math.max(8, Math.min(r.right, vw) - w - 10) + 'px';
    chip.style.top = Math.max(8, r.top + 10) + 'px';
  }
  function hideChip(now) {
    clearTimeout(chipTimer);
    var f = function () { chipEl = null; chip.hidden = true; if (!fctx) fbox.hidden = true; };
    if (now) f(); else chipTimer = setTimeout(f, 160);
  }

  /* keyboard: an image that is not already focusable gets tabindex 0 (and data-asp-fk, so it can be taken off again). One inside a link,
     button or other focusable element, or already given a tabindex, is left alone: its own element takes the focus and Tab then
     reaches the chip. Focus shows the chip; Enter or Space on a marked image opens it. */
  var FOCUSY = 'a[href],button,input,select,textarea,summary,label,iframe,[tabindex]:not([tabindex="-1"]),[contenteditable],[role="button"],[role="link"]';
  var markAt = 0, markT = 0;
  function markFocusable() {
    if (!root) return;
    var wait = 1000 - (Date.now() - markAt);
    if (wait > 0) { if (!markT) markT = setTimeout(function () { markT = 0; markFocusable(); }, wait); return; }
    markAt = Date.now();
    var all = document.body.querySelectorAll('*'), i, el, n = Math.min(all.length, 4000);
    for (i = 0; i < n; i++) {
      el = all[i];
      if (root.contains(el)) continue;
      if (el.hasAttribute('data-asp-fk')) { if (!candidate(el)) el.removeAttribute('data-asp-fk'), el.removeAttribute('tabindex'); continue; }
      if (!el.closest(FOCUSY) && !el.closest('[aria-hidden="true"],[inert]') && candidate(el)) { el.setAttribute('tabindex', '0'); el.setAttribute('data-asp-fk', ''); }
    }
  }
  function focusCand(t) {
    if (!t || t.nodeType !== 1) return null;
    var c = candidate(t), im;
    if (c) return c;
    if (t.matches('a[href],button,[role="button"]')) { im = Array.prototype.filter.call(t.querySelectorAll('img'), function (x) { return candidate(x); }); return im[0] || null; }
    return null;
  }
  function focusIn(ev) {
    var t = ev.target, c;
    if (!root || !t || t.nodeType !== 1 || root.contains(t)) return;
    c = focusCand(t);
    if (c && t.matches(':focus-visible')) { kbEl = t; showChip(c); }
    else if (kbEl) { kbEl = null; hideChip(); }
  }
  function focusOut(ev) {
    var rt = ev.relatedTarget;
    if (!root || !kbEl || (ev.target !== kbEl && ev.target !== chip)) return;
    if (rt && (rt === chip || rt === kbEl || root.contains(rt) || focusCand(rt))) return;
    kbEl = null; hideChip();
  }
  function keyFind(ev) {
    var t = ev.target;
    if (!root || ev.altKey || ev.ctrlKey || ev.metaKey) return;
    if ((ev.key === 'Enter' || ev.key === ' ') && t.hasAttribute && t.hasAttribute('data-asp-fk') && candidate(t)) { ev.preventDefault(); openFind(t); return; }
    if (ev.key !== 'Tab') return;
    if (t === kbEl && !ev.shiftKey && chipEl && !chip.hidden && !t.hasAttribute('data-asp-fk')) { ev.preventDefault(); chip.focus({ preventScroll: true }); }
    else if (t === chip && kbEl) { if (ev.shiftKey) ev.preventDefault(); kbEl.focus({ preventScroll: true }); }   // forwards, the browser then moves on from the image
  }
  /* touch: the first tap on an image shows the chip (the tap still reaches the page, so a link still goes where it goes); a second tap on
     the same image opens Find options, unless the image is inside a link or button, where only the chip opens it. */
  function tapDown(ev) {
    if (ev.pointerType !== 'touch' || !root) return;
    tapEl = null;
    if (chipEl && !root.contains(ev.target) && !root.classList.contains('asp-open') && document.elementsFromPoint(ev.clientX, ev.clientY).indexOf(chipEl) >= 0 && (chipEl.hasAttribute('data-asp-fk') || !chipEl.closest(FOCUSY))) {
      tapEl = chipEl; setTimeout(function () { tapEl = null; }, 700);
    }
    probe(ev.clientX, ev.clientY);
  }
  function tapClick(ev) {
    var el = tapEl;
    tapEl = null;
    if (el && root && !root.contains(ev.target)) { ev.preventDefault(); ev.stopPropagation(); openFind(el); }
  }
  function teardown() {
    if (!root) return;
    document.querySelectorAll('[data-asp-fk]').forEach(function (el) { el.removeAttribute('data-asp-fk'); el.removeAttribute('tabindex'); });
    clearTimeout(markT); clearTimeout(chipTimer); clearInterval(listenT); if (obs) obs.disconnect();
    if (styleEl) styleEl.remove();
    clearTimeout(dEndTimer); if (endFn) html.removeEventListener('transitionend', endFn);
    licRun = false; licGen++; clearTimeout(licT); clearTimeout(licDeferT); clearTimeout(licCopyT); licEls = null;
    releasePage();
    html.classList.remove('asp-dw', 'asp-dwo'); html.style.removeProperty('--asp-ml'); if (!html.getAttribute('style')) html.removeAttribute('style');
    unmarkFixed(); pushed = dOpen = false;
    Object.keys(E).forEach(function (id) { detach(E[id]); delete E[id]; });
    root.remove(); root = null; chipEl = kbEl = null; fctx = null;
    document.body.classList.remove('asp-sheet-open');
  }

  /* the request row: field, status, added, copied, failed, note. 32px each so swapping never moves the drawer. */
  function frNode(c, find) {
    var n, inp;
    if (c.fr === 'field') {
      n = h('<div class="asp-sfd"><span class="asp-conn" role="img"></span><input class="asp-in" id="asp-in" type="text" enterkeyhint="send" autocomplete="off" spellcheck="false" maxlength="300"><button type="button" class="asp-send" data-act="send" aria-label="Send to Claude">' + I.send + '</button></div>');
      inp = n.querySelector('.asp-in');
      inp.value = c.draft; inp.dataset.ph = c.ph; inp.placeholder = c.ph;
      inp.setAttribute('aria-label', find ? 'What should this image show?' : 'Find more: describe what you want');
      inp.addEventListener('input', function () { c.draft = inp.value; });
      return n;
    }
    if (c.fr === 'note') {
      n = h('<div class="asp-qn"><span><b></b></span></div>'); n.insertBefore(searched(), n.firstChild);
      n.querySelector('b').textContent = c.lastQ || 'from the page text';
      return n;
    }
    n = h('<div class="asp-stat" role="status">' + (c.fr === 'status' ? '<span class="asp-ind" aria-hidden="true"></span>' : c.fr === 'failed' ? I.x : I.check) + '<span class="asp-stx"></span></div>');
    var tx = n.querySelector('.asp-stx');
    if (c.fr === 'status') {
      n.querySelector('.asp-ind').dataset.ph = c.phase;
      tx.textContent = c.phase === 'sent' ? 'Sent to Claude' : 'Searching Envato';
      n.appendChild(h('<button type="button" class="asp-ib" data-act="cancel" aria-label="Cancel request">' + I.x + '</button>'));
    } else if (c.fr === 'added') {
      tx.textContent = c.added + (c.added === 1 ? ' added' : ' added');
    } else if (c.fr === 'copied') {
      tx.textContent = 'Copied: paste it into Claude';
    } else {
      n.dataset.bad = '1';
      tx.textContent = c.msg || 'Claude could not do that';
      n.appendChild(h('<button type="button" class="asp-ib" data-act="dismiss" aria-label="Dismiss">' + I.x + '</button>'));
    }
    return n;
  }
  /* a placeholder that is always shown in full: cut with an ellipsis at a word it fits, never clipped by the field */
  function fitPh(inp) {
    var full = inp.dataset.ph || '', cv = fitPh.cv || (fitPh.cv = document.createElement('canvas').getContext('2d')), cs = getComputedStyle(inp), w = inp.clientWidth - 2, t = full;
    if (!w || !full) return;
    cv.font = cs.fontWeight + ' ' + cs.fontSize + ' ' + cs.fontFamily;
    while (t.length > 6 && cv.measureText(t).width > w) { full = full.slice(0, -1); t = full.trim() + '…'; }
    inp.placeholder = t;
  }
  function renderFr() {
    var box = q('.asp-fr', expIn);
    if (!box || !active) return;
    var c = ms(active);
    box.textContent = '';
    if (c.fr === 'none') { box.hidden = true; return; }
    box.hidden = false;
    box.appendChild(frNode(c, false));
    var inp = q('.asp-in', box); if (inp) fitPh(inp);
    syncConn();
  }
  function findPlaceholder(c) {
    var hd = c.heading;
    if (!hd) return 'Describe the image you want';
    if (hd.length > 26) { hd = hd.slice(0, 26); hd = (hd.lastIndexOf(' ') > 10 ? hd.slice(0, hd.lastIndexOf(' ')) : hd) + '…'; }
    return 'For "' + hd + '"';
  }
  function renderFindPane() {
    if (!fctx) return;
    var c = fctx.c, idle = c.fr === 'field';
    expIn.textContent = '';
    var p = h('<div class="asp-pane" data-pane="find"><div class="asp-fr asp-fr0" data-r></div>' +
      '<div class="asp-line asp-typ" data-r><div class="asp-seg" role="group" aria-label="Type"></div><span class="asp-grow"></span>' + info('Claude reads the page around this image and searches Envato.') + '</div></div>');
    var seg = p.querySelector('.asp-seg');
    TYPES.forEach(function (t) {
      var b = document.createElement('button'); b.type = 'button'; b.dataset.type = t[0]; b.textContent = t[1]; b.setAttribute('aria-pressed', String(c.type === t[0])); seg.appendChild(b);
    });
    p.querySelector('.asp-typ').hidden = !idle;
    p.querySelector('.asp-fr').appendChild(frNode(c, true));
    expIn.appendChild(p);
    exp.setAttribute('aria-label', 'Find options');
    var inp = q('.asp-in', p); if (inp) fitPh(inp);
    syncConn();
  }
  /* a change in the drawer's content: ease its height to the new natural height, as the tone sections do */
  function reflow(fn) {
    var mid = leaving && leaving === gen;           // a tool switch is fading its old pane: it carries the height
    if (reduce.matches || !exp.offsetHeight || mid) { fn(); if (!mid) exp.style.height = 'auto'; return; }
    var my = ++gen;
    freeze();
    fn();
    keepInView(expIn.getBoundingClientRect().height);
    animateHeight(expIn.getBoundingClientRect().height, DUR.resize, EASE_DRAWER, my, settle);
  }
  function refreshView(c) {
    if (fctx && fctx.c === c) reflow(renderFindPane);
    else if (active && !fctx && ms(active) === c && tool === 'images') reflow(function () { renderFr(); refreshCurate(); });
    else if (active && !fctx && ms(active) === c && tool === 'search') paintStatus();
  }

  /* opening and closing the Find options strip */
  function openFind(el) {
    if (fctx && fctx.el === el) return;
    if (active) close(false, true);
    clearTimeout(leaveTimer);
    var nb = nearbyOf(el), c = FC.get(el);
    if (!c) { c = { fr: 'field', draft: '', type: 'photo', reqId: '', phase: '', lastQ: '', added: 0, msg: '', ph: '', heading: nb.heading }; FC.set(el, c); }
    c.heading = nb.heading;
    c.ph = findPlaceholder(c);
    fctx = { el: el, c: c, back: el.hasAttribute('data-asp-fk') ? el : el.closest('a[href],button,[role="button"]') };
    kbEl = null; hideChip(true); placeBox(el); refreshListener();
    strip.dataset.mode = 'find'; strip.hidden = false; strip.dataset.state = 'enter';
    root.classList.add('asp-open');
    q('.asp-fid', frow).textContent = shortName(el);
    tool = null;
    showExp(); renderFindPane(); exp.style.transition = 'none'; exp.style.height = 'auto';
    place();
    void strip.offsetWidth;
    strip.dataset.state = 'open';
    reveal(el);
    if (isPhone()) {
      root.classList.toggle('asp-devgap', !!document.querySelector('nextjs-portal'));
      document.body.classList.add('asp-sheet-open');
      el.scrollIntoView({ block: 'start', behavior: reduce.matches ? 'auto' : 'smooth' });
    }
    var inp = q('.asp-in', expIn); if (inp) inp.focus({ preventScroll: true });
  }
  function closeFind(returnFocus, instant) {
    if (!fctx) return;
    var back = fctx.back;
    fctx = null; fbox.hidden = true; gen++;
    root.classList.remove('asp-open');
    document.body.classList.remove('asp-sheet-open');
    if (instant) { strip.hidden = true; strip.dataset.state = ''; hideExp(); }
    else { strip.dataset.state = 'leave'; leaveTimer = setTimeout(function () { strip.hidden = true; hideExp(); }, isPhone() ? 220 : 140); }
    if (returnFocus && back && back.isConnected) back.focus({ preventScroll: true });
  }
  function updateBadge() {
    if (!active) return;
    var ib = q('[data-tool="images"]', row), b = q('.asp-badge', ib), n = ms(active).fresh, show = n > 0 && tool !== 'images';
    ib.setAttribute('aria-label', show ? 'Images, ' + n + ' new' : 'Images');
    if (!show) { b.hidden = true; return; }
    b.textContent = String(n);
    b.hidden = false;
  }

  /* ---------- the Search tool: kind, words, style, and what will be searched ---------- */
  var TIP_KIND = 'Kind decides which styles apply. A photo, an illustration and an infographic are searched differently.';
  var SEARCH = { styles: null, loading: null };
  var SS = {};                       // slot id -> {brief, view, key, seq, t}
  var ss = function (id) { return SS[id] || (SS[id] = { brief: null, view: null, key: '', seq: 0, t: 0, ck: '', touched: {}, sort: null }); };
  function loadStyles() {
    if (SEARCH.styles) return Promise.resolve(SEARCH.styles);
    return SEARCH.loading || (SEARCH.loading = api('GET', '/api/styles').then(function (j) { SEARCH.styles = j; return j; }, function (e) { SEARCH.loading = null; throw e; }));
  }
  var styleOf = function (sid) { var l = SEARCH.styles ? SEARCH.styles.styles : []; for (var i = 0; i < l.length; i++) if (l[i].id === sid) return l[i]; return null; };
  var briefMax = function () { return (SEARCH.styles && SEARCH.styles.briefLimit) || 600; };
  var queryMax = function () { return (SEARCH.styles && SEARCH.styles.queryLimit) || 60; };
  function styleFor(id) {
    var s = slots[id], k = slotType(id);
    if (s.style === 'none') return 'none';
    if (s.style && SEARCH.styles && styleOf(s.style) && styleOf(s.style).kind === k) return s.style;
    return (SEARCH.styles && SEARCH.styles.defaults[k]) || 'none';
  }
  function searchBody(action) {
    var id = active, st = ss(id), b = (st.brief || '').trim();
    if (b.length > briefMax()) return null;
    var body = { action: action || 'more', type: slotType(id), brief: b, slot: id, style: styleFor(id) }, sort = sortNow(id);
    body.criteria = critNow(id);
    if (sort) body.sort = sort;
    return body;
  }
  /* criteria and sort pills: what the style and kind start with, then the person's own changes for this slot */
  var CRIT_SHOW = { photo: ['colors', 'orientation', 'number_of_people'], illustration: ['categories', 'is_vector', 'is_layered', 'part_of_pack'], infographic: ['orientation', 'is_vector', 'is_layered'] };
  var CRIT_LABEL = { colors: 'Colour', orientation: 'Orientation', number_of_people: 'People', categories: 'Category', is_vector: 'Vector only', is_layered: 'Layered', part_of_pack: 'Part of a pack' };
  var CRIT_NOTE = { illustration: 'No colour filter for illustrations. Put the colour in the words.' };
  var upFirst = function (t) { t = String(t); return t.charAt(0).toUpperCase() + t.slice(1); };
  var critLabel = function (n) { return CRIT_LABEL[n] || upFirst(n.replace(/^is_/, '').replace(/_/g, ' ')); };
  /* what the current style starts from: the helper's resolved filters and sort for the style (never the compose reply, which needs a brief) */
  function styleStart(id) {
    var st = styleOf(styleFor(id)), r = st && st.resolved, k = slotType(id);
    var kd = SEARCH.styles && SEARCH.styles.kindDefaults && SEARCH.styles.kindDefaults[k];
    return { filters: Object.assign({}, r ? r.filters : (kd || {})), sort: r && r.sort && r.sort !== 'relevance' ? r.sort : null };
  }
  function critSpecs(k, id) {
    var all = (SEARCH.styles && SEARCH.styles.criteria && SEARCH.styles.criteria[k]) || [], names = CRIT_SHOW[k].slice();
    if (id) {
      var f = styleStart(id).filters;      // a criterion the style sets is shown even when it is not in the usual list (infographic category stays fixed and hidden)
      Object.keys(f).forEach(function (n) { if (names.indexOf(n) < 0 && !(k === 'infographic' && n === 'categories') && f[n] != null && f[n] !== false) names.push(n); });
    }
    return names.map(function (n) { return all.filter(function (c) { return c.name === n; })[0]; }).filter(Boolean);
  }
  function critNow(id) {
    var st = ss(id), k = slotType(id), v = styleStart(id).filters, out = {};
    critSpecs(k, id).forEach(function (c) {
      var x = c.name in st.touched ? st.touched[c.name] : v[c.name];
      if (x == null || x === false || (Array.isArray(x) && !x.length)) return;
      out[c.name] = c.type === 'many' ? [].concat(x) : c.type === 'one' ? [].concat(x)[0] : true;
    });
    return out;
  }
  function sortNow(id) { return ss(id).sort || styleStart(id).sort; }
  function pill(label, attrs) {
    var b = document.createElement('button'); b.type = 'button'; b.className = 'asp-pill'; b.textContent = label; b.setAttribute('aria-pressed', 'false');
    Object.keys(attrs).forEach(function (a) { b.dataset[a] = attrs[a]; });
    return b;
  }
  function critRow(box, label, pills) {
    var l = document.createElement('span'); l.className = 'asp-sl asp-lp'; l.textContent = label;
    var d = document.createElement('div'); d.className = 'asp-pills'; d.setAttribute('role', 'group'); d.setAttribute('aria-label', label);
    pills.forEach(function (b) { d.appendChild(b); });
    box.appendChild(l); box.appendChild(d);
  }
  function paintCrit(id) {
    var box = searchEl('.asp-crit'); if (!box || !SEARCH.styles) return;
    var st = ss(id), k = slotType(id);
    var specs = critSpecs(k, id), sig = specs.map(function (c) { return c.name; }).join(',');
    if (st.ck !== k) { st.ck = k; st.touched = {}; st.sort = null; box.textContent = ''; }
    if (st.cs !== sig) { st.cs = sig; box.textContent = ''; }
    if (!box.firstChild) {
      var bools = [];
      specs.forEach(function (c) {
        if (c.type === 'bool') { bools.push(c); return; }
        var ps = c.type === 'one' ? [pill('Any', { crit: c.name, val: '' })] : [];
        c.values.forEach(function (x) { ps.push(pill(upFirst(x), { crit: c.name, val: x })); });
        critRow(box, critLabel(c.name), ps);
      });
      critRow(box, 'Sort', (SEARCH.styles.sorts || []).map(function (x) { return pill(x.label, { sort: x.id }); }));
      if (bools.length) critRow(box, 'Only', bools.map(function (c) { return pill(critLabel(c.name), { crit: c.name, val: 'on' }); }));
      if (CRIT_NOTE[k]) { var l = document.createElement('span'); l.className = 'asp-sl asp-lp'; l.textContent = 'Colour'; var n = document.createElement('span'); n.className = 'asp-cnote'; n.textContent = CRIT_NOTE[k]; box.appendChild(l); box.appendChild(n); }
    }
    var now = critNow(id), srt = sortNow(id) || 'relevance', lk = slots[id].state !== 'draft', kinds = {};
    specs.forEach(function (c) { kinds[c.name] = c.type; });
    box.querySelectorAll('.asp-pill').forEach(function (b) {
      var on;
      if (b.dataset.sort) on = b.dataset.sort === srt;
      else if (kinds[b.dataset.crit] === 'bool') on = !!now[b.dataset.crit];
      else if (kinds[b.dataset.crit] === 'many') on = (now[b.dataset.crit] || []).indexOf(b.dataset.val) >= 0;
      else on = b.dataset.val === '' ? !(b.dataset.crit in now) : now[b.dataset.crit] === b.dataset.val;
      b.setAttribute('aria-pressed', String(on)); b.disabled = lk;
    });
  }
  function pressPill(id, b) {
    var st = ss(id), k = slotType(id);
    if (b.dataset.sort) { st.sort = b.dataset.sort; paintCrit(id); return; }
    var name = b.dataset.crit, c = critSpecs(k, id).filter(function (x) { return x.name === name; })[0], cur = critNow(id)[name];
    if (!c) return;
    if (c.type === 'bool') st.touched[name] = !cur;
    else if (c.type === 'one') st.touched[name] = b.dataset.val === '' || cur === b.dataset.val ? null : b.dataset.val;
    else { var l = (cur || []).slice(), i = l.indexOf(b.dataset.val); if (i < 0) l.push(b.dataset.val); else l.splice(i, 1); st.touched[name] = l.length ? l : null; }
    paintCrit(id);
  }
  var searchEl = function (sel) { return q(sel, expIn); };
  function softReflow(fn) {
    if (reduce.matches || !exp.offsetHeight || (leaving && leaving === gen)) { fn(); return; }   // mid-switch: the switch carries the height
    var my = ++gen, from = freeze();
    fn();
    var to = expIn.getBoundingClientRect().height;
    if (Math.abs(to - from) < 0.5) { exp.style.height = 'auto'; return; }
    keepInView(to);
    animateHeight(to, DUR.resize, EASE_DRAWER, my, settle);
  }
  /* tests only: the page sets window.__ASP_TEST__ before this file loads, to start height animations directly */
  if (window.__ASP_TEST__) window.__aspTest = { animateHeight: animateHeight, softReflow: softReflow, resizePane: resizePane, settle: settle, expIn: function () { return expIn; }, gen: function () { return gen; } };
  function paintStyle(id) {
    paintPicker();
    var sel = searchEl('.asp-sel'); if (!sel) return;
    var k = slotType(id), cur = styleFor(id), list = SEARCH.styles ? SEARCH.styles.styles.filter(function (x) { return x.kind === k; }) : [];
    sel.textContent = '';
    list.forEach(function (x) { var o = document.createElement('option'); o.value = x.id; o.textContent = x.name + (x.default ? ' (Default)' : ''); sel.appendChild(o); });
    var none = document.createElement('option'); none.value = 'none'; none.textContent = 'No style'; sel.appendChild(none);
    sel.value = cur;
    var st = styleOf(cur), chips = searchEl('.asp-chips');
    searchEl('.asp-avoid').textContent = st ? (st.avoid.length ? 'Avoids ' + st.avoid.join(', ') : '') : 'Only your words are searched';
    chips.textContent = '';
    (st ? st.words : []).forEach(function (w) { var c = document.createElement('span'); c.className = 'asp-chip'; c.textContent = w; chips.appendChild(c); });
    paintCrit(id);
    searchEl('.asp-seg').querySelectorAll('[data-kind]').forEach(function (b) { var on = b.dataset.kind === k; b.setAttribute('aria-checked', String(on)); b.tabIndex = on ? 0 : -1; });
  }
  function paintWords(id) {
    if (!active || active !== id || tool !== 'search' || !searchEl('.asp-qtx')) return;
    var st = ss(id), v = st.view, lim = queryMax(), box = searchEl('.asp-qtx');
    box.textContent = '';
    if (!v || !(st.brief || '').trim()) {
      var hint = document.createElement('span'); hint.className = 'asp-hint'; hint.textContent = 'Type what this image shows'; box.appendChild(hint);
    } else {
      v.parts.forEach(function (p, i) {
        if (i) box.appendChild(document.createTextNode(' '));
        var cut = Math.max(0, Math.min(p.text.length, (v.limit || lim) - p.start)), wrap = box;
        if (p.from !== 'brief') { wrap = document.createElement('span'); wrap.className = 'asp-s'; box.appendChild(wrap); }
        if (cut) wrap.appendChild(document.createTextNode(p.text.slice(0, cut)));
        if (cut < p.text.length) { var o = document.createElement('span'); o.className = 'asp-e'; o.textContent = p.text.slice(cut); wrap.appendChild(o); }
      });
    }
    var len = v ? v.length : 0, over = !!v && !v.fits;
    var ln = searchEl('.asp-slen'); ln.textContent = len + ' of ' + (v ? v.limit : lim); ln.dataset.over = over ? '1' : '0';
    ln.dataset.tip = over ? 'The search takes ' + lim + ' characters. Words in colour are left out.' : 'Characters searched, of ' + lim;
    var m = searchEl('.asp-meter'); m.dataset.over = over ? '1' : '0'; searchEl('.asp-meter i').style.transform = 'scaleX(' + Math.min(1, len / (v ? v.limit : lim)) + ')';
    paintCrit(id);
    var w = searchEl('.asp-swarn'); w.hidden = !(v && v.briefTooLong); w.textContent = 'Your words alone are over ' + lim + '. Shorten them.';
  }
  function paintStatus() {
    var box = searchEl('.asp-sst'), go = searchEl('#asp-sgo');
    if (!box || !active) return;
    var c = ms(active);
    box.textContent = '';
    var idle = c.fr === 'none' || c.fr === 'field';
    box.hidden = idle;
    if (!idle) box.appendChild(frNode(c, false));
    go.hidden = c.fr === 'status';
    var lk = searchEl('#asp-slike'); if (lk) lk.hidden = go.hidden;
  }
  /* the like button and the history of past searches (kept count and slot.searches) */
  function relTime(iso) {
    var t = Date.parse(iso), now = new Date(), d = new Date(t), mins = Math.floor((now - t) / 60000);
    if (isNaN(t)) return '';
    if (mins < 1) return 'just now';
    if (mins < 60) return mins + ' min ago';
    if (mins < 1440) return Math.floor(mins / 60) + ' h ago';
    var y = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1);
    if (d.getFullYear() === y.getFullYear() && d.getMonth() === y.getMonth() && d.getDate() === y.getDate()) return 'Yesterday';
    return d.toLocaleDateString('en-AU', { day: 'numeric', month: 'short' });
  }
  function paintHist(id) {
    var p = q('[data-pane="search"]', expIn); if (!p || !slots[id]) return;
    var s = slots[id], list = s.searches || [], lk = s.state !== 'draft', n = tally(s).kept;
    var like = q('#asp-slike', p);
    like.textContent = ''; like.insertAdjacentHTML('afterbegin', I.pin || '');
    like.appendChild(document.createTextNode(n ? 'Find more like the ' + n + ' kept' : 'Find more like the kept'));
    like.setAttribute('aria-disabled', String(lk || !n));
    like.dataset.tip = lk ? 'Unlock this image to search' : n ? 'Ask Claude for more like the kept images' : 'Keep an image first';
    var box = q('.asp-hist', p), hl = q('.asp-hl', p), sig = list.map(function (e) { return e.when + e.query; }).join('|') + (lk ? 'L' : '');
    box.hidden = !list.length;
    if (hl.dataset.sig === sig) return;
    hl.dataset.sig = sig; hl.textContent = '';
    q('.asp-hh', p).textContent = 'History for this image (' + list.length + ')';
    list.forEach(function (e, i) {
      var b = document.createElement('button'); b.type = 'button'; b.className = 'asp-he'; b.dataset.i = String(i); b.disabled = lk; b.setAttribute('role', 'listitem');
      b.dataset.tip = e.query;
      var a = document.createElement('span'); a.className = 'asp-hq'; a.textContent = e.query;
      var m = document.createElement('span'); m.className = 'asp-hm'; m.textContent = e.added + ' added \u00b7 ' + relTime(e.when);
      b.appendChild(a); b.appendChild(m); hl.appendChild(b);
    });
  }
  function useHist(id, i) {
    var s = slots[id], e = s && s.searches && s.searches[i], st = ss(id);
    if (!e || s.state !== 'draft') return;
    st.brief = e.brief || '';
    var inp = searchEl('#asp-sin'); if (inp) inp.value = st.brief;
    if (e.kind !== slotType(id) && SEARCH.styles && ['photo', 'illustration', 'infographic'].indexOf(e.kind) >= 0) {
      var was = { type: s.type, style: s.style };
      s.type = e.kind; st.touched = {}; st.sort = null; saveSlot(id, { type: e.kind }, was);
    }
    var sty = e.style, k = slotType(id);
    if (sty && (sty === 'none' || (styleOf(sty) && styleOf(sty).kind === k)) && sty !== styleFor(id)) {
      var back = { style: s.style }; s.style = sty; st.touched = {}; st.sort = null; saveSlot(id, { style: sty }, back);
    }
    softReflow(function () { paintStyle(id); paintHist(id); syncSearch(); });
    runCompose(id, true);
  }
  function syncSearch() {
    var p = q('[data-pane="search"]', expIn); if (!p || !active) return;
    var lk = slots[active].state !== 'draft', st = ss(active), n = (st.brief || '').length, over = n > briefMax();
    p.querySelectorAll('input,select,.asp-seg button,.asp-pill').forEach(function (b) { b.disabled = lk; });
    var num = q('.asp-snum', p); num.textContent = n + '/' + briefMax(); num.dataset.over = over ? '1' : '0';
    paintHist(active);
    var go = q('#asp-sgo', p);
    go.setAttribute('aria-disabled', String(lk || over));
    go.dataset.tip = lk ? 'Unlock this image to search again' : over ? 'The brief is over ' + briefMax() + ' characters. Shorten it to search' : 'Ask Claude for more images';
  }
  function runCompose(id, now) {
    var st = ss(id); clearTimeout(st.t);
    var here = function () { return active === id && tool === 'search' && !!q('[data-pane="search"]', expIn); };
    var repaint = function () { if (here()) softReflow(function () { paintWords(id); }); };   // never resize another pane's drawer
    var go = function () {
      if (!SEARCH.styles) return;
      var kind = slotType(id), style = styleFor(id), brief = (st.brief || '').trim();
      if (!brief) { st.view = null; st.key = ''; repaint(); return; }
      if (brief.length > briefMax()) return;           // never cut the text: the words shown stay as they were
      var key = kind + '|' + style + '|' + brief;
      if (key === st.key && st.view) return;
      var n = ++st.seq;
      api('GET', '/api/compose?slot=' + encodeURIComponent(id) + '&kind=' + kind + '&style=' + encodeURIComponent(style) + '&brief=' + encodeURIComponent(brief)).then(function (j) {
        if (n !== st.seq) return;
        st.view = j; st.key = key; repaint();
      }, function () { if (n !== st.seq) return; st.view = null; st.key = ''; repaint(); });
    };
    if (now) go(); else st.t = setTimeout(go, 150);
  }
  function saveSlot(id, body, back) {
    api('POST', '/api/slots/' + encodeURIComponent(id), body).catch(function (err) {
      Object.keys(back).forEach(function (k) { if (back[k] === undefined) delete slots[id][k]; else slots[id][k] = back[k]; });
      if (active === id && tool === 'search') softReflow(function () { paintStyle(id); syncSearch(); });
      paintPicker(); styLabels();
      runCompose(id, true);
      status('Not saved: ' + err.message, true); setTimeout(function () { status(''); }, 5000);
    });
  }
  function pickKind(k) {
    var id = active, s = slots[id];
    if (!s || s.state !== 'draft' || k === slotType(id)) return;
    var d = (SEARCH.styles && SEARCH.styles.defaults[k]) || 'none', back = { type: s.type, style: s.style };
    s.type = k; s.style = d;
    ss(id).touched = {}; ss(id).sort = null;
    softReflow(function () { paintStyle(id); syncSearch(); });
    saveSlot(id, { type: k, style: d }, back);
    runCompose(id, true);
  }
  function pickStyle(v) {
    var id = active, s = slots[id];
    if (!s || s.state !== 'draft') return;
    var back = { style: s.style };
    if (v === '' || v == null) { v = null; delete s.style; } else s.style = v;
    ss(id).touched = {}; ss(id).sort = null;
    if (tool === 'search' && searchEl('.asp-sel')) softReflow(function () { paintStyle(id); }); else paintPicker();
    styLabels();
    saveSlot(id, { style: v }, back);
    runCompose(id, true);
  }
  /* the style picker in the strip: the kind's styles, Default (name) to follow the kind's default, and No style */
  function paintPicker() {
    var sel = root && q('.asp-pks'); if (!sel || !active || !slots[active]) return;
    var id = active, s = slots[id], k = slotType(id), lk = s.state !== 'draft', d = SEARCH.styles && SEARCH.styles.defaults[k], dn = d && styleOf(d);
    if (!SEARCH.styles) { loadStyles().then(function () { if (active === id) paintPicker(); }, function () {}); }
    q('.asp-snm').textContent = s.where || id;
    sel.textContent = '';
    var add = function (v, t) { var o = document.createElement('option'); o.value = v; o.textContent = t; sel.appendChild(o); };
    (SEARCH.styles ? SEARCH.styles.styles.filter(function (x) { return x.kind === k; }) : []).forEach(function (x) { add(x.id, x.name + (x.default ? ' (Default)' : '')); });
    add('', 'Default' + (dn ? ' (' + dn.name + ')' : ''));
    add('none', 'No style');
    var v = s.style === 'none' ? 'none' : (s.style && styleOf(s.style) && styleOf(s.style).kind === k ? s.style : '');
    sel.value = v;
    sel.disabled = lk;
    var w = sel.parentNode; w.dataset.lk = lk ? '1' : '0';
    if (lk) w.dataset.tip = 'Locked. Unlock to change the style.'; else delete w.dataset.tip;
  }
  /* The Styles tab: the list of named styles and an editor that saves as you change it. The data is the same body
     GET and POST /api/styles return, kept in STY.data and also handed to the Search pane's cache. */
  var STY = { data: null, view: 'list', id: null, newKind: null, timers: {}, msgT: null, armT: null };
  var STY_ICON = {
    photo: '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3.5" y="5" width="17" height="14" rx="2.5"/><circle cx="9" cy="10" r="1.5"/><path d="M20.5 15l-4.25-4.25L8.5 18.5"/></svg>',
    illustration: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 19l1-4L16.5 4.5a2 2 0 0 1 2.8 2.8L8.8 17.8z"/><path d="M14.5 6.5l3 3"/></svg>',
    infographic: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 19.5V11M12 19.5V5M19 19.5v-6"/></svg>'
  };
  var STY_LIMIT = { name: 40, medium: 40, words: 12, avoid: 12 };
  var styP = function () { return dpanes[3]; };
  var styQ = function (sel) { return styP().querySelector(sel); };
  var styKindName = function (k) { for (var i = 0; i < TYPES.length; i++) if (TYPES[i][0] === k) return TYPES[i][1]; return k; };
  var styById = function (id) { var l = STY.data ? STY.data.styles : []; for (var i = 0; i < l.length; i++) if (l[i].id === id) return l[i]; return null; };
  var styPlural = function (n) { return n + (n === 1 ? ' image' : ' images'); };
  var styList = function (t) { return String(t || '').split(',').map(function (x) { return x.trim(); }).filter(Boolean); };
  function styApply(j) {
    STY.data = j; SEARCH.styles = j;
    q('[data-n="sty"]').textContent = String(j.styles.length);
  }
  function styLoad() {
    return api('GET', '/api/styles').then(function (j) {
      styApply(j);
      if (STY.view === 'edit' && !styById(STY.id)) STY.view = 'list';
      if (STY.view === 'list') styRenderList();
      return j;
    }, function (e) { styMsg(e.message, true); });
  }
  /* an ease for any change of what the tab shows: the height moves from where it is to the new natural height, and
     the pane's padding is constant, so nothing is left to vanish at the end */
  function styEase(mutate, fadeEl) {
    if (!dOpen || reduce.matches || curTab !== 3) { mutate(); return; }
    var from = pbox.getBoundingClientRect().height;
    if (hAnim) { hAnim.cancel(); hAnim = null; }
    pbox.style.height = ''; pbox.classList.remove('asp-anim');
    var my = ++hGen;
    mutate();
    var to = pbox.getBoundingClientRect().height;
    if (fadeEl) fadeEl.animate([{ opacity: 0, transform: 'translateY(4px)' }, { opacity: 1, transform: 'none' }], { duration: DRW.fadeIn, easing: EASE_OUT, fill: 'backwards' });
    easeHeight(from, to, my, null);
  }
  function styMsg(text, bad) {
    var m = styQ('.asp-fsave'); clearTimeout(STY.msgT);
    if (!m) return;
    m.textContent = text; m.dataset.bad = bad ? '1' : '0';
    STY.msgT = setTimeout(function () { m.textContent = ''; }, bad ? 5000 : 1800);
  }
  function styRenderList() {
    var ul = styQ('.asp-stl'), d = STY.data; if (!ul || !d) return;
    ul.textContent = '';
    d.styles.forEach(function (s) {
      var li = mk('li'), b = mk('button', 'asp-strw'), t = mk('span', 'asp-stile'), body = mk('span', 'asp-stb'), nm = mk('span', 'asp-stn'), meta = mk('span', 'asp-stm');
      b.type = 'button'; b.dataset.sid = s.id; b.setAttribute('aria-label', 'Edit ' + s.name);
      t.appendChild(h(STY_ICON[s.kind] || STY_ICON.photo));
      nm.appendChild(mk('span', 'asp-stnt', s.name));
      if (s.default) nm.appendChild(mk('span', 'asp-sdef', 'Default'));
      meta.textContent = [styKindName(s.kind)].concat([[s.medium].concat(s.words || []).filter(Boolean).join(', ')].filter(Boolean)).join(' · ');
      body.appendChild(nm); body.appendChild(meta);
      b.appendChild(t); b.appendChild(body); b.appendChild(mk('span', 'asp-stc', styPlural(s.uses.total)));
      li.appendChild(b); ul.appendChild(li);
    });
  }
  /* New style: kind, then a preset or Blank */
  function styNewKinds() {
    var g = styQ('[data-g="kind"]'); g.textContent = '';
    TYPES.forEach(function (t) { var b = pill(t[1], { sk: t[0] }); b.setAttribute('aria-pressed', String(STY.newKind === t[0])); g.appendChild(b); });
  }
  function styNewPresets() {
    var g = styQ('[data-g="preset"]'); g.textContent = '';
    g.appendChild(pill('Blank', { sp: '' }));
    (STY.data.presets || []).filter(function (p) { return p.kind === STY.newKind; }).forEach(function (p) { g.appendChild(pill(p.name, { sp: p.id })); });
  }
  function styToggleNew() {
    var btn = styQ('[data-sa="new"]'), box = styQ('.asp-snewp'), open = box.hidden;
    btn.setAttribute('aria-expanded', String(open));
    styEase(function () { box.hidden = !open; STY.newKind = null; styQ('.asp-snp2').hidden = true; if (open) styNewKinds(); }, open ? box : null);
    if (open) { var f = box.querySelector('.asp-pill'); if (f) f.focus({ preventScroll: true }); }
  }
  function styPickKind(k) {
    STY.newKind = k; styNewKinds(); styNewPresets();
    var p2 = styQ('.asp-snp2'), was = p2.hidden;
    styEase(function () { p2.hidden = false; }, was ? p2 : null);
  }
  function styCreate(preset) {
    var k = STY.newKind, body = { action: 'add', kind: k }, pr = null, before = STY.data.styles.map(function (s) { return s.id; });
    (STY.data.presets || []).forEach(function (p) { if (p.id === preset) pr = p; });
    if (pr) { body.preset = pr.id; body.name = pr.name; } else body.name = 'New ' + styKindName(k).toLowerCase() + ' style';
    api('POST', '/api/styles', body).then(function (j) {
      var made = j.styles.filter(function (s) { return before.indexOf(s.id) < 0; })[0];
      styApply(j);
      var box = styQ('.asp-snewp'); styQ('[data-sa="new"]').setAttribute('aria-expanded', 'false');
      STY.newKind = null;
      if (made) styOpen(made.id, true);
      else { box.hidden = true; styRenderList(); }
    }, function (e) { styMsg(e.message, true); });
  }
  /* the editor */
  function styField(label, key, value, tip) {
    var wrap = mk('div', 'asp-sxr'), l = mk('label', 'asp-fl', label), i = mk('input', 'asp-fi'), er = mk('span', 'asp-ferr');
    i.type = 'text'; i.id = 'asp-sf-' + key; i.value = value; i.spellcheck = false; i.autocomplete = 'off'; i.dataset.f = key; l.htmlFor = i.id;
    er.id = 'asp-sfe-' + key; er.hidden = true; er.setAttribute('role', 'alert'); i.setAttribute('aria-describedby', er.id);
    if (tip) { l.dataset.tip = tip; }
    wrap.appendChild(l); wrap.appendChild(i); wrap.appendChild(er);
    return wrap;
  }
  function styCritSpecs(s) {
    var all = (STY.data.criteria && STY.data.criteria[s.kind]) || [], names = (CRIT_SHOW[s.kind] || []).slice(), f = s.resolved.filters;
    Object.keys(f).forEach(function (n) { if (names.indexOf(n) < 0 && !(s.kind === 'infographic' && n === 'categories') && f[n] != null && f[n] !== false) names.push(n); });
    return names.map(function (n) { return all.filter(function (c) { return c.name === n; })[0]; }).filter(Boolean);
  }
  function styRow(label, pills) {
    var w = mk('div', 'asp-sxr'), l = mk('span', 'asp-fl', label), d = mk('div', 'asp-pills');
    d.setAttribute('role', 'group'); d.setAttribute('aria-label', label);
    pills.forEach(function (b) { d.appendChild(b); });
    w.appendChild(l); w.appendChild(d);
    return w;
  }
  function styBuildPills(s) {
    var box = styQ('.asp-spills'); box.textContent = '';
    var bools = [];
    styCritSpecs(s).forEach(function (c) {
      if (c.type === 'bool') { bools.push(c); return; }
      var ps = c.type === 'one' ? [pill('Any', { crit: c.name, val: '' })] : [];
      c.values.forEach(function (x) { ps.push(pill(upFirst(x), { crit: c.name, val: x })); });
      box.appendChild(styRow(critLabel(c.name), ps));
    });
    box.appendChild(styRow('Sort', (STY.data.sorts || []).map(function (x) { return pill(x.label, { sort: x.id }); })));
    if (bools.length) box.appendChild(styRow('Only', bools.map(function (c) { return pill(critLabel(c.name), { crit: c.name, val: 'on' }); })));
    styPaintPills(s);
  }
  function styPaintPills(s) {
    var f = s.resolved.filters, kinds = {};
    styCritSpecs(s).forEach(function (c) { kinds[c.name] = c.type; });
    styQ('.asp-spills').querySelectorAll('.asp-pill').forEach(function (b) {
      var on, n = b.dataset.crit, x = f[n];
      if (b.dataset.sort) on = b.dataset.sort === (s.sort || 'relevance');
      else if (kinds[n] === 'bool') on = !!x;
      else if (kinds[n] === 'many') on = [].concat(x || []).indexOf(b.dataset.val) >= 0;
      else on = b.dataset.val === '' ? (x == null || x === false) : x === b.dataset.val;
      b.setAttribute('aria-pressed', String(on));
    });
  }
  function styPaintBits(s) {
    var d = styQ('[data-sa="def"]'), r = styQ('[data-sa="rm"]'), used = s.uses.linked > 0;
    d.textContent = s.default ? 'Default' : 'Make default'; d.setAttribute('aria-disabled', String(!!s.default)); d.dataset.on = s.default ? '1' : '0';
    d.dataset.tip = s.default ? 'This is the default ' + styKindName(s.kind).toLowerCase() + ' style' : 'Use this style for every ' + styKindName(s.kind).toLowerCase() + ' image that has no style of its own';
    r.dataset.n = String(s.uses.linked);
    r.dataset.tip = used ? 'Remove this style: its ' + s.uses.linked + ' linked images go back to the default' : 'Remove this style';
    styQ('.asp-stk').textContent = styKindName(s.kind);
    styPaintImages(s);
    styPaintPills(s);
  }
  function styBuildEditor(s) {
    var ed = styQ('[data-v="edit"]'); ed.textContent = '';
    var bar = mk('div', 'asp-sbar'), back = h('<button type="button" class="asp-sback" data-sa="back" aria-label="Back to all styles"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14.5 6l-6 6 6 6"/></svg>Styles</button>');
    var msg = mk('span', 'asp-fsave'); msg.setAttribute('role', 'status'); msg.setAttribute('aria-live', 'polite');
    bar.appendChild(back); bar.appendChild(msg); ed.appendChild(bar);
    ed.appendChild(styField('Name', 'name', s.name));
    var kw = mk('div', 'asp-sxr'), kl = mk('span', 'asp-fl', 'Kind'), kv = mk('span', 'asp-fixed');
    kv.tabIndex = 0; kv.setAttribute('aria-disabled', 'true'); kv.dataset.tip = 'The kind is fixed once the style is made';
    kv.appendChild(h(STY_ICON[s.kind] || STY_ICON.photo)); kv.appendChild(mk('span', 'asp-stk', styKindName(s.kind)));
    kw.appendChild(kl); kw.appendChild(kv); ed.appendChild(kw);
    ed.appendChild(styField('Medium', 'medium', s.medium || '', 'The look in a word or two, such as flat vector or candid'));
    ed.appendChild(styField('Words', 'words', (s.words || []).join(', '), 'Words added to every search, separated by commas'));
    ed.appendChild(styField('Avoid', 'avoid', (s.avoid || []).join(', '), 'Words to keep out of the results, separated by commas'));
    ed.appendChild(mk('div', 'asp-spills'));
    var im = mk('div', 'asp-sxr'), il = mk('span', 'asp-fl', 'Images'), iv = mk('div', 'asp-simg'), cb = mk('button', 'asp-lbb asp-lsec'), cn = mk('span', 'asp-sn'), ch = mk('span', 'asp-sh');
    cb.type = 'button'; cb.dataset.sa = 'pick'; cn.setAttribute('aria-live', 'polite'); ch.textContent = 'Click images to add or remove them'; ch.hidden = true;
    iv.appendChild(cb); iv.appendChild(cn); iv.appendChild(ch); im.appendChild(il); im.appendChild(iv); ed.appendChild(im);
    var act = mk('div', 'asp-sact'), d = mk('button', 'asp-lbb asp-lsec'), r = mk('button', 'asp-lbb asp-sdanger');
    d.type = 'button'; d.dataset.sa = 'def'; r.type = 'button'; r.dataset.sa = 'rm'; r.textContent = 'Remove';
    act.appendChild(d); act.appendChild(r); ed.appendChild(act);
    styBuildPills(s); styPaintBits(s);
  }
  function styOpen(id, fresh) {
    var s = styById(id); if (!s) return;
    STY.id = id; STY.view = 'edit'; STY.pick = false;
    styEase(function () {
      styBuildEditor(s);
      styQ('[data-v="list"]').hidden = true; styQ('.asp-snewp').hidden = true; styQ('[data-v="edit"]').hidden = false; dsc.scrollTop = 0;
    }, styQ('[data-v="edit"]'));
    var f = fresh ? styQ('#asp-sf-name') : styQ('[data-sa="back"]');
    if (f) { f.focus({ preventScroll: true }); if (fresh) f.select(); }
  }
  function styClose() {
    var id = STY.id; styPickOff();
    styFlush().then(function () {
      STY.view = 'list'; STY.id = null;
      styEase(function () {
        styRenderList();
        styQ('[data-v="edit"]').hidden = true; styQ('[data-v="list"]').hidden = false; dsc.scrollTop = 0;
      }, styQ('[data-v="list"]'));
      var r = styQ('.asp-strw[data-sid="' + id + '"]'); if (r) r.focus({ preventScroll: true });
    });
  }
  function stySend(patch) {
    return api('POST', '/api/styles', Object.assign({ action: 'set', id: STY.id }, patch)).then(function (j) {
      styApply(j);
      var s = styById(STY.id);
      if (STY.view === 'edit' && s) { styPaintBits(s); }
      styMsg('Saved', false);
    }, function (e) { styMsg(e.message, true); });
  }
  function styCheck(key, value) {
    var n = key === 'name' || key === 'medium' ? value.trim().length : styList(value).length;
    if (key === 'name' && !n) return 'A name is needed';
    if (key === 'name' || key === 'medium') return n > STY_LIMIT[key] ? 'Up to ' + STY_LIMIT[key] + ' characters (now ' + n + ')' : '';
    return n > STY_LIMIT[key] ? 'Up to ' + STY_LIMIT[key] + ' words (now ' + n + ')' : '';
  }
  function styPatchOf(key, value) {
    var o = {};
    o[key] = key === 'words' || key === 'avoid' ? styList(value) : value.trim();
    return o;
  }
  function styTextInput(inp) {
    var key = inp.dataset.f, er = styQ('#asp-sfe-' + key), bad = styCheck(key, inp.value);
    clearTimeout(STY.timers[key]); delete STY.timers[key];
    inp.setAttribute('aria-invalid', String(!!bad)); er.hidden = !bad; er.textContent = bad;
    if (bad) return;
    STY.timers[key] = setTimeout(function () { delete STY.timers[key]; stySend(styPatchOf(key, inp.value)); }, 400);
  }
  function styFlush() {
    var ks = Object.keys(STY.timers), jobs = [];
    ks.forEach(function (k) { clearTimeout(STY.timers[k]); delete STY.timers[k]; var i = styQ('#asp-sf-' + k); if (i && !styCheck(k, i.value)) jobs.push(stySend(styPatchOf(k, i.value))); });
    return Promise.all(jobs);
  }
  function styPill(b) {
    var s = styById(STY.id); if (!s) return;
    if (b.dataset.sort) { stySend({ sort: b.dataset.sort === 'relevance' ? '' : b.dataset.sort }); return; }
    var n = b.dataset.crit, spec = styCritSpecs(s).filter(function (c) { return c.name === n; })[0], ex = JSON.parse(JSON.stringify(s.filters || {})), now = s.resolved.filters[n];
    if (!spec) return;
    if (spec.type === 'bool') {
      var implied = !!(s.implied && s.implied[n]);   // on by the kind or medium alone (the helper says which): turning it off is saved as false
      if (now) { if (implied) ex[n] = false; else delete ex[n]; } else if (implied) delete ex[n]; else ex[n] = true;
    }
    else if (spec.type === 'one') { if (b.dataset.val === '' || now === b.dataset.val) delete ex[n]; else ex[n] = b.dataset.val; }
    else { var l = [].concat(now || []), i = l.indexOf(b.dataset.val); if (i < 0) l.push(b.dataset.val); else l.splice(i, 1); if (l.length) ex[n] = l; else delete ex[n]; }
    stySend({ filters: ex });
  }
  function styRemove(btn) {
    if (btn.dataset.arm !== '1') {
      var n = +btn.dataset.n || 0;
      btn.dataset.arm = '1'; btn.textContent = n ? 'Remove? ' + n + ' to default' : 'Remove it?';
      if (n) btn.dataset.tip = 'Click again to remove this style. Its ' + n + ' linked ' + (n === 1 ? 'image goes' : 'images go') + ' back to the default style.';
      clearTimeout(STY.armT); STY.armT = setTimeout(function () { btn.dataset.arm = '0'; btn.textContent = 'Remove'; }, 3000);
      return;
    }
    clearTimeout(STY.armT);
    api('POST', '/api/styles', { action: 'remove', id: STY.id, unlink: true }).then(function (j) {
      styApply(j); STY.view = 'list'; STY.id = null; styPickOff();
      styEase(function () { styRenderList(); styQ('[data-v="edit"]').hidden = true; styQ('[data-v="list"]').hidden = false; dsc.scrollTop = 0; }, styQ('[data-v="list"]'));
    }, function (e) { btn.dataset.arm = '0'; btn.textContent = 'Remove'; styMsg(e.message, true); });
  }
  /* images: choose which page images use this style. Labels on the page show each image's style while the tab is open. */
  function styPaintImages(s) {
    var cb = styQ('[data-sa="pick"]'), n = styQ('.asp-sn'), h2 = styQ('.asp-sh'); if (!cb) return;
    cb.textContent = STY.pick ? 'Done' : 'Choose images';
    cb.dataset.tip = STY.pick ? 'Leave choosing' : 'Pick which images use this style';
    n.textContent = styPlural(s.uses.total);
    n.dataset.tip = s.uses.linked + ' linked to it, ' + s.uses.following + ' following the default';
    h2.hidden = !STY.pick;
  }
  function styLabelText(id) {
    var s = slots[id], k = slotType(id);
    if (s.style === 'none') return 'No style';
    if (s.style && styleOf(s.style) && styleOf(s.style).kind === k) return styleOf(s.style).name;
    var d = SEARCH.styles && SEARCH.styles.defaults[k], dn = d && styleOf(d);
    return dn ? dn.name + ' (Default)' : 'No style';
  }
  function styPickable(id) {
    var s = STY.pick && styById(STY.id), sl = slots[id];
    if (!s || !sl) return 'no';
    if (sl.state !== 'draft') return 'Locked: unlock it to change its style';
    if (slotType(id) !== s.kind) return 'A ' + slotType(id) + ' image: this style is for ' + styKindName(s.kind).toLowerCase() + ' images';
    return '';
  }
  function styLabels() {
    var on = !!root && dOpen && curTab === 3;
    Object.keys(E).forEach(function (id) {
      var e = E[id], lab = e.stl; if (!lab || !slots[id]) return;
      var why = STY.pick ? styPickable(id) : '', cur = STY.pick && slots[id].style === STY.id;
      lab.textContent = styLabelText(id);
      e.pvh.classList.toggle('asp-sty', on);
      e.pvh.classList.toggle('asp-pkon', on && !!cur);
      e.mbox.classList.toggle('asp-dim', on && !!why);
      e.el.classList.toggle('asp-pk', on && !!STY.pick && !why);
      e.el.classList.toggle('asp-pkoff', on && !!STY.pick && !!why);
      if (on && STY.pick && why) { if (e.el.dataset.aspT == null) e.el.dataset.aspT = e.el.getAttribute('title') || ''; e.el.title = why; }
      else if (e.el.dataset.aspT != null) { if (e.el.dataset.aspT) e.el.title = e.el.dataset.aspT; else e.el.removeAttribute('title'); delete e.el.dataset.aspT; }
    });
  }
  function styPickOff() {
    if (!STY.pick) return;
    STY.pick = false;
    var s = styById(STY.id); if (s && STY.data && styQ('[data-sa="pick"]')) styPaintImages(s);
    styLabels();
  }
  function styPickClick(ev) {
    if (!STY.pick || !dOpen || curTab !== 3) return;
    var el = ev.target.closest && ev.target.closest('.asp-slot'); if (!el) return;
    var id = Object.keys(E).filter(function (x) { return E[x].el === el; })[0]; if (!id) return;
    ev.preventDefault(); ev.stopPropagation(); ev.stopImmediatePropagation();
    if (styPickable(id)) return;
    var sid = STY.id, adding = slots[id].style !== sid;
    api('POST', '/api/styles', { action: 'assign', id: adding ? sid : null, slots: [id] }).then(function (j) {
      if ((j.skipped || []).indexOf(id) >= 0) { styMsg('Locked: not changed', true); return; }
      if (adding) slots[id].style = sid; else delete slots[id].style;
      styApply(j);
      var s = styById(sid); if (s && STY.view === 'edit' && STY.id === sid) styPaintBits(s);
      styLabels(); paintPicker();
      if (tool === 'search' && searchEl('.asp-sel') && active === id) softReflow(function () { paintStyle(id); });
    }, function (e) { styMsg(e.message, true); });
  }
  function buildStyles() {
    var p = styP();
    p.appendChild(h('<div class="asp-sty">' +
      '<div data-v="list"><p class="asp-sintro">A style adds its words and filters to every search for its images.</p>' +
      '<div class="asp-snewrow"><button type="button" class="asp-lbb asp-lsec" data-sa="new" aria-expanded="false" aria-controls="asp-snewp"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5.5v13M5.5 12h13"/></svg>New style</button></div>' +
      '<div class="asp-snewp" id="asp-snewp" hidden><div class="asp-sxr"><span class="asp-fl">Kind</span><div class="asp-pills" role="group" aria-label="Kind" data-g="kind"></div></div>' +
      '<div class="asp-sxr asp-snp2" hidden><span class="asp-fl">Start from</span><div class="asp-pills" role="group" aria-label="Start from" data-g="preset"></div></div></div>' +
      '<ul class="asp-stl" aria-label="Styles"></ul></div>' +
      '<div data-v="edit" hidden></div></div>'));
    p.addEventListener('click', function (ev) {
      var a = ev.target.closest('[data-sa]'), r = ev.target.closest('.asp-strw'), pl = ev.target.closest('.asp-pill');
      if (r) { styOpen(r.dataset.sid, false); return; }
      if (pl && pl.dataset.sk) { styPickKind(pl.dataset.sk); return; }
      if (pl && pl.dataset.sp != null) { styCreate(pl.dataset.sp); return; }
      if (pl && (pl.dataset.crit || pl.dataset.sort)) { styPill(pl); return; }
      if (!a) return;
      var act = a.dataset.sa;
      if (act === 'new') styToggleNew();
      else if (act === 'back') styClose();
      else if (act === 'def') { if (a.getAttribute('aria-disabled') !== 'true') api('POST', '/api/styles', { action: 'default', id: STY.id }).then(function (j) { styApply(j); var s = styById(STY.id); if (s) styPaintBits(s); styMsg('Saved', false); }, function (e) { styMsg(e.message, true); }); }
      else if (act === 'rm') styRemove(a);
      else if (act === 'pick') { var sy = styById(STY.id); STY.pick = !STY.pick; styEase(function () { styPaintImages(sy); }, null); styLabels(); }
    });
    p.addEventListener('input', function (ev) { if (ev.target.dataset && ev.target.dataset.f) styTextInput(ev.target); });
    on(window, 'click', styPickClick, true);
    loadStyles().then(function (j) { q('[data-n="sty"]').textContent = String(j.styles.length); if (!STY.data) { STY.data = j; styRenderList(); } styLabels(); paintPicker(); }, function () {});
  }
  function initSearch() {
    var id = active, s = slots[id], st = ss(id), p = q('[data-pane="search"]', expIn);
    if (st.brief == null) st.brief = String((s.searches && s.searches[0] && s.searches[0].brief) || '');
    var inp = q('.asp-sin', p), seg = q('.asp-seg', p);
    inp.value = st.brief;
    paintStyle(id); paintStatus(); syncSearch();
    if (st.view && st.key) paintWords(id); else paintWords(id);
    inp.addEventListener('input', function () { st.brief = inp.value; syncSearch(); runCompose(id, false); });
    inp.addEventListener('keydown', function (ev) {
      if (ev.key !== 'Enter' || ev.isComposing) return;
      ev.preventDefault();
      var go = q('#asp-sgo', p);
      if (go.getAttribute('aria-disabled') !== 'true' && !go.hidden) liveAct('send');
    });
    q('.asp-hl', p).addEventListener('click', function (ev) { var b = ev.target.closest('.asp-he'); if (b && !b.disabled) useHist(id, +b.dataset.i); });
    q('.asp-crit', p).addEventListener('click', function (ev) { var b = ev.target.closest('.asp-pill'); if (b && !b.disabled && slots[id].state === 'draft') pressPill(id, b); });
    q('.asp-sel', p).addEventListener('change', function (ev) { pickStyle(ev.target.value); });
    seg.addEventListener('click', function (ev) { var b = ev.target.closest('[data-kind]'); if (b && !b.disabled) pickKind(b.dataset.kind); });
    seg.addEventListener('keydown', function (ev) {
      var d = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[ev.key];
      if (!d) return;
      ev.preventDefault();
      var ks = KINDS3.map(function (k) { return k[0]; }), i = ks.indexOf(slotType(id)), n = ks[(i + d + ks.length) % ks.length];
      if (slots[id].state !== 'draft') return;
      pickKind(n);
      var b = q('[data-kind="' + n + '"]', seg); if (b) b.focus({ preventScroll: true });
    });
    loadStyles().then(function () {
      if (active !== id || tool !== 'search' || !q('[data-pane="search"]', expIn)) return;
      softReflow(function () { paintStyle(id); });
      runCompose(id, true);
    }, function () {});
    runCompose(id, true);
  }

  /* sending, cancelling, and the plain-text fallback when no Claude session is listening */
  function requestText(b) {
    if (b.action === 'like') return 'More like the kept images for slot ' + b.slot + ' (' + b.type + ')' + (b.brief ? ': ' + b.brief : '');
    if (b.action === 'more') return 'More candidates for slot ' + b.slot + ' (' + b.type + ')' + (b.brief ? ': ' + b.brief : '');
    var t = b.target;
    return 'Asset slots request: find options for an image\nPage: ' + t.page + '\nElement: ' + t.selector + ' (' + t.kind + ', ' + t.width + 'x' + t.height + ')\nImage: ' + t.src +
      '\nType: ' + b.type + '\nBrief: ' + (b.brief || '(none: decide from the page text)') + '\nText nearby: ' + t.nearby +
      '\n\nSearch Envato for options, create the slot with slots.py add (--selector and --page from above), fill it and mark the element.';
  }
  function liveAct(a) {
    var find = !!fctx, c = find ? fctx.c : (active && ms(active));
    if (!c) return;
    if (a === 'close') { closeFind(true); return; }
    if (a === 'dismiss') { c.fr = 'field'; refreshView(c); return; }
    if (a === 'cancel') {
      var id = c.reqId;
      api('POST', '/api/requests/' + id + '/cancel', {}).then(function () {
        c.fr = 'field'; c.reqId = ''; refreshView(c);
        reqs.forEach(function (r) { if (r.id === id) r.state = 'cancelled'; }); renderLog();
      }, function (err) { status('Not cancelled: ' + err.message, true); setTimeout(function () { status(''); }, 4000); });
      return;
    }
    var sp = !find && tool === 'search' && q('[data-pane="search"]', expIn), body;
    if (sp && slots[active].state !== 'draft') return;      // locked: neither Search again nor Find more like goes out, whatever the button says
    if (a === 'like' && (!sp || !tally(slots[active]).kept)) return;
    if (sp) {
      body = searchBody(a === 'like' ? 'like' : 'more');
      if (!body) return;
      c.draft = body.brief;
    } else {
      var inp = q('.asp-in', expIn);
      if (!inp) return;
      c.draft = inp.value.trim().slice(0, 300);
    }
    var self = fctx, sid = active;
    if (!sp) body = find ? { action: 'find', type: c.type, brief: c.draft, target: targetOf(self.el) } : { action: 'more', type: slotType(sid), brief: c.draft, slot: sid };
    refreshListener().then(function (on) {
      if (!on) {
        copyText(requestText(body));
        c.fr = 'copied';
        localLog.push({ created: new Date().toISOString(), slot: sid || ('new: ' + body.target.selector), s: 'off', label: 'Copied', brief: c.draft });
        clearTimeout(copiedTimer);
        copiedTimer = setTimeout(function () { if (c.fr === 'copied') { c.fr = 'field'; refreshView(c); } }, 5000);
        renderLog(); refreshView(c);
        return;
      }
      return api('POST', '/api/requests', body).then(function (j) {
        var r = j.request;
        c.reqId = r.id; c.fr = 'status'; c.phase = 'sent';
        if (find && r.suggest && fctx === self) q('.asp-fid', frow).textContent = r.suggest;
        ctxByReq[r.id] = { c: c, state: 'pending', find: find };
        reqs.push(r); renderLog(); refreshView(c); schedule(900);
      }, function (err) { status('Not sent: ' + err.message, true); setTimeout(function () { status(''); }, 5000); });
    });
  }

  /* progress: poll the helper's request list and the slot file while a request is open */
  var openWork = function () {
    return Object.keys(awaiting).length > 0 || reqs.some(function (r) { return ctxByReq[r.id] && (r.state === 'pending' || r.state === 'claimed'); });
  };
  function schedule(ms2) { if (!pollT) pollT = setTimeout(tick, ms2 == null ? 1500 : ms2); }
  function tick() {
    pollT = 0;
    Promise.all([api('GET', '/api/requests'), fetch(BASE + '/slots.json').then(function (r) { return r.json(); })]).then(function (res) {
      reqs = res[0].requests || [];
      applySlots(res[1]);
      scan();
      reqs.forEach(onReq);
      checkAwaiting();
      renderLog();
    }).catch(function () { /* the next tick tries again */ }).then(function () { if (openWork()) schedule(); });
  }
  function applySlots(data) {
    var inc = data.slots || {};
    var sig = function (x) { return x.candidates.map(function (c) { return c.id + (c.kept ? '*' : ''); }).join(',') + '|' + (x.removed || []).join(',') + '|' + (x.searches || []).map(function (e) { return e.when + e.query; }).join(','); };
    Object.keys(inc).forEach(function (id) {
      var cur = slots[id], n = inc[id];
      if (!cur) { slots[id] = n; renderList(); return; }
      if (cur.state === 'licensed' || busy[id] || sig(n) === sig(cur)) return;
      var grown = n.candidates.length - cur.candidates.length, was = curC(cur) && curC(cur).id;
      cur.candidates = n.candidates; cur.removed = n.removed || []; cur.searches = n.searches || [];
      var at = cur.candidates.map(function (c) { return c.id; }).indexOf(was);
      cur.index = at > -1 ? at : Math.min(n.index || 0, cur.candidates.length - 1);
      if (grown > 0) ms(id).fresh += grown;
      if (E[id]) draw(id);
      if (active === id) {
        renderStrip();
        if (tool === 'search' && q('[data-pane="search"]', expIn)) softReflow(function () { paintHist(id); });
        if (tool === 'images') { ms(id).fresh = 0; curateChange(function () { syncGrid(); refreshCurate(); }); }
      }
      renderList();
    });
  }
  function onReq(r) {
    var ctx = ctxByReq[r.id];
    if (!ctx || ctx.state === r.state) return;
    ctx.state = r.state;
    var c = ctx.c, mine = c.reqId === r.id;
    if (r.state === 'claimed') { c.fr = 'status'; c.phase = 'search'; }
    else if (r.state === 'failed') { c.fr = 'failed'; c.msg = r.message || ''; }
    else if (r.state === 'cancelled') { if (mine) c.fr = 'field'; }
    else if (r.state === 'done') {
      c.fr = 'added'; c.added = r.added || 0; c.lastQ = r.query || '';
      sr.textContent = c.added + ' added';
      if (ctx.find && r.slot) { awaiting[r.slot] = { until: Date.now() + 25000, c: c }; var m = ms(r.slot); m.fr = 'note'; m.lastQ = r.query || ''; }
      else setTimeout(function () { if (c.fr === 'added') { c.fr = 'note'; refreshView(c); } }, 2400);
    }
    if (mine) refreshView(c);
  }
  /* a new slot from Find options: once the page marks the image and it attaches, open its strip on the first candidate */
  function checkAwaiting() {
    Object.keys(awaiting).forEach(function (id) {
      var w = awaiting[id];
      if (E[id]) {
        delete awaiting[id];
        if (fctx) closeFind(false, true);
        if (!active) { open(id, false); setTimeout(place, 60); }
      } else if (Date.now() > w.until) {
        delete awaiting[id];
        w.c.fr = 'failed'; w.c.msg = 'Filled; page not marked yet';
        refreshView(w.c);
      }
    });
  }


  /* ---------- wiring slot elements ---------- */
  function attach(el) {
    var id = el.getAttribute('data-envato-slot'), s = slots[id];
    if (seen.has(el) || !id) return;
    if (!s || (s.state !== 'licensed' && !s.candidates.length)) return;   // not filled yet: a later scan tries again
    seen.add(el);
    if (s.state === 'licensed' || E[id]) return;   // licensed slots are drawn by the site itself
    var kind = el.getAttribute('data-envato-slot-kind') === 'background' ? 'background' : (el.tagName === 'IMG' ? 'img' : 'background');
    var e = { id: id, el: el, kind: kind, t: fromSlot(s) };
    var mbox = document.createElement('div'); mbox.className = 'asp-mbox';
    var img = document.createElement('img'); img.referrerPolicy = 'no-referrer'; img.alt = ''; img.draggable = false;
    mbox.appendChild(img);
    ['asp-warm', 'asp-tint', 'asp-scrim', 'asp-vig'].forEach(function (c) { var l = document.createElement('div'); l.className = 'asp-l ' + c; mbox.appendChild(l); });
    var hud = document.createElement('div'); hud.className = 'asp-hud'; hud.setAttribute('aria-hidden', 'true');
    var puck = document.createElement('span'); puck.className = 'asp-puck';
    var orig = document.createElement('span'); orig.className = 'asp-orig'; orig.textContent = 'Original';
    hud.appendChild(puck); hud.appendChild(orig);
    var pvh = document.createElement('div'); pvh.className = 'asp-pvh';
    var pv = document.createElement('span'); pv.className = 'asp-pv'; pv.textContent = 'Preview'; pv.setAttribute('role', 'img');
    pv.setAttribute('aria-label', 'Preview: ' + PV_TEXT); pv.dataset.tip = PV_TEXT;
    pvh.appendChild(pv);
    var stl = document.createElement('span'); stl.className = 'asp-pgst'; stl.setAttribute('aria-hidden', 'true'); pvh.appendChild(stl); e.stl = stl;
    pv.addEventListener('click', function () { if (lastPtr === 'mouse' && active !== id) open(id, false); });
    e.pvh = pvh;
    e.mbox = mbox; e.hud = hud; e.img = img; e.puck = puck;
    e.warm = mbox.querySelector('.asp-warm'); e.tint = mbox.querySelector('.asp-tint'); e.scrim = mbox.querySelector('.asp-scrim'); e.vig = mbox.querySelector('.asp-vig');
    // what the page had before the overlay touched it, so teardown can put it back (issue 138)
    e.was = { opacity: el.style.opacity, position: el.style.position, bg: el.style.backgroundImage, style: el.hasAttribute('style'),
      tabindex: el.hasAttribute('tabindex'), role: el.hasAttribute('role'), label: el.hasAttribute('aria-label') };
    el.classList.add('asp-slot');
    if (kind === 'img') {
      el.style.opacity = '0';     // the page's own image stays as the click target and keeps the layout
      el.parentNode.insertBefore(mbox, el); el.parentNode.insertBefore(hud, el.nextSibling); el.parentNode.insertBefore(pvh, hud.nextSibling);
      if (window.ResizeObserver) { var ro = new ResizeObserver(function () { syncBox(e); }); OBS.push(ro); ro.observe(el); }
      syncBox(e);
    } else {
      if (getComputedStyle(el).position === 'static') el.style.position = 'relative';
      el.classList.add('asp-bgk');
      el.style.backgroundImage = 'none';
      el.insertBefore(mbox, el.firstChild); el.appendChild(hud); el.appendChild(pvh);
    }
    E[id] = e;
    makeDuo(id);
    if (!el.hasAttribute('tabindex')) el.setAttribute('tabindex', '0');
    if (!el.hasAttribute('role')) el.setAttribute('role', 'button');
    if (!el.hasAttribute('aria-label')) el.setAttribute('aria-label', 'Image slot ' + id + '. Press Enter to edit.');
    on(el, 'click', function (ev) {
      if (ev.target.closest('a,button,input,select,textarea')) return;
      if (ev.target.closest('.asp-pv') && lastPtr !== 'mouse') return;
      if (active !== id) open(id, false);
    });
    on(el, 'keydown', function (ev) {
      if (ev.target === el && (ev.key === 'Enter' || ev.key === ' ')) { ev.preventDefault(); if (active !== id) open(id, true); else row.querySelector('button').focus(); }
    });
    var dragging = false;
    function setF(ev) {
      if (slots[id].state !== 'draft') return;
      var r = el.getBoundingClientRect();
      e.t.focus = { x: Math.round(Math.min(100, Math.max(0, (ev.clientX - r.left) / r.width * 100))), y: Math.round(Math.min(100, Math.max(0, (ev.clientY - r.top) / r.height * 100))) };
      draw(id); saveLook(id);
    }
    on(el, 'pointerdown', function (ev) {
      if (active !== id || tool !== 'position' || compare || ev.target.closest('a,button,input')) return;
      ev.preventDefault(); dragging = true; puck.classList.add('asp-drag');
      try { el.setPointerCapture(ev.pointerId); } catch (x) { /* synthetic pointer */ }
      setF(ev);
    });
    on(el, 'pointermove', function (ev) { if (dragging) setF(ev); });
    ['pointerup', 'pointercancel'].forEach(function (n) { on(el, n, function () { dragging = false; puck.classList.remove('asp-drag'); }); });
    draw(id);
  }
  var SLOT_CLS = ['asp-slot', 'asp-bgk', 'asp-sel', 'asp-compare', 'asp-locked', 'asp-pos', 'asp-pk', 'asp-pkoff'];
  /* undo attach: take out the frame, HUD and preview nodes, and put the element's classes, styles and attributes back */
  function detach(e) {
    var el = e.el, w = e.was;
    e.mbox.remove(); e.hud.remove(); e.pvh.remove();
    SLOT_CLS.forEach(function (c) { el.classList.remove(c); });
    if (!el.getAttribute('class')) el.removeAttribute('class');
    if (el.dataset.aspT != null) { if (el.dataset.aspT) el.title = el.dataset.aspT; else el.removeAttribute('title'); delete el.dataset.aspT; }
    el.style.opacity = w.opacity; el.style.position = w.position; el.style.backgroundImage = w.bg;
    if (!w.style && !el.getAttribute('style')) el.removeAttribute('style');
    if (!w.tabindex) el.removeAttribute('tabindex');
    if (!w.role) el.removeAttribute('role');
    if (!w.label) el.removeAttribute('aria-label');
    seen.delete(el);
  }
  function scan() {
    Object.keys(E).forEach(function (id) {   // a slot whose element left the page (client navigation)
      var e = E[id];
      if (!e.el.isConnected) { if (active === id) close(false, true); detach(e); delete E[id]; }
    });
    var fresh = 0;
    document.querySelectorAll('[data-envato-slot]').forEach(function (el) { if (!seen.has(el)) { attach(el); fresh++; } });
    Object.keys(E).forEach(function (id) { syncBox(E[id]); });
    if (fresh) { renderList(); styLabels(); }
    markFocusable();
    if (pushed && Date.now() - fxAt > 1000) markFixed();
  }

  function start(data) {
    slots = data.slots || {};
    if (Array.isArray(data.palette)) {
      var pal = data.palette.filter(function (x) { return typeof x === 'string' && HEXRE.test(x); }).slice(0, 12);
      if (pal.length) SW = pal.map(function (x) { return [x.toUpperCase(), x.toUpperCase()]; });
    }
    var st = styleEl = document.createElement('style');
    st.textContent = css;
    document.head.appendChild(st);
    root = h(ROOT_HTML);
    document.body.appendChild(root);
    strip = q('.asp-strip'); row = q('.asp-row'); env = q('.asp-env'); exp = q('.asp-exp'); expIn = q('.asp-exp-in');
    tip = q('.asp-tip'); defs = q('.asp-defs defs'); corner = q('.asp-corner');
    frow = q('.asp-frow'); chip = q('.asp-fchip'); fbox = q('.asp-fbox');
    rail = q('.asp-rail'); drw = q('.asp-drw'); dsc = q('.asp-dsc'); pbox = q('.asp-panes'); tind = q('.asp-tind'); tabsEl = q('.asp-tabs');
    tabs = Array.prototype.slice.call(root.querySelectorAll('[role="tab"]')); dpanes = Array.prototype.slice.call(root.querySelectorAll('.asp-dpane')); slotUl = q('.asp-slist'); alertUl = q('.asp-alist');
    sr = q('.asp-sr');
    q('.asp-pks').addEventListener('change', function (ev) { pickStyle(ev.target.value); });
    wire();
    buildLicense();
    buildStyles();
    scan();
    renderList();
    root.classList.toggle('asp-devgap', !!document.querySelector('nextjs-portal'));
    syncConn();
    refreshListener();
    api('GET', '/api/requests').then(function (j) { reqs = j.requests || []; renderLog(); }, function () { /* the log stays empty */ });
    listenT = setInterval(function () { if (!document.hidden) refreshListener(); }, 8000);
    var t = null;
    obs = new MutationObserver(function () { clearTimeout(t); t = setTimeout(scan, 300); });
    OBS.push(obs);
    obs.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ['data-envato-slot'] });
  }
  function boot() {
    fetch(BASE + '/slots.json').then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
      .then(start).catch(function (err) { console.warn('asset-slots: helper not reachable at ' + BASE + ' (' + err.message + ')'); });
  }
  // Wait until the page has loaded and gone idle before touching it: a framework such as React or
  // Next hydrates the server's HTML after the scripts run, and changing a slot's styles before that
  // makes it report a hydration mismatch.
  function later() {
    if (window.requestIdleCallback) window.requestIdleCallback(boot, { timeout: 1500 });
    else setTimeout(boot, 300);
  }
  if (document.readyState === 'complete') later(); else on(window, 'load', later);
})();
