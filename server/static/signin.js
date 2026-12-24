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
  function jack(x, y, m) { var j = { x: x, y: y }, g = m ? el('g', { class: 'mjack' }, gJ) : gJ; j.ring = el('circle', { class: 'ring', cx: x, cy: y, r: R }, g); j.hole = el('circle', { class: 'hole', cx: x, cy: y, r: R * 0.4 }, g); return j; }
  function plug(x, y, col) { return el('rect', { x: x - R * 0.65, y: y - R * 0.6, width: R * 1.3, height: R * 3, rx: R * 0.65, fill: col }, gP); }
  var cords = [[172, 'var(--amber)', 44], [208, 'var(--blue)', 336]].map(function (c, i) {
    var out = jack(c[0], 130), to = jack(c[2], 112, i === 1), loose = { x: (c[0] + c[2]) / 2 + (i ? 20 : -20), y: 240 };
    var home = plug(out.x, out.y, c[1]);   // the plug in the board's own jack
    var cord = { out: out, to: to, loose: loose, home: home, x: loose.x, y: loose.y, o: 1, seated: false, t: 0 };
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
  var plugged = false, over = false, wantPower = false, mg = document.getElementById('mg');
  function plugIn() {
    if (plugged || over) return; plugged = true; follow.on = false; if (mg) mg.classList.remove('off');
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
    scene.classList.add('on'); document.body.classList.add('on'); if (window.SBMark) setTimeout(window.SBMark.power, reduce ? 0 : 1100);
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
  function trail() {
    if (!follow.on) return;
    var c = cords[1], card = pick && !pick.hidden ? pick.querySelector('.card:hover') : null, t = null, ease = 0.16;
    if (card) { t = sockAt(card); ease = 0.24; }
    else if (follow.mouse) {   // stay in the gap between the board and the cards: never over the text
      t = svgPt(follow.mouse.x, follow.mouse.y); var r0 = rest();
      if (t) t.y = Math.min(Math.max(t.y, c.out.y + 34), r0.y); }
    t = t || rest();
    c.x += (t.x - c.x) * (reduce ? 1 : ease); c.y += (t.y - c.y) * (reduce ? 1 : ease); c.o += (0 - c.o) * 0.2;
    draw(c); requestAnimationFrame(trail);
  }
  if (pick) {
    scene.classList.add('picking'); if (mg) mg.classList.add('off');
    setTimeout(function () { var c = cords[0]; move(c, { x: c.x, y: c.y }, c.to, 850, 0, function () { c.seated = true; hit(c.to); }); }, reduce ? 0 : 450);
    main.addEventListener('pointermove', function (e) { if (e.pointerType !== 'touch') follow.mouse = { x: e.clientX, y: e.clientY }; });
    main.addEventListener('pointerleave', function () { follow.mouse = null; });
    var c1 = cords[1], r0 = rest(); c1.x = r0.x; c1.y = r0.y; c1.o = 0; draw(c1);
    follow.on = true; requestAnimationFrame(trail);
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
    function go() { if (!plugged && !over) tg.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, view: window })); }
    function snapTo(p, snap, ease) {
      scene.classList.toggle('snap', snap); if (snap) { p = { x: c.to.x, y: c.to.y }; ease = 0.35; }
      c.x += (p.x - c.x) * (reduce ? 1 : ease); c.y += (p.y - c.y) * (reduce ? 1 : ease); c.o += (1 - c.o) * 0.2; draw(c);
    }
    function dangle(now) {
      if (plugged || over) { grab.remove(); scene.classList.remove('offer', 'following', 'snap', 'dragging'); return; }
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
      follow.on = true; requestAnimationFrame(trail);
    }
  };

  // what happens to this page, for the sign-in's log and PostHog (page_event in server/account/oauth.py): a fixed event
  // name, the seconds since the page loaded and the status it last saw. Nothing the page shows, links to or holds is sent.
  var t0 = Date.now(), seen = null, once = {};
  function track(e, x) {
    if (!SB.nonce) return;   // only the sign-in page itself (this script also runs /whatsapp, /add and the AI picker)
    var b = { nonce: SB.nonce, page: SB.page, e: e, t: (Date.now() - t0) / 1000, status: seen };
    for (var k in (x || {})) b[k] = x[k];
    b = JSON.stringify(b);
    try { if (navigator.sendBeacon && navigator.sendBeacon('/authorize/event', new Blob([b], { type: 'application/json' }))) return; } catch (err) {}
    try { fetch('/authorize/event', { method: 'POST', body: b, headers: { 'Content-Type': 'application/json' }, keepalive: true }); } catch (err) {}
  }
  function trackOnce(e) { if (!once[e]) { once[e] = true; track(e); } }
  track('viewed');
  document.addEventListener('visibilitychange', function () { track(document.hidden ? 'hidden' : 'visible'); });
  window.addEventListener('pagehide', function (e) { track('left', { persisted: !!e.persisted }); });

  // the sign-in itself
  function say(t, c) { var s = document.getElementById('s'); s.textContent = t; s.className = 'lede ' + (c || ''); }
  document.querySelectorAll('[data-plug]').forEach(function (a) { a.addEventListener('click', plugIn); });
  // Telegram opened without the manager bot's chat (Telegram Desktop launched from closed, often on Windows), Telegram
  // didn't open (no app), or the bot couldn't be created there (t.me's "Open in Web" may pick Telegram Web K, which
  // can't create bots): a few seconds on with no bot yet, offer the same sign-in again, in the app or in Telegram Web A
  var atBot = false, webTimer = null;
  function webHints(show) {
    var hs = document.querySelectorAll('[data-tg-web]');
    hs.forEach(function (h) { h.hidden = !show; });
    if (show && hs.length) trackOnce('open_again_shown');
  }
  document.querySelectorAll('[data-tg-webl]').forEach(function (a) { a.addEventListener('click', function () { track('open_again_clicked'); }); });
  document.querySelectorAll('[data-tg-app]').forEach(function (a) { a.addEventListener('click', function () { track('open_again_app_clicked'); }); });
  function webLater(ms) { clearTimeout(webTimer); webTimer = setTimeout(function () { webHints(true); }, ms); }
  document.querySelectorAll('[data-plug], #tg-pick').forEach(function (a) {
    a.addEventListener('click', function () { track('telegram_opened'); if (!atBot) webLater(4000); });
  });
  var agent = SB.agent;
  if (SB.wa) {   // the WhatsApp page (/whatsapp): the guide is the page, so WhatsApp is plugged in from the start
    setTimeout(function () { window.SBCords.rise('/assets/whatsapp.svg'); }, reduce ? 0 : 600); return; }
  if (SB.pickAI) {   // "Which AI are you connecting?": the cord plugs into the AI's card, then on to its sign-in
    scene.classList.add('solo');   // no AI yet: just the board, and the cord that reaches for one
    var c0 = cords[0]; [c0.path, c0.spark, c0.plug, c0.home, c0.out.ring, c0.out.hole, c0.to.ring, c0.to.hole].forEach(function (e) { e.style.display = 'none'; });
    pick.querySelectorAll('.card').forEach(function (card) {
      card.addEventListener('click', function (e) {
        if (e.metaKey || e.ctrlKey || e.shiftKey) return; e.preventDefault();
        window.SBCords.choose(card).then(function () { location.href = card.href; });
      });
    });
    return;
  }
  if (SB.add) return addFlow();
  function expired() {   // nothing on the page works any more, so nothing is left to press: only where to start again
    var G = window.SBGuide, v = document.getElementById('gone'), link = document.getElementById('tg-link');
    if (G && !G.show('gone')) return setTimeout(expired, 200);   // the page is still switching
    if (!G) { document.querySelector('main h1').textContent = v.getAttribute('data-h'); say(v.getAttribute('data-l')); }
    over = true; follow.on = false; clearTimeout(webTimer); webHints(false);
    if (link) { link.removeAttribute('href'); link.style.pointerEvents = 'none'; }   // Telegram alone: its jack is the button
    unplug(); scene.classList.add('bad');
  }
  async function tick() {
    try {
      var r = await fetch('/authorize/poll?nonce=' + SB.nonce + '&page=' + SB.page), j = await r.json();
      if (j.status) seen = j.status;
      if (j.go) {   // from the WhatsApp guide, the board only shows up now: it patches in and the current runs, then back
        say('Connected. Taking you back to ' + agent + '…', 'ok');
        var g = window.SBGuide && window.SBGuide.linked();
        if (!g) power();
        setTimeout(function () { track('going_back'); location.href = j.go; }, reduce ? 400 : g ? 4200 : 2600); return; }
      if (j.status === 'expired') { track('expired_shown'); return expired(); }
      if (j.status === 'waiting_bot') say('Create your bot in Telegram (or pick yours) to connect it.');
      if (j.status === 'waiting_bot' && !atBot) {   // they reached the bot: now the question is whether creating the bot works
        atBot = true; webHints(false); webLater(8000);
        document.querySelectorAll('[data-tg-q]').forEach(function (q) { q.textContent = 'Creating the bot didn\'t work?'; });
        document.querySelectorAll('[data-tg-again]').forEach(function (a) { a.hidden = true; });   // Telegram got there: Web A is what's left
        document.querySelectorAll('[data-tg-webl]').forEach(function (a) { a.textContent = 'Open again'; });   // in Web A
      }
      if (j.status && j.status !== 'new') plugIn();   // they reached the bot (or found Telegram another way)
    } catch (e) { trackOnce('poll_failed'); }
    setTimeout(tick, 1500);
  }
  tick();

  // the /add page (an agent asked for another bot): the same board and cards; once the bot waits for the owner, the page
  // says so ("ask": their Approve in Telegram) or asks for the code the sign-in's existing bot sent them ("code"), and
  // the board lights up once the bot is added.
  // The page sets SB = {add, agent, wpage} (wpage: the WhatsApp page that got a key here, when it came from one).
  function addFlow() {
    var G = window.SBGuide, cur = null, input = document.getElementById('c'), tag = document.getElementById('tag'), note = document.getElementById('code-s');
    function esc(t) { return String(t).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }
    function tell(t, c) { note.textContent = t; note.className = 'note ' + (c || ''); }
    function show(which) {   // false while the page is still switching: the next poll tries again
      if (cur === which) return true;
      if (G) { if (!G.show(which)) return false; }
      else {   // Telegram alone (no cards): just swap what the card says
        ['ask', 'code', 'done', 'no', 'gone'].forEach(function (id) { document.getElementById(id).hidden = id !== which; });
        var v = document.getElementById(which); document.querySelector('main h1').textContent = v.getAttribute('data-h'); say(v.getAttribute('data-l') || '');
      }
      webHints(false); cur = which;
      if (which !== 'gone' && which !== 'no') window.SBCords.settle(tag.hidden ? '/assets/telegram.svg' : '/assets/whatsapp.svg');
      if (which === 'code') setTimeout(function () { input.focus({ preventScroll: true }); }, reduce ? 0 : 700);
      if (which === 'done') power();
      if (which === 'gone' || which === 'no') { unplug(); scene.classList.add('bad'); }
      return true;
    }
    function at(st) {   // true once there's nothing more to wait for
      if (st === 'done' || st === 'declined' || st === 'expired') return show(st === 'done' ? 'done' : st === 'declined' ? 'no' : 'gone');
      if (st === 'code' || st === 'ask') show(st);
      return false;
    }
    async function poll() {
      var wp = (G && G.page()) || SB.wpage;
      try {
        var j = await (await fetch('/add/poll?r=' + encodeURIComponent(SB.add) + (wp ? '&p=' + encodeURIComponent(wp) : ''))).json();
        if (j.tag) { tag.innerHTML = 'The WhatsApp agent you connected here is tagged <b>\u201c' + esc(j.tag) + '\u201d</b>: the message to the owner names it with that tag.'; tag.hidden = false; }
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
