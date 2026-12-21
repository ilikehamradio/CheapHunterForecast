// Renders a captured terminal screen as a clean terminal-window picture for the install guides.
//   node term.cjs IN.ans OUT.png "window title" [COLUMNS]
// IN.ans is the output of `tmux capture-pane -p -e` from a real session in a throwaway VM: text with ANSI colour
// codes. Nothing is typed or invented here; trailing blank lines are dropped. Lines made of the half-block
// characters a terminal QR code uses are drawn without line gaps, so the code stays scannable.
const fs = require("fs");
const { chromium } = require("playwright");

const [inFile, outFile, title, colsArg] = process.argv.slice(2);
const COLS = Number(colsArg || 100);

// One Dark-like palette: 16 ANSI colours
const PAL = ["#3f4451", "#e06c75", "#98c379", "#e5c07b", "#61afef", "#c678dd", "#56b6c2", "#d7dae0",
  "#5c6370", "#f07c85", "#a8d389", "#f5d08b", "#71bfff", "#d688ed", "#66c6d2", "#ffffff"];
const FG = "#d7dae0", BG = "#1e2127";
function c256(n) {
  if (n < 16) return PAL[n];
  if (n >= 232) { const v = 8 + (n - 232) * 10; return `rgb(${v},${v},${v})`; }
  n -= 16; const s = [0, 95, 135, 175, 215, 255];
  return `rgb(${s[Math.floor(n / 36)]},${s[Math.floor(n / 6) % 6]},${s[n % 6]})`;
}
const esc = (t) => t.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

function lineToHtml(line) {
  let st = {}, html = "", open = false;
  const flush = (text) => {
    if (!text) return;
    let fg = st.fg, bg = st.bg;
    if (st.rev) [fg, bg] = [bg || BG, fg || FG];
    if (st.bold && typeof st.fgi === "number" && st.fgi < 8 && !st.rev) fg = PAL[st.fgi + 8];
    const css = [fg && `color:${fg}`, bg && `background:${bg}`, st.bold && "font-weight:bold",
      st.dim && "opacity:.65", st.ital && "font-style:italic", st.ul && "text-decoration:underline"]
      .filter(Boolean).join(";");
    html += css ? `<span style="${css}">${esc(text)}</span>` : esc(text);
  };
  const re = /\x1b\[([0-9;:]*)m|\x1b\[[0-9;?]*[A-Za-z]|\x1b[()][0-9A-Za-z]|\x1b\][^\x07]*\x07/g;
  let last = 0, m;
  while ((m = re.exec(line))) {
    flush(line.slice(last, m.index)); last = re.lastIndex;
    if (m[1] === undefined) continue;
    const p = (m[1] || "0").split(/[;:]/).map(Number);
    for (let i = 0; i < p.length; i++) {
      const v = p[i];
      if (v === 0) st = {};
      else if (v === 1) st.bold = true; else if (v === 2) st.dim = true; else if (v === 3) st.ital = true;
      else if (v === 4) st.ul = true; else if (v === 7) st.rev = true;
      else if (v === 22) st.bold = st.dim = false; else if (v === 23) st.ital = false;
      else if (v === 24) st.ul = false; else if (v === 27) st.rev = false;
      else if (v >= 30 && v <= 37) { st.fg = PAL[v - 30]; st.fgi = v - 30; }
      else if (v >= 90 && v <= 97) { st.fg = PAL[v - 82]; st.fgi = v - 82; }
      else if (v === 39) { st.fg = undefined; st.fgi = undefined; }
      else if (v >= 40 && v <= 47) st.bg = PAL[v - 40];
      else if (v >= 100 && v <= 107) st.bg = PAL[v - 92];
      else if (v === 49) st.bg = undefined;
      else if ((v === 38 || v === 48) && p[i + 1] === 5) { st[v === 38 ? "fg" : "bg"] = c256(p[i + 2]); if (v === 38) st.fgi = p[i + 2]; i += 2; }
      else if ((v === 38 || v === 48) && p[i + 1] === 2) { st[v === 38 ? "fg" : "bg"] = `rgb(${p[i + 2]},${p[i + 3]},${p[i + 4]})`; i += 4; }
    }
  }
  flush(line.slice(last));
  return html || " ";
}

async function main() {
  let lines = fs.readFileSync(inFile, "utf8").replace(/\r/g, "").split("\n");
  while (lines.length && lines[lines.length - 1].replace(/\x1b\[[0-9;]*m/g, "").trim() === "") lines.pop();
  const plain = (l) => l.replace(/\x1b\[[0-9;:]*m/g, "");
  // QR-code lines (only half blocks and spaces) become one crisp SVG: 1 column = 1 module wide, 2 modules high
  const isQr = (l) => /[\u2580\u2584\u2588]/.test(plain(l)) && /^[ \u00a0\u2580\u2584\u2588]+$/.test(plain(l));
  const M = 6, parts = [];
  for (let i = 0; i < lines.length;) {
    if (!isQr(lines[i])) { parts.push(`<div class="l">${lineToHtml(lines[i])}</div>`); i++; continue; }
    const block = []; while (i < lines.length && isQr(lines[i])) block.push(plain(lines[i++]));
    const w = Math.max(...block.map((b) => b.length));
    let r = "";
    block.forEach((b, y) => [...b].forEach((ch, x) => {
      if (ch === "\u2580" || ch === "\u2588") r += `<rect x="${x * M}" y="${y * 2 * M}" width="${M}" height="${M}"/>`;
      if (ch === "\u2584" || ch === "\u2588") r += `<rect x="${x * M}" y="${(y * 2 + 1) * M}" width="${M}" height="${M}"/>`;
    }));
    parts.push(`<div class="qr"><svg width="${w * M}" height="${block.length * 2 * M}" shape-rendering="crispEdges" fill="${FG}">${r}</svg></div>`);
  }
  const body = parts.join("");
  const html = `<!doctype html><meta charset="utf-8"><style>
    body{margin:0;background:#f4f5f7;padding:20px;display:inline-block}
    .win{border-radius:10px;overflow:hidden;box-shadow:0 6px 24px rgba(0,0,0,.25);background:${BG};display:inline-block;
      font:15px/1.35 "DejaVu Sans Mono",monospace;padding:0}
    .bar{background:#2c313a;color:#abb2bf;font:13px/1 sans-serif;padding:10px 14px;display:flex;align-items:center;gap:8px}
    .dot{width:12px;height:12px;border-radius:50%;display:inline-block}
    .t{flex:1;text-align:center;margin-right:60px}
    .scr{padding:12px 16px 14px;color:${FG};width:${COLS}ch;white-space:pre}
    .l{min-height:1.35em} .qr{padding:6px 0;line-height:0}
  </style><div class="win"><div class="bar"><span class="dot" style="background:#e06c75"></span>
  <span class="dot" style="background:#e5c07b"></span><span class="dot" style="background:#98c379"></span>
  <span class="t">${esc(title)}</span></div><div class="scr">${body}</div></div>`;
  const browser = await chromium.launch();
  const page = await browser.newPage({ deviceScaleFactor: 1, viewport: { width: 1400, height: 800 } });
  await page.route("**/*", (r) => r.abort());          // nothing to fetch: the page is self-contained
  await page.setContent(html);
  await page.locator("body").screenshot({ path: outFile });
  await browser.close();
}
main().catch((e) => { console.error(e); process.exit(1); });
