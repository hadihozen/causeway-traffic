"""The HTTP layer of the backend: dependencies (deps.py) and the versioned routers (v1/).

Routers call services, services call repositories, repositories use the
models; never the other way round. This file deliberately imports nothing, so
it can never be part of an import cycle.
"""
