// Which moments a short gets and the time around their kills, as form rows for the two pages that
// edit them: the recipes and styles page (a recipe file) and a short's review page (that short's own
// copy, its Change… panel). Needs style.js (getPath, putPath) and the page's esc.
'use strict';
const RecipeForm = {
  picks: String.raw`
<label for="r-kills">Kills at least</label>
<div><input type="number" id="r-kills" data-k="kills_min" min="1" max="99" step="1"><span class="hint">in the moment (2 a double, 3 a triple, ...)</span></div>
<label for="r-streak">Kill streak at least</label>
<div><input type="number" id="r-streak" data-k="streak_min" min="0" max="999" step="1"><span class="hint">kills in the same life; 0 for any. With 1 kill above: every moment of those lives</span></div>
<label for="r-wmode">Weapons</label>
<div class="inl">
  <select id="r-wmode"><option value="any">Any weapon</option><option value="pick">Only these…</option></select>
  <span id="r-pick" class="inl"><span id="r-chips" class="inl"></span>
    <input type="text" id="r-wpn" list="r-wlist" placeholder="Add a weapon" aria-label="Add a weapon" spellcheck="false" autocomplete="off"
      onchange="RecipeForm.add()" onkeydown="if (event.key === 'Enter') { event.preventDefault(); RecipeForm.add(); }"></span>
  <datalist id="r-wlist"></datalist>
</div>
<label for="r-rmode">Recorded</label>
<div class="inl">
  <select id="r-rmode"><option value="any">Any time</option><option value="since">Within the last…</option><option value="between">Between…</option></select>
  <span id="r-since-s" class="inl"><input type="text" id="r-since" aria-label="Within the last" placeholder="18h, 3d or 2w" style="width:110px" spellcheck="false"></span>
  <span id="r-between-s" class="inl"><input type="datetime-local" id="r-from" aria-label="From"> and <input type="datetime-local" id="r-to" aria-label="To"></span>
</div>
<div class="full sub" id="r-newshort">New short's own time range replaces this one; with <i>Any time</i> there, the short keeps this one.</div>
<label for="r-conf" class="conf">Confidence at least</label>
<div class="conf"><input type="number" id="r-conf" data-k="confidence_min" min="0" max="1" step="0.05"><span class="hint">0 to 1: leaves out moments whose weapon name is less certain</span></div>`,
  cuts: String.raw`
<label for="r-before">Seconds before</label>
<div><input type="number" id="r-before" data-k="padding.before" min="0" max="60" step="0.5"><span class="hint">before the first kill</span></div>
<label for="r-after">Seconds after</label>
<div><input type="number" id="r-after" data-k="padding.after" min="0" max="60" step="0.5"><span class="hint">after the last kill</span></div>
<label for="r-death">When I die</label>
<div><label><input type="checkbox" id="r-death" data-k="end_before_death"> End the cut just before it</label><span class="hint">if that is in the seconds after; the last kill always shows</span></div>
<label for="r-quiet">Between kills</label>
<div><label><input type="checkbox" id="r-quiet" data-k="leave_out_quiet"> Leave out quiet parts</label><span class="hint">what is over 1 s after a kill and over 1.5 s before the next</span></div>`,
  root: null, weapons: [], picked: [], changed: null,
  // root: the element holding the rows (and any other data-k fields of a recipe); changed: called
  // when a weapon is added or taken out, which no input event tells.
  mount(root, changed) { this.root = root; this.changed = changed; },
  $: id => document.getElementById(id),
  fields() { return this.root.querySelectorAll('[data-k]'); },
  shown: (end, v) => { v = String(v || ''); return v.length === 10 ? v + (end === 'to' ? 'T23:59' : 'T00:00') : v.slice(0, 16); },    // a date in its field; a day is all of it
  offer(weapons) {
    this.weapons = weapons;
    this.$('r-wlist').innerHTML = weapons.map(w => `<option value="${esc(w)}">`).join('');
  },
  fill(d) {
    this.fields().forEach(el => {
      const v = getPath(d, el.dataset.k);
      if (el.type === 'checkbox') el.checked = !!v; else el.value = v == null ? '' : v;
    });
    const any = d.weapons === 'any' || d.weapons == null, rec = d.recorded || {};
    this.$('r-wmode').value = any ? 'any' : 'pick';
    this.$('r-wpn').value = '';
    this.picked = any ? [] : [].concat(d.weapons).map(String);
    this.chips();
    this.$('r-rmode').value = rec.since ? 'since' : (rec.from || rec.to ? 'between' : 'any');
    this.$('r-since').value = rec.since || '';
    this.$('r-from').value = this.shown('from', rec.from);
    this.$('r-to').value = this.shown('to', rec.to);
    this.refresh();
  },
  // The form's settings on a copy of d (which may have settings the form doesn't show).
  collect(d) {
    const was = d.recorded || {}, mode = this.$('r-rmode').value, rec = {};
    d = JSON.parse(JSON.stringify(d));
    this.fields().forEach(el =>
      putPath(d, el.dataset.k, el.type === 'checkbox' ? el.checked : el.type === 'number' && el.value !== '' ? Number(el.value) : el.value));
    d.weapons = this.$('r-wmode').value === 'any' ? 'any' : [...this.picked];
    if (mode === 'since') rec.since = this.$('r-since').value.trim();
    if (mode === 'between') for (const k of ['from', 'to']) {
      const v = this.$('r-' + k).value;       // not touched: as it was, its seconds too
      if (v) rec[k] = was[k] && v === this.shown(k, was[k]) ? was[k] : v;
    }
    d.recorded = rec;
    return d;
  },
  // Only the fields that go with what is chosen.
  refresh() {
    this.$('r-pick').hidden = this.$('r-wmode').value !== 'pick';
    this.$('r-since-s').hidden = this.$('r-rmode').value !== 'since';
    this.$('r-between-s').hidden = this.$('r-rmode').value !== 'between';
  },
  add() {
    const t = this.$('r-wpn').value.trim();
    if (!t) return;
    const w = this.weapons.find(x => x.toLowerCase() === t.toLowerCase()) || t;
    if (!this.picked.some(x => x.toLowerCase() === w.toLowerCase())) this.picked.push(w);
    this.$('r-wpn').value = '';
    this.chips(); this.changed();
  },
  drop(i) { this.picked.splice(i, 1); this.chips(); this.changed(); },
  chips() {
    this.$('r-chips').innerHTML = this.picked.map((w, i) =>
      `<span class="wchip">${esc(w)}<button type="button" data-once onclick="RecipeForm.drop(${i})" title="Remove" aria-label="Remove ${esc(w)}"><i class="i i-close"></i></button></span>`).join('');
  },
};
