// The quiet parts of a cut, for the review page and the phone page: which there are (as shorts.without_quiet), and
// playing and drawing a cut without them. A cut's parts are what stays of it: [[in, out], ...].
'use strict';
const Quiet = {
  AFTER: 1, BEFORE: 1.5, MIN: 0.5,
  // What stays of a cut from a to b with these kills. had: gaps ([out, in]) it already had, kept where they
  // are still inside it and no kill came near them: half of a cut split right after a kill has one without that kill.
  parts(a, b, kills, had = []) {
    const at = kills.filter(t => t >= a && t <= b).sort((x, y) => x - y), gaps = [];
    for (let i = 1; i < at.length; i++) {
      const x = +(at[i - 1] + this.AFTER).toFixed(2), y = +(at[i] - this.BEFORE).toFixed(2);
      if (y - x > this.MIN - 0.001) gaps.push([x, y]);
    }
    for (const [x, y] of had)
      if (x > a && y < b && !kills.some(t => t > x - this.AFTER + 0.01 && t < y + this.BEFORE - 0.01)) gaps.push([x, y]);
    const out = [];
    let from = a;
    for (const [x, y] of gaps.sort((p, q) => p[0] - q[0])) {
      if (x > from) out.push([from, x]);
      from = Math.max(from, y);
    }
    return [...out, [from, b]];
  },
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
