"""Detect accidental expansion of the design workspace without spending model tokens."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from threading import Event

import pytest

from studio.design import agent


def test_design_command_uses_disposable_workdir(tmp_path, monkeypatch):
    product = Path(agent.__file__).resolve().parents[2]
    observed = []
    original = subprocess.Popen

    def capture(cmd, **options):
        work = Path(options["cwd"])
        assert cmd[:2] == ["codex", "exec"]
        assert "--ignore-user-config" in cmd
        assert cmd[cmd.index("--sandbox") + 1] == "workspace-write"
        assert "--add-dir" not in cmd
        assert not work.is_relative_to(product)
        assert not work.is_relative_to(tmp_path)
        assert work == Path(cmd[cmd.index("-C") + 1])
        assert Path(options["env"]["TMPDIR"]).is_relative_to(work)
        assert (work / "model.py").read_text() == "initial model"
        assert json.loads((work / "context.json").read_bytes())["name"] == "fixture"
        observed.append(work)
        event = json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "done"}})
        return original(
            [sys.executable, "-IB", "-c", "import sys;sys.stdin.read();print(sys.argv[1])", event], **options
        )

    monkeypatch.setattr(agent.subprocess, "Popen", capture)
    assert agent.run_design(
        tmp_path, "ask", {"name": "fixture"}, "initial model", None, Event(), lambda **kw: None
    ) == ("done", None)
    assert not observed[0].exists()


@pytest.mark.skipif(
    sys.platform != "darwin" or not shutil.which("codex"), reason="macOS and local Codex CLI required"
)
def test_cli_workspace_write_boundary(tmp_path):
    # Exercise the built-in CLI profile without a model request or a real project.
    outside = tmp_path / "outside.txt"
    outside.write_text("untouched")
    work = tmp_path / "task"
    work.mkdir()
    scratch = work / ".tmp"
    scratch.mkdir()
    result = subprocess.run(
        [
            "codex",
            "sandbox",
            "-C",
            str(work),
            "-P",
            ":workspace",
            "-c",
            "sandbox_workspace_write.exclude_slash_tmp=true",
            "-c",
            "sandbox_workspace_write.exclude_tmpdir_env_var=true",
            "--",
            sys.executable,
            "-IB",
            "-c",
            """from pathlib import Path
Path("model.py").write_text("inside")
try:
    Path("../outside.txt").write_text("unexpected")
except PermissionError:
    pass
else:
    raise AssertionError("outside write allowed")
""",
        ],
        cwd=work,
        env={**os.environ, "TMPDIR": str(scratch)},
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    assert (work / "model.py").read_text() == "inside"
    assert outside.read_text() == "untouched"
