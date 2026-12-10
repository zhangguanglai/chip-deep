"""scripts/deploy.sh 的静态与运行时契约测试（TASK-0005 / GitHub Issue #12）。

覆盖验收项：

* 静态断言（AC-2）：``set -euo pipefail``、``flock`` 并发互斥、回滚使用
  **显式旧镜像引用**（``chipdeep:prev-<UTC>`` tag 或 ``sha256:`` digest，而非浮动
  ``latest``）、回滚后**再次**健康检查、回滚失败**退出非 0**、``--dry-run`` 分支
  存在且先于任何副作用。
* 运行时断言（AC-3，PATH stub，**不需要 docker**）：``--dry-run`` 不调用
  ``git``/``docker`` 且不创建锁文件；锁冲突 ``exit 3``；部署成功 ``exit 0``；
  健康检查失败但回滚成功 ``exit 1``；回滚失败 ``exit 4``。

测试完全离线、不碰 ``data/``、不启停容器；临时文件全部写在
``tempfile.TemporaryDirectory()`` 里。无 bash 的 Windows 环境按 AC-3 规则
显式 skip 并写明原因（运行时断言需在 Linux/CI 复验）。

运行：

    python tests/test_deploy_script.py -v
    python -m unittest discover -s tests -v
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows 无 fcntl
    fcntl = None

REPO_ROOT = Path(__file__).resolve().parent.parent
DEPLOY_SH = REPO_ROOT / "scripts" / "deploy.sh"
BASH = shutil.which("bash")

# 脚本里的副作用语句（用于断言 --dry-run 分支出现在它们之前）。
_SIDE_EFFECT_RE = re.compile(r"^(?::|cd|exec|git|docker|flock|trap|mkdir)\s")

# 函数定义（函数体不算顶层执行语句；函数只在被调用时才产生副作用）。
_FUNCTION_DEF_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\(\)\s*\{")


def _code_lines(script):
    """去掉空行与注释，返回 [(行号, 去空白内容)]。"""
    rows = []
    for number, line in enumerate(script.splitlines(), 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        rows.append((number, stripped))
    return rows


class DeployScriptStaticTests(unittest.TestCase):
    """只读取 deploy.sh 文本，不依赖 bash / docker。"""

    @classmethod
    def setUpClass(cls):
        cls.script = DEPLOY_SH.read_text(encoding="utf-8")
        cls.code = _code_lines(cls.script)

    def _function_body(self, name):
        lines = self.script.splitlines()
        for index, line in enumerate(lines):
            pattern = rf"^{re.escape(name)}\(\)\s*\{{"
            if re.match(pattern, line):
                body = []
                for inner in lines[index + 1:]:
                    if inner.rstrip() == "}":
                        return "\n".join(body)
                    body.append(inner)
                break
        raise AssertionError(f"deploy.sh 中未找到函数 {name}()")

    def _dry_run_plan(self):
        start = self.script.index("DRY-RUN plan")
        end = self.script.index("\nEOF\n", start)
        return self.script[start:end]

    def test_ac2_strict_mode(self):
        self.assertRegex(self.script, r"(?m)^set -euo pipefail$")

    def test_ac2_flock_mutex(self):
        self.assertIn('flock -w "$LOCK_WAIT" 9', self.script)
        self.assertIn('LOCK_FILE="${DEPLOY_LOCK_FILE:-/var/lock/chipdeep-deploy.lock}"', self.script)
        self.assertIn("another deploy is running", self.script)
        self.assertIn("trap release_lock EXIT", self.script)
        self.assertRegex(self.script, r"(?m)^  exit 3$")

    def test_ac2_rollback_uses_explicit_previous_image_reference(self):
        body = self._function_body("rollback")
        # 回滚源必须是显式旧镜像引用（prev_ref = chipdeep:prev-<UTC> 或 sha256:）。
        self.assertIn('docker tag "$prev_ref" "$IMAGE_TAG"', body)
        self.assertIn("chipdeep:prev-", self.script)
        # 禁止把浮动的 chipdeep:latest 直接当作回滚源。
        self.assertNotRegex(body, r"docker tag\s+chipdeep:latest")

    def test_ac2_rollback_recreates_container_and_rechecks_health(self):
        body = self._function_body("rollback")
        self.assertIn("up -d --force-recreate", body)
        self.assertIn("wait_healthy", body)
        self.assertIn("health_check --post-deploy", self.script)

    def test_ac2_rollback_failure_is_non_zero(self):
        body = self._function_body("rollback")
        self.assertGreaterEqual(body.count("return 4"), 3, "回滚各失败分支都必须返回 4")
        self.assertNotIn("|| true", body, "回滚失败不得被 || true 吞掉")
        self.assertIn("ROLLBACK FAILED", body)
        self.assertIn('if rollback "$PREV_REF" "$PREV_SHA"; then', self.script)
        self.assertRegex(self.script, r"(?m)^  exit 4$")

    def _function_spans(self):
        """返回函数定义占据的行下标区间 [(start, end)]（函数体不参与顶层副作用判定）。"""
        lines = self.script.splitlines()
        spans = []
        for index, line in enumerate(lines):
            if not _FUNCTION_DEF_RE.match(line):
                continue
            for inner in range(index + 1, len(lines)):
                if lines[inner].rstrip() == "}":
                    spans.append((index, inner))
                    break
        return spans

    def _top_level_code(self):
        spans = self._function_spans()
        for number, text in self.code:
            index = number - 1
            if any(start <= index <= end for start, end in spans):
                continue
            yield number, text

    def test_ac3_dry_run_branch_precedes_side_effects(self):
        dry_line = None
        for number, text in self.code:
            if text.startswith('if [ "$DRY_RUN" -eq 1 ]; then'):
                dry_line = number
                break
        self.assertIsNotNone(dry_line, "deploy.sh 缺少 --dry-run 分支")

        first_effect = None
        for number, text in self._top_level_code():
            if _SIDE_EFFECT_RE.match(text):
                first_effect = number
                break
        self.assertIsNotNone(first_effect)
        self.assertLess(dry_line, first_effect, "--dry-run 分支必须早于任何顶层副作用")

        for number, text in self.code:
            if "DRY_RUN=1" in text or text.startswith("--dry-run)"):
                self.assertLess(number, first_effect, "参数解析必须早于副作用")

    def test_ac3_dry_run_plan_is_complete(self):
        plan = self._dry_run_plan()
        for needle in (
            "git fetch --depth 1 origin main",
            "docker compose build",
            "docker compose up -d --force-recreate",
            "health_check --post-deploy",
            "flock",
            "exit 3",
            "exit 4",
        ):
            self.assertIn(needle, plan, f"dry-run 计划缺少步骤：{needle}")

    def test_default_no_argument_deploy_preserved_for_cd(self):
        # .github/workflows/cd.yml 无参调用 `bash /opt/chipdeep/scripts/deploy.sh`。
        self.assertIn('DEPLOY_ROOT="${DEPLOY_ROOT:-/opt/chipdeep}"', self.script)
        self.assertIn("git reset --hard origin/main", self.script)
        self.assertRegex(self.script, r"(?m)^DRY_RUN=0$")


@unittest.skipUnless(
    BASH is not None,
    "本环境无 bash（Windows 等），AC-1 语法检查跳过；需在 Linux/CI 执行",
)
class DeployScriptSyntaxTests(unittest.TestCase):
    def test_ac1_bash_syntax(self):
        proc = subprocess.run(
            [BASH, "-n", str(DEPLOY_SH)],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)


_DOCKER_STUB = r"""#!/bin/sh
printf 'docker %s\n' "$*" >> "$STUB_LOG"
if [ "${1:-}" = "inspect" ]; then
  printf '%s\n' "${STUB_PREV_IMAGE:-}"
  exit 0
fi
if [ "${1:-}" = "compose" ]; then
  case "${2:-}" in
    ps)
      printf '%s\n' "${STUB_PS_OUTPUT:-}"
      exit 0
      ;;
    build)
      exit "${STUB_BUILD_EXIT:-0}"
      ;;
    up)
      count=0
      if [ -f "$STUB_UP_COUNTER" ]; then
        count=$(cat "$STUB_UP_COUNTER")
      fi
      count=$((count + 1))
      printf '%s\n' "$count" > "$STUB_UP_COUNTER"
      if [ "$count" -le "${STUB_UP_FAIL_TIMES:-0}" ]; then
        printf 'stub compose up FAILED (call %s)\n' "$count"
        exit 1
      fi
      exit 0
      ;;
    exec)
      case "$*" in
        *health_check*)
          count=0
          if [ -f "$STUB_HEALTH_COUNTER" ]; then
            count=$(cat "$STUB_HEALTH_COUNTER")
          fi
          count=$((count + 1))
          printf '%s\n' "$count" > "$STUB_HEALTH_COUNTER"
          if [ "$count" -le "${STUB_HEALTH_FAIL_UNTIL:-0}" ]; then
            printf 'stub health_check FAILED (call %s)\n' "$count"
            exit 1
          fi
          exit 0
          ;;
      esac
      exit 0
      ;;
  esac
fi
exit 0
"""

_GIT_STUB = r"""#!/bin/sh
printf 'git %s\n' "$*" >> "$STUB_LOG"
if [ "${1:-}" = "rev-parse" ]; then
  printf '%s\n' "${STUB_SHA:-deadbeefcafe}"
fi
exit 0
"""


@unittest.skipUnless(
    BASH is not None,
    "本环境无 bash（Windows 等），PATH stub 运行时用例按 AC-3 规则跳过；"
    "dry-run/锁/回滚语义需在 Linux 或 CI 复验",
)
@unittest.skipUnless(
    os.name == "posix",
    "PATH stub 运行时用例依赖 POSIX shell 执行；Windows 下跳过并在测试报告中说明",
)
class DeployScriptRuntimeTests(unittest.TestCase):
    """用 PATH stub 替换 docker/git，验证真实脚本的控制流与退出码。"""

    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory(prefix="deploy-test-")
        self.tmp = Path(self._tmpdir.name)
        self.bin_dir = self.tmp / "bin"
        self.bin_dir.mkdir()
        self.repo_dir = self.tmp / "repo"
        self.repo_dir.mkdir()
        self.log = self.tmp / "stub.log"
        self.health_counter = self.tmp / "health_calls"
        self.up_counter = self.tmp / "up_calls"
        self.lock_file = self.tmp / "deploy.lock"
        self.state_dir = self.tmp / "state"
        self._write_stub("docker", _DOCKER_STUB)
        self._write_stub("git", _GIT_STUB)

    def tearDown(self):
        self._tmpdir.cleanup()

    def _write_stub(self, name, body):
        path = self.bin_dir / name
        path.write_text(body, encoding="utf-8")
        path.chmod(0o755)

    def _env(self, **overrides):
        env = os.environ.copy()
        env.update(
            {
                "PATH": f"{self.bin_dir}{os.pathsep}{env.get('PATH', '')}",
                "STUB_LOG": str(self.log),
                "STUB_HEALTH_COUNTER": str(self.health_counter),
                "STUB_HEALTH_FAIL_UNTIL": "0",
                "STUB_UP_COUNTER": str(self.up_counter),
                "STUB_UP_FAIL_TIMES": "0",
                "STUB_BUILD_EXIT": "0",
                "STUB_PS_OUTPUT": "",
                "STUB_PREV_IMAGE": "sha256:" + "1" * 64,
                "STUB_SHA": "cafebabe00000000000000000000000000000000",
                "DEPLOY_ROOT": str(self.repo_dir),
                "DEPLOY_LOCK_FILE": str(self.lock_file),
                "DEPLOY_STATE_DIR": str(self.state_dir),
                "DEPLOY_LOCK_WAIT": "1",
                "DEPLOY_HEALTH_TRIES": "1",
                "DEPLOY_SETTLE_SECONDS": "0",
                "DEPLOY_HEALTH_INTERVAL": "0",
            }
        )
        for key, value in overrides.items():
            env[key] = str(value)
        return env

    def _run(self, *args, **overrides):
        return subprocess.run(
            [BASH, str(DEPLOY_SH), *args],
            check=False,
            cwd=str(self.tmp),
            env=self._env(**overrides),
            capture_output=True,
            text=True,
            timeout=120,
        )

    def _log_text(self):
        return self.log.read_text(encoding="utf-8") if self.log.exists() else ""

    def test_ac3_dry_run_has_no_side_effects(self):
        missing_repo = self.tmp / "missing-repo"
        result = self._run("--dry-run", DEPLOY_ROOT=str(missing_repo))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("DRY-RUN plan", result.stdout)
        self.assertIn("docker compose build chipdeep", result.stdout)
        self.assertIn("docker compose up -d --force-recreate chipdeep", result.stdout)
        self.assertIn("health_check --post-deploy", result.stdout)
        self.assertEqual(self._log_text(), "", "--dry-run 不得调用 git/docker")
        self.assertFalse(self.lock_file.exists(), "--dry-run 不得创建锁文件")
        self.assertFalse(missing_repo.exists(), "--dry-run 不得 cd 进 DEPLOY_ROOT")

    def test_unknown_argument_exits_2(self):
        result = self._run("--bogus")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("unknown argument", result.stderr)

    def test_full_deploy_success_exits_0_and_records_sha(self):
        result = self._run()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("SUCCESS", result.stdout)
        state_sha = (self.state_dir / "deployed_sha").read_text(encoding="utf-8").strip()
        self.assertEqual(state_sha, "cafebabe00000000000000000000000000000000")
        log = self._log_text()
        self.assertIn("docker compose build chipdeep", log)
        self.assertIn("docker compose up -d --force-recreate chipdeep", log)
        self.assertIn("docker tag sha256:", log)
        self.assertIn("chipdeep:prev-", log)

    def test_second_run_at_same_sha_is_noop(self):
        first = self._run()
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        before = self._log_text()
        second = self._run(STUB_PS_OUTPUT="running-container-id")
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertIn("no-op", second.stdout)
        delta = self._log_text()[len(before):]
        self.assertNotIn("docker compose build", delta)
        self.assertNotIn("up -d", delta)

    def test_health_failure_then_successful_rollback_exits_1(self):
        result = self._run(STUB_HEALTH_FAIL_UNTIL="1")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("ROLLBACK OK", result.stderr)
        log = self._log_text()
        self.assertIn("docker tag chipdeep:prev-", log)
        self.assertIn("docker compose up -d --force-recreate chipdeep", log)
        calls = int(self.health_counter.read_text(encoding="utf-8").strip())
        self.assertEqual(calls, 2, "回滚后必须再次健康检查")

    def test_rollback_failure_exits_4(self):
        result = self._run(STUB_HEALTH_FAIL_UNTIL="9")
        self.assertEqual(result.returncode, 4, result.stdout + result.stderr)
        self.assertIn("ROLLBACK FAILED", result.stderr)
        self.assertIn("health check still failing after rollback", result.stderr)

    def test_up_failure_rolls_back_then_exits_1(self):
        result = self._run(STUB_UP_FAIL_TIMES="1")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("UP FAILED, rolling back", result.stderr)
        self.assertIn("ROLLBACK OK", result.stderr)

    def test_build_failure_leaves_container_untouched(self):
        result = self._run(STUB_BUILD_EXIT="1")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("BUILD FAILED", result.stderr)
        self.assertNotIn("docker compose up", self._log_text())

    @unittest.skipUnless(fcntl is not None, "Windows 无 fcntl，锁冲突用例跳过")
    def test_concurrent_deploy_exits_3(self):
        self.lock_file.touch()
        with open(self.lock_file, "r+", encoding="utf-8") as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                result = self._run(DEPLOY_LOCK_WAIT="1")
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn("another deploy is running", result.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
