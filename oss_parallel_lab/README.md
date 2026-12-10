# OSS Parallel RCA Live Lab

Interactive local observability dashboard (`http://127.0.0.1:8765`) and replay-safe MCP CLI for comparing **Serial A6.1 (Arm 0)** vs. **Milestone Push (Arm 1)** vs. **Blind Parallel Falsifier (Arm 2)** vs. **Continuous Watch (Arm 3)** against real open-source distributed-systems bugs (**DistDebug-Bench** + **Apache ZooKeeper / Apache Kafka**) and real microservice telemetry (**RCAEval**).

## Quickstart

```bash
cd oss_parallel_lab

# 1. Fetch DistDebug-Bench metadata & shallow pre-fix Apache ZooKeeper snapshots
git clone --depth 1 https://github.com/OrderLab/distdebug-bench.git
mkdir -p repos
git clone --depth 25 --branch release-3.6.1 https://github.com/apache/zookeeper.git repos/zookeeper-3.6.1
git clone --depth 25 --branch release-3.5.7 https://github.com/apache/zookeeper.git repos/zookeeper-3.5.7

# 2. Launch the zero-dependency live observability UI (SSE)
python3 server.py --host 127.0.0.1 --port 8765
# Open http://127.0.0.1:8765 in your browser
```

## Included Raw Live-LLM Feasibility Transcripts (`sample_live_traces/`)

Verbatim transcripts from our 4 unscripted live-LLM smoke runs (`live_mcp_cli.py`, zero fix leakage, hard server call caps, 8 KB result truncation):
- `live_kafka_serial.json` & `live_kafka_blind.json`: Apache Kafka 3.8.0 (5,358 Java/Scala files + 1,000,011-line broker log, `kafka-17062`)
- `live_rcaeval_serial.json` & `live_rcaeval_blind.json`: RCAEval TrainTicket (1,153,677 spans + 266,174 logs + 372 metrics across 46 containers)

> **Honest Scope Note:** These 4 runs establish **engineering feasibility** (zero duplicate reads, orthogonal ledger merge, straggler law discovery) on 2 public benchmarks (`18–25` calls), **not** general superiority over A6.1 on 285–340 call private production incidents. See [`../rca_a6_hybrid/A6_2_BLIND_PARALLEL_FALSIFIER_SPEC.md`](../rca_a6_hybrid/A6_2_BLIND_PARALLEL_FALSIFIER_SPEC.md) for the full paired 3-repeat shadow pilot protocol.
