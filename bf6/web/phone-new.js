// The phone page's two screens for a new short: what to pick (#/new) and how it looks (#/new/look). The second
// one is also a short's own (#/s/<short>/look). The settings are style.js' form, the preview its drawStyled.
// Nothing is saved before the button at the bottom, and then with that short only.
'use strict';
const copyOf = o => JSON.parse(JSON.stringify(o));

// ------------------------------------------------------------ what to pick
let draft = null;       // the new short: {opts: what there is, recipe, when, kills, weapons, name, named, style, found}
async function startNew() {
  draft = null; render();
  let opts;
  try { opts = await ask('/api/start'); } catch (e) { problem(e); offerAgain(); return; }
  if (shown !== NEW) return;
  $('w-bad').textContent = opts.unreadable.length ? `Can't be read, see the PC: ${opts.unreadable.join(', ')}` : '';
  if (!opts.recipes.length) { problem({said: true, message: 'There is no recipe on the PC to start from.'}); return; }
  draft = {opts, named: false, name: ''};
  $('w-recipe').innerHTML = opts.recipes.map(r => `<option>${esc(r.name)}</option>`).join('');
  takeRecipe();
  if (tab === 'look') go('#/new'); else render();       // the page was loaded again there: what was chosen is gone
}
function offerAgain() {      // the PC didn't answer
  clearTimeout(offerAgain.t);
  offerAgain.t = setTimeout(() => { if (shown === NEW && !draft) startNew(); }, 3000);
}
const recipeNow = () => draft.opts.recipes.find(r => r.name === draft.recipe);
function takeRecipe() {
  draft.recipe = $('w-recipe').value;
  const r = recipeNow();
  Object.assign(draft, {when: r.own_time ? 'recipe' : 'all', kills: Math.min(99, Math.max(1, r.kills)), weapons: [...r.weapons], style: r.style});
  if (!draft.named) draft.name = r.suggest;
  adding = false; $('w-add').value = '';
  picksShown();
}
function picksShown() {
  const r = recipeNow(), o = draft.opts, s = o.session;
  $('w-about').textContent = r.about;
  const times = [...(r.own_time ? [['recipe', "The recipe's"]] : []), ...(s ? [['session', 'Last session']] : []), ['7d', '7 days'], ['30d', '30 days'], ['all', 'All']];
  chips($('w-when'), times.map(([k, text]) => ({text, on: draft.when === k, tap: () => { draft.when = k; picksShown(); }})));
  const day = t => When.day(t), hour = t => When.time(t);
  $('w-time').textContent = draft.when !== 'session' ? '' : day(s.from) === day(s.to) ? `${day(s.from)}, ${hour(s.from)} to ${hour(s.to)}` : `${when(s.from)} to ${when(s.to)}`;
  $('w-kills').textContent = draft.kills;
  $('w-less').disabled = draft.kills <= 1; $('w-more').disabled = draft.kills >= 99;
  $('w-weapons').innerHTML = draft.weapons.map(w => `<span class="pill">${esc(w)}<button aria-label="Remove ${esc(w)}"><i class="i i-close"></i></button></span>`).join('');
  [...$('w-weapons').children].forEach((el, i) => { el.lastChild.onclick = () => { draft.weapons.splice(i, 1); picksShown(); }; });
  $('w-add').placeholder = draft.weapons.length ? 'Add another weapon' : 'Any weapon. Type to pick';
  offerWeapons();
  count();
}
// The weapon field: the weapons in the clips that match what's typed, the most used first, in a list of the page's own
// (a <datalist> works differently on iPhone and Android).
const plainName = w => w.toLowerCase().replace(/[^\p{L}\p{N}]/gu, ''), same = (a, b) => a.toLowerCase() === b.toLowerCase();
function weaponsLike(text) {       // a recipe may name one that no clip has
  const t = plainName(text), left = [...draft.opts.weapons, ...recipeNow().weapons]
    .filter((w, i, a) => a.findIndex(x => same(x, w)) === i && !draft.weapons.some(x => same(x, w)));
  return [...left.filter(w => plainName(w).startsWith(t)), ...left.filter(w => plainName(w).indexOf(t) > 0)];
}
let adding = false;       // the list is open
function offerWeapons() {
  const text = $('w-add').value.trim(), list = adding ? weaponsLike(text) : [];
  $('v-new').classList.toggle('adding', adding);
  $('w-list').hidden = !list.length;
  $('w-list').replaceChildren(...list.map(w => {
    const b = document.createElement('button');
    b.textContent = w; b.onclick = () => addWeapon(w);
    return b;
  }));
  $('w-none').textContent = !adding || list.length ? '' : text ? `No other weapon in your clips matches “${text}”` : 'No other weapons in your clips';
}
function addWeapon(w) {
  adding = false; $('w-add').value = '';
  if (w) draft.weapons.push(w);
  $('w-add').blur();           // the keyboard goes, and the count shows
  if (w) picksShown(); else offerWeapons();
}
const typedWeapon = () => { const t = plainName($('w-add').value); return t ? weaponsLike(t).find(w => plainName(w) === t) : null; };
$('w-add').onfocus = () => { if (!draft || adding) return; adding = true; offerWeapons(); $('w-panel').scrollIntoView({block: 'start'}); };
$('w-add').oninput = () => { if (draft) { adding = true; offerWeapons(); } };
$('w-add').onkeydown = e => {
  if (!draft) return;
  if (e.key === 'Escape') addWeapon(null);
  if (e.key !== 'Enter') return;
  const text = $('w-add').value.trim(), w = typedWeapon() || (text && weaponsLike(text)[0]);
  if (w || !text) addWeapon(w);        // else it stays, with the line that nothing matches
};
// A tap elsewhere: a name typed in full counts, half a name goes, so what's in the pills is what's picked.
document.addEventListener('click', e => { if (adding && draft && !$('w-panel').contains(e.target)) addWeapon(typedWeapon()); }, true);
function chips(box, list) {
  const at = [...box.children].indexOf(document.activeElement);
  box.replaceChildren(...list.map(c => {
    const b = document.createElement('button');
    b.textContent = c.text; b.onclick = c.tap;
    if ('on' in c) b.setAttribute('aria-pressed', c.on);
    return b;
  }));
  if (at >= 0 && box.children[at]) box.children[at].focus({preventScroll: true});
}
const picked = () => ({recipe: draft.recipe, when: draft.when, kills: draft.kills, weapons: draft.weapons.join(';') || 'any'});
function count() {
  clearTimeout(count.t);
  const mine = draft;
  mine.found = null; bar();
  const n = count.n = (count.n || 0) + 1;
  count.t = setTimeout(async () => {
    let got, err = '', away = false;
    try { got = await ask('/api/count?' + new URLSearchParams(picked())); } catch (e) { away = !e.said; err = e.said ? e.message : "Your PC doesn't answer"; }
    if (n !== count.n || draft !== mine) return;       // chosen otherwise meanwhile
    mine.found = got || {moments: 0, error: err};
    bar();
    if (away) count.t = setTimeout(() => { if (draft === mine && shown === NEW) count(); }, 3000);
  }, 120);
}
$('w-recipe').onchange = takeRecipe;
$('w-less').onclick = () => { draft.kills--; picksShown(); };
$('w-more').onclick = () => { draft.kills++; picksShown(); };

// ------------------------------------------------------------ the button at the bottom
let barBusy = false;
function bar(error) {
  const look = tab === 'look', isNew = shown === NEW, f = isNew && draft ? draft.found : null, wrong = look ? outOfRange() : '';
  $('bar-text').className = f && !f.moments ? 'warn' : '';
  $('bar-text').textContent = !isNew ? '' : !f ? 'Counting…' : f.error || (f.moments ? `${plural(f.moments, 'moment')} ${f.moments === 1 ? 'matches' : 'match'}` : 'No moments match');
  $('bar-go').textContent = !look ? 'Next' : isNew ? 'Create and pick' : 'Save';
  $('bar-go').disabled = barBusy || !!wrong || (look && !L) || (isNew && !(f && f.moments));
  const says = error || wrong;
  $('bar-err').hidden = !says; $('bar-err').textContent = says || '';
}
$('bar-go').onclick = async () => {
  if (barBusy) return;
  if (tab !== 'look') { go('#/new/look', true); return; }
  const at = shown, isNew = at === NEW, {changes} = lookDiff();
  const body = {style: L.style, changes, files: Object.fromEntries(Object.keys(L.files).filter(k => k !== PICTURE || L.data.overlays.watermark).map(k => [k, fileOn(k)]))};
  barBusy = true; bar();
  let error = '';
  try {
    if (isNew) {
      const got = await ask('/api/make', {...picked(), ...body, name: $('l-name').value});
      barBusy = false; draft = L = null;
      if (shown === at) land(`#/s/${encodeURIComponent(got.name)}/pick`);
      return;
    }
    const got = await ask('/api/look', {...body, name: at, stamp: L.stamp});
    barBusy = false; L = null;
    if (shown === at) { take(got); land(`#/s/${encodeURIComponent(at)}/video`); }
    return;
  } catch (e) { error = e.said ? e.message : "Your PC doesn't answer. Nothing was saved."; }
  barBusy = false;
  if (shown === at) bar(error);
};

// ------------------------------------------------------------ how it looks
// L: {of: the draft or the short's name, style, base: the style's settings, data: with this short's changes, files: what
// the PC says of the style's files, on: those switched here, watermark: the one that comes when it's switched on, stamp, sample}.
// Of a file on the PC (music, say) there is only its name here, in its setting while it's on: null is off.
const PICTURE = 'overlays.watermark.picture', FILE_FIELDS = {intro: 's-in', outro: 's-out', 'audio.music': 's-mu', [PICTURE]: 's-wmi'};
let L = null;
const fileOn = k => !!L.files[k] && (k in L.on ? L.on[k] : L.files[k].on);
function putFiles(d) {
  for (const k of Object.keys(FILE_FIELDS))
    if (k !== PICTURE || d.overlays.watermark) putPath(d, k, fileOn(k) ? L.files[k].name : null);
  return d;
}
function withoutFiles(d) {
  d = copyOf(d);
  delete d.intro; delete d.outro; delete d.audio.music;
  if (d.overlays.watermark) delete d.overlays.watermark.picture;
  return d;
}
// What this short changes: {changes, paths} (style.js' styleDiff), files left out.
function lookDiff() {
  const wm = L.data.overlays.watermark, blank = wm && !String(wm.text || '').trim() && !wm.picture;      // nothing to show: none
  return styleDiff(L.base, withoutFiles(blank ? {...L.data, overlays: {...L.data.overlays, watermark: null}} : L.data));
}
async function openLook(style) {
  const of = shown === NEW ? draft : shown, q = new URLSearchParams();
  if (!of) { go('#/new'); return; }
  const old = L && L.of === of ? L : null;
  if (shown === NEW) {
    if (old && !style && draft.style === draft.styled) { showLook(); return; }        // back from the first screen
    style = style || draft.style;
  } else {
    q.set('name', of);
    if (!style) L = null;          // opened: as it is on the PC
  }
  if (style) q.set('style', style);
  if (!old || !style) { lookBlank(); $('l-all').open = false; }
  const n = openLook.n = (openLook.n || 0) + 1;
  let got;
  try { got = await ask('/api/look?' + q); }
  catch (e) { if (n === openLook.n) { if (L) $('l-style').value = L.style; bar(e.said ? e.message : "Your PC doesn't answer"); } return; }
  if (n !== openLook.n || tab !== 'look' || (shown === NEW ? draft : shown) !== of) return;
  const keep = L && L.of === of ? L : null, changes = keep ? lookDiff().changes : got.changes;     // another style: with what was changed here
  L = {of, style: got.style, base: got.base, files: got.files, watermark: got.watermark, on: keep ? keep.on : {},
       stamp: keep ? keep.stamp : got.stamp, sample: keep ? keep.sample : got.sample, saved: keep ? keep.saved : null};
  const d = copyOf(got.base);
  (function lay(c, pre) {
    for (const [k, v] of Object.entries(c))
      if (v !== null && typeof v === 'object' && k !== 'margin' && getPath(d, pre + k)) lay(v, pre + k + '.'); else putPath(d, pre + k, copyOf(v));
  })(changes, '');
  L.data = putFiles(d);
  if (!StyleForm.root) makeForm(got.choices);
  StyleForm.tracks = got.tracks;
  if (shown === NEW) draft.style = draft.styled = got.style;
  $('l-style').innerHTML = got.styles.map(s => `<option>${esc(s.name)}</option>`).join('');
  L.saved = L.saved || JSON.stringify([L.style, lookDiff().changes, {}]);
  showLook();
}
function lookBlank() { L = null; stop(lv); $('l-body').hidden = true; bar(); }      // nothing to touch until it's there
// Leaving a short's look by the back button: not without a word when something was changed.
async function leaveLook() {
  if (!L || JSON.stringify([L.style, lookDiff().changes, L.on]) === L.saved) return true;
  return await Ask.leave();
}
function showLook() {
  $('l-named').hidden = shown !== NEW;
  if (shown === NEW) { L.sample = draft.found && draft.found.sample; $('l-name').value = draft.name; }
  $('l-style').value = L.style;
  $('l-body').hidden = false;
  StyleForm.wmark = L.watermark;
  StyleForm.fill(L.data);
  still.src = L.sample ? L.sample.thumb : '';
  if (L.sample) play(lv, L.sample, true); else stop(lv);
  lookShown();
}
// The form, once. Its fields for a file become switches.
function makeForm(choices) {
  StyleForm.mount($('l-form'), choices, {});
  for (const [k, id] of Object.entries(FILE_FIELDS)) {
    $(id).parentElement.innerHTML = `<label class="sw"><span></span><input type="checkbox" role="switch" id="${id}" data-file="${k}"></label><div class="sub"></div>`;
  }
  $('s-out').closest('.f').querySelector('.full').textContent = 'Intro, outro, music and a picture are files on your PC. Pick them there; here you can switch them off and on for this short.';
  for (const id of ['s-pi', 's-tc', 's-kc', 's-su']) $(id + '-f').insertAdjacentHTML('beforebegin', `<div class="sub" data-off="${id}">Off. The switch is at the top.</div>`);
  for (const el of $('l-form').querySelectorAll('input[type=number]')) el.inputMode = 'decimal';
}
function lookShown() {
  const d = L.data, size = +d.output.width / +d.output.height || 9 / 16;
  StyleForm.refresh(d, shown !== NEW && S && S.cuts.some(c => c.text));
  StyleForm.mark(lookDiff().paths.filter(p => !p.endsWith('.enabled')), paths => {
    const back = copyOf(L.data);
    for (const p of paths) putPath(back, p, getPath(L.base, p) === undefined ? null : copyOf(getPath(L.base, p)));
    L.data = putFiles(back);
    StyleForm.fill(L.data); lookShown();
  });
  for (const el of document.querySelectorAll('[data-for]')) el.checked = $(el.dataset.for).checked;
  for (const el of $('l-form').querySelectorAll('[data-off]')) el.hidden = $(el.dataset.off).checked;
  for (const [k, id] of Object.entries(FILE_FIELDS)) {
    const el = $(id), f = L.files[k], sw = el.parentElement, sub = sw.nextElementSibling;
    sw.hidden = !f; el.checked = fileOn(k);
    sw.firstElementChild.textContent = f ? f.name : '';
    sub.className = f && !f.works ? 'sub warn' : 'sub';
    sub.textContent = !f ? 'None. It can be picked on the PC.' : f.works ? '' : "The PC can't find or read this file any more.";
  }
  const std = c => c && (!c.font || c.font === StyleForm.choices.fonts[0]);
  $('l-font').hidden = !(d.title_cards.enabled && std(d.title_cards) || d.overlays.kill_counter.enabled && std(d.overlays.kill_counter) || d.subtitles.enabled && std(d.subtitles)
    || d.overlays.watermark && !d.overlays.watermark.picture && std(d.overlays.watermark));
  $('stage').classList.toggle('wide', size > 1);
  $('film').style.width = size > 1 ? `min(100%, calc(var(--film) * ${size}))` : `min(46vw, calc(var(--film) * ${size}))`;
  $('lc').style.aspectRatio = size;
  bar(); drawLook();
}
function lookEdited(e) {
  if (!L) return;
  const el = e.target, k = el.dataset.file;
  if (k) L.on[k] = el.checked;
  const d = putFiles(StyleForm.collect(L.data));
  if (JSON.stringify(d) === JSON.stringify(L.data)) { bar(); return; }        // a change event after its input events
  L.data = d;
  lookShown();
  showWhere(el.id);
}
// To where it shows, for a change to a text or the zoom.
function showWhere(id) {
  const s = L.sample, d = L.data;
  if (!s || !lv.videoWidth) return;
  if (id.startsWith('s-tc') && d.title_cards.enabled) lv.currentTime = s.from;
  else if (s.kill_times.length && (id.startsWith('s-kc') && d.overlays.kill_counter.enabled || id.startsWith('s-pi') && d.punch_in.enabled))
    lv.currentTime = Math.max(s.from, s.kill_times[s.kill_times.length - 1] - 0.3);
  else if (s.kill_times.length && /^s-(framing|m[wt])$/.test(id) && d.output.framing === 'crop-medals')
    lv.currentTime = Math.max(s.from, s.kill_times[s.kill_times.length - 1]);
}
$('l-form').addEventListener('input', lookEdited);
$('l-form').addEventListener('change', lookEdited);
for (const el of document.querySelectorAll('[data-for]')) el.onchange = () => {
  if (!L) return;
  $(el.dataset.for).checked = el.checked;
  lookEdited({target: $(el.dataset.for)});
};
$('l-style').onchange = () => { if (shown === NEW) draft.style = $('l-style').value; openLook($('l-style').value); };
$('l-name').oninput = () => { draft.name = $('l-name').value; draft.named = true; bar(); };
$('l-name').onkeydown = e => { if (e.key === 'Enter') $('l-name').blur(); };
// The first field outside its limits, in words: the PC would refuse it too.
function outOfRange() {
  if (!L || !StyleForm.root) return '';
  if (shown === NEW && !$('l-name').value.trim()) return 'Give the short a name';
  for (const el of $('l-form').querySelectorAll('input[type=number]')) {
    if (el.disabled || el.closest('[hidden]')) continue;
    const v = el.validity;
    if (el.value && !v.rangeUnderflow && !v.rangeOverflow && !v.badInput) continue;
    const box = el.closest('.f'), row = el.closest('.f > div'), label = row && row.previousElementSibling;
    const what = [box.closest('fieldset').querySelector('legend').textContent, label ? label.textContent : ''].map(t => t.trim()).join(', ');
    return `${what}: ${el.max ? `from ${el.min} to ${el.max}` : `${el.min} or more`}`;
  }
  return '';
}

// ------------------------------------------------------------ the preview
// The moment's video, drawn as the build makes it. Until it plays (an iPhone that saves power wants a tap), or when there
// is none: its thumbnail, or a plain picture, with the texts on it.
const still = new Image(), plain = document.createElement('canvas');
plain.width = 1280; plain.height = 720;
{
  const g = plain.getContext('2d'), c = g.createLinearGradient(0, 0, 1280, 720);
  c.addColorStop(0, '#3d5a80'); c.addColorStop(1, '#8a5a44');
  g.fillStyle = c; g.fillRect(0, 0, 1280, 720);
}
still.onload = still.onerror = () => drawLook();
drawStyled.again = () => drawLook();
drawStyled.pictureUrl = () => !L ? '' : `/picture/${encodeURIComponent(L.style)}.png` + (L.of === shown && shown !== NEW ? '?short=' + encodeURIComponent(shown) : '');
let hasPlayed = false;
lv.addEventListener('playing', () => { hasPlayed = true; });
lv.addEventListener('emptied', () => { hasPlayed = false; });
function drawLook() {
  if (!L || $('v-look').hidden) return;
  const s = L.sample || {label: 'triple', kills: 3, weapons: 'M4A1', text: ''};
  const cut = {in: s.from, out: s.to, kill_times: s.kill_times, label: s.label, kills: s.kills, weapons: s.weapons, text: s.text, offset: 0, continues: false, sample: true};
  if (L.sample && hasPlayed) { drawStyled($('lc'), lv, L.data, Quiet.piece(cut, s.parts, lv.currentTime), lv.currentTime); return; }
  drawStyled($('lc'), still.naturalWidth ? still : plain, L.data, {...cut, in: 0, out: 4, kill_times: [0.05]}, 0.1);
}
loops(lv, () => $('film'));
lv.muted = true;
for (const e of ['seeked', 'pause']) lv.addEventListener(e, drawLook);
$('film').onclick = () => { if (L && L.sample) { if (lv.paused) lv.play().catch(() => {}); else lv.pause(); } };
addEventListener('resize', drawLook);
requestAnimationFrame(function tick() {
  if (!lv.paused) drawLook();
  requestAnimationFrame(tick);
});
