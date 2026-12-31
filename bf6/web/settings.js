// The home page's form for the clip folders and your name (bf6/settings.py). It opens by itself until a
// name is set ("first"), and from "Change…" in the Clips panel later on, then with the default sound too. Uses home.html's $, esc, plural,
// postJSON and poll. Nothing is saved before Save.
const Settings = (() => {
  let mode = null, folders = [], suggested = [], found = null, touched = false, asked = 0, timer = null, saved = false, audio = null, voices = null;
  const videos = n => n ? plural(n, 'clip') : 'no clips';
  const gone = () => { $('st-err').textContent = "The tool isn't answering. Is its window still open?"; };

  async function open(how) {
    mode = how;
    folders = []; suggested = []; found = null; touched = false; audio = null; voices = null;
    $('setup').hidden = false;
    $('st-t').textContent = how === 'first' ? 'Before the first analysis' : 'Clip folders, name and sound';
    $('st-cancel').hidden = how === 'first';
    $('st-save').textContent = how === 'first' ? 'Save and find my kills' : 'Save';
    $('st-err').textContent = '';
    $('st-name').value = '';
    render();
    let got;
    try { got = await ask('/api/settings'); } catch (e) { return gone(); }
    if (mode !== how) return;
    if (!got.ok) { $('st-err').textContent = got.res.error || 'Could not read the settings'; return; }
    ({folders, suggested} = got.res);
    if (!touched) $('st-name').value = got.res.name;
    if (how !== 'first') { audio = got.res.audio; voices = got.res.voices; }
    render();
    if (how === 'first') await follow();
    else { $('setup').scrollIntoView({block: 'start'}); $('st-name').focus({preventScroll: true}); }
  }
  function close() {
    mode = null; asked++;
    clearTimeout(timer);
    $('setup').hidden = true;
    closePicker();
  }
  async function ask(url, body) {        // no answer: an error, which gone() follows
    const got = await postJSON(url, body);
    if (got.gone) throw new Error(got.res.error);
    return got;
  }
  // Called with each answer of api/home.
  function update(config) {
    if (config.setup && !mode && !saved) open('first');
    else if (!config.setup && mode === 'first') close();       // written into config.yaml by hand
  }

  // ---------------------------------------------------------- the name
  // Follows the search for these folders that runs or has run (before a reload), or starts one.
  async function follow() {
    const mine = ++asked, paths = folders.map(f => f.path);
    clearTimeout(timer);
    if (!folders.some(f => f.clips)) { found = null; renderName(); return; }
    try {
      const {res} = await ask('/api/settings/found');
      if (mine !== asked) return;
      if (res.state && res.state !== 'stopped' && JSON.stringify(res.folders) === JSON.stringify(paths)) show(res, mine);
      else await find();
    } catch (e) { gone(); }
  }
  async function find() {
    const mine = ++asked;
    clearTimeout(timer);
    found = {state: 'running', names: [], clip: ''};
    renderName();
    try {
      const {ok, res} = await ask('/api/settings/find-name', {folders: folders.map(f => f.path)});
      if (mine !== asked) return;
      show(ok ? res : {state: 'failed', error: res.error, names: []}, mine);
    } catch (e) { if (mine === asked) { found = null; renderName(); gone(); } }
  }
  function show(res, mine) {
    found = res;
    if (res.state === 'done' && res.names.length && !touched && !$('st-name').value) $('st-name').value = res.names[0].name;
    renderName();
    if (res.state !== 'running') return;
    timer = setTimeout(async () => {
      try {
        const got = await ask('/api/settings/found');
        if (mine === asked) show(got.res, mine);
      } catch (e) { if (mine === asked) { found = null; renderName(); gone(); } }
    }, 600);
  }
  function pick(i) { $('st-name').value = found.names[i].name; touched = true; renderName(); }

  // ---------------------------------------------------------- the folders
  function changed() {
    if (mode === 'first' && !touched) $('st-name').value = '';
    render();
    if (mode === 'first') follow(); else { asked++; clearTimeout(timer); found = null; renderName(); }
  }
  function add(f) {
    if (!folders.some(g => g.path === f.path)) folders.push(f);
    suggested = suggested.filter(s => s.path !== f.path);
    changed();
  }
  function use(i) { add({...suggested[i], missing: false}); }
  function drop(i) { const [f] = folders.splice(i, 1); if (f.clips) suggested.push(f); changed(); }

  let at = null, looking = 0;
  async function browse(path) {
    const mine = ++looking, typed = $('pk-path').value;
    let got;
    try { got = await ask('/api/settings/browse', {path}); } catch (e) { got = {ok: false, res: {error: "The tool isn't answering"}}; }
    if (mine !== looking) return;
    $('pk-err').hidden = got.ok;
    if (!got.ok) { $('pk-err').textContent = got.res.error || 'Could not open it'; $('pk-n').textContent = ''; $('pk-use').disabled = true; return; }
    at = got.res;
    if ($('pk-path').value === typed) {       // not over a path being typed
      $('pk-path').value = at.path;
      if (document.activeElement === $('pk-path')) $('pk-path').select();      // pasting replaces it
    }
    $('pk-up').disabled = at.up === null;
    $('pk-list').innerHTML = at.folders.map((f, i) => `<button type="button" data-once data-i="${i}">${esc(f.name)}</button>`).join('') || '<div class="sub">No folders in here</div>';
    $('pk-list').scrollTop = 0;
    $('pk-n').textContent = !at.path ? '' : at.clips ? `${plural(at.clips, 'clip')} in this folder` : 'No clips right in this folder: open the one they are in';
    $('pk-use').disabled = !at.path;
  }
  function openPicker() { at = null; $('pickdlg').classList.add('on'); $('pk-list').innerHTML = ''; $('pk-n').textContent = ''; $('pk-path').value = ''; $('pk-use').disabled = true; browse(null); $('pk-path').focus(); }
  function closePicker() { looking++; $('pickdlg').classList.remove('on'); }
  function useThis() { if (!at || !at.path) return; add({path: at.path, clips: at.clips, missing: false}); closePicker(); }

  // ---------------------------------------------------------- drawing
  function render() {
    $('st-folders').innerHTML = folders.map((f, i) => `<div class="fold"><span class="p">${esc(f.path)}</span>
      <span class="${f.clips ? 'sub' : 'sub warn'}">${f.missing ? "isn't there now" : videos(f.clips)}</span>
      <button type="button" class="lnk" data-once data-drop="${i}" aria-label="Take out ${esc(f.path)}">Take out</button></div>`).join('');
    $('st-suggest').innerHTML = suggested.length ? '<span class="sub">Also on this PC:</span>' + suggested.map((f, i) =>
      `<button type="button" class="b small" data-once data-use="${i}" title="Add this folder">+ ${esc(f.path)} <span class="muted">${videos(f.clips)}</span></button>`).join('') : '';
    renderSound(); renderVoices();
    renderName();
  }
  function renderSound() {
    $('st-sound').hidden = !audio || !audio.length;
    if ($('st-sound').hidden) return;
    $('st-tracks').innerHTML = audio.map((t, i) => `<label><input type="checkbox" data-track="${i}"${t.on ? ' checked' : ''}> ${esc(typeof t.pick === 'number' ? `Track ${t.pick}` : t.pick)}</label>`).join('');
    soundHint();
  }
  function soundHint() {
    $('st-sound-s').textContent = (audio.some(t => t.on) ? 'Ticked tracks are mixed.' : "None ticked: each recording's first track is used.")
      + ' For previews and every cut without its own pick on the review page.';
  }
  // Friends in Discord that were recorded with the game (bf6/voices.py). Each cut can say otherwise on the review page.
  function renderVoices() {
    $('st-voice').hidden = !voices || !voices.able && !voices.on;
    if ($('st-voice').hidden) return;
    $('st-voices').checked = voices.on;
    $('st-voice-s').textContent = "For friends in Discord that were recorded together with the game. Soldiers' shouts and the announcer go too. A cut can say otherwise on the review page."
      + (voices.installed ? '' : ` Needs a one-time download of ${Math.round(voices.size / 2 ** 20)} MB, which starts when you save.`);
  }
  function renderName() {
    const busy = found && found.state === 'running', name = $('st-name').value.trim(), names = found ? found.names : [];
    const clips = folders.some(f => f.clips);
    $('st-finding').hidden = !busy;
    if (busy) {
      $('st-clip').textContent = 'Looking for it in your newest clips' + (found.clip ? `: ${found.clip}` : '…');
      $('st-bar').classList.toggle('busy', !found.progress);
      $('st-bar').firstElementChild.style.width = found.progress ? (found.progress * 100).toFixed(1) + '%' : '';
    }
    $('st-names').innerHTML = names.map((n, i) => `<button type="button" class="nm" data-name="${i}" aria-pressed="${n.name.toLowerCase() === name.toLowerCase()}">
      <img src="${esc(n.picture)}" alt="A line of the kill feed with this name"><span><b>${esc(n.name)}</b>
      <span class="sub">read ${plural(n.reads, 'time')} in ${plural(n.clips, 'clip')}</span></span></button>`).join('');
    $('st-find').hidden = !!busy || !clips;
    $('st-find').textContent = found ? 'Look again' : 'Find it in my clips';
    const now = names.find(n => n.name.toLowerCase() === name.toLowerCase()), sure = names.find(n => n.sure);
    let hint = '', warn = false;
    if (found && found.state === 'failed') { hint = `Couldn't look in the clips (${found.error || 'see the log'}). Type your name.`; warn = true; }
    else if (found && found.state === 'done' && !names.length) hint = found.looked
      ? `No name found in ${found.looked === 1 ? 'your clip' : `your ${found.looked} newest clips`}: they may show none of your kills. Type it.` : 'No clip to look in yet. Type your name.';
    else if (now && !now.sure) { hint = 'This was hard to read: compare it with the picture, and correct it if needed.'; warn = true; }
    else if (sure && name && !now) { hint = `Your clips show ${sure.name}. Only kills of the name you give here are found.`; warn = true; }
    else if (!clips && !name) hint = 'Once there is a folder with clips, the tool looks for your name in them.';
    $('st-hint').textContent = hint;
    $('st-hint').className = warn ? 'warn' : 'sub';
    $('st-save').disabled = !name || !folders.length;
  }

  async function save() {
    if ($('st-save').disabled) return;
    $('st-save').disabled = true;
    $('st-err').textContent = '';
    let got;
    try { got = await ask('/api/settings/save', {name: $('st-name').value, folders: folders.map(f => f.path), audio: audio && audio.filter(t => t.on).map(t => t.pick), voices: voices && voices.on}); }
    catch (e) { gone(); $('st-save').disabled = false; return; }
    if (!got.ok) { $('st-err').textContent = got.res.error || 'Could not save'; $('st-save').disabled = false; return; }
    saved = true;
    close();
    const {renamed, name, analyzing, why, sound, downloading} = got.res;
    const say = [analyzing ? '' : `Saved, but not analyzing: ${why}`,
      renamed && H.counts.clips ? `New clips are searched for ${name}. Clips analyzed before keep the kills found for ${renamed}: Re-detect all kills looks for ${name} in them too.` : '',
      sound ? 'The default sound is changed. Shorts built before keep theirs until you build them again.' : '',
      downloading ? 'What removes voices is being downloaded: build after that.' : ''].filter(Boolean);
    $('st-note').hidden = !say.length;
    $('st-note').textContent = say.join(' ');
    poll();
  }

  document.addEventListener('DOMContentLoaded', () => {
    const on = (id, type, fn) => $(id).addEventListener(type, fn);
    const pressed = (attr, fn) => e => { const b = e.target.closest(`[data-${attr}]`); if (b) fn(+b.dataset[attr]); };
    on('st-folders', 'click', pressed('drop', drop));
    on('st-suggest', 'click', pressed('use', use));
    on('st-names', 'click', pressed('name', pick));
    on('st-name', 'input', () => { touched = true; renderName(); });
    on('st-tracks', 'change', e => { audio[+e.target.dataset.track].on = e.target.checked; soundHint(); });
    on('st-voices', 'change', e => { voices.on = e.target.checked; });
    on('st-find', 'click', find);
    on('st-add', 'click', openPicker);
    on('st-form', 'submit', e => { e.preventDefault(); save(); });
    on('st-cancel', 'click', close);
    on('pk-list', 'click', pressed('i', i => browse(at.folders[i].path)));
    on('pk-up', 'click', () => at && browse(at.up));
    on('pk-form', 'submit', e => { e.preventDefault(); browse($('pk-path').value); });
    on('pk-use', 'click', useThis);
    on('pk-cancel', 'click', closePicker);
    on('pickdlg', 'click', e => { if (e.target === $('pickdlg')) closePicker(); });
  });
  return {update, open: () => open('change'), closePicker};
})();
