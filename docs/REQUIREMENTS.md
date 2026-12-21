# Approved requirements

- Deliver an academic prototype in approximately 2–3 weeks using free tools and services, with development and deployment on Linux. Target an i5-10500H with 8 GB RAM and a GTX 1650 Max-Q with 4 GB VRAM.
- Query the predefined Chinook SQLite database. Use Groq as the primary cloud provider and Gemini as the alternative, with automatic fallback and manual selection.
- Combine keyword and semantic schema retrieval using automatically extracted metadata, curated descriptions, and foreign-key paths. Classify intent with TF-IDF and logistic regression. Use G-SQL-inspired, schema-aware rules alongside LLM generation.
- Ask for clarification when questions are ambiguous. Review SQL semantics and use execution feedback with a shared maximum of two automatic correction attempts. Validate each candidate before read-only execution.
- Present SQL explanations, retrieved schema and relevance scores, result tables, and automatic charts in a dark chat-and-analytics interface.
- Persist successful workbench results in a bounded SQLite database separate from the read-only query database. Restore saved results without generation, support individual deletion and confirmed clear-all, and export CSV with spreadsheet formula protection and truncation disclosure.
- Evaluate against 10–15 manually verified Chinook questions. Add conversational follow-ups only if the essential features are complete.

The approved dark workbench layout, visual tokens, and interaction requirements are in [DESIGN.md](DESIGN.md).

## Research reference

The primary base paper is [G-SQL: A Schema-Aware and Rule-Guided Approach for Robust Natural Language to SQL Translation](https://ieeexplore.ieee.org/abstract/document/11153939). Formal research references must be IEEE publications. Upstream source and setup links record software provenance.
