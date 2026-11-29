## backend/alembic/script.py.mako
## Template that "alembic revision" fills in to start a new migration file.
## Lines that begin with two hash signs, like these, are template comments and
## do not appear in the file that is created.
##
## In this project a migration is written by hand and its file is named by
## hand: 0002_<what_changes>.py with revision = "0002" and
## down_revision = "0001", and so on. To let Alembic create the empty file:
##     alembic -c backend\alembic.ini revision --rev-id 0002 -m "what changes"
## then rename the file it creates to the four-digit form if needed, and write
## upgrade() and downgrade() by hand. Every constraint and index name is
## written in full inside op.f("..."), as in 0001_initial_schema.py.
##
## Status: written without being run.
"""${message}

Revision ID: ${up_revision}
Revises: ${down_revision | comma,n}
Create Date: ${create_date}
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
${imports if imports else ""}

# Revision identifiers, used by Alembic to put the migrations in order.
revision: str = ${repr(up_revision)}
down_revision: str | Sequence[str] | None = ${repr(down_revision)}
branch_labels: str | Sequence[str] | None = ${repr(branch_labels)}
depends_on: str | Sequence[str] | None = ${repr(depends_on)}


def upgrade() -> None:
    """Apply this change to the database."""
    ${upgrades if upgrades else "pass"}


def downgrade() -> None:
    """Undo this change, leaving the database as the previous migration left it."""
    ${downgrades if downgrades else "pass"}
