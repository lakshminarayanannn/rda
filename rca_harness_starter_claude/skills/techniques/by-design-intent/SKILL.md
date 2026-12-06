---
name: by-design-intent
description: Decides whether alarming behaviour is a designed, handled or recoverable path or a defect, using code, comments, tests, docs, log levels and fallbacks. Use whenever logs look alarming, before calling anything a defect, and to meet the intent obligation.
---
# Intent check: by design or defect?

## Look for (at the pinned commit)
- a handler or fallback after the alarming event (retry, then fallback, then success)
- the log level, and comments ("expected", "benign", "capacity")
- tests that assert this behaviour
- docs, design notes, runbooks
- metrics or alerts deliberately NOT raised for it
- whether the user-visible outcome actually failed (look for a completion event after the alarm)

## Decide
- intended = yes: a handler exists AND the outcome succeeded AND an intent marker exists
- intended = no: no handler, or the outcome failed, or a marker says it shouldn't happen
- intended = unclear: say so. It caps confidence at Medium and goes into the report as a
  question for the owner.

## Pitfalls
- Designed logging can still hide a real problem (rate or volume). Report it separately as
  "by design, but worth tuning".
