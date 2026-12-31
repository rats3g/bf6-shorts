// Remove voices, under a cut on a short's review page (bf6/voices.py): the tick, the download that the first one needs, and
// that it's being done. The page's own script draws it with the cut's audio tracks (renderAudio) and plays the result (syncMix).
'use strict';
const Voices = {
  data: null,           // api/voices: {able, installed, size, job}
  wanted: null,         // the cut that was ticked before the download
  busy: false, timer: null, seen: null, bad: '',

  // Are this cut's voices to be removed? Its own choice, else the home page's.
  off: c => c.voices ? c.voices === 'remove' : !!S.remove_voices,
  applied(c) { return this.off(c) && !!this.data && this.data.installed; },
  running() { const j = this.data && this.data.job; return !!j && j.state === 'running'; },
  mb() { return `${Math.round(this.data.size / 2 ** 20)} MB`; },

  async load() {
    const r = await req('api/voices');
    if (r.ok) this.take(await r.json());
  },
  take(got) {
    const was = this.running(), j = got.job;
    this.data = got;
    clearTimeout(this.timer);
    if (this.running()) { this.seen = j.id; this.timer = setTimeout(() => this.load().catch(() => {}), 600); }
    else if (j && j.id === this.seen) {
      this.seen = null;
      this.bad = j.state === 'failed' ? j.error : '';
      const w = this.wanted, c = w && (S.cutlist.includes(w) ? w : S.cutlist.find(x => !x.missing && x.moment_id === w.moment_id));      // (the list was loaded again)
      this.wanted = null;
      if (j.state === 'done' && c) { this.set(c, true); return; }
    }
    // While it goes on only the numbers change: a button that is drawn again as it's pressed loses the click.
    if (was && this.running() && $('vdone')) { $('vdone').textContent = this.done(); $('vbar').value = j.progress || 0; }
    else renderAudio();
  },
  done() { return `Downloading: ${Math.floor((this.data.job.progress || 0) * 100)}% of ${this.mb()}`; },
  async ask(what) {
    this.bad = '';
    const r = await req('api/voices-' + what, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'}), got = await r.json().catch(() => ({}));
    if (r.ok) this.take(got); else { this.bad = got.error || "That didn't work"; this.wanted = null; renderAudio(); }
  },
  set(c, on) {
    c.voices = on === !!S.remove_voices ? '' : on ? 'remove' : 'keep';
    solo = null;
    saveCut(); renderCut();
  },
  async tick(on) {
    const c = S.cutlist[sel];
    if (!on || this.data.installed) { this.set(c, on); return; }
    if (!await this.get(c)) renderAudio();
  },
  async get(c = null) {
    if (!await Ask.yes('Download what removes voices?', `It takes voices out of a cut's sound, such as friends in Discord that were recorded with the game. Soldiers' shouts and the announcer go too. `
      + `It runs on this PC, nothing is sent anywhere. One download of ${this.mb()}, for all your shorts.`, {yes: `Download (${this.mb()})`})) return false;
    this.wanted = c;
    await this.ask('enable');
    return true;
  },
  working(on) { this.busy = on; const el = $('vbusy'); if (el) el.hidden = !on; },

  html(c) {
    const d = this.data, on = this.off(c);
    if (!d || !d.able && !on) return '';
    const own = c.voices ? 'This cut only' : on ? 'as in the settings' : '';
    let more = `<span class="note" id="vbusy" role="status" ${this.busy && this.applied(c) ? '' : 'hidden'}>Removing voices…</span>`;
    if (this.running()) more = `<span class="note" id="vdone">${this.done()}</span>
      <progress id="vbar" max="1" value="${d.job.progress || 0}" aria-label="The download"></progress><button class="b small" onclick="Voices.ask('cancel')">Cancel</button>`;
    else if (on && !d.installed) more = `<span class="warn">Voices are still heard here, and the short can't be built: this needs a download.</span>
      ${d.able ? `<button class="b small" onclick="Voices.get()">Download (${this.mb()})</button>` : ''}`;
    return `<span class="voices"><label title="Takes out voices that were recorded with the game, such as friends in Discord. Soldiers' shouts and the announcer go too"><input type="checkbox" id="vtick"
      ${on || this.wanted && this.wanted.moment_id === c.moment_id ? 'checked' : ''} ${this.running() ? 'disabled' : ''} onchange="Voices.tick(this.checked)">Remove voices</label>
      ${own ? `<span class="note">${own}</span>` : ''}${more}${this.bad ? `<span class="warn" role="alert">${esc(this.bad)}</span>` : ''}</span>`;
  },
};
