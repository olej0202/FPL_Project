import { build } from 'esbuild';
import { mkdir, readFile, readdir, writeFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';

const output = new URL('../../../../diagnostics/frontend-rebuild/', import.meta.url);
await mkdir(output, { recursive: true });
await build({
  entryPoints: ['scripts/browser/fixture.jsx'], jsx: 'automatic', bundle: true,
  outdir: fileURLToPath(output), format: 'esm', splitting: true,
  platform: 'browser', loader: { '.png': 'dataurl' }, define: { 'import.meta.env': '{}' },
});
const css = (await readdir('dist/assets')).find(name => name.startsWith('index-') && name.endsWith('.css'));
await writeFile(new URL('style.css', output), await readFile(`dist/assets/${css}`));
// Use the real head so the saved theme is applied before React starts.
const html = (await readFile('index.html', 'utf8'))
  .replace('</head>', '<link rel="stylesheet" href="style.css"><link rel="stylesheet" href="fixture.css"></head>')
  .replace('/src/main.jsx', 'fixture.js');
await writeFile(new URL('index.html', output), html);
console.log('Offline application fixture built. All providers and pages use their real implementations.');
