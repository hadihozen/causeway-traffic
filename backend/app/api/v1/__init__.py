"""Version 1 of the API: everything served under the fixed prefix /api/v1.

One module per router (health.py, auth.py, users.py, traffic.py); router.py
joins them. This file deliberately imports nothing, so it can never be part
of an import cycle.
"""
