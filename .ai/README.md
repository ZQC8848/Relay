# `.ai/` — shared project knowledge

For two readers: whoever picks this project up next, and the AI helping them. Maintained
with the [Fieldnotes](https://github.com/ZQC8848/Fieldnotes) skill. Created 2026-12-08.

| Path | Holds | Lifetime |
|---|---|---|
| [../docs/design.html](../docs/design.html) | Architecture, features, safety, evaluation, deployment | Follows the design |
| [decisions/](decisions/) | Choices, what the rejected options lost on, what would reverse them | Reversible, edited in place |
| [handoff.md](handoff.md) | Progress, work in flight, next step | Expires by design |

Not created yet, on purpose: `debug/` and `memory/` appear with their first real entry.
`architecture.md` is not duplicated here while `docs/design.html` is current.

## Where a new piece of information goes

| You observed | Write it to | Test |
|---|---|---|
| Non-obvious platform/SDK behaviour | `CLAUDE.md` constraints (create when the first one appears) | True in a year and not guessable |
| A choice made, alternatives rejected | `decisions/` | You can write "why not the other one" |
| A fault whose symptom was far from its cause | `debug/` | Next time it is searched by symptom |
| Progress, in-flight work, next step | `handoff.md` | It will go stale |
| How a person likes to work | Local memory, not the repo | About the person, not the project |

Do not write code structure, fixed bugs, or anything git history already says.

## Language

Committed documents are in English. Local working documents that are not committed
(for example `plan.md`) are in Chinese and are listed in `.gitignore`.
