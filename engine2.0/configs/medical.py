"""Medical pool config — 化学制药+生物制药 215 stocks"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pools.config_medical import MEDICAL_CODES
CODES = MEDICAL_CODES
DB = os.path.join(os.path.dirname(__file__), '..', 'data', 'medical.db')
CGS_STRONG = 5
NAME = "medical"
