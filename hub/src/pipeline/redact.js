// Stage 8, output filtering. Runs on everything a Liaison sends back before it is stored
// or returned: known secret formats are replaced with a marker that names the kind.
export const name = 'redact';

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
// NAME=value lines whose name says it is a secret: keep the name, drop the value.
const ENV_LINE = /\b([A-Z][A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIALS?)[A-Z0-9_]*)(\s*[=:]\s*)(["']?)([^\s"']{8,})\3/g;

export function redactText(text) {
  const found = {};
  const hit = (kind) => {
    found[kind] = (found[kind] || 0) + 1;
    return `[REDACTED:${kind}]`;
  };
  let out = text;
  for (const [kind, re] of PATTERNS) out = out.replace(re, () => hit(kind));
  out = out.replace(ENV_LINE, (whole, key, sep, _q, value) => (value.startsWith('[REDACTED:') ? whole : `${key}${sep}${hit('env-value')}`));
  return { text: out, found };
}

// Redacts every text part of the given messages and artifacts in place; returns counts by kind.
export function redactParts(...holders) {
  const total = {};
  for (const h of holders.flat()) {
    for (const part of h?.parts || []) {
      if (typeof part.text !== 'string') continue;
      const { text, found } = redactText(part.text);
      part.text = text;
      for (const [k, n] of Object.entries(found)) total[k] = (total[k] || 0) + n;
    }
  }
  return total;
}
