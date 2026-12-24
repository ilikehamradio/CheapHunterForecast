// How-to search: plain client-side matching over the bundled How-to entries, with typo tolerance. No dependencies,
// nothing sent anywhere. The same file is used by the CheapHunter app (src/lib/howtoSearch.js), the CheapHunter
// Forecast web app (src/chforecast/webapp/howto-search.js) and both docs websites (tools/docs/build.mjs copies it).
// Keep the copies identical.
//
//   const index = makeIndex(entries);           // entries: [{slug, title, summary, keywords[], synonyms[], section, text}]
//   const hits = search(index, 'camra direction'); // [{entry, score}], best first
//
// Matching, per word of the query: the same word, a word it starts (3+ letters), or one with a typo (1 letter off
// for 4+ letters, 2 for 8+). Words in the title count most, then synonyms, keywords, the summary, the section and
// the body. Common words ("how", "do", "my"…) are skipped. Most of the query's words must match. A how-to whose title
// has every word of the query, as written, ranks first ("move spot" finds "Move a spot on the map" before how-tos
// that only list "move spot" among their keywords).

const STOP = new Set(
  ('a an and are as at be by can cant could do does dont for from get how i im in into is it its me my of on or our ' +
    'so that the their them then there this to up use using want way what when where which who why will with you your').split(' '),
);

/** Lower case, accents and apostrophes dropped, split on anything that isn't a letter or a digit. */
export function words(text) {
  return String(text ?? '')
    .toLowerCase()
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/['’]/g, '')
    .split(/[^a-z0-9]+/)
    .filter(Boolean);
}

/** A rough stem, so "cameras", "camera's" and "camera" or "sharing" and "share" meet. */
export function stem(w) {
  if (w.length > 5 && w.endsWith('ing')) return w.slice(0, -3);
  if (w.length > 4 && w.endsWith('ies')) return w.slice(0, -3) + 'y';
  if (w.length > 4 && w.endsWith('ed')) return w.slice(0, -2);
  if (w.length > 3 && /(ch|sh|x|ss|z)es$/.test(w)) w = w.slice(0, -2);
  else if (w.length > 3 && w.endsWith('s') && !w.endsWith('ss')) w = w.slice(0, -1);
  if (w.length > 3 && w.endsWith('e')) w = w.slice(0, -1);
  return w;
}

/** Edit distance (with swapped neighbours as one edit), stopping early past max. */
export function distance(a, b, max = 2) {
  if (Math.abs(a.length - b.length) > max) return max + 1;
  let prev2 = null;
  let prev = Array.from({ length: b.length + 1 }, (_, j) => j);
  for (let i = 1; i <= a.length; i++) {
    const cur = [i];
    let best = i;
    for (let j = 1; j <= b.length; j++) {
      const cost = a[i - 1] === b[j - 1] ? 0 : 1;
      let v = Math.min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost);
      if (prev2 && i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) v = Math.min(v, prev2[j - 2] + 1);
      cur[j] = v;
      if (v < best) best = v;
    }
    if (best > max) return max + 1;
    prev2 = prev;
    prev = cur;
  }
  return prev[b.length];
}

const FIELDS = [
  ['title', 8],
  ['synonyms', 6],
  ['keywords', 5],
  ['summary', 3],
  ['section', 2],
  ['text', 1],
];

/** Build the index once: each field's words (stemmed), and the full lower-case phrases for phrase matches. */
export function makeIndex(entries) {
  return entries.map((entry) => {
    const fields = {};
    for (const [f] of FIELDS) {
      const v = entry[f];
      const raw = Array.isArray(v) ? v.join(' , ') : v;
      fields[f] = [...new Set(words(raw).filter((w) => !STOP.has(w)).map(stem))];
    }
    const phrases = [entry.title, ...(entry.synonyms ?? []), ...(entry.keywords ?? [])].map((p) => words(p).join(' '));
    return { entry, fields, phrases };
  });
}

/** How well one query word matches one field's words: 1 same, 0.8 a start, 0.6 one typo, 0.4 two. */
function wordScore(q, list) {
  let best = 0;
  for (const w of list) {
    if (w === q) return 1;
    if (q.length >= 3 && w.startsWith(q)) best = Math.max(best, 0.8);
    else if (w.length >= 4 && q.startsWith(w)) best = Math.max(best, 0.7);
    else if (q.length >= 4 && best < 0.6) {
      const max = q.length >= 8 ? 2 : 1;
      const d = distance(q, w, max);
      if (d === 1) best = 0.6;
      else if (d === 2 && max === 2) best = Math.max(best, 0.4);
    }
  }
  return best;
}

/** The entries that match the query, best first. */
export function search(index, query, limit = 25) {
  const all = words(query);
  let qs = all.filter((w) => !STOP.has(w)).map(stem);
  if (!qs.length) qs = all.map(stem); // only common words: use them anyway
  qs = [...new Set(qs)];
  if (!qs.length) return [];
  const phrase = all.join(' ');
  const need = qs.length <= 2 ? qs.length : Math.ceil(qs.length * 0.6);
  const hits = [];
  for (const doc of index) {
    let score = 0;
    let matched = 0;
    for (const q of qs) {
      let best = 0;
      for (const [f, weight] of FIELDS) {
        const s = wordScore(q, doc.fields[f]) * weight;
        if (s > best) best = s;
      }
      if (best > 0) matched++;
      score += best;
    }
    if (matched < need) continue;
    if (phrase.length >= 4 && doc.phrases.some((p) => p.includes(phrase))) score += 10;
    // every query word is a word of the title: above any phrase or keyword match
    if (qs.every((q) => doc.fields.title.includes(q))) score += 20;
    hits.push({ entry: doc.entry, score: score * (matched / qs.length) });
  }
  hits.sort((a, b) => b.score - a.score || a.entry.title.localeCompare(b.entry.title));
  // weak matches far below the best one (a word only in the body, a loose typo) are noise next to it
  const floor = hits.length ? hits[0].score * 0.3 : 0;
  return hits.filter((h) => h.score >= floor).slice(0, limit);
}
