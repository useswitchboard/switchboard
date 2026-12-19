/* The wordmark at the bottom of every page (the server's pages, static/signin.css): the website's footer, small. Each
   letter gets a jack in its natural spot, cords patch letter to letter and hang below; they plug in one by one, and
   light up when the page says so (SBMark.power: the sign-in's board lit up, or an error page's plug went in). */
(function () {
  var NS = 'http://www.w3.org/2000/svg', reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  function el(n, a, parent) { var e = document.createElementNS(NS, n); for (var k in a) e.setAttribute(k, a[k]); if (parent) parent.appendChild(e); return e; }
  function hit(j) { if (!j.ring) return; j.ring.classList.remove('hit'); void j.ring.getBBox(); j.ring.classList.add('hit'); }
  // the wordmark at the bottom: the website's footer, small. Each letter gets a jack in its natural spot,
  // cords patch letter to letter and hang below; they plug in one by one, and light up after the board does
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
    window.SBMark = { power: function (on) { a.classList.toggle('on', on !== false); } };   // on: false puts it out again
    (document.fonts && document.fonts.ready ? document.fonts.ready : Promise.resolve()).then(build);
  })();

})();
