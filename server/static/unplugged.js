/* The error pages (OAuth.error_page), after the website's 404: an empty jack with its patch cord unplugged. The plug
   reaches for a nearby mouse pointer, dragging its cord; bring it to the jack and it snaps in, and the wordmark at the
   bottom lights up while it's in. Without a fine pointer it just sways (static/signin.css). */
(function () {
  var svg = document.querySelector('.nf-art');
  if (!svg || !window.matchMedia('(hover: hover) and (pointer: fine)').matches) return;
  var plug = svg.querySelector('.nf-plug'), cord = svg.querySelector('.nf-cord'), fade = svg.querySelector('#nf-fade');
  var still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var HOLE = { x: 230, y: 120 }, END = { x: 40, y: 330 }, REST = { x: 196, y: 286, a: 18 }, SEATED = { x: 230, y: 168, a: 0 };
  var cur = { x: REST.x, y: REST.y, a: REST.a }, goal = cur, near = false, seated = false;
  svg.classList.add('nf-live');

  function rad(d) { return d * Math.PI / 180; }
  function draw() {
    var s = Math.sin(rad(cur.a)), c = Math.cos(rad(cur.a));
    var bx = cur.x - 48 * s, by = cur.y + 48 * c;   // where the cord leaves the plug
    plug.setAttribute('transform', 'translate(' + cur.x.toFixed(1) + ' ' + cur.y.toFixed(1) + ') rotate(' + cur.a.toFixed(1) + ')');
    cord.setAttribute('d', 'M' + bx.toFixed(1) + ' ' + by.toFixed(1) + ' C' + (bx - 50 * s).toFixed(1) + ' ' + (by + 50 * c).toFixed(1) + ' ' + (END.x + 90) + ' ' + (END.y + 28) + ' ' + END.x + ' ' + END.y);
    fade.setAttribute('x1', bx.toFixed(1)); fade.setAttribute('y1', by.toFixed(1));
    fade.setAttribute('x2', END.x); fade.setAttribute('y2', END.y);
  }
  function tick(t) {
    var g = goal;
    if (!near) g = { x: REST.x, y: REST.y, a: REST.a + (still ? 0 : 4.5 * Math.sin(t / 900)) };   // idle sway
    var k = still ? 1 : 0.18;
    cur = { x: cur.x + (g.x - cur.x) * k, y: cur.y + (g.y - cur.y) * k, a: cur.a + (g.a - cur.a) * k };
    draw();
    requestAnimationFrame(tick);
  }
  function setSeated(on) {
    if (on === seated) return;
    seated = on;
    svg.classList.toggle('nf-on', on);
    if (window.SBMark) window.SBMark.power(on);
  }
  window.addEventListener('pointermove', function (e) {
    var m = svg.getScreenCTM(); if (!m) return;
    var p = new DOMPoint(e.clientX, e.clientY).matrixTransform(m.inverse());
    near = p.x > -120 && p.x < 580 && p.y > -80 && p.y < 420;   // only near the art; elsewhere it hangs and sways
    if (!near) { setSeated(false); return; }
    var x = Math.max(-40, Math.min(500, p.x)), y = Math.max(-20, Math.min(340, p.y));
    var a = Math.atan2(x - END.x, END.y + 60 - y) * 180 / Math.PI;   // the tip points away from where the cord comes from
    var tipX = x + 74 * Math.sin(rad(a)), tipY = y - 74 * Math.cos(rad(a));
    var seat = Math.hypot(tipX - HOLE.x, tipY - HOLE.y) < 40 || Math.hypot(x - HOLE.x, y - SEATED.y) < 40;
    setSeated(seat);
    goal = seat ? SEATED : { x: x, y: y, a: a };
  });
  document.addEventListener('pointerleave', function () { near = false; setSeated(false); });
  requestAnimationFrame(tick);
})();
