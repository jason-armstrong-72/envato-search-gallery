/* Asset slots overlay: development only, no dependencies.
 *
 * Shows watermarked Envato previews in place of a page's own images, cycles candidates, sets the
 * crop, locks and accepts. Loaded from the local helper (slots.py serve) by a script tag that exists
 * only in development. It never runs off localhost, never copies a preview (the browser loads each
 * one straight from Envato's host), and writes only through the helper.
 */
(function () {
  'use strict';
  var host = location.hostname;
  if (host !== 'localhost' && host !== '127.0.0.1') return;
  var me = document.currentScript;
  if (!me || !me.src) return;
  var BASE = new URL(me.src).origin;
  var P = 'aslots-';
  var slots = {};
  var els = [];            // {el, id, kind}
  var seen = new WeakSet();
  var active = null;       // the entry the toolbar is on
  var pinned = false;      // toolbar kept open by a click
  var focusMode = false;
  var hideTimer = null, saveTimer = null, pending = {};
  var dims = {};           // natural size per image url, for background zoom

  var css = '.' + P + 'root,.' + P + 'root *{box-sizing:border-box;font:13px/1.35 system-ui,-apple-system,Segoe UI,sans-serif;letter-spacing:0}' +
    '.' + P + 'bar{position:fixed;z-index:2147483646;display:none;max-width:min(440px,calc(100vw - 16px));padding:8px;border-radius:8px;background:rgba(17,20,24,.88);color:#fff;box-shadow:0 2px 12px rgba(0,0,0,.4)}' +
    '.' + P + 'bar.' + P + 'on{display:block}' +
    '.' + P + 'row{display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin-top:6px}.' + P + 'row:first-child{margin-top:0}' +
    '.' + P + 'bar button,.' + P + 'panel button{min-width:32px;min-height:32px;padding:4px 10px;border:1px solid rgba(255,255,255,.55);border-radius:6px;background:#1f2933;color:#fff;cursor:pointer}' +
    '.' + P + 'bar button:hover,.' + P + 'panel button:hover{background:#364252}' +
    '.' + P + 'bar button:focus-visible,.' + P + 'panel button:focus-visible,.' + P + 'bar input:focus-visible{outline:2px solid #ffd54a;outline-offset:2px}' +
    '.' + P + 'bar button[aria-pressed=true]{background:#ffd54a;color:#111;border-color:#ffd54a}' +
    '.' + P + 'bar button:disabled{opacity:.4;cursor:default}' +
    '.' + P + 'bar input[type=range]{width:120px;min-height:32px}' +
    '.' + P + 'label{font-weight:600}.' + P + 'meta{opacity:.9;overflow-wrap:anywhere}.' + P + 'note{margin-left:auto;opacity:.9}' +
    '.' + P + 'panel{position:fixed;left:8px;bottom:64px;z-index:2147483645;max-width:260px;padding:6px 8px;border-radius:8px;background:rgba(17,20,24,.88);color:#fff}' +
    '.' + P + 'panel ul{margin:6px 0 0;padding:0;list-style:none}.' + P + 'panel li{display:flex;gap:6px;align-items:center;justify-content:space-between;margin-top:4px}' +
    '.' + P + 'dot{position:fixed;z-index:2147483645;width:18px;height:18px;margin:-9px 0 0 -9px;border:2px solid #ffd54a;border-radius:50%;background:rgba(0,0,0,.35);pointer-events:none}' +
    '.' + P + 'ring{outline:2px dashed #ffd54a !important;outline-offset:-2px}';
  var style = document.createElement('style');
  style.textContent = css;
  document.head.appendChild(style);

  var root = document.createElement('div');
  root.className = P + 'root';
  var bar = document.createElement('div');
  bar.className = P + 'bar';
  bar.setAttribute('role', 'toolbar');
  bar.setAttribute('aria-label', 'Asset slot');
  var panel = document.createElement('div');
  panel.className = P + 'panel';
  var dot = document.createElement('div');
  dot.className = P + 'dot';
  dot.style.display = 'none';
  root.appendChild(bar); root.appendChild(panel); root.appendChild(dot);

  function mk(tag, cls, text, parent) {
    var n = document.createElement(tag);
    if (cls) n.className = P + cls;
    if (text != null) n.textContent = text;
    if (parent) parent.appendChild(n);
    return n;
  }
  var r1 = mk('div', 'row', null, bar), r2 = mk('div', 'row', null, bar), r3 = mk('div', 'row', null, bar), r4 = mk('div', 'row', null, bar);
  var label = mk('span', 'label', '', r1);
  var note = mk('span', 'note', '', r1);
  var prev = mk('button', '', 'Previous', r2); prev.type = 'button';
  var count = mk('span', '', '', r2);
  var next = mk('button', '', 'Next', r2); next.type = 'button';
  var meta = mk('div', 'meta', '', r3);
  var focusBtn = mk('button', '', 'Set focus', r4); focusBtn.type = 'button'; focusBtn.setAttribute('aria-pressed', 'false');
  var zoomLabel = mk('label', '', 'Zoom ', r4);
  var zoom = document.createElement('input');
  zoom.type = 'range'; zoom.min = '1'; zoom.max = '3'; zoom.step = '0.05'; zoom.setAttribute('aria-label', 'Zoom');
  zoomLabel.appendChild(zoom);
  var lockBtn = mk('button', '', 'Lock', r4); lockBtn.type = 'button';
  var acceptBtn = mk('button', '', 'Accept', r4); acceptBtn.type = 'button';

  function slotOf(entry) { return slots[entry.id]; }
  function cand(s) { return s && s.candidates[s.index]; }
  function editable(s) { return s && s.state !== 'licensed'; }

  // ---- drawing a slot ---------------------------------------------------------------------
  function bgSize(entry, s) {
    var c = cand(s), d = dims[c.img];
    if (!d) return 'cover';
    var w = entry.el.clientWidth, h = entry.el.clientHeight;
    var k = Math.max(w / d[0], h / d[1]) * s.crop.zoom;
    return Math.ceil(d[0] * k) + 'px ' + Math.ceil(d[1] * k) + 'px';
  }
  function draw(entry) {
    var s = slotOf(entry);
    if (!s || !s.candidates.length) return;
    var el = entry.el;
    if (s.state === 'licensed') {
      if (entry.touched) restore(entry);
      return;
    }
    var c = cand(s), x = s.crop.x + '% ' + s.crop.y + '%';
    entry.touched = true;
    if (entry.kind === 'img') {
      el.referrerPolicy = 'no-referrer';
      el.removeAttribute('srcset'); el.removeAttribute('sizes');
      if (el.getAttribute('src') !== c.img) el.setAttribute('src', c.img);
      el.style.objectFit = 'cover';
      el.style.objectPosition = x;
      el.style.transformOrigin = x;
      el.style.transform = s.crop.zoom === 1 ? '' : 'scale(' + s.crop.zoom + ')';
      if (el.parentElement) el.parentElement.style.overflow = 'hidden';
    } else {
      if (!dims[c.img]) {
        var im = new Image();
        im.referrerPolicy = 'no-referrer';
        im.onload = function () { dims[c.img] = [im.naturalWidth, im.naturalHeight]; draw(entry); };
        im.src = c.img;
      }
      el.style.backgroundImage = 'url("' + c.img + '")';
      el.style.backgroundRepeat = 'no-repeat';
      el.style.backgroundPosition = x;
      el.style.backgroundSize = bgSize(entry, s);
    }
  }
  function restore(entry) {
    var el = entry.el, o = entry.orig;
    if (entry.kind === 'img') {
      ['src', 'srcset', 'sizes'].forEach(function (a) { if (o[a] == null) el.removeAttribute(a); else el.setAttribute(a, o[a]); });
      el.style.cssText = o.style;
      if (el.parentElement) el.parentElement.style.overflow = o.parentOverflow;
    } else {
      el.style.cssText = o.style;
    }
    entry.touched = false;
  }

  // ---- toolbar ----------------------------------------------------------------------------
  function render() {
    if (!active) return;
    var s = slotOf(active), c = cand(s);
    var live = editable(s);
    label.textContent = 'Draft: watermarked Envato preview · ' + s.state;
    count.textContent = (s.index + 1) + ' of ' + s.candidates.length;
    meta.textContent = c ? c.title + (c.author ? ' by ' + c.author : '') : '';
    var open = live && s.state === 'draft';
    prev.disabled = next.disabled = focusBtn.disabled = zoom.disabled = !open || s.candidates.length < 1;
    prev.disabled = next.disabled = !open || s.candidates.length < 2;
    zoom.value = String(s.crop.zoom);
    lockBtn.textContent = s.state === 'draft' ? 'Lock' : 'Unlock';
    lockBtn.disabled = !live;
    acceptBtn.disabled = !live || s.state === 'accepted';
    acceptBtn.textContent = s.state === 'accepted' ? 'Accepted' : 'Accept';
    focusBtn.setAttribute('aria-pressed', focusMode ? 'true' : 'false');
    renderPanel();
  }
  function place() {
    if (!active) return;
    var r = active.el.getBoundingClientRect();
    var bw = bar.offsetWidth, bh = bar.offsetHeight;
    var left = Math.min(Math.max(8, r.left + 8), Math.max(8, innerWidth - bw - 8));
    var top = r.top + 8;
    if (top < 8) top = Math.min(8, Math.max(r.bottom - bh - 8, 8));
    if (top + bh > innerHeight - 8) top = Math.max(8, innerHeight - bh - 8);
    bar.style.left = left + 'px';
    bar.style.top = top + 'px';
  }
  function show(entry, pin) {
    var s = slotOf(entry);
    if (!s || s.state === 'licensed') return;
    clearTimeout(hideTimer);
    if (active && active !== entry) active.el.classList.remove(P + 'ring');
    active = entry;
    if (pin) pinned = true;
    bar.classList.add(P + 'on');
    entry.el.classList.toggle(P + 'ring', pinned);
    render(); place();
  }
  function hide(force) {
    if (!active || (pinned && !force)) return;
    clearTimeout(hideTimer);
    hideTimer = setTimeout(function () {
      if (!active) return;
      if (pinned && !force) return;
      active.el.classList.remove(P + 'ring');
      bar.classList.remove(P + 'on');
      setFocusMode(false);
      pinned = false; active = null;
    }, force ? 0 : 250);
  }
  function setFocusMode(on) {
    focusMode = on;
    if (active) active.el.style.touchAction = on ? 'none' : '';
    if (!on) dot.style.display = 'none';
    focusBtn.setAttribute('aria-pressed', on ? 'true' : 'false');
  }

  // ---- saving -----------------------------------------------------------------------------
  function queue(id, patch) {
    pending[id] = Object.assign(pending[id] || {}, patch);
    note.textContent = 'Saving...';
    clearTimeout(saveTimer);
    saveTimer = setTimeout(flush, 300);
  }
  function flush() {
    var batch = pending; pending = {};
    Object.keys(batch).forEach(function (id) {
      fetch(BASE + '/api/slots/' + encodeURIComponent(id), {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(batch[id])
      }).then(function (r) { return r.json().then(function (j) { return [r.ok, j]; }); }).then(function (res) {
        if (!res[0] || !res[1].ok) throw new Error(res[1] && res[1].error || 'not saved');
        note.textContent = 'Saved';
      }).catch(function (e) { note.textContent = 'Not saved: ' + e.message; });
    });
  }
  function change(entry, patch) {
    var s = slotOf(entry), body = {};
    if ('index' in patch) { s.index = patch.index; body.index = patch.index; }
    if ('crop' in patch) { s.crop = patch.crop; body.crop = patch.crop; }
    if ('state' in patch) { s.state = patch.state; body.state = patch.state; }
    draw(entry); render(); place();
    queue(entry.id, body);
  }
  function cycle(step) {
    if (!active) return;
    var s = slotOf(active);
    if (s.state !== 'draft' || s.candidates.length < 2) return;
    var n = s.candidates.length;
    change(active, { index: (s.index + step + n) % n });
  }

  prev.addEventListener('click', function () { cycle(-1); });
  next.addEventListener('click', function () { cycle(1); });
  focusBtn.addEventListener('click', function () { setFocusMode(!focusMode); });
  zoom.addEventListener('input', function () {
    var s = slotOf(active);
    change(active, { crop: { x: s.crop.x, y: s.crop.y, zoom: Math.min(3, Math.max(1, parseFloat(zoom.value))) } });
  });
  lockBtn.addEventListener('click', function () {
    change(active, { state: slotOf(active).state === 'draft' ? 'locked' : 'draft' });
  });
  acceptBtn.addEventListener('click', function () {
    var c = cand(slotOf(active));
    if (c) window.open(c.link, '_blank', 'noopener');
    change(active, { state: 'accepted' });
  });
  bar.addEventListener('mouseenter', function () { clearTimeout(hideTimer); });
  bar.addEventListener('mouseleave', function () { hide(false); });
  function keys(e) {
    if (e.key === 'Escape') { setFocusMode(false); hide(true); return; }
    if (e.target && e.target.type === 'range') return;
    if (e.key === 'ArrowLeft') { e.preventDefault(); cycle(-1); }
    else if (e.key === 'ArrowRight') { e.preventDefault(); cycle(1); }
  }
  bar.addEventListener('keydown', keys);

  // ---- wiring slot elements ---------------------------------------------------------------
  function attach(el) {
    var id = el.getAttribute('data-envato-slot');
    if (seen.has(el) || !id) return;
    seen.add(el);
    var kind = el.getAttribute('data-envato-slot-kind') === 'background' ? 'background' : (el.tagName === 'IMG' ? 'img' : 'background');
    var entry = { el: el, id: id, kind: kind, touched: false, orig: {
      src: el.getAttribute('src'), srcset: el.getAttribute('srcset'), sizes: el.getAttribute('sizes'),
      style: el.getAttribute('style') || '', parentOverflow: el.parentElement ? el.parentElement.style.overflow : ''
    } };
    entry.orig.style = el.style.cssText;
    els.push(entry);
    if (!el.hasAttribute('tabindex')) el.setAttribute('tabindex', '0');
    el.addEventListener('mouseenter', function () { if (!pinned) show(entry, false); });
    el.addEventListener('mouseleave', function () { hide(false); });
    el.addEventListener('focus', function () { if (!pinned) show(entry, false); });
    el.addEventListener('blur', function (e) { if (!bar.contains(e.relatedTarget)) hide(false); });
    el.addEventListener('keydown', function (e) { if (active === entry) keys(e); });
    el.addEventListener('click', function (e) {
      if (focusMode && active === entry) return;
      var s = slotOf(entry);
      if (!s || s.state === 'licensed') return;
      if (pinned && active === entry) hide(true); else show(entry, true);
    });
    var down = false;
    function aim(e) {
      var r = el.getBoundingClientRect(), s = slotOf(entry);
      var x = Math.round(Math.min(100, Math.max(0, (e.clientX - r.left) / r.width * 100)));
      var y = Math.round(Math.min(100, Math.max(0, (e.clientY - r.top) / r.height * 100)));
      dot.style.display = 'block'; dot.style.left = e.clientX + 'px'; dot.style.top = e.clientY + 'px';
      change(entry, { crop: { x: x, y: y, zoom: s.crop.zoom } });
    }
    el.addEventListener('pointerdown', function (e) {
      if (!focusMode || active !== entry || slotOf(entry).state !== 'draft') return;
      down = true; e.preventDefault();
      try { el.setPointerCapture(e.pointerId); } catch (x) { /* synthetic pointer */ }
      aim(e);
    });
    el.addEventListener('pointermove', function (e) { if (down) aim(e); });
    function up() { down = false; setTimeout(function () { if (!down) dot.style.display = 'none'; }, 400); }
    el.addEventListener('pointerup', up);
    el.addEventListener('pointercancel', up);
    draw(entry);
  }
  function scan() {
    var fresh = 0;
    document.querySelectorAll('[data-envato-slot]').forEach(function (el) { if (!seen.has(el)) { attach(el); fresh++; } });
    if (fresh) renderPanel();
  }

  var panelOpen = true;
  function renderPanel() {
    panel.textContent = '';
    var head = mk('button', '', (panelOpen ? 'Hide' : 'Show') + ' slots (' + Object.keys(slots).length + ')', panel);
    head.type = 'button';
    head.addEventListener('click', function () { panelOpen = !panelOpen; renderPanel(); });
    if (!panelOpen) return;
    var ul = mk('ul', '', null, panel);
    Object.keys(slots).forEach(function (id) {
      var li = mk('li', '', null, ul);
      mk('span', '', id + ': ' + slots[id].state, li);
      var entry = els.filter(function (e) { return e.id === id && document.contains(e.el); })[0];
      var b = mk('button', '', 'jump', li);
      b.type = 'button';
      b.disabled = !entry;
      b.title = entry ? 'Scroll to this slot' : 'Not on this page';
      b.addEventListener('click', function () {
        entry.el.scrollIntoView({ block: 'center', behavior: 'smooth' });
        setTimeout(function () { show(entry, true); }, 350);
      });
    });
  }

  addEventListener('resize', function () { els.forEach(function (e) { if (e.touched && e.kind === 'background') draw(e); }); place(); });
  addEventListener('scroll', place, { passive: true });
  var mo = null;
  function start(data) {
    slots = data.slots || {};
    document.body.appendChild(root);
    scan();
    var t = null;
    mo = new MutationObserver(function () { clearTimeout(t); t = setTimeout(scan, 300); });
    mo.observe(document.body, { childList: true, subtree: true });
  }
  function boot() {
    fetch(BASE + '/slots.json').then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
      .then(start).catch(function (e) { console.warn('asset-slots: helper not reachable at ' + BASE + ' (' + e.message + ')'); });
  }
  // Wait until the page has loaded and gone idle before touching it: a framework such as React or
  // Next hydrates the server's HTML after the scripts run, and changing a slot's styles before that
  // makes it report a hydration mismatch.
  function later() {
    if (window.requestIdleCallback) window.requestIdleCallback(boot, { timeout: 1500 });
    else setTimeout(boot, 300);
  }
  if (document.readyState === 'complete') later(); else window.addEventListener('load', later);
})();
