// The code is behind the # of the scanned link. Sent once, by the page: something that only looks at
// the link (a preview) doesn't use it up.
const code = location.hash.slice(1);
history.replaceState(null, '', '/');
if (code) signIn();
async function signIn() {
  const say = (title, text) => { document.getElementById('t').textContent = title; document.getElementById('p').textContent = text; };
  say('Signing in…', '');
  try {
    const r = await fetch('/api/sign-in', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({code})});
    if (r.ok) location.replace('/');
    else say('That code no longer works', 'Each code works once, for a few minutes. Press “Use my phone” on the PC for a new one.');
  } catch (e) {
    say('Your PC doesn’t answer', 'Is this phone on the same Wi-Fi, and bf6-shorts still open? Then scan a new code.');
  }
}
