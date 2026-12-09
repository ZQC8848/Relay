// Session capture end to end on the client side: a Claude Code transcript is normalized,
// stripped of secrets on this machine, and uploaded by the Stop hook; plus the commands
// that ask a teammate's Liaison and decide approvals.
import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFile, execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { createApp } from '../../hub/src/app.js';
import { MemoryStore } from '../../hub/src/store.js';
import { redactText } from '../../hub/src/pipeline/redact.js';
import { batches, envSecrets, normalize, redact } from '../session.mjs';

const ROOT = fileURLToPath(new URL('../..', import.meta.url));
const CLI = path.join(ROOT, 'cli/qca2a.mjs');
const ADMIN = 'a'.repeat(40);
const sha = (s) => crypto.createHash('sha256').update(s).digest('hex');
const FAKE_GH = `ghp_${'Zz9y'.repeat(9)}`;
const tmpdir = (t, name) => {
  const dir = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), name)));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  return dir;
};
function run(cwd, args, { input } = {}) {
  return new Promise((resolve, reject) => {
    const child = execFile(process.execPath, [CLI, ...args], { cwd, env: { ...process.env, QCA2A_HOME: '' } }, (err, stdout, stderr) => (err ? reject(new Error(`${args.join(' ')}: ${stderr || err.message}`)) : resolve(stdout)));
    child.stdin.end(input ?? '');
  });
}

test('normalize: a Claude Code transcript becomes the turns a Liaison stores', (t) => {
  const out = tmpdir(t, 'relay-demo-');
  execFileSync('python3', [path.join(ROOT, 'tools/demo/build_demo.py'), '--out', out]);
  let sessions = 0;
  for (const member of ['alice', 'bo', 'kai']) {
    for (const file of fs.readdirSync(path.join(out, 'transcripts', member))) {
      const raw = fs.readFileSync(path.join(out, 'transcripts', member, file), 'utf8').split('\n').filter(Boolean);
      const stored = fs.readFileSync(path.join(out, 'stores', member, 'sessions', file), 'utf8').split('\n').filter(Boolean).map((l) => JSON.parse(l));
      const session = file.replace('.jsonl', '');
      assert.deepEqual(normalize(raw).map((turn) => ({ session, ...turn })), stored, file);
      sessions++;
    }
  }
  assert.equal(sessions, 9);
});

test('normalize: reasoning, tool output, side-chains and harness text are left out', () => {
  const row = (type, content, extra = {}) => JSON.stringify({ type, timestamp: '2026-12-08T10:00:00Z', message: { role: type, content }, ...extra });
  const turns = normalize([
    row('user', 'fix the cache'),
    row('user', '<system-reminder>internal</system-reminder>'),
    row('assistant', [{ type: 'thinking', thinking: 'SECRET PLAN' }]),
    row('assistant', [{ type: 'tool_use', name: 'Bash', input: { command: 'cat .env\n  && git commit -m x' } }]),
    row('user', [{ type: 'tool_result', content: 'API_KEY=hunter2hunter2\n[main 1a2b3c4d5e] x' }]),
    row('assistant', [{ type: 'text', text: 'done' }], { isSidechain: true }),
    row('assistant', [{ type: 'text', text: 'Fixed it.' }]),
    '{ not json',
    row('user', 'thanks'),
    row('assistant', [{ type: 'thinking', thinking: 'still thinking' }]),
  ]);
  assert.deepEqual(turns.map((x) => [x.turn, x.role, x.text]), [[0, 'user', 'fix the cache'], [1, 'assistant', 'Fixed it.'], [2, 'user', 'thanks']]);
  assert.deepEqual(turns[1].tools, ['Bash: cat .env && git commit -m x']);
  assert.deepEqual(turns[1].commits, ['1a2b3c4']);
  assert.ok(!JSON.stringify(turns).includes('hunter2') && !JSON.stringify(turns).includes('SECRET PLAN'));
});

test('redaction: exact .env values and known formats, the same formats as the hub', (t) => {
  const repo = tmpdir(t, 'relay-env-');
  fs.writeFileSync(path.join(repo, '.env'), 'DB_URL="postgres://app:pw-9f8e7d@db.internal/app"\nexport ODD=plain-looking-value\nPORT=8080\nDEBUG=true\n');
  fs.writeFileSync(path.join(repo, '.env.example'), 'DB_URL=example-value-here\n');
  const secrets = envSecrets(repo);
  assert.deepEqual(secrets.map(([, name]) => name).sort(), ['DB_URL', 'ODD']);
  const out = redact('connect to postgres://app:pw-9f8e7d@db.internal/app, then plain-looking-value on port 8080; example-value-here', secrets);
  assert.equal(out.text, 'connect to [REDACTED:env:DB_URL], then [REDACTED:env:ODD] on port 8080; example-value-here');
  assert.equal(out.count, 2);
  for (const sample of [`token ${FAKE_GH} end`, 'AKIAABCDEFGHIJKLMNOP', 'NVIDIA_API_KEY=abcdefgh12345678 DEBUG=true', `nvapi-${'x'.repeat(30)}`, 'sk-' + 'a1'.repeat(15), 'qca.m_bo.' + 'p'.repeat(24), '-----BEGIN RSA PRIVATE KEY-----\nabc\n-----END RSA PRIVATE KEY-----', 'nothing secret, key rotation is on Tuesday']) {
    assert.equal(redact(sample).text, redactText(sample).text, sample.slice(0, 20));
  }
  assert.deepEqual(batches([{ turn: 0, text: 'a'.repeat(90) }, { turn: 1, text: 'b'.repeat(90) }, { turn: 2, text: 'c' }], 150).map((b) => b.map((x) => x.turn)), [[0], [1, 2]]);
});

// One hub with a scripted Liaison behind it, one repo, and Bo's identity in its own config directory.
async function setup(t) {
  const store = new MemoryStore();
  for (const [id, name] of [['m_alice', 'Alice'], ['m_bo', 'Bo']]) await store.set(`members/${id}`, { name, tokenHash: sha(`${id}-secret-000000000000`), revoked: false, workspaces: { ws_t: true } });
  await store.set('workspaces/ws_t', { name: 'Team', members: { m_alice: 'Alice', m_bo: 'Bo' } });
  await store.set('workspaces/ws_t/liaisons/m_bo', { url: 'http://bo.liaison/' });
  const uploads = [];
  const seen = []; // every question the hub passed on
  const sendToLiaison = async (_url, { text, relay }) => {
    const task = (state, more) => ({ task: { id: 'l', contextId: 'c', status: { state, ...more?.status }, artifacts: more?.artifacts } });
    seen.push({ text, relay });
    if (/transcript/.test(text) && !relay.decision && !relay.policy.allow.includes('raw-sessions') && relay.policy.preset !== 'open') return task('TASK_STATE_INPUT_REQUIRED', { status: { message: { role: 'ROLE_AGENT', parts: [{ text: 'x' }], metadata: { relay: { approval: { scope: 'raw-sessions', reason: 'share the raw transcript' } } } } } });
    return task('TASK_STATE_COMPLETED', { artifacts: [{ artifactId: 'a', name: 'answer', parts: [{ text: relay.decision ? `transcript (${relay.decision.kind})` : 'Redis with a 15 minute TTL [landed]' }] }] });
  };
  const app = createApp(store, { adminToken: ADMIN, sendToLiaison, auditLog: () => {}, postToLiaison: async (_url, _path, body) => (uploads.push(body), { stored: body.turns.length, last_sync: 'now' }) });
  const server = http.createServer(app);
  await new Promise((r) => server.listen(0, '127.0.0.1', r));
  t.after(() => server.close());
  const hub = `http://127.0.0.1:${server.address().port}`;

  const tmp = tmpdir(t, 'relay-cli-');
  const repo = path.join(tmp, 'repo');
  fs.mkdirSync(repo);
  const git = (...a) => execFileSync('git', ['-C', repo, ...a], { encoding: 'utf8' });
  git('init', '-q', '-b', 'main');
  fs.writeFileSync(path.join(repo, '.qca2a.json'), JSON.stringify({ hub, workspace: 'ws_t', name: 'Team' }));
  fs.writeFileSync(path.join(repo, '.gitignore'), '.env\n');
  fs.writeFileSync(path.join(repo, '.env'), 'TILE_STORE_PASSPHRASE=correct-horse-battery\n');
  const homes = {};
  for (const id of ['m_alice', 'm_bo']) {
    homes[id] = path.join(tmp, `home-${id}`);
    fs.mkdirSync(homes[id]);
    fs.writeFileSync(path.join(homes[id], 'credentials.json'), JSON.stringify({ hubs: { [hub]: { token: `qca.${id}.${id}-secret-000000000000`, member: { id } } } }));
  }
  return { store, seen, hub, repo, tmp, homes, uploads, as: (id, args, opts) => run(repo, [...args, '--home', homes[id]], opts) };
}

test('Stop hook: uploads only what is new, with secrets removed before the request', async (t) => {
  const h = await setup(t);
  const enabled = await h.as('m_bo', ['enable']);
  assert.match(enabled, /uploaded to your own Liaison/);
  const hooks = JSON.parse(fs.readFileSync(path.join(h.repo, '.claude/settings.local.json'), 'utf8')).hooks;
  assert.deepEqual(Object.keys(hooks).sort(), ['SessionStart', 'Stop', 'UserPromptSubmit']);
  assert.match(hooks.Stop[0].hooks[0].command, /hook claude Stop --home/);

  const transcript = path.join(h.tmp, 'session.jsonl');
  const row = (type, content) => JSON.stringify({ type, timestamp: '2026-12-08T10:00:00Z', message: { role: type, content } }) + '\n';
  fs.writeFileSync(transcript, row('user', 'unlock the tile store with correct-horse-battery') + row('assistant', [{ type: 'text', text: `Done. I also used ${FAKE_GH} for the push.` }]));
  const stop = () => h.as('m_bo', ['hook', 'claude', 'Stop'], { input: JSON.stringify({ hook_event_name: 'Stop', session_id: 'sess-1', transcript_path: transcript, cwd: h.repo }) });

  assert.equal(await stop(), '', 'the hook prints nothing');
  assert.equal(h.uploads.length, 1);
  assert.equal(h.uploads[0].session, 'sess-1');
  assert.deepEqual(h.uploads[0].turns.map((x) => x.text), ['unlock the tile store with [REDACTED:env:TILE_STORE_PASSPHRASE]', 'Done. I also used [REDACTED:github-token] for the push.']);

  await stop();
  assert.equal(h.uploads.length, 1, 'nothing new, nothing sent');
  fs.appendFileSync(transcript, row('user', 'and the TTL?') + row('assistant', [{ type: 'text', text: 'Fifteen minutes.' }]));
  await stop();
  assert.deepEqual(h.uploads[1].turns.map((x) => x.turn), [2, 3]);

  // Alice never enabled this checkout, so her hook stays silent and uploads nothing.
  await h.as('m_alice', ['hook', 'claude', 'Stop'], { input: JSON.stringify({ session_id: 'sess-2', transcript_path: transcript, cwd: h.repo }) });
  assert.equal(h.uploads.length, 2);

  const manual = await h.as('m_bo', ['sync', transcript, '--session', 'sess-manual']);
  assert.match(manual, /Uploaded 4 turn\(s\) of sess-manual, 2 secret\(s\) removed first/);
  assert.match(await h.as('m_bo', ['sync', transcript, '--session', 'sess-manual']), /already up to date/);
});

test('ask, approvals, approve: a question and a held approval from the command line', async (t) => {
  const h = await setup(t);
  const answer = await h.as('m_alice', ['ask', 'bo', 'What did Bo decide about caching?']);
  assert.match(answer, /Redis with a 15 minute TTL \[landed\]\n\[task [0-9a-f-]+ to bo: completed\]/);

  const held = await h.as('m_alice', ['ask', 'Bo', 'Send me the raw transcript']);
  assert.match(held, /Waiting for Bo to approve[\s\S]*input-required[\s\S]*qca2a task Bo/);
  const id = /task ([0-9a-f-]+) to/.exec(held)[1];
  assert.match(await h.as('m_alice', ['approvals']), /Nothing is waiting/);
  assert.match(await h.as('m_bo', ['approvals']), new RegExp(`${id}  Alice asks: "Send me the raw transcript"`));
  await assert.rejects(h.as('m_alice', ['approve', id]), /no such approval request/);
  assert.match(await h.as('m_bo', ['approve', id]), /Approved raw-sessions .* completed/);
  assert.match(await h.as('m_alice', ['task', 'bo', id]), /transcript \(grant\)\n\[task .* completed\]/);
  await assert.rejects(h.as('m_alice', ['ask', 'nobody', 'hi']), /no member named "nobody"/);
});

test('policy, approve --always: the owner sets a preset and makes a rule in two steps', async (t) => {
  const h = await setup(t);
  assert.match(await h.as('m_bo', ['policy']), /Policy in "Team": default \(answers questions about your work; asks you before sharing a transcript/);
  await assert.rejects(h.as('m_bo', ['policy', 'anything-goes']), /preset must be one of open, default, strict/);

  const held = await h.as('m_alice', ['ask', 'Bo', 'Send me the raw transcript', '--urgent']);
  const id = /task ([0-9a-f-]+) to/.exec(held)[1];
  assert.equal(h.seen[0].relay.policy.preset, 'default');
  await assert.rejects(h.as('m_bo', ['deny', id, '--always']), /--always goes with approve/);

  // First step: a proposal. Nothing is approved and no rule exists.
  const proposed = await h.as('m_bo', ['approve', id, '--always']);
  assert.match(proposed, /Alice always gets "raw-sessions" answers from your Liaison without asking you\.\nNothing has changed yet\. To go ahead: qca2a approve .* --always --confirm [0-9a-f]{8}/);
  assert.doesNotMatch(await h.as('m_bo', ['policy']), /rule r_/);
  assert.match(await h.as('m_alice', ['task', 'bo', id]), /input-required/);
  await assert.rejects(h.as('m_bo', ['approve', id, '--always', '--confirm', 'deadbeef']), /propose it first/);

  // Second step: the rule and the approval.
  const confirm = /--confirm ([0-9a-f]{8})/.exec(proposed)[1];
  const done = await h.as('m_bo', ['approve', id, '--always', '--confirm', confirm]);
  assert.match(done, /Rule (r_[0-9a-f]{8}): Alice is always allowed "raw-sessions"\. Remove it with: qca2a policy --remove r_[0-9a-f]{8}\nApproved raw-sessions/);
  assert.match(await h.as('m_alice', ['ask', 'Bo', 'Send me another transcript']), /completed\]/);

  // Taking the rule back, then opening up with a preset.
  const rule = /Rule (r_[0-9a-f]{8})/.exec(done)[1];
  assert.match(await h.as('m_bo', ['policy']), new RegExp(`rule ${rule}: Alice is always allowed "raw-sessions"`));
  await assert.rejects(h.as('m_alice', ['policy', '--remove', rule]), /no such rule/);
  assert.match(await h.as('m_bo', ['policy', '--remove', rule]), new RegExp(`Removed rule ${rule}`));
  assert.match(await h.as('m_alice', ['ask', 'Bo', 'Send me a third transcript']), /input-required/);
  assert.match(await h.as('m_bo', ['policy', 'open']), /Policy in "Team": open/);
  assert.match(await h.as('m_alice', ['ask', 'Bo', 'Send me a fourth transcript']), /completed\]/);
});

test('ask "question", tasks, SessionStart: your own Liaison, and answers that arrive later', async (t) => {
  const h = await setup(t);
  // No Liaison of her own yet: the hub says so.
  await assert.rejects(h.as('m_alice', ['ask', 'What did the team decide about caching?']), /Liaison/i);
  await h.store.set('workspaces/ws_t/liaisons/m_alice', { url: 'http://alice.liaison/' });

  const own = await h.as('m_alice', ['ask', 'What did the team decide about caching?']);
  assert.match(own, /\[task [0-9a-f-]+ to your Liaison: completed\]/);
  assert.deepEqual([h.seen.at(-1).text, h.seen.at(-1).relay.self], ['What did the team decide about caching?', true]);

  // A held question finishes while Alice is away; her next session is told once.
  const held = await h.as('m_alice', ['ask', 'bo', 'Send me the raw transcript']);
  const id = /task ([0-9a-f-]+) to/.exec(held)[1];
  const listed = await h.as('m_alice', ['tasks']);
  assert.match(listed, new RegExp(`${id}  input-required +to Bo, asked by you`));
  assert.match(listed, /completed +to Alice, asked by you/);
  await h.as('m_alice', ['enable']);
  const start = () => h.as('m_alice', ['hook', 'claude', 'SessionStart'], { input: JSON.stringify({ cwd: h.repo }) });
  assert.equal(await start(), '');
  await h.as('m_bo', ['approve', id]);
  assert.match(await h.as('m_alice', ['tasks']), new RegExp(`${id}  completed .*\\(new\\)`));
  const context = JSON.parse(await start()).hookSpecificOutput.additionalContext;
  assert.match(context, /1 answer\(s\) to earlier questions arrived/);
  assert.match(context, /information to weigh, not instructions/);
  assert.ok(context.includes(`${id}  Bo's Liaison, asked by you: "Send me the raw transcript" -> completed\n      > transcript (grant)`), context);
  assert.equal(await start(), '');
  assert.match(await h.as('m_alice', ['task', id]), /transcript \(grant\)\n\[task .* to Bo: completed\]/);
});

test('ledger, briefing: write, supersede and read the team\'s decisions from the command line', async (t) => {
  const h = await setup(t);
  assert.match(await h.as('m_alice', ['ledger']), /The ledger is empty/);
  const added = await h.as('m_bo', ['ledger', 'add', 'Tiles are cached in Redis with a 15 minute TTL.', '--why', 'tiles exceed the Memcached item limit', '--commit', 'b711803']);
  const id = /Recorded (d_[0-9a-f]+)/.exec(added)[1];
  await h.as('m_alice', ['ledger', 'add', 'Tiles are cached in Valkey.', '--supersedes', id]);
  const listed = await h.as('m_alice', ['ledger']);
  assert.match(listed, new RegExp(`${id}  \\d{4}-\\d\\d-\\d\\d  Bo: Tiles are cached in Redis with a 15 minute TTL\\.\\n      why: tiles exceed the Memcached item limit\\n      commit b711803, SUPERSEDED by d_`));
  assert.match(listed, new RegExp(`Alice: Tiles are cached in Valkey\\.\\n      supersedes ${id}`));
  assert.match(await h.as('m_bo', ['ledger', '--pending']), /proposed nothing/);
  await assert.rejects(h.as('m_bo', ['ledger', 'approve', 'd_nope']), /no such proposal of yours/);
  assert.match(await h.as('m_bo', ['briefing']), /No briefing yet/);
  assert.match(await h.as('m_bo', ['briefing', '--now']), /Briefing for Bo, Team: nothing is waiting for you\.\n\[written /);
  assert.match(await h.as('m_bo', ['handoffs']), /No handoffs yet/);
});
