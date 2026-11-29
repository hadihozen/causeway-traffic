-- database/init.sql
-- First-start preparation of the local PostgreSQL server.
--
-- WHEN THIS RUNS
--   The postgres Docker image runs this file exactly once: the first time
--   the db service starts with an EMPTY data volume (causeway_pgdata).
--   It does not run again on later starts. Editing this file therefore has
--   no effect on a database that already exists.
--
-- WHAT EXISTS BEFORE THIS RUNS
--   The image has already created, from the variables in .env:
--     - the application role      POSTGRES_USER  (causeway)
--     - the development database  POSTGRES_DB    (causeway_traffic)
--   This script is executed as that role, connected to that database.
--
-- WHAT THIS FILE DOES
--   It creates the separate test database and nothing else.
--
-- WHAT THIS FILE MUST NOT DO
--   - It creates no tables. The schema is managed only by Alembic
--     migrations (written in Phase 2), so that the development database,
--     the test database and the production database are all built by the
--     same reviewed steps.
--   - It inserts no rows. Reference data (checkpoints, cameras) comes from
--     database/seed.sql, which is added in Phase 2.

-- Why a separate test database:
--   Automated tests create and delete rows freely. They must never be able
--   to touch collected data, so they get their own database on the same
--   server.
--
-- Why this is a plain statement:
--   CREATE DATABASE cannot run inside a transaction block or a DO block,
--   so it cannot be wrapped in "create only if missing" logic here. That is
--   safe because this file only ever runs on an empty volume, where the
--   database cannot exist yet.
--
-- Owner:
--   No OWNER clause is given, so the owner is the role that runs the
--   statement. That is the application role (see above), which is what the
--   design requires. It stays correct even if POSTGRES_USER is changed.
--
-- Name:
--   causeway_traffic_test is a fixed name (docs/architecture.md, section
--   5.1). POSTGRES_TEST_DB and TEST_DATABASE_URL in .env must use the same
--   name.
CREATE DATABASE causeway_traffic_test;

COMMENT ON DATABASE causeway_traffic_test IS
    'Used only by automated tests. Never holds collected or real data.';

-- If the data volume already existed before this file was added, create
-- the test database by hand instead (PowerShell, from the project root):
--   docker compose exec db createdb -U causeway causeway_traffic_test
