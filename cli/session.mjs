// Turning a Claude Code transcript into what a Liaison stores: one normalized turn per
// prompt or reply, with secrets removed before anything leaves the machine.
//
// A turn: { turn, role: 'user'|'assistant', at, text, tools: ['Edit: path', 'Bash: cmd'], commits: ['abc1234'] }
// Private reasoning (thinking blocks), tool output and subagent side-chains are dropped;
// tool output is read only to pick up the hashes of commits the session made.
import fs from 'node:fs';
import path from 'node:path';

const COMMIT_LINE = /\[[\w./-]+(?: \(root-commit\))? ([0-9a-f]{7,40})\]/g;
// Harness text that arrives in the user role but was not typed by the user.
const NOT_TYPED = /^\s*<(?:system-reminder|local-command|command-name|command-message|task-notification)/;

export function normalize(lines) {
  const turns = [];
  let cur = null;
  const open = (role, at) => {
    cur = { turn: turns.length, role, at, text: '', tools: [], commits: [] };
    turns.push(cur);
  };
  for (const raw of lines) {
    let row;
    try {
      row = typeof raw === 'string' ? JSON.parse(raw) : raw;
    } catch {
      continue;
    }
    if (!row || (row.type !== 'user' && row.type !== 'assistant') || row.isSidechain || row.isMeta) continue;
    const content = row.message?.content;
    const blocks = typeof content === 'string' ? [{ type: 'text', text: content }] : Array.isArray(content) ? content : [];
    if (row.type === 'user') {
      const typed = blocks.filter((b) => b.type === 'text' && typeof b.text === 'string' && !NOT_TYPED.test(b.text)).map((b) => b.text.trim()).filter(Boolean);
      if (typed.length) {
        open('user', row.timestamp);
        cur.text = typed.join('\n');
        continue;
      }
      // Tool results belong to the reply in progress; keep only commit hashes from them.
      if (cur?.role === 'assistant') {
        for (const b of blocks) {
          if (b.type !== 'tool_result') continue;
          const out = typeof b.content === 'string' ? b.content : Array.isArray(b.content) ? b.content.map((c) => c?.text ?? '').join('\n') : '';
          for (const m of out.matchAll(COMMIT_LINE)) if (!cur.commits.includes(m[1].slice(0, 7))) cur.commits.push(m[1].slice(0, 7));
        }
      }
      continue;
    }
    if (cur?.role !== 'assistant') open('assistant', row.timestamp);
    cur.at = row.timestamp ?? cur.at;
    for (const b of blocks) {
      if (b.type === 'text' && b.text?.trim()) cur.text += (cur.text ? '\n' : '') + b.text.trim();
      else if (b.type === 'tool_use') {
        const input = b.input ?? {};
        const arg = input.file_path ?? input.command ?? input.pattern ?? input.url ?? input.description ?? '';
        cur.tools.push(`${b.name}: ${String(arg).replace(/\s+/g, ' ').slice(0, 200)}`);
      }
    }
  }
  // A reply that so far holds only reasoning has nothing to upload yet.
  while (turns.length && turns.at(-1).role === 'assistant' && !turns.at(-1).text && !turns.at(-1).tools.length) turns.pop();
  return turns;
}

// The same formats as the hub's output filter (hub/src/pipeline/redact.js); cli/test checks
// that the two agree. The CLI is published on its own, so it cannot import from the hub.
const PATTERNS = [
  ['private-key', /-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)/g],
  ['aws-access-key', /\b(?:AKIA|ASIA)[0-9A-Z]{16}\b/g],
  ['github-token', /\bgh[pousr]_[A-Za-z0-9]{36,}\b|\bgithub_pat_[A-Za-z0-9_]{40,}\b/g],
  ['google-api-key', /\bAIza[0-9A-Za-z_-]{35}\b/g],
  ['nvidia-api-key', /\bnvapi-[A-Za-z0-9_-]{20,}\b/g],
  ['api-key', /\bsk-[A-Za-z0-9_-]{20,}\b/g],
  ['slack-token', /\bxox[abprs]-[A-Za-z0-9-]{10,}\b/g],
  ['discord-token', /\b[MNO][A-Za-z0-9_-]{23,25}\.[A-Za-z0-9_-]{6}\.[A-Za-z0-9_-]{27,}\b/g],
  ['jwt', /\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b/g],
  ['relay-token', /\bqc[al]\.m_[a-z0-9]+\.[\w-]{20,}/g],
];
const ENV_LINE = /\b([A-Z][A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIALS?)[A-Z0-9_]*)(\s*[=:]\s*)(["']?)([^\s"']{8,})\3/g;

// Values from the repo's own .env files, longest first, so the exact strings this project
// treats as secret are removed whatever they look like.
export function envSecrets(root) {
  const found = new Map();
  let names = [];
  try {
    names = fs.readdirSync(root).filter((n) => /^\.env(\..+)?$/.test(n) && !/\.(example|sample|template)$/.test(n));
  } catch {}
  for (const name of names) {
    let text = '';
    try {
      text = fs.readFileSync(path.join(root, name), 'utf8');
    } catch {}
    for (const line of text.split('\n')) {
      const m = /^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$/.exec(line);
      if (!m) continue;
      const value = m[2].trim().replace(/^(["'])(.*)\1$/, '$2');
      // Short or ordinary values (true, 8080, localhost) would shred normal prose.
      if (value.length >= 8 && !/^(true|false|localhost|development|production)$/i.test(value)) found.set(value, m[1]);
    }
  }
  return [...found].sort((a, b) => b[0].length - a[0].length);
}

export function redact(text, secrets = []) {
  let out = String(text);
  let count = 0;
  for (const [value, name] of secrets) {
    if (!out.includes(value)) continue;
    count += out.split(value).length - 1;
    out = out.split(value).join(`[REDACTED:env:${name}]`);
  }
  const hit = (kind) => {
    count++;
    return `[REDACTED:${kind}]`;
  };
  for (const [kind, re] of PATTERNS) out = out.replace(re, () => hit(kind));
  out = out.replace(ENV_LINE, (whole, key, sep, _q, value) => (value.startsWith('[REDACTED:') ? whole : `${key}${sep}${hit('env-value')}`));
  return { text: out, count };
}

export function redactTurns(turns, secrets = []) {
  let count = 0;
  const clean = (s) => {
    const r = redact(s, secrets);
    count += r.count;
    return r.text;
  };
  return { turns: turns.map((t) => ({ ...t, text: clean(t.text), tools: t.tools.map(clean) })), count };
}

// Splits turns so that no upload is larger than the hub accepts in one request.
export function batches(turns, maxBytes = 150_000, maxTurns = 100) {
  const out = [];
  let cur = [];
  let size = 0;
  for (const t of turns) {
    const bytes = Buffer.byteLength(JSON.stringify(t));
    if (cur.length && (size + bytes > maxBytes || cur.length >= maxTurns)) {
      out.push(cur);
      cur = [];
      size = 0;
    }
    cur.push(bytes > maxBytes ? { ...t, text: t.text.slice(0, 100_000) + '\n[truncated]' } : t);
    size += bytes;
  }
  if (cur.length) out.push(cur);
  return out;
}
