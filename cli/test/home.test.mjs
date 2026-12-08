// Three identities in one repository on one machine: each git worktree is pinned to its own
// config directory with `enable --home`, and its hook then speaks to the hub as that member.
import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFile, execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { createApp } from '../../hub/src/app.js';
import { MemoryStore } from '../../hub/src/store.js';

const CLI = fileURLToPath(new URL('../qca2a.mjs', import.meta.url));
const ADMIN = 'a'.repeat(40);
const NAMES = ['Alice', 'Bo', 'Kai'];

// The hub runs in this process, so child processes must not block the event loop.
function run(cwd, args, { input, env } = {}) {
  return new Promise((resolve, reject) => {
    const child = execFile(process.execPath, [CLI, ...args], { cwd, env: { ...process.env, QCA2A_HOME: '', ...env } }, (err, stdout, stderr) => (err ? reject(new Error(`${args.join(' ')}: ${stderr || err.message}`)) : resolve(stdout)));
    child.stdin.end(input ?? '');
  });
}
const git = (cwd, ...a) => execFileSync('git', ['-C', cwd, ...a], { encoding: 'utf8' }).trim();

test('enable --home pins each worktree to its own identity', async (t) => {
  const store = new MemoryStore();
  const server = http.createServer(createApp(store, { adminToken: ADMIN }));
  await new Promise((r) => server.listen(0, '127.0.0.1', r));
  t.after(() => server.close());
  const hub = `http://127.0.0.1:${server.address().port}`;
  const admin = async (p, body) => (await fetch(hub + p, { method: 'POST', headers: { 'content-type': 'application/json', 'x-qca2a-token': ADMIN }, body: JSON.stringify(body) })).json();

  const tmp = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'qca2a-home-')));
  t.after(() => fs.rmSync(tmp, { recursive: true, force: true }));
  const ws = await admin('/admin/workspaces', { name: 'Demo' });
  const { invite } = await admin('/admin/invites', { workspace: ws.id, uses: 3 });

  // One repository whose main checkout is nobody's; one worktree per member.
  const main = path.join(tmp, 'repo');
  fs.mkdirSync(main);
  git(main, 'init', '-q', '-b', 'main');
  git(main, 'config', 'user.name', 'Setup');
  git(main, 'config', 'user.email', 'setup@example.invalid');
  fs.writeFileSync(path.join(main, '.qca2a.json'), JSON.stringify({ hub, workspace: ws.id, name: 'Demo' }));
  git(main, 'add', '.');
  git(main, 'commit', '-q', '-m', 'bind to the demo workspace');

  const who = {};
  for (const name of NAMES) {
    const key = name.toLowerCase();
    const home = path.join(tmp, 'home', key);
    const tree = path.join(tmp, key);
    git(main, 'worktree', 'add', '-q', '-b', key, tree);
    await run(tree, ['join', `${hub}#${invite}`, '--name', name, '--home', home]);
    const out = await run(tree, ['enable', '--home', home]);
    assert.match(out, new RegExp(`identity ${home.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}`));
    who[name] = { home, tree };
  }

  // Each worktree has its own hook file carrying its own home; the main checkout has none.
  assert.equal(fs.existsSync(path.join(main, '.claude', 'settings.local.json')), false);
  for (const name of NAMES) {
    const settings = JSON.parse(fs.readFileSync(path.join(who[name].tree, '.claude', 'settings.local.json'), 'utf8'));
    const command = settings.hooks.SessionStart[0].hooks[0].command;
    assert.ok(command.includes(`--home "${who[name].home}"`), command);
    assert.equal(git(who[name].tree, 'status', '--porcelain'), '', 'hook file is not offered for commit');
  }

  // Alice posts from her worktree. A session starting in Bo's worktree is told about it;
  // one starting in Alice's is not, because the hub knows the post is hers.
  await run(who.Alice.tree, ['post', '--home', who.Alice.home, '--type', 'decision', '--title', 'Cache tiles in Redis']);
  const start = (name) => run(who[name].tree, ['hook', 'claude', 'SessionStart', '--home', who[name].home], { input: JSON.stringify({ cwd: who[name].tree }) });
  const bo = JSON.parse(await start('Bo'));
  assert.match(bo.hookSpecificOutput.additionalContext, /Cache tiles in Redis.*from Alice/s);
  assert.equal(await start('Alice'), '');

  // The hub recorded an inbox check for Bo and Alice under their own member ids, none for Kai.
  const members = (await store.get(`workspaces/${ws.id}`)).members;
  const id = (name) => Object.keys(members).find((k) => members[k] === name);
  assert.equal(new Set(NAMES.map(id)).size, 3);
  assert.ok(await store.get(`workspaces/${ws.id}/cursors/${id('Bo')}`));
  assert.ok(await store.get(`workspaces/${ws.id}/cursors/${id('Alice')}`));
  assert.equal(await store.get(`workspaces/${ws.id}/cursors/${id('Kai')}`), null);

  // Without --home the same worktree has no identity at all: the hook stays silent.
  assert.equal(await run(who.Kai.tree, ['hook', 'claude', 'SessionStart'], { input: JSON.stringify({ cwd: who.Kai.tree }), env: { QCA2A_HOME: path.join(tmp, 'home', 'nobody') } }), '');

  await run(who.Bo.tree, ['disable', '--home', who.Bo.home]);
  assert.equal(fs.existsSync(path.join(who.Bo.tree, '.claude', 'settings.local.json')), false);
  assert.equal(await start('Bo'), '', 'a disabled worktree no longer checks in');
});
