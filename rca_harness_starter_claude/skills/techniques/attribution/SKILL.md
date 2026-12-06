---
name: attribution
description: Establishes which change introduced a behaviour and proves it reached the affected machine before onset, or establishes that nothing changed. Use before blaming any commit, PR, build or config change, and whenever a regression is suspected.
---
# Attribution

## Steps
1. history(component, window = 30 days before onset), plus blame on the code-site lines.
2. For each candidate change:
   - which branch, and which build contains it (pr metadata, build manifest)
   - changes_in_effect(machine, onset time): was that build or config running?
3. A change is attributable only if all three hold:
   - (a) it touches the code site or its direct path
   - (b) it is in the build or config running on the machine at onset
   - (c) it landed before onset
4. If there are several candidates, look for the probe that separates them
   (a code path only one of them affects).
5. If nothing changed: submit that finding. The behaviour is long-standing, and the question
   becomes why it surfaced now (load, config, environment).

## Pitfalls
- A change merged on another branch, or not yet installed, is not a cause.
- A fix after the replay cutoff is invisible in lab runs. Don't infer it.
- "Last commit to the file" isn't the cause unless (a), (b) and (c) hold.
