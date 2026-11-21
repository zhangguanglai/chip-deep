-- chip-deep raw_data.db schema（Tushare 本地缓存层，两池共用）
-- 导出日期: 2026-09-20 | 数据截止: 20260918 | v3.0 起由 chipdeep/storage/schema.py 执行
--
-- 写入入口: raw_data.TushareLocalProvider（cache-first）
-- 注意: raw_chips 存的是【不复权】价格与筹码分布；除权日会在 raw_daily 产生
--       超过涨跌停限制的价格跳变（已知问题，见 verify_data_quality.py 的越界检查）。
--
-- 【v3.0 变更】
--   1. 加入 IF NOT EXISTS 以便幂等执行（本文件由代码执行，不再只是文档）；
--   2. raw_turnover 此前**只存在于本文件**——raw_data.py 的内联 DDL 漏建此表，
--      导致重建库后 core._read_turnover 抛 "no such table" 并被静默吞掉，
--      turnover_today 静默为 0（paths.py 记载的历史事故原样复现）。现已在代码侧补齐；
--   3. 补 trade_date 单列索引：raw_daily/raw_chips 按交易日过滤原先只能走
--      主键 (ts_code,trade_date) 的覆盖索引全扫（raw_chips 16.3M 行实测 1.44s/次）。

CREATE TABLE IF NOT EXISTS raw_basic (ts_code TEXT PRIMARY KEY, name TEXT, market TEXT, list_date TEXT, total_share REAL);

CREATE TABLE IF NOT EXISTS raw_cal (cal_date TEXT PRIMARY KEY, is_open INTEGER);

CREATE TABLE IF NOT EXISTS raw_chips (ts_code TEXT, trade_date TEXT, price REAL, percent REAL, PRIMARY KEY (ts_code, trade_date, price));

CREATE TABLE IF NOT EXISTS raw_daily (ts_code TEXT, trade_date TEXT, open REAL, high REAL, low REAL, close REAL, vol REAL, amount REAL, PRIMARY KEY (ts_code, trade_date));

CREATE TABLE IF NOT EXISTS raw_perf (ts_code TEXT, trade_date TEXT, weight_avg REAL, winner_rate REAL, PRIMARY KEY (ts_code, trade_date));

CREATE TABLE IF NOT EXISTS raw_turnover ( ts_code TEXT, trade_date TEXT, turnover_rate REAL, PRIMARY KEY (ts_code, trade_date));

CREATE INDEX IF NOT EXISTS idx_raw_daily_date ON raw_daily(trade_date);
CREATE INDEX IF NOT EXISTS idx_raw_chips_date ON raw_chips(trade_date);
CREATE INDEX IF NOT EXISTS idx_raw_perf_date ON raw_perf(trade_date);
CREATE INDEX IF NOT EXISTS idx_raw_turnover_date ON raw_turnover(trade_date);
