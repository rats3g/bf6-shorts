// The quiet parts of a cut, for the review page and the phone page: which there are (as shorts.without_quiet), and
// playing and drawing a cut without them. A cut's parts are what stays of it: [[in, out], ...].
'use strict';
const Quiet = {
  AFTER: 1, BEFORE: 1.5, MIN: 0.5,
  // What stays of a cut from a to b with these kills. was: the cut before its In or Out moved ({in, out, gaps}). What was
  // left out then stays so where it's still inside the cut, and what was shown between two kills stays too: both can be
  // changed by hand (moved, joined). Only between kills that weren't both in it is what is quiet found anew.
  parts(a, b, kills, was = null) {
    const had = was ? was.gaps : [], decided = (k, n) => was && (k >= was.in && n <= was.out || had.some(([x, y]) => x >= k && y <= n));
    const at = kills.filter(t => t >= a && t <= b).sort((x, y) => x - y), gaps = [];
    for (let i = 1; i < at.length; i++) {
      const x = +(at[i - 1] + this.AFTER).toFixed(2), y = +(at[i] - this.BEFORE).toFixed(2);
      if (y - x > this.MIN - 0.001 && !decided(at[i - 1], at[i])) gaps.push([x, y]);
    }
    for (const [x, y] of had) if (x > a && y < b) gaps.push([x, y]);
    const out = [];
    let from = a;
    for (const [x, y] of gaps.sort((p, q) => p[0] - q[0])) {
      if (x > from) out.push([from, x]);
      from = Math.max(from, y);
    }
    return [...out, [from, b]];
  },
  // The parts with one end of part k (0: its in, 1: its out) moved to t: as far as the part beside it (right beside it
  // they touch, and nothing is left out there), and not so far that nothing stays of its own.
  moved(parts, k, end, t) {
    const [a, b] = parts[k], least = Math.min(0.5, b - a), next = end ? parts[k + 1][0] : parts[k - 1][1];
    t = end ? Math.min(next, Math.max(t, a + least)) : Math.max(next, Math.min(t, b - least));
    if (Math.abs(next - t) < 0.1) t = next;
    return parts.map((p, i) => i !== k ? p : end ? [a, +t.toFixed(2)] : [+t.toFixed(2), b]);
  },
  // The parts with gap g (between part g and the next) shown again.
  joined: (parts, g) => [...parts.slice(0, g), [parts[g][0], parts[g + 1][1]], ...parts.slice(g + 2)],
  gaps: parts => parts.slice(1).map((p, i) => [parts[i][1], p[0]]),
  seconds: spans => spans.reduce((n, [a, b]) => n + b - a, 0),
  shows: (parts, t) => parts.some(([a, b]) => t >= a && t <= b),
  // Where a cut that plays goes on when it comes to t: the next part's In from a gap, else null.
  jump(parts, t) { const gap = this.gaps(parts).find(([x, y]) => t >= x && t < y - 0.03); return gap ? gap[1] : null; },
  // Seconds of the cut that have played at t.
  played: (parts, t) => parts.reduce((n, [a, b]) => n + Math.max(0, Math.min(t, b) - a), 0),
  // The part of a cut (as drawStyled takes it) that shows at t, as the build has it: a later one goes on from the one before.
  piece(cut, parts, t) {
    const i = Math.max(0, parts.filter(([a]) => t >= a - 0.02).length - 1), [a, b] = parts[i];
    if (!i) return {...cut, in: a, out: b};
    const before = cut.kill_times.filter(k => this.shows(parts.slice(0, i), k)).length;
    return {...cut, in: a, out: b, text: '', continues: true, counted: before > 0, offset: cut.offset + before};
  },
};
