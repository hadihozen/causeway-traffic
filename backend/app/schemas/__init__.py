"""Pydantic schemas: the shapes of the JSON bodies the API accepts and returns.

One module per area: common.py (errors, shared types, the user, health),
auth.py, users.py and traffic.py. This file deliberately imports nothing, so
it can never be part of an import cycle; code imports the module it needs,
for example "from app.schemas.common import UserResponse".
"""
