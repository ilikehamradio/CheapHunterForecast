// The docs website's How-to search (index.html): the same search code as the app, over howto-index.json. Runs only
// in the page; nothing is sent anywhere. Copied into the site by tools/docs/build.mjs.
import { makeIndex, search } from './howto-search.js';

const q = document.getElementById('q');
const results = document.getElementById('results');
const count = document.getElementById('count');
const all = document.getElementById('all');
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);

const entries = await (await fetch('howto-index.json')).json();
const index = makeIndex(entries);

function show() {
  const text = q.value.trim();
  if (!text) {
    results.innerHTML = '';
    count.textContent = '';
    all.hidden = false;
    return;
  }
  const hits = search(index, text);
  all.hidden = hits.length > 0;
  count.textContent = hits.length ? `${hits.length} how-to${hits.length === 1 ? '' : 's'} for “${text}”` : `Nothing found for “${text}”. Try other words, or look through the list below.`;
  results.innerHTML = hits
    .map((h) => `<li><a href="${esc(h.entry.url)}"><b>${esc(h.entry.title)}</b><span>${esc(h.entry.summary)}</span><small>${esc(h.entry.section)}</small></a></li>`)
    .join('');
}
const fromUrl = new URLSearchParams(location.search).get('q');
if (fromUrl) q.value = fromUrl;
q.addEventListener('input', () => {
  show();
  const u = new URL(location.href);
  if (q.value.trim()) u.searchParams.set('q', q.value.trim());
  else u.searchParams.delete('q');
  history.replaceState(null, '', u);
});
q.form.addEventListener('submit', (e) => {
  e.preventDefault();
  const first = results.querySelector('a');
  if (first) location.href = first.href;
});
show();
