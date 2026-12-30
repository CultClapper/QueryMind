# Batch 08B Chinook evaluation

## Question set and scoring

The frozen [question set](../research/chinook_questions.json) contains 13 direct questions and two ambiguous questions. It covers retrieval, aggregation, ranking, grouping, multi-table joins, and complex SQL. Each case records its reference SQL, expected rows, required tables, ordering policy, and numeric tolerance. The two ambiguous cases record their expected options and the option to resume with.

[Reference verification](../research/references.py) executes the reference SQL directly against the read-only, pinned Chinook v1.4.5 file and compares it with independent Python computations over base-table rows. The question set is separate from classifier training, holdout data, and generation templates. It is a manually constructed set of English questions on one database.

Evaluation compares complete result rows. Ordered cases require the requested order and explicit tie-breaks. Unordered cases compare multisets and preserve duplicate rows. A requested tie group includes every tied row. The average in Q04 is the only approximate comparison, with an absolute tolerance of 0.000001 bytes. Remaining values use exact comparisons. Output aliases are ignored. Any truncated output counts as incorrect. Executable wrong answers, SQL rejections, provider errors, and unresolved checks remain in the trace. The planned, attempted, and unrun counts stay visible.

## Configurations

| Configuration | Schema provided to generation | Guidance and correction |
| --- | --- | --- |
| Complete schema | All 11 Chinook tables through the existing cloud-context filter | One SQL generation, no correction |
| BM25 | Local keyword retriever and its foreign-key expansion | One SQL generation, no correction |
| Hybrid RAG | BM25 and the local quantized MiniLM retriever with fusion and foreign-key expansion | One SQL generation, no correction |
| Full QueryMind | Hybrid RAG via the standard pipeline entry point | Intent guidance, conditional checks and up to two correction cycles, and supported stateless clarification |

All configurations use Groq `openai/gpt-oss-20b` on the previously confirmed free-only account. Generation uses the existing cloud-context allowlist and generation template, temperature 0, low reasoning effort, and a 2,048 completion token cap. Explanations, fallback and provider retries are disabled. SQL is sent to the same read-only executor with its validator and SQLite authorizer, a 100-row cap and a 10-second query timeout. The runner stops after the first provider quota response and also stops on authentication, configuration, or network errors. It rotates arm order by question and spaces HTTP calls at least eight seconds apart against the published free-plan limits. [Groq rate limits](https://console.groq.com/docs/rate-limits)

Execution accuracy is the number of correct final results. Execution success counts trials with a successful execution, including a trial later rejected by a semantic review. Final accepted counts results actually returned as successful. Table recall counts required tables present in the supplied context across direct trials. The all-tables column counts trials in which every required table was present. It is a table-level measure and does not grade column coverage, ranking quality, or schema-token precision. Median latency includes local question work and calls through the provider. It excludes quota pacing and one local retrieval warmup for each hybrid index. Token totals and call counts cover recorded direct trials and include repair calls. A correction cycle is counted when requested, including failed repairs.

For each ambiguous question, the three SQL-only arms get the original question once. An executable guess earns no clarification credit. Full QueryMind must return the expected option IDs without a model call. A separate trial resubmits with the preselected option and scores the reference rows. Only one branch per question is sent to the model. In the pinned fixture, Q14's two supported sales measures yield the same top two names. Q15's measures produce different buyers. The clarification test covers two supported heuristics.

## Reproduction

Use the repository's Linux `.venv` and the documented [local MiniLM setup](../README.md#optional-hybrid-retrieval). From the repository root, validate references and regenerate the tables without cloud access.

The recorded run used Python 3.12.3, SQLite 3.45.1, scikit-learn 1.10.0, ONNX Runtime 1.23.2, and tokenizers 0.22.2. The existing MiniLM loader verifies the two pinned artifact digests before inference.

```bash
.venv/bin/python -m research.references
.venv/bin/python -m research.report research/chinook_groq_results.jsonl
```

Use a new output filename for an offline fixture smoke run or a later live run. The smoke run exercises the runner with canned SQL. Enable the live command only on the verified free-only plan.

```bash
LLM_PROVIDER=fake .venv/bin/python -m research.benchmark --output /tmp/chinook-offline.jsonl
.venv/bin/python -m research.benchmark --live-free-groq --output /tmp/chinook-live.jsonl
```

The [raw JSONL](../research/chinook_groq_results.jsonl) records the fixture and dataset digests, runtime settings, per-trial evidence and stop or completion status. It contains no API credentials, provider bodies, or raw prompts.

## Results

Run status **complete**. Direct trials recorded **52/52**.

| Configuration | Recorded | Correct | Executed | Final accepted | Table recall | All tables | Median latency | Input / output tokens | Calls | Cases with repair / cycles |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Complete schema | 13/13 | 13 | 13 | 13 | 22/22 | 13 | 551 ms | 12,021 / 927 | 13 | 0 / 0 |
| BM25 | 13/13 | 10 | 13 | 13 | 22/22 | 13 | 546 ms | 3,589 / 1,112 | 13 | 0 / 0 |
| Hybrid RAG | 13/13 | 10 | 13 | 13 | 22/22 | 13 | 678 ms | 3,589 / 1,108 | 13 | 0 / 0 |
| Full QueryMind | 13/13 | 12 | 13 | 13 | 22/22 | 13 | 588 ms | 3,790 / 990 | 13 | 0 / 0 |

| Case | Category | Complete schema | BM25 | Hybrid RAG | Full QueryMind |
| --- | --- | --- | --- | --- | --- |
| Q01 | retrieval | Correct | Correct | Correct | Correct |
| Q02 | retrieval | Correct | Correct | Correct | Correct |
| Q03 | aggregation | Correct | Wrong rows | Wrong rows | Wrong rows |
| Q04 | aggregation | Correct | Correct | Correct | Correct |
| Q05 | ranking | Correct | Correct | Correct | Correct |
| Q06 | ranking | Correct | Correct | Correct | Correct |
| Q07 | grouping | Correct | Wrong rows | Wrong rows | Correct |
| Q08 | grouping | Correct | Correct | Correct | Correct |
| Q09 | join | Correct | Correct | Correct | Correct |
| Q10 | join | Correct | Correct | Correct | Correct |
| Q11 | complex | Correct | Wrong rows | Wrong rows | Correct |
| Q12 | complex | Correct | Correct | Correct | Correct |
| Q13 | complex | Correct | Correct | Correct | Correct |

| Ambiguous case | Configuration | Phase | Outcome | Latency | Input / output tokens | Calls |
| --- | --- | --- | --- | ---: | ---: | ---: |
| Q14 | Complete schema | ambiguous | Executed a guess | 655 ms | 926 / 94 | 1 |
| Q14 | BM25 | ambiguous | Executed a guess | 655 ms | 455 / 149 | 1 |
| Q14 | Hybrid RAG | ambiguous | Executed a guess | 728 ms | 455 / 149 | 1 |
| Q14 | Full QueryMind | ambiguous | Expected options | 1 ms | 0 / 0 | 0 |
| Q14 | Full QueryMind | resumed | Correct | 584 ms | 448 / 98 | 1 |
| Q15 | Complete schema | ambiguous | Executed a guess | 551 ms | 925 / 56 | 1 |
| Q15 | BM25 | ambiguous | Executed a guess | 571 ms | 193 / 41 | 1 |
| Q15 | Hybrid RAG | ambiguous | Executed a guess | 519 ms | 193 / 41 | 1 |
| Q15 | Full QueryMind | ambiguous | Expected options | 1 ms | 0 / 0 | 0 |
| Q15 | Full QueryMind | resumed | Wrong rows | 566 ms | 309 / 92 | 1 |

## Findings and limitations

- Complete schema was correct on all 13 direct questions. Full QueryMind answered 12 correctly using 68.5% fewer input tokens. BM25 and Hybrid RAG each answered 10 correctly and used 70.1% fewer input tokens. All 52 direct queries executed. None triggered a correction, so this run provides no estimate of live repair effectiveness.
- Every arm covered all 22 required table instances. In Q03, the retrieved Invoice context retained `BillingAddress` and omitted `BillingCountry`. All retrieval arms searched the street-address column and returned 0 instead of 5. In Q07, the reduced Invoice context omitted `InvoiceDate` and `BillingCountry`. BM25 and Hybrid RAG grouped by substrings of invoice IDs. Full QueryMind used the correct date and country columns despite their omission from the reduced prompt.
- For Q11, BM25 counted tracks in qualifying albums and returned 45. Hybrid RAG counted albums that had any unsold track and returned 299. Complete schema and full QueryMind counted the 43 albums with no sold track.
- Full QueryMind offered the expected choices on both ambiguous questions in about 1 ms without model calls. After clarification, Q14 returned the correct names. Q15 ranked the correct three customer IDs but included an extra spending column. Strict output-shape scoring counted Q15 as incorrect. The three baselines were configured for SQL-only generation and guessed on both questions.
- These are single observations from one model and one curated fixture. Table recall reached its ceiling and masked missing columns. The two ambiguity cases exercise supported metric rules, and the fixture gives the same Q14 top two under both options. The experiment cannot establish generalization, latency differences beyond this run, or the individual contribution of the full pipeline's intent and guidance components. Provider-reported output tokens may include reasoning.

## Batch 09G live provider regression

This separate 2026-12-28 run attempted 12 questions per provider on the pinned Chinook fixture after Batch 09F. It used the configured free-tier Groq `openai/gpt-oss-20b` and Gemini `gemini-3.5-flash-lite` accounts, the same pinned MiniLM Hybrid retrieval and guidance, a 500-row cap, a 10-second SQLite timeout, and at most two corrections. Temperature was 0. Fallback, transport retries, and explanations were disabled. Calls to each provider were spaced by at least eight seconds. Groq used its existing low-reasoning setting and 2,048 completion-token cap. Gemini used the configured endpoint defaults. [Groq limits](https://console.groq.com/docs/rate-limits) · [Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing)

The [runner and reference SQL](../research/regression_09g.py) validated expected results before any provider call. “By” refers to the credited album artist. Unordered results were compared as multisets, keeping duplicates. Ranked results were compared in order. The revenue reference uses line-item price times quantity and accepts any one winner or all three tied winners, with a half-cent tolerance. The Prince query was also replayed on a temporary copy with a synthetic matching song to rule out an always-empty answer. Truncated answers were ineligible for correctness.

The [raw trace](../research/chinook_09g_results.jsonl) preserves the original strict-projection scores. The [offline report](../research/report_09g.py) additionally verifies requested entities when a result includes extra relevant columns, such as album title, artist, track ID, or customer ID. Every accepted extra column must match an independently computed projected reference row set. Result rows and prompts are omitted from the trace. It records generated SQL with privacy filtering, per-question first and final flags, semantic review, correction attempts, provider-reported token usage, and latency.

| ID | Question | Expected rows | Groq first → final | Gemini first → final |
| --- | --- | ---: | --- | --- |
| Q01 | List me the songs of AC/DC. | 18 | Correct → Correct | Correct → Correct |
| Q02 | List songs by Metallica. | 112 | Correct → Correct | Correct → Correct |
| Q03 | List songs by Iron Maiden. | 213 | Correct → Correct | Correct → Correct |
| Q04 | List songs by Prince. | 0 | Correct → Correct | Unavailable |
| Q05 | List songs by ACDC. | 18 | Wrong → Wrong | Wrong → Wrong |
| Q06 | List songs titled Iron Maiden. | 5 | Correct → Correct | Correct → Correct |
| Q07 | List all albums by AC/DC. | 2 | Correct → Correct | Correct → Correct |
| Q08 | How many songs does Metallica have? | 1 | Wrong → Wrong | Correct → Correct |
| Q09 | What is AC/DC's longest song? | 1 | Correct → Correct | Correct → Correct |
| Q10 | Which AC/DC song generated the most revenue? | 1 winner, or all 3 ties | Correct → Correct | Correct → Correct |
| Q11 | List customers from Germany. | 4 | Correct → Correct | Correct → Correct |
| Q12 | Which three genres have the most tracks? | 3 | Correct → Correct | Correct → Correct |

| Metric | Groq | Gemini |
| --- | ---: | ---: |
| Scheduled questions attempted | 12/12 | 12/12 |
| First-attempt execution success | 12/12 | 11/11 scorable |
| Final execution success | 12/12 | 11/11 scorable |
| First-attempt result accuracy | 10/12 (83.3%) | 10/11 (90.9%) |
| Final result accuracy | 10/12 (83.3%) | 10/11 (90.9%) |
| Final strict-projection score | 6/12 | 9/11 |
| Accuracy on the 11 jointly scorable questions | 9/11 | 10/11 |
| Successful corrections / cases refined | N/A (0 cases) | N/A (0 cases) |
| Mean / median elapsed latency including pacing | 7.379 / 7.992 s | 7.090 / 6.656 s |
| Mean / median elapsed latency excluding pacing | 0.616 / 0.620 s | 2.487 / 2.298 s |
| Reported input / output tokens | 3,096 / 1,176 | 2,120 / 711 |
| Mean input / output tokens per reporting call | 258 / 98 | 192.73 / 64.64 |
| LLM calls / HTTP attempts | 12 / 12 | 12 / 12 |
| Unresolved SQL results | Q05, Q08 | Q05 |
| Provider availability failures | 0 | Q04 (usage unavailable) |

Latency and accuracy summaries exclude Gemini's unavailable trial. Token totals include reported usage only, with 12 reporting calls for Groq and 11 for Gemini. Gemini's availability failure paused the first runner session. The remaining questions resumed once each, without retrying Q04. No semantic issue or correction was triggered on the live SQL. No authentication, quota, or billing errors were reported, and no consistency repeats were made given the availability interruption and unverified remaining headroom.

Both providers answered the original AC/DC, Metallica list, and Iron Maiden list questions correctly. Groq also returned a verified genuine empty result for Prince. Gemini's Prince trial did not yield SQL. Both providers missed compact ACDC despite punctuation-normalized retrieval evidence. Groq folded case only, and Gemini removed spaces, periods, and hyphens while leaving the slash. Groq also counted every track for the Metallica count question. Offline inspection showed that the question had artist value evidence and a join path, but its wording did not produce an explicit filter scope. The current semantic review did not catch these failures.

Follow-up should cover two narrow gaps. Check that a normalized comparison actually accounts for the relevant separator without exposing stored spellings to cloud prompts. Extend filter-scope evidence for constructions such as “does … have?” so a count with a known entity cannot silently drop its filter. Regress both locally before spending more quota. This one-pass run cannot estimate consistency or live repair success, and its questions and pipeline settings differ from the historical benchmark, so it does not establish a direct historical accuracy gain.

Reproduce report calculations offline with `.venv/bin/python -m research.report_09g research/chinook_09g_results.jsonl`. Run `.venv/bin/python -m research.regression_09g` without flags to verify the independent references and empty-result witness without provider calls.

## Batch 09I focused live regression

The 2026-12-29 run submitted five questions once per provider after Batch 09H. It reused the Batch 09G models, pinned Chinook fixture, pinned MiniLM Hybrid configuration, 500-row cap, 10-second SQL timeout, and two-correction limit. Provider pacing, temperature, timeout, and retry settings were the same. Explanations and fallback stayed disabled. [Runner and reference plan](../research/regression_09i.py)

Independent references were checked locally before the live run. The comparison reused the 09G strict-projection and verified extra-column scoring, with the unfiltered count as a new scalar reference. Both Prince SQL statements returned zero rows on Chinook and returned the synthetic track on the offline positive-control copy. Output rows and prompts are omitted from the separate trace. It includes SQL candidates, first and final verdicts, review categories, attempts, elapsed times, and actual provider usage. [Batch 09I trace](../research/chinook_09i_results.jsonl)

| ID | Question | Independent result | Groq first → final | Gemini first → final |
| --- | --- | --- | --- | --- |
| Q05 | List songs by ACDC. | 18 songs | Correct → Correct | Wrong → Correct, two semantic revisions |
| Q08 | How many songs does Metallica have? | 112 | Correct → Correct | Correct → Correct |
| Q01 | List songs by AC/DC. | 18 songs | Correct → Correct | Correct → Correct |
| Q13 | How many songs are there? | 3,503 | Correct → Correct | Correct → Correct |
| Q04 | List songs by Prince. | Empty, with positive-control replay | Correct → Correct | Correct → Correct |

| Metric | Groq | Gemini |
| --- | ---: | ---: |
| Initial questions / HTTP calls | 5 / 5 | 5 / 7 |
| Strict-projection accuracy, first → final | 5/5 → 5/5 | 4/5 → 5/5 |
| Verified extra-column accuracy, first → final | 5/5 → 5/5 | 4/5 → 5/5 |
| Cases corrected / cases refined | N/A (0 refined) | 1/1 |
| Mean / median elapsed, including pacing | 6.566 / 7.899 s | 9.818 / 7.684 s |
| Mean / median elapsed, excluding pacing | 0.742 / 0.746 s | 1.908 / 1.429 s |
| Reported input / output tokens | 1,312 / 453 | 1,851 / 567 |
| Mean input / output tokens per reporting call | 262.4 / 90.6 | 264.43 / 81.0 |
| Availability, authentication, quota or billing errors | 0 | 0 |

All three incorrect 09G provider/question pairs returned the correct final result in this run. Gemini's first ACDC query left the slash unhandled and its first revision repeated the same predicate. Local review raised `incomplete_value_normalization` both times. The second revision used the exact public spelling and returned the 18 reference rows. This trial used three calls and 1,075 input / 347 output tokens. All other trials used one call. No additional initial submissions or repeat trials were made.

The focused run clears the known 09G failures for finalization review. It is one observation per provider and question. Gemini used the entire repair budget for ACDC, so reliability under retries or other spellings remains unmeasured. The canonical AC/DC control uses different wording from 09G Q01, and the total count is new. The historical benchmark and production code were preserved.

Run `.venv/bin/python -m research.regression_09i` without flags to verify the reference plan offline. Reproduce the score with `.venv/bin/python -m research.report_09g research/chinook_09i_results.jsonl`.

## Interpreting the final evidence

| Evidence | What it establishes |
| --- | --- |
| Offline unit, fixture, and scripted-provider checks | Expected local behavior, including read-only enforcement, result equality for known SQL, and controlled correction. The scripted provider supplies canned responses. |
| Historical benchmark | The preserved 15-question evaluation under its original settings, including 13 direct trials per arm and two clarification cases. |
| Batch 09G live comparison | Groq first and final 10/12 and Gemini first and final 10/11 with one unavailable attempt, under independently verified extra-column scoring. Strict scores were 6/12 and 9/11. No correction triggered. |
| Batch 09I focused live retest | Groq 5/5 first and final. Gemini 4/5 first and 5/5 final after two repairs on one case. Strict and verified extra-column scores agreed. Both providers returned genuine empty Prince results. |

Fake-provider counts are whitespace estimates. The 09E and 09H prompt comparisons use local MiniLM WordPiece counts and estimate prompt size only. The 09G and 09I traces record actual token usage where the provider reported it. Missing usage on Gemini's 09G availability failure is excluded from reported token averages. Provider availability is separate from SQL correctness.

The focused 09I final score covers five selected questions per provider, with one initial submission each. It supports closing the known regressions on this fixture. It does not estimate overall accuracy, generation consistency, or performance on other schemas. The 09G, 09I, and historical results retain their original question sets, run conditions, and scoring records.
