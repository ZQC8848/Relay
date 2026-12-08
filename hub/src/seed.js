// Preloads workspaces and members so a local stack starts with known identities.
// Refused unless the store is in-memory: seeded tokens are fixed strings in a file and
// must never reach a real database.
//
// File shape:
//   { "workspaces": [{ "id": "ws_demo", "name": "Demo" }],
//     "members": [{ "id": "m_alice", "name": "Alice", "token": "qca.m_alice.<secret>",
//                   "tz": "America/Los_Angeles", "hours": "09:00-18:00", "workspaces": ["ws_demo"] }] }
import crypto from 'node:crypto';
import fs from 'node:fs';

export async function loadSeed(store, file, { memory, clock }) {
  if (!memory) throw new Error('SEED_FILE is only accepted with STORE=memory');
  const seed = JSON.parse(fs.readFileSync(file, 'utf8'));
  const createdAt = clock.iso();
  for (const w of seed.workspaces ?? []) await store.set(`workspaces/${w.id}`, { name: w.name, createdAt, members: {} });
  for (const m of seed.members ?? []) {
    const secret = /^qca\.(m_[a-z0-9]+)\.([\w-]{20,})$/.exec(m.token);
    if (!secret || secret[1] !== m.id) throw new Error(`seed member ${m.id}: token must be qca.${m.id}.<20+ chars>`);
    const tokenHash = crypto.createHash('sha256').update(secret[2]).digest('hex');
    const workspaces = Object.fromEntries((m.workspaces ?? []).map((id) => [id, true]));
    await store.set(`members/${m.id}`, { name: m.name, tz: m.tz ?? 'UTC', hours: m.hours ?? '09:00-18:00', tokenHash, createdAt, revoked: false, workspaces });
    for (const id of Object.keys(workspaces)) await store.patch(`workspaces/${id}`, { [`members.${m.id}`]: m.name });
  }
  console.log(`seeded ${seed.workspaces?.length ?? 0} workspace(s), ${seed.members?.length ?? 0} member(s) from ${file}`);
}
