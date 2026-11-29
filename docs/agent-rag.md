# Agent and RAG upgrade
- 500-token parent chunks with 75-token overlap, pooled child embeddings for MiniLM context limits, dense + OR keyword retrieval, RRF and child reranking.
- Metadata scope is enforced before ranking; selected document and CLO filters are optional. Baseline is vector-only with basic source ID validation.
- Improved answers require structured claims, exact quote checks and a second model verification call. This is a heuristic, not proof of entailment. Threshold requires calibration.
- Private raw document storage, version metadata, bounded in-process background indexing, retries, and authorized downloads. New published versions archive the previous version. OCR is optional and requires Tesseract installed separately.
- Agent uses role-specific tool registry and bounded planner (maximum three steps); protected publication is never auto-selected. Explicit confirmation checks owner, section, draft snapshot, expiry and source publication. Grade/enrollment/CLO edits are not supported as agent writes.
- Persistent private conversations, previous user questions as context, revoked-source checks on historical answers.
- Limitations: background indexing is not a durable worker queue; model requests are synchronous, not streaming; true multi-step dependency planning and institutional approval policies require further work. Reindex old documents for new tokenization. Evaluate accuracy and latency on instructor-approved material; no KPI achieved is claimed.
