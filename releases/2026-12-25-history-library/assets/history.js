/* Adds the period filter, the focus in the network and unfolding on jumps.
   Everything is readable without it. No storage, no requests. */
(() => {
  'use strict';
  const page = document.querySelector('.aa-history');
  const all = (s, root = page) => [...root.querySelectorAll(s)];
  const make = (tag, text, cls) => {
    const n = document.createElement(tag);
    if (text) n.textContent = text;
    if (cls) n.className = cls;
    return n;
  };
  const atlas = page.querySelector('.atlas');
  const peek = page.querySelector('.peek');
  const say = atlas.dataset;
  const header = document.getElementById('quarto-header');
  const filter = page.querySelector('.filter');
  const phone = matchMedia('(max-width:760px)');
  let chosen = null;

  /* Without scripts a sphere is a link to its entry. With this script it is a button that opens the panel.
     It runs before quarto-nav.js looks at all links, because that script stops at a link inside a drawing. */
  for (const link of all('.star')) {
    const node = document.createElementNS('http://www.w3.org/2000/svg', 'g');
    for (const {name, value} of link.attributes) if (name !== 'href') node.setAttribute(name, value);
    node.setAttribute('role', 'button');
    node.setAttribute('tabindex', '0');
    node.append(...link.childNodes);
    link.replaceWith(node);
  }

  // --- jumps: open every fold around the target -----------------------
  function reveal(hash) {
    const target = hash.length > 1 && document.getElementById(decodeURIComponent(hash.slice(1)));
    if (!target || !page.contains(target)) return;
    if (target.closest('[hidden]')) page.querySelector('.filter button').click();
    for (let n = target; n; n = n.parentElement) if (n.tagName === 'DETAILS') n.open = true;
    const box = target.closest('.saying, .entry, .person') || target;
    box.scrollIntoView({block: 'start'});
    const focus = target.matches('.inside, .inside > span') ? target.closest('details').querySelector('summary') : target;
    if (!focus.matches('a, button, summary')) focus.tabIndex = -1;
    focus.focus({preventScroll: true});
  }
  page.addEventListener('click', e => {
    // A script of the site writes full addresses into all links, so compare the parts.
    const link = e.target.closest('a');
    if (!link?.hash || link.origin + link.pathname !== location.origin + location.pathname) return;
    if (e.defaultPrevented || e.ctrlKey || e.metaKey || e.shiftKey) return;
    e.preventDefault();
    history.pushState(null, '', link.hash);
    reveal(link.hash);
  });
  addEventListener('popstate', () => reveal(location.hash));

  // --- network --------------------------------------------------------
  const map = () => all('.map').find(m => m.getClientRects().length);
  const star = (id, where = map()) => where.querySelector(`[data-star="${id}"]`);
  const nameOf = node => node.querySelector('.name').textContent;

  function clear(back) {
    atlas.classList.remove('active');
    all('.on,.prev,.next', atlas).forEach(n => n.classList.remove('on', 'prev', 'next'));
    peek.hidden = true;
    if (back && chosen) chosen.focus({preventScroll: true});
    chosen = null;
  }
  function choose(node) {
    if (chosen === node) return;
    clear();
    chosen = node;
    const id = node.dataset.star, before = [], after = [];
    for (const edge of all('.edge[data-a]:not([hidden])', map())) {
      const {a, b} = edge.dataset;
      if (a !== id && b !== id) continue;
      edge.classList.add('on');
      const other = star(a === id ? b : a);
      other.classList.add(a === id ? 'next' : 'prev');
      (a === id ? after : before).push(other);
    }
    node.classList.add('on');
    atlas.classList.add('active');
    const entry = document.getElementById('e-' + id).parentElement;
    const close = make('button', say.close);
    close.type = 'button';
    close.addEventListener('click', () => clear(true));
    const parts = [close, entry.querySelector('.tag').cloneNode(true), make('h3', entry.querySelector('.title').textContent),
      entry.querySelector('.inside > p').cloneNode(true)];
    for (const [word, list] of [[say.before, before], [say.after, after]]) {
      if (!list.length) continue;
      const row = make('div', '', 'go');
      row.append(make('b', word + ':'));
      for (const other of list) {
        const b = make('button', nameOf(other));
        b.type = 'button';
        b.addEventListener('click', () => { choose(other); other.focus({preventScroll: true}); place(other, true); });
        row.append(b);
      }
      parts.push(row);
    }
    if (!before.length && !after.length) parts.push(make('p', say.alone, 'small'));
    const more = make('a', say.toEntry);
    more.href = '#e-' + id;
    const last = make('p');
    last.append(more);
    parts.push(last);
    peek.className = 'peek ' + [...entry.classList].find(c => c.startsWith('t-'));
    peek.replaceChildren(...parts);
    peek.hidden = false;
    place(node, false);
  }
  /* The panel goes to the side of the sphere with more room, below the header and the filter. */
  function place(node, scroll) {
    if (scroll) node.querySelector('.globe').scrollIntoView({block: 'center'});
    const box = node.querySelector('.globe').getBoundingClientRect(), height = peek.offsetHeight;
    const top = header.offsetHeight + (getComputedStyle(filter).position === 'sticky' ? filter.offsetHeight + 16 : 6);
    const above = box.top - top, below = innerHeight - box.bottom;
    page.style.setProperty('--peek', height + 'px');
    page.style.setProperty('--peek-top', top + 'px');
    peek.classList.toggle('above', !scroll && above > below);
    if (!scroll && Math.max(above, below) < height + 24) scrollBy(0, above > below ? above - height - 24 : height + 24 - below);
    peek.scrollTop = 0;
  }
  for (const node of all('.star')) {
    node.addEventListener('click', e => { e.preventDefault(); choose(node); });
    node.addEventListener('focus', () => { if (node.matches(':focus-visible')) choose(node); });
    node.addEventListener('keydown', e => {
      const step = {ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1}[e.key];
      if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); choose(node); }
      if (!step) return;
      e.preventDefault();
      const list = all('.star:not([hidden])', node.closest('.map'));
      const next = list[list.indexOf(node) + step];
      if (next) { next.focus({preventScroll: true}); choose(next); next.querySelector('.globe').scrollIntoView({block: 'nearest'}); }
    });
  }
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && chosen) clear(true); });
  matchMedia('(max-width:1099px)').addEventListener('change', () => clear());
  all('.hint').forEach(n => { n.hidden = false; });

  // --- one period for everything --------------------------------------
  const status = filter.querySelector('[role=status]');
  const tall = page.querySelector('.map.phone');
  const full = tall.getAttribute('viewBox');
  const events = all('.entry'), sayings = all('.saying');
  filter.hidden = false;
  filter.addEventListener('click', e => {
    const button = e.target.closest('button');
    if (!button) return;
    clear();
    all('button', filter).forEach(b => b.setAttribute('aria-pressed', String(b === button)));
    const [from, to] = button.value.split(':').map(Number);
    const everything = to === 9999;
    const outside = (a, b) => a < from || b > to;
    for (const n of all('[data-year]')) n.toggleAttribute('hidden', outside(+n.dataset.year, +n.dataset.year));
    for (const n of all('.edge[data-from], .tie[data-from]')) n.toggleAttribute('hidden', outside(+n.dataset.from, +n.dataset.to));
    for (const n of all('.era')) {
      n.hidden = !everything && +n.dataset.from !== from;
      n.open = !everything && !n.hidden;
    }
    for (const n of all('.person')) n.hidden = !n.querySelector('.saying:not([hidden])');
    const others = page.querySelector('.others');
    others.hidden = !others.querySelector('.person:not([hidden])');
    for (const n of all('.info')) {
      const rows = all('tbody tr, .langs li', n);
      n.hidden = rows.length > 0 && rows.every(r => r.hidden);
    }
    for (const n of all('.series, .spot')) {
      const marks = all('[data-year]', n);
      n.hidden = marks.length > 0 && marks.every(m => m.hasAttribute('hidden'));
    }
    // on a phone the network shrinks to the chosen years
    const head = tall.querySelector('.era-head:not([hidden])');
    tall.setAttribute('viewBox', everything || !head ? full
      : `0 ${head.dataset.top} 354 ${head.dataset.bottom - head.dataset.top}`);
    const shown = list => list.filter(n => !n.hidden).length;
    status.textContent = everything ? '' : status.dataset.text.replace('{a}', shown(events)).replace('{b}', events.length)
      .replace('{c}', shown(sayings)).replace('{d}', sayings.length);
  });

  if (phone.matches) page.querySelector('.others').open = false;
  // The header of the site stays in view, and its height depends on the width of the window.
  const measure = () => page.style.setProperty('--head', header.offsetHeight + 'px');
  measure();
  addEventListener('resize', measure);
  if (location.hash) {
    reveal(location.hash);
    addEventListener('load', () => reveal(location.hash), {once: true});  // fonts can move the target
  }
})();
