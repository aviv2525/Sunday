"""Shared constants and paths for the ML foundation (Step 14B).

This is a design-only-no-more module: everything here backs the historical
training pipeline and the shadow-mode scoring interface described in
docs/step14a_ml_architecture_design.md. Nothing here is wired into the live
Planning Engine (weekly_scheduling_service.py / virtual_shift_service.py).
"""
import os
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]

# The historical shifts.csv/sales.csv/daily_branch_cash.csv used to train on.
# This is deliberately the larger external "New Data" archive (976 distinct
# historical shifts across ~9 weeks), not backend/uploads/ (only 224 distinct
# shifts across 2 weeks -- too thin for a meaningful chronological holdout).
# Overridable for tests/reproducibility.
SOURCE_DATA_DIR = Path(os.getenv("ML_SOURCE_DATA_DIR", r"C:\Users\avivma\Desktop\New Data"))

ARTIFACTS_DIR = BACKEND_ROOT / "ml" / "artifacts"

ALL_TWIN_CATEGORIES = [
    "sales_readiness", "customer_service", "reliability", "teamwork",
    "initiative", "availability", "retention_intent", "physical_readiness",
]

# Same 4 categories twin_scoring.py already treats as having genuine
# operational evidence (see services/twin_scoring.py's own docstring) --
# reused here, not redefined, so the ML reconstruction stays consistent
# with the deterministic system's own documented data-scarcity judgment.
OPERATIONAL_CATEGORIES = ["sales_readiness", "customer_service", "reliability", "physical_readiness"]

ROLE_CATEGORIES = ["shift_manager", "employee"]

VALID_SHIFT_TYPES = ["Morning", "Evening"]

# Fraction of chronologically-sorted historical shifts held out as the
# validation set. Applied as a DATE threshold (not a row-count threshold),
# so every row for a given date falls entirely on one side of the split.
HOLDOUT_FRACTION = 0.15

RANDOM_STATE = 42
