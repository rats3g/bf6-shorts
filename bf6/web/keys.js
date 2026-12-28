// The keys of a page, on every page: `?` or the ? button in the header shows them. The page says
// which it has, with Keys.list(sections): [{title, keys: [[keys, what they do], ...]}, ...].
// Keys are written as '← →', 'Space or Enter', '1 to 3', 'Shift+←'. A new key in a page goes in its
// list too (tests/test_keys_page.py compares them).
// Also on every page: a button with `data-once` takes only the first click of a double-click. For buttons that go away
// or make room: by the second click another one is under the mouse, of something you didn't mean.
// And: the volume (and mute) you set on a video goes for every video with controls, on every page, until you change it.
(() => {
  const KEY = 'bf6-volume';
  let last = null;
  const saved = () => { try { return JSON.parse(localStorage.getItem(KEY)) || last; } catch (e) { return last; } };
  const own = e => e.target.tagName === 'VIDEO' && e.target.controls;      // not the silent ones that play under the mouse
  const take = e => {
    const v = e.target, to = saved();
    if (!own(e) || !to || !(to.volume >= 0 && to.volume <= 1)) return;
    v.volume = to.volume;
    if (v.dataset.silenced !== 'muted') v.muted = !!to.muted;              // (review.html silenceVideo: that one has to stay muted)
  };
  // Media events don't bubble, but they do pass the document on their way down. A video takes the volume when it gets a
  // file, before it sounds, and again when it plays: another one, or another tab, can have changed it.
  for (const ev of ['loadstart', 'play']) document.addEventListener(ev, take, true);
  document.addEventListener('volumechange', e => {
    if (!own(e)) return;
    const v = e.target, was = saved() || {};
    last = {volume: v.volume, muted: v.dataset.silenced === 'muted' ? !!was.muted : v.muted};
    try { localStorage.setItem(KEY, JSON.stringify(last)); } catch (err) { /* until the page goes */ }
  }, true);
})();
const Keys = (() => {
  const css = `
    .keysbtn { background: none; color: var(--muted); border: 1px solid var(--line); border-radius: 50%; width: 24px; height: 24px;
               padding: 0; font: 600 13px/1 system-ui, "Segoe UI", sans-serif; cursor: pointer; flex: none; }
    .keysbtn:hover { color: var(--text); border-color: #46505e; }
    .keysdlg { position: fixed; inset: 0; z-index: 50; display: grid; place-items: center; background: rgba(0,0,0,.7); }
    .keysdlg[hidden] { display: none; }
    .keysdlg > div { background: var(--panel); color: var(--text); border: 1px solid var(--line); border-radius: 10px; padding: 16px 20px 20px;
                     width: min(880px, 94vw); max-height: 88vh; overflow: auto; box-shadow: 0 10px 40px #000c; outline: none; }
    .keysdlg .kh { display: flex; align-items: center; justify-content: space-between; }
    .keysdlg h2 { margin: 0; font-size: 17px; font-weight: 600; color: var(--text); text-transform: none; letter-spacing: 0; }
    .keysdlg .kx { background: none; border: 0; color: var(--muted); font-size: 24px; line-height: 1; padding: 0 4px; cursor: pointer; }
    .keysdlg .kx:hover { color: var(--text); }
    .keysdlg .ks { columns: 2 340px; column-gap: 32px; }
    .keysdlg section { break-inside: avoid; padding-top: 14px; }
    .keysdlg h3 { margin: 0 0 6px; font-size: 12px; font-weight: 600; color: var(--muted); text-transform: uppercase; letter-spacing: .04em; }
    .keysdlg p { margin: 10px 0 0; }
    .keysdlg dl { display: grid; grid-template-columns: 124px 1fr; gap: 5px 12px; margin: 0; font-size: 14px; line-height: 1.4; }
    .keysdlg dt { color: var(--muted); font-size: 12px; white-space: nowrap; } .keysdlg dd { margin: 0; }
    .keysdlg kbd { display: inline-block; min-width: 22px; text-align: center; font: 12px/1.5 system-ui, "Segoe UI", sans-serif; color: var(--text);
                   background: var(--panel2); border: 1px solid var(--line); border-bottom-width: 2px; border-radius: 4px; padding: 0 5px; }`;
  const esc = s => String(s).replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
  const keyHtml = k => k.split(' ').map(t => ['or', 'to'].includes(t) ? t
    : (t.length > 1 ? t.split('+') : [t]).map(x => `<kbd>${esc(x)}</kbd>`).join('+')).join(' ');
  let box = null, back = null, sections = [];
  function make() {
    document.head.insertAdjacentHTML('beforeend', `<style>${css}</style>`);
    box = document.createElement('div');
    box.className = 'keysdlg'; box.hidden = true;
    box.addEventListener('click', e => { if (e.target === box || e.target.closest('.kx')) close(); });
    document.body.append(box);
  }
  function list(s) { sections = s; }
  function render() {
    const all = [...sections, {title: 'On every page', keys: [['?', 'show or hide these keys']]}];
    box.innerHTML = `<div role="dialog" aria-modal="true" aria-labelledby="keys-t" tabindex="-1">
      <div class="kh"><h2 id="keys-t">Keys on this page</h2><button class="kx" title="Close (Esc)" aria-label="Close"><i class="i i-close"></i></button></div>
      ${sections.length ? '' : '<p>This page has no keys of its own.</p>'}
      <div class="ks">${all.map(x => `<section><h3>${esc(x.title)}</h3><dl>${
        x.keys.map(([k, what]) => `<dt>${keyHtml(k)}</dt><dd>${esc(what)}</dd>`).join('')}</dl></section>`).join('')}</div></div>`;
  }
  function open() { render(); back = document.activeElement; box.hidden = false; box.firstElementChild.focus(); }
  function close() { box.hidden = true; box.innerHTML = ''; if (back && back.isConnected) back.focus({preventScroll: true}); back = null; }
  const typing = t => t.isContentEditable || ['TEXTAREA', 'SELECT'].includes(t.tagName)
    || (t.tagName === 'INPUT' && !['checkbox', 'radio', 'range', 'color'].includes(t.type));
  make();
  // On the window, before the page's own handlers: they get no key while the list is open.
  window.addEventListener('keydown', e => {
    const shown = !box.hidden, ask = e.key === '?' && !e.ctrlKey && !e.altKey && !e.metaKey;
    if (shown) e.stopImmediatePropagation();
    else if (!ask || typing(e.target) || document.querySelector('dialog[open]')) return;
    if (shown && (ask || e.key === 'Escape')) { e.preventDefault(); close(); }
    else if (ask) { e.preventDefault(); e.stopImmediatePropagation(); open(); }
  }, true);
  window.addEventListener('click', e => {
    if (e.detail > 1 && e.target.closest('[data-once]')) { e.preventDefault(); e.stopImmediatePropagation(); }
  }, true);
  return {list, open, close, get sections() { return sections; }};
})();
