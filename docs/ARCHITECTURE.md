# Current architecture

FastAPI builds one `QueryMindPipeline` and uses its extracted schema for `GET /schema`, which returns metadata without sample values. The pipeline uses the same SQLite path for introspection and execution. The shipped fixture is Chinook. The students-and-pets dataset supports regression tests.

`POST /query` retrieves schema by identifier and sample-value overlap, then adds immediate foreign-key neighbors. It renders a prompt for the generic HTTP client or fake provider. The executor checks the statement shape, opens SQLite read-only, enables `query_only` and disables trusted schema. SQLite authorizes ordinary tables in the main database and an explicit set of read-only functions. It denies writes, internal metadata, views, virtual tables, attachments, and unapproved functions. SQL and value size limits complement the row cap and execution deadline. The lexical check and SQLite authorizer cover SQLite execution without adding SQLGlot. An execution error can trigger reflection and correction, capped at two cycles. Successful SQL can receive a best-effort explanation. The response includes SQL, rows, columns, explanation, attempts, outcome, and `truncated`. Failed queries expose a sanitized error without echoing the question or rejected SQL. `GET /health` reports status without the filesystem path.

The `querymind` logger records the request ID, outcome, attempts, truncation, timings, and request-scoped model usage. It omits question text, schema values, SQL, provider bodies, and raw exceptions. Provider errors use fixed messages and HTTP status codes. Configure logging with `LOG_LEVEL` and `LOG_FORMAT`.

## Known limitations

Chinook has compound identifiers such as `InvoiceLine` and `UnitPrice`. The current lexical tokenizer does not split camel case, column-only matches can miss their parent table, and one-hop expansion can miss connecting paths. The query response omits retrieval scores. Successful results and explanations still contain intended data, and cloud prompts use retrieved schema samples. Review the provider-bound data policy before enabling cloud inference. Query output should remain local to the intended user.

Provider routing, semantic ranking, intent classification, rules, clarification, semantic review, and the browser interface are planned. See [roadmap](ROADMAP.md).
