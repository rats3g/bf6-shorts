// The phone page (bf6/phone.py serves it, to a phone that signed in). Over plain http the browser has no
// clipboard, share or wake lock functions: nothing here may count on them.
'use strict';
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
const plural = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;
const cap = s => s.charAt(0).toUpperCase() + s.slice(1);
const when = t => { const d = new Date(t); return d.toLocaleDateString([], {day: 'numeric', month: 'short'}) + ' ' + d.toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'}); };
const len = t => t < 60 ? `${Math.round(t)} s` : `${Math.floor(Math.round(t) / 60)}:${String(Math.round(t) % 60).padStart(2, '0')}`;
const weapons = m => m.weapons.split(/;\s*/).join(', ');
const UA = navigator.userAgent, APPLE = /iPhone|iPad|iPod/.test(UA) || (/Macintosh/.test(UA) && navigator.maxTouchPoints > 1);

// ------------------------------------------------------------ asking the PC
async function ask(path, body, more) {
  let r;
  try {
    r = await fetch(path, body ? {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body), ...more} : {});
  } catch (e) { $('offline').hidden = false; throw e; }
  $('offline').hidden = true;
  if (r.status === 401) { location.replace('/'); return new Promise(() => {}); }      // switched off meanwhile, or signed out
  const res = await r.json().catch(() => ({}));
  if (r.ok) return res;
  throw Object.assign(new Error(res.error || "That didn't work"), {said: true, status: r.status});
}
const about = name => '?name=' + encodeURIComponent(name);
function problem(e) {
  if (e && !e.said) return;         // no answer: #offline says so
  $('problem').hidden = !e;
  $('problem').textContent = e ? e.message : '';
  if (e) scrollTo(0, 0);
}

// ------------------------------------------------------------ where you are
// #/s/<short>/<tab> (look: phone-new.js), #/new and #/new/look for a new short, else the list. On an iPhone every step replaces the one before: with nothing to go
// back to, Safari's swipe from the edge does nothing. On Android the back button should go to the list.
const NEW = '#new';                   // in `shown` while a new short is being made: no short's name
let S = null, tab = 'pick', shown = '';
function place() {
  const m = location.hash.match(/^#\/s\/([^/]+)\/(pick|cuts|video|look)$/), n = location.hash.match(/^#\/new(\/look)?$/);
  return m ? {name: decodeURIComponent(m[1]), tab: m[2]} : n ? {name: NEW, tab: n[1] ? 'look' : 'what'} : {};
}
function go(hash, deeper) {
  if (deeper && !APPLE) history.pushState({deeper}, '', hash); else history.replaceState(history.state, '', hash);
  route();
}
const goTab = t => go(`#/s/${encodeURIComponent(S.name)}/${t}`);
// To hash from a step deeper, in the place of the page before: going back from there skips the steps.
let landing = '';
function land(hash) { if (history.state && history.state.deeper) { landing = hash; history.back(); } else go(hash); }
addEventListener('popstate', () => { const to = landing; landing = ''; if (to) go(to); else route(); });
async function route() {
  const at = place(), key = at.name || '';
  problem(null);
  $('menu').hidden = true;
  sendTexts();
  if (at.tab) tab = at.tab;
  if (key !== shown || !key) {
    shown = key; S = null; stopVideos(); render();
    if (key === NEW) await startNew(); else if (key) await loadShort(); else await loadList();
    return;
  }
  stopVideos(); render(); scrollTo(0, 0);
  if (tab === 'video') loadText();
  if (tab === 'look') openLook();
}
function render() {
  const inShort = !!shown, look = tab === 'look' && (shown === NEW ? !!draft : !!S);
  $('back').hidden = !inShort;
  $('title').textContent = shown === NEW ? look ? 'How it looks' : 'New short' : look ? `Look: ${shown}` : shown || 'Shorts';
  $('tabs').hidden = $('ren').hidden = !S || look;
  $('v-new').hidden = shown !== NEW || look || !draft;
  $('v-look').hidden = !look;
  $('bar').hidden = !look && $('v-new').hidden;
  document.body.classList.toggle('tabbed', inShort);
  document.body.classList.toggle('barred', !$('bar').hidden);
  $('v-list').hidden = inShort;
  for (const t of ['pick', 'cuts', 'video']) $('v-' + t).hidden = !S || tab !== t;
  for (const b of $('tabs').children) b.setAttribute('aria-pressed', b.dataset.tab === tab);
  if (!S) { $('undo').hidden = true; return; }
  $('n-pick').textContent = S.moments.length;
  $('n-cuts').textContent = S.cuts.length;
  const undo = tab !== 'video' && !look && S.undo;
  $('undo').hidden = !undo;
  document.body.classList.toggle('undoable', !!undo);
  if (undo) $('u-text').textContent = S.undo.text;
  if (tab === 'pick') renderPick();
  if (tab === 'cuts') renderCuts();
  if (tab === 'video') renderVideo();
}
$('back').onclick = async () => {
  if (tab === 'look' && shown !== NEW && !await leaveLook()) return;
  if (history.state && history.state.deeper) history.back();
  else go(tab !== 'look' || !shown ? '#/' : shown === NEW ? '#/new' : `#/s/${encodeURIComponent(shown)}/video`);
};
for (const b of $('tabs').children) b.onclick = () => goTab(b.dataset.tab);

// ------------------------------------------------------------ the list
let listed = null;
async function loadList() {
  try { const got = await ask('/api/shorts'); if (shown) return; listed = got; renderList(); } catch (e) { problem(e); }
  again();
}
function jobText(j) {
  if (j.state === 'running') return `Building${j.progress != null ? ` ${Math.floor(j.progress * 100)}%` : ''}… ${j.left || ''}`;
  return j.state === 'waiting' ? `Waiting to be built (${j.position} in line)` : '';
}
function renderList() {
  const line = s => {
    const j = s.job && jobText(s.job);
    if (j) return `<span class="sub">${esc(j)}</span>`;
    if (s.job && s.job.state === 'failed') return '<span class="sub bad">Not built</span>';
    if (s.posted) return '<span class="sub">Posted</span>';
    return s.built ? s.built.stale ? '<span class="sub warn">Changed since it was built</span>' : '<span class="sub ok">Built</span>' : '<span class="sub">Not built yet</span>';
  };
  $('v-list').innerHTML = '<button class="go" id="new">New short</button>' + (listed.shorts.map(s => `
    <button class="short" data-name="${esc(s.name)}">
      <span class="pic">${s.thumb ? `<img src="${esc(s.thumb)}" alt="" draggable="false">` : 'No cuts'}</span>
      <span class="meta"><span class="n">${esc(s.name)}</span><br><span class="sub">${plural(s.cuts, 'cut')}${s.length ? ' · ' + len(s.length) : ''} · ${s.left} to pick</span><br>${line(s)}</span>
    </button>`).join('') || '<div class="empty"><b>No shorts yet</b>Start your first one above.</div>')
    + (listed.shorts.some(s => s.built && s.left) ? '<p class="sub" id="hold">Hold a built short to start its sequel.</p>' : '')
    + (listed.unreadable.length ? `<p class="sub">Can't be read, see the PC: ${esc(listed.unreadable.join(', '))}</p>` : '');
  $('new').onclick = () => go('#/new', true);
  for (const b of $('v-list').querySelectorAll('.short')) b.onclick = () => openShort(b.dataset.name);
}
function openShort(name) {
  const s = listed.shorts.find(x => x.name === name), busy = s && isBusy(s);
  go(`#/s/${encodeURIComponent(name)}/${!s ? 'pick' : busy || !s.left && s.built ? 'video' : s.left ? 'pick' : 'cuts'}`, true);
}

// ------------------------------------------------------------ a sequel: under the built video, and in the list by holding a short
let starting = false;          // one is being made: a second tap makes no second one
// What there is to do about the sequel of `s` {name, left, built, sequels}, into box. Drawn again only when it differs: a tap may be under way.
function drawSequel(box, s, open) {
  const is = JSON.stringify([s.name, s.left, !!s.built, s.sequels, starting]);
  if (box.dataset.is === is) return;
  box.dataset.is = is;
  const some = s.sequels.length, may = s.built && s.left;
  box.innerHTML = `<p class="sub">${!s.built ? 'Build this short first. Then you can start a sequel from the moments it left over.'
    : some ? `${esc(s.sequels.join(', '))} ${some > 1 ? 'go' : 'goes'} on from this short.`
    : may ? `${plural(s.left, 'moment')} left over. A sequel is a new short from those, with the same recipe and look.`
    : 'No moments left for a sequel: this short used or skipped all that match.'}</p>`
    + s.sequels.map(n => `<button class="go" data-open="${esc(n)}">Open ${esc(n)}</button>`).join('')
    + (may ? `<button class="${some ? 'plain' : 'go'}" data-start ${starting ? 'disabled' : ''}>${some ? 'Start another from the same moments' : 'Start a sequel'}</button>` : '');
  for (const b of box.querySelectorAll('[data-open]')) b.onclick = () => open(b.dataset.open);
  const b = box.querySelector('[data-start]');
  if (b) b.onclick = () => startSequel(s, box, open);
}
async function startSequel(s, box, open) {
  if (starting) return;
  const at = shown;
  starting = true; drawSequel(box, s, open);
  let got = null, error = null;
  try { await line; got = await ask('/api/make-sequel', {name: s.name}); } catch (e) { error = e; }
  starting = false; drawSequel(box, s, open);
  if (shown !== at) return;
  if (got) { open(got.name); return; }
  $('menu').hidden = true;
  await (at ? loadShort() : loadList());        // what there is now
  if (shown === at) problem(error);
}
// From one short to the next: in its place, so going back is to the list.
const openSequel = name => { go(`#/s/${encodeURIComponent(name)}/pick`); scrollTo(0, 0); };

// Holding a short in the list. Android says so itself (contextmenu), an iPhone doesn't: there it's counted.
const HOLD = 500;
let press = null, swallow = false;       // the finger on a short {name, x, y, timer}; its click, once it was a hold, is none
function openMenu(name) {
  const el = [...$('v-list').querySelectorAll('.short')].find(b => b.dataset.name === name), s = listed.shorts.find(x => x.name === name);
  if (!el || !s || !$('menu').hidden) return;
  const r = el.getBoundingClientRect(), box = $('menu-box');
  $('menu-n').textContent = name;
  drawSequel($('menu-sq'), s, openShort);
  $('menu').hidden = false;
  box.style.left = r.left + 'px'; box.style.width = r.width + 'px';
  const high = box.offsetHeight, below = r.bottom + 6;            // under the short, or over it when there's no room
  box.style.top = Math.max(8, below + high <= innerHeight - 8 ? below : Math.min(r.top - 6 - high, innerHeight - 8 - high)) + 'px';
}
function letPress() { if (press) clearTimeout(press.timer); press = null; }
$('v-list').addEventListener('pointerdown', e => {
  const el = e.target.closest('.short');
  letPress();
  if (!el || !e.isPrimary || e.button) return;
  const name = el.dataset.name;
  press = {name, x: e.clientX, y: e.clientY, timer: setTimeout(() => { swallow = true; openMenu(name); }, HOLD)};
});
$('v-list').addEventListener('contextmenu', e => {
  const el = e.target.closest('.short');
  if (!el) return;
  e.preventDefault();
  if (press) swallow = true;
  letPress();
  openMenu(el.dataset.name);
});
// On the window: the list may be drawn again under the finger.
addEventListener('pointermove', e => { if (press && Math.hypot(e.clientX - press.x, e.clientY - press.y) > 10) letPress(); });
for (const t of ['pointerup', 'pointercancel']) addEventListener(t, letPress);
addEventListener('pointerdown', () => { swallow = false; }, true);
addEventListener('click', e => { if (swallow) { swallow = false; e.stopPropagation(); e.preventDefault(); } }, true);
$('menu').onclick = e => { if (e.target === $('menu')) $('menu').hidden = true; };
addEventListener('keydown', e => { if (e.key === 'Escape') $('menu').hidden = true; });

// ------------------------------------------------------------ one short
async function loadShort() {
  const name = shown;
  try { const got = await ask('/api/short' + about(name)); if (shown === name) take(got); }
  catch (e) { if (shown === name) { if (e.status === 404) { go('#/'); } problem(e); } }
  again();
}
// What the PC says is so, less the moments decided on this phone that are still on their way there.
function take(got) {
  if (got.name !== shown) return;
  const first = !S;
  S = got;
  S.moments = S.moments.filter(m => !onTheirWay.has(m.id));
  render();
  if (tab === 'video' && (first || !texts || texts.name !== shown)) loadText();
  sendTexts();             // typed while the PC didn't answer
  if (first && tab === 'look') openLook();
}
// Changes go one after the other: each may depend on the one before.
let line = Promise.resolve();
function change(path, body, soon) {
  const name = shown;
  const sent = line.then(() => ask(path, {name, ...(typeof body === 'function' ? body() : body)}));
  line = sent.catch(() => {});
  return sent.then(got => { if (soon) soon(); if (shown === name) { problem(null); take(got); } },
                   async e => { if (soon) soon(); if (shown === name) { await loadShort(); problem(e); } });
}
$('u-go').onclick = () => {
  const u = S.undo;
  if (!u) return;
  $('undo').hidden = true;
  change('/api/undo', () => ({undo: S && S.undo ? S.undo.id : u.id}));       // (one accepted just now may still be on its way)
};

// ------------------------------------------------------------ another name for the short
const renDlg = $('ren-dlg');
let renaming = false;            // on its way to the PC: the dialog stays until it answers
function renSays(text) {
  $('ren-err').hidden = !text; $('ren-err').textContent = text || '';
  $('ren-go').disabled = renaming || !$('ren-name').value.trim();
  $('ren-no').disabled = $('ren-name').readOnly = renaming;
}
$('ren').onclick = () => {
  pv.pause(); cv.pause(); $('built').pause();
  $('ren-name').value = shown;
  renSays();
  renDlg.showModal();
  $('ren-name').focus(); $('ren-name').select();
};
$('ren-no').onclick = () => renDlg.close();
renDlg.oncancel = e => { if (renaming) e.preventDefault(); };           // Android's back button
renDlg.onclick = e => { if (e.target === renDlg && !renaming) { const b = renDlg.getBoundingClientRect(); if (e.clientY > b.bottom || e.clientY < b.top || e.clientX < b.left || e.clientX > b.right) renDlg.close(); } };
$('ren-name').oninput = () => renSays();
$('ren-name').onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); $('ren-go').click(); } };
$('ren-go').onclick = async () => {
  const name = shown, to = $('ren-name').value.trim();
  if (to === name) { renDlg.close(); return; }
  renaming = true; renSays();
  sendTexts();                   // to the name it still has
  $('built').removeAttribute('src'); $('built').load(); shownVideo = '';       // Windows can't rename a folder with an open file
  const sent = line.then(() => ask('/api/rename', {name, to}));
  line = sent.catch(() => {});
  try {
    const got = await sent;
    renaming = false; renDlg.close();
    for (const kept of [typed, thEdits]) if (kept[name]) { kept[got.name] = kept[name]; delete kept[name]; }      // not sent yet
    if (listed) { for (const s of listed.shorts) if (s.name === name) s.name = got.name; renderList(); }
    if (shown !== name) return;
    shown = got.name;
    history.replaceState(history.state, '', `#/s/${encodeURIComponent(shown)}/${tab}`);
    problem(null); take(got);
  } catch (e) {
    renaming = false;
    renSays(e.said ? e.message : "Your PC doesn't answer. The name is as it was.");
    if (S) render();
    again();
  }
};

// ------------------------------------------------------------ picking: watch, accept, skip
const onTheirWay = new Set(), pv = $('pv'), lv = $('lv'), card = $('card');
let now = null, mayPlay = false;        // the moment shown; a tap has allowed sound
function renderPick() {
  if (card.className === 'away') return;       // the PC may answer sooner than the card is gone: decide renders again
  const m = S.moments[0];
  $('picking').hidden = !m;
  $('picked').hidden = !!m;
  if (!m) {
    now = null; stop(pv);
    $('picked').innerHTML = S.cuts.length || S.skipped
      ? '<b>All moments looked at</b>Change the order in Cuts, or build the short.<br><button class="go">Go to Video</button>'
      : '<b>No moments to pick</b>Nothing matches what this short picks. Change that on the PC.';
    const b = $('picked').querySelector('button');
    if (b) b.onclick = () => goTab('video');
    return;
  }
  $('p-left').textContent = `${S.moments.length} left · swipe right to accept, left to skip`;
  starShown(m);
  if (now && now.id === m.id) return;
  now = m;
  $('p-n').textContent = [cap(m.multi ? m.multi.label : m.label), weapons(m)].filter(Boolean).join(' · ');
  $('p-s').textContent = [when(m.recorded_at), `${m.seconds} s`, m.multi ? `part ${m.multi.part} of ${m.multi.of}, in ${m.multi.of} recordings` : '', m.streak ? `streak of ${m.streak}` : ''].filter(Boolean).join(' · ');
  const used = [m.posted_in.length ? 'posted in ' + m.posted_in.join(', ') : '', m.used_in.length ? 'used in ' + m.used_in.join(', ') : ''].filter(Boolean).join(', ');
  $('p-u').textContent = cap(used);        // on a small phone this one is cut short, so Skip and Accept stay in view
  $('p-x').textContent = !m.unsure ? '' : used ? ' · weapon uncertain' : 'The weapon name may be wrong';
  $('track').innerHTML = '<i></i>' + m.kill_times.map(t => `<u style="left:${along(m, t).toFixed(1)}%"></u>`).join('');
  play(pv, m, mayPlay);
  if (S.moments[1]) new Image().src = S.moments[1].thumb;
}
// How far a moment has played at t, in %. Not counted: its quiet parts, when they are left out.
const along = (m, t) => Math.min(100, Math.max(0, Quiet.played(m.parts, t) / Math.max(0.1, Quiet.seconds(m.parts)) * 100));
// Plays a moment's part of its preview, over and over.
const partsNow = new Map();           // video -> the parts it plays
function play(v, m, start) {
  partsNow.set(v, m.parts);
  v.poster = m.thumb;
  v.src = m.preview;
  v.dataset.from = m.from; v.dataset.to = m.to;
  if (start) v.play().catch(() => {});       // refused (iPhone, saving power): the big button is there
}
function stop(v) { v.pause(); if (v.hasAttribute('src')) { v.removeAttribute('src'); v.load(); } }
function stopVideos() { stop(pv); stop(cv); stop(lv); drawn = ''; $('built').pause(); now = null; opened = null; }
function loops(v, box) {
  const from = () => +v.dataset.from, to = () => +v.dataset.to;
  v.addEventListener('loadedmetadata', () => { v.currentTime = from(); });
  v.addEventListener('timeupdate', () => { if (v.currentTime >= to()) v.currentTime = from(); });
  v.addEventListener('ended', () => { v.currentTime = from(); v.play().catch(() => {}); });
  for (const e of ['play', 'pause', 'emptied']) v.addEventListener(e, () => box().classList.toggle('playing', !v.paused));
  requestAnimationFrame(function past() {         // past what is left out
    const to = v.paused || v.seeking || !partsNow.has(v) ? null : Quiet.jump(partsNow.get(v), v.currentTime);
    if (to !== null) v.currentTime = to;
    requestAnimationFrame(past);
  });
}
function toggle(v) { if (v.paused) { mayPlay = true; v.play().catch(() => {}); } else v.pause(); }
loops(pv, () => $('screen'));
requestAnimationFrame(function tick() {
  const bar = $('track').firstElementChild;
  if (now && bar) bar.style.width = along(now, pv.currentTime) + '%';
  requestAnimationFrame(tick);
});

// The star is the PC's, for every short. It shows at once; until the PC has it, an older answer doesn't take it back.
let starring = null;        // {id, on} on its way to the PC
function starShown(m) {
  if (starring && starring.id === m.id) m.starred = starring.on;
  $('star').innerHTML = `<i class="i i-star${m.starred ? '-on' : ''}"></i>`;
  $('star').setAttribute('aria-pressed', m.starred);
}
$('star').onclick = e => {
  const m = S && S.moments[0];
  if (!m || starring || card.className === 'away' || e.timeStamp - swiped < 300) return;
  const mine = starring = {id: m.id, on: !m.starred};
  starShown(m);
  change('/api/star', mine, () => { starring = null; });
};

function decide(yes) {
  const m = now;
  if (!m || card.className === 'away' || onTheirWay.has(m.id)) return;       // the card still shows the one just decided
  onTheirWay.add(m.id);
  // The next one shows at once; the PC hears of it meanwhile.
  S.moments = S.moments.filter(x => x.id !== m.id && !(yes && m.multi && x.multi && x.multi.id === m.multi.id));      // its other parts come with it
  card.className = 'away';
  card.style.transform = `translateX(${yes ? 110 : -110}%) rotate(${yes ? 8 : -8}deg)`;
  setTimeout(() => { card.className = ''; card.style.transform = ''; stamps(0); if (S && tab === 'pick') render(); }, 180);
  change(yes ? '/api/accept' : '/api/skip', {id: m.id}, () => onTheirWay.delete(m.id));
}
$('accept').onclick = () => decide(true);
$('skip').onclick = () => decide(false);
function stamps(dx) {
  card.querySelector('.y').style.opacity = Math.max(0, Math.min(1, dx / 90));
  card.querySelector('.x').style.opacity = Math.max(0, Math.min(1, -dx / 90));
}

// Swiping. The browser's own gesture, back or forward, starts at the edge of the screen: a touch that begins
// there is never a swipe of the card, and Safari is told not to act on it either. Sideways is the page's
// (touch-action: pan-y, preventDefault), up and down stays the browser's.
const EDGE = 28, FAR = 90;
let held = null, swiped = -1000;        // {id, x, y, t, dx, side: it goes sideways}; when the last one ended
// (A click: what an iPhone surely takes for a tap that may start sound.)
$('screen').onclick = e => { if (e.timeStamp - swiped > 300) toggle(pv); };
const atEdge = x => x < EDGE || x > innerWidth - EDGE;
card.addEventListener('touchstart', e => { if (atEdge(e.touches[0].clientX) && e.cancelable) e.preventDefault(); }, {passive: false});
card.addEventListener('touchmove', e => { if (held && held.side && e.cancelable) e.preventDefault(); }, {passive: false});
card.addEventListener('pointerdown', e => {
  if (held || !e.isPrimary || e.button || atEdge(e.clientX) || card.className === 'away') return;
  held = {id: e.pointerId, x: e.clientX, y: e.clientY, t: e.timeStamp, dx: 0, side: false};
});
card.addEventListener('pointermove', e => {
  if (!held || e.pointerId !== held.id) return;
  const dx = e.clientX - held.x, dy = e.clientY - held.y;
  if (!held.side) {
    if (Math.abs(dx) < 10 || Math.abs(dx) < Math.abs(dy)) return;
    held.side = true;
    card.setPointerCapture(held.id);
  }
  held.dx = dx;
  card.className = '';
  card.style.transform = `translateX(${dx}px) rotate(${dx / 40}deg)`;
  stamps(dx);
});
function letGo(e, cancelled) {
  if (!held || e.pointerId !== held.id) return;
  const h = held, fast = Math.abs(h.dx) > 40 && Math.abs(h.dx) / Math.max(1, e.timeStamp - h.t) > 0.6;
  held = null;
  if (h.side) swiped = e.timeStamp;
  if (h.side && !cancelled && (Math.abs(h.dx) > FAR || fast)) { decide(h.dx > 0); return; }
  if (h.side) { card.className = 'back'; card.style.transform = ''; stamps(0); }
}
card.addEventListener('pointerup', e => letGo(e, false));
card.addEventListener('pointercancel', e => letGo(e, true));       // the system took the gesture

// ------------------------------------------------------------ the cut list
const cv = document.createElement('video');
cv.playsInline = true; cv.setAttribute('playsinline', ''); cv.setAttribute('webkit-playsinline', '');
const screen2 = document.createElement('div');
screen2.className = 'screen';
screen2.innerHTML = '<div class="pl"><span><i class="i i-play"></i></span></div>';
screen2.prepend(cv);
screen2.onclick = () => toggle(cv);
loops(cv, () => screen2);
let drawn = '';         // what the list shows: drawn again only when it differs, or a tap just then would be lost
let opened = null, drag = null;         // the cut whose video shows (its place), and the one being moved
function renderCuts() {
  if (drag) return;
  const over = S.length > 180;        // build.SHORTS_MAX
  $('c-sum').innerHTML = S.cuts.length ? `${plural(S.cuts.length, 'cut')} · ${len(S.length)}${over ? ', over the 3:00 Shorts limit' : ''} · tap one to watch it, drag <i class="i i-grip"></i> to move it` : '';
  $('c-sum').classList.toggle('warn', over);
  if (opened !== null && !(S.cuts[opened] && !S.cuts[opened].missing)) opened = null;
  const now = JSON.stringify([S.name, S.cuts, opened]);
  if (now === drawn) { for (const b of $('cuts').querySelectorAll('button')) b.disabled = 'off' in b.dataset; return; }
  drawn = now;
  if (opened === null) stop(cv);
  const plays = !cv.paused;             // out of the page, for a moment, it stops
  $('cuts').innerHTML = S.cuts.map((c, i) => `
    <div class="cut" data-i="${i}"><div class="line">
      <div class="grip" aria-hidden="true"><i class="i i-grip"></i></div>
      <button class="open" aria-expanded="${i === opened}" ${c.missing ? 'disabled data-off' : ''}>
        <span class="pic">${c.missing ? '?' : `<img src="${esc(c.thumb)}" alt="">`}</span>
        <span class="meta"><span class="n">${i + 1}. ${c.missing ? 'Missing moment' : esc(cap(c.label) + (c.multi ? ` (part ${c.multi.part} of ${c.multi.label})` : ''))}</span><br>
          <span class="sub">${esc([c.missing ? '' : weapons(c), c.seconds + ' s'].filter(Boolean).join(' · '))}</span>${!c.missing && c.parts.length > 1 ? `<br><span class="sub">${plural(c.parts.length - 1, 'quiet part')} left out</span>` : ''}${c.text ? `<br><span class="sub">“${esc(c.text)}”</span>` : ''}</span>
      </button>
      <button class="plain rm" aria-label="Remove cut ${i + 1}"><i class="i i-close"></i></button>
    </div></div>`).join('') || '<div class="empty"><b>No cuts yet</b>Accept moments in Pick, and they come here.</div>';
  for (const el of $('cuts').querySelectorAll('.cut')) {
    const i = +el.dataset.i;
    el.querySelector('.open').onclick = () => { opened = opened === i ? null : i; renderCuts(); if (opened !== null) { mayPlay = true; play(cv, S.cuts[i], true); } };
    el.querySelector('.rm').onclick = () => { lock(); opened = null; change('/api/remove', () => ({rev: S.rev, cut: i})); };
    el.querySelector('.grip').addEventListener('pointerdown', e => grab(e, el, i));
    if (i === opened) {
      const two = document.createElement('div');
      two.className = 'two';
      two.innerHTML = `<button ${i ? '' : 'disabled data-off'}><i class="i i-up"></i>Move up</button><button ${i < S.cuts.length - 1 ? '' : 'disabled data-off'}><i class="i i-down"></i>Move down</button>`;
      two.children[0].onclick = () => moveCut(i, i - 1);
      two.children[1].onclick = () => moveCut(i, i + 1);
      el.append(screen2, two);
      if (plays) cv.play().catch(() => {});
    }
  }
}
const lock = () => { for (const b of $('cuts').querySelectorAll('button')) b.disabled = true; };      // until the PC has it: places change
function moveCut(i, to) {
  const all = S.cuts.map((_, k) => k);
  all.splice(to, 0, ...all.splice(i, 1));
  // In its new place at once.
  S.cuts.splice(to, 0, ...S.cuts.splice(i, 1));
  opened = opened === i ? to : null;
  renderCuts(); lock();
  change('/api/order', () => ({rev: S.rev, order: all}));
}
// Dragging a cut by its grip: the others make room; near the top or bottom the page scrolls along.
function grab(e, el, i) {
  if (drag || !e.isPrimary || e.button || el.querySelector('.rm').disabled || S.cuts.length < 2) return;
  if (opened !== null) { opened = null; renderCuts(); el = $('cuts').children[i]; }
  e.preventDefault();
  const rows = [...$('cuts').children], tops = rows.map(r => r.offsetTop), high = tops.length > 1 ? tops[1] - tops[0] : 0;
  drag = {id: e.pointerId, el, i, to: i, y: e.clientY, at: e.clientY, scroll: scrollY};
  el.classList.add('held');
  const move = () => {
    const dy = drag.at - drag.y + scrollY - drag.scroll, mid = tops[i] + el.offsetHeight / 2 + dy;
    el.style.transform = `translateY(${dy}px)`;
    drag.to = rows.filter((r, k) => k !== i && tops[k] + r.offsetHeight / 2 < mid).length;
    rows.forEach((r, k) => {
      if (k === i) return;
      r.classList.add('slide');
      r.style.transform = k > i && k <= drag.to ? `translateY(${-high}px)` : k < i && k >= drag.to ? `translateY(${high}px)` : '';
    });
  };
  const timer = setInterval(() => {
    const up = 110 - drag.at, down = drag.at - (innerHeight - 170);
    if (up > 0 || down > 0) { scrollBy(0, up > 0 ? -Math.min(14, up / 4) : Math.min(14, down / 4)); move(); }
  }, 16);
  const onMove = ev => { if (ev.pointerId === drag.id) { drag.at = ev.clientY; move(); } };
  const end = ev => {
    if (ev.pointerId !== drag.id) return;
    clearInterval(timer);
    removeEventListener('pointermove', onMove); removeEventListener('pointerup', end); removeEventListener('pointercancel', end);
    const to = drag.to;
    drag = null;
    drawn = '';
    if (ev.type === 'pointerup' && to !== i) moveCut(i, to); else renderCuts();
  };
  // On the window: the row the finger is on may be drawn again.
  addEventListener('pointermove', onMove); addEventListener('pointerup', end); addEventListener('pointercancel', end);
}

// ------------------------------------------------------------ the video: build, watch, save, copy
let shownVideo = '';
function renderVideo() {
  const j = S.job, st = j && j.state, busy = st === 'running' || st === 'waiting', b = S.built, text = $('b-text');
  $('b-bar').hidden = st !== 'running';
  $('b-bar').classList.toggle('busy', st === 'running' && j.progress == null);
  $('b-bar').firstElementChild.style.width = st === 'running' && j.progress != null ? (j.progress * 100).toFixed(0) + '%' : '';
  $('b-go').hidden = busy;
  $('b-cancel').hidden = !busy;
  $('b-go').textContent = b ? 'Build again' : 'Build';
  $('b-go').disabled = !S.cuts.length;
  $('b-look').disabled = st === 'running';
  text.className = '';
  if (busy) text.textContent = jobText(j);
  else if (st === 'failed') { text.className = 'bad'; text.textContent = 'Not built. ' + j.error; }
  else if (!S.cuts.length) text.textContent = 'Accept some moments first, then build the short here.';
  else if (b && b.stale) { text.className = 'warn'; text.textContent = `Changed since it was built (${when(b.built)}). Build again to get the changes.`; }
  else if (b) text.textContent = `Built ${when(b.built)} · ${(b.size / 1048576).toFixed(1)} MB`;
  else text.textContent = `${plural(S.cuts.length, 'cut')} · ${len(S.length)}. Not built yet.`;
  $('done').hidden = !b;
  if (b) drawSequel($('sq'), {name: S.name, left: S.moments.length, built: b, sequels: S.sequels}, openSequel);
  const src = b ? b.video : '';
  if (src !== shownVideo) {
    shownVideo = src;
    if (b) { $('built').src = src + '#t=0.1'; $('save').href = b.save; }          // #t: an iPhone shows a frame then
    else { $('built').removeAttribute('src'); $('built').load(); }
  }
}
// The title and description: a changed one is kept with the short, also after a new build, as on the PC. It is
// saved as you type; what the PC doesn't have yet is in `typed`, and loading never writes over it.
const TEXTS = {title: $('t-title'), description: $('t-desc')}, typed = {};       // typed: short -> {title, description}
let texts = null, textTimer = null, textSays = {};      // texts: what the PC said last, of the short shown
const unsent = (name, k) => k in (typed[name] || {});
// The dice beside the title and the arrow back (texts.ideas): there once the PC has the language model. rolling: a tap on its way, or the
// model writes; oldJob: the last time it wrote, which says nothing any more (-1: not known yet).
let rolling = false, oldJob = -1, ideaBad = '', ideaTimer = null;
const jobOf = t => (t && t.ideas.job) || {id: 0, state: ''};
function showIdeas() {
  const i = texts && texts.ideas, busy = rolling || jobOf(texts).state === 'running';
  $('tt-dice').hidden = !i || !i.there; $('tt-back').hidden = !i || !i.there && !i.back;
  $('tt-dice').disabled = busy; $('tt-back').disabled = busy || !i || !i.back;
  $('tt-dice').classList.toggle('rolling', busy);
  $('t-title-again').disabled = TEXTS.title.readOnly = busy;
  $('tt-err').textContent = ideaBad;
}
// What the PC says of them, and asked again while the model writes.
function takeIdeas(name) {
  const j = jobOf(texts);
  clearTimeout(ideaTimer);
  const look = () => { if (shown === name && tab === 'video') { ideaTimer = setTimeout(look, 3000); loadText(true); } };      // (no answer: once more)
  if (j.state === 'running') { oldJob = 0; ideaTimer = setTimeout(look, 600); }
  else {
    if (oldJob !== -1 && j.id !== oldJob) ideaBad = j.state === 'failed' ? j.error : '';
    oldJob = j.id;
  }
}
function anotherTitle(which) {
  const name = shown;
  if (rolling || !texts) return;
  rolling = true; ideaBad = ''; textSays.title = '';
  showTexts();
  sendTexts();             // one just typed becomes a title to go back to
  const sent = line.then(() => ask('/api/another-title', {name, do: which}));
  line = sent.catch(() => {});
  sent.then(t => { rolling = false; textSays.title = ''; takeTexts(name, {...t, name}); },
            e => { rolling = false; if (shown === name) { if (e.said) ideaBad = e.message; showTexts(); } again(); });
}
$('tt-dice').onclick = () => anotherTitle('roll');
$('tt-back').onclick = () => anotherTitle('back');
function showTexts() {
  showIdeas();
  for (const [k, f] of Object.entries(TEXTS)) {
    const n = f.value.length, max = texts && texts.limits[k], y = scrollY, count = $(f.id + '-n');
    count.textContent = !max ? '' : [k === 'title' && jobOf(texts).state === 'running' ? 'Writing titles…' : textSays[k], `${n} / ${max}`].filter(Boolean).join(' · ') + (n > max ? ': too long' : '');
    count.classList.toggle('bad', !!max && n > max);
    $(f.id + '-again').hidden = !texts || !texts.own.includes(k);
    f.style.height = ''; f.style.height = f.scrollHeight + 2 + 'px';
    if (scrollY !== y) scrollTo(0, y);           // the page was shorter for a moment
  }
}
function takeTexts(name, got) {
  if (shown !== name) return;
  texts = got;
  takeIdeas(name);
  for (const [k, f] of Object.entries(TEXTS)) if (!unsent(name, k) && f.value !== got[k]) f.value = got[k];
  showTexts();
}
function loadText(only) {        // only: not the thumbnail
  if (!only) loadThumb();             // phone-thumb.js
  const name = shown;
  if (!texts || texts.name !== name) {           // another short's until the PC answers
    texts = null; textSays = {}; ideaBad = ''; oldJob = -1;
    for (const [k, f] of Object.entries(TEXTS)) f.value = unsent(name, k) ? typed[name][k] : '';
    showTexts();
  }
  const got = line.then(() => ask('/api/text' + about(name)));       // in line: never what was there before a change
  line = got.catch(() => {});
  return got.then(t => takeTexts(name, {...t, name}), problem);
}
function sendTexts() {
  clearTimeout(textTimer);
  sendThumb();
  for (const name of Object.keys(typed)) {
    const body = {...typed[name]};
    const sent = line.then(() => ask('/api/text', {name, ...body}, {keepalive: true}));     // also when the page is closed
    line = sent.catch(() => {});
    sent.then(t => {
      for (const k in body) if (unsent(name, k) && typed[name][k] === body[k]) { delete typed[name][k]; if (shown === name) textSays[k] = 'Saved'; }
      if (typed[name] && !Object.keys(typed[name]).length) delete typed[name];
      takeTexts(name, {...t, name});
    }, e => {
      if (e.status === 404) delete typed[name];
      if (shown === name) { for (const k in body) textSays[k] = 'Not saved yet'; showTexts(); }
      problem(e); again();
    });
  }
}
for (const [k, f] of Object.entries(TEXTS)) {
  f.oninput = () => {
    if (k === 'title' && /[\r\n]/.test(f.value)) f.value = f.value.replace(/\s*[\r\n]+\s*/g, ' ');       // pasted: a title is one line
    (typed[shown] = typed[shown] || {})[k] = f.value;
    textSays[k] = '';
    showTexts();
    clearTimeout(textTimer); textTimer = setTimeout(sendTexts, 600);
  };
  f.onblur = () => { if (unsent(shown, k)) sendTexts(); };
  $(f.id + '-again').onclick = async () => {
    const name = shown;
    if (!await Ask.yes(`Replace your ${k}?`, 'You get the suggested one back. What you typed is lost.', {yes: 'Replace', danger: true})) return;
    if (typed[name]) delete typed[name][k];
    const sent = line.then(() => ask('/api/text', {name, again: k}));
    line = sent.catch(() => {});
    sent.then(t => { textSays[k] = ''; takeTexts(name, {...t, name}); }, problem);
  };
}
TEXTS.title.addEventListener('beforeinput', e => {       // Enter: done
  if (e.inputType === 'insertLineBreak' || e.inputType === 'insertParagraph') { e.preventDefault(); e.target.blur(); }
});
addEventListener('pagehide', sendTexts);
async function buildOr(path) {
  const name = shown;
  $('b-go').disabled = $('b-cancel').disabled = true;
  try { await line; const got = await ask(path, {name}); if (shown === name) { Object.assign(S, got); problem(null); } }
  catch (e) { problem(e); }
  $('b-cancel').disabled = false;
  if (shown === name) renderVideo();
  again();
}
$('b-go').onclick = () => buildOr('/api/build');
$('b-cancel').onclick = () => buildOr('/api/cancel');
$('b-look').onclick = () => go(`#/s/${encodeURIComponent(S.name)}/look`, true);

// Sharing a file needs https, so saving is a download, and each phone puts those somewhere else.
const SAVING = APPLE ? /CriOS|FxiOS|EdgiOS/.test(UA) ? [
  'Tap <b>Save to this iPhone</b>, and <b>Download</b> if it asks.',
  'When it is done, tap <b>Open in…</b> (or find it in the <b>Files</b> app).',
  'Tap <b>Save Video</b>. It is in <b>Photos</b> now.',
] : [
  'Tap <b>Save to this iPhone</b>, then <b>Download</b>.',
  'Open the <b>Files</b> app, then <b>Downloads</b>, and tap the video.',
  'Tap the share button (a square with an arrow up), then <b>Save Video</b>. It is in <b>Photos</b> now.',
] : [
  'Tap <b>Save to this phone</b>.',
  'If the browser says it can’t be downloaded securely, tap <b>Keep</b>: it comes from your own PC, over your own Wi-Fi.',
  'It is in the <b>Download</b> folder: in your gallery or Photos app, look for the album <b>Download</b>.',
];
$('steps').innerHTML = SAVING.map(s => `<li>${s}</li>`).join('');
$('save').textContent = APPLE ? 'Save to this iPhone' : 'Save to this phone';

// The old way to copy: the one that works without https. From a field of its own, so the page stays put.
function copy(text) {
  const t = document.createElement('textarea');
  t.value = text;
  t.readOnly = true;              // no keyboard
  t.style.cssText = 'position:fixed;top:0;left:0;width:1px;height:1px;padding:0;border:0;opacity:0;font-size:16px';
  document.body.append(t);
  t.focus({preventScroll: true});
  t.select();
  t.setSelectionRange(0, text.length);      // an iPhone needs this one
  let ok = false;
  try { ok = document.execCommand('copy'); } catch (e) { /* not copied */ }
  t.remove();
  return ok;
}
for (const b of document.querySelectorAll('[data-copy]')) {
  const says = b.textContent;
  b.onclick = () => {
    const field = $(b.dataset.copy), ok = copy(field.value);
    if (!ok) { field.focus(); field.setSelectionRange(0, field.value.length); }
    b.innerHTML = ok ? '<i class="i i-check"></i>Copied' : 'Hold the text above, then tap Copy';
    clearTimeout(b.t); b.t = setTimeout(() => b.textContent = says, ok ? 2000 : 6000);
  };
}

// ------------------------------------------------------------ keeping up with the PC
let timer = null;
const isBusy = x => x.job && ['running', 'waiting'].includes(x.job.state);
function again() {
  clearTimeout(timer);
  if (document.hidden) return;
  const busy = S ? isBusy(S) : listed && !shown && listed.shorts.some(isBusy);
  if (shown === NEW) return;
  if (busy || !$('offline').hidden) timer = setTimeout(look, busy ? 1000 : 3000);
}
async function look() {
  if (!shown || !S || !$('offline').hidden) { await (shown ? loadShort() : loadList()); return; }
  const name = shown, was = isBusy(S);
  try {
    const got = await ask('/api/build' + about(name));
    if (shown === name && S) {
      Object.assign(S, got);
      if (tab === 'video') renderVideo();
      if (was && !isBusy(S) && tab === 'video') loadText();         // it follows the new video
    }
  } catch (e) { problem(e); }
  again();
}
// Back to the page after a while: things may have changed on the PC.
document.addEventListener('visibilitychange', () => {
  if (document.hidden) { sendTexts(); pv.pause(); cv.pause(); lv.pause(); clearTimeout(timer); return; }
  if (tab === 'look' && shown) { lv.play().catch(() => {}); if (shown === NEW) return; }
  if (shown && S) line.then(() => loadShort()).then(() => { if (S && tab === 'video') loadText(); }); else route();
});

const code = location.hash.match(/^#([\w-]{20,})$/);
addEventListener('DOMContentLoaded', async () => {        // phone-new.js and phone-thumb.js are there by then
  if (code) {      // signed in already, and a new code scanned: it counts for this sign-in
    history.replaceState(null, '', '#/');
    await ask('/api/sign-in', {code: code[1]}).catch(() => {});
  }
  route();
});
