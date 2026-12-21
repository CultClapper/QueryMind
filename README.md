# QueryMind

QueryMind is a local academic Text-to-SQL prototype. The current FastAPI backend retrieves Chinook SQLite schema context, generates SQL through a configurable client, executes validated queries read-only, and can explain the final SQL. Provider routing and hybrid schema retrieval are available. The browser workbench supports independent queries, provider selection, clarification, result tables, automatic charts, and a technical inspector.

## Linux setup

From the repository root, use Python 3.12, its `venv` module, and SQLite 3.37 or later.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
LLM_PROVIDER=fake python -m uvicorn app:app --host 127.0.0.1
```

The checkout includes the pinned Chinook database. See [fixture provenance and verification](docs/TESTING.md#chinook-fixture). Fake mode returns canned output and needs no API key. Run `python -m src.pipeline` for a scripted Chinook demo that counts tracks.

Open the [query workbench](http://127.0.0.1:8000/) to submit questions, or use [Swagger](http://127.0.0.1:8000/docs) and the HTTP API. The fake provider uses canned SQL. Use the scripted demo or the documented live smoke query to verify the actual track count.

```bash
curl -fsS http://127.0.0.1:8000/query \
  -H 'Content-Type: application/json' \
  -d '{"question":"How many tracks are there?"}'
```

The server also exposes `GET /health` and `GET /schema`. For local overrides, create `.env` using [.env.example](.env.example) if it does not already exist. Keep the server bound to loopback. For Groq, Gemini, automatic fallback, and free-tier setup, see [Cloud providers](docs/ARCHITECTURE.md#cloud-providers).

Optional CPU semantic retrieval uses a local MiniLM model. See [model setup and verification](docs/TESTING.md#optional-cpu-semantic-retrieval). The standard setup uses BM25 without model downloads.

## Project reference

- [Requirements and IEEE research reference](docs/REQUIREMENTS.md)
- [Interface design](docs/DESIGN.md)
- [Current architecture and observability](docs/ARCHITECTURE.md)
- [Development roadmap](docs/ROADMAP.md)
- [Testing and legacy regression setup](docs/TESTING.md)
- [Batch handoff](docs/HANDOFF.md)
