"""subscription.py 와 guard-agent-model.sh 시험. 실제 subscription.json 은 건드리지 않는다."""
import json
import os
import subprocess
import tempfile
import unittest

HOOKS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUB = os.path.join(HOOKS, "subscription.py")
GUARD = os.path.join(HOOKS, "guard-agent-model.sh")
EXC = '위임 예외: 사용자 지정 (MM-DD 사용자 "다른 모델로 해")'


def run(cmd, env_file, stdin=None):
    env = dict(os.environ, CLAUDE_SUBSCRIPTION_FILE=env_file)
    return subprocess.run(cmd, input=stdin, capture_output=True, text=True, env=env)


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "subscription.json")

    def write(self, codex="none", claude="max", raw=None):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(raw if raw is not None else json.dumps({"claude": claude, "codex": codex}))


class SubscriptionPy(Base):
    def worker(self):
        r = run(["/usr/bin/python3", SUB, "worker"], self.path)
        self.assertEqual(r.returncode, 0)
        return r.stdout.strip()

    def test_values(self):
        for codex, want in (("none", "claude"), ("plus", "claude"), ("pro", "codex")):
            self.write(codex=codex)
            self.assertEqual(self.worker(), want, codex)

    def test_claude_value_does_not_decide_worker(self):
        for claude in ("none", "pro", "max", "ultra"):
            self.write(codex="none", claude=claude)
            self.assertEqual(self.worker(), "claude", claude)

    def test_missing_file(self):
        self.assertEqual(self.worker(), "unknown")
        r = run(["/usr/bin/python3", SUB, "line"], self.path)
        self.assertEqual(r.returncode, 0)
        self.assertIn("없다", r.stdout)

    def test_broken_json(self):
        self.write(raw="{not json")
        self.assertEqual(self.worker(), "unknown")
        r = run(["/usr/bin/python3", SUB, "line"], self.path)
        self.assertEqual(r.returncode, 0)
        self.assertIn("읽지 못했다", r.stdout)

    def test_unknown_values(self):
        self.write(codex="team")
        self.assertEqual(self.worker(), "unknown")
        self.write(claude="free")
        self.assertEqual(self.worker(), "unknown")
        r = run(["/usr/bin/python3", SUB, "line"], self.path)
        self.assertIn("claude", r.stdout)

    def test_line(self):
        self.write(codex="none", claude="ultra")
        r = run(["/usr/bin/python3", SUB, "line"], self.path)
        self.assertEqual(
            r.stdout.strip(),
            "[구독] 클로드 Ultra · 코덱스 없음 → 기본 위임처: Claude 서브에이전트 "
            "(바뀌면 ~/.claude/subscription.json 만 고친다)")
        self.write(codex="pro")
        self.assertIn("Codex 하네스", run(["/usr/bin/python3", SUB, "line"], self.path).stdout)


class GuardAgentModel(Base):
    def guard(self, prompt="일을 해라", model="sonnet", subagent_type="general-purpose"):
        ti = {"prompt": prompt, "subagent_type": subagent_type}
        if model is not None:
            ti["model"] = model
        return run(["bash", GUARD], self.path, json.dumps({"tool_input": ti}))

    def test_claude_default_passes_without_exception_line(self):
        for codex in ("none", "plus"):
            self.write(codex=codex)
            self.assertEqual(self.guard().returncode, 0, codex)

    def test_pro_needs_exception_line(self):
        self.write(codex="pro")
        r = self.guard()
        self.assertEqual(r.returncode, 2)
        self.assertIn("위임 예외", r.stderr)
        self.assertEqual(self.guard(prompt=EXC + "\n일").returncode, 0)

    def test_unknown_blocks_and_names_path(self):
        self.write(raw="{broken")
        r = self.guard()
        self.assertEqual(r.returncode, 2)
        self.assertIn("subscription.json", r.stderr)
        self.assertIn("읽지 못해", r.stderr.splitlines()[0])
        self.assertEqual(self.guard(prompt=EXC).returncode, 0)

    def test_model_required_in_every_case(self):
        for codex in ("none", "plus", "pro"):
            self.write(codex=codex)
            r = self.guard(model=None)
            self.assertEqual(r.returncode, 2, codex)
            self.assertIn("model", r.stderr)
        self.write(raw="{broken")
        self.assertEqual(self.guard(model=None).returncode, 2)

    def test_fork_passes(self):
        for codex in ("none", "pro"):
            self.write(codex=codex)
            self.assertEqual(self.guard(model=None, subagent_type="fork").returncode, 0)


if __name__ == "__main__":
    unittest.main()
