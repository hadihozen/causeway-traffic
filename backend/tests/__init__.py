"""Automated tests of the backend.

This file makes "tests" a package, so one test module can import the shared
factories with "from tests.factories import make_user".

Run the tests from the project root (PowerShell, virtual environment active):
    python -m pytest backend\\tests
The database tests use the test database only (causeway_traffic_test) and are
skipped, with a reason, when PostgreSQL is not running.
"""
