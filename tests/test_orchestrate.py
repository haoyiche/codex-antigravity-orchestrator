"""Offline unit tests for Codex x Antigravity orchestrate.py."""

from __future__ import annotations

import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

SCRIPTS_DIR = (
    Path(__file__).resolve().parent.parent
    / "skills"
    / "dual-engine"
    / "scripts"
)
sys.path.insert(0, str(SCRIPTS_DIR))

import orchestrate  # noqa: E402


def _cp(args: list[str], stdout: str = "", stderr: str = "", returncode: int = 0) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=args, returncode=returncode, stdout=stdout, stderr=stderr)


class TestBackendAndHelpers(unittest.TestCase):
    def test_render_template_preserves_braces_and_dollars(self) -> None:
        tpl = "Query: {{QUERY}}\nScope: {{TARGET_SCOPE}}"
        out = orchestrate.render_template(
            tpl,
            {"QUERY": "Find ${HOME} usages", "TARGET_SCOPE": "src/{app,api}/"},
        )
        self.assertIn("${HOME}", out)
        self.assertIn("src/{app,api}/", out)

    def test_select_backend_priority_and_explicit_choice(self) -> None:
        with (
            mock.patch.object(orchestrate, "resolve_agy_bin", return_value="/usr/bin/agy"),
            mock.patch.object(orchestrate, "resolve_gemini_bin", return_value="/usr/bin/gemini"),
            mock.patch.object(orchestrate, "probe_cli_version", side_effect=["agy 1.0", "gemini 0.5"]),
            mock.patch.object(orchestrate, "is_sdk_available", return_value=True),
        ):
            selected, info = orchestrate.select_backend("auto")
            self.assertEqual(selected, "agy")
            self.assertTrue(info["gemini"]["available"])

        with (
            mock.patch.object(orchestrate, "resolve_agy_bin", return_value=None),
            mock.patch.object(orchestrate, "resolve_gemini_bin", return_value="/usr/bin/gemini"),
            mock.patch.object(orchestrate, "probe_cli_version", return_value="gemini 0.5"),
            mock.patch.object(orchestrate, "is_sdk_available", return_value=True),
        ):
            selected, _ = orchestrate.select_backend("auto")
            self.assertEqual(selected, "gemini")

            sdk_only, _ = orchestrate.select_backend("sdk")
            self.assertEqual(sdk_only, "sdk")

    def test_preflight_missing_backend_returns_install_hints(self) -> None:
        buf = io.StringIO()
        with (
            mock.patch.object(orchestrate, "resolve_agy_bin", return_value=None),
            mock.patch.object(orchestrate, "resolve_gemini_bin", return_value=None),
            mock.patch.object(orchestrate, "is_sdk_available", return_value=False),
            mock.patch.object(orchestrate, "resolve_git_bin", return_value="git"),
            redirect_stdout(buf),
        ):
            rc = orchestrate.main(["preflight", "--json"])
        self.assertEqual(rc, 1)
        payload = json.loads(buf.getvalue())
        self.assertFalse(payload["ok"])
        self.assertIsNone(payload["selected_backend"])
        self.assertIn("agy", payload["install_hints"])
        self.assertIn("gemini", payload["install_hints"])
        self.assertIn("sdk", payload["install_hints"])

    def test_build_backend_command_variants(self) -> None:
        agy_cmd, agy_env = orchestrate.build_backend_command(
            "agy", {"bin": "/bin/agy"}, read_only=True, model="gemini-pro", effort="high", timeout=120
        )
        self.assertIn("--mode", agy_cmd)
        self.assertEqual(agy_cmd[agy_cmd.index("--mode") + 1], "plan")
        self.assertEqual(agy_env, {})

        agy_w_cmd, _ = orchestrate.build_backend_command(
            "agy", {"bin": "/bin/agy"}, read_only=False, model="", effort="", timeout=120
        )
        self.assertEqual(agy_w_cmd[agy_w_cmd.index("--mode") + 1], "accept-edits")

        gem_ro, _ = orchestrate.build_backend_command(
            "gemini", {"bin": "/bin/gemini"}, read_only=True, model="", effort="high", timeout=120
        )
        self.assertNotIn("--approval-mode", gem_ro)

        gem_rw, _ = orchestrate.build_backend_command(
            "gemini", {"bin": "/bin/gemini"}, read_only=False, model="gemini-2.5", effort="high", timeout=120
        )
        self.assertIn("--approval-mode", gem_rw)
        self.assertIn("auto_edit", gem_rw)
        self.assertIn("-m", gem_rw)

        sdk_cmd, sdk_env = orchestrate.build_backend_command(
            "sdk", {}, read_only=True, model="", effort="high", timeout=120
        )
        self.assertEqual(sdk_cmd[0], sys.executable)
        self.assertEqual(sdk_env["CODEX_AGY_SDK_READ_ONLY"], "1")

    def test_snapshot_git_status_and_non_utf8_exclude(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp).resolve()
            subdir = repo / "sub"
            subdir.mkdir()
            (repo / "src").mkdir()
            (repo / "src" / "ui.tsx").write_text("export const x = 1;\n", encoding="utf-8")
            (repo / ".env").write_text("TOKEN=1\n", encoding="utf-8")

            porcelain = "RM src/ui.tsx\0outside.ts\0!! .env\0!! .dual-engine/runs/r1/prompt.md\0"
            seen_calls: list[tuple[Path, list[str]]] = []

            def fake_run_git(_git: str, wd: Path, args: list[str], timeout: int = 30):
                seen_calls.append((wd, args))
                if args[:2] == ["rev-parse", "--show-toplevel"]:
                    return _cp(args, stdout=str(repo) + "\n")
                return _cp(args, stdout=porcelain)

            with mock.patch.object(orchestrate, "run_git", side_effect=fake_run_git):
                snap = orchestrate.snapshot_git_status(
                    "git", subdir, ignore_prefixes=[".dual-engine/runs/r1/"]
                )

            self.assertEqual(seen_calls[1][0], repo)
            self.assertIn("--ignored=traditional", seen_calls[1][1])
            self.assertIn("src/ui.tsx", snap)
            self.assertEqual(snap["outside.ts"]["status"], "R:from")
            self.assertIn(".env", snap)
            self.assertNotIn(".dual-engine/runs/r1/prompt.md", snap)

            info_dir = repo / ".git" / "info"
            info_dir.mkdir(parents=True)
            exclude_file = info_dir / "exclude"
            raw_header = b"# \xff raw bytes\r\n*.log"
            exclude_file.write_bytes(raw_header)
            d1 = orchestrate.create_run_dir(repo, "scout")
            d2 = orchestrate.create_run_dir(repo, "scout")
            self.assertNotEqual(d1, d2)
            raw_after = exclude_file.read_bytes()
            self.assertTrue(raw_after.startswith(raw_header + b"\n"))
            self.assertEqual(raw_after.count(b".dual-engine/"), 1)


class TestInvokeAndSubcommands(unittest.TestCase):
    def test_invoke_backend_writes_result_and_handles_timeout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp)
            result_file = run_dir / "result.md"
            stdout_file = run_dir / "stdout.log"
            stderr_file = run_dir / "stderr.log"

            class OkProc:
                pid = 101

                def poll(self):
                    return 0

                def wait(self, timeout=None):
                    return 0

            def fake_popen(_cmd, stdin=None, stdout=None, stderr=None, **_kwargs):
                stdout.write(b"## Executive Answer\n- Mapped auth.\n")
                stderr.write(b"diag\n")
                return OkProc()

            with mock.patch.object(orchestrate.subprocess, "Popen", side_effect=fake_popen):
                rc = orchestrate.invoke_backend(
                    backend="agy",
                    backend_info={"bin": "/bin/agy"},
                    workdir=run_dir,
                    prompt="map auth",
                    read_only=True,
                    model="",
                    effort="high",
                    result_file=result_file,
                    stdout_file=stdout_file,
                    stderr_file=stderr_file,
                    timeout=30,
                )
            self.assertEqual(rc, 0)
            self.assertIn("Mapped auth.", result_file.read_text(encoding="utf-8"))

            class HungProc:
                pid = 202

                def poll(self):
                    return None

                def wait(self, timeout=None):
                    raise subprocess.TimeoutExpired(cmd="agy", timeout=timeout or 1)

            with (
                mock.patch.object(orchestrate.subprocess, "Popen", return_value=HungProc()),
                mock.patch.object(orchestrate, "_terminate_process_tree") as kill_tree,
            ):
                rc_to = orchestrate.invoke_backend(
                    backend="agy",
                    backend_info={"bin": "/bin/agy"},
                    workdir=run_dir,
                    prompt="hang",
                    read_only=True,
                    model="",
                    effort="high",
                    result_file=result_file,
                    stdout_file=stdout_file,
                    stderr_file=stderr_file,
                    timeout=1,
                )
            self.assertEqual(rc_to, 124)
            kill_tree.assert_called_once()
            self.assertIn("[TIMEOUT]", stderr_file.read_text(encoding="utf-8"))

    def test_scout_and_research_dry_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            buf = io.StringIO()
            with (
                mock.patch.object(orchestrate, "resolve_git_bin", return_value=None),
                redirect_stdout(buf),
            ):
                rc_s = orchestrate.main(
                    ["scout", "--workdir", str(repo), "--query", "Trace {config}", "--scope", "src/", "--dry-run"]
                )
                rc_r = orchestrate.main(
                    ["research", "--workdir", str(repo), "--topic", "Compare table libs", "--dry-run"]
                )
            self.assertEqual(rc_s, 0)
            self.assertEqual(rc_r, 0)
            runs = sorted((repo / ".dual-engine" / "runs").iterdir())
            self.assertEqual(len(runs), 2)
            modes = {json.loads((r / "summary.json").read_text(encoding="utf-8"))["mode"] for r in runs}
            self.assertEqual(modes, {"scout", "research"})

    def test_build_dry_run_scope_violation_returns_exit_4(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp).resolve()
            brief = repo / "build-brief.md"
            brief.write_text("# Build Brief\n## Goal\nCreate widget.\n", encoding="utf-8")

            snapshots = [
                {"src/ui/Widget.tsx": {"status": " M", "sha256": "111"}},
                {
                    "src/ui/Widget.tsx": {"status": " M", "sha256": "222"},
                    "backend/core.py": {"status": " M", "sha256": "999"},
                },
            ]

            buf = io.StringIO()
            with (
                mock.patch.object(orchestrate, "resolve_git_bin", return_value="git"),
                mock.patch.object(orchestrate, "resolve_git_toplevel", return_value=repo),
                mock.patch.object(orchestrate, "snapshot_git_status", side_effect=snapshots),
                redirect_stdout(buf),
            ):
                rc = orchestrate.main(
                    [
                        "build",
                        "--workdir",
                        str(repo),
                        "--brief",
                        str(brief),
                        "--allow",
                        "src/ui/",
                        "--dry-run",
                    ]
                )
            self.assertEqual(rc, 4)
            run_dir = next((repo / ".dual-engine" / "runs").iterdir())
            summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
            self.assertEqual(summary["mode"], "build")
            self.assertFalse(summary["read_only"])
            self.assertEqual(summary["exit_code"], 4)
            self.assertEqual(summary["unexpected_files"], ["backend/core.py"])
            self.assertTrue(summary["scope_violation"])


if __name__ == "__main__":
    unittest.main()
