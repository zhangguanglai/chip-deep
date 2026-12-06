"""TASK-0006：桥接冒烟用例（纯路径逻辑，不依赖数据与网络）。"""

import unittest
from pathlib import Path


class TestBridgeSmoke(unittest.TestCase):
    def test_resolve_normalizes_parent(self):
        base = Path("/tmp/bridge")
        self.assertEqual(str((base / "a" / ".." / "b").resolve()), str((base / "b").resolve()))


if __name__ == "__main__":
    unittest.main()
