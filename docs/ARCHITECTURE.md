# Current architecture

FastAPI builds one `QueryMindPipeline` and uses its extracted schema for `GET /schema`, which returns metadata without sample values. The pipeline uses the same SQLite path for introspection and execution. The shipped fixture is Chinook. The students-and-pets dataset supports regression tests.

`POST /query` retrieves schema by identifier and sample-value overlap, then adds immediate foreign-key neighbors. It renders a prompt for the selected provider or offline fake. The executor checks the statement shape, opens SQLite read-only, enables `query_only` and disables trusted schema. SQLite authorizes ordinary tables in the main database and an explicit set of read-only functions. It denies writes, internal metadata, views, virtual tables, attachments, and unapproved functions. SQL and value size limits complement the row cap and execution deadline. The lexical check and SQLite authorizer cover SQLite execution without adding SQLGlot. An execution error can trigger reflection and correction, capped at two cycles. Successful SQL can receive a best-effort explanation. The response includes SQL, rows, columns, explanation, attempts, outcome, and `truncated`. Failed queries expose a sanitized error without echoing the question or rejected SQL. `GET /health` reports status without the filesystem path.

The `querymind` logger records the request ID, outcome, attempts, truncation, timings, and request-scoped model usage. It omits question text, schema values, SQL, provider bodies, and raw exceptions. Provider errors use fixed messages and HTTP status codes. The client does not follow redirects. Configure logging with `LOG_LEVEL` and `LOG_FORMAT`.

## Known limitations

Chinook has compound identifiers such as `InvoiceLine` and `UnitPrice`. The current lexical tokenizer does not split camel case, column-only matches can miss their parent table, and one-hop expansion can miss connecting paths. The query response omits retrieval scores. Successful results and explanations still contain intended data, and cloud prompts include the user’s question and retrieved schema with only exact allowlisted public sample labels. Query output should remain local to the intended user.

Semantic ranking, intent classification, rules, clarification, semantic review, and the browser interface are planned. See [roadmap](ROADMAP.md).

## Cloud providers

The default remains `fake`. Set `LLM_PROVIDER=auto`, `groq`, or `gemini` in the ignored `.env`, or select one of those modes or `fake` using the optional `provider` field on `POST /query`. Explicit selections stay with that provider. The existing `openai_compatible` environment mode still accepts `LLM_BASE_URL`, `LLM_MODEL`, and `LLM_API_KEY`.

Groq and Gemini use the same redirect-disabled HTTPS transport with separate credentials. Groq requests identify the application with `User-Agent: QueryMind/0.1.0` because the default urllib identifier triggered Cloudflare HTTP 403/1010. The defaults are `openai/gpt-oss-20b` and `gemini-3.5-flash-lite`; set `GROQ_MODEL` or `GEMINI_MODEL` only after confirming free-tier access. Groq documents free-plan quotas for the default model. Gemini lists free standard text input and output for its default model. Project quotas and availability vary. Use a Groq Free organization and a billing-disabled Gemini project. API keys alone do not identify the billing tier to the application. [Groq compatibility](https://console.groq.com/docs/openai) · [Groq free-plan quotas](https://console.groq.com/docs/rate-limits) · [Gemini compatibility](https://aistudio.google.com/docs/openai) · [Gemini pricing](https://aistudio.google.com/docs/pricing#gemini-3.5-flash-lite) · [Gemini billing](https://aistudio.google.com/docs/billing)

Managed clients retry network failures, timeouts, or HTTP 5xx once per completion. Auto starts with Groq and uses Gemini after those failures persist or Groq returns HTTP 429. Gemini remains selected for the rest of that query. Authentication, missing configuration, invalid requests, and malformed responses fail without fallback. HTTP retries leave the two SQL correction attempts unchanged.

The prompt sample allowlist contains exact pinned `Genre.Name` and `MediaType.Name` labels. Customer samples, arbitrary catalog text, and result rows stay out of cloud prompts. Questions and SQL used during correction or explanation still leave the machine in cloud mode.

The API exposes `model_usage` and the structured logs include the same metrics under `token_usage`. These fields record logical completion calls, wall time, provider attempts and latency, reported model and tokens, error categories, and whether fallback was used. Individual call token fields are null if the provider did not report them. Fake counts are estimates. The application's aggregate token counts cover reported completions only.
