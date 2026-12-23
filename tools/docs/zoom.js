// Picture zoom for the help pages: click or tap a screenshot in a how-to (article img) and it opens full screen.
// Zoom with the mouse wheel, a pinch or a double-click / double-tap; drag to move around; close with ✕, Esc or a tap
// on the dark background. Plain script, no dependencies, nothing loaded from elsewhere. The same file is in
// CheapHunter and CheapHunter Forecast (tools/docs/zoom.js); the docs website and the in-app How-to page use it.
(() => {
  if (window.chfZoom) return;
  const MAX = 8;
  const PICS = 'article img';
  let box, pic, from, scale = 1, x = 0, y = 0, moved = false;
  const pts = new Map();
  let start = null;

  function make() {
    box = document.createElement('div');
    box.className = 'zoombox';
    box.hidden = true;
    box.setAttribute('role', 'dialog');
    box.setAttribute('aria-modal', 'true');
    box.setAttribute('aria-label', 'Picture, zoomed');
    box.innerHTML = '<img alt=""><button type="button" class="zoomx" aria-label="Close">✕</button>'
      + '<p class="zoomtip">' + (matchMedia('(pointer: coarse)').matches ? 'Pinch to zoom · drag to move'
        : 'Scroll or double-click to zoom · drag to move · Esc or ✕ to close') + '</p>';
    pic = box.querySelector('img');
    pic.draggable = false;
    box.querySelector('.zoomx').addEventListener('click', close);
    box.addEventListener('wheel', wheel, { passive: false });
    box.addEventListener('pointerdown', down);
    box.addEventListener('pointermove', move);
    box.addEventListener('pointerup', up);
    box.addEventListener('pointercancel', up);
    box.addEventListener('dblclick', (e) => { if (onPic(e)) zoomAt(e.clientX, e.clientY, scale > 1 ? 1 / scale : 2.5); });
    document.body.appendChild(box);
  }
  // over the picture, by where it is on screen (the box captures the pointer, so the events' target is the box)
  const onPic = (e) => { const r = pic.getBoundingClientRect(); return e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom; };
  const draw = () => { pic.style.transform = `translate(${x}px, ${y}px) scale(${scale})`; box.classList.toggle('zoomed', scale > 1); };
  // keep at least part of the picture on screen
  function clamp() {
    if (scale <= 1) { scale = 1; x = 0; y = 0; return; }
    const w = pic.offsetWidth * scale, h = pic.offsetHeight * scale;
    const mx = Math.max(0, (w - innerWidth) / 2 + innerWidth * 0.25), my = Math.max(0, (h - innerHeight) / 2 + innerHeight * 0.25);
    x = Math.min(mx, Math.max(-mx, x));
    y = Math.min(my, Math.max(-my, y));
  }
  // zoom by f, keeping the point under (cx, cy) where it is
  function zoomAt(cx, cy, f) {
    const s = Math.min(MAX, Math.max(1, scale * f));
    // the picture's centre on screen: where the page lays it out, moved by (x, y); it scales around its centre
    const ox = cx - (pic.offsetLeft + pic.offsetWidth / 2 + x), oy = cy - (pic.offsetTop + pic.offsetHeight / 2 + y);
    x -= ox * (s / scale - 1);
    y -= oy * (s / scale - 1);
    scale = s;
    clamp();
    draw();
  }
  function wheel(e) {
    e.preventDefault();
    zoomAt(e.clientX, e.clientY, Math.exp(-Math.max(-100, Math.min(100, e.deltaY * (e.deltaMode ? 30 : 1))) / 300));
  }
  const gap = () => { const [a, b] = [...pts.values()]; return Math.hypot(a.x - b.x, a.y - b.y); };
  const mid = () => { const [a, b] = [...pts.values()]; return { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 }; };
  function down(e) {
    if (e.target.closest('.zoomx')) return;
    pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
    box.setPointerCapture(e.pointerId);
    if (pts.size === 1) moved = false;
    start = pts.size === 2 ? { gap: gap(), mid: mid() } : { x: e.clientX - x, y: e.clientY - y };
  }
  function move(e) {
    const p = pts.get(e.pointerId);
    if (!p) return;
    if (Math.hypot(e.clientX - p.x, e.clientY - p.y) > 3) moved = true;
    p.x = e.clientX;
    p.y = e.clientY;
    if (pts.size === 2 && start.gap) {
      const m = mid(), g = gap();
      x += m.x - start.mid.x;
      y += m.y - start.mid.y;
      zoomAt(m.x, m.y, g / start.gap);
      start = { gap: g, mid: m };
    } else if (pts.size === 1 && scale > 1) {
      x = e.clientX - start.x;
      y = e.clientY - start.y;
      clamp();
      draw();
    }
  }
  function up(e) {
    if (!pts.delete(e.pointerId)) return;
    if (pts.size === 1) { const [p] = pts.values(); start = { x: p.x - x, y: p.y - y }; }
    // a tap on the dark background (not a drag, not the picture) closes it
    else if (!pts.size && !moved && e.type === 'pointerup' && !onPic(e) && !e.target.closest('.zoomx')) close();
  }
  function open(img) {
    if (!box) make();
    from = img;
    pic.src = img.currentSrc || img.src;
    pic.alt = img.alt;
    scale = 1; x = 0; y = 0;
    draw();
    box.hidden = false;
    document.documentElement.classList.add('zoomopen');
    box.querySelector('.zoomx').focus();
  }
  function close() {
    if (!box || box.hidden) return;
    box.hidden = true;
    pts.clear();
    document.documentElement.classList.remove('zoomopen');
    if (from && from.isConnected) from.focus({ preventScroll: true });
    from = null;
  }
  const zoomable = (t) => t instanceof Element && t.matches(PICS) && !t.closest('a, .zoombox');
  document.addEventListener('click', (e) => { if (zoomable(e.target)) { e.preventDefault(); open(e.target); } });
  document.addEventListener('keydown', (e) => {
    if (box && !box.hidden) {
      if (e.key === 'Escape') { e.preventDefault(); close(); }
      else if (e.key === 'Tab') { e.preventDefault(); box.querySelector('.zoomx').focus(); }
      else if (e.key === '+' || e.key === '=') zoomAt(innerWidth / 2, innerHeight / 2, 1.5);
      else if (e.key === '-') zoomAt(innerWidth / 2, innerHeight / 2, 1 / 1.5);
    } else if ((e.key === 'Enter' || e.key === ' ') && zoomable(e.target)) { e.preventDefault(); open(e.target); }
  });
  // the pictures can be reached with the keyboard too (the How-to page draws its pictures later, so watch for them)
  const mark = (root) => root.querySelectorAll && root.querySelectorAll(PICS).forEach((img) => {
    if (zoomable(img) && !img.hasAttribute('tabindex')) { img.tabIndex = 0; img.title = 'Open the picture full screen'; }
  });
  const watch = () => { mark(document); new MutationObserver(() => mark(document)).observe(document.body, { childList: true, subtree: true }); };
  if (document.body) watch(); else document.addEventListener('DOMContentLoaded', watch);
  window.chfZoom = { open, close, state: () => ({ open: !!box && !box.hidden, scale, x, y }) };
})();
