# 医药医疗股票池扩展设计

## Status: Approved

## Decisions

| Decision | Choice | Rationale |
|:--|:--|:--|
| cgs threshold | **Data-driven post-fill** | Not preset; analyze after data collection |
| regime_base | **Data-driven post-fill** | Analyze medical pool historical distribution |
| Entry point | **run_all.py wrapper** | Zero risk to existing run_flywheel_daily.py |
| DB architecture | **Independent medical.db** | Rollback-safe, no schema changes to tech pool |

## Architecture

```
                     run_all.py
                    /          \
    run_flywheel_daily.py     pools/run_medical.py
         (tech pool)            (medical pool)
              |                       |
     data/flywheel.db          data/medical.db
     (170 stocks, 18885 rows)  (50 stocks, ~5700 rows)

Stock pools:
  tech:   170 stocks, regime pooled, cgs_strong=TBD
  medical: 50 stocks, regime pooled independently, cgs_strong=TBD
```

## Star Rating — Medical Preset (placeholder, calibrated post-fill)

| Level | Tech Condition | Medical Preset |
|:--:|:--|:--|
| 5★ | drive_up+Bear+cgs≥10 | accumulate+Bear+cgs≥TBD |
| 4★ | accumulate+Bear / drive_up+cgs≥10 | drive_up+cgs≥TBD / accumulate+cgs≥TBD |
| 3★ | accumulate+cgs≥10 | wash+Bear+cgs≥TBD |
| 2★ | accumulate/wash+Bear | distribute+Bear |
| 1★ | other pattern | other pattern |
| 0 | swap/none | swap/none |

> TBD values to be determined by statistical analysis after medical data is populated.

## Implementation Order

1. Data fill: `python -m pools.run_medical` → medical.db (~2-3h)
2. Analyze cgs distribution → set cgs_strong
3. Analyze regime distribution → set regime_base
4. Create run_all.py
5. Verify medical star accuracy
6. Calibrate thresholds if needed

## Files

| File | Status | Change |
|:--|:--|:--|
| core.py | ✅ Done | `_cgs_strong` param (default=10, tech unchanged) |
| config.toml | ✅ Done | `[pools.medical]` with 50 stocks |
| pools/config_medical.py | ✅ Done | Medical config loader |
| pools/medical_momentum.py | ✅ Done | Independent regime calc |
| pools/run_medical.py | ✅ Done | Daily scan + medical.db |
| run_all.py | ⏳ Pending | Wrapper for dual-pool scan |

## Risks

- Medical stock data fill may encounter same Tushare API speed issues as tech pool
- Post-fill cgs analysis may show no clear threshold → use percentile-based approach
- Medical pool sample size (50 stocks) is smaller → accuracy stats have wider confidence intervals
