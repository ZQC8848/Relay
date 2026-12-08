// Agent Cards. A member's Liaison is discoverable only through the hub: the hub builds the
// card and the card's URL is the hub's own gateway path for that member. Where the Liaison
// really runs is set by the hub admin and never appears in a card.
import { PROTOCOL_VERSION, AGENT_CARD_PATH } from './protocol.js';

export const gatewayPath = (wsId, memberId) => `/a2a/${wsId}/${memberId}`;

export function buildCard({ publicUrl, wsId, member, liaison }) {
  return {
    name: `${member.name}'s Liaison`,
    description: liaison.description || `Answers questions about ${member.name}'s work on ${member.name}'s behalf.`,
    supportedInterfaces: [{ url: `${publicUrl}${gatewayPath(wsId, member.id)}`, protocolBinding: 'JSONRPC', protocolVersion: PROTOCOL_VERSION }],
    provider: { organization: 'Relay hub', url: publicUrl },
    version: liaison.version || '0.1.0',
    capabilities: { streaming: true },
    securitySchemes: { hubToken: { apiKeySecurityScheme: { location: 'header', name: 'X-QCA2A-Token', description: 'Workspace member or Liaison token issued by the hub' } } },
    securityRequirements: [{ schemes: { hubToken: { list: [] } } }],
    defaultInputModes: ['text/plain'],
    defaultOutputModes: ['text/plain'],
    skills: liaison.skills?.length ? liaison.skills : [{ id: 'ask', name: `Ask about ${member.name}'s work`, description: `Question answering over ${member.name}'s project history.`, tags: ['qa'] }],
  };
}

// What a Liaison may say about itself. The URL is not among these fields.
export function checkCardFields(body) {
  const out = {};
  if (body.description !== undefined) {
    if (typeof body.description !== 'string' || body.description.length > 500) throw new Error('description must be a string of at most 500 characters');
    out.description = body.description;
  }
  if (body.skills !== undefined) {
    if (!Array.isArray(body.skills) || body.skills.length > 20) throw new Error('skills must be a list of at most 20');
    out.skills = body.skills.map((s) => {
      if (typeof s?.id !== 'string' || !/^[a-z0-9_-]{1,40}$/.test(s.id)) throw new Error('each skill needs an id of lower-case letters, digits, _ or -');
      if (typeof s.name !== 'string' || !s.name || s.name.length > 80) throw new Error(`skill ${s.id}: name is required, at most 80 characters`);
      return { id: s.id, name: s.name, description: String(s.description ?? '').slice(0, 300), tags: (Array.isArray(s.tags) ? s.tags : []).slice(0, 16).map((t) => String(t).slice(0, 30)) };
    });
  }
  return out;
}

export { AGENT_CARD_PATH };
