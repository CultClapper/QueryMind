# Five-minute QueryMind demo

## 1. Show the offline workbench

Activate `.venv` and use the bundled Chinook database with a disposable history file.

```bash
demo_dir=$(mktemp -d)
DATABASE_PATH=database/Chinook_Sqlite.sqlite HISTORY_DATABASE_PATH="$demo_dir/history.sqlite" \
  LLM_PROVIDER=fake EMBEDDING_MODEL_DIR= ENABLE_EXPLANATION=false \
  python -m uvicorn app:app --host 127.0.0.1
```

Open the [workbench](http://127.0.0.1:8000/). Keep **Requested provider** on **Server default**. Enter **List track names.** and run it. The stock fake provider returns a single `1` using canned SQL. Open the inspector to show the executed SQL, actual provider and retrieval mode. Export CSV, refresh, and reopen the saved result from history. Restoration uses the stored response. Toggle history and the inspector to show the workspace reveal. The built-in digital-file-types example may find no context in BM25 mode.

Ask “Which are the top three artists?” to show the **Units sold** and **Sales revenue** choices. The prompt uses no model call. Stop at the choices in the offline workbench. To show the actual Chinook track count from a deterministic query, run the scripted pipeline in a second terminal.

```bash
LLM_PROVIDER=fake EMBEDDING_MODEL_DIR= DATABASE_PATH=database/Chinook_Sqlite.sqlite python -m src.pipeline
```

## 2. Walk through verified Chinook answers

Use existing live evidence for an offline presentation. For a live demonstration, replace `EMBEDDING_MODEL_DIR=` in the launch command with `EMBEDDING_MODEL_DIR=.cache/querymind-minilm` after [preparing MiniLM](../README.md#optional-hybrid-retrieval), keep explanations disabled, and select one explicit provider on a previously verified free-only account. Run only the example needed for the demo. Stop on a quota error.

| Question | Expected Chinook result |
| --- | --- |
| List songs titled Iron Maiden. | Five tracks titled Iron Maiden. |
| How many tracks are there? | 3,503. |
| How many songs does Metallica have? | 112 from the credited artist through Album to Track. |
| List songs by ACDC. | The same 18 songs as AC/DC. The Hybrid inspector shows value evidence and the join path. |
| List songs by Prince. | A genuine empty result for the credited artist in this fixture. |
| Which three genres have the most tracks? | Rock, Latin, Metal in that order. The counts are 1,297, 579, and 374 if included. |
| Which are the top three artists? | Clarification first. Choose **Units sold** for Iron Maiden (140), U2 (107), and Metallica (91), in that order. |

For the chart and inspector, use the tracked [offline capture](screenshots/07b/bar-inspector-1366.png) and the [saved live regression](EVALUATION.md#batch-09i-focused-live-regression). The inspector shows the retrieval mode, selected tables, and key paths. Pick one or two examples for the live portion.

## 3. Show deterministic semantic repair and read-only enforcement

This script first returns incomplete normalization for the ACDC query. The semantic check asks for one correction. The corrected query returns the 18 reference tracks. The final statement demonstrates rejection of a write-shaped query.

```bash
LLM_PROVIDER=fake EMBEDDING_MODEL_DIR=.cache/querymind-minilm python - <<'PY'
from src.config import CHINOOK_PATH
from src.executor import SQLExecutor
from src.llm_client import FakeLLMClient
from src.pipeline import QueryMindPipeline
from src.sql_validator import UnsafeQueryError

executor = SQLExecutor(CHINOOK_PATH)
join = "SELECT t.Name FROM Track t JOIN Album a USING (AlbumId) JOIN Artist r USING (ArtistId) "
client = FakeLLMClient([
    join + "WHERE lower(r.Name) = 'acdc'",
    join + "WHERE replace(lower(r.Name), '/', '') = 'acdc'",
])
pipeline = QueryMindPipeline(client=client, executor=executor, enable_explanation=False)
result = pipeline.run("List songs by ACDC.")
assert result.success and len(result.rows) == 18
print(result.retrieval.mode, result.review.status, result.review.issues, len(result.rows))

try:
    executor.execute("DELETE FROM Track WHERE 0")
except UnsafeQueryError:
    print("Write rejected")
else:
    raise AssertionError("Expected read-only policy rejection")
PY
```

Prepare MiniLM first using the [README instructions](../README.md#optional-hybrid-retrieval). If it is unavailable, set `EMBEDDING_MODEL_DIR=` to run the same scripted repair with BM25. A live provider may generate correct SQL immediately, trigger refinement, or fail. Use the scripted example when demonstrating repair is essential.

## 4. Close with the evaluation

The [historical benchmark](EVALUATION.md#results) separates executable SQL from correct answers. Full QueryMind scored 12 of 13 direct questions under those settings. [Batch 09G and 09I](EVALUATION.md#interpreting-the-final-evidence) are separate live evaluations. The 09I figures describe a five-question focused retest per provider. The scripted demo exercises the pipeline and does not measure provider accuracy.
