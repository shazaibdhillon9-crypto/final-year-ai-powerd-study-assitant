# Release gates
This is an academic development release, not production certification.
- Run CI and Docker with PostgreSQL and Ollama; inspect logs and migrations.
- Replace development secrets; use HTTPS, private DB networking, rate limiting, monitoring, and encrypted backups.
- Add Alembic migrations, password recovery, account lifecycle, institution-level isolation and audit retention.
- Validate concurrency, assessment rubric, enrollment lifecycle, accessibility and browser E2E.
- Validate course/section scope for every action and test adversarial RAG prompt injection.
- Instructor sign-off for CLO/PLO mapping and threshold. Current aggregation is section-scoped and PLO codes are not an approved program library.
- Collect 150 approved questions, freeze splits, measure recall, citation precision, grounded correctness, abstention and latency. No fabricated metrics.
- Obtain pilot consent, usability feedback and advisor approval before accepting final delivery.
