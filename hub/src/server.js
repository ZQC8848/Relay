// Entry point. Environment:
//   PORT          default 8080
//   ADMIN_TOKEN   required, at least 32 characters (Secret Manager on Cloud Run)
//   STORE         firestore (default) | memory (local experiments; data is lost on exit)
//   GCP_PROJECT   Firestore project id (required for STORE=firestore)
//   DEMO_CLOCK    1 lets the admin move the hub clock (POST /admin/clock); tests and demos only
//   SEED_FILE     JSON of workspaces and members to preload; accepted with STORE=memory only
import http from 'node:http';
import { createApp } from './app.js';
import { FirestoreStore, MemoryStore } from './store.js';
import { createClock } from './clock.js';
import { loadSeed } from './seed.js';

const store = process.env.STORE === 'memory' ? new MemoryStore() : new FirestoreStore({ project: process.env.GCP_PROJECT });
const clock = createClock({ controllable: process.env.DEMO_CLOCK === '1' });
if (process.env.SEED_FILE) await loadSeed(store, process.env.SEED_FILE, { memory: process.env.STORE === 'memory', clock });
const app = createApp(store, { adminToken: process.env.ADMIN_TOKEN, clock });
const port = Number(process.env.PORT || 8080);
http.createServer(app).listen(port, () => console.log(`hub listening on :${port} (store: ${process.env.STORE || 'firestore'}${clock.controllable ? ', demo clock' : ''})`));
