// S1 spike: the hub as a pass-through A2A relay. No dependencies.
// It authenticates, records what it relayed, and forwards the body untouched.
import http from 'node:http';
import { createHash } from 'node:crypto';

const PORT = Number(process.env.HUB_PORT || 9100);
const TOKEN = process.env.HUB_TOKEN || 'spike-token';
const LIAISONS = { bo: process.env.LIAISON_URL || 'http://127.0.0.1:9101' };
const sha = (b) => createHash('sha256').update(b).digest('hex').slice(0, 12);
const audit = (e) => console.log(JSON.stringify(e));

http.createServer(async (req, res) => {
  const m = req.url.match(/^\/a2a\/([a-z0-9-]+)(\/.*)?$/);
  const upstream = m && LIAISONS[m[1]];
  if (!upstream) return res.writeHead(404).end();
  const rest = m[2] || '/';

  // Card discovery is public; everything else needs the hub token.
  const isCard = req.method === 'GET' && rest === '/.well-known/agent-card.json';
  if (!isCard && req.headers['x-qca2a-token'] !== TOKEN) {
    audit({ member: m[1], decision: 'deny', reason: 'auth' });
    return res.writeHead(401, { 'content-type': 'application/json' })
      .end(JSON.stringify({ error: 'unauthorized' }));
  }

  const chunks = [];
  for await (const c of req) chunks.push(c);
  const body = Buffer.concat(chunks);
  let method = null;
  try { method = JSON.parse(body).method; } catch {}

  const headers = { ...req.headers };
  delete headers.host; delete headers['x-qca2a-token']; delete headers['content-length'];
  const up = await fetch(upstream + rest, {
    method: req.method, headers, body: body.length ? body : undefined,
  });

  const out = { 'content-type': up.headers.get('content-type') || 'application/json' };
  res.writeHead(up.status, out);
  const hash = createHash('sha256'); let bytes = 0;
  for await (const c of up.body) { hash.update(c); bytes += c.length; res.write(c); }
  res.end();
  audit({ member: m[1], decision: 'relay', method, path: rest, status: up.status,
    stream: out['content-type'].includes('event-stream'),
    req_sha: sha(body), res_sha: hash.digest('hex').slice(0, 12), res_bytes: bytes });
}).listen(PORT, '127.0.0.1', () => console.error(`hub relay on :${PORT}`));
