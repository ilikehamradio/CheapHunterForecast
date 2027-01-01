// Check repository-local Markdown links, heading anchors and image references.
// External links are reviewed separately: live services can be offline or rate-limited.
import { execFileSync } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { anchorsOf, resolveLink, targets } from './lib.mjs';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const files = execFileSync('git', ['ls-files', '-z', '--cached', '--others', '--exclude-standard', '*.md'], { cwd: root, encoding: 'utf8' }).split('\0').filter(Boolean);
const errors = [];
for (const file of new Set(files)) {
  if (!existsSync(resolve(root, file))) continue; // staged deletion
  const md = readFileSync(resolve(root, file), 'utf8');
  for (const { target } of targets(md)) {
    const r = resolveLink(file, target);
    if (!r) continue;
    const path = resolve(root, r.path);
    if (!existsSync(path)) errors.push(`${file}: missing ${target}`);
    else if (r.hash && r.path.endsWith('.md') && !anchorsOf(path).has(r.hash))
      errors.push(`${file}: missing heading ${target}`);
  }
}
if (errors.length) {
  console.error(errors.join('\n'));
  process.exitCode = 1;
} else console.log(`Repository-local links checked in ${new Set(files).size} Markdown files.`);
