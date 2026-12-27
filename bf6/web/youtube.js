// Upload to YouTube, on the review page's Video tab (bf6/youtube.py): signing in, the dialog before each upload, how far it
// is, and what was uploaded. All of it stays hidden while the tool has no Google client file. One global name; the page gives
// what this needs of it (Tube.mount). Nothing is uploaded but by the dialog's Upload button.
const Tube = (() => {
  const css = `
    .yt .row { display: flex; align-items: center; gap: 8px 12px; flex-wrap: wrap; } .yt .row > .grow { flex: 1; }
    .yt [hidden] { display: none !important; }
    .yt .say { color: var(--muted); font-size: 12px; word-break: normal; } .yt a, .ytd a { color: var(--accent); }
    .yt .bad { color: var(--bad); font-size: 13px; } .yt .warn { color: var(--warn); font-size: 12px; }
    .yt .bar { width: 100%; height: 8px; }
    .yt ul { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 8px; } .yt li { font-size: 13px; }
    .yt .lnk { font-size: 12px; } .yt .foot a { color: var(--muted); }
    .yt .logo { display: block; margin-right: 6px; } .yt .logo img { display: block; }        /* as large and as free as YouTube wants its logo */
    .ytd { background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 18px 20px; width: min(520px, 94vw); max-height: 92vh;
           overflow: auto; box-sizing: border-box; }
    .ytd h3 { margin: 0 0 12px; font-size: 17px; } .ytd p { margin: 0 0 12px; } .ytd .say { color: var(--muted); font-size: 12px; }
    .ytd dl { display: grid; grid-template-columns: 76px minmax(0, 1fr); gap: 6px 12px; margin: 0 0 12px; } .ytd dt { color: var(--muted); }
    .ytd dd { margin: 0; overflow-wrap: anywhere; }
    .ytd fieldset { border: 1px solid var(--line); border-radius: 8px; padding: 8px 12px 10px; margin: 0 0 12px; } .ytd legend { padding: 0 4px; color: var(--muted); }
    .ytd label { display: block; padding: 3px 0; cursor: pointer; } .ytd input { vertical-align: -2px; } .ytd label small { color: var(--muted); font-size: 12px; }
    .ytd [type=datetime-local] { margin: 2px 0 4px 22px; background: var(--bg); color: inherit; border: 1px solid var(--line); border-radius: 6px; padding: 4px 8px; font: inherit; color-scheme: dark; }
    .ytd .two { display: flex; gap: 22px; } .ytd .note { border: 1px solid var(--warn); border-radius: 8px; padding: 10px 12px; margin: 0 0 12px; }
    .ytd .note p { margin: 0 0 6px; } .ytd .err { color: var(--bad); } .ytd .row { display: flex; justify-content: flex-end; gap: 8px; }`;
  const $ = id => document.getElementById(id);
  const esc = s => String(s).replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
  const SEEN = {private: 'Private', unlisted: 'Unlisted', public: 'Public'};
  const TERMS = `<a href="https://www.youtube.com/t/terms" target="_blank" rel="noopener">YouTube's Terms of Service</a>`;
  // Of an upload: who sees it, or when it goes public.
  const over = u => new Date(u.publish_at) <= new Date();
  const seenBy = u => u.publish_at ? `${over(u) ? 'Was to go public' : 'Scheduled for'} ${day(u.publish_at)}` : SEEN[u.visibility] || '';
  const day = t => { const d = new Date(t); return isNaN(d) ? '' : d.toLocaleDateString([], {day: 'numeric', month: 'short', year: 'numeric'}) + ', ' + d.toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'}); };
  let page = null, Y = null, said = '', wrong = '', seen = null, sending = false, list = '';

  // page: {root, req, text() -> {title, description, tags}, saved() waits for edits, picture() -> the thumbnail's Blob or null,
  //        apply(what the tool says of the short), poll()}
  function mount(p) {
    page = p;
    document.head.insertAdjacentHTML('beforeend', `<style>${css}</style>`);
    page.root.classList.add('yt');
    page.root.innerHTML = `
      <div class="row"><a href="https://www.youtube.com" target="_blank" rel="noopener" class="logo"><img src="/youtube-logo.png" alt="YouTube" width="99" height="22"></a><b class="grow">Upload to YouTube</b><button class="lnk" id="yt-out" data-do="sign-out" title="Withdraws bf6-shorts' access to your account and deletes it from this PC">Sign out</button></div>
      <div class="bad" id="yt-bad" role="alert" hidden></div><div class="say" id="yt-said" role="status" hidden></div>
      <div id="yt-in" hidden><p class="say" style="margin:0 0 10px">Sign in once, in your browser, and this short goes to your channel from here. bf6-shorts asks for two things
        only: to upload videos, and to see which channel is yours. By signing in you agree to its privacy policy and to YouTube's Terms of Service (below).</p>
        <button class="b accept" data-do="sign-in">Sign in to YouTube</button></div>
      <div id="yt-wait" hidden><p class="say" style="margin:0 0 10px">Go on in the tab that opened: Google asks which account, and whether bf6-shorts may use it. Leave both boxes ticked.</p>
        <div class="row"><button class="b" id="yt-again" data-do="sign-in">Open that page again</button><button class="b" data-do="not-now">Cancel</button></div></div>
      <div id="yt-run" hidden><div class="row"><span class="grow say" id="yt-phase"></span><button class="b small" id="yt-cancel" data-do="cancel">Cancel</button></div>
        <div class="bar" style="margin-top:8px"><i></i></div></div>
      <div id="yt-go" hidden><button class="b accept" id="yt-upload" data-do="look">Upload to YouTube…</button>
        <span class="say" id="yt-first" style="margin-left:8px">Asks a few things first.</span></div>
      <ul id="yt-list" hidden></ul>
      <div class="say foot"><a id="yt-privacy" target="_blank" rel="noopener">Privacy policy</a> · ${TERMS} · <a href="https://www.google.com/policies/privacy" target="_blank" rel="noopener">Google's privacy policy</a></div>`;
    page.root.addEventListener('click', e => { const b = e.target.closest('[data-do]'); if (b && e.detail < 2) act(b.dataset.do); });
    const d = document.createElement('div');
    d.className = 'modal'; d.id = 'ytdlg';
    document.body.append(d);
    d.addEventListener('click', e => { if (e.target === d || e.target.closest('[data-do=close]')) close(); });
    d.addEventListener('change', ready);
    d.addEventListener('input', e => { if (e.target.id === 'ytd-when') { d.querySelector('[value=scheduled]').checked = true; ready(); } });
    d.addEventListener('submit', e => { e.preventDefault(); send(); });
    // The page's own keys do nothing while the dialog is open.
    document.addEventListener('keydown', e => {
      if (!d.classList.contains('on')) return;
      e.stopImmediatePropagation();
      if (e.key === 'Escape') close();
    }, true);
  }
  const running = () => !!Y && !!Y.job && Y.job.state === 'running';
  // While something changes by itself; and how soon to look again (ms).
  const busy = () => !!Y && (running() ? 700 : Y.signing_in || Y.uploads.some(u => u.thumbnail === 'waiting') ? 2000 : 0);

  function show(y) {
    Y = y || null;
    page.root.hidden = !Y || page.away();         // (a quick draft plays there: what is uploaded is the built video)
    if (!Y) { close(); return; }
    const run = running(), j = Y.job;
    const bad = wrong || Y.problem || (j && j.state === 'failed' ? j.error : '');
    $('yt-bad').hidden = !bad || run; if ($('yt-bad').textContent !== bad) $('yt-bad').textContent = bad;
    $('yt-said').hidden = !said; $('yt-said').textContent = said;
    $('yt-privacy').href = Y.site + 'privacy.html';
    $('yt-out').hidden = !Y.signed_in; $('yt-out').disabled = run;
    $('yt-in').hidden = Y.signed_in || Y.signing_in;
    $('yt-wait').hidden = Y.signed_in || !Y.signing_in;
    $('yt-go').hidden = !Y.signed_in || run;
    $('yt-run').hidden = !run;
    if (run) {
      const n = j.progress, bar = page.root.querySelector('.bar');
      $('yt-phase').textContent = (j.phase || 'Starting') + (n != null ? ` ${Math.floor(n * 100)}%` : '') + (j.left ? `, ${j.left}` : '');
      bar.classList.toggle('busy', n == null);
      bar.firstElementChild.style.width = n == null ? '' : n * 100 + '%';
    }
    const html = (Y.cut_off && !run ? `<li class="warn">${Y.cut_off.whole ? 'The connection was lost at the very end of the last upload' : 'The last upload was cut off'}
        (${esc(day(Y.cut_off.when))}). Upload it again to go on from there.</li>` : '') + Y.uploads.map(item).join('');
    if (html !== list) { $('yt-list').innerHTML = html; list = html; }      // not at every look: a link keeps its focus
    $('yt-list').hidden = !html;
  }
  function item(u) {
    const thumb = u.thumbnail === 'waiting' ? '<div class="say">The thumbnail goes along once YouTube has processed the video. Leave bf6-shorts open until then.</div>'
      : u.thumbnail === 'set' ? '<div class="say">With your thumbnail.</div>' : u.thumbnail ? `<div class="say">${esc(u.thumbnail)}</div>` : '';
    const soon = !u.publish_at || !over(u) ? '' : `<div class="say">${Y.signed_in ? 'bf6-shorts asks YouTube whether it is public, and then marks the short as posted.'
      : 'Sign in, and bf6-shorts asks YouTube whether it is public.'}</div>`;
    // The API has nothing for the game (December 2026).
    const game = u.this_build && !u.refused ? `<div class="say">The game can only be set in YouTube Studio: in the video's details, under the category.</div>` : '';
    return `<li>${u.this_build ? '' : 'An earlier build: '}<b>${esc(seenBy(u))}</b>${u.publish_at ? ', uploaded' : ' on YouTube since'} ${esc(day(u.when))}
      · <a href="${esc(u.link)}" target="_blank" rel="noopener">Open video</a> · <a href="${esc(u.studio)}" target="_blank" rel="noopener">YouTube Studio</a>
      ${u.refused ? `<div class="bad">${esc(u.refused)}</div>` : (u.trouble ? `<div class="warn">${esc(u.trouble)}</div>` : '') + soon + thumb + game}</li>`;
  }

  async function ask(url, body) {
    const r = await page.req(url, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body || {})});
    return {ok: r.ok, res: await r.json().catch(() => ({}))};
  }
  async function act(what) {
    said = wrong = '';
    if (what === 'look') return look();
    if (what === 'cancel') {
      $('yt-cancel').disabled = true;
      const {ok, res} = await ask('api/youtube-cancel');
      $('yt-cancel').disabled = false;
      if (ok) said = 'Cancelled: nothing was uploaded.'; else said = res.error || '';
      if (ok) page.apply(res); else show(Y);
      return;
    }
    // Opened now, by the click, and sent to Google's page when its address is there: later, the browser blocks it.
    const tab = what === 'sign-in' ? window.open('about:blank', '_blank') : null;
    const {ok, res} = await ask('/api/youtube', {do: what}).catch(() => ({ok: false, res: {error: 'Is bf6-shorts still running?'}}));
    if (!ok) { if (tab) tab.close(); wrong = res.error || 'That did not work'; show(Y); return; }
    if (tab) { tab.opener = null; tab.location = res.url; } else if (res.url) location.href = res.url;
    if (res.said) said = res.said;
    page.poll();
  }

  // ---------------------------------------------------------------- the dialog
  async function look() {
    const b = $('yt-upload');
    b.disabled = true; b.textContent = 'Asking YouTube…';
    try {
      await page.saved();
      const {ok, res} = await ask('api/youtube-look');
      if (!ok) { wrong = res.error || 'YouTube did not answer'; page.poll(); show(Y); return; }
      open(res);
    } catch (e) { wrong = 'Is bf6-shorts still running?'; show(Y); }
    finally { b.disabled = false; b.textContent = 'Upload to YouTube…'; }
  }
  function open(got) {
    const T = page.text(), tags = T.tags.split(',').filter(t => t.trim()).length;
    seen = {...got, text: T};
    const again = got.before.length ? got.before.map(u => `<p>This build is on YouTube already${u.short === page.short() ? '' : ` (as ${esc(u.short)})`}: ${esc(seenBy(u).replace(/^./, c => c.toLowerCase()))},
        since ${esc(day(u.when))}. <a href="${esc(u.link)}" target="_blank" rel="noopener">Open video</a></p>`).join('') : got.maybe ? `<p>${esc(got.maybe)}
        <a href="https://studio.youtube.com" target="_blank" rel="noopener">Open YouTube Studio</a></p>` : '';
    $('ytdlg').innerHTML = `<form class="ytd" role="dialog" aria-modal="true" aria-labelledby="ytd-t">
      <h3 id="ytd-t">Upload to YouTube</h3>
      <dl><dt>Channel</dt><dd><b id="ytd-channel">${esc(got.channel.title)}</b></dd>
        <dt>Title</dt><dd id="ytd-title">${T.title.trim() ? esc(T.title) : '<span class="err">None yet: fill it in under Upload help</span>'}</dd></dl>
      <p class="say">The description (${T.description.length} characters), ${tags} tag${tags === 1 ? '' : 's'}${page.pictured() ? ' and the thumbnail' : ''} go along as they are under
        <i>Upload help</i>, in YouTube's category Gaming. The game itself can only be set in YouTube Studio, afterwards.</p>
      ${got.stale ? '<p class="warn">The cut list or style changed since this video was built: those changes are not in it.</p>' : ''}
      ${again ? `<div class="note">${again}<label><input type="checkbox" id="ytd-again"> Upload it once more, as a second video</label></div>` : ''}
      <fieldset><legend>Who can see it?</legend>
        <label><input type="radio" name="see" value="private" checked> Private <small>only you, until you change it in YouTube Studio</small></label>
        <label><input type="radio" name="see" value="unlisted"> Unlisted <small>everyone who has the link</small></label>
        <label><input type="radio" name="see" value="public"> Public <small>everyone, right away</small></label>
        <label><input type="radio" name="see" value="scheduled"> Scheduled <small>nobody but you sees it until</small></label>
        <input type="datetime-local" id="ytd-when" aria-label="Day and time" value="${local(tomorrow())}" min="${local(new Date())}"></fieldset>
      <fieldset><legend>Is it made for kids?</legend><div class="two">
        <label><input type="radio" name="kids" value="no"> No</label><label><input type="radio" name="kids" value="yes"> Yes</label></div>
        <small class="say">YouTube wants to know this of every video. <a href="https://support.google.com/youtube/answer/9528076" target="_blank" rel="noopener">What counts as made for kids</a></small></fieldset>
      <p class="say">By uploading, you confirm that the video follows ${TERMS}, which include its
        <a href="https://www.youtube.com/howyoutubeworks/policies/community-guidelines/" target="_blank" rel="noopener">Community Guidelines</a>, and doesn't violate anyone's copyright or privacy.</p>
      <p class="err" id="ytd-err" role="alert" hidden></p>
      <div class="row"><button type="button" class="b" data-do="close">Cancel</button><button class="b accept" id="ytd-go"></button></div></form>`;
    sending = false;
    $('ytdlg').classList.add('on');
    ready();
    $('ytdlg').querySelector('[name=see]').focus();
  }
  const two = n => String(n).padStart(2, '0');
  const local = d => `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}T${two(d.getHours())}:${two(d.getMinutes())}`;       // as the field has it
  const tomorrow = () => { const d = new Date(); return new Date(d.getFullYear(), d.getMonth(), d.getDate() + 1, 18); };
  // The time in the field, null when it isn't one or is over.
  const goesPublic = () => { const d = new Date($('ytd-when').value); return d > new Date() ? d : null; };
  const picked = name => (document.querySelector(`#ytdlg [name=${name}]:checked`) || {}).value;
  function ready() {
    if (!$('ytd-go')) return;
    const later = picked('see') === 'scheduled', at = goesPublic();
    $('ytd-go').textContent = sending ? 'Starting…' : !later ? `Upload as ${picked('see')}` : at ? `Upload, public ${day(at)}` : 'Upload as scheduled';
    $('ytd-go').disabled = sending || later && !at || !picked('kids') || !seen.text.title.trim() || !!$('ytd-again') && !$('ytd-again').checked;
    $('ytd-go').title = later && !at ? 'Choose a time that is still to come' : picked('kids') ? '' : 'Say first whether it is made for kids';
  }
  function close() { const d = $('ytdlg'); if (d && d.classList.contains('on')) { d.classList.remove('on'); d.innerHTML = ''; seen = null; if (Y) $('yt-upload').focus(); } }
  async function send() {
    if (sending || !seen || $('ytd-go').disabled) return;
    sending = true; ready();
    const at = picked('see') === 'scheduled' ? goesPublic() : null, visibility = at ? 'private' : picked('see'), now = seen, fail = t => { sending = false; if (seen !== now) return; $('ytd-err').textContent = t; $('ytd-err').hidden = false; ready(); };
    try {
      const blob = await page.picture().catch(() => null);
      const {ok, res} = await ask('api/youtube-upload', {...now.text, channel: now.channel.id, visibility, publish_at: at ? at.toISOString() : '', kids: picked('kids') === 'yes',
                                                        again: !!$('ytd-again') && $('ytd-again').checked, thumbnail: blob ? await Thumb.base64(blob) : ''});
      if (res.again) { sending = false; close(); look(); return; }        // uploaded meanwhile, from another tab
      if (!ok) return fail(res.error || 'The upload could not start');
      close();
      page.apply(res); page.poll();
    } catch (e) { fail('Is bf6-shorts still running?'); }
  }
  return {mount, show, busy};
})();
