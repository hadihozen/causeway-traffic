"""Phase 7 training and evaluation of the congestion forecasters (contract section 2.2).

The package holds the dataset loader, the shared feature code, the three
forecasters (historical average, Random Forest, LSTM) and the persistence
baseline, the metrics, the calibration, the artifact files, and the three
commands: training, the final run on the test block, and the inference
benchmark. The worker uses only artifacts, features and predictors from here.

This file imports nothing on purpose: importing the package must never load
pandas, scikit-learn or PyTorch.
"""
