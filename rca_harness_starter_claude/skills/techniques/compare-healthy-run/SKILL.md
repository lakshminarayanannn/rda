---
name: compare-healthy-run
description: Compares the failing incident with a comparable healthy case (same machine before onset at the same time of day, or a peer on the same build) to test exposure: does the symptom occur without the suspected cause? Use when a hypothesis blames a change, a condition or a component, and a comparable case exists.
---
# Compare with a healthy run

## Choose the comparison (first available)
1. Same machine, window before onset, same time of day and load.
2. Peer machine on the same build and configuration, same window.
3. Same machine on the previous build.
If none exists, record UNVERIFIABLE: no comparable healthy case, and name what would provide one.

## Steps
1. State the prediction first: under H_x, the healthy case should show ____.
2. Run the same probe on both (compare tool, or one batch_probe with two windows).
3. Submit both findings. The failing case is incident_observed. The healthy case is
   incident_observed too, for the comparison window.
4. Read the result:
   - symptom present in the healthy case without the suspected cause → the cause is refuted
     or incomplete
   - symptom absent and the cause absent → consistent (not proof)

## Pitfalls
- Different load or workload makes the comparison meaningless. Check load first.
- Clock skew between machines: align on a shared event, not wall time.
