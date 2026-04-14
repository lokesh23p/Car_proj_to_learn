---
name: knowledge-graph
description: >
  Apache AGE knowledge-graph patterns for AutoDiag. Load this skill when
  working on backend/knowledge_graph/, the three graphs (semantic, episodic,
  procedural), Bayesian edge updates, DecisionTrace CRUD, precedent retrieval
  via hybrid GraphRAG, FP-Growth co-occurrence mining, or the ACE
  self-learning loop. Includes Cypher query patterns and the Bayesian update
  formula.
---

# knowledge-graph — Apache AGE + Bayesian Reasoning

## When to use this skill

- `backend/knowledge_graph/**`
- `backend/agents/diagnostic_agent.py` (when it queries the KG)
- Migrations / seed scripts that touch AGE
- Anything that updates edge weights or writes DecisionTrace nodes

## Why Apache AGE

AGE is a Postgres extension that exposes Cypher *and* SQL on the same
connection. We get graphs without a second database to operate. Same
psycopg pool, same backups, same connection string. Apache 2.0 license,
zero copyleft.

Connect once, set the search path, and graph queries work alongside
relational queries:

```python
async with pool.connection() as conn:
    await conn.execute("LOAD 'age';")
    await conn.execute("SET search_path = ag_catalog, '$user', public;")
    await conn.execute(
        """
        SELECT * FROM cypher('autodiag_semantic', $$
            MATCH (d:DTC {code: $code})-[r:CAUSED_BY]->(c:Component)
            RETURN c.part_uid AS part_uid, r.weight AS weight
            ORDER BY r.weight DESC LIMIT 5
        $$, %s) AS (part_uid agtype, weight agtype);
        """,
        (json.dumps({"code": "P0301"}),),
    )
```

Always parameterize. Never f-string a Cypher query — it's the same SQL
injection risk, AGE just calls it Cypher injection.

## The three graphs

| Graph                  | Purpose                                       | Lifetime               |
|------------------------|-----------------------------------------------|------------------------|
| `autodiag_semantic`    | DTC ↔ component causal model + co-occurrence | Slowly evolving        |
| `autodiag_episodic`    | DecisionTrace per session (what/why/outcome)  | Append-only history    |
| `autodiag_procedural`  | DiagnosticSkill versions and success rates    | Updated via ACE loop   |

### Semantic graph schema

```
(:DTC {code, description, severity})
(:Component {part_uid, display_name, system, domain})
(:System {name})
(:Domain {name})

(:DTC)-[:CAUSED_BY {weight: float, evidence_n: int, last_updated: ts}]->(:Component)
(:DTC)-[:CO_OCCURS_WITH {support, confidence, lift}]->(:DTC)
(:Component)-[:PART_OF]->(:System)
(:System)-[:PART_OF]->(:Domain)
```

`weight` is a Bayesian probability in [0, 1]. `evidence_n` is the count of
observations that contributed — drives the learning rate.

### Episodic graph schema

```
(:DecisionTrace {
    id, session_id, timestamp,
    decision: str,
    rationale: str,
    alternatives: [dict],
    confidence: float,
    safety_critical: bool
})
(:Outcome {
    id, status: 'confirmed'|'denied'|'partial',
    feedback_rating: int,
    technician_correction: str | null,
    timestamp
})

(:DecisionTrace)-[:AFFECTS]->(:Component)
(:DecisionTrace)-[:HAS_OUTCOME]->(:Outcome)
(:DecisionTrace)-[:USED_SKILL]->(:SkillVersion)
(:DecisionTrace)-[:RELATED_DTC]->(:DTC)
```

### Procedural graph schema

```
(:DiagnosticSkill {name, description})
(:SkillVersion {
    version, prompt_hash, created_at,
    success_rate: float, sample_size: int,
    vehicle_class: str
})

(:DiagnosticSkill)-[:HAS_VERSION]->(:SkillVersion)
(:SkillVersion)-[:USED_IN]->(:DecisionTrace)
(:SkillVersion)-[:SUPERSEDES]->(:SkillVersion)
```

## Bayesian edge update — the formula

```
P_new = α × observation + (1 − α) × P_old
α     = 2 / (n + 1)         # learning rate, decays as evidence accumulates
n     = previous evidence_n
obs   = 1.0 (confirmation) | 0.0 (denial)
```

Reference implementation:

```python
# backend/knowledge_graph/bayesian_updater.py
def bayesian_update(p_old: float, evidence_n: int, observation: float) -> tuple[float, int]:
    if not (0.0 <= p_old <= 1.0):
        raise ValueError(f"p_old out of range: {p_old}")
    if observation not in (0.0, 1.0):
        raise ValueError(f"observation must be 0.0 or 1.0, got {observation}")
    alpha = 2.0 / (evidence_n + 1)
    p_new = alpha * observation + (1.0 - alpha) * p_old
    return p_new, evidence_n + 1
```

Properties to test:

- Monotone toward observation: confirming pushes weight up, denial down.
- Convergence: after N confirmations starting from 0.5, weight → 1.0.
- Order independence (approximate): same evidence in different order
  converges to the same neighborhood.
- Boundary: p_old=1.0, observation=1.0 → 1.0.

## DecisionTrace CRUD

Every diagnosis the system commits to becomes a DecisionTrace node. Write
the trace **before** applying the diagnosis to the UI — if the write fails,
the diagnosis is not authoritative.

```python
async def create_trace(state: DiagnosticState, diagnosis: Diagnosis) -> str:
    trace_id = str(uuid.uuid4())
    await conn.execute(
        """
        SELECT * FROM cypher('autodiag_episodic', $$
            CREATE (t:DecisionTrace {
                id: $id, session_id: $sid, timestamp: $ts,
                decision: $dec, rationale: $rat,
                alternatives: $alt, confidence: $conf,
                safety_critical: $safe
            })
            WITH t
            MATCH (c:Component {part_uid: $part})
            MERGE (t)-[:AFFECTS]->(c)
            RETURN t.id
        $$, %s) AS (id agtype);
        """,
        (json.dumps({
            "id": trace_id, "sid": state["session_id"],
            "ts": time.time(), "dec": diagnosis["summary"],
            "rat": "\n".join(diagnosis["evidence"]),
            "alt": diagnosis["alternatives"],
            "conf": diagnosis["confidence"],
            "safe": diagnosis.get("safety_critical", False),
            "part": diagnosis["root_cause_part_uid"],
        }),),
    )
    return trace_id
```

When feedback arrives, attach an Outcome:

```cypher
MATCH (t:DecisionTrace {id: $trace_id})
CREATE (o:Outcome {
    id: randomUUID(), status: $status,
    feedback_rating: $rating,
    technician_correction: $correction,
    timestamp: timestamp()
})
CREATE (t)-[:HAS_OUTCOME]->(o)
```

Then trigger the Bayesian update on `(:DTC)-[:CAUSED_BY]->(:Component)`
with `observation = 1.0` (confirmed) or `0.0` (denied).

## Precedent retrieval — hybrid GraphRAG

Goal: given a fresh DTC + vehicle context, surface the most relevant past
DecisionTraces with their outcomes.

Pipeline:

```
1. embed(query)                    → BGE-M3 dense vector
2. qdrant.search(top_k=50)         → candidate DecisionTrace ids
3. AGE expand graph 1-hop          → fetch (trace)-[:HAS_OUTCOME]->(o)
                                            (trace)-[:RELATED_DTC]->(d)
                                            (trace)-[:AFFECTS]->(c)
4. score = 0.6 × semantic_sim
         + 0.2 × entity_overlap     # shared DTC / part / vehicle class
         + 0.1 × policy_score       # is the trace's outcome confirmed?
         + 0.1 × recency_decay      # exp(-age_days / 365)
5. return top_k=5 sorted by score
```

Implementation lives in `backend/knowledge_graph/precedent_retrieval.py`.
Keep the four weights as named constants — never inline them.

## FP-Growth DTC co-occurrence

Mine `(:DTC)-[:CO_OCCURS_WITH]->(:DTC)` edges from session history with
the gates:

```
support     ≥ 0.02   # appears in ≥ 2% of sessions
confidence  ≥ 0.50   # P(B|A) ≥ 0.5
lift        ≥ 2.0    # 2x more likely than chance
```

Run weekly as a background task, not on the hot path. Use `mlxtend`'s
`fpgrowth` over a one-hot DTC matrix per session.

## ACE self-learning loop

```
DecisionTrace + Outcome data
        │
        ▼
┌──────────────┐
│  Reflector   │  needs ≥ 3 outcomes per pattern before reflecting
└──────┬───────┘
       │ proposes prompt / threshold change
       ▼
┌──────────────┐
│   Curator    │  5-gate validation:
└──────┬───────┘    1. semantic equivalence (no regression on canon set)
       │            2. confidence calibration improved
       │            3. no safety-critical regression
       │            4. cost / latency within budget
       │            5. cite ≥ 3 supporting traces
       ▼
┌──────────────┐
│ Human review │  technician approves/denies
└──────┬───────┘
       │
       ▼
   New SkillVersion in autodiag_procedural
```

Never auto-promote a SkillVersion. The human gate is non-optional.

## Don't

- Don't string-interpolate Cypher. Always parameterize.
- Don't store secrets in node properties (passwords, tokens).
- Don't update edge weights synchronously inside an agent — enqueue via NATS.
- Don't delete DecisionTrace nodes. Episodic memory is append-only; flag
  with `superseded_by` instead.
- Don't promote a new SkillVersion without the 5-gate Curator pass.
- Don't query without an index on `:DTC(code)`, `:Component(part_uid)`,
  `:DecisionTrace(session_id)`.

## References

- Three-graph schema diagrams: `references/schema.md` (planned)
- Common Cypher snippets: `references/cypher_cookbook.md` (planned)
- CLAUDE.md §10 — KG overview
- CLAUDE.md §16 — Bayesian formula quick reference
