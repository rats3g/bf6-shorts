// Ideas for a short's title (bf6/titles.py), on its review page: the dice beside the title, the arrow back, and under it what they need:
// the download that switches them on, what runs, and the titles you posted before, for the tone. One global name; the page hands over the rest.
'use strict';
const Ideas = {
  data: null,           // api/titles
  offered: false, pasting: false, tried: false, seen: null, timer: null, bad: '',
  mount(page) {         // {box, dice, back, field, req, flush, put, showing, say}
    this.page = page;
    page.dice.onclick = () => this.roll();
    page.back.onclick = () => this.ask('back');
    page.box.addEventListener('click', e => {
      const b = e.target.closest('[data-do]');
      if (!b) return;
      ({enable: () => this.ask('enable'), cancel: () => this.ask('cancel'), later: () => { this.offered = false; this.render(); },
        paste: () => { this.pasting = !this.pasting; this.render(); if (this.pasting) page.box.querySelector('textarea').focus(); },
        save: () => this.save()})[b.dataset.do]();
    });
  },
  running() { const j = this.data && this.data.job; return !!j && j.state === 'running'; },
  writing() { return this.running() && !!this.data.job.short; },

  async load() {
    const r = await this.page.req('api/titles');
    if (r.ok) this.take(await r.json());
  },
  // Shown, and without a title that's written for it: the page asks for one itself, once.
  showing() {
    if (this.data && this.data.wanted && !this.tried && !this.running() && this.page.showing()) { this.tried = true; this.ask('roll', {auto: true}); }
  },
  take(got) {
    const j = got.job;
    this.data = got;
    clearTimeout(this.timer);
    if (j && j.state === 'running') {
      this.seen = j.id;
      this.timer = setTimeout(() => this.load().catch(() => { this.timer = setTimeout(() => this.load().catch(() => {}), 3000); }), j.short ? 400 : 800);
    } else {
      if (j && j.id === this.seen) {
        this.seen = null;
        this.bad = j.state === 'failed' ? j.error : '';
        if (j.state === 'done' && !j.short) { this.offered = false; this.tried = false; }
      }
      this.page.put(got.title, got.suggested);
    }
    this.render();
    this.showing();
  },
  async ask(what, body = {}) {
    if (this.asking) return;
    this.asking = true;
    try {
      this.bad = '';
      await this.page.flush();             // a title that was just typed: it becomes one to go back to
      const r = await this.page.req('api/titles-' + what, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
      const got = await r.json().catch(() => ({}));
      if (r.ok) this.take(got);
      else { this.bad = got.error || "That didn't work"; this.render(); }
      return r.ok;
    } finally { this.asking = false; }
  },
  roll() {
    if (!this.data || this.running()) return;
    if (!this.data.installed) { this.offered = !this.offered; this.render(); return; }
    this.ask('roll');
  },
  async save() {
    if (await this.ask('pasted', {text: this.page.box.querySelector('textarea').value})) { this.pasting = false; this.render(); this.page.say('Saved: new titles go by them'); }
  },

  render() {
    const d = this.data, p = this.page, esc = s => String(s).replace(/[&<>"]/g, c => `&#${c.charCodeAt(0)};`);
    if (!d) return;
    const j = d.job, busy = this.running(), gb = (d.size / 2 ** 30).toFixed(1), writing = this.writing();
    p.dice.hidden = !d.able; p.back.hidden = !d.installed && !d.back;
    p.dice.disabled = busy; p.back.disabled = busy || !d.back;
    p.dice.classList.toggle('rolling', writing);
    p.dice.title = d.installed ? 'Another title' : 'Titles written by an AI model on this PC';
    p.field.readOnly = writing;
    let html = '';
    if (busy) html = `<div class="ttrow"><span class="sub">${writing ? 'Writing titles…' : `Downloading: ${Math.floor((j.progress || 0) * 100)}% of ${gb} GB`}</span>
      ${writing ? '' : `<progress max="1" value="${j.progress || 0}"></progress>`}<button class="b small" data-do="cancel">Cancel</button></div>`;
    else if (!d.installed && this.offered) html = `<div class="sub">An AI model can write titles from what happens in the short: its kills, weapons and what you called it, in the tone of titles you
      posted before. It runs on this PC, nothing is sent anywhere. It needs a one-time download of ${gb} GB: Google's
      <a href="https://huggingface.co/google/gemma-4-12B-it-qat-q4_0-gguf" target="_blank" rel="noopener">Gemma 4 12B</a> (Apache 2.0), best with a graphics card of 8 GB or more.</div>
      <div class="ttrow"><button class="b small" data-do="enable">Download (${gb} GB)</button><button class="b small" data-do="later">Not now</button></div>`;
    if (this.bad) html += `<div class="ttbad" role="alert">${esc(this.bad)}</div>`;
    if (d.installed && !busy) html += `<div class="ttrow"><button class="lnk" data-do="paste" aria-expanded="${this.pasting}">Titles you posted before…</button></div>`
      + (this.pasting ? `<div class="sub">New titles go by the tone of these. What you upload from here, or write yourself above, counts already: paste older ones, one a line.</div>
      <textarea rows="5" maxlength="10000" spellcheck="false" aria-label="Titles you posted before, one a line">${esc(d.pasted)}</textarea><div class="ttrow"><button class="b small" data-do="save">Save</button></div>` : '');
    if (p.box.dataset.html === html) return;
    const typed = p.box.querySelector('textarea');         // still being pasted when something else is drawn
    p.box.innerHTML = html; p.box.dataset.html = html;
    const now = p.box.querySelector('textarea');
    if (typed && now) now.value = typed.value;
  },
};
