// Subtitles on a short's review page (bf6/speech.py): switching them on (the download), making them, and the lines of a cut:
// as blocks under its timeline, to move and stretch, and in a list beside it with their times and texts. The page's own script calls
// it: render with the editor, drawLanes and drag with the timeline, follow with the playhead, forCut for the preview.
'use strict';
const Subs = {
  data: null,             // api/subtitles
  picked: null,           // the id of a line
  waiting: new Map(),     // changes not sent yet: id -> {clip, line}, without a line for a removed one
  edits: 0, timer: null, seen: null, until: null, listed: '',
  NOTE: 'bf6-subtitles-note',

  // ---------------------------------------------------------- what there is
  cut: () => sel === null || !S.cutlist[sel] || S.cutlist[sel].missing ? null : S.cutlist[sel],
  clip(c) { return this.data && this.data.clips[c.clip] || {lines: [], voices: {}}; },
  lines(c) { return this.clip(c).lines; },
  forCut(c) { return this.lines(c).filter(x => x.end > c.in && x.start < c.out); },
  line(id = this.picked) { const c = this.cut(); return c && this.lines(c).find(x => x.id === id); },
  look: () => own ? own.data.subtitles : S.own_style.data.subtitles,
  called(v) { return String(this.look()[v].track || '').trim() || (v === 'voice_1' ? 'Voice 1' : 'Voice 2'); },
  // Whether a cut's voices have all been listened to: null when its recording has none of their tracks.
  made(c) {
    const vs = Object.values(this.clip(c).voices).filter(v => v.track);
    const a = Math.min(c.preview_start, c.in), b = Math.max(c.preview_end, c.out);
    return vs.length ? vs.every(v => v.made.some(([x, y]) => x <= a + 0.05 && y >= b - 0.05)) : null;
  },
  running() { const j = this.data && this.data.job; return !!j && j.state === 'running'; },
  id: () => [...crypto.getRandomValues(new Uint8Array(4))].map(x => x.toString(16).padStart(2, '0')).join(''),

  // ---------------------------------------------------------- the tool
  async load() {
    let got, n;
    do {
      await this.flush();
      n = this.edits;
      const r = await req('api/subtitles');
      got = await r.json().catch(() => ({}));
      if (!r.ok) { this.data = null; this.broken(got.error || "The subtitles can't be read"); return; }
    } while (n !== this.edits);
    this.take(got);
  },
  broken(why) {            // a mistake in subtitles.json, say
    if (!$('stop')) this.mount();
    $('stop').innerHTML = `<div class="sbad" role="alert">${esc(why)}</div>`; $('stop').dataset.html = '';
    $('slist').innerHTML = this.listed = '';
    $('sadd').hidden = true;
    this.drawLanes(); drawStage();
  },
  take(got) {
    const draft = this.data && Object.entries(this.data.clips).flatMap(([clip, c]) => c.lines.filter(x => x.draft).map(line => ({clip, line})));
    this.data = got;
    for (const {clip, line} of draft || []) if (got.clips[clip]) got.clips[clip].lines.push(line);       // still being typed
    const j = got.job;
    if (j && j.state === 'running') { this.seen = j.id; clearTimeout(this.timer); this.timer = setTimeout(() => this.load().catch(() => {}), 700); }
    else if (j && j.id === this.seen) { this.seen = null; this.over(j); }
    this.names = VOICES.map(v => this.called(v)).join('|');
    this.render(); drawStage();
  },
  over(j) {
    if (j.state === 'stopped') status('Cancelled');
    if (j.state !== 'done') return;
    if (!j.short) { say('Subtitles are enabled: now make them'); return; }
    const r = j.result || {}, none = r.without || [];
    if (S.built || S.draft.made) refreshBuild();
    if (none.length) say(`${none.length > 1 ? `${none.length} recordings have` : `${none[0]} has`} no track with the name of a voice: pick one in the Subtitles tab`);
    else say(r.lines ? `${r.lines} subtitle line${r.lines === 1 ? '' : 's'} made. Check them: names and shouting often come out wrong` : 'Nothing was said there');
  },
  async ask(what, body = {}) {
    await this.flush();
    const r = await req('api/subtitles-' + what, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
    const got = await r.json().catch(() => ({}));
    if (!r.ok) { say(got.error || "That didn't work"); return false; }
    this.take(got);
    return true;
  },
  turnOn() {              // in the short's own style
    if (this.look().enabled) return;
    const d = JSON.parse(JSON.stringify(own.data));
    d.subtitles.enabled = true;
    setOwn(d); StyleForm.fill(d); styleShown(); queueStyle();
  },
  async make(moments, redo = false, voice = null) {
    if (redo) {
      const mine = S.cutlist.filter(c => !c.missing && moments.includes(c.moment_id)).flatMap(c =>
        this.lines(c).filter(x => x.hand && x.end > Math.min(c.preview_start, c.in) && x.start < Math.max(c.preview_end, c.out)));
      if (mine.length && !await Ask.yes('Make them again?', `The ${mine.length === 1 ? 'line' : new Set(mine).size + ' lines'} you changed or added by hand will be lost.`, {yes: 'Make again', danger: true})) return;
    }
    this.turnOn();
    await flushStyle();
    if (stErr) { openStyle(); return; }
    await saving;
    await this.ask('make', {moments, redo, ...(voice && {voice})});
  },
  async pickTrack(voice, n) {
    const c = this.cut(), had = S.cutlist.filter(x => !x.missing && Object.values(this.clip(x).voices).some(v => v.made.length));
    const mine = this.lines(c).filter(x => x.voice === voice && x.hand).length;
    if (mine && !await Ask.yes(`Listen to another track for ${this.called(voice)}?`, 'The lines of this recording that you changed by hand will be lost.', {yes: 'Listen again', danger: true})) { this.render(true); return; }
    await flushStyle();
    if (!await this.ask('track', {clip: c.clip, voice, track: n})) { this.render(true); return; }
    const again = had.filter(x => this.made(x) === false).map(x => x.moment_id);
    if (again.length) await this.make([...new Set(again)], false, voice);
  },

  // The names of the voices' tracks were changed: other tracks, perhaps.
  styleSaved() {
    const now = VOICES.map(v => this.called(v)).join('|'), was = this.names;
    this.names = now;
    if (was !== undefined && was !== now) this.load().catch(() => {});
  },

  // ---------------------------------------------------------- changes to lines
  change(x, now = false) {          // sends the line as it is, soon
    if (x.draft && !x.text.trim()) return;
    delete x.draft; x.hand = true;
    this.edits++;
    this.waiting.set(x.id, {clip: this.cut().clip, line: x});
    clearTimeout(this.sending);
    const send = () => this.flush().catch(() => {});       // no answer: review.html sends them when there is one again
    if (now) send(); else this.sending = setTimeout(send, 500);
  },
  bodies() {
    const by = {};
    for (const [id, {clip, line}] of this.waiting) {
      const b = by[clip] = by[clip] || {clip, put: [], remove: []};
      if (line) b.put.push({...line}); else b.remove.push(id);
    }
    return Object.values(by);
  },
  async flush() {
    clearTimeout(this.sending);
    const all = this.bodies(), sent = this.waiting;
    this.waiting = new Map();
    let ok = true;
    try { for (const b of all) ok = await post('api/subtitles-line', b) && ok; }
    catch (e) { this.waiting = new Map([...sent, ...this.waiting]); throw e; }      // sending one twice does no harm
    if (!ok) setTimeout(() => this.load().catch(() => {}));
    await saving;       // also what was on its way already
    return ok;
  },
  leave() {
    for (const b of this.bodies()) leaveWith('api/subtitles-line', b);
    this.flush().catch(() => {});
  },
  async remove(x) {
    const c = this.cut(), had = {...x, text: x.text.trim() || x.was || '', hand: !!x.hand};
    this.clip(c).lines = this.lines(c).filter(y => y !== x);
    this.waiting.delete(x.id); this.edits++;
    if (this.picked === x.id) this.picked = null;
    this.render(); drawStage();
    if (x.draft) return;
    delete had.was;
    this.waiting.set(x.id, {clip: c.clip});
    if (await this.flush().catch(() => false))
      offerUndo('Removed a subtitle', () => post('api/subtitles-line', {clip: c.clip, put: [had]}));
  },
  add() {
    const c = this.cut(), near = this.line(), t = Math.max(c.in, Math.min(abs(), c.out - 0.5));
    const has = VOICES.filter(v => this.clip(c).voices[v]?.track), free = v => !this.lines(c).some(x => x.voice === v && x.start <= t + 0.2 && x.end > t);
    const all = [...new Set([near && near.voice, ...has, 'voice_1'].filter(Boolean))], voice = all.find(free) || all[0];
    const mine = this.lines(c).filter(x => x.voice === voice), at = mine.find(x => x.start <= t + 0.2 && x.end > t);
    const start = at ? at.end : t, next = Math.min(c.preview_end, ...mine.filter(x => x.start > start + 0.01).map(x => x.start));
    if (next - start < 0.2) { status('There is no room for a line here: move the playhead', 4000); return; }
    const x = {id: this.id(), voice, start: +start.toFixed(2), end: +Math.min(start + 1.5, next).toFixed(2), text: '', draft: true};
    if (!this.data.clips[c.clip]) return;
    this.lines(c).push(x);
    this.pick(x, false);
    $('subs').querySelector(`[data-line="${x.id}"] .stx`)?.focus();
  },
  pick(x, seek = true) {
    this.picked = x.id;
    if (seek && vid) { vid.pause(); delete vid.dataset.loop; this.goTo(x); }
    this.render(); drawStage();
    $('subs').querySelector('.srow.on')?.scrollIntoView({block: 'nearest'});
  },
  goTo(x) {               // where it starts, or the cut that it's in
    const c = this.cut(), at = x.start < c.in && x.end > c.in ? c.in : x.start;
    vid.currentTime = Math.max(0, at - c.preview_start + 0.001);
  },
  // Where a line of the same voice before and after it ends and starts: a dragged one stops there.
  room(c, x) {
    const mine = this.lines(c).filter(y => y.voice === x.voice && y !== x);
    return [Math.max(c.preview_start, ...mine.filter(y => y.start < x.start).map(y => Math.min(y.end, x.start))),
            Math.min(c.preview_end, ...mine.filter(y => y.start >= x.start).map(y => Math.max(y.start, x.end)))];
  },
  setTime(x, which, t) {
    const v = +Math.max(0, t).toFixed(2);
    if (!Number.isFinite(v) || (which === 'start' ? v >= x.end - 0.05 : v <= x.start + 0.05)) { status('A line has to end after it starts', 4000); this.render(true); return; }
    x[which] = v;
    this.change(x, true); this.render(true); drawStage();
  },
  playLine(x) {
    stopAll();
    vid.currentTime = Math.max(0, x.start - this.cut().preview_start); this.until = x.end;
    vid.play();
  },

  // ---------------------------------------------------------- under the timeline
  drawLanes() {
    const c = this.cut(), box = $('lanes');
    if (!box || !c) return;
    const vs = VOICES.filter(v => this.clip(c).voices[v]?.track || this.lines(c).some(x => x.voice === v));
    box.hidden = !this.data || !vs.some(v => this.clip(c).voices[v]?.made.length || this.lines(c).some(x => x.voice === v));
    if (box.hidden) { box.innerHTML = ''; return; }
    box.classList.toggle('off', !this.look().enabled);
    box.innerHTML = vs.map(v => `<div class="lane" data-voice="${v}" title="${esc(this.called(v))}">` + this.lines(c)
      .filter(x => x.voice === v && x.end > c.preview_start && x.start < c.preview_end).map(x =>
        `<div class="sblk${x.id === this.picked ? ' on' : ''}${partsIn(c).some(([a, b]) => x.end > a && x.start < b) ? '' : ' out'}" data-line="${x.id}"
          style="${placed(c, Math.max(x.start, c.preview_start), Math.min(x.end, c.preview_end))};--c:${esc(this.look()[v].color || '#ffffff')}"
          title="${esc(x.text)}"><i data-edge="start"></i><span>${esc(x.text)}</span><i data-edge="end"></i></div>`).join('') + '</div>').join('')
      + '<div class="lhead" id="lhead"></div>';
    this.follow();
  },
  drag(e) {
    const el = e.target.closest('.sblk'), c = this.cut();
    if (!c || e.button > 0) return;
    if (!el) { vid.currentTime = tlTime(e) - c.preview_start; return; }
    e.preventDefault();
    document.activeElement?.blur?.();
    const x = this.line(el.dataset.line), edge = e.target.dataset.edge, [lo, hi] = this.room(c, x), from = {start: x.start, end: x.end}, at = tlTime(e), px = e.clientX;
    let moved = false;
    this.picked = x.id;
    if (side !== 'u') { side = 'u'; renderSide(); }
    $('lanes').querySelectorAll('.sblk').forEach(b => b.classList.toggle('on', b === el));
    el.setPointerCapture(e.pointerId);
    vid.pause(); delete vid.dataset.loop;
    const move = ev => {
      if (!moved && Math.abs(ev.clientX - px) < 3) return;
      moved = true;
      let d = tlTime(ev) - at;
      if (edge === 'start') x.start = Math.max(lo, Math.min(from.start + d, x.end - 0.2));
      else if (edge === 'end') x.end = Math.min(hi, Math.max(from.end + d, x.start + 0.2));
      else { d = Math.max(lo - from.start, Math.min(d, hi - from.end)); x.start = from.start + d; x.end = from.end + d; }
      const a = Math.max(x.start, c.preview_start);
      el.style.left = pct(c, a); el.style.width = `calc(${pct(c, Math.min(x.end, c.preview_end))} - ${pct(c, a)})`;
      vid.currentTime = Math.max(0, (edge === 'end' ? x.end - 0.02 : x.start + 0.001) - c.preview_start);
    };
    const up = ev => {
      for (const [k, f] of [['pointermove', move], ['pointerup', up], ['pointercancel', up]]) el.removeEventListener(k, f);
      x.start = +x.start.toFixed(2); x.end = +x.end.toFixed(2);
      if (moved && (x.start !== from.start || x.end !== from.end)) { this.change(x, true); this.pick(x, false); } else this.pick(x, !moved);
    };
    for (const [k, f] of [['pointermove', move], ['pointerup', up], ['pointercancel', up]]) el.addEventListener(k, f);
  },
  follow() {              // the playhead
    const c = this.cut(), h = $('lhead');
    if (!c || !vid) return;
    const t = abs();
    if (h) h.style.left = pct(c, t);
    if (!this.data) return;
    if (this.until !== null) {
      if (t >= this.until) { if (t < this.until + 0.6) vid.pause(); this.until = null; }
      else if (vid.paused && vid.readyState > 2 && !vid.seeking) this.until = null;
    }
    const now = new Set(subtitlesAt(this.lines(c), c.preview_start, c.preview_end, t).map(x => x.id));
    $('subs')?.querySelectorAll('.srow').forEach(r => r.classList.toggle('now', now.has(r.dataset.line)));
  },

  // ---------------------------------------------------------- the panel
  mount() {
    const box = $('subs');
    box.innerHTML = `<div id="stop"></div><div id="slist"></div><button class="b small" id="sadd" data-do="add" title="A line of your own, from the playhead on">Add line</button>`;
    const at = e => { const r = e.target.closest('.srow'); return r && this.line(r.dataset.line); };
    box.addEventListener('click', e => {
      const b = e.target.closest('[data-do]'), x = at(e), c = this.cut();
      if (!b) { if (x && !e.target.closest('input')) this.pick(x); return; }
      const all = () => [...new Set(S.cutlist.filter(k => !k.missing).map(k => k.moment_id))];
      ({
        enable: () => this.ask('enable'), cancel: () => this.ask('cancel'), show: () => this.turnOn(),
        make: () => this.make([c.moment_id]), again: () => this.make([c.moment_id], true), all: () => this.make(all()),
        style: () => { openStyle(); $('s-su').scrollIntoView({block: 'start'}); },
        note: () => { try { localStorage.setItem(this.NOTE, '1'); } catch (err) { /* asked again then */ } this.render(); },
        prev: () => stepCut(-1), next: () => stepCut(1), add: () => this.add(), play: () => this.playLine(x),
        start: () => this.setTime(x, 'start', abs()), end: () => this.setTime(x, 'end', abs()),
        voice: () => { x.voice = VOICES.find(v => v !== x.voice); this.change(x, true); this.pick(x, false); }, remove: () => this.remove(x),
      })[b.dataset.do]();
    });
    box.addEventListener('focusin', e => {
      const x = at(e);
      if (!x || !e.target.matches('input')) return;
      if (e.target.classList.contains('stx')) x.was = x.text;
      if (this.picked === x.id) return;
      this.picked = x.id;
      box.querySelectorAll('.srow').forEach(r => r.classList.toggle('on', r.dataset.line === x.id));
      vid.pause(); this.goTo(x);
      this.listed = this.listHtml(this.cut());
      this.drawLanes();
    });
    box.addEventListener('input', e => {
      const x = at(e);
      if (!x || !e.target.classList.contains('stx')) return;
      x.text = e.target.value;
      if (x.text.trim()) this.change(x);
      this.listed = this.listHtml(this.cut());      // what the list shows now: typing must not draw it again
      this.drawLanes(); drawStage();
    });
    box.addEventListener('change', e => {
      const x = at(e), el = e.target;
      if (el.dataset.track) { this.pickTrack(el.dataset.track, +el.value); return; }
      if (x && el.dataset.time) this.setTime(x, el.dataset.time, this.seconds(el.value));
    });
    box.addEventListener('focusout', e => {
      const x = at(e);
      if (x && e.target.classList.contains('stx') && !x.text.trim()) setTimeout(() => this.remove(x));      // emptied: gone
    });
    box.addEventListener('keydown', e => {
      const x = at(e);
      if (!x || !e.target.matches('input')) return;
      if (e.key === 'Enter') e.target.blur();
      if (e.key === 'Escape') { if (e.target.dataset.time) e.target.value = this.time(x[e.target.dataset.time]); e.target.blur(); }
      if (e.target.dataset.time && (e.key === 'ArrowUp' || e.key === 'ArrowDown')) {
        e.preventDefault();
        const which = e.target.dataset.time, id = x.id;
        this.setTime(x, which, x[which] + (e.key === 'ArrowUp' ? 0.1 : -0.1));
        $('subs').querySelector(`[data-line="${id}"] [data-time="${which}"]`)?.focus();
      }
    });
  },
  time: t => `${Math.floor(Math.round(t * 100) / 6000)}:${(Math.round(t * 100) % 6000 / 100).toFixed(2).padStart(5, '0')}`,
  seconds(s) {            // "1:02.5", "62.5" or "62,5"
    const m = String(s).trim().replace(',', '.').match(/^(?:(\d+):)?(\d+(?:\.\d*)?)$/);
    return m ? +(m[1] || 0) * 60 + +m[2] : NaN;
  },
  listHtml(c) {
    return this.lines(c).filter(x => x.id === this.picked || x.end > c.in && x.start < c.out).sort((a, b) => a.start - b.start || (a.voice < b.voice ? -1 : 1)).map(x => `
      <div class="srow${x.id === this.picked ? ' on' : ''}" data-line="${x.id}">
        <button class="sv" data-do="voice" style="--c:${esc(this.look()[x.voice].color || '#ffffff')}" title="${esc(this.called(x.voice))}: click to give it to ${esc(this.called(VOICES.find(v => v !== x.voice)))}" aria-label="Said on ${esc(this.called(x.voice))}: change that"></button>
        <input type="text" class="stx" maxlength="200" value="${esc(x.text)}" aria-label="Text" placeholder="What is said" spellcheck="false">
        <button class="sx" data-do="remove" data-once title="Remove this line" aria-label="Remove this line"><i class="i i-close"></i></button>
        <div class="stl"><input type="text" class="stm tabnum" data-time="start" value="${this.time(x.start)}" aria-label="Starts at" title="Starts at, in the recording. Arrow up and down: 0.1 s"> to
          <input type="text" class="stm tabnum" data-time="end" value="${this.time(x.end)}" aria-label="Ends at" title="Ends at, in the recording. Arrow up and down: 0.1 s">
          <button class="b small" data-do="start" title="It starts at the playhead">Start here</button><button class="b small" data-do="end" title="It ends at the playhead">End here</button><button class="b small" data-do="play" title="Play just this line">Play</button></div></div>`).join('');
  },
  topHtml(c) {
    const d = this.data, j = d.job, mb = (d.size / 2 ** 20).toFixed(0), busy = this.running();
    const bad = j && j.state === 'failed' ? `<div class="sbad" role="alert">${esc(j.error)}</div>` : '';
    if (busy && !j.short) return `<div class="shd"><span class="note">Downloading: ${Math.floor((j.progress || 0) * 100)}% of ${mb} MB</span>
      <progress max="1" value="${j.progress || 0}"></progress><button class="b small" data-do="cancel">Cancel</button></div>`;
    if (!d.installed) return `<div class="note">${d.able ? `What you and your friends say, as text on the video. It's made on this PC, and no sound leaves it. It needs a one-time download: the speech model
      <a href="https://huggingface.co/moondream/parakeet-ultra" target="_blank" rel="noopener">Parakeet Ultra</a> by Moondream (CC BY 4.0).` : "The program that makes them doesn't run on this system."}</div>${d.able ? `<div class="shd"><button class="b" data-do="enable">Enable subtitles (${mb} MB)</button></div>` : ''}${bad}`;
    const cuts = S.cutlist.filter(k => !k.missing), made = this.made(c), left = cuts.filter(k => this.made(k) === false).length, tracks = c.tracks || [];
    const voices = VOICES.filter(v => String(this.look()[v].track || '').trim());
    let html = `<div class="shd"><button class="b small" data-do="prev" aria-label="The cut before" title="The cut before" ${S.cutlist.slice(0, sel).some(k => !k.missing) ? '' : 'disabled'}><i class="i i-left"></i></button>
      <span class="tabnum">Cut ${sel + 1} of ${S.cutlist.length}</span><button class="b small" data-do="next" aria-label="The next cut" title="The next cut" ${S.cutlist.slice(sel + 1).some(k => !k.missing) ? '' : 'disabled'}><i class="i i-right"></i></button>
      <span class="grow"></span><button class="lnk" data-do="style" title="Their font, size, colors and places">Font, colors, position…</button></div><div class="shd">`;
    if (busy) html += `<span class="note">Listening to ${esc(j.short === S.short ? 'this short' : j.short)}…</span><button class="b small" data-do="cancel">Cancel</button>`;
    else {
      if (made === false) html += `<button class="b small" data-do="make">Make for this cut</button>`;
      if (made) html += `<button class="b small" data-do="again" title="Listen to this cut again, and replace its lines">Make again</button>`;
      if (left > (made === false ? 1 : 0)) html += `<button class="b small" data-do="all">Make for ${left === cuts.length ? `all ${left} cuts` : `the ${left} cut${left === 1 ? '' : 's'} without`}</button>`;
    }
    html += '</div>' + bad;
    if (tracks.length && voices.length) html += `<div class="shd">${voices.map(v => {
      const now = this.clip(c).voices[v]?.track || 0;
      return `<label><i class="dot" style="--c:${esc(this.look()[v].color || '#ffffff')}"></i>${esc(this.called(v))} is on
        <select data-track="${v}" ${busy ? 'disabled' : ''} title="Recorders sometimes name tracks wrong: Solo one under the timeline to hear what is on it. Used for all recordings with the same track names">
        <option value="0">no track</option>${tracks.map(t => `<option value="${t.n}" ${t.n === now ? 'selected' : ''}>track ${t.n}${t.label ? ': ' + esc(t.label) : ''}</option>`).join('')}</select></label>`; }).join('')}</div>`;
    if (made && tracks.some(t => /^track ?\d+$/i.test(t.label))) html += '<div class="note">Is it the game that speaks here, or a song? Then the recorder gave its tracks the wrong names: pick another one.</div>';
    if (made === null) html += `<div class="note">${c.clip_gone ? "This cut's recording is missing: it can't be listened to."
      : !voices.length ? 'Both voices are without a track name in the Style tab.'
      : tracks.length < 2 ? 'This recording has everything mixed on one track. Subtitles work best with your microphone or voice chat on a track of its own.'
      : `None of its tracks is called ${esc(voices.map(v => this.called(v)).join(' or '))}: pick the right one.`}</div>`;
    const lines = this.lines(c).length;
    if (lines && !this.look().enabled) html += `<div class="note warn">This short's style has subtitles off. <button class="lnk" data-do="show">Show them</button></div>`;
    let told = false;
    try { told = !!localStorage.getItem(this.NOTE); } catch (e) { /* told again */ }
    if (lines && !told) html += `<div class="note">What your friends say in voice chat ends up as text in a public video: make sure they're fine with that. <button class="lnk" data-do="note">Got it</button></div>`;
    return html;
  },
  render(fresh = false) {
    const c = this.cut();
    if (!this.data) return;
    if (!$('stop')) this.mount();
    const top = c || !this.data.installed || this.running() && !this.data.job.short ? this.topHtml(c)
      : `<div class="note">${S.cutlist.length ? 'Pick a cut that still has its moment.' : 'Accept some moments first: a cut can have subtitles.'}</div>`, list = c ? this.listHtml(c) : '';
    $('sadd').hidden = !c || !this.data.installed && !this.lines(c).length;
    if (fresh || $('stop').dataset.html !== top) { $('stop').innerHTML = top; $('stop').dataset.html = top; }
    if (fresh || this.listed !== list) { $('slist').innerHTML = list; this.listed = list; }
    this.drawLanes();
  },
};
