"""The dataset builder and the provisional references command (Phase 6, offline only).

build.py turns the stored camera rows, weather, holidays and waiting-time labels
into one table of 5-minute buckets per checkpoint and direction, split by time
into train, validation, calibration and test blocks. provisional_references.py
computes PROVISIONAL score references and class thresholds for a new detector
version. Both read the database and never write to it.

These modules use pandas and numpy. The API process never imports this package.
"""
