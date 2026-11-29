"""Computer-vision and scoring code shared by the worker, the ML tools and the API (Phase 5).

This file imports nothing on purpose. The API process imports app.ml.scoring,
and importing this package must not pull in numpy, OpenCV, PyTorch or
Ultralytics behind its back (contract, CV-API import rule).
"""
