/* Adds search, filters and unfolding on jumps. Everything is readable without it. No storage, no requests. */
(() => {
'use strict';
const page = document.querySelector('.aa-library');
const find = document.getElementById('find'), table = page.querySelector('.works'), count = page.querySelector('.count');
const field = Object.fromEntries([...find.querySelectorAll('[name]')].map(n => [n.name, n]));
const rows = [...table.tBodies[0].rows], only = find.querySelector('.only'), kinds = [...find.querySelectorAll('[data-kind]')];
const shelf = page.querySelector('.shelf'), marks = new Map([...page.querySelectorAll('a.m')].map(a => [a.hash.slice(1), a]));
const plain = s => s.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase().replace(/ß/g, 'ss').replace(/[’‘]/g, "'");
const id = row => row.querySelector('.open').id, press = (b, on) => b.setAttribute('aria-pressed', String(on));
const heads = [];
let index, timer;
function words() {
  return index ||= new Map(rows.map(row => {
    const text = q => plain([...row.querySelectorAll(q)].map(n => n.textContent).join(' '));
    const seen = text('.year,h3,.orig span,.by,.why');
    return [row, [seen, seen + ' ' + text('.txt>p,.txt li,.names p')]];
  }));
}
function apply(note) {
  const q = plain(field.q.value).split(/\s+/).filter(Boolean), kind = kinds.find(b => b.getAttribute('aria-pressed') === 'true').dataset.kind;
  const entry = only.getAttribute('aria-pressed') === 'true';
  let n = 0;
  for (const row of rows) {
    const d = row.dataset, text = q.length ? words().get(row) : null;
    const show = (!field.t.value || d.t === field.t.value) && (!field.p.value || d.p === field.p.value) && (!kind || d.k === kind) && (!entry || 'e' in d) && q.every(w => text[1].includes(w));
    row.hidden = !show; n += show;
    marks.get(id(row))?.classList.toggle('off', !show);
    let hit = row.querySelector('.hit');
    const folded = show && q.length && !q.every(w => text[0].includes(w));
    if (folded && !hit) { hit = document.createElement('span'); hit.className = 'hit'; hit.textContent = find.dataset.hit; row.querySelector('summary').append(hit); }
    else if (!folded && hit) hit.remove();
  }
  for (const b of heads) press(b, field[b.dataset.f].value === b.dataset.v);
  table.hidden = !n;
  count.textContent = (note ? note + ' ' : '') + find.dataset.count.replace('{n}', n).replace('{m}', rows.length) + (n ? '' : '. ' + find.dataset.none);
}
function clear(note) { field.q.value = field.t.value = field.p.value = ''; kinds.forEach(b => press(b, !b.dataset.kind)); press(only, false); apply(note); }
function reveal() {
  const open = document.getElementById(decodeURIComponent(location.hash.slice(1)));
  const row = open?.closest('.works tr');
  if (!row) return;
  if (row.hidden) clear(find.dataset.shown);
  const box = open.parentElement; box.open = true;
  row.scrollIntoView({block: 'start'}); box.querySelector('summary').focus({preventScroll: true});
}
find.hidden = false;
page.querySelectorAll('.js').forEach(n => n.hidden = false);
for (const th of shelf.querySelectorAll('th[data-t],th[data-p]')) {
  const b = document.createElement('button'), f = th.dataset.t ? 't' : 'p';
  b.type = 'button'; b.dataset.f = f; b.dataset.v = th.dataset[f]; press(b, false);
  b.append(...th.childNodes); th.append(b); heads.push(b);
  b.addEventListener('click', () => { field[f].value = field[f].value === b.dataset.v ? '' : b.dataset.v; apply(); });
}
if (matchMedia('(max-width:920px)').matches) shelf.open = false;
find.querySelector('.reset').addEventListener('click', () => clear());
field.q.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(apply, 150); });
find.addEventListener('change', e => { if (e.target !== field.q) apply(); });
find.addEventListener('click', e => {
  const b = e.target.closest('button');
  if (b === only) press(only, only.getAttribute('aria-pressed') !== 'true');
  else if (b && 'kind' in b.dataset) kinds.forEach(k => press(k, k === b));
  else return;
  apply();
});
page.addEventListener('click', e => { const a = e.target.closest('a'); if (a?.hash.startsWith('#w-') && a.href === location.href) { e.preventDefault(); reveal(); } });
addEventListener('hashchange', reveal);
if (field.q.value || field.t.value || field.p.value) apply();
reveal();
if (location.hash) addEventListener('load', reveal, {once: true});  // fonts can move the target
})();
