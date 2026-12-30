# QueryMind

QueryMind is a local academic Text-to-SQL prototype for the bundled Chinook SQLite database. FastAPI retrieves schema context, generates SQL through a configurable provider, and executes validated queries read-only. The browser workbench includes clarification, tables and charts, a technical inspector, saved history, and CSV export.

## Linux setup

Use Python 3.12 with SQLite 3.37 or later. From the repository root:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
demo_dir=$(mktemp -d)
LLM_PROVIDER=fake EMBEDDING_MODEL_DIR= HISTORY_DATABASE_PATH="$demo_dir/history.sqlite" \
  python -m uvicorn app:app --host 127.0.0.1
```

Open the [workbench](http://127.0.0.1:8000/) or [API docs](http://127.0.0.1:8000/docs). The stock fake provider supplies canned `SELECT 1` and requires no key. Enter “List track names.” to verify the offline request path. A question that asks for a count can trigger semantic review and fail with the stock fake. Run `LLM_PROVIDER=fake EMBEDDING_MODEL_DIR= python -m src.pipeline` for the scripted Chinook count, which returns 3,503. The [demo guide](docs/DEMO.md) includes scripted refinement and verified Chinook answers.

## Configuration

Copy [.env.example](.env.example) to `.env` if you need local overrides and the file does not exist. Keep keys in this ignored file and bind the server to loopback. Exported variables take precedence over `.env`. Restart Uvicorn after changing settings.

| Setting | Default and purpose |
| --- | --- |
| `DATABASE_PATH` | Bundled Chinook SQLite file. The query database opens read-only. |
| `HISTORY_DATABASE_PATH` | `database/query-history.sqlite`. Use a different file in a writable directory, preferably temporary for demonstrations. |
| `LLM_PROVIDER` | `fake`. Use `groq`, `gemini`, or `auto` for cloud generation. Auto starts with Groq and falls back to Gemini on eligible errors. |
| `GROQ_API_KEY`, `GEMINI_API_KEY` | Required for the corresponding cloud provider. Confirm the configured model and account are free-tier eligible first. Use a Groq Free organization and a billing-disabled Gemini project. |
| `EMBEDDING_MODEL_DIR` | Empty for BM25. Set it to the prepared directory below for Hybrid. |
| `ENABLE_EXPLANATION` | `true`. Use `false` to skip the explanation completion. |

The [architecture](docs/ARCHITECTURE.md#cloud-providers) describes routing, data sent to providers, and model usage. [History and CSV behavior](docs/ARCHITECTURE.md#local-history-and-csv) includes storage and export limits.

## Optional hybrid retrieval

Install the pinned CPU runtime and fetch the local [quantized MiniLM files](https://huggingface.co/Xenova/all-MiniLM-L6-v2/tree/751bff37182d3f1213fa05d7196b954e230abad9). The app verifies both file digests before loading. Local inference needs no network or GPU.

```bash
python -m pip install onnxruntime==1.23.2 tokenizers==0.22.2
model_dir=.cache/querymind-minilm
mkdir -p "$model_dir"
model_url=https://huggingface.co/Xenova/all-MiniLM-L6-v2/resolve/751bff37182d3f1213fa05d7196b954e230abad9
curl -fsSL "$model_url/tokenizer.json" -o "$model_dir/tokenizer.json"
curl -fsSL "$model_url/onnx/model_uint8.onnx" -o "$model_dir/model_uint8.onnx"
LLM_PROVIDER=fake EMBEDDING_MODEL_DIR="$model_dir" python -m uvicorn app:app --host 127.0.0.1
```

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Startup fails | Verify the configured database file and run `python -c 'import sqlite3; print(sqlite3.sqlite_version)'`. Check [fixture integrity](docs/TESTING.md#chinook-fixture). For MiniLM, check both pinned files and runtime packages in the active `.venv`. Launch with `EMBEDDING_MODEL_DIR=` to use BM25 even when `.env` sets a model directory. |
| Result is `1` | Check the actual provider. This is the expected stock fake result. |
| Cloud authentication or quota error | Check the selected provider, project key, model, and free quota. Use the offline demo if quota is exhausted. |
| History unavailable | Open the app at its loopback address. Check that the history directory is writable and the history path does not resolve to the query database. |

## Project reference

- [Approved requirements and G-SQL traceability](docs/REQUIREMENTS.md)
- [Architecture](docs/ARCHITECTURE.md) and [interface design](docs/DESIGN.md)
- [Verification commands](docs/TESTING.md) and [evaluation evidence and limitations](docs/EVALUATION.md#interpreting-the-final-evidence)
- [Roadmap](docs/ROADMAP.md) and [handoff](docs/HANDOFF.md)
