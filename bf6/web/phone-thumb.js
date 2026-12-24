// The phone page's thumbnail panel, under the built video: the PC's options (the frame and the text over it are
// drawn by thumb.js, on both), saved with the short as they change. A phone has only the included fonts.
'use strict';
const TH = {text: $('th-text'), font: $('th-font'), position: $('th-position'), size: $('th-size'), color: $('th-color'),
            background: $('th-background'), opacity: $('th-opacity')};
const thEdits = {};                // short -> what the PC doesn't have yet, {setting: value}
let T = null, thImg = null, thTimer = null;       // T: what the PC said last, of the short in T.name; thImg: its frame, once here
const thValue = k => ['size', 'opacity'].includes(k) ? +TH[k].value : TH[k].value;
const thLook = () => ({...T.look, ...thEdits[T.name]});
const thHas = f => T.fonts.includes(f);
const thPicked = name => !!thEdits[name] && 'frame' in thEdits[name];      // a frame that the PC doesn't have yet

const noFrame = () => { thImg = null; $('th-save').disabled = true; };        // until it's here: nothing to save
function loadThumb() {
  const name = shown;
  if (!S || !S.built) return;
  if (!T || T.name !== name) { T = null; noFrame(); $('th-panel').hidden = true; }
  const got = line.then(() => ask('/api/thumbnail' + about(name)));       // in line, as the title and description
  line = got.catch(() => {});
  got.then(t => takeThumb(name, t), problem);
}
async function takeThumb(name, got) {
  if (shown !== name) return;
  const frame = T && T.name === name && T.frame;
  T = {...got, name};
  $('th-panel').hidden = false;
  const look = thLook(), fonts = thHas(look.font) ? T.fonts : [...T.fonts, look.font];
  const menu = fonts.map(f => `<option value="${esc(f)}">${esc(f)}${thHas(f) ? '' : ' (only on the PC)'}</option>`).join('');
  if (menu !== takeThumb.menu) $('th-font').innerHTML = takeThumb.menu = menu;         // not under an open list
  for (const k in TH) if (String(TH[k].value) !== String(look[k])) TH[k].value = look[k];
  $('th-body').hidden = !T.frame;
  $('th-from').textContent = T.frame ? (T.frames && T.frames.own ? 'The frame you picked' : "The biggest moment's last kill") : 'No frame for a thumbnail: the clips are missing.';
  if (!thPicked(name)) thStrip.show(T.frames, T.strip);               // else it's being dragged
  if (T.frame && (T.frame !== frame || !thImg)) {
    const img = new Image(), at = T.frame;
    noFrame(); thChanged();
    img.src = at;
    try { await img.decode(); } catch (e) { if (T && T.frame === at) $('th-from').textContent = 'The frame could not be loaded.'; return; }
    if (!T || T.frame !== at) return;       // another short, or a new video, meanwhile
    thImg = img;
  }
  drawThumb();
}
const thFace = () => Thumb.included(thHas(thLook().font) ? thLook().font : T.fonts[0]);
async function drawThumb() {
  const t = T, img = thImg;
  $('th-save').disabled = !img || !t || thPicked(t.name);
  if (!t || !img) return;
  const font = thLook().font;
  $('th-note').textContent = thHas(font) ? '' : `${font} is a font of your PC. Here the thumbnail is made in ${t.fonts[0]}.`;
  const face = await thFace();
  if (T !== t || thImg !== img || thLook().font !== font) return;          // that one's draw follows
  Thumb.draw($('th-canvas'), img, thLook(), face);
  $('th-body').classList.toggle('wide', img.naturalWidth > img.naturalHeight);
}
// A picture made before is an old one now.
function thChanged() { $('th-made').hidden = true; $('th-pic').removeAttribute('src'); }
function thEdit(k, value, wait) {
  if (!T) return;
  (thEdits[T.name] = thEdits[T.name] || {})[k] = value;
  $('th-says').textContent = '';
  thChanged(); drawThumb();
  clearTimeout(thTimer); thTimer = setTimeout(sendThumb, wait);
}
for (const k in TH) TH[k].oninput = () => thEdit(k, thValue(k), 600);
const thStrip = Thumb.strip($('th-frames'), f => thEdit('frame', f, 200));
// phone.js' sendTexts calls it too: on the way to another page or short, and once the PC answers again.
function sendThumb() {
  clearTimeout(thTimer);
  for (const name of Object.keys(thEdits)) {
    const body = {...thEdits[name]};
    const sent = line.then(() => ask('/api/thumbnail', {name, ...body}, {keepalive: true}));
    line = sent.catch(() => {});
    const kept = () => {
      for (const k in body) if (thEdits[name] && thEdits[name][k] === body[k]) delete thEdits[name][k];
      if (thEdits[name] && !Object.keys(thEdits[name]).length) delete thEdits[name];
    };
    sent.then(t => { kept(); if (shown === name) { $('th-says').textContent = 'Saved'; takeThumb(name, t); } }, e => {
      if (e.said) { kept(); if ('frame' in body && shown === name) loadThumb(); }       // the PC refused it: sending it again changes nothing
      if (shown === name) $('th-says').textContent = 'Not saved yet';
      problem(e); again();
    });
  }
}

// Into the phone's photos, where the YouTube Studio app picks it from. An iPhone puts a download in Files, but
// saves a picture on a page to Photos when it's held. (data: as not every iPhone browser can save a blob: one.)
const IN_STUDIO = 'In the <b>YouTube Studio</b> app: open the Short, tap <b>Edit</b> (the pencil), then <b>Edit thumbnail</b> and <b>Upload</b>, and pick this picture.';
$('th-steps').innerHTML = (APPLE ? ['Hold the picture below, then tap <b>Save to Photos</b> (or <b>Save Image</b>).', IN_STUDIO] : [
  'If the browser says it can’t be downloaded securely, tap <b>Keep</b>. It is in the <b>Download</b> folder.', IN_STUDIO]).map(s => `<li>${s}</li>`).join('');
$('th-pic').hidden = !APPLE;
$('th-save').textContent = APPLE ? 'Make the picture' : 'Save thumbnail';
$('th-save').onclick = async () => {
  const t = T, img = thImg, look = thLook(), b = $('th-save');
  b.disabled = true;
  try {
    const blob = await Thumb.file(img, look, await thFace());
    if (T !== t && (!T || T.name !== t.name) || JSON.stringify(thLook()) !== JSON.stringify(look)) return;      // changed meanwhile
    if (APPLE) {
      $('th-pic').src = await new Promise((done, bad) => { const r = new FileReader(); r.onload = () => done(r.result); r.onerror = bad; r.readAsDataURL(blob); });
      await $('th-pic').decode();
    } else {
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob); a.download = t.file;
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 60000);
    }
    $('th-made').hidden = false;
    $('th-made').scrollIntoView({behavior: 'smooth', block: 'nearest'});
  } catch (e) { problem({said: true, message: 'The thumbnail could not be made on this phone. The PC can make it too.'}); }
  finally { b.disabled = !thImg || !T || thPicked(T.name); }
};
