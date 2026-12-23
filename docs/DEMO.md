# Five-minute QueryMind demo

## 1. Show the offline workbench

Activate `.venv` and use the bundled Chinook database with a disposable history file.

```bash
demo_dir=$(mktemp -d)
DATABASE_PATH=database/Chinook_Sqlite.sqlite HISTORY_DATABASE_PATH="$demo_dir/history.sqlite" \
  LLM_PROVIDER=fake EMBEDDING_MODEL_DIR= ENABLE_EXPLANATION=false \
  python -m uvicorn app:app --host 127.0.0.1
```

Open the [workbench](http://127.0.0.1:8000/). Keep **Requested provider** on **Server default**. Select **List the available digital file types** and run it. The stock fake provider returns a single `1` using canned SQL. Open the inspector to show the executed SQL, actual provider and retrieval mode. Export CSV, refresh, and reopen the saved result from history. Restoration uses the stored response.

Ask “Which are the top three artists?” to show the **Units sold** and **Sales revenue** choices. The prompt uses no model call. Stop at the choices in the offline workbench. To show the actual Chinook track count from a deterministic query, run the scripted pipeline in a second terminal.

```bash
LLM_PROVIDER=fake EMBEDDING_MODEL_DIR= DATABASE_PATH=database/Chinook_Sqlite.sqlite python -m src.pipeline
```

## 2. Walk through verified Chinook answers

Use existing live evidence for an offline presentation. For a live demonstration, replace `EMBEDDING_MODEL_DIR=` in the launch command with `EMBEDDING_MODEL_DIR=.cache/querymind-minilm` after [preparing MiniLM](../README.md#optional-hybrid-retrieval), keep explanations disabled, and select one explicit provider on a previously verified free-only account. Run only the example needed for the demo. Stop on a quota error.

| Question | Expected Chinook result |
| --- | --- |
| How many tracks are there? | 3,503 |
| Which three genres have the most tracks? | Rock, Latin, Metal in that order. The counts are 1,297, 579, and 374 if included. |
| Which are the top three artists? | Clarification first. Choose **Units sold** for Iron Maiden (140), U2 (107), and Metallica (91), in that order. |

Batch 08A’s live Gemini result shows the genre ranking, Hybrid retrieval, and the inspector. The [desktop capture](../.cache/querymind-08a/screenshots/gemini-hybrid-1366.png) and [mobile capture](../.cache/querymind-08a/screenshots/gemini-hybrid-390.png) are local ignored files. The repository includes [a chart and inspector capture](screenshots/07b/bar-inspector-1366.png) from the offline fixture.

## 3. Close with the evaluation

The [saved benchmark](EVALUATION.md#results) separates executable SQL from correct answers. Full QueryMind answered 12 of 13 direct questions, used 68.5% fewer input tokens than complete schema, and clarified both ambiguity cases. One resumed answer included an extra column. The evaluation used one model and one trial per configuration on Chinook.
