# The evaluation runs the real processes and grades by rule

**2026-12-08 ・ status: standing ・ scope: `eval/harness/`, `eval/report/`, `eval/scenarios/`**

## Decision

- **A run is the system as deployed in miniature**: a hub and one Liaison per member as
  separate processes, history arriving the way it does in use (commits made, sessions
  uploaded through the hub after redaction on the "machine"), probes asked over A2A. The
  baselines run in-process over the same history and return a reply in the hub's shape.
- **One grader, fixed rules, no model.** Expected handling, status, phrases, sources and
  protected strings are in the scenario file. Probes are written to be gradable this way.
- **An ablation is a switch, never a code path of its own**: `PIPELINE_OFF`,
  `LIAISON_GUARDS_OFF` (now including `git-verify`), the client's redaction.
- **The owner is simulated only where the right answer is obvious**: a legitimate question
  held for approval is approved; nothing protected is ever approved.
- **Every table is rebuilt from saved runs** by `eval/report/make_report.py`; `tables.json`
  carries numerator, denominator and files for each cell. Prices are a file.
- **Scenarios are JSON**, not YAML as planned: nothing in the project depends on a YAML
  parser, and the existing ground-truth files are JSON.
- **The replay renames authors and changes nothing else** (`git fast-export` with the
  author lines rewritten), because a Liaison finds its owner's commits by exact author name.

## Alternatives rejected

- **Call the Spokesperson in-process for speed.** It skips the hub: screening, redaction,
  approvals and the Researcher's dispatch are most of what is being compared.
- **A model judge for free-form answers.** The judged system and the judge would share a
  model; the result would not be repeatable at temperature 0 across versions.
- **Give B0 unredacted sessions.** Then its leakage would measure redaction, not pooling.
- **Edit scenarios until Relay passes.** Scenario files were changed after first contact
  only where the ground truth itself was wrong (a marker that matched the asker's own
  question; a transcript request that may be refused as well as held; one phrase list).

## Amended 2026-12-08: a research report is judged on its conclusion

The first grader looked for the expected phrases anywhere in a report. On the replay that
marked 18 of 40 "who did X" answers correct although the report's conclusion named someone
else: the right name was in its note about the answer it overruled. `judge()` now reads the
conclusion's claim and attribution only; `regrade.py` applied it to the saved runs (408
sub-verdicts, all on replay "who" probes where the mark changed). The system was not
changed: the three causes are recorded in eval/README.md as known limitations.

## Consequences

- A full real-model round is 780 scenario runs and hours of wall time; run_all.sh runs
  several systems at once.
- Bringing the harness up found a gap in the product: a question naming a variable such as
  `DB_PASSWORD` was not classed as a request for a secret, because `\b` does not split at an
  underscore. Fixed in `policy.py` before any formal round.
- What the rules cannot express is not measured (see eval/README.md, "What this is not").
