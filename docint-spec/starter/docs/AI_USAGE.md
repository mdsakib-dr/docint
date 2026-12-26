# AI-assisted development disclosure

This project is developed with Claude (Anthropic) as a coding assistant. This file is updated
each day and will include the prompts used.

## Day 1 — ingestion, schema, infrastructure

**What the AI did:** generated the repository scaffold, Docker Compose, Postgres schema and ORM
models, the PDF/image/spreadsheet ingestion code, and the automated tests; ran the tests; found
and fixed two defects during verification (see below).

**Human decisions / direction:** assignment requirements, 5-day plan, technology choices
(Python backend instead of NestJS, PostgreSQL + pgvector, Celery/Redis), scope of Day 1.

**Defects caught by running the code rather than by reading it:**
1. ORM models used plain strings for Postgres enum columns; the first `INSERT` failed with
   `column "kind" is of type file_kind but expression is of type character varying`. Fixed with
   native enum mappings.
2. A test helper drew text outside a small image, producing a false failure; the test was fixed
   (the pipeline was correct).

**Prompt used (Day 1):** "Day 1: Repo, Docker Compose, schema, ingestion pipelines for all file
types" following the assignment text and the plan agreed in the previous message.

**Review note:** all AI-generated code should be read and understood by the submitter before
submission; the evaluation numbers in the final report must come from the evaluation script, not
from this document.
