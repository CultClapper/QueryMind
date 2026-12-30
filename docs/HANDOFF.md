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

## Batch 04 verification

Batch 04 was approved after offline and live verification.

- **220 tests passed**, up from 214, with one test-client deprecation warning in the installed environment. `pip check` passed. The suite covers compound identifiers, column-to-table scores, keyword and semantic retrieval, fusion, synonyms, irrelevant questions, join-path limits, cache reuse, and API sample-value privacy.
- Gemini answered all five live Chinook questions correctly on the confirmed free-only project, with one provider call and one SQL attempt each. The first three match Batch 03's reference questions.

| Case | Batch 03 latency | Batch 04 latency | Batch 03 input/output | Batch 04 input/output |
| --- | ---: | ---: | ---: | ---: |
| Retrieval | 1,634 ms | 1,242 ms | 449 / 10 | 128 / 10 |
| Aggregation | 6,190 ms | 805 ms | 241 / 5 | 122 / 5 |
| JOIN | 5,821 ms | 1,215 ms | 506 / 37 | 173 / 37 |
| Semantic-only media type | — | 5,613 ms | — | 145 / 4 |
| Four-hop playlist-to-artist join | — | 7,015 ms | — | 304 / 53 |

The comparable questions used 423 prompt tokens, down from 1,196. End-to-end cloud timings are single observations and include provider and network variation. Groq was outside this batch's live checks.

On the i5-10500H Linux laptop, one offline process used about 135 MiB peak RSS including the pipeline and ONNX runtime. Initialization took 231 ms, first hybrid retrieval 107 ms, and the warm median was 2.6 ms across 20 queries. MiniLM artifacts and runtime are optional for the standard BM25-only setup.

## Batch 05 verification

- The CPU classifier scored **23/25 (92%)** on the balanced holdout. Retrieval and aggregation each scored 4/5. Ranking, grouped analysis, and comparison each scored 5/5. It marked seven predictions advisory. Of the 18 above the confidence and margin thresholds, 17 were correct. One live ranking question was classified as retrieval with low confidence, and the wording-based rule still supplied ranking guidance.
- On the i5-10500H laptop, fitting took about 13 ms and median prediction took 0.53 ms. Peak process RSS was about 215 MiB for the pipeline with MiniLM and scikit-learn loaded.
- The full offline suite passed **224 tests**, up from 220, with one existing deprecation warning. `pip check` passed.

With explanations disabled, Gemini returned the reference result on all three cases in each mode using one generation call and one SQL attempt per request.

| Question | Unguided input/output tokens | Guided input/output tokens | Unguided → guided latency |
| --- | ---: | ---: | ---: |
| Average track duration per genre | 181 / 42 | 215 / 47 | 12.96 → 6.72 s |
| Three genres with the most tracks | 278 / 58 | 318 / 63 | 6.70 → 3.28 s |
| Compare customer counts in Germany and France | 220 / 19 | 256 / 24 | 0.85 → 5.12 s |

Guidance added 110 input tokens across the three cases. The small comparison showed equal accuracy and mixed latency. Final benchmark accuracy and probability calibration remain open. Batch 05 is approved.

## Batch 06 verification

- **230 tests passed**, up from 224. The existing test-client deprecation warning remains. `pip check` passed. Regressions cover executable wrong answers, ambiguity and stateless choices, read-only authorization of revisions, correction limits, and the no-review path.
- Free-tier Gemini verification used `gemini-3.5-flash-lite`, with explanations disabled. Latencies include local processing and provider time.

| Case | Verified outcome | Provider HTTP calls | Input/output tokens | Latency |
| --- | --- | ---: | ---: | ---: |
| Clean track count | 3,503, no semantic review call | 1 | 138 / 8 | 1,953 ms |
| Ambiguous top artists | Returned sales-metric choices without SQL execution | 0 | 0 / 0 | 8 ms |
| Resumed with units sold | Iron Maiden, U2, Metallica in order | 1 | 388 / 94 | 3,357 ms |
| Seeded executable but wrong track query | Live review corrected it to 3,503 in one revision | 1 | 126 / 13 | 619 ms |

The seeded case used a local SQL fixture for generation, so its token and HTTP-call counts reflect only the live correction. Semantic checks catch specific contradictions and cannot certify correctness. Clarification covers predefined Chinook ranking ambiguities. Batch 06 is approved.

## Batch 07A verification

- FastAPI now serves the workbench and local IBM Plex fonts. The existing API contracts and pipeline are preserved. No files were removed.
- The fake-provider regression suite passed **231 tests**, including the 230-test baseline and one new workbench serving test. The existing Starlette TestClient deprecation warning remains. The scripted pipeline returned 3,503 tracks, and `pip check` passed.
- Chromium browser checks passed at 1366×768, 1920×1080, and 390×844. Checks covered keyboard focus, pane toggling, submission, explicit fake provider selection, stateless clarification, result and empty tables, five-row truncation, query failures, sanitized HTTP errors, and literal markup rendering. Axe reported zero violations in the inspected states. Browser verification used a temporary runner and deterministic fake fixture. Cross-browser and assistive-technology testing remain open.
- The bounded live Gemini request returned 3,503 tracks in 5.20 s with keyword retrieval, one SQL attempt, one HTTP call, and no fallback. The reported model was `gemini-3.5-flash-lite` and usage was 138 input and 5 output tokens.
- Screenshots captured with the offline fixture show the [initial workspace at 1920×1080](screenshots/07a/initial-1920.png), [successful result and inspector at 1366×768](screenshots/07a/success-1366.png), and [clarification at 390×844](screenshots/07a/clarification-390.png).

Batch 07A is complete. The complete inspector and charts remain scoped to 07B. Persistent history and CSV export remain scoped to 07C.

## Batch 07B verification

- Automatic metric cards and charts use the existing successful response rows. The technical inspector shows the available SQL, retrieval, intent, guidance, correction, and provider metadata. The backend and API contracts required no changes or additional model calls. No files were removed.
- All **231 regression tests passed** with the existing Starlette TestClient deprecation warning. The serving test now covers the new scripts and local Chart.js bundle. All **4 frontend selection tests passed**.
- Chromium and axe checks passed at 1366×768, 1920×1080, and 390×844. The run verified actual Chinook count and artist-ranking values with deterministic fake SQL, irregular date spacing with a controlled response, unsupported and truncated result handling, independent repeated charts, pending and clarification inspector states, failed review and provider fallback metadata, and keyboard access. Browser testing used a temporary runner. Cross-browser and assistive-technology testing remain open.
- Screenshots show the [metric and table](screenshots/07b/metrics-1366.png), [ranked bar chart and inspector](screenshots/07b/bar-inspector-1366.png), [date series from a controlled response](screenshots/07b/line-1920.png), and [narrow bar chart](screenshots/07b/bar-390.png).

Batch 07B is approved and complete. Persistent history and CSV export remain scoped to 07C.

## Batch 07C verification

- Successful workbench responses persist in a separate SQLite store, with a 50-entry limit, a 2 MiB response limit, and a 16 MiB total response budget. The sidebar restores the saved table, chart, and inspector without query execution, and supports individual deletion and confirmed clear-all. Ordinary API requests, failed queries, and pending clarifications do not write history. Query execution and Chinook authorization are preserved.
- CSV export uses the displayed result, escapes fields and protects formula-like text, and labels partial exports in both the button and filename. Spreadsheet behavior can vary when an exported file is re-saved.
- **237 backend and 6 frontend tests passed** against the 231 + 4 baseline. The existing Starlette TestClient deprecation warning remains. `pip check` passed. The backend tests use temporary databases and cover restart persistence, retention, concurrent writes, deletion, disk failure, loopback history access, and query-database alias protection.
- Chromium checks at 1366×768 and 390×844 verified restart restoration without a new query POST, restored result and metadata accuracy, downloaded CSV bytes, truncated export, deletion, clear confirmation and cancellation, and retention of the UI after a failed clear. Axe reported zero violations in the desktop restored view and mobile confirmation dialog.
- Local screenshots cover the restored result and inspector, truncated export, mobile history, and clear-all confirmation. The captures are in the ignored `.cache/querymind-07c/screenshots/` directory.

Batch 07C is approved and complete. History is single-user and local. Cross-browser, assistive-technology, and spreadsheet-application testing remain open.

## Batch 08A verification

- The workbench shows the active database basename and the actual provider activity and retrieval mode reported by each result. The compact composer offers Chinook examples. History highlights the active result and closes on mobile navigation. Clarification labels are shorter, numeric displays use locale-aware formatting, and the inspector highlights and copies executed SQL. Metric-only result tables start collapsed. CSV uses the original result values.
- The repository environment and a fresh Python 3.12 virtual environment installed from public PyPI each passed **237 backend tests** and `pip check`. All **6 frontend tests** passed. Starlette emitted a test-client deprecation warning in each environment. The scripted fake query returned 3,503 tracks, and the Chinook digest matched the pinned fixture. The backend tests covered SQL authorization, history retention and storage limits, and sanitized API responses.
- MiniLM ran in the fresh environment with the documented optional dependencies and local model files. Hybrid retrieval selected `MediaType` for “List the available digital file types” via semantic similarity. BM25 alone did not select it.
- Chromium 145 and Firefox 150 passed fake-provider workflows at desktop and mobile widths. Checks covered keyboard submission and focus, clarification with the original provider, highlighted SQL copy, chart tooltips, literal markup, rejected writes, saved-result restoration without a query POST, deletion and clear, and CSV bytes and truncation filenames. Axe reported zero violations in the audited desktop workspace, mobile result, and confirmation dialog.
- One live Gemini request returned Rock, Latin, and Metal in fixture order. The result reported Hybrid, one provider call and HTTP attempt, and 187 input and 48 output tokens with `gemini-3.5-flash-lite`. Both [desktop](../.cache/querymind-08a/screenshots/gemini-hybrid-1366.png) and [mobile](../.cache/querymind-08a/screenshots/gemini-hybrid-390.png) captures restore that same saved result. The screenshots are local and ignored by Git.
- Shared navigation replaced the duplicate restore behavior, and review found no demonstrably unused dependency. Screen-reader and spreadsheet-application testing remain open.

Batch 08A is complete. Its workbench changes and verification are recorded separately from the research evaluation.

## Batch 08B verification

- Fifteen frozen Chinook questions were verified directly with reference SQL and independent Python computations. The classifier data and generation templates remain separate. The [evaluation report](EVALUATION.md) documents scoring, settings, results, and failures. The [question set](../research/chinook_questions.json) and [raw trace](../research/chinook_groq_results.jsonl) are reproducible via the research runner.
- All 62 trials completed with Groq `openai/gpt-oss-20b` using 60 provider requests and no quota failure. Direct accuracy was 13/13 complete schema, 10/13 BM25, 10/13 hybrid, and 12/13 full. All direct queries executed. All arms covered all required tables, although two cases exposed missing columns. No live trial triggered a correction.
- Full QueryMind clarified both ambiguous questions without a model call and answered one of two resumed trials exactly. The other returned the correct IDs plus an unrequested spending column.
- The fake-provider smoke exercised all 62 trial paths. A simulated quota response stopped after the first request and preserved the attempted failure. The focused suite passed 80 tests with the sandbox-incompatible API test deselected. `pip check` and Chinook integrity verification passed. The research batch made no application, fixture, or dependency changes.

Batch 08B is approved and complete. The benchmark evidence and methodology are included in the research batch.

## Batch 08C final verification

- README is the setup, configuration, MiniLM preparation, and troubleshooting entry point. [DEMO.md](DEMO.md) gives an offline walkthrough and fixture-verified answers. The requirements and architecture distinguish QueryMind’s LLM guidance from G-SQL’s template-driven generation. IEEE Xplore confirmed the citation and DOI. The benchmark questions, raw trace, and published tables were reverified offline.
- **237 backend and 6 frontend tests passed** using the repository environment. `pip check` passed. The existing Starlette TestClient deprecation warning remains. The scripted pipeline returned 3,503 tracks. The loopback smoke used the stock fake provider, local MiniLM, and temporary history. It verified workbench and schema serving, hybrid result metadata, saved-result restoration, and clarification with zero model calls. The first smoke question requested a count, so semantic review rejected the canned `SELECT 1`. Using the file-types example exercised the intended canned-result path.
- The tracked files and pending documentation were reviewed for credentials and unintended artifacts. Local credentials, virtual environments, generated caches, history files, and model files stay outside Git. Historical screenshots are referenced by their associated batch.
- Batch 08C is approved. All planned batches from 00 through 08C are complete. Live availability depends on account quota and model availability. Deferred work includes screen-reader and spreadsheet-application checks, measuring column-level retrieval coverage, broadening the benchmark, and testing repair with targeted live cases. The service remains single-user and local. No new provider calls were made in this batch.

The closeout review found no matches for configured credentials or common secret formats in the reviewed Git history and documentation. Older commits retain a Git identity email and a Freebuff project identifier. The current tree excludes the Freebuff metadata.

## Batch 09A panel reveal

- Both workbench panels reveal from their respective edges on desktop while the workspace resizes. Stacked panels reveal vertically at the existing breakpoints. The 250 ms transitions include a content fade and toggle color changes. Closed panels are inert, initial visibility settles without animation, and reduced motion applies state changes immediately.
- Headless Firefox passed independent and combined toggles, intermediate transition frames, rapid reversals, workspace resizing, Escape and focus checks, and horizontal overflow checks at 1366, 900, and 500 CSS pixels. Reduced-motion checks passed at 1366 and 500 pixels. Query execution and saved-result restoration passed with the fake provider and temporary history.
- The JavaScript syntax check, all 6 frontend chart and CSV tests, and the focused FastAPI asset-serving test passed. The serving test emitted the existing Starlette TestClient deprecation warning. Cross-browser and screen-reader verification remain open. Batch 09A is ready for approval.

## Batch 09B stationary panel reveal

- Batch 09B is limited to both panel animations. The desktop layers use 500 ms foreground translations with stationary panel content. The right edge mirrors the left, and each edge can reverse independently. The workspace keeps a constant content width that fits both panels at desktop widths. At the existing stacked breakpoints, the corresponding reveal runs vertically. [Codrops Reveal reference](https://tympanus.net/Development/SidebarTransitions/)
- Inspected Firefox captures at 125, 250, and 375 ms. Compared opening and closing edge travel to the reference easing at those times and verified stationary panel and heading geometry. Browser checks passed at 1366, 900, and 500 CSS pixels, covering simultaneous reveals, rapid reversals, focus and Tab order, Escape, panel scrolling, and horizontal overflow. Reduced-motion checks passed at 1366 and 500 pixels.
- Fake-provider query execution and saved-result restoration passed with temporary history. JavaScript syntax and all six chart and CSV tests passed. Browser verification used Firefox.

### Batch 09B acceptance correction

- Trusted Firefox clicks reproduced a stacked inspector visibility failure. Its 500 ms transition ran with its top at 743 px in a 744 px viewport. The completion handler then scrolled the finished panel into view. The correction tracks the focused stacked reveal while space opens and keeps the toggles available in the sticky header. CSS enables the transition directly for normal motion. The covers remain rendered throughout closing.
- After a normal reload, the running fake-provider application served CSS and JavaScript matching the workspace files. Trusted clicks produced native transition start and end events in headed Firefox at 1366 and 500 CSS pixels and in Chromium at 1366 pixels. Panel document coordinates stayed fixed. The Firefox desktop sidebar opening reached 70 px at 95 ms, 169 px at 197 ms, and 248 px at completion. With the stacked correction, 122 px of inspector was in the 500 px-wide viewport at 206 ms. The stacked inspector also passed at 900 px.
- Chromium canceled and reversed an in-flight inspector opening at intermediate displacement and returned to its closed position. Both browsers reported a 500 ms CSS duration with normal motion and zero duration with reduced motion requested. The desktop instant-toggle symptom did not reproduce with the served assets and normal motion. A 3.6-second Chromium WebM records live clicks on both panels.

### Batch 09B workspace clipping correction

- Reproduced the clipping with only the history sidebar open. The closed inspector's cover painted above the foreground content and intercepted pointer hits on the textarea, Run button, and right edges of the form and results. The fixed foreground width also reserved space for closed panes.
- The workspace now has real grid bounds driven by the same reveal offsets as the foreground covers. Clipping stays on the panel slots. Content preserves the existing centered maximum width and padding, reserves room while a panel is partly exposed, and reclaims that space when the panel is fully concealed.
- Inspected live intermediate frames and all four settled states in Chromium at 80%, 100%, and 125% browser zoom across desktop, tablet, and mobile widths. Edge and center hit tests passed for the form, textarea, provider control, Run button, results, and an expanded fake-provider result table. At a 1351 px usable viewport, workspace widths were 1351 px with both panels closed, 1103 px with the sidebar alone, 1047 px with the inspector alone, and 799 px with both open. Firefox confirmed stationary panel geometry and native 500 ms reveal transitions under normal motion, with immediate changes under reduced motion. Batch 09B passed manual user acceptance testing and was approved.

## Batch 09C entity and database value retrieval

- Reproduced the Hybrid retrieval gap offline with the pinned MiniLM model. The default sampler keeps up to 10 frequent distinct values per column and skips columns above 20 distinct values. Chinook has 275 distinct artist names and 3,257 distinct track names, so both name columns lacked representative samples. The four baseline questions “List tracks by …” retrieved only `Track` with no value matches.
- Live lookup preserves the original SQLite text and its source column, and labels exact, case-insensitive, and conservative punctuation-normalized matches. Iron Maiden now adds `Artist.Name` along with genuine `Album.Title` and `Track.Name` alternatives. Metallica and AC/DC each add `Artist.Name` and a matching `Track.Composer`. The three positive cases include the `Track`–`Album`–`Artist` context. Prince generated no positive evidence and stayed on `Track`. A separate read-only query confirmed Prince is absent from this fixture's `Artist.Name`. A bounded miss does not establish absence.
- Lookups use read-only, query-only SQLite with trusted schema disabled and bound phrases. Limits include 32 ordinary text columns, 3 values per column, 12 per question, a 50 ms cooperative deadline, and SQLite progress budgets of 80,000 instructions per column and 250,000 per question. Warm Hybrid medians across 15 runs per question were 2.24–2.92 ms before and 16.55–17.52 ms after. There is no persistent value index. Large scans can time out, and short or common values may need quoting. This is not fuzzy or accent-insensitive search.
- API traces omit value evidence. Cloud prompts can use question spans, source columns, and match quality, while canonical stored values remain subject to the existing cloud allowlist. The generation prompt treats samples and matches as non-exhaustive. No cloud provider was called, and these runs do not establish end-to-end SQL accuracy.
- The offline suite passed 254 tests, including the first 17 value regressions, with the existing Starlette TestClient deprecation warning. The focused value suite subsequently passed all 18 tests, including explicit per-column and total output caps. Benchmark artifacts, frontend assets, and local startup configuration were preserved. Batch 09C is approved.

## Batch 09D entity-aware Hybrid retrieval

- Batch 09C folded live hits into keyword scores. It already found the three canonical artist names, but weak value evidence competed for the same seed slots. The baseline missed compact ACDC, offered no related context for Prince, selected the same tables for “by Iron Maiden” and “titled Iron Maiden,” and included a disconnected archive in the independent fixture.
- Live value quality now has its own RRF input alongside BM25 and MiniLM. Scoped filters distinguish the requested output, local attributes, and related filter candidates. Strong values receive seed priority within the existing bounds. Related label lookups receive priority within the existing read-only work budget. Selected entities retain paths back to the output and FK endpoint columns. The inspector uses existing selection reasons to show roles and column-level match quality without stored values.
- Offline pinned-MiniLM comparison used nine warm runs per question. Table order is omitted when the same set is retained.

| Question | Before → after schema context | Columns | Formatted schema characters | Median ms |
| --- | --- | ---: | ---: | ---: |
| Songs by Metallica | Track, Album, Artist → same, Composer and Artist.Name retained | 9 → 9 | 642 → 642 | 17.00 → 21.64 |
| Songs by Iron Maiden | Track, Album, Artist → same, Track.Name, Album.Title and Artist.Name retained, full path to Track reported | 8 → 8 | 660 → 660 | 17.77 → 18.56 |
| Songs by AC/DC | Track, Album, Artist → same, Composer and Artist.Name retained | 9 → 9 | 634 → 634 | 17.52 → 18.51 |
| Songs by ACDC | Track → Track, Album, Artist with normalized AC/DC evidence | 2 → 9 | 177 → 684 | 16.82 → 17.56 |
| Songs by Prince | Track → Track, Album, Artist with an unverified related path and no value match | 2 → 8 | 177 → 543 | 16.55 → 17.17 |
| Songs titled Iron Maiden | Track, Album, Artist → Track with Track.Name | 8 → 2 | 660 → 216 | 17.74 → 18.33 |
| All songs | Track → Track | 2 → 2 | 177 → 177 | 2.09 → 2.10 |
| Customers from Germany | Customer, Invoice → Customer with Customer.Country | 7 → 4 | 533 → 237 | 12.91 → 14.02 |
| Parts by North-Hub | Part, Archive, Supplier, Shipment → Part, Supplier, Shipment | 9 → 7 | 558 → 435 | 2.16 → 2.36 |
| Parts titled North-Hub | Part, Archive, Supplier, Shipment → Part | 9 → 2 | 558 → 135 | 2.14 → 2.27 |
| Parts by Unknown | Part → Part, Supplier, Shipment, no value match | 2 → 7 | 98 → 361 | 1.82 → 1.89 |

- The complete offline Python suite passed 266 tests with the existing Starlette TestClient deprecation warning. Coverage includes join columns, preserved alternatives, keyword pressure, unrelated-table exclusion, lookup limits, and privacy. Prompt templates, SQL validation, frontend, benchmark artifacts, and local start.sh were preserved. Neither cloud provider was called.
- Role detection uses explicit wording and schema names or synonyms. It does not cover every paraphrase. An unverified path is a schema hint, and finite lookup and FK budgets can omit candidates. These results measure retrieval, with no change in SQL accuracy established. Batch 09D is approved.

## Batch 09E SQL prompt reliability

- Generation previously received tables and matches without the retrieval roles. Correction omitted generation safeguards and intent guidance. Reflection repeated value context for execution errors. Aggregate guidance could also treat a bare related-entity “by” filter as grouping.
- Generation and correction now share the same SQL rules, compact role-aware schema, FK links, consolidated value evidence, and applicable intent guidance. The rules call for real filters even when evidence is missing, reject constant-false filter shortcuts, preserve requested conditions and comparisons, and prefer explicit columns. Reflection uses structural schema only. The existing cloud value allowlist applies before rendering. Read-only enforcement and semantic validation were not changed.
- The comparison used the same nine questions, selected tables, scripted failures, and offline provider responses on both versions. It counts untruncated MiniLM WordPieces without special tokens from the captured cloud-filtered prompt text. These are size estimates, not provider billing counts.

| Question | Generation | Reflection | Correction | Total |
| --- | ---: | ---: | ---: | ---: |
| List songs by Metallica. | 239 → 196 | 206 → 106 | 217 → 221 | 662 → 523 |
| List songs by Iron Maiden. | 239 → 191 | 206 → 101 | 217 → 216 | 662 → 508 |
| List songs titled Iron Maiden. | 133 → 121 | 100 → 55 | 111 → 146 | 344 → 322 |
| List songs by AC/DC. | 242 → 198 | 209 → 107 | 220 → 223 | 671 → 528 |
| List songs by ACDC. | 249 → 225 | 216 → 106 | 227 → 250 | 692 → 581 |
| List songs by Prince. | 211 → 180 | 178 → 111 | 189 → 205 | 578 → 496 |
| List all songs. | 122 → 103 | 89 → 50 | 100 → 128 | 311 → 281 |
| List customers from Germany. | 141 → 133 | 108 → 60 | 119 → 158 | 368 → 351 |
| List parts by North-Hub. | 154 → 173 | 121 → 102 | 132 → 198 | 407 → 473 |
| **Total** | **1730 → 1520** | **1433 → 798** | **1532 → 1745** | **4695 → 4063** |

- Combined prompt size fell 13.5%. Correction grew because it now carries the shared safeguards. The small non-Chinook case grew overall because its baseline had less redundant schema prose to remove.
- The offline Python suite passed 277 tests with the existing Starlette TestClient deprecation warning. All 11 focused prompt-path tests passed again after the final normalization wording update. Scripted tests exercised generation, execution and semantic repair, grouping guidance, and cloud-context filtering without cloud requests. They do not establish live SQL accuracy or enforce prompt rules at runtime. Batch 09E is approved.

## Batch 09F semantic validation and adaptive refinement

- The 09E baseline accepted all four scripted failures in one call. Metallica returned an unfiltered, truncated list, Iron Maiden returned five tracks with the matching title, and the constant-false AC/DC and Prince queries returned empty results.
- Local review now checks for unconditional false output predicates, supported filters omitted from the query, requested values applied to the wrong entity column, and filtered entities disconnected from a required FK path. It uses the retained output role and private value evidence, while the existing inspector receives only category names and correction outcomes. The security validator and SQLite read-only authorization are unchanged.
- Each reproduced failure used one semantic correction, with no extra reflection call. The full repaired row sets matched independent reference queries as multisets: Metallica 112, Iron Maiden 213, AC/DC 18, and Prince 0. Prince's genuine empty result passed. Valid pre-scripted alias, comma-join, USING, nested SELECT, EXISTS, and CTE formulations used one model call with explanations disabled. Repeated semantic failures stopped at two revisions and exposed an unresolved outcome without rejected SQL or rows.
- New checks abstain on uncertain query shapes, including complex predicates, set operations, and field lineage inside CTEs and subqueries. Equivalent queries can still pass existing checks. The review is deliberately incomplete, and a passed status means no mismatch was flagged. A zero-row result alone supplies no failure evidence.
- Median local review time was 25.6 µs before and 110.3 µs after, measured over seven runs of 1,000 batches of eight fixed query/retrieval pairs. The extra checks add no model calls on a passing query. Each of the four repaired cases added one prompt of 137–158 whitespace-delimited tokens under the fake client's accounting. No provider was contacted.
- The complete offline Python suite passed 308 tests, with the existing Starlette TestClient deprecation warning. It covered reference results, ambiguity, equivalent SQL, privacy, and read-only repair. One existing retrieval regression now uses a longer fixture deadline for deterministic evidence assertions. Production retrieval budgets, templates, frontend, benchmark artifacts, and local startup configuration were preserved. Batch 09F is approved.

## Batch 09G live regression and provider comparison

- Verified independent read-only reference queries and a temporary Prince witness before making provider calls. The separate trace records 24 unique initial attempts with no stored result rows or configured credentials. The offline smoke verified first-versus-final scoring and the Prince witness.
- Groq returned correct results on 10/12 questions. Gemini returned correct results on 10/11 scorable questions, with an availability failure on Prince. On the 11 jointly scorable questions the scores were 9/11 and 10/11, respectively. The supplemental check verified relevant extra projections, while preserving the original strict-projection scores of 6/12 and 9/11. No semantic issue or correction fired.
- Reported input/output tokens were 3,096/1,176 for Groq and 2,120/711 for Gemini. Median end-to-end latency excluding pacing was 620 ms for Groq and 2,298 ms for Gemini. Gemini returned no token metrics on its unavailable attempt. No questions were repeated.
- Both providers missed compact ACDC and Groq omitted the filter from the Metallica count. The original AC/DC, Metallica list, and Iron Maiden list questions passed on both providers. Prince passed on Groq and remains unscored on Gemini. The [evaluation](EVALUATION.md#batch-09g-live-provider-regression) documents scoped follow-up and limitations. Production behavior and historical benchmark results were preserved. Batch 09G is approved.

## Batch 09H entity normalization and aggregate filter correction

- Replayed the three incorrect SQL responses from Batch 09G. Groq used case folding alone for ACDC. Gemini removed spaces, dots, and hyphens while leaving the slash. Both queries returned zero rows and passed the old review. The Metallica count used no filter and returned 3,503. Related table evidence existed, but the question's auxiliary-verb construction did not create a filter scope.
- Prompts now describe separator handling with generic examples and distinguish ambiguous normalized spellings. Cloud rendering keeps the existing stored-value allowlist. Local review checks supported SQLite text comparisons against a single evidenced spelling, and only flags a disjunction when every branch is provably incompatible. Named aggregate questions retain a filter scope when related value evidence supports it. Both issues use the existing two-correction budget without an additional validation call.
- In offline replays, both ACDC cases raised `incomplete_value_normalization` and returned the same 18 rows as the independent reference after one scripted correction. The Metallica count raised `missing_requested_filter` and returned 112 after one scripted correction. CTEs, EXISTS, aliases, alternate joins and a correctly filtered empty result passed in one call. The temporary inventory fixture covered separate ambiguous spellings, supplier counts, customer spending and an unfiltered count.
- With the same retrieved evidence and the lookup deadline relaxed in both measurement runs, initial prompt WordPieces rose from 225 to 261 for ACDC and from 258 to 261 for the count. The estimate uses the pinned MiniLM tokenizer with no truncation or special tokens. Correction prompts measured 356, 436 and 314 WordPieces for Groq ACDC, Gemini ACDC and the Groq count. Median local review time across five batches of 2,000 checks per case was 142→141 µs, 217→250 µs and 35→61 µs respectively.
- The full offline Python suite passed 325 tests with the existing Starlette TestClient deprecation warning. The evidence-sensitive prompt regression uses a longer test-only lookup deadline to avoid scheduling flakes. No providers were contacted. Unsupported expressions, ambiguous spellings, and unrecognized paraphrases can still evade review. Historical traces and local startup configuration were preserved. Batch 09H is approved.

## Batch 09I focused live regression

- Verified five independent references and the Prince positive control offline. Ran one initial submission per provider per question under the 09G settings. The separate trace contains ten unique attempts and no stored result rows or configured credentials.
- Strict and verified extra-column scores both moved from 5/5 to 5/5 for Groq and from 4/5 to 5/5 for Gemini. Both previous compact ACDC failures and Groq's Metallica count failure were resolved in the final results. Both Prince responses passed the empty-result witness. There were no provider failures.
- Gemini's ACDC query required two semantic revisions. The first repeated the incomplete normalization. The second returned the 18 reference rows. Groq used five calls and 1,312/453 reported input/output tokens. Gemini used seven calls and 1,851/567 tokens. Median latency excluding pacing was 746 ms and 1,429 ms respectively.
- The [evaluation](EVALUATION.md#batch-09i-focused-live-regression) records per-question results and remaining limits. The focused finalization gate passed, with no repeat trials or production changes. Batch 09I is approved.

## Batch 09J final verification and handoff

- The complete offline suite ran once and passed **325 Python tests** on Python 3.12.3 with SQLite 3.45.1. All **6 frontend tests** passed on Node.js 18.19.1. The existing Starlette TestClient deprecation warning remains. `pip check` found no broken dependencies. The bundled Chinook file matched the pinned fixture digest.
- Loopback Uvicorn passed health, schema, and workbench checks with the stock fake provider and temporary history. “List track names” returned the canned value, saved and restored successfully, and the top-artists question offered clarification with zero model calls. The scripted count returned 3,503. The built-in digital-file-types example failed to find schema context in stock BM25. The documented smoke now uses the verified track-name question. Fixing the built-in example remains outside this documentation batch.
- A separate Chromium smoke used Hybrid retrieval with pinned MiniLM and a scripted fake provider. The genre chart and exported CSV agreed on Rock 1,297, Latin 579, and Metal 374. Reloading restored the saved chart without a query POST. The inspector displayed Hybrid and the normalization repair, which returned 18 tracks. A live inspector click showed an intermediate foreground offset and a 500 ms transition. Desktop and stacked breakpoints, zoom, repeated toggles, focus, and reduced motion reuse the Firefox and Chromium evidence in Batch 09B. The documented scripted demo ran successfully and rejected the write-shaped statement.
- Reviewed tracked paths and 335 reachable Git blobs for configured credentials and common key or private-key patterns. The scan found no matches. No tracked environment files beyond the example template, local startup scripts, or temporary test artifacts were found. A targeted source scan found no debugger statements. The review covers the local checkout and reachable Git history. Historical results, production files, Git ignore configuration, and the ignored local `start.sh` were preserved.
- The [demo](DEMO.md) covers retrieval, aggregation, joins, normalization, clarification, empty results, read-only checks, and scripted repair. The [evaluation summary](EVALUATION.md#interpreting-the-final-evidence) separates local estimates, provider-reported usage, availability failures, and first and final accuracy. The 09I focused pass supports closing the observed failures on the fixture. Broader schemas, repeated live trials, screen readers, and spreadsheet applications remain open.
- The worktree was clean and seven commits ahead of the local `origin/main` tracking ref at the start of Batch 09J. No cloud requests or push were made. Batch 09J and all planned development batches are approved and complete. QueryMind is ready for academic demonstration with the limitations above.
