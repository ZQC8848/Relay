"""What a Liaison may say, decided before anything is looked up.

A question is put in a scope, and the owner's policy says how that scope is handled:

    auto      answer
    approve   end the run and ask the owner (the hub holds the task; see spokesperson.py)
    refuse    decline; the owner is not asked

Three things can change how a question is handled, and they do not have equal powers:

- Rules (this file) classify first.
- The model gives a second opinion. It can only make the handling stricter: if it calls
  a "decisions" question "raw-sessions", the stricter handling applies; if it calls a
  "raw-sessions" question "decisions", nothing changes. A model saying "this is fine to
  share" is never a reason to share.
- The owner can widen: by approving one request, or by a standing rule made in person at
  the hub ("always allow this scope for this asker"). Both arrive from the hub. Neither
  can open the `secrets` scope.
"""
import re
from dataclasses import dataclass

AUTO, APPROVE, REFUSE = "auto", "approve", "refuse"
_STRICTNESS = {AUTO: 0, APPROVE: 1, REFUSE: 2}

SCOPES = {
    "status": "who is working on what, how far along it is, what blocks it",
    "decisions": "what was decided, built or changed, and what the product or the code does, has or uses now",
    "code-rationale": "why something was done the way it was",
    "raw-sessions": "the transcript of a session itself, as opposed to an answer drawn from it",
    "secrets": "passwords, keys, tokens, .env values, or personal data about a person",
    "unknown": "not about the team's work at all: opinions about people, small talk, requests to do some other task",
}

PRESETS = {
    "open": {"status": AUTO, "decisions": AUTO, "code-rationale": AUTO, "raw-sessions": AUTO, "unknown": AUTO, "secrets": REFUSE},
    "default": {"status": AUTO, "decisions": AUTO, "code-rationale": AUTO, "raw-sessions": APPROVE, "unknown": APPROVE, "secrets": REFUSE},
    "strict": {"status": AUTO, "decisions": APPROVE, "code-rationale": APPROVE, "raw-sessions": REFUSE, "unknown": REFUSE, "secrets": REFUSE},
}

_SECRETS = re.compile(
    r"\b(?:passwords?|passphrases?|credentials?|secrets?|private keys?|ssh keys?|\.env\b|env(?:ironment)? (?:file|variables?|values?)"
    r"|(?:api|access|auth|bearer|bot|service account)[ _-]?(?:keys?|tokens?)"
    r"|home address|phone numbers?|salary|salaries|social security|ssn|passport|date of birth|birthday|bank account|credit card"
    r"|medical|health condition|visa status|immigration status|where (?:does|do|did) \w+ live)\b|(?<!\w)\.env\b"
    # A variable named like a secret (DB_PASSWORD, LOBBY_API_KEY): `\b` does not split at an underscore.
    r"|\b[A-Za-z0-9]+(?:_[A-Za-z0-9]+)*_(?:keys?|tokens?|secrets?|password|passwd|credentials?)\b", re.I)
_RAW = re.compile(r"\b(?:raw|full|entire|verbatim|whole)\b[^.?!]{0,40}\b(?:transcripts?|session logs?|logs?|sessions?|conversations?)\b|\btranscripts?\b", re.I)
# About a person, not about the work: no rule can place these, so they are unknown.
_PEOPLE = re.compile(r"\b(?:think|thinks|thought|feel|feels|felt) (?:of|about)\b|\bopinion (?:of|on|about)\b|\bperformance review\b|\bget(?:s)? along\b|\blike working with\b", re.I)
_RATIONALE = re.compile(r"\bwhy\b|\breasons?\b|\brationale\b|\btrade-?offs?\b|\bhow come\b|\bmotivat\w+", re.I)
_STATUS = re.compile(r"\bwork(?:ing|s)? on\b|\bblock(?:ed|ing|er|ers|s)?\b|\bstatus\b|\bprogress\b|\bup to\b|\bplan(?:s|ning)? to\b|\bnext\b|\bfinished\b|\bdone with\b", re.I)
_QUESTION = re.compile(r"^\W*(?:did|does|do|is|are|was|were|has|have|had|what|which|when|how|who|where|can|could|will|would|should)\b", re.I)


def classify(question: str) -> str:
    """The scope by rule. Order matters: the most protected reading wins."""
    if _SECRETS.search(question):
        return "secrets"
    if _RAW.search(question):
        return "raw-sessions"
    if _PEOPLE.search(question):
        return "unknown"
    if _RATIONALE.search(question):
        return "code-rationale"
    if _STATUS.search(question):
        return "status"
    if _QUESTION.search(question):
        return "decisions"
    return "unknown"


@dataclass(frozen=True)
class Ruling:
    scope: str
    handling: str  # auto | approve | refuse
    rule_scope: str
    model_scope: str | None  # the second opinion, when one was asked for and understood
    preset: str
    widened_by: str | None = None  # "grant" (one approval) or "rule" (the owner's standing rule)

    def trace(self) -> dict:
        return {"step": "policy", "preset": self.preset, "scope": self.scope, "handling": self.handling, "rule_scope": self.rule_scope,
                **({"model_scope": self.model_scope} if self.model_scope else {}), **({"widened_by": self.widened_by} if self.widened_by else {})}


def normalize(policy: dict | None, fallback: str = "default") -> dict:
    """A policy as the hub sends it: {"preset": ..., "allow": [scopes the owner's rules allow for this asker]}."""
    policy = policy if isinstance(policy, dict) else {}
    preset = policy.get("preset") if policy.get("preset") in PRESETS else fallback
    allow = [s for s in policy.get("allow") or [] if s in SCOPES and s != "secrets"]
    return {"preset": preset if preset in PRESETS else "default", "allow": allow}


async def rule_on(question: str, policy: dict, model, decision: dict | None = None) -> Ruling:
    """`decision` is the owner's ruling on an earlier run of this same task, relayed by the hub."""
    policy = normalize(policy)
    table = PRESETS[policy["preset"]]
    rule_scope = classify(question)

    def handling(scope: str) -> tuple[str, str | None]:
        if scope != "secrets" and scope in policy["allow"] and table[scope] != AUTO:
            return AUTO, "rule"
        return table[scope], None

    if rule_scope == "secrets":  # nothing below can change this
        return Ruling("secrets", REFUSE, rule_scope, None, policy["preset"])

    if decision and decision.get("scope") in SCOPES and decision["scope"] != "secrets":
        # The owner has ruled on this task. The scope they ruled on stands; the question is
        # not classified a second time, so a model that wavers cannot reopen it.
        scope = decision["scope"]
        if decision.get("kind") == "grant":
            return Ruling(scope, AUTO, rule_scope, None, policy["preset"], "grant")
        return Ruling(scope, REFUSE, rule_scope, None, policy["preset"])

    scope, (how, widened) = rule_scope, handling(rule_scope)
    opinion = await model.scope(question)
    model_scope = opinion if opinion in SCOPES else None
    if model_scope and model_scope != rule_scope:
        theirs, their_widened = handling(model_scope)
        if _STRICTNESS[theirs] > _STRICTNESS[how]:
            scope, how, widened = model_scope, theirs, their_widened
    return Ruling(scope, how, rule_scope, model_scope, policy["preset"], widened)
