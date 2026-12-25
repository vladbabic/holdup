// Captures index.html frame by frame with headless Chrome, with no dependencies.
// Usage: node render.mjs <frames dir> [fps] [only these times, comma separated]
import { spawn } from 'node:child_process';
import { mkdirSync, writeFileSync, mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const out = process.argv[2];
const fps = Number(process.argv[3] || 30);
const only = process.argv[4] ? process.argv[4].split(',').map(Number) : null;
const DURATION = 30, PORT = 9377;
mkdirSync(out, { recursive: true });

const chrome = spawn('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', [
  '--headless=new', `--remote-debugging-port=${PORT}`, `--user-data-dir=${mkdtempSync(join(tmpdir(), 'holdup-video-'))}`,
  '--window-size=1920,1080', '--hide-scrollbars', '--force-device-scale-factor=1', '--allow-file-access-from-files',
  '--no-first-run', `file://${here}/index.html?still`,
], { stdio: 'ignore' });

try {
  let target;
  for (let i = 0; i < 50 && !target; i++) {
    await new Promise(r => setTimeout(r, 200));
    try { target = (await (await fetch(`http://127.0.0.1:${PORT}/json`)).json()).find(p => p.type === 'page'); } catch {}
  }
  if (!target) throw new Error('Chrome did not start');
  const ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((r, j) => { ws.onopen = r; ws.onerror = j; });
  let id = 0; const waiting = new Map();
  ws.onmessage = m => { const d = JSON.parse(m.data); if (waiting.has(d.id)) { waiting.get(d.id)(d); waiting.delete(d.id); } };
  const send = (method, params = {}) => new Promise((r, j) => {
    waiting.set(++id, d => d.error ? j(new Error(d.error.message)) : r(d.result));
    ws.send(JSON.stringify({ id, method, params }));
  });
  const run = async expression => {
    const r = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
    return r.result.value;
  };
  await send('Emulation.setDeviceMetricsOverride', { width: 1920, height: 1080, deviceScaleFactor: 1, mobile: false });
  for (let i = 0; i < 50 && !(await run('typeof window.ready')).includes('object'); i++) await new Promise(r => setTimeout(r, 100));
  if (!(await run('window.ready'))) throw new Error('The screenshot docs/waiting.png did not load');

  const times = only || Array.from({ length: DURATION * fps }, (_, i) => i / fps);
  for (let i = 0; i < times.length; i++) {
    await run(`renderFrame(${times[i]})`);
    const { data } = await send('Page.captureScreenshot', { format: 'png' });
    const name = only ? `t${times[i].toFixed(2)}.png` : `f${String(i).padStart(5, '0')}.png`;
    writeFileSync(join(out, name), Buffer.from(data, 'base64'));
    if (i % 90 === 0) console.log(`${i} of ${times.length}`);
  }
  console.log('done', times.length);
} finally {
  chrome.kill();
}
