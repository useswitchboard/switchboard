/* The sign-in page's patch bay, after the website's footer (assets/footer.js): the Switchboard knobs keep turning;
   opening Telegram plugs the cords into the agent and into Telegram; once the sign-in comes back, the board lights up
   and the current runs out from it to both. The page sets SB = {nonce, page, agent} before loading this (the /add
   page: SB = {add, agent, wpage}, see addFlow at the end). */
(function () {
  var NS = 'http://www.w3.org/2000/svg', reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var scene = document.getElementById('scene'), kg = document.getElementById('kg');
  function el(n, a, parent) { var e = document.createElementNS(NS, n); for (var k in a) e.setAttribute(k, a[k]); if (parent) parent.appendChild(e); return e; }

  // the knobs: the same glyph as the website's wordmark
  var KS = [[31, 31, 'var(--red)'], [89, 31, 'var(--amber)'], [31, 89, 'var(--blue)'], [89, 89, 'var(--green)']];
  function arcPath(cx, cy, r) { // a 270° arc from -135° to +135° (0° = straight up)
    var p = function (deg) { var a = (deg - 90) * Math.PI / 180; return (cx + r * Math.cos(a)).toFixed(2) + ' ' + (cy + r * Math.sin(a)).toFixed(2); };
    return 'M' + p(-135) + ' A' + r + ' ' + r + ' 0 1 1 ' + p(135);
  }
  var knobs = [];
  [kg].forEach(function (svg) {
    if (!svg) return;
    el('rect', { class: 'kb', x: 2, y: 2, width: 116, height: 116, rx: 16 }, svg);
    KS.forEach(function (c, i) {
      var cx = c[0], cy = c[1];
      el('path', { class: 'kt', d: arcPath(cx, cy, 24), pathLength: 270 }, svg);
      var arc = el('path', { class: 'kv', d: arcPath(cx, cy, 24), pathLength: 270, style: 'stroke:' + c[2] + ';color:' + c[2] }, svg);
      el('circle', { class: 'kc', cx: cx, cy: cy, r: 17 }, svg);
      var g = el('g', {}, svg);
      for (var d = 0; d < 16; d++) { var a = d * 22.5 * Math.PI / 180;
        el('line', { class: 'kg', x1: cx + 14.5 * Math.sin(a), y1: cy - 14.5 * Math.cos(a), x2: cx + 17 * Math.sin(a), y2: cy - 17 * Math.cos(a) }, g); }
      el('circle', { class: 'kcap', cx: cx, cy: cy, r: 10.5 }, g);
      el('line', { class: 'ki', x1: cx, y1: cy - 2, x2: cx, y2: cy - 9 }, g);
      el('circle', { class: 'kp', cx: cx, cy: cy - 13.5, r: 2, style: 'fill:' + c[2] }, g);
      var a0 = [-60, 40, 110, -120][i];
      knobs.push({ g: g, arc: arc, cx: cx, cy: cy, a: a0, from: a0, to: a0, t0: 0, dur: 700, next: 600 + knobs.length * 380 });
    });
  });
  var powered = false;
  function setK(k) { k.g.setAttribute('transform', 'rotate(' + k.a.toFixed(1) + ' ' + k.cx + ' ' + k.cy + ')'); k.arc.style.strokeDasharray = (k.a + 135).toFixed(1) + ' 400'; }
  function turn(now) {
    knobs.forEach(function (k) {
      if (!powered && now > k.next && !document.body.classList.contains('guide-open')) { /* still while the guide's phone plays */ k.from = k.a; k.to = -135 + Math.random() * 270; k.t0 = now; k.dur = 700; k.next = now + 1100 + Math.random() * 1400; }
      var t = Math.min(1, (now - k.t0) / k.dur), e = 1 - Math.pow(1 - t, 3);
      k.a = k.from + (k.to - k.from) * e; setK(k);
    });
    requestAnimationFrame(turn);
  }
  knobs.forEach(setK);
  if (!reduce) requestAnimationFrame(turn);

  // jacks and cords: each cord leaves the board from its own jack and hangs loose until it's plugged in.
  // A plug has a direction, c.o: 1 = pointing up into a jack in the scene (its cord out of the bottom), 0 = pointing down
  // into a card's socket below (its cord out of the top). Moves between the two turn the plug over on the way.
  var R = 6, gJ = el('g', {}, scene), gC = el('g', {}, scene), gP = el('g', {}, scene);
  function jack(x, y, m) { var j = { x: x, y: y }, g = m ? el('g', { class: 'mjack' }, gJ) : gJ; j.ring = el('circle', { class: 'ring', cx: x, cy: y, r: R }, g); el('circle', { class: 'hole', cx: x, cy: y, r: R * 0.4 }, g); return j; }
  function plug(x, y, col) { return el('rect', { x: x - R * 0.65, y: y - R * 0.6, width: R * 1.3, height: R * 3, rx: R * 0.65, fill: col }, gP); }
  var cords = [[172, 'var(--amber)', 44], [208, 'var(--blue)', 336]].map(function (c, i) {
    var out = jack(c[0], 130), to = jack(c[2], 112, i === 1), loose = { x: (c[0] + c[2]) / 2 + (i ? 20 : -20), y: 240 };
    plug(out.x, out.y, c[1]);
    var cord = { out: out, to: to, loose: loose, x: loose.x, y: loose.y, o: 1, seated: false, t: 0 };
    cord.path = el('path', { class: 'cord', stroke: c[1] }, gC);
    cord.spark = el('path', { class: 'spark' }, gC);   // runs from the board out to the far end
    cord.plug = plug(loose.x, loose.y, c[1]);
    return cord;
  });
  function mix(a, b, t) { return a + (b - a) * t; }
  function draw(c) {
    var o = c.o, ay = c.out.y + R * 2.4;
    var tip = c.y + R * 2.4 * (2 * o - 1);                       // where the cord meets the plug
    var dist = Math.hypot(c.x - c.out.x, c.y - ay), slack = Math.max(0, 160 - dist) * 0.18;
    var k = Math.max(36, dist * 0.42) + slack;
    var sag = Math.max(ay, c.y + R * 2.4) + 22 + Math.max(0, c.y - c.to.y) * 0.6;   // plugged in above: a short loop under the jacks
    var c1 = mix(ay + k * 1.3, sag, o), c2 = mix(tip - k + slack * 1.2, sag, o);
    var d = 'M' + c.out.x + ' ' + ay + ' C' + c.out.x + ' ' + c1.toFixed(1) + ' ' + c.x.toFixed(1) + ' ' + c2.toFixed(1) + ' ' + c.x.toFixed(1) + ' ' + tip.toFixed(1);
    c.path.setAttribute('d', d); c.spark.setAttribute('d', d);
    c.plug.setAttribute('x', c.x - R * 0.65); c.plug.setAttribute('y', c.y - R * 0.6 - (1 - o) * R * 1.8);
  }
  cords.forEach(draw);
  function hit(j) { if (!j.ring) return; j.ring.classList.remove('hit'); void j.ring.getBBox(); j.ring.classList.add('hit'); }
  function move(c, from, to, ms, delay, done, o) {
    var o0 = c.o, o1 = o == null ? 1 : o;
    if (reduce) { c.x = to.x; c.y = to.y; c.o = o1; draw(c); return done && done(); }
    setTimeout(function () {
      var t0 = performance.now(); c.moving = (c.moving || 0) + 1; var me = c.moving;
      (function frame(now) {
        if (me !== c.moving) return;
        var t = Math.min(1, (now - t0) / ms), k = 1 - Math.pow(1 - t, 3);
        c.x = from.x + (to.x - from.x) * k; c.y = from.y + (to.y - from.y) * k - Math.sin(Math.PI * t) * 26; c.o = mix(o0, o1, k);
        draw(c);
        if (t < 1) requestAnimationFrame(frame); else if (done) done();
      })(t0);
    }, delay);
  }
  var plugged = false, wantPower = false, mg = document.getElementById('mg');
  function plugIn() {
    if (plugged) return; plugged = true; follow.on = false; if (mg) mg.classList.remove('off');
    var left = cords.filter(function (c) { return !c.seated; }).length; if (!left) { if (wantPower) power(); return; }
    cords.forEach(function (c, i) {
      if (c.seated) return;
      move(c, { x: c.x, y: c.y }, c.to, 850, i * 260, function () { c.seated = true; hit(c.to); scene.classList.remove('picking'); if (--left === 0 && wantPower) power(); });
    });
  }
  function unplug() {
    plugged = false;
    cords.forEach(function (c, i) { c.seated = false; move(c, { x: c.x, y: c.y }, c.loose, 700, i * 150); });
  }
  function power() {
    wantPower = true;
    if (!cords.every(function (c) { return c.seated; })) return plugIn();
    powered = true;
    var now = performance.now();
    knobs.forEach(function (k, i) { k.from = k.a; k.to = 135; k.t0 = now + i * 90; k.dur = 650; if (reduce) { k.a = 135; setK(k); } });
    scene.classList.add('on'); document.body.classList.add('on'); if (markPower) setTimeout(markPower, reduce ? 0 : 1100);
  }

  // choosing between the cards: Claude is already patched into the board; the other cord hangs from it, follows the
  // pointer, and leans into a card's socket when the pointer is over that card. Picking one seats it there, then the
  // chosen app shows up in the scene and the plug moves up into its jack.
  var follow = { on: false, mouse: null, sock: null };
  var pick = document.getElementById('pick'), main = document.querySelector('main');
  function svgPt(x, y) { var m = scene.getScreenCTM(); if (!m) return null; var p = scene.createSVGPoint(); p.x = x; p.y = y; return p.matrixTransform(m.inverse()); }
  function sockAt(card) { var j = card && card.querySelector('.jack'); if (!j || !j.offsetParent) return null; var r = j.getBoundingClientRect(); return svgPt(r.left + r.width / 2, r.top + r.height / 2); }
  function rest() {   // no pointer: hang between the two sockets, as if offering both
    var cs = pick ? pick.querySelectorAll('.card') : [], a = sockAt(cs[0]), b = sockAt(cs[cs.length - 1]);
    return a && b ? { x: cords[1].out.x, y: Math.min(a.y, b.y) - 4 } : cords[1].loose;
  }
  function track() {
    if (!follow.on) return;
    var c = cords[1], card = pick && !pick.hidden ? pick.querySelector('.card:hover') : null, t = null, ease = 0.16;
    if (card) { t = sockAt(card); ease = 0.24; }
    else if (follow.mouse) {   // stay in the gap between the board and the cards: never over the text
      t = svgPt(follow.mouse.x, follow.mouse.y); var r0 = rest();
      if (t) t.y = Math.min(Math.max(t.y, c.out.y + 34), r0.y); }
    t = t || rest();
    c.x += (t.x - c.x) * (reduce ? 1 : ease); c.y += (t.y - c.y) * (reduce ? 1 : ease); c.o += (0 - c.o) * 0.2;
    draw(c); requestAnimationFrame(track);
  }
  if (pick) {
    scene.classList.add('picking'); if (mg) mg.classList.add('off');
    setTimeout(function () { var c = cords[0]; move(c, { x: c.x, y: c.y }, c.to, 850, 0, function () { c.seated = true; hit(c.to); }); }, reduce ? 0 : 450);
    main.addEventListener('pointermove', function (e) { if (e.pointerType !== 'touch') follow.mouse = { x: e.clientX, y: e.clientY }; });
    main.addEventListener('pointerleave', function () { follow.mouse = null; });
    var c1 = cords[1], r0 = rest(); c1.x = r0.x; c1.y = r0.y; c1.o = 0; draw(c1);
    follow.on = true; requestAnimationFrame(track);
  } else {   // one way in (Telegram): the agent is patched into the board from the start; Telegram's cord is the button
    setTimeout(function () { var c = cords[0]; if (c.seated || c.moving) return; move(c, { x: c.x, y: c.y }, c.to, 850, 0, function () { c.seated = true; hit(c.to); }); }, reduce ? 0 : 450);
    offer(document.getElementById('tg-link'));
  }
  // Telegram alone, no button: its plug dangles under the board, offered up, while Telegram's jack blinks. Over the board
  // it follows the mouse; near the jack, or over Telegram, it snaps in and a click opens Telegram. Without a mouse,
  // drag the plug into the jack, or tap Telegram. Left alone, it hops toward the jack now and then to show the way.
  // It stays inside the scene (which clips it), so it never crosses the text below.
  function offer(tg) {
    if (!tg) return;
    var c = cords[1], home = { x: 262, y: 116 }, drag = false, overTg = false, idle = performance.now(), SNAP = 30;
    scene.classList.add('offer');
    c.x = home.x; c.y = home.y; c.o = 1; draw(c);   // already dangling in place: nothing rises through the text
    var grab = el('circle', { class: 'grab', r: 18, cx: c.x, cy: c.y + R }, scene);
    function near(p) { return Math.hypot(p.x - c.to.x, p.y - (c.to.y + R)) < SNAP; }
    function go() { if (!plugged) tg.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, view: window })); }
    function snapTo(p, snap, ease) {
      scene.classList.toggle('snap', snap); if (snap) { p = { x: c.to.x, y: c.to.y }; ease = 0.35; }
      c.x += (p.x - c.x) * (reduce ? 1 : ease); c.y += (p.y - c.y) * (reduce ? 1 : ease); c.o += (1 - c.o) * 0.2; draw(c);
    }
    function dangle(now) {
      if (plugged) { grab.remove(); scene.classList.remove('offer', 'following', 'snap', 'dragging'); return; }
      var m = !drag && follow.mouse && svgPt(follow.mouse.x, follow.mouse.y);
      if (m && m.y > 180) m = null;   // the pointer is below the board, over the text: just dangle
      scene.classList.toggle('following', !!m);
      if (m) { var p = { x: Math.max(8, Math.min(372, m.x)), y: Math.max(20, Math.min(home.y, m.y - R)) }; snapTo(p, overTg || near(p), 0.18); idle = now; }
      else if (!drag) {
        var t = (now - idle) / 1000, hop = 0;
        if (!reduce && t > 3) { var ph = (t - 3) % 4.5; if (ph < 0.9) hop = Math.sin(Math.PI * ph / 0.9); }   // the hint
        snapTo({ x: home.x + Math.sin(now / 1100) * 4 + (c.to.x - home.x) * 0.28 * hop,
                 y: home.y + Math.sin(now / 700) * 2 + (c.to.y + 26 - home.y) * 0.28 * hop }, false, 0.1);
      }
      grab.setAttribute('cx', c.x); grab.setAttribute('cy', c.y + R);
      requestAnimationFrame(dangle);
    }
    main.addEventListener('pointermove', function (e) { follow.mouse = e.pointerType === 'mouse' ? { x: e.clientX, y: e.clientY } : null; });
    main.addEventListener('pointerleave', function () { follow.mouse = null; });
    tg.addEventListener('pointerenter', function (e) { overTg = e.pointerType === 'mouse'; });
    tg.addEventListener('pointerleave', function () { overTg = false; });
    scene.addEventListener('click', function (e) {   // snapped in: a click anywhere on the board opens Telegram
      if (scene.classList.contains('snap') && !e.target.closest('#tg-link')) go();
    });
    grab.addEventListener('pointerdown', function (e) {   // touch and pen: drag the plug
      if (plugged) return; e.preventDefault(); try { grab.setPointerCapture(e.pointerId); } catch (x) {}
      drag = true; scene.classList.add('dragging');
    });
    grab.addEventListener('pointermove', function (e) {
      if (!drag) return; var p = svgPt(e.clientX, e.clientY); if (!p) return;
      p = { x: Math.max(8, Math.min(372, p.x)), y: Math.max(20, Math.min(home.y + 20, p.y - R)) }; snapTo(p, near(p), 0.5);
    });
    function drop() {
      if (!drag) return; drag = false; idle = performance.now(); scene.classList.remove('dragging');
      if (scene.classList.contains('snap')) go(); else scene.classList.remove('snap');
    }
    grab.addEventListener('pointerup', drop); grab.addEventListener('pointercancel', drop);
    setTimeout(function () { requestAnimationFrame(dangle); }, reduce ? 0 : 700);
  }
  window.SBCords = {
    choose: function (card, icon) {   // seat the plug in the card's socket; later() runs once it's in
      var c = cords[1], s = sockAt(card); follow.on = false;
      return new Promise(function (ok) {
        move(c, { x: c.x, y: c.y }, s || { x: c.x, y: c.y }, 260, 0, function () {
          var j = card.querySelector('.jack'); if (j) { j.classList.remove('hit'); void j.offsetWidth; j.classList.add('hit'); }
          setTimeout(ok, reduce ? 0 : 380);
        }, 0);
      });
    },
    rise: function (icon) {   // the chosen app appears in the scene; the plug turns over and goes up into its jack
      var c = cords[1], m = document.getElementById('msgr'); if (m && icon) m.setAttribute('href', icon);
      if (mg) mg.classList.remove('off');
      move(c, { x: c.x, y: c.y }, c.to, 900, 120, function () { c.seated = true; hit(c.to); scene.classList.remove('picking'); if (wantPower) power(); }, 1);
    },
    finale: function () {   // the board has just appeared: both cords rise from below, plug in, and the current runs
      follow.on = false; plugged = false;
      cords.forEach(function (c) { c.seated = false; c.moving = (c.moving || 0) + 1; c.x = c.loose.x; c.y = c.loose.y + 30; c.o = 1; draw(c); });
      if (mg) mg.classList.remove('off'); scene.classList.remove('picking'); power();
    },
    settle: function (icon) {   // the /add page moved on with no pick made here (a reload): the cord goes into the app now
      if (!pick) return plugIn();
      if (follow.on) { follow.on = false; this.rise(icon); }
    },
    back: function () {   // choose again: unplug from the app and hang over the cards
      var c = cords[1]; c.seated = false; plugged = false; c.moving = (c.moving || 0) + 1;
      if (mg) mg.classList.add('off'); scene.classList.add('picking');
      follow.on = true; requestAnimationFrame(track);
    }
  };

  // the wordmark at the bottom: the website's footer, small. Each letter gets a jack in its natural spot,
  // cords patch letter to letter and hang below; they plug in one by one, and light up after the board does
  var markPower = null;
  (function () {
    var a = document.getElementById('mark'); if (!a) return;
    var word = a.querySelector('.word'), svg = a.querySelector('.cords'), text = word.textContent;
    word.textContent = '';
    var spans = text.split('').map(function (ch) { var sp = document.createElement('span'); sp.textContent = ch; word.appendChild(sp); return sp; });
    var SPOTS = [[0, 'center'], [1, 'notch'], [2, 'dot'], [4, 'mouth'], [5, 'arch'], [6, 'hole'], [7, 'hole'], [8, 'hole'], [10, 'hole']];
    var CORDS = [[0, 3, 'var(--red)'], [1, 5, 'var(--green)'], [2, 6, 'var(--amber)'], [4, 8, 'var(--blue)']];
    function measure() { // each chosen letter's spot, from the real glyph, as fractions of the font size
      var F = 200, W = 260, H = 300, yb = 230, c = document.createElement('canvas'); c.width = W; c.height = H;
      var x = c.getContext('2d', { willReadFrequently: true }); x.font = '700 ' + F + 'px Poppins';
      var m = x.measureText('Hxg'), asc = m.fontBoundingBoxAscent || F * 1.05, desc = m.fontBoundingBoxDescent || F * 0.35, base = (F - (asc + desc)) / 2 + asc, geo = {};
      SPOTS.forEach(function (sp) {
        var ch = text[sp[0]], kind = sp[1];
        x.clearRect(0, 0, W, H); x.fillStyle = '#000'; x.fillText(ch, 10, yb);
        var d = x.getImageData(0, 0, W, H).data, ink = new Uint8Array(W * H), minx = W, maxx = 0, miny = H, maxy = 0;
        for (var i = 0; i < W * H; i++) if (d[i * 4 + 3] > 120) { ink[i] = 1; var px = i % W, py = (i / W) | 0; if (px < minx) minx = px; if (px > maxx) maxx = px; if (py < miny) miny = py; if (py > maxy) maxy = py; }
        var cx, cy;
        if (kind === 'hole' || kind === 'dot') { // 'hole': the biggest empty region inside the letter; 'dot': the topmost piece of ink
          var lab = new Int32Array(W * H), best = null, n = 0;
          for (var j = 0; j < W * H; j++) {
            if (lab[j] || ink[j] !== (kind === 'dot' ? 1 : 0)) continue;
            n++; var st = [j], sx = 0, sy = 0, cnt = 0, edge = false, top = H; lab[j] = n;
            while (st.length) {
              var q = st.pop(), qx = q % W, qy = (q / W) | 0; sx += qx; sy += qy; cnt++; if (qy < top) top = qy;
              if (qx === 0 || qy === 0 || qx === W - 1 || qy === H - 1) edge = true;
              [q - 1, q + 1, q - W, q + W].forEach(function (r) { if (r >= 0 && r < W * H && !lab[r] && ink[r] === ink[j] && Math.abs((r % W) - qx) <= 1) { lab[r] = n; st.push(r); } });
            }
            var cand = { x: sx / cnt, y: sy / cnt, cnt: cnt, top: top };
            if (kind === 'hole' && !edge && (!best || cnt > best.cnt)) best = cand;
            if (kind === 'dot' && (!best || top < best.top)) best = cand;
          }
          cx = best ? best.x : (minx + maxx) / 2; cy = best ? best.y : (miny + maxy) / 2;
        } else if (kind === 'mouth') { cx = (minx + maxx) / 2 + (maxx - minx) * 0.06; cy = (miny + maxy) / 2; }
        else if (kind === 'notch') { cx = (minx + maxx) / 2; cy = miny + (maxy - miny) * 0.2; }
        else if (kind === 'center') { cx = minx + (maxx - minx) * 0.46; cy = (miny + maxy) / 2; }
        else { cx = (minx + maxx) / 2; cy = maxy - (maxy - miny) * 0.2; }
        geo[sp[0]] = { x: (cx - 10) / F, y: (cy - yb + base) / F };
      });
      return geo;
    }
    var cords = [];
    function build() {
      while (svg.firstChild) svg.removeChild(svg.firstChild);
      var geo = measure(), fs = parseFloat(getComputedStyle(word).fontSize), r = Math.max(2.5, fs * 0.05), drop = fs * 1.2;
      var gJ = el('g', {}, svg), gC = el('g', {}, svg), gP = el('g', {}, svg);
      var jacks = SPOTS.map(function (sp) {
        var j = { x: spans[sp[0]].offsetLeft + geo[sp[0]].x * fs, y: spans[sp[0]].offsetTop + geo[sp[0]].y * fs };
        j.ring = el('circle', { class: 'ring', cx: j.x, cy: j.y, r: r }, gJ); el('circle', { class: 'hole', cx: j.x, cy: j.y, r: r * 0.4 }, gJ);
        return j;
      });
      cords = CORDS.map(function (c) {
        var cord = { ends: [jacks[c[0]], jacks[c[1]]].map(function (j) { return { jack: j, x: j.x, y: j.y + drop }; }) };
        cord.path = el('path', { class: 'cord', stroke: c[2] }, gC); cord.spark = el('path', { class: 'spark' }, gC);
        cord.ends.forEach(function (e) { e.el = el('rect', { width: r * 1.3, height: r * 3, rx: r * 0.65, fill: c[2] }, gP); });
        return cord;
      });
      function draw(c) {
        var a = c.ends[0], b = c.ends[1], sag = fs * 2.1 + Math.abs(b.x - a.x) * 0.35;   // as on the website: the loops hang below the page's edge
        var d = 'M' + a.x + ' ' + (a.y + r * 2.4) + ' C' + a.x + ' ' + sag + ' ' + b.x + ' ' + sag + ' ' + b.x + ' ' + (b.y + r * 2.4);
        c.path.setAttribute('d', d); c.spark.setAttribute('d', d);
        c.ends.forEach(function (e) { e.el.setAttribute('x', e.x - r * 0.65); e.el.setAttribute('y', e.y - r * 0.6); });
      }
      cords.forEach(draw);
      // the plugs ride up from below and click into their jacks, one after another
      var all = []; cords.forEach(function (c) { c.ends.forEach(function (e) { all.push([c, e]); }); });
      all.forEach(function (ce, i) {
        var c = ce[0], e = ce[1], y0 = e.y;
        if (reduce) { e.y = e.jack.y; return draw(c); }
        setTimeout(function () {
          var t0 = performance.now();
          (function frame(now) {
            var t = Math.min(1, (now - t0) / 420), k = 1 - Math.pow(1 - t, 3);
            e.y = y0 + (e.jack.y - y0) * k; draw(c);
            if (t < 1) requestAnimationFrame(frame); else hit(e.jack);
          })(t0);
        }, 400 + i * 160);
      });
    }
    markPower = function () { a.classList.add('on'); };
    (document.fonts && document.fonts.ready ? document.fonts.ready : Promise.resolve()).then(build);
  })();

  // the sign-in itself
  function say(t, c) { var s = document.getElementById('s'); s.textContent = t; s.className = 'lede ' + (c || ''); }
  document.querySelectorAll('[data-plug]').forEach(function (a) { a.addEventListener('click', plugIn); });
  // Telegram didn't open (no app), or the bot couldn't be created there (t.me's "Open in Web" may pick Telegram Web K,
  // which can't create bots): a few seconds on with no bot yet, offer to open the same sign-in again, in Telegram Web A
  var atBot = false, webTimer = null;
  function webHints(show) { document.querySelectorAll('[data-tg-web]').forEach(function (h) { h.hidden = !show; }); }
  function webLater(ms) { clearTimeout(webTimer); webTimer = setTimeout(function () { webHints(true); }, ms); }
  document.querySelectorAll('[data-plug], #tg-pick').forEach(function (a) {
    a.addEventListener('click', function () { if (!atBot) webLater(4000); });
  });
  var agent = SB.agent;
  if (SB.add) return addFlow();
  async function tick() {
    try {
      var r = await fetch('/authorize/poll?nonce=' + SB.nonce + '&page=' + SB.page), j = await r.json();
      if (j.go) {   // from the WhatsApp guide, the board only shows up now: it patches in and the current runs, then back
        say('Connected. Taking you back to ' + agent + '…', 'ok');
        var g = window.SBGuide && window.SBGuide.linked();
        if (!g) power();
        setTimeout(function () { location.href = j.go; }, reduce ? 400 : g ? 4200 : 2600); return; }
      if (j.status === 'expired') { say('This sign-in expired. Start again from ' + agent + '.', 'bad'); unplug(); scene.classList.add('bad'); return; }
      if (j.status === 'waiting_bot') say('Create your bot in Telegram (or pick yours) to connect it.');
      if (j.status === 'waiting_bot' && !atBot) {   // they reached the bot: now the question is whether creating the bot works
        atBot = true; webHints(false); webLater(8000);
        document.querySelectorAll('[data-tg-q]').forEach(function (q) { q.textContent = 'Creating the bot didn\'t work?'; });
      }
      if (j.status && j.status !== 'new') plugIn();   // they reached the bot (or found Telegram another way)
    } catch (e) {}
    setTimeout(tick, 1500);
  }
  tick();

  // the /add page (an agent asked for another bot): the same board and cards; once the request needs the code that the
  // sign-in's existing bot sent its owner, the page asks for it here, and the board lights up once the bot is added.
  // The page sets SB = {add, agent, wpage} (wpage: the WhatsApp page that got a key here, when it came from one).
  function addFlow() {
    var G = window.SBGuide, cur = null, input = document.getElementById('c'), tag = document.getElementById('tag'), note = document.getElementById('code-s');
    function esc(t) { return String(t).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }
    function tell(t, c) { note.textContent = t; note.className = 'note ' + (c || ''); }
    function show(which) {   // false while the page is still switching: the next poll tries again
      if (cur === which) return true;
      if (G) { if (!G.show(which)) return false; }
      else {   // Telegram alone (no cards): just swap what the card says
        ['code', 'done', 'gone'].forEach(function (id) { document.getElementById(id).hidden = id !== which; });
        var v = document.getElementById(which); document.querySelector('main h1').textContent = v.getAttribute('data-h'); say(v.getAttribute('data-l') || '');
      }
      webHints(false); cur = which;
      if (which !== 'gone') window.SBCords.settle(tag.hidden ? '/assets/telegram.svg' : '/assets/whatsapp.svg');
      if (which === 'code') setTimeout(function () { input.focus({ preventScroll: true }); }, reduce ? 0 : 700);
      if (which === 'done') power();
      if (which === 'gone') { unplug(); scene.classList.add('bad'); }
      return true;
    }
    function at(st) { return st === 'done' ? show('done') : st === 'expired' ? show('gone') : st === 'code' ? show('code') && false : false; }
    async function poll() {
      var wp = (G && G.page()) || SB.wpage;
      try {
        var j = await (await fetch('/add/poll?r=' + encodeURIComponent(SB.add) + (wp ? '&p=' + encodeURIComponent(wp) : ''))).json();
        if (j.tag) { tag.innerHTML = 'The WhatsApp agent you connected here is tagged <b>\u201c' + esc(j.tag) + '\u201d</b>: type the code from the message with that tag.'; tag.hidden = false; }
        if (at(j.status)) return;   // added, or gone: nothing more to wait for
      } catch (e) {}
      setTimeout(poll, 1500);
    }
    document.getElementById('code-f').addEventListener('submit', async function (e) {
      e.preventDefault(); tell('');
      try {
        var r = await fetch('/add/code', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ r: SB.add, code: input.value.trim() }) });
        var j = await r.json();
      } catch (x) { return tell('Couldn\u2019t reach Switchboard. Try again.', 'bad'); }
      input.value = '';
      if (j.status === 'wrong') { input.classList.add('bad'); tell('That\u2019s not the code. Check the message and try again.', 'bad'); return input.focus(); }
      at(j.status);
    });
    input.addEventListener('input', function () { input.classList.remove('bad'); if (note.classList.contains('bad')) tell(''); });
    poll();
  }
})();
