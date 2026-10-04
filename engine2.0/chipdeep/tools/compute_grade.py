# DEPRECATED: grade system removed in v2.5
# Kept as empty no-op to prevent ImportError in legacy imports.
# All grade/A/B/C logic has been deactivated.
# Star rating (1-5) is now the sole decision signal.

def compute_grade(D1, wr, cgs, regime_5d, fused=''):
    """DEPRECATED — returns neutral grade only."""
    return ('?', 'grade deprecated')
