# QueryMind handoff

Status on 2026-12-16. Batch 01 was approved and completed. Batch 02 was approved and committed as `dffbab3`.

- The official Chinook v1.4.5 fixture is the application default. Digest, SQLite integrity, foreign-key integrity, and 11 expected tables were verified. The scripted query and the injected fake-client HTTP integration test both returned 3,503 tracks.
- The full suite passed **169 tests** in 2.04 seconds, up from 164 in Batch 00. The same two Starlette/AnyIO test-client deprecation warnings remain. `pip check` and an offline requirements dry run passed in the existing Python 3.12.3 `.venv`. A fresh dependency install was outside this verification.
- Live loopback Uvicorn returned 200 for health, schema, Swagger, and query, and 422 for an empty request body object. The default fake returned canned `SELECT 1`. No live cloud quality or quota tests were run.
- The eight reference questions still run against an isolated students-and-pets fixture. The regression generator requires an explicit, unused path. The benchmark CLI requires an explicit matching dataset.
- Batch 00's logging implementation and tests were verified independently and committed separately from the Chinook integration. Batch 02 replaces the shared usage tracker and removes raw request and provider data from logs.
- The ignore rules, pinned release asset, and upstream MIT notice are tracked. The existing ignored sample database and second virtual environment were preserved.

## Batch 02 verification

- **195 tests passed** in the existing Python 3.12 environment and in a fresh temporary virtual environment installed from public PyPI, up from the 169-test Batch 01 baseline. Both environments passed `pip check`. Test-client deprecation warnings remain.
- Loopback smoke confirmed status-only health, Chinook metadata without sampled values, the query truncation field, and sanitized HTTP 422 responses.
- SQLite now authorizes every candidate, including both allowed correction attempts. The API omits rejected SQL and raw errors. Provider tests used fakes or mocked HTTP. Batch 03 implements the provider-bound sample allowlist.

## Batch 03 verification

- Offline verification was accepted. Batch 03 was approved. Both providers passed live verification.
- **214 tests passed** in the existing `.venv`, up from 195. The same two test-client warnings remain. `pip check` passed without dependency changes.
- Mocked API tests verified explicit and automatic routing, sanitized failures, restricted cloud samples, retry and correction counts, and a Chinook result of 3,503 tracks. The mocked two-call Gemini path reported 62 prompt and 16 completion tokens.
- Live smoke test on 2026-12-16 used the confirmed free-only accounts and the six [documented Chinook requests](TESTING.md#cloud-smoke-test). Both explicit routes stayed on the selected provider, with no fallback.
- Gemini returned the correct album title, track count, and artist using `gemini-3.5-flash-lite`. It completed each query in one HTTP and one SQL attempt. End-to-end latency and reported input/output tokens were 1.63 s and 449/10 for retrieval, 6.19 s and 241/5 for aggregation, and 5.82 s and 506/37 for the join. Total reported usage was 1,196 input and 52 output tokens.
- All three Groq requests returned the sanitized authentication failure. They took 89–99 ms end to end, executed no SQL, and reported no token usage. A separate read-only Groq model catalog request returned HTTP 403 without an invalid-key classification. A follow-up identified Cloudflare error 1010. With the same key and catalog endpoint, urllib's default User-Agent returned HTTP 403 and the truthful `QueryMind/0.1.0` identifier returned HTTP 200 with the configured model listed.
- The Groq-only header fix passed all three live questions with `openai/gpt-oss-20b`, with one HTTP and one SQL attempt per question. End-to-end latency and input/output tokens were 533 ms and 494/30 for retrieval, 459 ms and 301/27 for aggregation, and 533 ms and 544/53 for the join.
- Automatic fallback was reverified with mocked quota, timeout, network, and service failures. The full suite passed **214 tests** with the two existing deprecation warnings. Gemini's headers were unchanged and no live Gemini requests were repeated.
