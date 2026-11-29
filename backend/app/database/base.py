"""Declarative base class and shared MetaData for every SQLAlchemy model.

All 19 model classes inherit from "Base", so they all register their tables in
one "MetaData" object. That object carries the naming convention of
docs/database_design.md, section 1.1, which is how the models and the
hand-written Alembic migration end up with the same constraint names.

Importing this module does not connect to a database.

Status: written without being run. The Phase 2 tests are its first check.
"""

from datetime import datetime

from sqlalchemy import DateTime, MetaData
from sqlalchemy.orm import DeclarativeBase

# Templates SQLAlchemy uses to name constraints and indexes.
#   pk, fk     : no name is written in a model; the template produces it.
#   ck         : a model passes only the short name, for example
#                CheckConstraint("...", name="guest_role"), and the template
#                adds "ck_<table>_" in front. Because the template contains
#                %(constraint_name)s, a CHECK without a name is an error.
#   uq and ix  : a model passes the full final name, which is used as written.
NAMING_CONVENTION: dict[str, str] = {
    "pk": "pk_%(table_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
}


class Base(DeclarativeBase):
    """Parent class of all models. It holds no table of its own."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)

    # Safety net: every timestamp in this schema is TIMESTAMPTZ (section 1,
    # "Time"). The models state DateTime(timezone=True) explicitly; if one
    # column ever leaves the type out, a "Mapped[datetime]" annotation still
    # becomes TIMESTAMPTZ instead of a timestamp without a time zone.
    type_annotation_map = {
        datetime: DateTime(timezone=True),
    }


# The same object under a module-level name. Alembic's env.py uses it as
# target_metadata, and the tests use it to list the tables.
metadata: MetaData = Base.metadata
