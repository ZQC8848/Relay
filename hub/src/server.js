// Entry point. Environment:
//   PORT          default 8080
//   ADMIN_TOKEN   required, at least 32 characters (Secret Manager on Cloud Run)
//   STORE         firestore (default) | memory (local experiments; data is lost on exit)
//   GCP_PROJECT   Firestore project id (required for STORE=firestore)
//   DEMO_CLOCK    1 lets the admin move the hub clock (POST /admin/clock); tests and demos only
//   SEED_FILE     JSON of workspaces and members to preload; accepted with STORE=memory only
//   PUBLIC_URL    the hub's own address as callers see it, used in Agent Cards (default: the request's Host)
//   PIPELINE_OFF  comma-separated policy stages to skip, for ablation runs: acl, limits, ratelimit, screen, redact
//   LIAISON_AUTH  google-id-token when Liaisons run on Cloud Run and accept only the hub's service account
//   APPROVAL_TTL_HOURS  how long a task waits for its owner's approval before it is rejected (default 72)
//   DISCORD_BOT_TOKEN   the bot that posts approval requests (Secret Manager). Without it nothing is sent
//   DISCORD_PUBLIC_KEY  the Discord application's public key (hex). Without it POST /discord/interactions does not exist
import http from 'node:http';
import { createApp } from './app.js';
import { FirestoreStore, MemoryStore } from './store.js';
import { createClock } from './clock.js';
import { loadSeed } from './seed.js';
import { parseOff } from './pipeline/index.js';

const store = process.env.STORE === 'memory' ? new MemoryStore() : new FirestoreStore({ project: process.env.GCP_PROJECT });
const clock = createClock({ controllable: process.env.DEMO_CLOCK === '1' });
// A demo clock survives a restart: the offset is kept in the store (see POST /admin/clock).
if (clock.controllable) clock.restore((await store.get('meta/clock'))?.offsetMs);
if (process.env.SEED_FILE) await loadSeed(store, process.env.SEED_FILE, { memory: process.env.STORE === 'memory', clock });
const pipelineOff = parseOff(process.env.PIPELINE_OFF);
const app = createApp(store, {
  adminToken: process.env.ADMIN_TOKEN,
  clock,
  pipelineOff,
  publicUrl: process.env.PUBLIC_URL?.replace(/\/$/, ''),
  approvalTtlHours: Number(process.env.APPROVAL_TTL_HOURS) || undefined,
  discord: { botToken: process.env.DISCORD_BOT_TOKEN, publicKey: process.env.DISCORD_PUBLIC_KEY },
});
const port = Number(process.env.PORT || 8080);
http.createServer(app).listen(port, () => console.log(`hub listening on :${port} (store: ${process.env.STORE || 'firestore'}${clock.controllable ? ', demo clock' : ''}${pipelineOff.length ? `, pipeline off: ${pipelineOff.join(',')}` : ''})`));
