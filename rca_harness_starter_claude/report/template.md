**Root cause ({{confidence.band}}):** {{root_cause.one_line}}
**Status:** {{verdict}}   (defect | by design | environment | config | insufficient evidence)
**Confidence caps:** {{confidence.caps or "none"}}   **Gaps:** {{gaps or "none"}}

### Mechanism
{{#each mechanism}}{{n}}. {{text}} ({{tag}}; evidence: {{finding_refs}}){{/each}}

### Symptoms explained
{{#each symptoms}}- {{symptom}} → {{explained_by or "UNEXPLAINED"}}{{/each}}

### Intended?
{{intent.summary}} (evidence: {{intent.refs}})

### What changed
{{attribution.summary}}. Reached the machine before onset: {{attribution.reached_before_onset}} (evidence: {{attribution.refs}})

### Alternatives ruled out
{{#each rivals}}- {{statement}}: ruled out by {{finding_refs}}{{/each}}

### Verification
{{verifier.summary}}. Counterfactuals: exposure {{cf.exposure}}, removal {{cf.removal}}, timing {{cf.timing}}, intent {{cf.intent}}.

### To raise confidence
{{what_would_raise_confidence}}
