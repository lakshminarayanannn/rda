---
name: map-log-to-code
description: Maps a symptom (log line, error string, stack frame, UI message) to the code that produces it at the pinned commit, and records what that code can do. Use at the start of every investigation, and whenever a prediction is UNSURE because it isn't clear what the code does.
---
# Map a symptom to code, and understand it

## Steps
1. Call trace_to_code with the most specific literal you have. Strip variable parts
   (ids, numbers, timestamps) and keep the constant template.
2. Open the emitting function. Note:
   - trigger conditions: which inputs or states reach this line
   - what it does next: retry, fallback, raise, swallow
   - what else it logs on the same path (these become cheap log probes)
   - state it changes (queues, locks, flags, caches)
   - intent markers: log level, comments, tests, docs, metrics around it
3. Walk ONE level up (callers) and ONE level down (what it calls) only if a hypothesis needs it.
4. behaviour_add with the code_ref and the facts above. Mark intended as yes, no or unclear.
5. Derive predictions. For each hypothesis, what would the other logs or states on this path show?
   Add probes for them.

## Output
Behaviour-model entries plus new probes. No findings yet: understanding isn't evidence.

## Pitfalls
- The same template emitted from several places: list them all, and ask which one ran.
- The code at HEAD differs from the pinned commit: always read at the pinned commit.
