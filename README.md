# QueryMind

Semantic-enhanced AI framework for intelligent Text-to-SQL generation (MVP).

Converts natural-language questions into safe, executable SQL against a
relational database — starting with SQLite.

## Current status

**Sprint 1 — database awareness layer:** sample database + semantic
schema extraction (tables, columns, types, primary keys, foreign keys,
representative sample values).

**Sprint 2 — schema retrieval:** `src/retrieval.py` scores tables,
columns and sample values against a natural-language question and
returns a compact, question-specific schema context (keyword overlap +
sample-value matching + foreign-key expansion).

**Sprint 3 — prompt builder:** `src/prompts.py` renders the retrieved
schema context into a dialect-specific, output-constrained SQL
generation prompt from the `prompts/generate_sql.txt` template.

**Sprint 4 — LLM client:** `src/llm_client.py` provides a
provider-independent abstraction (OpenAI-compatible HTTP client or a
deterministic fake), configured via `.env` (`LLM_PROVIDER`,
`LLM_MODEL`, `LLM_API_KEY`, `LLM_BASE_URL`).

**Sprint 5 — SQL generation:** `src/sql_generator.py` builds the
generation prompt, calls the LLM client and normalizes the raw output
(strip markdown fences, trim, drop trailing semicolon) into a
structured `SQLGenerationResult`.

**Sprint 6 — SQL safety validator:** `src/sql_validator.py` enforces
read-only SQL: exactly one statement, no destructive or
schema-changing keywords, must start with `SELECT`/`WITH`/`EXPLAIN`.

**Sprint 7 — SQL executor:** `src/executor.py` runs validated SQL on a
read-only connection with row-limit enforcement and a query timeout,
returning a structured `ExecutionResult`.

**Sprint 8 — execution-aware refinement:** `src/refiner.py` uses the
database error as feedback — reflect on the cause, correct the SQL via
the LLM, retry with bounded attempts (Execute → Reflect → Correct →
Execute again).

**Sprint 9 — pipeline orchestrator:** `src/pipeline.py` wires
retrieval → generation → validation → execution → refinement into a
single `QueryMindPipeline().run(question) -> QueryMindResult`.

**Sprint 10 — query explanation:** `src/explainer.py` generates a
concise plain-language explanation of the final SQL, wired into
`QueryMindResult.explanation` (toggle via `ENABLE_EXPLANATION`). The
MVP pipeline from §27 is complete.

**Sprint 11 — FastAPI layer:** `app.py` exposes the pipeline over HTTP
(§22): `POST /query`, `GET /health`, `GET /schema`.

**Sprint 12 — evaluation:** `src/evaluation.py` +
`data/evaluation_questions.json` measure the pipeline against a
reference question set (§13–§14): execution success rate, execution
accuracy, first-pass vs refined accuracy, average refinement attempts.


## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # then set LLM_PROVIDER / LLM_MODEL / LLM_API_KEY
```

## Create the sample database

```bash
python create_db.py
```

## Inspect the semantic schema

```bash
python -m src.schema
```

## Try schema retrieval

```bash
python -m src.retrieval
```

## Preview the generation prompt

```bash
python -m src.prompts
```

## Check the LLM configuration

```bash
python -m src.llm_client
```

## Try SQL generation (no API key needed)

```bash
LLM_PROVIDER=fake python -m src.sql_generator
```

Use `LLM_PROVIDER=fake` to run without an API key.

## Run the full pipeline (no API key needed)

```bash
python -m src.pipeline
```

The output includes the generated SQL, the executed result and a
plain-language explanation.

## Run the API

```bash
uvicorn app:app --reload
```

Example:

```bash
curl -X POST http://localhost:8000/query \
  -H "Content-Type: application/json" \
  -d '{"question": "Which students own dogs?"}'
```

Other endpoints: `GET /health`, `GET /schema`. Interactive docs at
<http://localhost:8000/docs>. Without an API key, run the server with
`LLM_PROVIDER=fake` to try it end-to-end.

## Evaluate

`data/evaluation_questions.json` holds reference questions with a
canonical SQL answer and the expected result rows (§14 format: `id`,
`question`, `expected_sql`, `expected_result`, `difficulty`, `intent`)
— the four sample questions plus harder aggregation, grouping and
ordering cases.

Correctness is judged by comparing execution **results**, not SQL
strings: row order is ignored and logically equivalent queries count as
correct (§14).

```bash
python -m src.evaluation                     # configured provider
LLM_PROVIDER=fake python -m src.evaluation   # deterministic, no key
python -m src.evaluation --questions path/to/other.json
```

Reported metrics (§13):

- **Execution success rate** — share of questions whose SQL executes
- **Execution accuracy** — share whose results match the expected rows
- **First-pass accuracy** — share correct on the first attempt
- **Refined accuracy** — share correct only after refinement
- **Average refinement attempts** — mean refinement cycles per question

A test also re-validates the dataset itself: every `expected_sql` is
executed against `database/sample.db` and must reproduce
`expected_result`.

## Observability

The API emits one structured record per pipeline run with a request ID,
question, retrieved schema, generated and refined SQL, outcome, timing,
model and token usage. Configure it with `LOG_LEVEL` and `LOG_FORMAT`.
Treat logs as data-bearing output.

## Run tests

```bash
pytest
```

## Project structure

- `create_db.py` — creates `database/sample.db` (`students`, `pets`, `student_pets`)
- `src/schema.py` — SQLite metadata → semantic-enhanced schema
- `src/retrieval.py` — question → relevant schema context (scoring, value matching, FK expansion)
- `src/prompts.py` — renders `prompts/generate_sql.txt` into the generation prompt
- `src/llm_client.py` — provider-independent LLM abstraction (OpenAI-compatible + fake)
- `src/sql_generator.py` — prompt → LLM → normalized preliminary SQL
- `src/sql_validator.py` — read-only safety checks (single statement, no destructive keywords)
- `src/executor.py` — read-only execution with row cap and timeout
- `src/refiner.py` — error-driven SQL correction with bounded retries
- `src/pipeline.py` — full pipeline: question → QueryMindResult
- `src/explainer.py` — plain-language explanation of the final SQL
- `src/evaluation.py` — evaluation runner: success rate, accuracy, first-pass vs refined, refinement attempts
- `data/evaluation_questions.json` — reference question dataset (§14 format)
- `app.py` — FastAPI layer: `POST /query`, `GET /health`, `GET /schema`
- `src/config.py` — central settings from `.env` (database, sample-value caps, LLM, execution, refinement, explanation)
- `tests/` — pytest suite
