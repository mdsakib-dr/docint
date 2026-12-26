# Starter (Day 1 code)

This is the Day 1 repository: Docker Compose, Postgres schema (001), PDF/image/spreadsheet ingestion
and 34 tests. Specs live one level up in `../` (or copy them into `docs/spec/` of your repo).

First steps on your machine:
1. `cp .env.example .env && docker compose up --build`   (verifies the container build and pgvector)
2. `docker compose run --rm api pytest`                    (tests were run on unpinned sandbox versions - see ../04_ingestion_spec.md G9)
3. Copy `../migrations/002_extraction_recon.sql` into `backend/migrations/` and re-create the DB volume.
4. Follow `../12_build_plan.md`, Day 2.

`git init` and commit this as your starting point; the original Day 1 commit message was
"Day 1: scaffold, Docker Compose, Postgres schema, PDF/image/spreadsheet ingestion, tests".
