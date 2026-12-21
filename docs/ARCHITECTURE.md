# Current architecture

FastAPI builds one `QueryMindPipeline` and uses its extracted schema for `GET /schema`, which returns metadata without sample values. The pipeline uses the same SQLite path for introspection and execution. The shipped fixture is Chinook. The students-and-pets dataset supports regression tests.

`POST /query` ranks schema with BM25 over identifiers, columns, and synonyms, with local sample matches as additional evidence. When configured, CPU MiniLM adds a cosine ranking and reciprocal rank fusion combines the two rankings. Bounded shortest paths add foreign-key bridges only between selected tables. It renders a prompt for the selected provider or offline fake. The executor checks the statement shape, opens SQLite read-only, enables `query_only` and disables trusted schema. SQLite authorizes ordinary tables in the main database and an explicit set of read-only functions. It denies writes, internal metadata, views, virtual tables, attachments, and unapproved functions. SQL and value size limits complement the row cap and execution deadline. The lexical check and SQLite authorizer cover SQLite execution without adding SQLGlot. Execution errors and flagged semantic mismatches share a budget of at most two SQL corrections. Every candidate goes through the same read-only checks. Successful SQL can receive a best-effort explanation. The response includes SQL, rows, columns, explanation, attempts, outcome, and `truncated`. Failed queries expose a sanitized error without echoing the question or rejected SQL. `GET /health` reports status without the filesystem path.

The `querymind` logger records the request ID, outcome, attempts, truncation, timings, and request-scoped model usage. It omits question text, schema values, SQL, provider bodies, and raw exceptions. Provider errors use fixed messages and HTTP status codes. The client does not follow redirects. Configure logging with `LOG_LEVEL` and `LOG_FORMAT`.

## Browser workbench

FastAPI serves the HTML entry point on `GET /` and local assets on `/assets`. A standalone vanilla JavaScript client posts to the existing query endpoint. Omitting the provider field uses the server default. Clarification retains the original question and provider with the corresponding entry and resends them with the selected option ID. The browser owns only the page session, so reloading clears the visible queries. Submission is gated while the request is pending. API strings are inserted as text, and HTTP error responses display fixed messages. The inspector displays the selected question's reported execution details.

## Known limitations

The Chinook catalog enriches extracted metadata with descriptions, synonyms, and business definitions. Compound identifiers are split for ranking, and distinctive column matches support their parent table. The retriever selects at most four seed tables and eight tables total, with at most five foreign-key hops per path. It keeps key columns at both ends of included relationships. Schema embeddings are built lazily and cached in memory per pipeline. Question embeddings are processed locally and discarded after retrieval.

The response's `retrieval` contains the selected schema, BM25 evidence scores, cosine scores where admitted, reciprocal rank fusion scores, selection reasons, and FK paths. Bridges have a zero fused score and an explicit reason. Scores are ranking signals. API traces omit sample values and matched values. Cloud prompts contain the compact selected context under the existing sample allowlist.

Semantic similarity is thresholded and can miss relevant paraphrases or admit an unrelated table. The join search can leave selected entities disconnected when the hop or table budget is reached. Table and column identifiers still describe the active database. Keep the service local to the intended user.

## Intent and SQL guidance

A CPU scikit-learn pipeline fits unigram and bigram TF-IDF with logistic regression once per process using the balanced local training corpus. `POST /query` exposes the leading intent, its model probability, the advisory flag, and the applied guidance. Predictions with no known terms, probability below 0.45, or a lead below 0.12 over the next class are advisory. These are heuristic thresholds and the probabilities are uncalibrated.

G-SQL-inspired hints can combine grouping, ranking, and comparison signals when they occur in the same question. Hints use existing schema business definitions and FK context. Independent wording can supply hints even when the classifier is uncertain. Guidance is inserted into the existing generation prompt, and every generated query goes through the existing read-only checks.

## Semantic checks and clarification

The pipeline checks an executed result for focused contradictions, including missing count or average operators, a single overall aggregate where groups were requested, or an incorrect top-N result shape. It also checks for receipt-level revenue in selected line-item questions. The checks ignore SQL comments and string literals for operator matching. They are heuristic and do not prove that a query answered the question.

A flagged candidate triggers one model review-and-revision call per semantic correction. Execution errors keep the existing reflection and correction flow. Both paths consume the same two-revision budget, and each successfully executed revision is checked again. The API exposes `review.status`, the check count, issue codes, and correction types. If a flagged answer remains unresolved, the response omits its SQL and rows.

For known material ambiguities, such as whether to rank artists by units sold or revenue, the API returns `clarification.prompt` and option IDs and labels. It does so before generation or execution. The client can resubmit the original question with `clarification_choice` set to one of the returned IDs. Choices are recomputed and validated on each request. No conversation state is stored, and unrecognized ambiguities still require users to be explicit.

## Cloud providers

The default remains `fake`. Set `LLM_PROVIDER=auto`, `groq`, or `gemini` in the ignored `.env`, or select one of those modes or `fake` using the optional `provider` field on `POST /query`. Explicit selections stay with that provider. The existing `openai_compatible` environment mode still accepts `LLM_BASE_URL`, `LLM_MODEL`, and `LLM_API_KEY`.

Groq and Gemini use the same redirect-disabled HTTPS transport with separate credentials. Groq requests identify the application with `User-Agent: QueryMind/0.1.0` because the default urllib identifier triggered Cloudflare HTTP 403/1010. The defaults are `openai/gpt-oss-20b` and `gemini-3.5-flash-lite`; set `GROQ_MODEL` or `GEMINI_MODEL` only after confirming free-tier access. Groq documents free-plan quotas for the default model. Gemini lists free standard text input and output for its default model. Project quotas and availability vary. Use a Groq Free organization and a billing-disabled Gemini project. API keys alone do not identify the billing tier to the application. [Groq compatibility](https://console.groq.com/docs/openai) · [Groq free-plan quotas](https://console.groq.com/docs/rate-limits) · [Gemini compatibility](https://aistudio.google.com/docs/openai) · [Gemini pricing](https://aistudio.google.com/docs/pricing#gemini-3.5-flash-lite) · [Gemini billing](https://aistudio.google.com/docs/billing)

Managed clients retry network failures, timeouts, or HTTP 5xx once per completion. Auto starts with Groq and uses Gemini after those failures persist or Groq returns HTTP 429. Gemini remains selected for the rest of that query. Authentication, missing configuration, invalid requests, and malformed responses fail without fallback. HTTP retries leave the two SQL correction attempts unchanged.

The prompt sample allowlist contains exact pinned `Genre.Name` and `MediaType.Name` labels. Customer samples, arbitrary catalog text, and result rows stay out of cloud prompts. Questions and SQL used during correction or explanation still leave the machine in cloud mode.

The API exposes `model_usage` and the structured logs include the same metrics under `token_usage`. These fields record logical completion calls, wall time, provider attempts and latency, reported model and tokens, error categories, and whether fallback was used. Individual call token fields are null if the provider did not report them. Fake counts are estimates. The application's aggregate token counts cover reported completions only.
