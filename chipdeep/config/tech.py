"""Tech pool config — 科技制造 171 stocks"""
import os, sys
import toml
from chipdeep.paths import CONFIG_TOML, DATA_DIR

cfg = toml.load(CONFIG_TOML)
CODES = [s[1] for s in cfg['batch']['stocks']]
DB = os.path.join(DATA_DIR, 'tech.db')
CGS_STRONG = 10
NAME = "tech"
