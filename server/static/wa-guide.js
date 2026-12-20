/* The sign-in page's two cards (the /add page's too), and the WhatsApp guide: a phone, drawn in HTML, acts out each step on the left while
   the steps sit on the right. Steps 1 and 2 play once each and move on; step 3 waits for the real key (it's the form);
   the key accepted, step 4 shows saying hi until the agent's answer signs this page in (signin.js does the redirect).
   Clicking a step plays it again. With reduced motion every step shows its last frame. */
(function () {
  var $ = function (id) { return document.getElementById(id); };
  var wa = $('wa'), pick = $('pick'); if (!wa) return;   // no pick: the guide is the page (/whatsapp)
  var reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var AGENT = wa.getAttribute('data-agent') || 'Claude';
  var avatar = (document.querySelector('#scene image') || {}).getAttribute ? document.querySelector('#scene image').getAttribute('href') : '/assets/claude-mark.svg';
  function esc(s) { return String(s).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }
  var A = esc(AGENT);

  // ---------------------------------------------------------------- the cards
  var h1 = document.querySelector('main h1'), lede = $('s');
  // the heading and line as the server wrote them, kept as nodes so going back to the cards puts them back as they were
  function nodes(el) { return Array.prototype.map.call(el.childNodes, function (n) { return n.cloneNode(true); }); }
  function put(el, ns) { el.replaceChildren.apply(el, ns.map(function (n) { return n.cloneNode(true); })); }
  var h1Nodes = nodes(h1), ledeNodes = nodes(lede);
  var LATER = ['ask', 'code', 'done', 'no', 'gone'], shown = 'pick';   // the /add page's later steps: each names its title (data-h) and line (data-l)
  function view(which) {
    if (pick) pick.hidden = which !== 'pick'; wa.hidden = which !== 'wa'; if ($('tg')) $('tg').hidden = which !== 'tg';
    LATER.forEach(function (id) { if ($(id)) $(id).hidden = which !== id; });
    shown = which;
    document.body.classList.toggle('guide-open', which === 'wa');
    if (which === 'pick') { put(h1, h1Nodes); put(lede, ledeNodes); lede.className = 'lede'; stop(); }
    if (LATER.indexOf(which) >= 0) { h1.textContent = $(which).getAttribute('data-h'); lede.textContent = $(which).getAttribute('data-l') || ''; lede.className = 'lede'; stop(); }
    if (which === 'tg') { h1.textContent = 'Finish in Telegram'; lede.textContent = ''; }
    if (which === 'wa') { h1.textContent = 'Connect WhatsApp'; lede.textContent = ''; fit(); go(0, true); }
  }
  var busy = false;
  function choose(card, which, icon) {   // the cord plugs into the card first, then the page moves on
    if (busy) return; busy = true;
    var C = window.SBCords, done = function () { morph(which); if (C) C.rise(icon); setTimeout(function () { busy = false; }, 500); };
    if (C) C.choose(card).then(done); else done();
  }
  if ($('wa-pick')) $('wa-pick').addEventListener('click', function () { choose($('wa-pick'), 'wa', '/assets/whatsapp.svg'); });
  if ($('tg-pick')) $('tg-pick').addEventListener('click', function () { choose($('tg-pick'), 'tg', '/assets/telegram.svg'); });
  document.querySelectorAll('[data-back]').forEach(function (b) { b.addEventListener('click', function () {
    if (busy) return; busy = true; morph('pick'); if (window.SBCords) window.SBCords.back(); setTimeout(function () { busy = false; }, 600); }); });

  // switching views: the old content fades out, the card morphs to its new size, the new content fades in
  var main = document.querySelector('main');
  function parts() { return [h1, lede].concat([pick, wa, $('tg')].concat(LATER.map($)).filter(function (e) { return e && !e.hidden; })); }
  function fade(els, a, b, ms, rise) {
    return Promise.all(els.map(function (e) {
      var an = e.animate([{ opacity: a, transform: rise ? 'translateY(10px)' : 'none' }, { opacity: b, transform: 'none' }],
        { duration: reduce ? 0 : ms, easing: 'cubic-bezier(.2,.8,.2,1)', fill: 'both' });
      return an.finished.then(function () { return an; });
    }));
  }
  // linked: the guide steps aside, the card shrinks back, and the board appears to patch Claude through to WhatsApp
  window.SBGuide = { linked: function (head, line) {   // head, line (text): what the card says then; with neither line nor
    // the page's own (template #wa-done, /whatsapp), it's "Taking you back to <agent>…"
    if (wa.hidden) return false;
    stop(); var r0 = main.getBoundingClientRect();
    fade([wa], 1, 0, 220).then(function (an) {
      wa.hidden = true; an.forEach(function (a) { a.cancel(); });
      document.body.classList.remove('guide-open'); document.body.classList.add('linked'); h1.textContent = head || 'You\u2019re connected';
      if (line) lede.textContent = line;
      else if ($('wa-done')) put(lede, nodes($('wa-done').content));
      else lede.textContent = 'Taking you back to ' + AGENT + '\u2026';
      var r1 = main.getBoundingClientRect();
      main.animate([{ width: r0.width + 'px', height: r0.height + 'px' }, { width: r1.width + 'px', height: r1.height + 'px' }],
        { duration: reduce ? 0 : 520, easing: 'cubic-bezier(.25,.8,.25,1)' });
      setTimeout(function () { if (window.SBCords) window.SBCords.finale(); }, reduce ? 0 : 420);
    });
    return true;
  },
  show: function (which) {   // the /add page moves on (signin.js): false while a switch is still under way, to try again
    if (shown === which) return true;
    if (busy || !$(which)) return false;
    busy = true; morph(which); setTimeout(function () { busy = false; }, 600); return true;
  },
  page: function () { return wpage; } };   // the key's page, once a key went in

  function morph(which) {
    var r0 = main.getBoundingClientRect();
    fade(parts(), 1, 0, 150).then(function (anims) {
      view(which); anims.forEach(function (an) { an.cancel(); });
      var incoming = parts(); incoming.forEach(function (e) { e.style.opacity = 0; });
      var r1 = main.getBoundingClientRect();
      main.animate([{ width: r0.width + 'px', height: r0.height + 'px' }, { width: r1.width + 'px', height: r1.height + 'px' }],
        { duration: reduce ? 0 : 480, easing: 'cubic-bezier(.25,.8,.25,1)' });
      setTimeout(function () {
        fade(incoming, 0, 1, 320, true).then(function (an) { incoming.forEach(function (e) { e.style.opacity = ''; }); an.forEach(function (x) { x.cancel(); }); });
      }, reduce ? 0 : 170);
    });
  }

  // the guide fits the window: the phone scales down so nothing needs scrolling (stacked on narrow screens, it just shrinks a bit)
  function fit() {
    var box = $('phone-fit'), ph = $('phone'); if (wa.hidden) return;
    var s = 1;
    if (window.innerWidth >= 720) {   // the phone may be as tall as the room left under the title
      var top = box.getBoundingClientRect().top + window.scrollY;
      s = (window.innerHeight - top - 50) / 508;
    } else s = window.innerWidth < 360 ? 0.4 : 0.46;
    s = Math.max(0.6, Math.min(1, s));
    ph.style.transform = 'scale(' + s.toFixed(3) + ')'; box.style.width = (248 * s) + 'px'; box.style.height = (508 * s) + 'px';
  }
  window.addEventListener('resize', fit);

  // ---------------------------------------------------------------- the phone
  var I = {   // small line icons, 24-unit boxes
    link: 'M4 6h16v10H4zM2 19h20', key: 'M15 7a4 4 0 1 0-3.9 5L4 19v2h3v-2h2v-2h2l1.1-1.1A4 4 0 0 0 15 7z', lock: 'M6 11h12v10H6zM8 11V7a4 4 0 0 1 8 0v4',
    chat: 'M4 5h16v11H9l-5 4z', art: 'M12 3a9 9 0 1 0 0 18c1.5 0 2-1 2-2s-1-2 0-3 4 0 5-2a9 9 0 0 0-7-11z', bell: 'M6 16V11a6 6 0 0 1 12 0v5l2 2H4zM10 21h4',
    bot: 'M5 8h14v11H5zM12 4v4M9 13h.01M15 13h.01', data: 'M7 4v16M3 8l4-4 4 4M17 20V4M13 16l4 4 4-4', shield: 'M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z',
    help: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM9.5 9a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .9-1 1.7M12 17h.01', heart: 'M12 20s-8-5-8-11a4 4 0 0 1 8-1 4 4 0 0 1 8 1c0 6-8 11-8 11z',
    pen: 'M4 20l4-1 11-11-3-3L5 16zM14 6l3 3', back: 'M15 5l-7 7 7 7', plus: 'M12 5v14M5 12h14', cam: 'M4 8h4l2-2h4l2 2h4v11H4zM12 16a3 3 0 1 0 0-6 3 3 0 0 0 0 6z',
    mic: 'M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3zM6 11a6 6 0 0 0 12 0M12 17v4', x: 'M6 6l12 12M18 6L6 18', send: 'M4 12l16-8-6 16-2-7z'
  };
  function ic(n) { return '<svg viewBox="0 0 24 24" class="ic"><path d="' + I[n] + '"/></svg>'; }
  function row(icon, label, cls) { return '<div class="row' + (cls ? ' ' + cls : '') + '">' + ic(icon) + '<span>' + label + '</span><i class="chev">›</i></div>'; }
  var WELCOME = A + ' was added successfully. To start chatting with your agent, use this API key to connect it to WhatsApp.<br><br>This key gives full control of ' + A + '. Keep it safe and don\'t share it with others.';
  var phone = $('phone');
  phone.innerHTML =
    '<div class="bar"><span>9:41</span><i class="island"></i><span class="sig"><b></b><b></b><b></b><b></b><em></em></span></div>' +
    '<div class="prog"><i></i><i></i><i></i><i></i></div>' +
    '<div class="screen">' +
      '<section class="scr" data-s="settings"><h6>Settings</h6>' +
        '<div class="grp">' + row('link', 'Linked devices') + '</div>' +
        '<div class="grp">' + row('key', 'Account') + row('lock', 'Privacy') + row('chat', 'Chats') + row('art', 'Appearance') + row('bell', 'Notifications') +
          row('bot', 'Agents', 'agents') + row('data', 'Storage and data') + row('shield', 'Parental controls') + '</div>' +
        '<div class="grp">' + row('help', 'Help and feedback') + row('heart', 'Invite a friend') + '</div>' +
        '<nav class="tabs"><i></i><i></i><i></i><i></i><i class="me"></i></nav></section>' +
      '<section class="scr" data-s="agents"><header>' + ic('back') + '<h6>Agents</h6></header>' +
        '<div class="grp"><div class="row add">' + ic('plus') + '<span>Add agent</span></div></div>' +
        '<p class="note">Chat with AI agents you connect, right in WhatsApp.</p></section>' +
      '<section class="sheet" data-s="intro"><i class="grab"></i><span class="close">' + ic('x') + '</span>' +
        '<div class="art"><b class="b1"><i></i><i></i></b><b class="b2"></b><em>✦</em></div>' +
        '<h5>Connect your own agents</h5>' +
        '<div class="li">' + ic('chat') + '<p><b>Chat directly in WhatsApp</b>Connect your agents using an API key.</p></div>' +
        '<div class="li">' + ic('pen') + '<p><b>Customize your agents</b>Choose a name and profile photo.</p></div>' +
        '<div class="li">' + ic('shield') + '<p><b>You\'re in control</b>Agents only read what you share in their chat.</p></div>' +
        '<div class="cta on">Continue</div></section>' +
      '<section class="scr" data-s="name"><header>' + ic('back') + '<h6>Add agent</h6></header>' +
        '<div class="av"><img src="' + esc(avatar) + '" alt=""></div><p class="edit">Edit</p>' +
        '<label>Name</label><div class="field"><span class="typed"></span><i class="caret"></i></div>' +
        '<p class="note">WhatsApp will generate an API key for this agent.</p><div class="cta">Continue</div></section>' +
      '<section class="scr chat" data-s="chat"><header>' + ic('back') + '<span class="mini"><img src="' + esc(avatar) + '" alt=""></span><p><b>' + A + '</b>Agent</p></header>' +
        '<div class="msgs"><span class="day">Today</span><div class="sys">Messages in this chat are sent through a secure Meta service.</div>' +
          '<div class="in welcome"><p>' + WELCOME + '<time>4:31 PM</time></p><div class="act viewkey">View API key</div><div class="act">Learn more</div></div>' +
          '<div class="out hi"><p>hi<time>4:38 PM <i class="ticks">✓✓</i></time></p></div>' +
          '<div class="in dots"><p><i></i><i></i><i></i></p></div>' +
          '<div class="in reply"><p>✅ ' + A + ' is connected to this agent. Go back to ' + A + ' to finish the setup.<time>4:38 PM</time></p></div></div>' +
        '<footer>' + ic('plus') + '<div class="box"><span class="typed"></span><i class="caret"></i></div><span class="tools">' + ic('cam') + ic('mic') + '</span><b class="sendb">' + ic('send') + '</b></footer>' +
        '<section class="sheet key" data-s="key"><i class="grab"></i><h5>API key</h5><div class="keyv">wa-ag-3f9c<span>••••••••••••</span>7d1e</div>' +
          '<p class="note">Keep it safe and don\'t share it with others.</p><div class="cta on copy">Copy</div></section>' +
        '<div class="toast">Copied</div></section>' +
    '</div><i class="tap"></i><i class="home"></i>';
  var S = function (s) { return phone.querySelector('[data-s="' + s + '"]'); }, Q = function (q) { return phone.querySelector(q); };

  // ---------------------------------------------------------------- a tiny timeline: each step is a script of awaited moves
  var run = 0;
  function stop() { run++; }
  function wait(ms, my) { return new Promise(function (ok, no) { setTimeout(function () { my === run ? ok() : no('stop'); }, reduce ? 0 : ms); }); }
  function only(name) {   // the base screen; sheets and pushes come and go on top
    phone.classList.add('snap');
    phone.querySelectorAll('.scr,.sheet').forEach(function (e) { e.classList.remove('cur', 'under', 'up'); });
    S(name).classList.add('cur'); void phone.offsetWidth; phone.classList.remove('snap');
  }
  function push(from, to) { S(from).classList.add('under'); S(from).classList.remove('cur'); S(to).classList.add('cur'); }
  function tap(el, my) {
    var t = Q('.tap'), r = el.getBoundingClientRect(), p = phone.getBoundingClientRect(), z = phone.offsetWidth / p.width || 1;
    t.style.left = ((r.left - p.left + r.width / 2) * z) + 'px'; t.style.top = ((r.top - p.top + r.height / 2) * z) + 'px';
    t.classList.remove('go'); void t.offsetWidth; t.classList.add('go'); el.classList.add('pressed');
    return wait(260, my).then(function () { el.classList.remove('pressed'); return wait(160, my); });
  }
  function type(el, text, my) {
    el.textContent = ''; var i = 0;
    if (reduce) { el.textContent = text; return Promise.resolve(); }
    return (function next() { if (i >= text.length) return Promise.resolve(); el.textContent += text[i++]; return wait(70 + Math.random() * 70, my).then(next); })();
  }
  function prog(n, ms) {
    phone.querySelectorAll('.prog i').forEach(function (b, i) {
      b.style.transition = 'none'; b.style.setProperty('--f', i < n ? 1 : 0); void b.offsetWidth;
      if (i === n) { b.style.transition = 'background-size ' + (reduce ? 0 : ms) + 'ms linear'; b.style.setProperty('--f', 1); }
    });
  }
  function chatReset() {
    var c = S('chat'); c.classList.remove('sent', 'typing', 'answered', 'copied');
    c.querySelector('footer .typed').textContent = ''; S('key').classList.remove('up');
  }

  var SCRIPTS = [
    function (my) {   // Settings → Agents → Add agent → Continue → name it → Continue
      prog(0, 9800); only('settings'); S('name').querySelector('.typed').textContent = ''; S('name').querySelector('.cta').classList.remove('on'); chatReset();
      return wait(900, my).then(function () { return tap(Q('.agents'), my); })
        .then(function () { push('settings', 'agents'); return wait(900, my); })
        .then(function () { return tap(Q('.add'), my); })
        .then(function () { S('intro').classList.add('up'); return wait(1700, my); })
        .then(function () { return tap(S('intro').querySelector('.cta'), my); })
        .then(function () { S('intro').classList.remove('up'); push('agents', 'name'); return wait(700, my); })
        .then(function () { return type(S('name').querySelector('.typed'), AGENT, my); })
        .then(function () { S('name').querySelector('.cta').classList.add('on'); return wait(600, my); })
        .then(function () { return tap(S('name').querySelector('.cta'), my); })
        .then(function () { push('name', 'chat'); return wait(1400, my); });
    },
    function (my) {   // the agent's chat → View API key → Copy
      prog(1, 4600); only('chat'); chatReset();
      return wait(1000, my).then(function () { return tap(Q('.viewkey'), my); })
        .then(function () { S('key').classList.add('up'); return wait(1100, my); })
        .then(function () { return tap(Q('.copy'), my); })
        .then(function () { S('chat').classList.add('copied'); return wait(1600, my); });
    },
    function (my) {   // the key leaves the phone for the field on this page
      prog(2, 2600); only('chat'); chatReset(); S('key').classList.add('up'); S('chat').classList.add('copied');
      return wait(500, my).then(function () { return fly(Q('.keyv'), $('wa-k'), my); }).then(function () { return wait(1400, my); });
    },
    function (my) {   // say hi; the agent answers
      prog(3, 6200); only('chat'); chatReset();
      var box = S('chat').querySelector('footer .typed');
      return wait(700, my).then(function () { return tap(S('chat').querySelector('footer .box'), my); })
        .then(function () { return type(box, 'hi', my); })
        .then(function () { return wait(300, my); })
        .then(function () { return tap(Q('.sendb'), my); })
        .then(function () { box.textContent = ''; S('chat').classList.add('sent'); return wait(900, my); })
        .then(function () { S('chat').classList.add('typing'); return wait(1400, my); })
        .then(function () { S('chat').classList.remove('typing'); S('chat').classList.add('answered'); return wait(2600, my); });
    }
  ];
  function fly(from, to, my) {   // a key chip lifts off the sheet and lands in the page's field (page coordinates, so scrolling can't drag it)
    if (reduce || !to || window.innerWidth < 720) { to && to.classList.add('want'); return Promise.resolve(); }
    var a = from.getBoundingClientRect(), b = to.getBoundingClientRect(), chip = document.createElement('div');
    chip.className = 'keychip'; chip.innerHTML = '<svg viewBox="0 0 24 24" class="ic"><path d="' + I.key + '"/></svg>wa-ag-3f9c••••7d1e';
    chip.style.left = (a.left + window.scrollX) + 'px'; chip.style.top = (a.top + window.scrollY) + 'px'; document.body.appendChild(chip);
    var dx = b.left + 10 - a.left, dy = b.top + (b.height - chip.offsetHeight) / 2 - a.top;
    to.classList.add('landing');
    var anim = chip.animate([{ transform: 'translate(0,0) scale(.9)', opacity: 0 }, { transform: 'translate(' + dx * 0.25 + 'px,' + (dy * 0.25 - 40) + 'px) scale(1.05)', opacity: 1, offset: .3 },
      { transform: 'translate(' + dx + 'px,' + dy + 'px) scale(1)', opacity: 1, offset: .8 }, { transform: 'translate(' + dx + 'px,' + dy + 'px) scale(.92)', opacity: 0 }],
      { duration: 1500, easing: 'cubic-bezier(.45,0,.2,1)' });
    return new Promise(function (ok, no) {
      anim.onfinish = function () { chip.remove(); to.classList.remove('want', 'landing'); void to.offsetWidth; to.classList.add('want'); my === run ? ok() : no('stop'); };
    });
  }

  // ---------------------------------------------------------------- the steps
  var steps = [].slice.call(document.querySelectorAll('#wa-steps li')), cur = 0, keyIn = false;
  function go(n, auto) {
    cur = n; var my = ++run;
    steps.forEach(function (li, i) { li.classList.toggle('on', i === n); li.classList.toggle('done', i < n || (i === 2 && keyIn)); });
    var last = n === 3 || (n === 2 && !keyIn);   // the step that waits on the person loops
    (function play() {
      SCRIPTS[n](my).then(function () {
        if (my !== run) return;
        if (auto && n < 2) return go(n + 1, true);
        if (last && !reduce) return play();
      }).catch(function () {});
    })();
    if (n === 2 && !auto) setTimeout(function () { $('wa-k').focus({ preventScroll: true }); }, 50);
  }
  steps.forEach(function (li, i) {   // anywhere on a step takes you back to it (but typing in the key field doesn't)
    li.addEventListener('click', function (e) { if (e.target.closest('form, a') || i === cur) return; go(i); });
  });
  if (!pick) setTimeout(function () { view('wa'); }, 0);   // the guide is the page: open from the start
  if ($('to-tg')) $('to-tg').addEventListener('click', function (e) { e.preventDefault(); if ($('tg-pick')) $('tg-pick').click(); });
  $('wa-k').addEventListener('input', function () { $('wa-k').classList.remove('want', 'bad'); if (st.classList.contains('bad')) status(''); });

  // ---------------------------------------------------------------- the key
  var wpage = null, st = $('wa-s');
  function status(t, c) { st.textContent = t; st.className = 'note ' + (c || ''); }
  $('wa-f').addEventListener('submit', async function (e) {
    e.preventDefault(); if (!$('wa-k').value.trim()) return $('wa-k').focus();
    if (cur !== 2) go(2, true);   // the key is in: this is step 3 now (and on a phone, step 1 folds away)
    status('Checking the key…');
    try {
      var r = await fetch('/whatsapp/key', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ key: $('wa-k').value.trim(), login: SB.add ? { add: SB.add } : SB.nonce ? { nonce: SB.nonce, page: SB.page } : undefined }) }), j = await r.json();
    } catch (err) { return status('Couldn\'t reach Switchboard. Try again.', 'bad'); }
    if (!r.ok) return $('wa-k').classList.add('bad'), status(r.status === 400 ? 'That key didn\u2019t work. Copy it again.' : r.status === 503 ? 'Can\u2019t reach WhatsApp right now. Try again in a minute.' : (j.error || 'Something went wrong.'), 'bad');
    $('wa-k').value = ''; wpage = j.page; keyIn = true; $('wa-f').hidden = true;
    if (j.status === 'waiting') { status('Key accepted.', 'ok'); go(3); }
    else if (SB.wa && finish(j.status)) return;
    else status(j.status === 'other_agent' ? 'That agent already answers another AI. Add a new agent for this one.' : 'Connecting…', j.status === 'other_agent' ? 'bad' : 'ok');
  });
  // the WhatsApp page (/whatsapp, SB.wa): the agent answered the hi, so it's connected (or a known agent got its new key);
  // for an agent's /add request, the code comes next, on the /add page
  function finish(st) {
    if (st === 'code') { location.href = '/add?r=' + encodeURIComponent(SB.add) + '&p=' + encodeURIComponent(wpage); return true; }
    if (st !== 'connected' && st !== 'updated') return false;
    wpage = null; status('Connected.', 'ok');
    var d = $('wa-done');
    if (st === 'updated') window.SBGuide.linked('Key updated', 'The agent\u2019s new key is saved. It\u2019s answering again.');
    else window.SBGuide.linked(d ? d.getAttribute('data-h') : null, null);
    return true;
  }
  setInterval(async function () {
    if (!wpage) return;
    try { var j = await (await fetch('/whatsapp/poll?page=' + encodeURIComponent(wpage))).json(); } catch (e) { return; }
    if (SB.wa && finish(j.status)) return;
    if (j.status === 'invalid' || j.status === 'expired' || j.status === 'error' || j.status === 'other_agent') {
      wpage = null; keyIn = false; $('wa-f').hidden = false;
      status(j.status === 'other_agent' ? 'That agent already answers another AI. Add a new agent for this one.'
        : j.status === 'invalid' ? 'That key stopped working. Copy it again.' : 'That took too long. Paste the key again.', 'bad');
      go(2);
    }
  }, 2000);
})();
