# Approved requirements

- Deliver an academic prototype in approximately 2–3 weeks using free tools and services, with development and deployment on Linux. Target an i5-10500H with 8 GB RAM and a GTX 1650 Max-Q with 4 GB VRAM.
- Query the predefined Chinook SQLite database. Use Groq as the primary cloud provider and Gemini as the alternative, with automatic fallback and manual selection.
- Combine keyword and semantic schema retrieval using automatically extracted metadata, curated descriptions, and foreign-key paths. Supplement representative samples with bounded, question-aware SQLite text matches tied to their source columns. Classify intent with TF-IDF and logistic regression. Use G-SQL-inspired, schema-aware rules alongside LLM generation.
- Ask for clarification for supported Chinook ranking ambiguities. Review SQL semantics and use execution feedback with a shared maximum of two automatic correction attempts. Validate each candidate before read-only execution.
- Present SQL explanations, retrieved schema and relevance scores, result tables, and automatic charts in a dark chat-and-analytics interface.
- Persist successful workbench results in a bounded SQLite database separate from the read-only query database. Restore saved results without generation, support individual deletion and confirmed clear-all, and export CSV with spreadsheet formula protection and truncation disclosure.
- Evaluate against 10–15 manually verified Chinook questions. The historical benchmark contains 15 cases. The later 09G provider comparison and 09I focused retest use separate question sets and result traces. Conversational follow-ups remain outside this feature freeze. [Evaluation](EVALUATION.md#interpreting-the-final-evidence)

The approved dark workbench layout, visual tokens, and interaction requirements are in [DESIGN.md](DESIGN.md).

## Research reference

H. S. Shalaan, T. H. A. Soliman, and A. M. AbdelAziz, “G-SQL: A Schema-Aware and Rule-Guided Approach for Robust Natural Language to SQL Translation,” *IEEE Access*, vol. 13, pp. 158520–158534, 2025. DOI `10.1109/ACCESS.2025.3607879`. [IEEE Xplore](https://ieeexplore.ieee.org/abstract/document/11153939)

| G-SQL concept | QueryMind adaptation |
| --- | --- |
| Structured schema with tables, columns, keys, and relationships | SQLite extraction and Chinook metadata produce structured schema. BM25 and optional MiniLM select context, and bounded foreign-key paths connect tables. [Schema extraction](../src/schema.py) · [Retrieval](../src/retrieval.py) |
| Rule-guided query construction | Intent and wording rules supply advisory grouping, ranking, comparison, and grain hints to an LLM. The paper uses linguistic parsing and template-driven SQL generation. [Guidance rules](../src/query_guidance.py) · [Generation template](../prompts/generate_sql.txt) |
| Execution-result evaluation | QueryMind independently verifies its own Chinook references and compares returned rows. The paper reports different datasets and methods, so its accuracy figures are outside the QueryMind comparison. [Benchmark methodology](EVALUATION.md) |

Formal research references are IEEE publications. Upstream software and model links record provenance.
