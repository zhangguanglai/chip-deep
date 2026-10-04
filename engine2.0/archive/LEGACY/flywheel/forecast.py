"""forecast.py — DEPRECATED: prediction data is stored in data/flywheel.db directly.
Use data/flywheel.db (predictions table) instead of JSONL files."""
import sys, os
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
from logging_setup import get_logger
log = get_logger(__name__)
log.warning("forecast.py is deprecated. Predictions are in data/flywheel.db")
