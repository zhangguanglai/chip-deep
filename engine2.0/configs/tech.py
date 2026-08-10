"""Tech pool config — 科技制造 171 stocks"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import toml

cfg = toml.load(os.path.join(os.path.dirname(__file__), '..', 'config.toml'))
CODES = [s[1] for s in cfg['batch']['stocks']]
DB = os.path.join(os.path.dirname(__file__), '..', 'data', 'tech.db')
CGS_STRONG = 10
NAME = "tech"
