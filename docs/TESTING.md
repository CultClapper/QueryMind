# Testing

From the activated `.venv` at the repository root:

```bash
python -m pip check
verify_dir=$(mktemp -d)
LLM_PROVIDER=fake EMBEDDING_MODEL_DIR= HISTORY_DATABASE_PATH="$verify_dir/history.sqlite" python -m pytest -p no:cacheprovider -q
node tests/frontend_analytics.cjs
node tests/frontend_csv.cjs
LLM_PROVIDER=fake EMBEDDING_MODEL_DIR= python -m src.pipeline
```

The Chinook tests verify the fixture digest, SQLite integrity, foreign keys, metadata, a representative retrieval, a read-only query, and HTTP response compatibility. Use Node.js 18 or newer for frontend tests. The [demo guide](DEMO.md) covers the smoke walkthrough. The security tests cover joins, CTEs and subqueries, literal and comment handling, denial of writes and unauthorized reads, timeouts, correction reauthorization, API truncation, sanitized errors, and overlapping requests. Fake-provider execution success measures plumbing. Assess SQL answer quality with a verified reference set and real generation.

## Chinook fixture

`database/Chinook_Sqlite.sqlite` is the unmodified binary from the [official Chinook v1.4.5 release](https://github.com/lerocha/chinook-database/releases/tag/v1.4.5), tag commit `4a944a942426e1f3263fe539155fb7ef92b04b4a`. The [upstream MIT notice](../database/LICENSE-Chinook.md) accompanies it. A checkout supplies the fixture without a setup-time network download.

```bash
printf '%s\n' 'bdf635be69850bd3be09c9a2dbeef7ddfb80036bd3ef3381383cd03b61e4a61a  database/Chinook_Sqlite.sqlite' | sha256sum -c -
python -m pytest -q tests/test_chinook.py
```

To recover a missing fixture, download the [exact release asset](https://github.com/lerocha/chinook-database/releases/download/v1.4.5/Chinook_Sqlite.sqlite) to a temporary path, verify the same SHA-256 against that path, then copy into the missing destination. Review unexpected contents before replacing any database.

## Legacy regression

`data/evaluation_questions.json` contains the eight students-and-pets regression questions. The default app uses Chinook. To exercise the legacy evaluation CLI, choose a new path and explicitly pair the database and question file:

```bash
fixture_dir="$(mktemp -d)"
python create_db.py "$fixture_dir/sample.db"
DATABASE_PATH="$fixture_dir/sample.db" LLM_PROVIDER=fake \
  python -m src.evaluation --questions data/evaluation_questions.json
```

For future Chinook evaluations, supply an explicitly matched dataset with `--questions`. Review reference results independently and define order, ties, and truncation behavior before scoring.

The [Batch 08B research benchmark](EVALUATION.md) has a pinned Chinook question set, independent reference checks, a four-configuration runner, and a raw trace. Its ordered, tolerance-aware scoring and ambiguity trials are specific to Chinook.

## Cloud smoke test

After confirming the provider account and selected model are free-tier eligible, put keys in the ignored `.env`. Use `ENABLE_EXPLANATION=false` for a one-completion first-pass smoke test. With Uvicorn on loopback, send the three questions below to each explicit provider. Verify the answer against the pinned fixture, check that all calls used the selected provider with fallback disabled, and record the returned model, latency, and reported input and output tokens.

| Query type | Question | Expected answer |
| --- | --- | --- |
| Retrieval | What is the title of the album with AlbumId 1? | For Those About To Rock We Salute You |
| Aggregation | How many tracks are there? | 3503 |
| JOIN | What is the artist name for the album with AlbumId 1? | AC/DC |

```bash
for provider in groq gemini; do
  for question in \
    'What is the title of the album with AlbumId 1?' \
    'How many tracks are there?' \
    'What is the artist name for the album with AlbumId 1?'; do
    curl -fsS http://127.0.0.1:8000/query \
      -H 'Content-Type: application/json' \
      -d "{\"question\":\"$question\",\"provider\":\"$provider\"}"
  done
done
```

Regression tests mock cloud HTTP and need no keys or paid services.

## Optional CPU semantic retrieval

Follow [hybrid setup](../README.md#optional-hybrid-retrieval). Offline tests use deterministic embeddings to verify semantic ranking, fusion, and schema-cache reuse without requiring model files. The live retrieval smoke test adds two questions to the earlier Gemini baseline:

- **List the available digital file types.** Compare the unordered names against `SELECT Name FROM MediaType`. MiniLM selected `MediaType` without keyword evidence.
- **How many distinct performers occur in listening collections?** Compare the distinct artist count across `Album`, `Track`, `PlaylistTrack`, and `Playlist`. Check that the returned FK path connects `Artist` and `Playlist`.

For comparison, disable explanations and record end-to-end latency and provider-reported prompt and completion tokens. Single cloud timings include network variation.


## Intent and guidance verification

`data/intent_training.json` has 12 examples per class. `data/intent_holdout.json` has five separate examples per class and is loaded only for evaluation. Keep the final Text-to-SQL benchmark and the live comparison questions out of classifier training.

Run `python -m pytest -q tests/test_intent.py` for held-out accuracy, advisory handling, mixed rules, and generation-call counts. For paired cloud comparisons, use the same retriever, explicit provider, and SQL reference answers, and toggle the pipeline's `enable_guidance` constructor option. Disable explanations to measure generation and execution without the explanation call.


## Semantic correction and clarification verification

Run `python -m pytest -q tests/test_semantic.py` for a flagged executable query, the no-review path, authorization of revised SQL, and a budget shared across execution and semantic failures. The API test confirms that an ambiguous request, an invalid choice, and a choice for an unambiguous question use no LLM calls.

For a stateless clarification smoke test, send `{"question":"Which are the top three artists?","provider":"gemini"}`. Resubmit the same question and provider with `"clarification_choice":"units_sold"`. Compare the artist names in rank order with a fixture query that sums `InvoiceLine.Quantity` through `Track` and `Album` per artist. Record latency, actual provider calls and tokens, and the review outcome. A seeded, executable `SELECT Name FROM Track` for a track-count question can exercise live correction without depending on the model to generate an incorrect answer.

## Browser workbench

Start FastAPI with the fake provider and open `http://127.0.0.1:8000/`. For stock BM25, enter “List track names.” to verify the canned result. Check the initial workspace, keyboard focus and navigation, both pane toggles, and provider selection. Submit an independent question and verify the result is under its own heading and that reported provider and retrieval details match the response. Fake mode uses canned SQL. Use a deterministic fake fixture with a small row cap to verify empty results, truncation, and literal rendering of markup. Exercise an HTTP failure and check that the page shows a fixed message.

Submit “Which are the top three artists?” and check that it asks for a sales measure. Verify that selecting a choice sends the original question and provider selection with the option ID, even if the composer provider has since changed. During a request, repeated submission should produce only one POST. Check 1366×768, 1920×1080, and a narrow viewport, including keyboard access to horizontally scrolling tables and panels.

Repeat in Chromium and Firefox. Verify the database filename, example prefilling without submission, actual provider and retrieval metadata, compact clarification options, and the default collapsed table for a complete metric row. Check that highlighted SQL can be copied verbatim. On mobile, open history, navigate with the keyboard, and verify that opening a saved result closes history, marks the selection, and focuses the result heading. Check keyboard focus and run axe on representative workspace and dialog states. In the reveal check, observe intermediate frames and all four settled states at desktop widths. Verify that panel content stays stationary, controls remain usable, and rapid reversals, stacked layouts, and reduced motion behave as expected.

For live screenshots, start the optional MiniLM setup with a temporary history database, choose an explicit free-tier provider already configured in `.env`, and disable explanations. Verify that the result reports Hybrid and compare it against the pinned fixture before capturing desktop and mobile from the same result.

## Analytics and inspector

Run `node tests/frontend_analytics.cjs` with Node.js 18 or newer for deterministic chart selection tests. Node is a test-only requirement. The FastAPI serving test checks the analytics, inspector, and Chart.js assets with the existing workbench files.

In the browser, compare metric values and chart labels and points with the associated result table. Check a categorical result, an irregular date series, unsupported rows, and a truncated result. Submit multiple queries and confirm each chart stays with its own question. Open the inspector and switch between completed, pending, clarification, and failed queries. Compare the retrieved schema, intent, guidance, review, and provider call details with the corresponding API response. Verify keyboard disclosure controls and table focus at desktop and narrow widths.

## History and CSV

Run `python -m pytest -q tests/test_history.py` using the repository virtual environment. The tests write only to temporary databases. Run `node --test tests/frontend_*.cjs` for the chart and CSV tests.

For browser verification, point `HISTORY_DATABASE_PATH` at a temporary file and run FastAPI on loopback with a deterministic fake provider. Submit a chartable result, restart the server, and reopen the result from the sidebar. Confirm that its chart, table, and inspector match the original response and that reopening sends no `POST /query`. Test individual deletion, cancel and confirm clear-all, unavailable history, and recovery after failed deletion. Verify the mobile sidebar and keyboard focus in the confirmation dialog. Download CSV from a complete and a truncated result and compare the downloaded bytes, headers, row count, and filename with the corresponding result.


## Final regression evidence

The full offline suite includes `tests/test_live_regression_corrections.py`, which replays the three captured 09G SQL failures with scripted responses and compares the repaired results with independent references. The [evaluation summary](EVALUATION.md#interpreting-the-final-evidence) separates this coverage from live generation. Reproduce saved comparisons without provider requests:

```bash
python -m research.report_09g research/chinook_09g_results.jsonl
python -m research.report_09g research/chinook_09i_results.jsonl
```
