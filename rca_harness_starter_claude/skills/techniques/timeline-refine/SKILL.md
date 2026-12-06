---
name: timeline-refine
description: Adds incident-observed events to the timeline from logs, dumps or artifacts, aligns clocks, and finds the first anomaly. Use when a hypothesis needs a timing fact (onset, ordering, cause before effect), or when sources disagree on time.
---
# Refine the timeline

## Steps
1. Ask for the window the hypothesis needs (≤ {{raw_logs.window_max_minutes}} min around the
   seeded events).
2. sandbox_exec scripts/correlate_timeline.py <files>: it outputs events
   {t, source, event, anomaly?} with clock offsets estimated from shared events.
3. timeline_add only incident_observed events. Mark certainty exact or approx.
4. Onset = the first anomaly (not the first error line, if an earlier state change explains it).

## Pitfalls
- Clock skew: align on an event both sources record.
- Log buffering can reorder lines. Prefer sequence numbers when present.
