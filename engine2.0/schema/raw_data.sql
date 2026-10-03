-- chip-deep raw_data.db schema（Tushare 本地缓存层，两池共用）
-- 导出日期: 2026-09-20 | 数据截止: 20260918
--
-- 写入入口: raw_data.TushareLocalProvider（cache-first）
-- 注意: raw_chips 存的是【不复权】价格与筹码分布；除权日会在 raw_daily 产生
--       超过涨跌停限制的价格跳变（已知问题，见 verify_data_quality.py 的越界检查）。

CREATE TABLE raw_basic (ts_code TEXT PRIMARY KEY, name TEXT, market TEXT, list_date TEXT, total_share REAL);

CREATE TABLE raw_cal (cal_date TEXT PRIMARY KEY, is_open INTEGER);

CREATE TABLE raw_chips (ts_code TEXT, trade_date TEXT, price REAL, percent REAL, PRIMARY KEY (ts_code, trade_date, price));

CREATE TABLE raw_daily (ts_code TEXT, trade_date TEXT, open REAL, high REAL, low REAL, close REAL, vol REAL, amount REAL, PRIMARY KEY (ts_code, trade_date));

CREATE TABLE raw_perf (ts_code TEXT, trade_date TEXT, weight_avg REAL, winner_rate REAL, PRIMARY KEY (ts_code, trade_date));

CREATE TABLE raw_turnover ( ts_code TEXT, trade_date TEXT, turnover_rate REAL, PRIMARY KEY (ts_code, trade_date));
