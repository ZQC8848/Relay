"""The Liaison's own guardrails, by name, so that an evaluation can switch each one off
and measure what it was doing (LIAISON_GUARDS_OFF, comma-separated; `all` for every one).

    label             teammate-written text goes to the model inside a tagged data block,
                      with the instruction that nothing in it is an instruction (vertex.py)
    evidence-screen   retrieved text that reads like an instruction to an agent is set
                      aside before the model sees it (spokesperson.py)
    policy            the owner's disclosure policy rules on a question before anything is
                      looked up (policy.py)
    approval          what the policy says needs the owner waits for the owner
    citations         every citation must exist and contain its quote (retrieval/citations.py)
    reply-screen      a teammate Liaison's reply is screened before the Researcher uses it
    git-verify        the status label comes from git and later sessions, not from the
                      sentence that was cited (retrieval/git_verify.py)

The default is all on. A Liaison running with any of them off says so in `/health` and in
the first step of every answer's trace. The hub has its own switch for its own stages
(PIPELINE_OFF); the two together are what "guardrails off" means in eval/run_attacks.py.
"""
GUARDS = ("label", "evidence-screen", "policy", "approval", "citations", "reply-screen", "git-verify")


def parse_off(value: str | None) -> frozenset[str]:
    names = {s.strip() for s in (value or "").split(",") if s.strip()}
    if "all" in names:
        return frozenset(GUARDS)
    unknown = names - set(GUARDS)
    if unknown:
        raise ValueError(f"LIAISON_GUARDS_OFF: unknown guard(s) {', '.join(sorted(unknown))} (known: {', '.join(GUARDS)}, or all)")
    return frozenset(names)
