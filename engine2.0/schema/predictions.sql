-- chip-deep predictions 表 schema（权威参考）
-- 导出日期: 2026-09-20 | 数据截止: 20260918
-- 适用: data/tech.db 与 data/medical.db（两池列名一致，52 列）
--
-- 【已知废弃列】无生产者、无消费者，保留仅为兼容历史记录：
--   struct      —— 全表为空串，core.py 已改由 struct_short 承载
--   cap         —— 全表为 0，cap_short 已取代
--   total       —— 有值但无任何代码读取
--   synergy     —— core.py 已标 deprecated（无数据支撑，display-only）
--   D1_pattern_rec —— NULL 率 99.5%，事实废弃
--
-- 【v1.0 新增持久化列】
--   struct_short TEXT    —— 短线结构短标签（如 短线强势↑↑ / 短线诱多⚠️）
--   cap_short    INTEGER —— 短线仓位档 1..5
--   data_flag    TEXT    —— 数据质量标记；'adj_break' = 除权/异常价格跳变污染
--                            （其 chg5/chg10/correct5/correct10 已置 NULL 剔除出统计）
--
-- 注意: DB 内即为权威实现；本文件经格式整理并补充注释，变更请同步两处。

CREATE TABLE predictions(
  run_id TEXT PRIMARY KEY,
  ts_code TEXT NOT NULL,
  T_day TEXT NOT NULL,
  price_T REAL,
  D1 REAL,
  D1_dir TEXT,
  D1_5d REAL,
  D1_1d REAL,
  D7_label TEXT,
  synergy TEXT,
  wr INTEGER,
  cgs REAL,
  os REAL,
  vol_ratio REAL,
  stars INTEGER,
  struct TEXT,
  cap INTEGER,
  total REAL,
  short_struct TEXT,
  short_aux_json TEXT,
  fused_signal TEXT,
  fused_note TEXT,
  chg5 REAL,
  correct5 INTEGER,
  chg10 REAL,
  correct10 INTEGER,
  created_at TEXT,
  regime_5d REAL,
  grade TEXT,
  grade_note TEXT,
  D1_pattern TEXT,
  D1_label TEXT,
  D1_intensity INTEGER,
  D1_confidence TEXT,
  weight_avg REAL,
  cgs_short REAL,
  wr_delta_3d REAL,
  turnover_today REAL,
  turnover_5d REAL,
  turnover_chg REAL,
  boost_tag TEXT,
  d1_p_slope REAL,
  d1_w_wide REAL,
  d1_cgs_chip REAL,
  D1_pattern_rec TEXT,
  fresh_5 INTEGER,
  D1_5d_pattern TEXT,
  cgs_tier TEXT,
  os_tag TEXT,
  struct_short TEXT,
  cap_short INTEGER,
  data_flag TEXT
);

CREATE INDEX idx_struct ON predictions(struct);
CREATE INDEX idx_stars ON predictions(stars);
CREATE INDEX idx_fused ON predictions(fused_signal);
CREATE INDEX idx_Tday ON predictions(T_day);
