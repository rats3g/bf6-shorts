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
};
