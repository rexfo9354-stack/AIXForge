# UVPS Token Reconciliation (P0)

> Status: **P0 read-only verification — awaiting human review**. No token DB/code changed.

## 1. TokenUsageStore Contract

Source: `mcp_server/observability/token_usage.py`

### Schema (confirmed by DB probe)
```sql
CREATE TABLE token_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    model TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'chat',
    session_id TEXT NOT NULL DEFAULT '',
    round_index INTEGER NOT NULL DEFAULT 0,
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    prompt_ms REAL NOT NULL DEFAULT 0,
    eval_ms REAL NOT NULL DEFAULT 0,
    total_ms REAL NOT NULL DEFAULT 0
);
```
Indexes: `idx_token_usage_model(model,id)`, `idx_token_usage_ts(ts)`.

### Runtime Behavior
| Aspect | Evidence | Implication |
|---|---|---|
| `record()` swallows exceptions | `token_usage.py:98-100` has `except Exception: pass` | Token audit is best-effort; failures are silent. UVPS cannot assume record success without explicit verification. |
| `prompt_tokens/output_tokens` NOT NULL DEFAULT 0 | schema | Cannot represent "unknown" as NULL. G3 decision required. |
| `source`, `session_id` are free text | schema defaults, no FK/check | UVPS must define stable source naming convention (e.g. `uvps_plan`, `uvps_compile`) and session/task correlation fields. |
| Singleton store | `_store` + `_store_lock`, `get_token_store()` (`token_usage.py:23-24,175-187`) | No test injection hook; tests must patch module singleton carefully. |
| DB location | `Path(get_config().data_root) / "token_usage.db"` | Separate from main `aiuebridge.db`. |

### DB Baseline
- `Saved/AIUEBridgeData/token_usage.db` exists; `token_usage` rows: 5 (read-only probe).

## 2. Existing Token Producers

- `Agent._ollama_chat()` is an instance method (not shared helper). Token recording observed with sources like `chat`/`agent_tools`/`warmup` (checkpoint evidence).
- UVPS planner/compiler stages will introduce new LLM call sites; they must route through a consistent recording path and include correlation identifiers.

## 3. G3: Unknown Token Semantics

Design expectation in UVPS baseline: unknown token counts may be represented as NULL.

**Current reality:** impossible with existing schema (`NOT NULL DEFAULT 0`). Options for human review:

| Option | Pros | Cons |
|---|---|---|
| A. Migration to allow NULL | Semantically clear | Alters protected token table/schema; needs migration, compatibility, reporting updates |
| B. Sentinel (e.g. -1) + metadata flag | No schema nullability change | Requires all readers/writers/aggregates to understand sentinel; risk of bad sums |
| C. Separate `token_unknown` boolean / metadata table | Explicit | Schema change; more complex queries |
| D. Record 0 with `source`/metadata convention | Minimal change | Ambiguous: 0 vs unknown conflated |

**Recommendation for review:** prefer explicit schema-supported unknown (A or C), because silent 0 conflates "no tokens" with "unknown" and harms auditability. P1 should not implement until decision is approved.

## 4. UVPS Token Audit Requirements (for P2 design)

- Every UVPS LLM call (plan generation, compilation assistance, repair/retry prompts if any) must record: model, source, session_id or task/plan correlation, round/index, prompt_tokens, output_tokens, timing.
- If provider does not return usage, record must preserve unknown state per approved G3 decision.
- Aggregation/reporting must distinguish estimated, exact, and unknown.
- Recording failures must be observable (current swallow is acceptable for chat best-effort, but UVPS audit may require stronger guarantee or at least an event/log).

## 5. Decision Gate

- **G3 is a blocker for strict P2 token audit semantics.** Do not implement P2 token accounting against ambiguous 0==unknown until approved.