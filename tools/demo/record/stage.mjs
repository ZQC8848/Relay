// Records one chapter of the demo video.
//
//   node tools/demo/record/stage.mjs <chapter> [--out file.mp4] [--no-record] [--approve cli]
//
// It opens one Chrome window with a fresh, empty profile (the "stage"), 1920x1080 inside:
// on the left the unedited output of tools/demo/record/chapter.sh, streamed as it is
// produced; on the right the demo console, live. It then records exactly that window's
// rectangle of the screen with ffmpeg, so nothing else on the desktop is in the picture.
// The left pane is a plain text renderer of a real process's stdout: nothing is typed into
// it by hand and nothing is replayed.
import { spawn, execFileSync } from 'node:child_process';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, '../../..');
const argv = process.argv.slice(2);
const flag = (name, fallback = null) => (argv.includes(name) ? argv[argv.indexOf(name) + 1] : fallback);
const chapter = argv[0];
if (!/^[0-5]$/.test(chapter || '')) {
  console.error('usage: node tools/demo/record/stage.mjs <0-5> [--out file.mp4] [--no-record] [--approve cli]');
  process.exit(1);
}
const record = !argv.includes('--no-record');
const out = path.resolve(flag('--out', path.join(root, `.demo/recording/chapter-${chapter}.mp4`)));
const PORT = 8791;
// ffmpeg's index of the main display. It moves when a camera comes or goes, so it is looked up each time.
function mainScreen() {
  let listing = '';
  try { execFileSync('ffmpeg', ['-hide_banner', '-f', 'avfoundation', '-list_devices', 'true', '-i', ''], { stdio: ['ignore', 'pipe', 'pipe'] }); } catch (e) { listing = String(e.stderr); }
  const m = /\[(\d+)\] Capture screen 0/.exec(listing);
  if (!m) throw new Error('ffmpeg lists no screen to capture');
  return m[1];
}
const SCREEN = process.env.STAGE_SCREEN || mainScreen();
const SCALE = Number(process.env.STAGE_SCALE || 2); // screen pixels per point
const TITLES = ['The problem and the system', 'A Liaison answers for someone who is asleep', 'One question, three Liaisons, one correction', 'The owner decides', 'Memory and the clock', 'Two attacks'];

const clients = new Set();
const backlog = [];
const send = (event) => {
  backlog.push(event);
  for (const res of clients) res.write(`data: ${JSON.stringify(event)}\n\n`);
};
let geometry = null;
const server = http.createServer((req, res) => {
  if (req.url === '/') return res.writeHead(200, { 'content-type': 'text/html; charset=utf-8' }).end(fs.readFileSync(path.join(here, 'stage.html')));
  if (req.url === '/events') {
    res.writeHead(200, { 'content-type': 'text/event-stream', 'cache-control': 'no-store' });
    for (const e of backlog) res.write(`data: ${JSON.stringify(e)}\n\n`);
    clients.add(res);
    return req.on('close', () => clients.delete(res));
  }
  if (req.url === '/geometry' && req.method === 'POST') {
    let raw = '';
    req.on('data', (c) => (raw += c));
    return req.on('end', () => {
      geometry = JSON.parse(raw);
      res.writeHead(204).end();
    });
  }
  res.writeHead(404).end();
});
await new Promise((r) => server.listen(PORT, '127.0.0.1', r));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const consoleServer = spawn('node', [path.join(root, 'tools/demo-console/server.mjs'), '--cloud'], { stdio: 'ignore' });
const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'relay-stage-'));
const chrome = spawn('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', [`--user-data-dir=${profile}`, `--app=http://127.0.0.1:${PORT}/`, '--window-size=1920,1108', '--window-position=320,110',
  '--no-first-run', '--no-default-browser-check', '--disable-features=Translate', '--hide-crash-restore-bubble'], { stdio: 'ignore' });
send({ type: 'title', text: `Chapter ${chapter} · ${TITLES[chapter]}` });

let ffmpeg = null;
const cleanup = async () => {
  if (ffmpeg) {
    ffmpeg.stdin.write('q');
    await new Promise((r) => ffmpeg.on('exit', r));
  }
  chrome.kill();
  consoleServer.kill();
  server.close();
  for (const res of clients) res.end();
  await sleep(500);
  fs.rmSync(profile, { recursive: true, force: true });
};
process.on('SIGINT', async () => { await cleanup(); process.exit(130); });

for (let i = 0; i < 100 && !(geometry && geometry.w === 1920 && geometry.h === 1080); i++) await sleep(200);
if (!geometry) { console.error('the stage window did not open'); await cleanup(); process.exit(1); }
console.log(`stage: ${geometry.w}x${geometry.h} at ${geometry.x},${geometry.y}`);
await sleep(2500); // the console's first poll

if (record) {
  fs.mkdirSync(path.dirname(out), { recursive: true });
  const crop = `crop=${geometry.w * SCALE}:${geometry.h * SCALE}:${geometry.x * SCALE}:${geometry.y * SCALE},scale=1920:1080:flags=lanczos`;
  ffmpeg = spawn('ffmpeg', ['-hide_banner', '-loglevel', 'error', '-y', '-f', 'avfoundation', '-capture_cursor', '0', '-framerate', '30', '-i', `${SCREEN}:none`,
    '-vf', crop, '-r', '30', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '17', '-pix_fmt', 'yuv420p', out], { stdio: ['pipe', 'inherit', 'inherit'] });
  let failed = false;
  ffmpeg.on('exit', () => { failed = true; });
  await sleep(2500);
  if (failed) { ffmpeg = null; console.error('the screen capture did not start; nothing was run'); await cleanup(); process.exit(1); }
  ffmpeg.removeAllListeners('exit');
}

const started = Date.now();
const env = { ...process.env, ...(flag('--approve') ? { APPROVE: flag('--approve') } : {}) };
const run = spawn('bash', [path.join(here, 'chapter.sh'), chapter], { env });
const log = fs.createWriteStream(out.replace(/\.mp4$/, '.log'));
for (const stream of [run.stdout, run.stderr]) {
  stream.on('data', (chunk) => {
    send({ type: 'out', b64: chunk.toString('base64') });
    log.write(JSON.stringify({ t: (Date.now() - started) / 1000, text: chunk.toString() }) + '\n');
  });
}
const code = await new Promise((r) => run.on('exit', r));
await sleep(4000);
await cleanup();
console.log(`chapter ${chapter}: exit ${code}, ${Math.round((Date.now() - started) / 1000)} s${record ? `, ${out}` : ''}`);
process.exit(code ?? 0);
