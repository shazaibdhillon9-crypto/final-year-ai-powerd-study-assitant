# AI-Powered Academic Study Assistant

Implementation foundation for the revised university FYP proposal. This is a development prototype, not a completed institutional LMS.

## Run locally (Docker Desktop)
1. Copy .env.example to .env. Set a random JWT_SECRET (32+ characters) and strong ADMIN_PASSWORD.
2. Run docker compose up --build -d
3. Run docker compose exec ollama ollama pull mistral:7b-instruct-v0.3-q4_K_M
4. Open http://localhost:8080 and sign in as admin@study.local with your configured password.
5. Create a section, create instructor and student accounts, enroll both in the section. Sign in as instructor to upload a document and publish its draft; sign in as student to ask questions.

The first embedding/reranking request downloads models; allow network access and sufficient RAM. Do not expose this development deployment publicly.

## Included
- React/Tailwind workspace, FastAPI, SQLAlchemy, PostgreSQL/pgvector, JWT/Argon2.
- Admin account provisioning and section membership; scoped record creation/read and draft publishing; audit entries.
- Generic academic records for LMS and OBE concepts (not complete assessment workflows).
- PDF/PPTX/DOCX/TXT parsing, dense retrieval, PostgreSQL keyword retrieval, RRF, cross-encoder reranking, Ollama/LangChain answer generation, citation ID checks and abstention.
- Standalone OBE formula helpers and unit tests.
- Docker Compose and Nginx.

## Original foundation gaps (partially addressed by advanced workflow update below)
Typed linked academic entities, update/search/archive workflows, password reset, gradebook, quiz scoring, submission deadlines and rubrics, attendance corrections, personal study generation, notifications, persistent OBE mapping/evidence/CQI reports, role-scoped LLM agent, raw file/version management, true tokenizer-aware chunking, claim-level citation entailment, evaluation harness and approved gold set, Playwright/security/load testing, backups and pilot sign-off remain incomplete. Current generic records are scaffolding, not substitutes for these features. RAG threshold is provisional and must be calibrated. No performance or accuracy target has been verified.

## Tests
Run python -m pytest with dependencies installed. API and UI integration tests are still required.

## Advanced workflow update
Open a section to use the assessment builder, submissions, quiz scoring, grade release, gradebook, CLO approval and attainment, attendance and explicit AI tool panel. These use typed assessment tables rather than generic records. The agent is an explicit tool dispatcher, not autonomous model-driven planning. CI is configured but runtime results must be checked. See docs/production-readiness.md for remaining release gates.

CSV report endpoints: /api/reports/{section}/{gradebook|attendance|attainment}.csv (Bearer token required). CQI drafts: POST /api/reports/cqi. Evaluation: python -m scripts.evaluate_rag gold.jsonl results.json. Do not commit private student records or evaluation datasets to this public repository.
