// The hub as an A2A client of a Liaison. One call is one Liaison run: the hub sends the
// question (and, after an approval, the owner's decision) and gets back a finished task.
//
// On Cloud Run the Liaison accepts only the hub's service account, so the call carries a
// Google-signed ID token for the Liaison's URL (LIAISON_AUTH=google-id-token).
import { newId, PROTOCOL_VERSION } from './protocol.js';

const idTokens = new Map(); // audience -> { token, expires }

async function googleIdToken(audience) {
  const hit = idTokens.get(audience);
  if (hit && Date.now() < hit.expires) return hit.token;
  const r = await fetch(`http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/identity?audience=${encodeURIComponent(audience)}`, { headers: { 'Metadata-Flavor': 'Google' }, signal: AbortSignal.timeout(3000) });
  if (!r.ok) throw new Error(`metadata server ${r.status}`);
  const token = await r.text();
  idTokens.set(audience, { token, expires: Date.now() + 45 * 60_000 });
  return token;
}

// Plain JSON POST to a path on a Liaison (session upload). Same authentication as A2A calls.
export function createLiaisonPoster({ auth = process.env.LIAISON_AUTH || 'none', timeoutMs = 20_000, fetchImpl = fetch } = {}) {
  return async function post(url, path, body) {
    const headers = { 'content-type': 'application/json' };
    if (auth === 'google-id-token') headers.authorization = `Bearer ${await googleIdToken(new URL(url).origin)}`;
    const r = await fetchImpl(new URL(path, url), { method: 'POST', headers, body: JSON.stringify(body), signal: AbortSignal.timeout(timeoutMs) });
    const out = await r.json().catch(() => ({}));
    if (!r.ok) throw Object.assign(new Error(out.error || `Liaison answered HTTP ${r.status}`), { status: r.status });
    return out;
  };
}

export function createLiaisonClient({ auth = process.env.LIAISON_AUTH || 'none', timeoutMs = Number(process.env.LIAISON_TIMEOUT_MS || 120_000), fetchImpl = fetch } = {}) {
  // Returns the Liaison's task (or bare message) as protocol JSON; throws if it could not be reached.
  return async function send(url, { text, relay }) {
    const headers = { 'content-type': 'application/json', 'a2a-version': PROTOCOL_VERSION };
    if (auth === 'google-id-token') headers.authorization = `Bearer ${await googleIdToken(new URL(url).origin)}`;
    const body = { jsonrpc: '2.0', id: newId(), method: 'SendMessage', params: { message: { messageId: newId(), role: 'ROLE_USER', parts: [{ text }], metadata: { relay } }, configuration: {} } };
    const r = await fetchImpl(url, { method: 'POST', headers, body: JSON.stringify(body), signal: AbortSignal.timeout(timeoutMs) });
    if (!r.ok) throw new Error(`Liaison answered HTTP ${r.status}`);
    const out = await r.json();
    if (out.error) throw new Error(`Liaison error ${out.error.code}: ${String(out.error.message).slice(0, 200)}`);
    if (!out.result?.task && !out.result?.message) throw new Error('Liaison returned neither a task nor a message');
    return out.result;
  };
}
