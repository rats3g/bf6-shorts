// On every page, the phone's too: the links to the other pages, questions in the tool's own dialog, and how a date is written.
// No inline handlers (the phone page's CSP) and only these global names: Nav, Ask, When, Menu.
const Nav = {
  unsaved: null,          // a page's own: () => is there something to lose by leaving?
  pages: [['/', 'Shorts'], ['/kills/', 'Kills'], ['/weapons/', 'Weapons'], ['/presets/', 'Recipes and styles'], ['/auto/', 'Automatic'], ['/stats/', 'Stats'], ['/disk/', 'Disk use']],
  draw(el) {
    el.innerHTML = '<a class="brand" href="/"><img src="/favicon.svg" alt="">bf6-shorts</a>' + this.pages.map(([url, name]) =>
      `<a href="${url}"${location.pathname === url ? ' aria-current="page"' : ''}>${name}</a>`).join('');
  },
  // Resolves when no button is held down (or finger): a list made again between a press and its release has another button
  // there, and the browser then makes no click at all. A moment after the release, as the click comes after that.
  held: false,
  async released() { while (this.held) await new Promise(go => setTimeout(go, 20)); },
};
addEventListener('pointerdown', () => Nav.held = true, true);
for (const t of ['pointerup', 'pointercancel', 'blur']) addEventListener(t, e => { if (t !== 'blur' || e.target === window) Nav.held = false; }, true);
addEventListener('beforeunload', e => { if (Nav.unsaved && Nav.unsaved()) { e.preventDefault(); e.returnValue = ''; } });      // closing the tab: only the browser can ask
document.addEventListener('click', async e => {
  const a = e.target.closest('header a[href]');
  if (!a || !Nav.unsaved || !Nav.unsaved() || e.ctrlKey || e.metaKey || e.shiftKey) return;
  e.preventDefault();
  if (await Ask.leave()) { Nav.unsaved = null; location.href = a.href; }
});

// In place of the browser's confirm, alert and prompt, which a page here never uses (tests/test_design.py).
//   await Ask.yes('Delete it?', 'What that does', {yes: 'Delete', danger: true})     true, or false for Cancel, Esc and the back button
//   await Ask.say('It did not work')
//   await Ask.text('Save as a new style', 'Letters, digits, - and _', 'my-style-2', {yes: 'Save'})     what was typed, or ''
const Ask = {
  yes(title, text = '', {yes = 'OK', no = 'Cancel', danger = false, field = null} = {}) {
    return new Promise(done => {
      const make = (tag, set) => Object.assign(document.createElement(tag), set);
      const d = make('dialog', {className: 'dialog ask'}), row = make('div', {className: 'row'}), stop = () => d.close();
      const go = make('button', {type: 'button', className: `b ${danger ? 'danger' : 'accept'}`, textContent: yes, onclick: () => d.close('yes')});
      d.setAttribute('aria-label', title);
      if (no) row.append(make('button', {type: 'button', className: 'b', textContent: no, onclick: stop}));
      row.append(go);
      d.append(make('h3', {textContent: title}), ...(text ? [make('p', {textContent: text})] : []), ...(field ? [field] : []), row);
      // Every key is the question's, before any handler of the page: Space presses a button here and plays no video.
      const keys = e => {
        e.stopImmediatePropagation();
        if (field && e.key === 'Enter' && e.target === field) { e.preventDefault(); d.close('yes'); }
      };
      addEventListener('keydown', keys, true);
      // Going back while it asks: the page shows something else then, and the question was about what it showed before.
      for (const gone of ['hashchange', 'popstate']) addEventListener(gone, stop);
      d.onclose = () => {
        removeEventListener('keydown', keys, true);
        for (const gone of ['hashchange', 'popstate']) removeEventListener(gone, stop);
        d.remove(); done(d.returnValue === 'yes');
      };
      document.body.append(d);
      d.showModal();
      if (field) { field.focus(); field.select(); } else (danger && no ? row.firstElementChild : go).focus();
    });
  },
  say(title, text) { return this.yes(title, text, {no: ''}); },
  leave() { return this.yes('Leave without saving?', 'Your changes are lost.', {yes: 'Leave', no: 'Stay', danger: true}); },
  async text(title, text, value = '', {yes = 'Save'} = {}) {
    const field = Object.assign(document.createElement('input'), {type: 'text', value, spellcheck: false, autocomplete: 'off'});
    field.setAttribute('aria-label', title);
    return await this.yes(title, text, {yes, field}) ? field.value.trim() : '';
  },
};

// "Today, 9:04 PM", "Dec 18, 10:10 PM", "Dec 18, 2025": the order and the clock are the browser's.
const When = {
  of: t => new Date(/^\d{4}-\d\d-\d\d$/.test(t) ? t + 'T00:00' : t),        // a date alone is a day here, not in Greenwich
  day(t, year = false) {            // year: always say it, and never Today
    const d = this.of(t), at = x => new Date(x.getFullYear(), x.getMonth(), x.getDate()), now = new Date();
    if (isNaN(d)) return '';
    const ago = year ? -1 : Math.round((at(now) - at(d)) / 86400000);
    return ago === 0 ? 'Today' : ago === 1 ? 'Yesterday'
      : d.toLocaleDateString([], {day: 'numeric', month: 'short', ...((year || d.getFullYear() !== now.getFullYear()) && {year: 'numeric'})});
  },
  time(t) { return this.of(t).toLocaleTimeString([], {hour: 'numeric', minute: '2-digit'}); },
  at(t, within = false) {           // within: inside a sentence
    const s = isNaN(this.of(t)) ? '' : `${this.day(t)}, ${this.time(t)}`;
    return within ? s.replace(/^(Today|Yesterday)/, w => w.toLowerCase()) : s;
  },
  // "Dec 15, 2026, 9:46 PM–10:07 PM": a session
  span(a, b) { return `${this.day(a, true)}, ${this.time(a)}` + (b && this.time(b) !== this.time(a) ? '–' + this.time(b) : ''); },
  // A recipe's "recorded from", inside a sentence: a date, a date with a time, or words such as "7 days", which stay as they are
  said(t) { return !/^\d{4}-\d\d-\d\d/.test(t) ? String(t) : /\d\d:\d\d/.test(t) ? this.at(t, true) : this.day(t).replace(/^(Today|Yesterday)$/, w => w.toLowerCase()); },
};

// The menu behind a "…" button: <div class="more"><button aria-haspopup="menu" aria-expanded="false"> <div class="menu" role="menu"> <button role="menuitem">
const Menu = {
  items: m => [...m.querySelectorAll('.menu button:not(:disabled)')],
  close(back = false) {             // back: to its button
    document.querySelectorAll('.more.open').forEach(m => {
      m.classList.remove('open');
      m.firstElementChild.setAttribute('aria-expanded', false);
      if (back) m.firstElementChild.focus();
    });
  },
  open(m) {
    this.close();
    m.classList.add('open');
    m.firstElementChild.setAttribute('aria-expanded', true);
    this.items(m)[0]?.focus();
  },
};
document.addEventListener('click', e => {
  const b = e.target.closest('.more > button'), open = b && !b.parentElement.classList.contains('open');
  Menu.close();
  if (open) Menu.open(b.parentElement);
});
document.addEventListener('keydown', e => {
  const m = document.querySelector('.more.open');
  if (!m) return;
  const all = Menu.items(m), i = all.indexOf(document.activeElement);
  const to = {ArrowDown: all[(i + 1) % all.length], ArrowUp: all[(i || all.length) - 1], Home: all[0], End: all[all.length - 1]}[e.key];
  if (to) to.focus();
  else if (e.key === 'Escape') Menu.close(true);
  else { if (e.key === 'Tab') Menu.close(true); return; }
  e.preventDefault(); e.stopImmediatePropagation();
}, true);

// The keyboard stays in an open .modal, as it does in a <dialog> by itself: past its last field comes its first. On the page
// behind it, a key would press what you don't see, and a video there keeps Esc for itself.
let tabbedBack = false;
addEventListener('keydown', e => { if (e.key === 'Tab') tabbedBack = e.shiftKey; }, true);
document.addEventListener('focusin', e => {
  const seen = x => x.getClientRects().length > 0, m = [...document.querySelectorAll('.modal')].filter(seen).pop();
  if (!m || m.contains(e.target) || e.target.closest('dialog')) return;
  const all = [...m.querySelectorAll('a[href], button, input, select, textarea, summary, video, [tabindex]')].filter(x => seen(x) && !x.disabled && x.tabIndex >= 0);
  if (all.length) all[tabbedBack ? all.length - 1 : 0].focus(); else e.target.blur();
});

// A thumbnail that isn't there (yet): its frame says so (.nopic in base.css), until it is.
for (const how of ['error', 'load']) document.addEventListener(how, e => {
  if (e.target.tagName === 'IMG') e.target.closest('.media, .thumb, .pic')?.classList.toggle('nopic', how === 'error');
}, true);
