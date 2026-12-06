# Log families: <component>

| Template (constant part) | Emitted when | Meaning | Separates | Does NOT separate | By design? |
|---|---|---|---|---|---|
| `retry exhausted id=*` | all retries failed for one request | the request goes to the fallback path | dependency down vs up (check dependency health) | whether the request ultimately failed (look for `completed id=*`) | yes, logged for capacity tuning |
| `queue depth=* high` | depth > threshold | backpressure | producer burst vs consumer stall (check consumer heartbeat) | the root trigger | no |
