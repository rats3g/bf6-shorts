// A style's settings as a form, for the three pages that edit them: the recipes and styles page
// (a style file), a short's review page (that short's own changes to its style) and the phone page
// (the same, phone-new.js). And drawStyled, the live picture of a cut in a style of the last two.
// No inline handlers here: the phone page's Content-Security-Policy refuses them.
'use strict';
const getPath = (o, p) => p.split('.').reduce((a, k) => a == null ? undefined : a[k], o);
function putPath(o, p, v) {
  const ks = p.split('.'); let a = o;
  for (const k of ks.slice(0, -1)) { if (a[k] == null || typeof a[k] !== 'object') a[k] = {}; a = a[k]; }
  a[ks[ks.length - 1]] = v;
}

const StyleForm = {
  // Fields: data-k is the setting's path in the style, data-w its path in overlays.watermark
  // (null when there is none, so not a plain path).
  html: String.raw`
<fieldset>
  <legend>Video</legend>
  <div class="f">
    <label for="s-size">Size</label>
    <div class="inl">
      <select id="s-size">
        <option value="1080x1920">Vertical for Shorts, 1080×1920</option>
        <option value="1440x2560">Vertical 2K, 1440×2560</option>
        <option value="2160x3840">Vertical 4K, 2160×3840</option>
        <option value="1920x1080">16:9, 1920×1080</option>
        <option value="2560x1440">16:9, 2560×1440</option>
        <option value="1280x720">16:9, 1280×720</option>
        <option value="1080x1080">Square, 1080×1080</option>
        <option value="custom">Other…</option>
      </select>
      <span id="s-custom" class="inl"><input type="number" id="s-w" data-k="output.width" min="16" step="2"> × <input type="number" id="s-h" data-k="output.height" min="16" step="2"></span>
    </div>
    <label for="s-framing" class="frm">Framing</label>
    <div class="frm"><select id="s-framing" data-k="output.framing">
      <option value="crop">Crop: fill the frame (HUD corners cut off)</option>
      <option value="crop-feed">Crop, with the kill feed pasted back in</option>
      <option value="crop-medals">Crop, with the medals pasted in</option>
      <option value="blur">Whole frame over a blurred copy</option>
      <option value="fit">Whole frame with black bars</option>
    </select></div>
    <label for="s-fw" class="feed">Kill feed width</label>
    <div class="feed"><input type="number" id="s-fw" data-k="output.feed_width" min="0.1" max="1" step="0.05"><span class="hint">fraction of the frame width</span></div>
    <label for="s-ft" class="feed">Kill feed top</label>
    <div class="feed"><input type="number" id="s-ft" data-k="output.feed_top" min="0" max="0.9" step="0.01"><span class="hint">fraction of the frame height from the top</span></div>
    <label for="s-mw" class="med">Medals width</label>
    <div class="med"><input type="number" id="s-mw" data-k="output.medals_width" min="0.1" max="1" step="0.05"><span class="hint">fraction of the frame width</span></div>
    <label for="s-mt" class="med">Medals top</label>
    <div class="med"><input type="number" id="s-mt" data-k="output.medals_top" min="0" max="0.9" step="0.01"><span class="hint">fraction of the frame height from the top</span><div class="sub">Triple Kill, Marauder and the like. They show for about 3.5 s after each kill, several medals one after another: a cut that ends sooner can miss the last one.</div></div>
    <label for="s-fps">Frames per second</label>
    <div><input type="number" id="s-fps" data-k="output.fps" min="1" max="240" step="1"></div>
    <label for="s-crf">Quality (crf)</label>
    <div><input type="number" id="s-crf" data-k="output.crf" min="0" max="51" step="1"><span class="hint">lower is better quality and a bigger file; 18 looks like the recording</span></div>
    <label for="s-preset">Encoder preset</label>
    <div><select id="s-preset" data-k="output.preset"></select><span class="hint">slower makes smaller files at the same quality</span></div>
  </div>
</fieldset>
<fieldset>
  <legend>Transitions</legend>
  <div class="f">
    <label for="s-tr">Between cuts</label>
    <div><select id="s-tr" data-k="transition.type"></select></div>
    <label for="s-trd" class="trd">Length</label>
    <div class="trd"><input type="number" id="s-trd" data-k="transition.duration" min="0" max="5" step="0.05"> s</div>
    <div class="full sub">A cut on the review page can choose its own transition.</div>
  </div>
</fieldset>
<fieldset>
  <legend><label><input type="checkbox" id="s-pi" data-k="punch_in.enabled"> Punch-in on kills</label></legend>
  <div class="f" id="s-pi-f">
    <label for="s-piz">Zoom</label>
    <div><input type="number" id="s-piz" data-k="punch_in.zoom" min="1" max="100" step="1"> %<span class="hint">closer at each kill</span></div>
    <label for="s-pid">Back in</label>
    <div><input type="number" id="s-pid" data-k="punch_in.duration" min="0.1" max="3" step="0.05"> s</div>
  </div>
</fieldset>
<fieldset>
  <legend><label><input type="checkbox" id="s-tc" data-k="title_cards.enabled"> Title cards</label></legend>
  <div class="f" id="s-tc-f">
    <div class="full sub tcown">The texts on your cuts use these settings, also with title cards off.</div>
    <label for="s-tct" class="tct">Text</label>
    <div class="tct"><input type="text" id="s-tct" data-k="title_cards.text" class="wide"><div class="sub">{label} is the kind of moment (Triple), {kills} the number of kills, {weapons} the weapons</div></div>
    <label for="s-tcp">Position</label>
    <div><select id="s-tcp" data-k="title_cards.position" class="pos"></select></div>
    <label for="s-tcx">Margin</label>
    <div class="inl">x <input type="number" id="s-tcx" data-k="title_cards.margin.x" min="0" step="4"> y <input type="number" id="s-tcy" data-k="title_cards.margin.y" min="0" step="4"><span class="hint">pixels at 1080p</span></div>
    <label for="s-tcs">Text size</label>
    <div><input type="number" id="s-tcs" data-k="title_cards.size" min="8" max="400" step="2"></div>
    <label for="s-tcfont">Font</label>
    <div><select id="s-tcfont" data-k="title_cards.font" class="font"></select><div class="sub nochar" hidden>It doesn't have every character of this text: the text is drawn in the standard font.</div></div>
    <label for="s-tccolor">Color</label>
    <div><input type="color" id="s-tccolor" data-k="title_cards.color"></div>
    <label for="s-tcd">Shown for</label>
    <div><input type="number" id="s-tcd" data-k="title_cards.duration" min="0.1" max="60" step="0.5"> s<span class="hint">from the start of each cut</span></div>
  </div>
</fieldset>
<fieldset>
  <legend><label><input type="checkbox" id="s-kc" data-k="overlays.kill_counter.enabled"> Kill counter</label></legend>
  <div class="f" id="s-kc-f">
    <label for="s-kcm">Counts</label>
    <div><select id="s-kcm" data-k="overlays.kill_counter.mode"><option value="cut">within each cut (x1, x2, x3, then again from x1)</option><option value="short">across the whole short</option></select></div>
    <label for="s-kcp">Position</label>
    <div><select id="s-kcp" data-k="overlays.kill_counter.position" class="pos"></select></div>
    <label for="s-kcx">Margin</label>
    <div class="inl">x <input type="number" id="s-kcx" data-k="overlays.kill_counter.margin.x" min="0" step="4"> y <input type="number" id="s-kcy" data-k="overlays.kill_counter.margin.y" min="0" step="4"><span class="hint">pixels at 1080p</span></div>
    <label for="s-kcs">Size</label>
    <div><input type="number" id="s-kcs" data-k="overlays.kill_counter.size" min="8" max="400" step="2"></div>
    <label for="s-kcfont">Font</label>
    <div><select id="s-kcfont" data-k="overlays.kill_counter.font" class="font"></select><div class="sub nochar" hidden>It doesn't have every character of this text: the text is drawn in the standard font.</div></div>
    <label for="s-kccolor">Color</label>
    <div><input type="color" id="s-kccolor" data-k="overlays.kill_counter.color"></div>
  </div>
</fieldset>
<fieldset>
  <legend><label><input type="checkbox" id="s-su" data-k="subtitles.enabled"> Subtitles</label></legend>
  <div class="f" id="s-su-f">
    <div class="full sub">What is said on two tracks of the recording. YouTube's own texts cover about the bottom 380 pixels of a Short.</div>
    <label for="s-sus">Text size</label>
    <div><input type="number" id="s-sus" data-k="subtitles.size" min="8" max="400" step="2"></div>
    <label for="s-sufont">Font</label>
    <div><select id="s-sufont" data-k="subtitles.font" class="font"></select></div>
    <div class="full suv">Voice 1</div>
    <label for="s-su1t">Audio track</label>
    <div><select id="s-su1t" data-k="subtitles.voice_1.track" class="trk"></select><div class="sub">Found by its name in each recording. If one names its tracks wrong, pick the right track in the short's Subtitles tab.</div></div>
    <label for="s-su1c">Color</label>
    <div><input type="color" id="s-su1c" data-k="subtitles.voice_1.color"></div>
    <label for="s-su1p">Position</label>
    <div><select id="s-su1p" data-k="subtitles.voice_1.position" class="pos"></select></div>
    <label for="s-su1x">Margin</label>
    <div class="inl">x <input type="number" id="s-su1x" data-k="subtitles.voice_1.margin.x" min="0" step="4"> y <input type="number" id="s-su1y" data-k="subtitles.voice_1.margin.y" min="0" step="4"><span class="hint">pixels at 1080p</span></div>
    <div class="full suv">Voice 2</div>
    <label for="s-su2t">Audio track</label>
    <div><select id="s-su2t" data-k="subtitles.voice_2.track" class="trk"></select></div>
    <label for="s-su2c">Color</label>
    <div><input type="color" id="s-su2c" data-k="subtitles.voice_2.color"></div>
    <label for="s-su2p">Position</label>
    <div><select id="s-su2p" data-k="subtitles.voice_2.position" class="pos"></select></div>
    <label for="s-su2x">Margin</label>
    <div class="inl">x <input type="number" id="s-su2x" data-k="subtitles.voice_2.margin.x" min="0" step="4"> y <input type="number" id="s-su2y" data-k="subtitles.voice_2.margin.y" min="0" step="4"><span class="hint">pixels at 1080p</span></div>
  </div>
</fieldset>
<fieldset>
  <legend><label><input type="checkbox" id="s-wm"> Watermark</label></legend>
  <div class="f" id="s-wm-f">
    <label for="s-wmt" class="wmt">Text</label>
    <div class="wmt"><input type="text" id="s-wmt" data-w="text" placeholder="your channel name"></div>
    <label for="s-wmi">Picture</label>
    <div><input type="text" id="s-wmi" data-w="picture" class="wide" placeholder="none, or a file in place of the text: C:\Pictures\logo.png" spellcheck="false"></div>
    <label for="s-wmp">Position</label>
    <div><select id="s-wmp" data-w="position" class="pos"></select></div>
    <label for="s-wmx">Margin</label>
    <div class="inl">x <input type="number" id="s-wmx" data-w="margin.x" min="0" step="4"> y <input type="number" id="s-wmy" data-w="margin.y" min="0" step="4"><span class="hint">pixels at 1080p</span></div>
    <label for="s-wms" class="wmt">Size</label>
    <div class="wmt"><input type="number" id="s-wms" data-w="size" min="8" max="400" step="2"></div>
    <label for="s-wmfont" class="wmt">Font</label>
    <div class="wmt"><select id="s-wmfont" data-w="font" class="font"></select><div class="sub nochar" hidden>It doesn't have every character of this text: the text is drawn in the standard font.</div></div>
    <label for="s-wmcolor" class="wmt">Color</label>
    <div class="wmt"><input type="color" id="s-wmcolor" data-w="color"></div>
    <label for="s-wmh" class="wmi">Height</label>
    <div class="wmi"><input type="number" id="s-wmh" data-w="picture_size" min="8" max="2000" step="4"><span class="hint">pixels at 1080p</span></div>
    <label for="s-wmo">Opacity</label>
    <div><input type="number" id="s-wmo" data-w="opacity" min="0" max="1" step="0.05"></div>
  </div>
</fieldset>
<fieldset>
  <legend>Audio</legend>
  <div class="f">
    <label for="s-gv">Game volume</label>
    <div><input type="number" id="s-gv" data-k="audio.game_volume" min="0" max="4" step="0.05"><span class="hint">1 is as recorded</span></div>
    <label for="s-mu">Music</label>
    <div><input type="text" id="s-mu" data-k="audio.music" class="wide" placeholder="none, or a music file: C:\Music\track.mp3" spellcheck="false"></div>
    <label for="s-mv" class="mus">Music volume</label>
    <div class="mus"><input type="number" id="s-mv" data-k="audio.music_volume" min="0" max="4" step="0.05"></div>
    <label for="s-du" class="mus">Game under music</label>
    <div class="mus"><input type="number" id="s-du" data-k="audio.duck" min="0" max="1" step="0.05"><span class="hint">game audio level while music plays (0 to 1)</span></div>
    <label for="s-ln">Loudness</label>
    <div class="inl"><label><input type="checkbox" id="s-ln" data-k="audio.loudnorm"> normalize to</label>
      <input type="number" id="s-lu" data-k="audio.target_lufs" min="-40" max="-5" step="1"> LUFS<span class="hint">YouTube plays everything at about -14</span></div>
  </div>
</fieldset>
<fieldset>
  <legend>Intro and outro</legend>
  <div class="f">
    <label for="s-in">Intro clip</label>
    <div><input type="text" id="s-in" data-k="intro" class="wide" placeholder="none, or a video file played first" spellcheck="false"></div>
    <label for="s-out">Outro clip</label>
    <div><input type="text" id="s-out" data-k="outro" class="wide" placeholder="none, or a video file played last" spellcheck="false"></div>
    <div class="full sub">A full path, or a path inside the bf6-shorts folder.</div>
  </div>
</fieldset>`,
  root: null, choices: null, wmark: null,
  tracks: [],           // the names of the recordings' audio tracks: what a voice can be on (the page sets it before fill)
  // choices: presets.CHOICES; watermark: the settings a new watermark starts with
  mount(root, choices, watermark) {
    this.root = root; this.choices = choices; this.wmark = watermark;
    root.innerHTML = this.html;
    this.$('s-size').addEventListener('change', () => this.size());      // before the page's own, on root
    this.$('s-preset').innerHTML = choices.presets.map(p => `<option>${p}</option>`).join('');
    root.querySelectorAll('select.font').forEach(s => s.innerHTML = choices.fonts.map(f => `<option>${f}</option>`).join(''));
    root.querySelectorAll('select.pos').forEach(s => s.innerHTML = choices.positions.map(p => `<option>${p}</option>`).join(''));
  },
  $: id => document.getElementById(id),
  fields(attr) { return this.root.querySelectorAll(`[data-${attr}]`); },
  fill(d) {
    this.root.querySelectorAll('select.trk').forEach(s => {
      const now = String(getPath(d, s.dataset.k) || ''), same = x => x.toLowerCase() === now.toLowerCase(), found = this.tracks.some(same);
      s.replaceChildren(new Option('none', ''), ...this.tracks.filter(x => !same(x)).map(x => new Option(x, x)), ...(now ? [new Option(found ? now : `${now} (not found)`, now)] : []));
    });
    this.fields('k').forEach(el => {
      const v = getPath(d, el.dataset.k);
      if (el.type === 'checkbox') el.checked = !!v; else el.value = v == null ? '' : v;
    });
    const tr = this.$('s-tr'), t = String(d.transition.type || 'cut');
    tr.replaceChildren(...this.choices.transitions.concat(this.choices.transitions.includes(t) ? [] : [t])
      .map(x => new Option(x === 'cut' ? 'Hard cut' : x, x)));
    tr.value = t;
    const size = `${d.output.width}x${d.output.height}`, ss = this.$('s-size');
    ss.value = [...ss.options].some(o => o.value === size) ? size : 'custom';
    const wm = d.overlays.watermark;
    this.$('s-wm').checked = !!wm;
    this.fields('w').forEach(el => { const v = getPath(wm || this.wmark, el.dataset.w); el.value = v == null ? '' : v; });
  },
  // The form's settings on a copy of d (which may have settings the form doesn't show).
  collect(d) {
    d = JSON.parse(JSON.stringify(d));
    const num = el => el.value === '' ? '' : Number(el.value);
    this.fields('k').forEach(el => {
      let v = el.type === 'checkbox' ? el.checked : el.type === 'number' ? num(el) : el.value;
      if (['intro', 'outro', 'audio.music'].includes(el.dataset.k)) v = v.trim() || null;
      putPath(d, el.dataset.k, v);
    });
    if (this.$('s-wm').checked) {
      const w = {...(d.overlays.watermark || {})};
      this.fields('w').forEach(el => putPath(w, el.dataset.w, el.type === 'number' ? num(el) : el.dataset.w === 'picture' ? el.value.trim() || null : el.value));
      d.overlays.watermark = w;
    } else d.overlays.watermark = null;
    return d;
  },
  size() {
    const v = this.$('s-size').value;
    if (v !== 'custom') { const [w, h] = v.split('x'); this.$('s-w').value = w; this.$('s-h').value = h; }
  },
  // Shows only the settings that do something with the others as they are. texts: some of the
  // short's cuts have a text of their own, placed and sized like a title card.
  refresh(d, texts) {
    const show = (sel, on) => this.root.querySelectorAll(sel).forEach(el => el.hidden = !on);
    const other = Math.abs(d.output.width / d.output.height - 16 / 9) > 0.01;
    this.$('s-custom').hidden = this.$('s-size').value !== 'custom';
    show('.frm', other);
    show('.feed', other && d.output.framing === 'crop-feed');
    show('.med', other && d.output.framing === 'crop-medals');
    show('.trd', d.transition.type !== 'cut');
    this.$('s-pi-f').hidden = !d.punch_in.enabled;
    this.$('s-tc-f').hidden = !d.title_cards.enabled && !texts;
    show('.tct', d.title_cards.enabled);
    show('.tcown', !!texts);
    this.$('s-kc-f').hidden = !d.overlays.kill_counter.enabled;
    this.$('s-su-f').hidden = !d.subtitles.enabled;
    this.$('s-wm-f').hidden = !this.$('s-wm').checked;
    const wm = d.overlays.watermark || {};
    show('.wmt', !wm.picture);
    show('.wmi', !!wm.picture);
    for (const [id, cfg, text] of [['s-tcfont', d.title_cards, d.title_cards.enabled ? d.title_cards.text : ''], ['s-wmfont', wm, wm.text]])
      { const el = this.$(id).parentNode.querySelector('.nochar'), no = cantShow(text || ''); el.hidden = !no && !standIn(cfg, text || '');
        el.textContent = no || "It doesn't have every character of this text: the text is drawn in the standard font."; }
    show('.mus', !!d.audio.music);
    this.$('s-lu').disabled = !d.audio.loudnorm;
  },
  // Marks the settings that differ from the short's style, each with a button back to it.
  // paths: from styleDiff; onReset(paths) gets the settings to put back.
  mark(paths, onReset) {
    this.root.querySelectorAll('.rst').forEach(b => b.remove());
    this.root.querySelectorAll('.chg').forEach(l => l.classList.remove('chg'));
    const at = new Map(), SHARED = {'output.width': 's-size', 'output.height': 's-size', 'audio.target_lufs': 's-ln'};
    for (const p of paths) {      // the field whose label carries the mark
      const wm = 'overlays.watermark', el = p === wm ? this.$('s-wm') : SHARED[p] ? this.$(SHARED[p])
        : p.startsWith(wm + '.') ? this.root.querySelector(`[data-w^="${p.slice(wm.length + 1)}"]`)
        : this.root.querySelector(`[data-k="${p}"], [data-k="${p}.x"]`);
      const lab = el && (this.root.querySelector(`label[for="${el.id}"]`) || el.closest('label'));
      if (lab) at.set(lab, (at.get(lab) || []).concat(p));
    }
    for (const [lab, ps] of at) {
      const b = document.createElement('button');
      b.type = 'button'; b.className = 'rst'; b.innerHTML = '<i class="i i-reset"></i>';
      b.title = 'Changed for this short: click to go back to the style\'s setting';
      b.setAttribute('aria-label', 'Reset ' + lab.textContent.trim().toLowerCase());
      b.onclick = e => { e.preventDefault(); e.stopPropagation(); onReset(ps); };
      lab.classList.add('chg'); lab.append(b);
    }
  },
};

// What data changes from base: {changes: the settings, nested as in a style, paths: ['output.crf', ...]}.
// A margin is one setting (as in shorts.merged).
function styleDiff(base, data) {
  const changes = {}, paths = [], map = v => v !== null && typeof v === 'object' && !Array.isArray(v);
  const same = (a, b) => map(a) && map(b) ? Object.keys({...a, ...b}).every(k => same(a[k], b[k])) : JSON.stringify(a) === JSON.stringify(b);
  (function walk(b, d, pre) {
    for (const k of Object.keys(d)) {
      if (map(d[k]) && map(b[k]) && k !== 'margin') walk(b[k], d[k], pre + k + '.');
      else if (!same(b[k], d[k])) { putPath(changes, pre + k, d[k]); paths.push(pre + k); }
    }
  })(base, data, '');
  return {changes, paths};
}

// A text's font: one of the shipped ones (fonts.css), or '' for the standard one, also when the
// chosen one lacks a character of the text (as looks.font_for).
const standIn = (cfg, text) => !!cfg.font && cfg.font !== StyleForm.choices.fonts[0] && !new RegExp(StyleForm.choices.font_chars).test(text);
const textFont = (cfg, text) => !cfg.font || cfg.font === StyleForm.choices.fonts[0] || standIn(cfg, text) ? '' : cfg.font;
// What to say of a text with characters that the built video can't show (looks.STANDARD lacks them; here the browser takes them from another font); ''.
function cantShow(text) {
  const has = cantShow.has ||= StyleForm.choices.drawn && new RegExp(`[${StyleForm.choices.drawn}]`, 'u');
  const no = has ? [...new Set(text.replace(/[\s\u200d\ufe0e\ufe0f]/g, ''))].filter(c => !has.test(c)) : [];
  return no.length ? `The built video can't show ${no.slice(0, 8).join(' ')}${no.length > 8 ? ' …' : ''}: its font doesn't have ${no.length > 1 ? 'them' : 'it'}.` : '';
}
// A watermark's picture as the build reads it; '' while its path is being typed.
function pictureUrl(path) {
  path = path.trim().replace(/^"|"$/g, '');
  return StyleForm.choices.pictures.some(x => path.toLowerCase().endsWith(x)) ? '/api/picture?path=' + encodeURIComponent(path) : '';
}
const PICTURES = new Map();       // url -> Image
function picture(path) {          // null until it's there: drawStyled.again() then
  const url = drawStyled.pictureUrl(path);
  if (!url) return null;
  if (!PICTURES.has(url)) {
    const img = new Image();
    img.onload = () => drawStyled.again();
    img.onerror = () => setTimeout(() => PICTURES.delete(url), 3000);      // no such file yet, say
    img.src = url;
    PICTURES.set(url, img);
  }
  const img = PICTURES.get(url);
  return img.complete && img.naturalWidth ? img : null;
}

// A picture blurred and darkened over the whole output, as framing "blur" has it. Safari's canvas has no
// filter: there it's made smaller and larger again in steps, which comes to about the same.
function blurred(g, W, H, px, place) {
  if (blurred.filters) {
    place(g);         // under the blur, whose edges fade out
    g.filter = `blur(${px}px) brightness(.8)`; place(g);      // boxblur=24:2 is about a 20 px Gaussian
    g.filter = 'none';
    return;
  }
  const small = blurred.smaller;
  [5, 10, 20, 40].forEach((n, i) => {
    const c = small[i] = small[i] || document.createElement('canvas'), w = Math.ceil(W / n), h = Math.ceil(H / n), k = c.getContext('2d');
    if (c.width !== w || c.height !== h) { c.width = w; c.height = h; }
    k.imageSmoothingQuality = 'high';
    if (i) { k.drawImage(small[i - 1], 0, 0, w, h); return; }
    k.setTransform(w / W, 0, 0, h / H, 0, 0); place(k); k.setTransform(1, 0, 0, 1, 0, 0);
  });
  for (let i = small.length - 1; i > 0; i--) small[i - 1].getContext('2d').drawImage(small[i], 0, 0, small[i - 1].width, small[i - 1].height);
  g.drawImage(small[0], 0, 0, W, H);
  g.fillStyle = 'rgba(0,0,0,.2)'; g.fillRect(0, 0, W, H);
}
blurred.filters = 'filter' in CanvasRenderingContext2D.prototype;
blurred.smaller = [];

// Subtitles, as the build has them (bf6/speech.py `shown`, bf6/looks.py `wrap`, bf6/build.py `subtitle_filters`): which
// lines show at a time, and their rows. In whole thousandths of the text's size, so that both break at the same word.
const VOICES = ['voice_1', 'voice_2'];
function subtitlesAt(lines, a, b, t) {
  const out = [];
  for (const v of VOICES) {
    const mine = lines.filter(x => x.voice === v).sort((x, y) => x.start - y.start);
    mine.forEach((x, i) => {
      const from = Math.max(x.start, a), to = Math.min(x.end, b, i + 1 < mine.length ? mine[i + 1].start : Infinity);
      if (to - from >= 0.15 && t >= from - 0.001 && t < to) out.push(x);
    });
  }
  return out;
}
const WIDTHS = {};               // font -> character -> its width
function wrapRows(text, wide, room) {
  const words = text.split(/\s+/).filter(Boolean), size = words.map(w => [...w].reduce((n, c) => n + wide(c), 0)), space = wide(' ');
  const rows = limit => {
    const out = []; let length = 0;
    words.forEach((w, i) => {
      if (out.length && length + space + size[i] <= limit) { out[out.length - 1].push(w); length += space + size[i]; }
      else { out.push([w]); length = size[i]; }
    });
    return out.map(r => r.join(' '));
  };
  const best = rows(room);
  let lo = Math.max(0, ...size), hi = room;
  while (lo < hi) {              // the narrowest that takes no more rows
    const mid = Math.floor((lo + hi) / 2);
    if (rows(mid).length <= best.length) hi = mid; else lo = mid + 1;
  }
  return hi <= room ? rows(hi) : best;
}
// How wide a character is in a font, in thousandths of its size (g: any canvas' context).
function charWidths(g, font) {
  const known = WIDTHS[font] = WIDTHS[font] || {};
  return c => {
    if (known[c] === undefined) {
      const was = g.font;
      g.font = font ? `1000px "T ${font}"` : `bold 1000px ${STYLE_FONT}`;
      known[c] = Math.floor(g.measureText(c).width + 0.5);
      g.font = was;
    }
    return known[c];
  };
}

// Draws the video's current frame on the canvas as build.py would render it: framing_filters'
// framing, punch_filters' zoom on a kill, then cut_filters' title card, kill counter and watermark, in output pixels.
// cut: {in, out, kill_times, label, kills, weapons, offset: kills counted before this cut, continues:
// the next part of a split cut, counted: whose counter stays on from the part before (shorts.without_quiet), text: the
// cut's own, in place of the title card, subtitles: the clip's lines, sample: draw an example when the style has
// subtitles on and there are no lines}, t: the time in the clip.
// Returns what shows at that time: {title, counter, punch, medals, subtitle}, and of the title, wide: it runs off the picture,
// standIn: it isn't in the chosen font. cant: what cantShow says of the texts that show.
// A font or picture that isn't loaded yet is left out, and drawStyled.again() called once it is.
// In place of the video an image or a canvas will do (the phone page, until the video plays).
const FEED_BOX = [0.72, 0.035, 0.995, 0.19];     // build.FEED_BOX
const MEDAL_BOX = [0.235, 0.572, 0.45, 0.742];   // build.MEDAL_BOX
const MEDAL_TIME = [0.2, 3.6];                   // build.MEDAL_TIME
const STYLE_FONT = '"Segoe UI", "DejaVu Sans", Arial, sans-serif';     // build.FONT_CANDIDATES, bold
function drawStyled(canvas, video, d, cut, t) {
  const shown = {title: false, counter: false, punch: false, medals: false, subtitle: false, wide: false, standIn: false, cant: ''};
  const vw = video.videoWidth || video.naturalWidth || (video.getContext ? video.width : 0), vh = video.videoHeight || video.naturalHeight || video.height;
  if (!vw || video.readyState < 2) return shown;    // jumping to another time: keep the picture
  const out = d.output, W = +out.width || 1080, H = +out.height || 1920, s = Math.min(W, H) / 1080;
  const cw = Math.max(1, Math.round(canvas.clientWidth * (window.devicePixelRatio || 1))), ch = Math.max(1, Math.round(cw * H / W));
  if (canvas.width !== cw || canvas.height !== ch) { canvas.width = cw; canvas.height = ch; }
  const g = canvas.getContext('2d'), k = cw / W;
  g.setTransform(k, 0, 0, k, 0, 0); g.filter = 'none'; g.globalAlpha = 1;
  g.fillStyle = '#000'; g.fillRect(0, 0, W, H);
  const pi = d.punch_in, since = t - Math.max(...cut.kill_times.filter(x => x <= t));      // the last kill
  const z = pi.enabled && since < +pi.duration ? 1 + (+pi.zoom || 0) / 100 * (1 - since / +pi.duration) ** 2 : 1;
  shown.punch = z > 1;
  g.setTransform(k * z, 0, 0, k * z, cw * (1 - z) / 2, ch * (1 - z) / 2);
  const place = (f, on = g) => { const w = vw * f, h = vh * f; on.drawImage(video, (W - w) / 2, (H - h) / 2, w, h); };
  const cover = Math.max(W / vw, H / vh), contain = Math.min(W / vw, H / vh);
  if (out.framing === 'fit') place(contain);
  else if (out.framing === 'blur') {
    blurred(g, W, H, 20 * k * z, on => place(cover, on));
    place(contain);
  } else place(cover);
  const paste = ([x0, y0, x1, y1], width, top) => {
    const sw = vw * (x1 - x0), sh = vh * (y1 - y0), fw = W * (+width || 0.9);
    g.drawImage(video, vw * x0, vh * y0, sw, sh, (W - fw) / 2, H * (+top || 0), fw, fw * sh / sw);
  };
  if (out.framing === 'crop-feed') paste(FEED_BOX, out.feed_width, out.feed_top);
  shown.medals = out.framing === 'crop-medals' && cut.kill_times.some(x => x < cut.out && t >= x + MEDAL_TIME[0] && t < x + MEDAL_TIME[1]);
  if (shown.medals) paste(MEDAL_BOX, out.medals_width, out.medals_top);
  g.setTransform(k, 0, 0, k, 0, 0);
  const spot = (cfg, w, h, dmargin) => {
    const m = cfg.margin || {}, pos = cfg.position, tail = pos.split('-').pop();
    const mx = (m.x === undefined ? dmargin : +m.x) * s, my = (m.y === undefined ? dmargin : +m.y) * s;
    return [tail === 'left' ? mx : tail === 'right' ? W - w - mx : (W - w) / 2,
            pos.startsWith('top') ? my : pos.startsWith('bottom') ? H - h - my : (H - h) / 2];
  };
  // Like drawtext: placed by the glyphs' own bounds, not the line's.
  const text = (str, cfg, dsize, dmargin, o) => {
    shown.cant = shown.cant || cantShow(str);
    const size = Math.trunc((+cfg.size || dsize) * s), font = textFont(cfg, str);
    g.font = font ? `${size}px "T ${font}"` : `bold ${size}px ${STYLE_FONT}`;
    if (font && !document.fonts.check(g.font)) { document.fonts.load(g.font).then(f => f.length && drawStyled.again(), () => {}); return false; }
    g.textBaseline = 'alphabetic'; g.textAlign = 'left';
    const b = g.measureText(str), w = b.width, h = b.actualBoundingBoxAscent + b.actualBoundingBoxDescent;
    const [x, y] = spot(cfg, w, h, dmargin);
    g.globalAlpha = o.alpha ?? 1;
    if (o.box) { g.fillStyle = 'rgba(0,0,0,.55)'; g.fillRect(x - o.box, y - o.box, w + 2 * o.box, h + 2 * o.box); }
    if (o.border) { g.lineWidth = 2 * o.border; g.lineJoin = 'round'; g.strokeStyle = o.stroke; g.strokeText(str, x, y + b.actualBoundingBoxAscent); }
    g.fillStyle = (cfg.color || '#ffffff') + (o.see ?? 'ff'); g.fillText(str, x, y + b.actualBoundingBoxAscent);
    g.globalAlpha = 1;
    return x - (o.box || 0) < 0 || x + w + (o.box || 0) > W;
  };
  const tc = d.title_cards, kc = d.overlays.kill_counter, wm = d.overlays.watermark, rel = t - cut.in;
  const td = Math.min(+tc.duration || 2, cut.out - cut.in);
  const typed = String(cut.text || '').trim().replace(/\s+/g, ' ');        // as shorts.save_cutlist
  if ((typed || tc.enabled && !cut.continues) && rel > -0.05 && rel < td) {      // the video may stop a frame before In
    const label = cut.label.charAt(0).toUpperCase() + cut.label.slice(1).toLowerCase();
    const vals = {label, kills: cut.kills, weapons: cut.weapons.replace(/;/g, ',')};
    const str = typed || String(tc.text || '').replace(/\{\{|\}\}|\{(label|kills|weapons)\}/g, (m, f) => f ? vals[f] : m[0]);
    shown.wide = text(str, tc, 48, 48, {box: Math.trunc(14 * s), alpha: rel < td - 0.3 ? 1 : Math.max(0, (td - rel) / 0.3)});
    shown.title = true; shown.standIn = standIn(tc, str);
  }
  const n = cut.kill_times.filter(x => x >= cut.in && x <= t).length;
  if (kc.enabled && (n || cut.counted) && rel > -0.05) {
    text('x' + (cut.offset + n), kc, 64, 48, {border: Math.max(2, Math.trunc(3 * s)), stroke: 'rgba(0,0,0,.8)'});
    shown.counter = true;
  }
  const su = d.subtitles, there = cut.subtitles || [];
  if (su && su.enabled) {
    const size = Math.max(1, Math.trunc((Math.trunc(+su.size) || 52) * s)), row = Math.round(size * 1.2), border = Math.max(2, Math.trunc(4 * s));
    const example = () => VOICES.filter(v => String(su[v].track || '').trim()).map(v => ({voice: v, text: `What is said on ${String(su[v].track).trim()}`}));
    for (const x of there.length || !cut.sample ? subtitlesAt(there, cut.in, cut.out, t) : example()) {
      const look = su[x.voice], str = x.text.trim(), font = textFont(su, str), m = look.margin || {}, pos = look.position;
      g.font = font ? `${size}px "T ${font}"` : `bold ${size}px ${STYLE_FONT}`;
      if (!str) continue;
      shown.cant = shown.cant || cantShow(str);
      if (font && !document.fonts.check(g.font)) { document.fonts.load(g.font).then(f => f.length && drawStyled.again(), () => {}); continue; }
      const mx = Math.trunc(Math.trunc(+m.x || 0) * s), my = Math.trunc(Math.trunc(+m.y || 0) * s);
      const rows = wrapRows(str, charWidths(g, font), Math.trunc((W - 2 * mx) * 1000 / size)), high = row * rows.length;
      const top = pos.startsWith('top') ? my : pos.startsWith('bottom') ? H - my - high : Math.floor((H - high) / 2);
      g.textBaseline = 'alphabetic'; g.textAlign = 'left'; g.lineWidth = 2 * border; g.lineJoin = 'round';
      g.strokeStyle = 'rgba(0,0,0,.85)'; g.fillStyle = look.color || '#ffffff';
      rows.forEach((r, i) => {
        const [left] = spot({...look, margin: {x: Math.trunc(+m.x || 0), y: 0}}, g.measureText(r).width, 0, 0), y = top + i * row + Math.round(size * 0.95);
        g.strokeText(r, left, y); g.fillText(r, left, y);
      });
      shown.subtitle = true;
    }
  }
  const a = !wm || wm.opacity === undefined || wm.opacity === '' ? 0.6 : Math.min(1, Math.max(0, +wm.opacity));
  if (wm && wm.picture) {       // in place of the text
    const img = picture(wm.picture);
    if (img) {
      const h = Math.max(1, Math.trunc((+wm.picture_size || 120) * s)), w = Math.max(1, Math.round(img.naturalWidth * h / img.naturalHeight));
      g.globalAlpha = a; g.imageSmoothingQuality = 'high';
      g.drawImage(img, ...spot(wm, w, h, 36), w, h);
      g.globalAlpha = 1; g.imageSmoothingQuality = 'low';
    }
  } else if (wm && String(wm.text || '').trim())
    text(String(wm.text).trim(), wm, 32, 36, {border: 2, stroke: 'rgba(0,0,0,.4)', see: Math.round(a * 255).toString(16).padStart(2, '0')});
  return shown;
}
drawStyled.again = () => {};       // the page's: draws again
drawStyled.pictureUrl = pictureUrl;       // the phone page has its own: it doesn't know the path
