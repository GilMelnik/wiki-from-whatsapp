/* The pages' script: the light/dark switch, the reference marks, the search, where the reader is
   in the page, old dates, the explanations of hard words and the menu on a browser without popovers. The words
   it shows come from the page (config.json, `site.reader`), except the search's. */
(() => {
  // theme and references: kept per browser, applied before first paint by the script in <head>
  const html = document.documentElement;
  const keep = (k, v) => { try { localStorage.setItem(k, v); } catch {} };
  const sync = () => {
    html.toggleAttribute('data-dark', html.dataset.theme ? html.dataset.theme === 'dark' : matchMedia('(prefers-color-scheme:dark)').matches);
    document.querySelector('.theme').setAttribute('aria-pressed', html.hasAttribute('data-dark'));
    document.querySelectorAll('.refsw').forEach(b => b.setAttribute('aria-pressed', html.classList.contains('refs')));
  };
  document.addEventListener('click', e => {
    if (e.target.closest('.theme')) { html.dataset.theme = html.hasAttribute('data-dark') ? 'light' : 'dark'; keep('theme', html.dataset.theme); sync(); }
    if (e.target.closest('.refsw')) { keep(document.body.dataset.refsKey, html.classList.toggle('refs') ? '1' : '0'); sync(); }
  });
  matchMedia('(prefers-color-scheme:dark)').addEventListener('change', sync);
  new MutationObserver(sync).observe(html, { attributeFilter: ['data-theme'] });
  addEventListener('hashchange', () => { const s = document.getElementById(location.hash.slice(1)); if (s?.matches('.stage')) s.open = true; });
  const root = document.body.dataset.root, body = document.body;
  const closeSearch = () => { body.classList.remove('searching'); document.querySelector('.sbtn')?.setAttribute('aria-expanded', 'false'); document.querySelectorAll('.hits').forEach(h => h.hidden = true); };
  document.addEventListener('pointerdown', e => { if (!body.classList.contains('searching')) document.querySelectorAll('.find').forEach(f => { if (!f.contains(e.target)) f.querySelector('.hits').hidden = true; }); });
  document.addEventListener('click', e => {
    const chip = e.target.closest('[data-q]'), sb = e.target.closest('.sbtn');
    if (chip) { const i = document.querySelector('#q'); i.value = chip.dataset.q; i.focus(); i.dispatchEvent(new Event('input')); }
    if (sb) { const on = body.classList.toggle('searching'); sb.setAttribute('aria-expanded', on); if (on) document.querySelector('.hfind input').focus(); else closeSearch(); }
    if (e.target.closest('.toc a') && matchMedia('(max-width:900px)').matches) e.target.closest('.toc').open = false;
  });
  document.addEventListener('keydown', e => {
    if (e.key === '/' && !e.target.closest('input,textarea,select,[contenteditable]')) { const i = [...document.querySelectorAll('.find input')].find(i => i.offsetParent); if (i) { e.preventDefault(); i.focus(); i.select(); } }
    if (e.key === 'Escape' && body.classList.contains('searching')) { closeSearch(); document.querySelector('.sbtn').focus(); }
  });

  // ---- search: page and section titles load first (small), the full text right after
  let data, loading, active;
  const FIN = { ך: 'כ', ם: 'מ', ן: 'נ', ף: 'פ', ץ: 'צ' };
  const norm = s => s.toLowerCase().replace(/[״”“"׳’'`]/g, '').replace(/[\u0591-\u05c7]/g, '').replace(/[ךםןףץ]/g, c => FIN[c]).replace(/[-–/]/g, ' ');
  const STOP = new Set('כמה איך זה של את מה עם על לא האם יש אני אנחנו או גם כל מתי איפה צריך אפשר עולה לוקח זמן'.split(' ').map(norm));
  const SAME = Object.fromEntries(Object.entries({ ויזה: ['esta', 'אשרה'], פספורט: ['דרכון'], ביהח: ['בית חולים'], מאטץ: ['מאץ'], התאמה: ['מאץ'], סוכנות: ['סוכנויות'], מחיר: ['עלות', 'עלויות'], מחירים: ['עלויות'], פורמולה: ['תמל'], אוכל: ['האכלה', 'תמל'], חלב: ['תמל'], רקמות: ['dna'], dna: ['רקמות'], קפריסין: ['cyprus'], נאמנות: ['escrow'], סוציאל: ['ssn'], עוד: ['עורך דין', 'עורכי דין'], טיסה: ['טיסות'], מלון: ['לינה'], חיסון: ['חיסונים'] }).map(([k, v]) => [norm(k), v.map(norm)]));
  const script = (src, ok, no) => { const s = document.createElement('script'); s.src = root + 'search/' + src; s.onload = ok; s.onerror = no; document.head.append(s); };
  const load = () => loading ||= new Promise((ok, no) => script('titles.js', () => {
    data = window.WIKI.map(p => ({ ...p, nt: norm(p.t), nd: norm(p.d), s: p.s.map(([t, id]) => ({ t, id, x: '', nt: norm(t), nx: '' })) })); ok();
    script('text.js', () => { window.WIKITEXT.forEach((xs, k) => xs.forEach((x, j) => { const s = data[k].s[j]; s.x = x; s.nx = norm(x); })); active?.(); }, () => {});
  }, () => { loading = null; no(); }));
  const esc = s => s.replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const terms = q => {
    let w = norm(q).split(/[\s?,.!:]+/).filter(x => x.length > 1);
    const k = w.filter(x => !STOP.has(x)); if (k.length) w = k;
    return w.map(x => [x, ...(x.length > 3 && /^[והבלמשכ]/.test(x) ? ['^' + x.slice(1)] : []), ...(SAME[x] || [])]);
  };
  // a pattern that finds a normalised word in the page's own spelling (final letters, quote marks)
  const CLS = { כ: '[כך]', מ: '[מם]', נ: '[נן]', פ: '[פף]', צ: '[צץ]' };
  const pattern = ts => ts.flat().sort((a, b) => b.length - a.length).map(w => (w[0] === '^' ? EDGE : START) + [...w.replace('^', '')].map(c => c === ' ' ? '[\\s-]+' : CLS[c] || q(c)).join('[״”“"׳’\']?')).join('|');
  const marked = (x, re) => re ? esc(x).replace(re, '<mark>$&</mark>') : esc(x);
  const snippet = (x, re) => {
    if (!x) return '';
    const i = re ? x.search(re) : -1; let a = Math.max(0, i - 50); if (a) a = x.indexOf(' ', a) + 1;
    return (a ? '… ' : '') + marked(x.slice(a, a + 150), re) + ' …';
  };
  // a word counts when it starts a word in the text, alone or after Hebrew prefix letters: ויזה finds לוויזה, not אריזה
  const q = w => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  let EDGE = '(?<![א-תa-z0-9])', START = EDGE + '[והבלמשכ]{0,2}'; try { new RegExp(START); } catch { EDGE = START = ''; }
  const has = (s, alts) => alts.some(a => a.test(s));
  const bind = form => {
    if (form.dataset.on) return; form.dataset.on = 1;
    const input = form.querySelector('input'), box = form.querySelector('.hits'), live = form.querySelector('.live');
    const run = () => {
      active = run;
      const ws = terms(input.value), ts = ws.map(t => t.map(a => new RegExp(a[0] === '^' ? EDGE + q(a.slice(1)) : START + q(a)))); if (!data || !ts.length) { box.hidden = true; live.textContent = ''; return; }
      const whole = norm(input.value).trim(), res = [];
      for (const p of data) {
        const pt = ts.filter(t => has(p.nt, t)).length, pd = ts.filter(t => has(p.nd, t)).length;
        if (ts.every(t => has(p.nt + ' ' + p.nd, t))) res.push({ n: (p.i < 0 ? 30 : 60) * pt + 12 * pd + (p.nt.includes(whole) ? 40 : 0), u: p.u, b: p.t, x: p.d, i: p.i });
        let best;
        for (const s of p.s) {
          if (!ts.every(t => has(s.nt + ' ' + s.nx + ' ' + p.nt, t))) continue;
          const st = ts.filter(t => has(s.nt, t)).length, sx = ts.filter(t => has(s.nx, t)).length;
          if (!st && !sx) continue;
          const n = 45 * st + 14 * pt + 8 * sx + (s.nt.includes(whole) ? 30 : s.nx.includes(whole) ? 10 : 0);
          if (!best || n > best.n) best = { n, u: p.u + '#' + s.id, b: s.t, x: s.x, p: p.t, i: p.i };
        }
        if (best) res.push(best);
      }
      res.sort((a, b) => b.n - a.n); const top = res.slice(0, 12), pat = pattern(ws), re = pat && new RegExp(pat, 'gi');
      try { sessionStorage.setItem('hl', pat); } catch {}
      box.innerHTML = top.length ? `<div class="n">${top.length === res.length ? top.length : `${top.length} מתוך ${res.length}`} תוצאות</div>` + top.map(r => `<a href="${root + r.u}" style="--c:var(--${r.i < 0 ? 'line' : 'c' + (r.i % 6 + 1)})"><b>${marked(r.b, re)}</b>${r.p ? `<small class="in">${esc(r.p)}</small>` : ''}<small>${snippet(r.x, re)}</small></a>`).join('') : '<p>לא נמצאו תוצאות. נסו מילה אחת, למשל ״דרכון״ או ״ביטוח״.</p>';
      box.hidden = false; box.scrollTop = 0; live.textContent = top.length ? `${top.length} תוצאות` : 'לא נמצאו תוצאות';
    };
    input.addEventListener('focus', () => load().then(run, () => {}));
    input.addEventListener('input', () => load().then(run, () => { box.innerHTML = '<p>החיפוש לא נטען. רעננו את הדף ונסו שוב.</p>'; box.hidden = false; }));
    form.addEventListener('submit', e => { e.preventDefault(); box.querySelector('a')?.click(); });
    form.addEventListener('keydown', e => {
      const l = [input, ...box.querySelectorAll('a')], i = l.indexOf(document.activeElement);
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { if (box.hidden) return; e.preventDefault(); l[Math.min(l.length - 1, Math.max(0, i + (e.key === 'ArrowDown' ? 1 : -1)))].focus(); }
      if (e.key === 'Escape') { input.focus(); box.hidden = true; }
    });
    form.addEventListener('focusout', e => { if (e.relatedTarget && !form.contains(e.relatedTarget) && !body.classList.contains('searching')) box.hidden = true; });
    box.addEventListener('click', e => { if (e.target.closest('a')) setTimeout(closeSearch); });
  };
  // arriving from a search result: mark the searched words in the section the reader landed on
  const highlight = () => {
    let pat; try { pat = sessionStorage.getItem('hl'); sessionStorage.removeItem('hl'); } catch {}
    const h = location.hash ? document.getElementById(decodeURIComponent(location.hash.slice(1))) : null;
    if (!pat || !h?.matches('.body :is(h2,h3,h4,h5,h6)')) return;
    const re = new RegExp(pat, 'gi'), lvl = +h.tagName[1]; let n = 0;
    for (let el = h.nextElementSibling; el && !(/^H\d$/.test(el.tagName) && +el.tagName[1] <= lvl) && n < 40; el = el.nextElementSibling) {
      const w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT), nodes = []; while (w.nextNode()) nodes.push(w.currentNode);
      for (const t of nodes) {
        if (t.parentElement.closest('.d,sup,mark')) continue;
        re.lastIndex = 0; if (!re.test(t.data)) continue;
        const span = document.createElement('span'); span.innerHTML = marked(t.data, re); t.replaceWith(...span.childNodes); n++;
      }
    }
  };

  // ---- where the reader is: the section named in the page's contents list, and a progress line
  let heads = [], links = [], cur, tick;
  const spy = () => {
    tick = 0;
    const max = document.documentElement.scrollHeight - innerHeight;
    html.style.setProperty('--p', heads.length && max > 0 ? Math.min(1, scrollY / max).toFixed(3) : 0);
    if (!heads.length) return;
    const line = matchMedia('(max-width:900px)').matches ? 150 : 130; let k = -1;
    heads.forEach((h, j) => { if (h.getBoundingClientRect().top < line) k = j; });
    links.forEach((a, j) => { a.classList.toggle('on', j === k); if (j === k) a.setAttribute('aria-current', 'true'); else a.removeAttribute('aria-current'); });
    if (cur) cur.textContent = k < 0 ? '' : links[k].firstElementChild.textContent;
  };
  addEventListener('scroll', () => { tick ||= requestAnimationFrame(spy); }, { passive: true });
  addEventListener('resize', () => { tick ||= requestAnimationFrame(spy); });

  // ---- dates more than data-old-months ago are marked, by today's date
  const old = () => {
    const now = new Date(), limit = now.getFullYear() * 12 + now.getMonth() - body.dataset.oldMonths;
    document.querySelectorAll('[data-m]').forEach(d => { const [y, m] = d.dataset.m.split('-'); d.classList.toggle('old', y * 12 + +m - 1 < limit); });
  };

  // ---- hard words: a card beside the word for a mouse or the keyboard, a sheet from the bottom for a finger
  const tip = document.querySelector('#tip'), sheet = document.querySelector('#sheet'); let word, wait, finger;
  const hideTip = () => { clearTimeout(wait); if (word) word.removeAttribute('aria-describedby'); word = null; tip.hidden = true; };
  const showTip = a => {
    if (word === a) return clearTimeout(wait);
    hideTip(); word = a; tip.textContent = a.dataset.tip; tip.hidden = false; a.setAttribute('aria-describedby', 'tip');
    const w = a.getClientRects()[0], t = tip.getBoundingClientRect(), above = w.top - t.height - 10;
    tip.style.left = Math.min(innerWidth - t.width - 12, Math.max(12, w.left + w.width / 2 - t.width / 2)) + 'px';
    tip.style.top = (above > 70 ? above : w.bottom + 10) + 'px';
  };
  const later = () => { clearTimeout(wait); wait = setTimeout(hideTip, 250); };
  document.addEventListener('pointerover', e => {
    if (e.pointerType === 'touch') return;
    const a = e.target.closest('.term');
    if (a) { clearTimeout(wait); if (word === a) return; wait = setTimeout(showTip, word ? 0 : 120, a); } else if (e.target.closest('#tip')) clearTimeout(wait); else if (word) later(); else clearTimeout(wait);
  });
  document.addEventListener('focusin', e => { const a = e.target.closest('.term'); if (a?.matches(':focus-visible')) showTip(a); else if (word) hideTip(); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') hideTip(); });
  addEventListener('scroll', () => { if (word) hideTip(); }, { passive: true });
  document.addEventListener('pointerdown', e => { finger = e.pointerType === 'touch'; }, true);
  document.addEventListener('keydown', () => { finger = false; }, true);
  document.addEventListener('click', e => {
    const a = e.target.closest('.term');
    if (a && finger && !e.metaKey && !e.ctrlKey) {
      e.preventDefault(); hideTip();
      sheet.querySelector('h2').textContent = a.dataset.term; sheet.querySelector('p').textContent = a.dataset.tip;
      sheet.querySelector('.go').href = a.href; sheet.showModal();
    } else if (e.target === sheet || e.target.closest('.shut, .sheet .go')) sheet.close();
  });

  // ---- a browser without popovers: the menu's buttons open and close it (style.css keeps it closed until then)
  if (!('popover' in HTMLElement.prototype)) {
    const menu = document.getElementById('topics'), shut = () => menu.classList.remove('open');
    document.addEventListener('click', e => {
      const b = e.target.closest('[popovertarget=topics]');
      if (b) menu.classList.toggle('open', b.getAttribute('popovertargetaction') !== 'hide' && !menu.classList.contains('open'));
      else if (!e.target.closest('#topics')) shut();
    });
    document.addEventListener('keydown', e => { if (e.key === 'Escape') shut(); });
  }

  const init = () => {
  sync();
  // remember which stage the reader opened last
  const stages = [...document.querySelectorAll('.stage')];
  if (stages.length) {
    let saved; try { saved = localStorage.getItem('stage'); } catch {}
    const open = document.getElementById(location.hash.slice(1)) || document.getElementById(saved);
    if (open?.matches('.stage')) { stages.forEach(s => s.open = s === open); if (location.hash) open.scrollIntoView(); }
    stages.forEach(s => s.querySelector('summary').addEventListener('click', () => {
      try { s.open ? localStorage.removeItem('stage') : localStorage.setItem('stage', s.id); } catch {}
    }));
  }
  const toc = document.querySelector('.toc');
  if (toc && matchMedia('(max-width:900px)').matches) toc.open = false;
  links = [...document.querySelectorAll('.toc a')]; cur = document.querySelector('.toc .cur');
  heads = links.map(a => document.getElementById(decodeURIComponent(a.hash.slice(1)))).filter(Boolean);
  if (heads.length !== links.length) heads = [], links = [];
  document.querySelectorAll('.find').forEach(bind);
  old(); highlight(); spy();
  };
  init();
})();
