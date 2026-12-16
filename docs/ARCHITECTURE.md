# Current architecture

FastAPI builds one `QueryMindPipeline` and uses its extracted schema for `GET /schema`. The pipeline uses the same SQLite path for introspection and execution. The shipped fixture is Chinook. The students-and-pets dataset supports regression tests.

`POST /query` retrieves schema by identifier and sample-value overlap, then adds immediate foreign-key neighbors. It renders a prompt for the generic HTTP client or fake provider. The executor checks SQL, opens SQLite read-only, enables `query_only`, and caps rows and execution time. An execution error can trigger reflection and correction, capped at two cycles. Successful SQL can receive a best-effort explanation. The response includes SQL, rows, columns, explanation, attempts, and outcome.

The `querymind` logger emits a structured record per query with the request ID, question, retrieved tables and columns, generated and refined SQL, validation and refinement outcomes, model, latency, stage timings, and token usage. Use `LOG_LEVEL` and `LOG_FORMAT` to configure it. Treat the logs and provider prompts as data-bearing outputs.

## Known limitations

Chinook has compound identifiers such as `InvoiceLine` and `UnitPrice`. The current lexical tokenizer does not split camel case, column-only matches can miss their parent table, and one-hop expansion can miss connecting paths. The schema response exposes sampled values, the query response omits retrieval scores and truncation, and error/log payloads need sanitization. The shared usage tracker can misattribute overlapping calls and retain call records across requests.

Provider routing, semantic ranking, intent classification, rules, clarification, semantic review, and the browser interface are planned. See [roadmap](ROADMAP.md).
