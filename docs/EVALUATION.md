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

Use the repository's Linux `.venv` and the documented [local MiniLM setup](TESTING.md#optional-cpu-semantic-retrieval). From the repository root, validate references and regenerate the tables without cloud access.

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
