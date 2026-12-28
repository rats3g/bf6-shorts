// The thumbnail: the frame with the text drawn over it, for the review page (review.html) and the phone page
// (phone-thumb.js), so both show and save the same picture. What it's drawn from is upload.py's.
// One global name, and no inline handlers: the phone page's Content-Security-Policy refuses them.
'use strict';
const Thumb = {
  // The size YouTube recommends: 2160 x 3840 for a Short, 3840 x 2160 for a video on its side (Help, "Add custom
  // thumbnails"). A frame of another shape (a square video) keeps it: cropping would cut off what the video shows.
  size(w, h) {
    const near = (a, b) => Math.abs(a / b - 1) < 0.02;          // a 720p recording's 404 x 720 is 9:16 too
    if (w > h) { const H = Math.round(3840 * h / w); return [3840, near(H, 2160) ? 2160 : H]; }
    const H = Math.round(2160 * h / w);
    return [2160, near(H, 3840) ? 3840 : H];
  },
  // Loads an included font; its name in CSS (fonts.css).
  async included(family) {
    await document.fonts.load(`40px "T ${family}"`).catch(() => {});
    return `T ${family}`;
  },
  // The text's lines: its own line breaks, and wrapped between words where it gets too wide.
  wrap(c, text, max) {
    const out = [];
    for (const line of text.split('\n')) {
      let cur = '';
      for (const w of line.split(/\s+/).filter(Boolean)) {
        const t = cur ? cur + ' ' + w : w;
        if (cur && c.measureText(t).width > max) { out.push(cur); cur = w; } else cur = t;
      }
      if (cur) out.push(cur);
    }
    return out;
  },
  // Draws it on a canvas, `width` pixels wide. Everything is laid out on 1080 wide, whatever the canvas is: a
  // look's size means that, and what the page shows small is what the file has.
  draw(cv, img, look, face, width = 1080) {
    const [fw, fh] = this.size(img.naturalWidth, img.naturalHeight), W = 1080, H = 1080 * fh / fw, c = cv.getContext('2d');
    cv.width = width; cv.height = Math.round(width * fh / fw);
    c.setTransform(width / W, 0, 0, cv.height / H, 0, 0);
    c.imageSmoothingQuality = 'high';
    const s = Math.max(W / img.naturalWidth, H / img.naturalHeight), w = img.naturalWidth * s, h0 = img.naturalHeight * s;
    c.drawImage(img, (W - w) / 2, (H - h0) / 2, w, h0);
    // Smaller than asked when a word is wider than the frame, or the lines are taller.
    let size = look.size, lines, pad;
    for (;; size -= 2) {
      c.font = `${size}px "${face}", "Segoe UI", sans-serif`;
      pad = size * 0.26;
      lines = this.wrap(c, look.text, W * 0.94 - 2 * pad);
      if (size <= 20 || (lines.every(l => c.measureText(l).width <= W * 0.94 - 2 * pad) && lines.length * size * 1.3 <= H * 0.72)) break;
    }
    if (!lines.length) return;
    // Clear of the edges the channel page's grid crops, and of the view count at the bottom.
    const lh = size * 1.3, h = lines.length * lh;
    const top = look.position === 'top' ? H * 0.13 : look.position === 'bottom' ? H * 0.87 - h : (H - h) / 2;
    c.textAlign = 'center'; c.textBaseline = 'alphabetic';
    if (look.opacity > 0) {   // one box per line, filled as one shape: overlaps don't show when see-through
      const p = new Path2D(), widths = lines.map(l => c.measureText(l).width + 2 * pad), r = size * 0.16;
      widths.forEach((w, i) => {
        p.roundRect((W - w) / 2, top + i * lh, w, lh, r);
        // Where two lines meet, square across the narrower one, so they join into one shape.
        if (i) { const n = Math.min(w, widths[i - 1]); p.rect((W - n) / 2, top + i * lh - r, n, 2 * r); }
      });
      c.globalAlpha = look.opacity / 100; c.fillStyle = look.background; c.fill(p); c.globalAlpha = 1;
    }
    // Capitals centered in their box, whatever the font's own line height.
    const cap = c.measureText('H').actualBoundingBoxAscent;
    c.fillStyle = look.color;
    lines.forEach((l, i) => c.fillText(l, W / 2, top + i * lh + (lh + cap) / 2));
  },
  // The file to upload, full size (a few MB; YouTube takes 50): a JPEG as a Blob.
  async file(img, look, face) {
    const cv = document.createElement('canvas');
    this.draw(cv, img, look, face, this.size(img.naturalWidth, img.naturalHeight)[0]);
    const blob = await new Promise(done => cv.toBlob(done, 'image/jpeg', 0.92));
    cv.width = cv.height = 0;            // an iPhone keeps a canvas' memory for long otherwise
    if (!blob) throw new Error('The picture could not be made');
    return blob;
  },
  // A Blob's bytes as base64, to send to the tool in JSON.
  base64: blob => new Promise((ok, no) => {
    const r = new FileReader();
    r.onload = () => ok(r.result.slice(r.result.indexOf(',') + 1)); r.onerror = no;
    r.readAsDataURL(blob);
  }),
  // The strip in `box` to pick the frame on: the short's frames, its kills marked. Calls pick({moment, t}) as it is
  // dragged (a cut's moment and the time in its clip: upload.own_frame), pick(null) for the suggested frame.
  // show(frames, src): upload.frames_view and the strip's picture; no frames, no strip.
  strip(box, pick) {
    const BAR = 6;                      // the slider's thumb: its middle goes from BAR/2 to the width less BAR/2
    if (!document.getElementById('thumb-strip-css')) document.head.insertAdjacentHTML('beforeend', `<style id="thumb-strip-css">
      .fstrip-h { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; margin-bottom: 6px; }
      .fstrip-h span { color: var(--muted); font-size: 12px; font-variant-numeric: tabular-nums; }
      .fstrip { position: relative; aspect-ratio: 90 / 16; background: var(--panel2); border-radius: 6px; cursor: ew-resize;
                touch-action: pan-y; -webkit-user-select: none; user-select: none; -webkit-touch-callout: none; }
      .fstrip img { position: absolute; inset: 0; width: 100%; height: 100%; border-radius: 6px; pointer-events: none; }
      .fstrip i { position: absolute; bottom: 0; width: 2px; height: 24%; margin-left: -1px; background: var(--bad); box-shadow: 0 0 0 1px #0008; pointer-events: none; }
      .fstrip input { position: absolute; inset: -4px 0; width: 100%; height: calc(100% + 8px); margin: 0; padding: 0; appearance: none; -webkit-appearance: none;
                      background: none; pointer-events: none; }
      .fstrip input::-webkit-slider-runnable-track { height: 100%; background: none; }
      .fstrip input::-moz-range-track { height: 100%; background: none; }
      .fstrip input::-webkit-slider-thumb { appearance: none; -webkit-appearance: none; width: ${BAR}px; height: 100%; border: 0; border-radius: 3px; background: var(--accent); box-shadow: 0 0 0 2px #000b; }
      .fstrip input::-moz-range-thumb { width: ${BAR}px; height: 100%; border: 0; border-radius: 3px; background: var(--accent); box-shadow: 0 0 0 2px #000b; }
      .fstrip input:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 6px; }
      .fstrip-b { display: flex; gap: 8px; margin-top: 8px; }
      .fstrip-b .again { margin-left: auto; }</style>`);
    box.innerHTML = `<div class="fstrip-h"><b>Frame</b><span></span></div>
      <div class="fstrip"><img alt="" hidden><input type="range" step="0.05" aria-label="Frame"></div>
      <div class="fstrip-b"><button type="button" class="b small" aria-label="A little earlier" title="A little earlier (&larr; on the strip)"><i class="i i-left"></i></button>
        <button type="button" class="b small" aria-label="A little later" title="A little later (&rarr; on the strip)"><i class="i i-right"></i></button>
        <button type="button" class="b small again" title="Go back to the biggest moment's last kill">Suggested frame</button></div>`;
    const at = box.querySelector('input'), img = box.querySelector('img'), says = box.querySelector('span'), strip = box.querySelector('.fstrip');
    const [back, on, again] = box.querySelectorAll('button');
    let F = null;
    const time = s => `${Math.floor(s / 60)}:${(Math.floor(s * 10) / 10 % 60).toFixed(1).padStart(4, '0')}`;
    const says_ = () => { says.textContent = time(+at.value); at.setAttribute('aria-valuetext', time(+at.value)); };
    const picked = () => {
      const p = +at.value, c = F.cuts.filter(c => c.start <= p + 0.001).pop() || F.cuts[0];
      again.hidden = false;
      says_();
      pick({moment: c.moment, t: Math.round((c.in + Math.max(0, p - c.start)) * 1000) / 1000});
    };
    at.oninput = picked;                 // by key
    const go = to => { const was = at.value; at.value = to; if (at.value !== was) picked(); };
    const step = by => go(+at.value + by);
    // By hand anywhere on the strip: an iPhone's own slider moves only when its thumb is held, which is thin here. A
    // finger that scrolls the page over the strip picks nothing (touch-action: the browser cancels the pointer).
    let from = null;                     // where a drag began; true once it moves the frame
    const goTo = e => { const b = strip.getBoundingClientRect(); go(+at.min + (at.max - at.min) * (e.clientX - b.left - BAR / 2) / (b.width - BAR)); };
    strip.onpointerdown = e => {
      if (!F || e.button || !e.isPrimary) return;
      e.preventDefault();
      at.focus({preventScroll: true});
      strip.setPointerCapture(e.pointerId);
      from = e.pointerType === 'mouse' || e.clientX;
      if (from === true) goTo(e);
    };
    strip.onpointermove = e => {
      if (from === null) return;
      if (from !== true && Math.abs(e.clientX - from) > 4) from = true;
      if (from === true) goTo(e);
    };
    strip.onpointerup = e => { if (from !== null) goTo(e); from = null; };
    strip.onpointercancel = () => { from = null; };
    back.onclick = () => step(-0.05);
    on.onclick = () => step(0.05);
    again.onclick = () => { again.hidden = true; pick(null); };
    img.onload = () => { img.hidden = false; };
    img.onerror = () => { img.hidden = true; };
    return {show(frames, src) {
      F = frames;
      box.hidden = !F;
      if (!F) return;
      at.min = F.start; at.max = Math.max(F.start, F.end - 0.05);
      if (from !== true) at.value = F.at;             // else it's under a finger
      again.hidden = !F.own;
      says_();
      strip.querySelectorAll('i').forEach(i => i.remove());
      for (const k of F.kills) {
        const part = Math.min(1, Math.max(0, (k - F.start) / ((at.max - F.start) || 1))), i = document.createElement('i');
        i.style.left = `calc(${BAR / 2}px + ${part} * (100% - ${BAR}px))`;
        strip.append(i);
      }
      if (img.getAttribute('src') !== src) img.src = src;
    }};
  },
};
