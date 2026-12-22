// Fails the build when the built page relies on inline script. The desktop app's content security
// policy (src-tauri/tauri.conf.json, script-src 'self') blocks inline <script> bodies and on…= handlers,
// so anything they do never happens there. On 22 Dec the stylesheet waited on one and the app showed bare HTML.
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const file = fileURLToPath(new URL('../dist/app/browser/index.html', import.meta.url));
const html = readFileSync(file, 'utf8');

const inlineScripts = [...html.matchAll(/<script\b(?![^>]*\bsrc=)[^>]*>([\s\S]*?)<\/script>/gi)]
  .filter((m) => m[1].trim())
  .map((m) => m[0].slice(0, 120));
const handlers = [...html.matchAll(/<[a-z][^>]*\s(on[a-z]+)\s*=/gi)].map((m) => m[1]);

const problems = [
  ...inlineScripts.map((s) => `an inline script: ${s}`),
  ...handlers.map((h) => `an inline ${h}= handler`),
];
if (problems.length) {
  console.error(
    `The built page (${file}) has what the app's security policy blocks, so it would not run there:\n` +
      problems.map((p) => `  - ${p}`).join('\n'),
  );
  process.exit(1);
}
console.log('Built page: no inline script, nothing the app blocks.');
