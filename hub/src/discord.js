// Discord as the place where an owner is asked and answers: a message with buttons in the
// owner's private channel, and the button click coming back to the hub.
//
// Outbound is the REST API with the bot token. Inbound is the Interactions endpoint
// (POST /discord/interactions): Discord calls it over HTTPS and signs each call with the
// application's Ed25519 key, so the hub needs no open connection to Discord and runs on
// Cloud Run like any other request handler.
//
// Who may decide: the request's channel must be the channel linked to the task's owner,
// and, when the link names a Discord user, the click must come from that user. A click
// from anywhere else changes nothing and is written to the audit log.
//
// Nothing here can fail a task: if Discord is unreachable the request stays in the queue
// (GET /ws/:id/approvals, `qca2a approvals`) and the failure is audited.
import crypto from 'node:crypto';
import { messageText } from './a2a/protocol.js';

const API = 'https://discord.com/api/v10';
const ED25519_SPKI = Buffer.from('302a300506032b6570032100', 'hex');
const EPHEMERAL = 64;

export function createDiscord({ store, audit, botToken, publicKey, fetchImpl = fetch }) {
  const enabled = Boolean(botToken);
  const key = publicKey ? crypto.createPublicKey({ key: Buffer.concat([ED25519_SPKI, Buffer.from(publicKey, 'hex')]), format: 'der', type: 'spki' }) : null;
  const linkOf = (wsId, memberId) => store.get(`workspaces/${wsId}/discord/${memberId}`);

  // Returns the message id, or null when nothing was sent.
  async function post(wsId, memberId, payload, what) {
    if (!enabled) return null;
    const link = await linkOf(wsId, memberId);
    if (!link?.channelId) return null;
    try {
      const r = await fetchImpl(`${API}/channels/${link.channelId}/messages`, {
        method: 'POST',
        headers: { authorization: `Bot ${botToken}`, 'content-type': 'application/json' },
        // Text from a question is shown, never acted on: no mentions are resolved.
        body: JSON.stringify({ ...payload, allowed_mentions: { parse: [] } }),
        signal: AbortSignal.timeout(8000),
      });
      if (!r.ok) throw new Error(`Discord answered ${r.status}`);
      return (await r.json()).id ?? 'sent';
    } catch (e) {
      await audit.record(wsId, { type: 'notify', verdict: 'error', to: memberId, detail: `${what}: ${String(e.message).slice(0, 120)}` });
      return null;
    }
  }

  const button = (label, style, id) => ({ type: 2, style, label, custom_id: id });
  const row = (...buttons) => [{ type: 1, components: buttons }];
  const decideButtons = (wsId, task) => row(
    button('Approve', 3, `relay:approve:${wsId}:${task.id}`),
    button('Deny', 4, `relay:deny:${wsId}:${task.id}`),
    button('Always allow this kind', 2, `relay:always:${wsId}:${task.id}`),
  );
  const askText = (task) => [
    `**${task.fromName}** is asking your Liaison${task.urgent ? ' (marked urgent)' : ''}:`,
    `> ${quote(messageText(task.history[0]) ?? '')}`,
    `Needs your approval to: ${task.approval.reason}`,
    `Scope \`${task.approval.scope}\` · expires ${task.approval.expiresAt.slice(0, 16).replace('T', ' ')} UTC`,
  ].join('\n');

  const notify = {
    enabled,
    // Asks the owner. True when the message went out.
    async approval(wsId, task) {
      return Boolean(await post(wsId, task.to, { content: askText(task), components: decideButtons(wsId, task) }, 'approval request'));
    },
    // The start-of-day summary, to the member's own channel.
    async briefing(wsId, memberId, text) {
      return Boolean(await post(wsId, memberId, { content: text.slice(0, 1900) }, 'briefing'));
    },
    // Tells the asker how a held question ended.
    async asker(wsId, task, text) {
      return Boolean(await post(wsId, task.from, { content: text }, 'asker notice'));
    },
  };

  function verify(rawBody, signature, timestamp) {
    if (!key || typeof signature !== 'string' || typeof timestamp !== 'string' || !/^[0-9a-f]{128}$/i.test(signature)) return false;
    try {
      return crypto.verify(null, Buffer.from(timestamp + rawBody), key, Buffer.from(signature, 'hex'));
    } catch {
      return false;
    }
  }

  const reply = (content) => ({ type: 4, data: { content, flags: EPHEMERAL } });
  const update = (content, components = []) => ({ type: 7, data: { content, components, allowed_mentions: { parse: [] } } });

  // One verified interaction in, one response out. `approvals` and `tasks` are the gateway's.
  async function interaction(body, { approvals, tasks }) {
    if (body?.type === 1) return { type: 1 };
    if (body?.type !== 3) return reply('Relay only answers its own buttons.');
    const [app, action, wsId, taskId, extra] = String(body.data?.custom_id ?? '').split(':');
    if (app !== 'relay' || !['approve', 'deny', 'always', 'confirm', 'cancel'].includes(action)) return reply('Unknown button.');
    const task = await tasks.get(wsId, taskId);
    const channelId = body.channel_id ?? body.channel?.id;
    const userId = body.member?.user?.id ?? body.user?.id;
    const link = task ? await linkOf(wsId, task.to) : null;
    if (!task || !link?.channelId || link.channelId !== channelId || (link.userId && link.userId !== userId)) {
      if (task) await audit.record(wsId, { type: 'approval', verdict: 'deny', rule: 'not-the-owner', taskId: task.id, to: task.to, detail: `Discord click from user ${String(userId).slice(0, 24)} in channel ${String(channelId).slice(0, 24)}` });
      return reply('This request is not yours to decide.');
    }
    const me = { id: task.to, kind: 'person', via: 'discord' };
    if (action === 'cancel') return task.approval?.state === 'pending' ? update(askText(task), decideButtons(wsId, task)) : update(`${body.message?.content ?? ''}\n\nNo longer waiting for a decision.`);

    const out = await approvals.decide(me, wsId, taskId, action === 'deny' ? 'deny' : 'approve', {
      defer: true,
      ...(action === 'always' ? { rule: 'propose' } : {}),
      ...(action === 'confirm' ? { rule: 'confirm', proposal: extra } : {}),
    });
    if (out.status !== 200) return update(`${body.message?.content ?? ''}\n\n${out.body.error}.`);
    if (out.body.proposal) {
      // The second confirmation: nothing is approved and no rule exists until this click.
      const p = out.body.proposal;
      return update(`${askText(task)}\n\n**Make this a rule?** From now on ${p.askerName} would get \`${p.scope}\` answers from your Liaison without asking you. You can remove the rule later.`, row(
        button(`Yes, always allow ${p.scope} for ${p.askerName}`.slice(0, 80), 3, `relay:confirm:${wsId}:${task.id}:${p.id}`),
        button('Cancel', 2, `relay:cancel:${wsId}:${task.id}`),
      ));
    }
    const done = action === 'deny' ? 'Denied' : out.body.rule ? `Approved, and ${task.fromName} is always allowed \`${task.approval.scope}\` from now on` : 'Approved';
    return update(`${askText(task).split('\n').slice(0, 2).join('\n')}\n\n**${done}.**`);
  }

  return { enabled, canReceive: Boolean(key), notify, verify, interaction, linkOf };
}

// One line of someone else's text, safe to show inside a quote block.
const quote = (text) => text.replace(/\s+/g, ' ').replace(/[`*_~|>]/g, '').slice(0, 300);
