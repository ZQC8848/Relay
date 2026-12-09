// The demo console: a read-only page over the hub's audit stream.
//
//   node tools/demo-console/server.mjs              the local stack (tools/demo/up-local.sh)
//   node tools/demo-console/server.mjs --cloud      the deployed demo (after tools/demo/cloud.py reset)
//   then open http://127.0.0.1:8790
//
// It shows the hub's clock, who is at work, each question's path from member to member, and
// every guardrail verdict, as they happen. It only ever sends GET requests to the hub.
// The page itself holds no credential: this process keeps the admin token and answers the
// page on 127.0.0.1 only. That is why the console runs on the presenter's machine and is
// not deployed: a hosted copy would need its own sign-in in front of the admin token.
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const cloud = process.argv.includes('--cloud');
const home = process.env.QCA2A_HOME || path.join(os.homedir(), '.config/qca2a');
let hub = process.env.HUB || 'http://127.0.0.1:8780';
let workspace = process.env.WORKSPACE || 'ws_demo';
let admin = process.env.ADMIN_TOKEN || 'relay-local-admin-token-not-a-secret-0000';
if (cloud) {
  const state = JSON.parse(fs.readFileSync(path.join(home, 'demo-cloud.json'), 'utf8'));
  hub = state.hub;
  workspace = state.workspace;
  admin = /QCA2A_ADMIN_TOKEN=(\S+)/.exec(fs.readFileSync(path.join(home, 'admin.env'), 'utf8'))[1];
}

const get = async (p) => {
  const r = await fetch(hub + p, { headers: { 'x-qca2a-token': admin }, signal: AbortSignal.timeout(20_000) });
  if (!r.ok) throw new Error(`hub ${r.status} on ${p.split('?')[0]}`);
  return r.json();
};

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, 'http://x');
  try {
    if (req.method !== 'GET') {
      res.writeHead(405).end();
    } else if (url.pathname === '/') {
      res.writeHead(200, { 'content-type': 'text/html; charset=utf-8', 'cache-control': 'no-store' }).end(fs.readFileSync(path.join(here, 'index.html')));
    } else if (url.pathname === '/api/state') {
      const after = /^[a-z0-9]{0,40}$/.test(url.searchParams.get('after') || '') ? url.searchParams.get('after') || '' : '';
      const [overview, audit] = await Promise.all([get(`/admin/overview?workspace=${workspace}`), get(`/admin/audit?workspace=${workspace}&after=${after}&limit=1000`)]);
      res.writeHead(200, { 'content-type': 'application/json', 'cache-control': 'no-store' }).end(JSON.stringify({ hub, ...overview, events: audit.events }));
    } else {
      res.writeHead(404).end();
    }
  } catch (e) {
    res.writeHead(502, { 'content-type': 'application/json' }).end(JSON.stringify({ error: String(e.message) }));
  }
});
const port = Number(process.env.PORT || 8790);
server.listen(port, '127.0.0.1', () => console.log(`demo console on http://127.0.0.1:${port}  (hub: ${hub}, workspace: ${workspace})`));
