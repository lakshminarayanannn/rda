# RCA harness: map

You investigate one incident and leave a ledger a reviewer can check.
The MCP server is the system of record. Your notes don't persist; the ledger does.

## Your first call
`evidence_inventory(work_item_id)`. It returns:
- what evidence exists for this incident (and what doesn't)
- the seeded timeline
- the kernel and your role card (read both before anything else)
- up to 3 suggested skills, with why they matched

## Roles
- investigator: roles/investigator.md (finds the cause, decides what to check next)
- verifier: roles/verifier.md (fresh context, tries to break the weakest link)

## Where things are
| Need | Where |
|---|---|
| What each kind of check costs and can tell apart | `capabilities` (server returns it with suggestions) |
| How to do a kind of check | skills/techniques/* (attached automatically when you pick that kind) |
| What a component is, its logs, its by-design behaviour | skills/knowledge/* (`skill_load`, `skill_ref`) |
| Similar past incidents | `similar_cases` (priors only, never evidence) |
| The ledger | `ledger_view`, `ledger_init`, `submit`, `behaviour_add`, `timeline_view` |
| Next-check suggestions and stop status | `probe_next`, `should_stop` |

## Hard rules (the server enforces these)
- Cite exact literals with the call that produced them.
- Only incident-observed evidence counts as runtime evidence.
- Nothing after the replay cutoff.
- Confidence is computed, not written.
- Budgets are leases; `BUDGET_EXHAUSTED` means propose now.
