// How-to docs: reading docs/howto/*.md and docs/disclaimers.md, checking them, and turning Markdown into HTML.
// No dependencies (Node.js only). The same file is in CheapHunter and CheapHunter Forecast (tools/docs/lib.mjs):
// keep the copies identical; what differs between the two is in tools/docs/config.mjs.
import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs';
import { dirname, join, normalize, posix, relative, sep } from 'node:path';

// ------------------------------------------------------------------------------------------------ reading
const KEYS = ['title', 'summary', 'keywords', 'synonyms', 'section', 'order', 'image', 'disclaimers'];
const LISTS = new Set(['keywords', 'synonyms', 'disclaimers']);

/** "---\nkey: value\n---\nbody" → {meta, body}. */
export function frontMatter(text) {
  const m = /^---\r?\n([\s\S]*?)\r?\n---\r?\n?([\s\S]*)$/.exec(text);
  if (!m) return { meta: null, body: text };
  const meta = {};
  for (const line of m[1].split(/\r?\n/)) {
    if (!line.trim()) continue;
    const k = /^([a-z_]+):\s*(.*)$/.exec(line);
    if (!k) {
      meta.__bad = (meta.__bad ?? []).concat(line);
      continue;
    }
    meta[k[1]] = k[2].trim();
  }
  for (const k of LISTS) {
    if (k in meta) meta[k] = meta[k] === 'none' || meta[k] === '' ? [] : meta[k].split(',').map((s) => s.trim()).filter(Boolean);
  }
  if ('order' in meta) meta.order = Number(meta.order);
  return { meta, body: m[2] };
}

/** docs/disclaimers.md → {intro, list: [{id, title, short, md}]}. A "Short: …" first line is the one-line form. */
export function parseDisclaimers(text) {
  const parts = text.split(/^## /m);
  const intro = parts.shift().replace(/^# .*\n/, '').trim();
  const list = parts.map((p) => {
    const nl = p.indexOf('\n');
    const head = (nl < 0 ? p : p.slice(0, nl)).trim();
    let md = (nl < 0 ? '' : p.slice(nl + 1)).trim();
    const m = /^(.*?)\s*\{#([a-z0-9-]+)\}$/.exec(head);
    let short = null;
    const s = /^Short:\s*(.+)\n*/.exec(md);
    if (s) {
      short = s[1].trim();
      md = md.slice(s[0].length).trim();
    }
    return { id: m ? m[2] : null, title: m ? m[1] : head, short, md };
  });
  return { intro, list };
}

const read = (f) => readFileSync(f, 'utf8');

/** Everything under docs/ the build needs. root = the repo. */
export function loadDocs(root) {
  const dir = join(root, 'docs/howto');
  const howtos = readdirSync(dir)
    .filter((f) => f.endsWith('.md') && !f.startsWith('_'))
    .sort()
    .map((f) => {
      const { meta, body } = frontMatter(read(join(dir, f)));
      return { slug: f.slice(0, -3), file: `docs/howto/${f}`, meta: meta ?? {}, body, hasMeta: !!meta };
    });
  const sections = read(join(dir, 'sections.txt')).split(/\r?\n/).map((s) => s.trim()).filter((s) => s && !s.startsWith('#'));
  const opt = (f) => (existsSync(join(dir, f)) ? read(join(dir, f)) : '');
  const disclaimers = parseDisclaimers(read(join(root, 'docs/disclaimers.md')));
  return { root, howtos, sections, intro: opt('_intro.md'), end: opt('_end.md'), disclaimers };
}

// ------------------------------------------------------------------------------------------------ Markdown
export const escapeHtml = (s) =>
  String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

/** The anchor GitHub gives a heading. */
export function anchor(text) {
  return text
    .trim()
    .toLowerCase()
    .replace(/<[^>]+>/g, '')
    .replace(/[^\p{L}\p{N}\s_-]/gu, '')
    .replace(/\s/g, '-');
}

/**
 * Inline Markdown → HTML. opts.link(href) → {href, attrs} or a string; opts.img(src) → src.
 * Raw HTML tags pass through (the docs are our own).
 */
export function inline(text, opts = {}) {
  const out = [];
  let i = 0;
  const plain = (s) => out.push(escapeHtml(s).replace(/&lt;(\/?(?:b|i|em|strong|code|kbd|br|sup|sub|small)\b[^&]*?)&gt;/g, '<$1>'));
  const fix = (h) => {
    const r = opts.link ? opts.link(h) : h;
    return typeof r === 'string' ? { href: r, attrs: '' } : r;
  };
  let buf = '';
  const flush = () => {
    if (buf) plain(buf);
    buf = '';
  };
  while (i < text.length) {
    const rest = text.slice(i);
    let m;
    if ((m = /^`([^`]+)`/.exec(rest))) {
      flush();
      out.push(`<code>${escapeHtml(m[1])}</code>`);
    } else if ((m = /^!\[([^\]]*)\]\(([^)\s]+)(?:\s+"[^"]*")?\)/.exec(rest))) {
      flush();
      const src = opts.img ? opts.img(m[2]) : m[2];
      out.push(`<img src="${escapeHtml(src)}" alt="${escapeHtml(m[1])}" loading="lazy">`);
    } else if ((m = /^\[((?:[^\[\]]|\[[^\]]*\])+)\]\(([^)\s]+)\)/.exec(rest))) {
      flush();
      const l = fix(m[2]);
      out.push(`<a href="${escapeHtml(l.href)}"${l.attrs ?? ''}>${inline(m[1], opts)}</a>`);
    } else if ((m = /^<(https?:\/\/[^>\s]+)>/.exec(rest))) {
      flush();
      const l = fix(m[1]);
      out.push(`<a href="${escapeHtml(l.href)}"${l.attrs ?? ''}>${escapeHtml(m[1])}</a>`);
    } else if ((m = /^\*\*([^*]+(?:\*(?!\*)[^*]*)*)\*\*/.exec(rest)) || (m = /^__([^_]+)__/.exec(rest))) {
      flush();
      out.push(`<strong>${inline(m[1], opts)}</strong>`);
    } else if ((m = /^\*([^*\s][^*]*?)\*/.exec(rest)) || (/^_/.test(rest) && !/\w$/.test(buf) && (m = /^_([^_\s][^_]*?)_(?!\w)/.exec(rest)))) {
      flush();
      out.push(`<em>${inline(m[1], opts)}</em>`);
    } else if ((m = /^<\/?[a-zA-Z][^>]*>/.exec(rest))) {
      flush();
      out.push(m[0]);
    } else if ((m = /^&(?:[a-z]+|#\d+);/.exec(rest))) {
      flush();
      out.push(m[0]);
    } else if ((m = /^\\([\\`*_{}\[\]()#+\-.!|>])/.exec(rest))) {
      buf += m[1];
      i += m[0].length;
      continue;
    } else {
      buf += text[i];
      i++;
      continue;
    }
    i += m[0].length;
  }
  flush();
  return out.join('');
}

/**
 * Block Markdown → HTML: headings (with ids), paragraphs, lists (nested by indent), quotes, fenced code, rules,
 * pipe tables, and raw HTML blocks such as <details>/<summary> (Markdown inside them is still converted).
 * opts as for inline(); opts.headingIds (default true); opts.shift: add to heading levels.
 */
export function markdown(md, opts = {}) {
  const lines = md.replace(/\r\n?/g, '\n').split('\n');
  return blocks(lines, opts);
}

function blocks(lines, opts) {
  const out = [];
  let i = 0;
  const isBlank = (l) => !l.trim();
  const listRe = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/;
  while (i < lines.length) {
    const line = lines[i];
    if (isBlank(line)) {
      i++;
      continue;
    }
    let m;
    if ((m = /^(```+|~~~+)\s*(\S*)/.exec(line))) {
      const fence = m[1];
      const code = [];
      i++;
      while (i < lines.length && !lines[i].startsWith(fence)) code.push(lines[i++]);
      i++;
      out.push(`<pre><code${m[2] ? ` class="language-${escapeHtml(m[2])}"` : ''}>${escapeHtml(code.join('\n'))}</code></pre>`);
      continue;
    }
    if ((m = /^(#{1,6})\s+(.*?)\s*#*\s*$/.exec(line))) {
      const level = Math.min(6, m[1].length + (opts.shift ?? 0));
      let text = m[2];
      let id = null;
      const idm = /\s*\{#([\w-]+)\}$/.exec(text);
      if (idm) {
        id = idm[1];
        text = text.slice(0, idm.index);
      }
      if (opts.headingIds !== false) id ??= anchor(text);
      out.push(`<h${level}${id ? ` id="${escapeHtml(id)}"` : ''}>${inline(text, opts)}</h${level}>`);
      i++;
      continue;
    }
    if (/^(\*\s*){3,}$|^(-\s*){3,}$|^(_\s*){3,}$/.test(line.trim())) {
      out.push('<hr>');
      i++;
      continue;
    }
    if (/^\s*>/.test(line)) {
      const q = [];
      while (i < lines.length && /^\s*>/.test(lines[i])) q.push(lines[i++].replace(/^\s*>\s?/, ''));
      out.push(`<blockquote>${blocks(q, opts)}</blockquote>`);
      continue;
    }
    if (/^\s*<\/?(details|summary|div|p|table|section|aside|figure|br)\b/i.test(line)) {
      // a raw HTML line: kept as it is; a <summary> line's text is converted inline
      const t = line.trim();
      const s = /^<summary>(.*)<\/summary>$/i.exec(t);
      out.push(s ? `<summary>${inline(s[1], opts)}</summary>` : t);
      i++;
      continue;
    }
    if (/^\|.*\|\s*$/.test(line) && i + 1 < lines.length && /^\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/.test(lines[i + 1])) {
      const cells = (l) => l.trim().replace(/^\||\|$/g, '').split('|').map((c) => c.trim());
      const head = cells(line);
      i += 2;
      const rows = [];
      while (i < lines.length && /^\|.*\|\s*$/.test(lines[i])) rows.push(cells(lines[i++]));
      out.push(
        `<table><thead><tr>${head.map((c) => `<th>${inline(c, opts)}</th>`).join('')}</tr></thead><tbody>` +
          rows.map((r) => `<tr>${r.map((c) => `<td>${inline(c, opts)}</td>`).join('')}</tr>`).join('') +
          '</tbody></table>',
      );
      continue;
    }
    if ((m = listRe.exec(line))) {
      const base = m[1].length;
      const ordered = /\d/.test(m[2]);
      const start = ordered ? parseInt(m[2], 10) : 1;
      const items = [];
      let loose = false;
      while (i < lines.length) {
        const lm = listRe.exec(lines[i]);
        if (!lm || lm[1].length !== base || /\d/.test(lm[2]) !== ordered) break;
        const item = [lm[3]];
        const indent = base + lm[2].length + 1;
        i++;
        while (i < lines.length) {
          const l = lines[i];
          if (isBlank(l)) {
            // a blank line inside the item (more paragraphs, a nested list) if the next line is indented
            let j = i;
            while (j < lines.length && isBlank(lines[j])) j++;
            if (j < lines.length && lines[j].search(/\S/) >= Math.min(indent, base + 2)) {
              item.push('');
              i++;
              loose = loose || !listRe.test(lines[j]);
              continue;
            }
            break;
          }
          const ind = l.search(/\S/);
          if (ind <= base && /^\s*<\/?(details|summary|div|table|section|aside|figure)\b/i.test(l)) break;
          if (ind <= base && (listRe.test(l) || ind < base + 1)) {
            if (!listRe.test(l) && ind > 0) {
              item.push(l.trim());
              i++;
              continue;
            }
            if (!listRe.test(l)) {
              // a lazy continuation line of the item's paragraph
              if (item[item.length - 1] !== '') {
                item.push(l);
                i++;
                continue;
              }
            }
            break;
          }
          item.push(l.slice(Math.min(ind, indent)));
          i++;
        }
        items.push(item);
      }
      const tag = ordered ? 'ol' : 'ul';
      const html = items
        .map((it) => {
          const inner = blocks(it, opts);
          const tight = !loose && !it.includes('');
          return `<li>${tight ? inner.replace(/^<p>([\s\S]*?)<\/p>/, '$1') : inner}</li>`;
        })
        .join('');
      out.push(`<${tag}${ordered && start !== 1 ? ` start="${start}"` : ''}>${html}</${tag}>`);
      continue;
    }
    // a paragraph: up to a blank line or the start of another block
    const para = [];
    while (
      i < lines.length &&
      !isBlank(lines[i]) &&
      !(para.length && (/^(#{1,6})\s/.test(lines[i]) || /^\s*>/.test(lines[i]) || /^(```|~~~)/.test(lines[i]) || /^\s*<\/?(details|summary|div)\b/i.test(lines[i]) || (listRe.test(lines[i]) && lines[i].search(/\S/) < 4)))
    ) {
      para.push(lines[i++]);
    }
    const text = para.map((l) => l.trim()).join('\n');
    const lone = /^!\[[^\]]*\]\([^)]+\)$/.test(text);
    out.push(lone ? `<p class="shot">${inline(text, opts)}</p>` : `<p>${inline(text, opts).replace(/ {2,}\n|\\\n/g, '<br>\n')}</p>`);
  }
  return out.join('\n');
}

/** Plain text of some Markdown (for the search index). */
export function plainText(md) {
  return md
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/!\[[^\]]*\]\([^)]*\)/g, ' ')
    .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/<[^>]+>/g, ' ')
    .replace(/[*_`>#|]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

// ------------------------------------------------------------------------------------------------ links
/** Every Markdown link and image target in some text: [{kind: 'link'|'img', target}]. */
export function targets(md) {
  const out = [];
  const noCode = md.replace(/```[\s\S]*?```/g, '').replace(/`[^`]*`/g, '');
  for (const m of noCode.matchAll(/(!?)\[(?:[^\[\]]|\[[^\]]*\])*\]\(([^)\s]+)(?:\s+"[^"]*")?\)/g)) out.push({ kind: m[1] ? 'img' : 'link', target: m[2] });
  for (const m of noCode.matchAll(/<img[^>]+src="([^"]+)"/g)) out.push({ kind: 'img', target: m[1] });
  return out;
}

/** A relative link from a file (repo path, e.g. docs/howto/x.md) → {path (repo path), hash} or null (outside link). */
export function resolveLink(fromFile, target) {
  if (/^[a-z][a-z0-9+.-]*:/i.test(target) || target.startsWith('//')) return null;
  const [p, hash = ''] = target.split('#');
  const path = p ? posix.normalize(posix.join(posix.dirname(fromFile), p)) : fromFile;
  return { path, hash };
}

// ------------------------------------------------------------------------------------------------ checks
/** Problems with the How-to sources: front matter, sections, images, disclaimers, links. [] when all is well. */
export function check(docs, { root = docs.root } = {}) {
  const errs = [];
  const ids = new Set(docs.disclaimers.list.map((d) => d.id));
  const seenIds = new Set();
  for (const d of docs.disclaimers.list) {
    if (!d.id) errs.push(`docs/disclaimers.md: "## ${d.title}" has no {#id}`);
    else if (seenIds.has(d.id)) errs.push(`docs/disclaimers.md: the id ${d.id} is used twice`);
    seenIds.add(d.id);
    if (!d.short) errs.push(`docs/disclaimers.md: ${d.id} has no "Short:" line`);
    if (!d.md) errs.push(`docs/disclaimers.md: ${d.id} has no text`);
  }
  const sections = new Set(docs.sections);
  const titles = new Map();
  for (const h of docs.howtos) {
    const where = h.file;
    if (!/^[a-z0-9]+(-[a-z0-9]+)*$/.test(h.slug)) errs.push(`${where}: the file name should be lowercase-words-with-dashes`);
    if (!h.hasMeta) {
      errs.push(`${where}: no front matter`);
      continue;
    }
    const m = h.meta;
    for (const k of KEYS) if (!(k in m)) errs.push(`${where}: no ${k}:`);
    for (const k of Object.keys(m)) if (!KEYS.includes(k)) errs.push(`${where}: unknown key ${k}`);
    if (m.title && titles.has(m.title.toLowerCase())) errs.push(`${where}: the same title as ${titles.get(m.title.toLowerCase())}`);
    if (m.title) titles.set(m.title.toLowerCase(), where);
    if (m.section && !sections.has(m.section)) errs.push(`${where}: section "${m.section}" isn't in docs/howto/sections.txt`);
    if ('order' in m && !Number.isFinite(m.order)) errs.push(`${where}: order should be a number`);
    for (const id of m.disclaimers ?? []) if (!ids.has(id)) errs.push(`${where}: unknown disclaimer ${id}`);
    if (m.image && !existsSync(join(root, 'docs/images', m.image))) errs.push(`${where}: image ${m.image} isn't in docs/images/`);
    if (m.image && !h.body.includes(`images/${m.image}`)) errs.push(`${where}: image ${m.image} isn't shown in the body`);
    if ((m.synonyms ?? []).length < 3) errs.push(`${where}: give at least 3 synonyms`);
    if (/^#{1,3}\s/m.test(h.body.replace(/```[\s\S]*?```/g, ''))) errs.push(`${where}: no #, ## or ### headings in a how-to (#### at most)`);
    if (/<details>/.test(h.body) && (h.body.match(/<details>/g).length !== (h.body.match(/<\/details>/g) ?? []).length)) errs.push(`${where}: unbalanced <details>`);
  }
  const files = [
    ...docs.howtos.map((h) => ({ file: h.file, md: h.body })),
    { file: 'docs/howto/_intro.md', md: docs.intro },
    { file: 'docs/howto/_end.md', md: docs.end },
    { file: 'docs/disclaimers.md', md: docs.disclaimers.list.map((d) => d.md).join('\n') },
  ];
  for (const { file, md } of files) {
    for (const t of targets(md)) {
      const r = resolveLink(file, t.target);
      if (!r) continue;
      const abs = join(root, r.path);
      if (!existsSync(abs)) errs.push(`${file}: ${t.kind === 'img' ? 'image' : 'link'} ${t.target} doesn't exist`);
      else if (r.hash && r.path.endsWith('.md') && !anchorsOf(abs).has(r.hash)) errs.push(`${file}: link ${t.target}: no heading #${r.hash} there`);
    }
  }
  return errs;
}

const anchorCache = new Map();
/** The heading anchors (and {#id}s, and id="…") of a Markdown file. */
export function anchorsOf(abs) {
  if (anchorCache.has(abs)) return anchorCache.get(abs);
  const text = read(abs).replace(/```[\s\S]*?```/g, '');
  const set = new Set();
  const count = new Map();
  for (const m of text.matchAll(/^#{1,6}\s+(.*?)\s*#*\s*$/gm)) {
    const idm = /\{#([\w-]+)\}$/.exec(m[1]);
    if (idm) set.add(idm[1]);
    const a = anchor(m[1].replace(/\s*\{#[\w-]+\}$/, ''));
    const n = count.get(a) ?? 0;
    set.add(n ? `${a}-${n}` : a);
    count.set(a, n + 1);
  }
  for (const m of text.matchAll(/\bid="([^"]+)"/g)) set.add(m[1]);
  anchorCache.set(abs, set);
  return set;
}

// ------------------------------------------------------------------------------------------------ ordering
/** How-tos grouped by section, in sections.txt order, then by order and title. */
export function bySection(docs) {
  return docs.sections.map((name) => ({
    name,
    howtos: docs.howtos
      .filter((h) => h.meta.section === name)
      .sort((a, b) => (a.meta.order ?? 0) - (b.meta.order ?? 0) || a.meta.title.localeCompare(b.meta.title)),
  }));
}

/** All files under a folder (repo-relative, forward slashes). */
export function walk(root, dir) {
  const abs = join(root, dir);
  if (!existsSync(abs)) return [];
  return readdirSync(abs).flatMap((n) => {
    const p = join(abs, n);
    const rel = relative(root, p).split(sep).join('/');
    return statSync(p).isDirectory() ? walk(root, rel) : [rel];
  });
}

export { dirname, join, normalize };
