#!/usr/bin/env python3
"""Cross-platform multi-backend orchestrator for Codex x Antigravity / Gemini."""

from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import hashlib
import importlib.util
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

DEFAULT_BACKEND = os.environ.get("CODEX_AGY_BACKEND", "auto").strip().lower() or "auto"
DEFAULT_MODEL = os.environ.get("CODEX_AGY_MODEL", "").strip()
DEFAULT_EFFORT = os.environ.get("CODEX_AGY_EFFORT", "").strip().lower()
DEFAULT_RUNS_DIR_ENV = os.environ.get("CODEX_AGY_RUNS_DIR", "").strip()

VALID_BACKENDS = ("auto", "agy", "gemini", "sdk")
VALID_EFFORTS = ("low", "medium", "high", "max")

INSTALL_HINTS = {
    "agy": "Install Antigravity CLI (`agy`) so `agy` is on PATH or set CODEX_AGY_BIN.",
    "gemini": "Install Gemini CLI (`npm i -g @google/gemini-cli`) or set CODEX_GEMINI_BIN.",
    "sdk": "Install Antigravity Python SDK (`pip install google-antigravity`).",
}

REFERENCES_DIR = Path(__file__).resolve().parent.parent / "references"

_SDK_RUNNER = (
    "import asyncio, os, sys\n"
    "from google.antigravity import Agent, LocalAgentConfig, CapabilitiesConfig\n"
    "async def _main():\n"
    "    prompt = sys.stdin.read()\n"
    "    read_only = os.environ.get('CODEX_AGY_SDK_READ_ONLY', '1') == '1'\n"
    "    model = os.environ.get('CODEX_AGY_MODEL', '').strip()\n"
    "    kwargs = {\n"
    "        'system_instructions': (\n"
    "            'Read-only mode: inspect only and do not modify files.'\n"
    "            if read_only else 'Follow the build brief and modify only allowlisted files.'\n"
    "        )\n"
    "    }\n"
    "    if not read_only:\n"
    "        kwargs['capabilities'] = CapabilitiesConfig()\n"
    "    if model:\n"
    "        kwargs['model'] = model\n"
    "    cfg = LocalAgentConfig(**kwargs)\n"
    "    async with Agent(cfg) as agent:\n"
    "        resp = await agent.chat(prompt)\n"
    "        async for tok in resp:\n"
    "            sys.stdout.write(tok)\n"
    "        sys.stdout.write('\\n')\n"
    "        sys.stdout.flush()\n"
    "asyncio.run(_main())\n"
)


def normalize_rel_path(path_str: str) -> str:
    """Normalize a relative path to POSIX style without leading ./."""
    norm = path_str.strip().replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    return norm.lstrip("/")


def resolve_agy_bin() -> Optional[str]:
    """Locate Antigravity CLI (`agy`) via env override or PATH."""
    env_bin = os.environ.get("CODEX_AGY_BIN", "").strip()
    if env_bin and Path(env_bin).is_file():
        return env_bin
    return shutil.which("agy")


def resolve_gemini_bin() -> Optional[str]:
    """Locate Gemini CLI (`gemini`) via env override or PATH."""
    env_bin = os.environ.get("CODEX_GEMINI_BIN", "").strip()
    if env_bin and Path(env_bin).is_file():
        return env_bin
    return shutil.which("gemini")


def is_sdk_available() -> bool:
    """Return True if google.antigravity Python SDK is importable."""
    try:
        return importlib.util.find_spec("google.antigravity") is not None
    except (ImportError, ValueError):
        return False


def probe_cli_version(binary: str) -> Optional[str]:
    """Probe `<binary> --version` safely with a 10s timeout."""
    try:
        proc = subprocess.run(
            [binary, "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        if proc.returncode == 0:
            out = (proc.stdout.strip() or proc.stderr.strip())
            return out or None
    except (OSError, subprocess.SubprocessError):
        return None
    return None


def select_backend(requested: str = "auto") -> Tuple[Optional[str], Dict[str, object]]:
    """Inspect all supported backends and pick the active backend."""
    req = (requested or DEFAULT_BACKEND or "auto").strip().lower()
    if req not in VALID_BACKENDS:
        raise ValueError(f"Invalid backend '{req}'. Valid choices: {', '.join(VALID_BACKENDS)}")

    agy_bin = resolve_agy_bin()
    agy_ver = probe_cli_version(agy_bin) if agy_bin else None

    gemini_bin = resolve_gemini_bin()
    gemini_ver = probe_cli_version(gemini_bin) if gemini_bin else None

    sdk_ok = is_sdk_available()

    backends: Dict[str, object] = {
        "agy": {
            "available": bool(agy_bin and agy_ver),
            "bin": agy_bin,
            "version": agy_ver,
        },
        "gemini": {
            "available": bool(gemini_bin and gemini_ver),
            "bin": gemini_bin,
            "version": gemini_ver,
        },
        "sdk": {
            "available": sdk_ok,
            "python": sys.executable,
        },
    }

    if req == "auto":
        for name in ("agy", "gemini", "sdk"):
            if backends[name]["available"]:  # type: ignore[index]
                return name, backends
        return None, backends

    if backends[req]["available"]:  # type: ignore[index]
        return req, backends
    return None, backends


def resolve_git_bin() -> Optional[str]:
    """Locate git binary via env override, PATH, or standard Windows locations."""
    env_git = os.environ.get("CODEX_AGY_GIT_BIN", "").strip()
    if env_git and Path(env_git).is_file():
        return env_git

    which_git = shutil.which("git")
    if which_git:
        return which_git

    if os.name == "nt":
        candidates = []
        for env_var in ("ProgramFiles", "ProgramFiles(x86)"):
            base = os.environ.get(env_var)
            if base:
                candidates.append(Path(base) / "Git" / "cmd" / "git.exe")
        candidates.extend(
            [
                Path(r"C:\Program Files\Git\cmd\git.exe"),
                Path(r"D:\Program Files\Git\cmd\git.exe"),
            ]
        )
        for candidate in candidates:
            if candidate.is_file():
                return str(candidate)
    return None


def render_template(template_text: str, replacements: Dict[str, str]) -> str:
    """Replace {{KEY}} tokens without interpreting braces in diffs or code."""
    rendered = template_text
    for key, value in replacements.items():
        rendered = rendered.replace(f"{{{{{key}}}}}", value)
    return rendered


def load_reference_template(filename: str) -> str:
    """Read a reference prompt template from skills/dual-engine/references/."""
    path = REFERENCES_DIR / filename
    if not path.is_file():
        raise FileNotFoundError(f"Reference template not found: {path}")
    return path.read_text(encoding="utf-8")


def run_git(
    git_bin: str,
    workdir: Path,
    args: List[str],
    timeout: int = 30,
) -> subprocess.CompletedProcess[str]:
    """Execute git command with UTF-8 decoding in workdir."""
    return subprocess.run(
        [git_bin, "-C", str(workdir), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def resolve_git_toplevel(git_bin: str, workdir: Path) -> Path:
    """Resolve the top-level directory of the git repository containing workdir."""
    proc = run_git(git_bin, workdir, ["rev-parse", "--show-toplevel"])
    top = proc.stdout.strip()
    if proc.returncode != 0 or not top:
        err = proc.stderr.strip() or f"exit code {proc.returncode}"
        raise RuntimeError(f"Not inside a git repository ({workdir}): {err}")
    return Path(top).resolve()


def get_workdir_context(git_bin: Optional[str], workdir: Path) -> str:
    """Build concise, non-sensitive repository context metadata."""
    lines = [f"- Repository directory name: `{workdir.name}`"]
    if not git_bin:
        lines.append("- Git status: git unavailable")
        return "\n".join(lines)

    top_proc = run_git(git_bin, workdir, ["rev-parse", "--show-toplevel"])
    if top_proc.returncode != 0:
        lines.append("- Git status: not a git repository")
        return "\n".join(lines)

    branch_proc = run_git(git_bin, workdir, ["rev-parse", "--abbrev-ref", "HEAD"])
    head_proc = run_git(git_bin, workdir, ["rev-parse", "--short", "HEAD"])
    branch = branch_proc.stdout.strip() if branch_proc.returncode == 0 else "unknown"
    head = head_proc.stdout.strip() if head_proc.returncode == 0 else "unborn"
    lines.append(f"- Git branch: `{branch}`")
    lines.append(f"- Git HEAD: `{head}`")
    return "\n".join(lines)


def _hash_file(path: Path) -> str:
    if not path.is_file():
        return "<missing-or-dir>"
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _matches_ignore_prefix(norm_path: str, ignore_prefixes: Optional[List[str]]) -> bool:
    if not ignore_prefixes:
        return False
    for prefix in ignore_prefixes:
        clean = prefix.rstrip("/")
        if norm_path == clean or norm_path == f"{clean}/" or norm_path.startswith(f"{clean}/"):
            return True
    return False


def snapshot_git_status(
    git_bin: str,
    workdir: Path,
    ignore_prefixes: Optional[List[str]] = None,
) -> Dict[str, Dict[str, str]]:
    """Snapshot dirty, untracked, and ignored files with content hashes, plus rename sources."""
    git_root = resolve_git_toplevel(git_bin, workdir)
    proc = run_git(git_bin, git_root, ["status", "--porcelain=v1", "-z", "-uall", "--ignored=traditional"])
    if proc.returncode != 0:
        raise RuntimeError(f"git status failed: {proc.stderr.strip()}")

    entries: Dict[str, Dict[str, str]] = {}
    tokens = proc.stdout.split("\0")
    idx = 0
    while idx < len(tokens):
        entry = tokens[idx]
        idx += 1
        if not entry or len(entry) < 4:
            continue
        xy = entry[:2]
        raw_path = entry[3:]
        orig_norm = ""
        if xy[0] in ("R", "C") or xy[1] in ("R", "C"):
            if idx < len(tokens):
                orig_norm = normalize_rel_path(tokens[idx])
                idx += 1

        norm = normalize_rel_path(raw_path)
        if norm and not _matches_ignore_prefix(norm, ignore_prefixes):
            entries[norm] = {
                "status": xy,
                "sha256": _hash_file(git_root / norm),
            }
        if orig_norm and not _matches_ignore_prefix(orig_norm, ignore_prefixes):
            src_status = "R:from" if "R" in xy else "C:from"
            entries[orig_norm] = {
                "status": src_status,
                "sha256": _hash_file(git_root / orig_norm),
            }
    return entries


def compute_touched_files(
    pre: Dict[str, Dict[str, str]],
    post: Dict[str, Dict[str, str]],
) -> List[str]:
    """Return sorted relative paths created, modified, or deleted since pre snapshot."""
    all_paths = set(pre.keys()) | set(post.keys())
    return sorted(p for p in all_paths if pre.get(p) != post.get(p))


def matches_allow_patterns(rel_posix_path: str, allow_patterns: List[str]) -> bool:
    """Return True if rel_posix_path is allowed by any explicit path, dir/, or glob pattern."""
    norm_path = normalize_rel_path(rel_posix_path)
    for raw_pattern in allow_patterns:
        raw_norm = raw_pattern.strip().replace("\\", "/")
        while raw_norm.startswith("./"):
            raw_norm = raw_norm[2:]
        raw_norm = raw_norm.lstrip("/")
        if not raw_norm:
            continue
        if raw_norm.endswith("/"):
            if norm_path.startswith(raw_norm):
                return True
            continue
        if norm_path == raw_norm:
            return True
        if fnmatch.fnmatch(norm_path, raw_norm):
            return True
    return False


def ensure_local_git_exclude(workdir: Path, git_bin: Optional[str] = None) -> None:
    """Byte-safely ensure .dual-engine/ is locally ignored in Git info/exclude."""
    exclude_path: Optional[Path] = None
    if git_bin:
        try:
            proc = run_git(git_bin, workdir, ["rev-parse", "--git-path", "info/exclude"])
            raw = proc.stdout.strip()
            if proc.returncode == 0 and raw:
                candidate = Path(raw)
                exclude_path = candidate if candidate.is_absolute() else (workdir / candidate)
        except (OSError, subprocess.SubprocessError):
            exclude_path = None

    if exclude_path is None:
        fallback = workdir / ".git" / "info" / "exclude"
        if fallback.parent.is_dir():
            exclude_path = fallback
        else:
            return

    if not exclude_path.parent.is_dir():
        return

    try:
        raw_bytes = exclude_path.read_bytes() if exclude_path.is_file() else b""
        lines = [line.rstrip(b"\r").strip() for line in raw_bytes.split(b"\n")]
        if b".dual-engine/" in lines or b".dual-engine" in lines:
            return
        prefix = b"" if (not raw_bytes or raw_bytes.endswith(b"\n")) else b"\n"
        with exclude_path.open("ab") as fh:
            fh.write(prefix + b"# Added by codex-antigravity-orchestrator\n.dual-engine/\n")
    except OSError:
        pass


def create_run_dir(
    workdir: Path,
    mode: str,
    runs_dir: Optional[str] = None,
    git_bin: Optional[str] = None,
) -> Path:
    """Atomically create a unique <runs_root>/<timestamp>-<mode>/ directory."""
    raw_runs_dir = (runs_dir or DEFAULT_RUNS_DIR_ENV).strip()
    if raw_runs_dir:
        runs_root = Path(raw_runs_dir).expanduser().resolve()
    else:
        runs_root = workdir / ".dual-engine" / "runs"
        ensure_local_git_exclude(workdir, git_bin=git_bin)

    runs_root.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%S")
    base_name = f"{stamp}-{mode}"
    for counter in range(0, 1000):
        name = base_name if counter == 0 else f"{base_name}-{counter}"
        candidate = runs_root / name
        try:
            candidate.mkdir(parents=False, exist_ok=False)
            return candidate
        except FileExistsError:
            continue
    raise RuntimeError(f"Could not allocate unique run directory under {runs_root}")


def write_summary(run_dir: Path, payload: Dict[str, object]) -> Path:
    """Write structured summary.json inside run_dir."""
    summary_path = run_dir / "summary.json"
    summary_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return summary_path


def resolve_effort(cli_effort: Optional[str], default_effort: str = "high") -> str:
    """Pick effort from CLI flag, env override, or mode default."""
    chosen = (cli_effort or DEFAULT_EFFORT or default_effort).strip().lower()
    if chosen not in VALID_EFFORTS:
        raise ValueError(f"Invalid effort '{chosen}'. Valid choices: {', '.join(VALID_EFFORTS)}")
    return chosen


def resolve_model(cli_model: Optional[str]) -> str:
    """Pick model from CLI flag or env override (empty string lets backend use its default)."""
    return (cli_model if cli_model is not None else DEFAULT_MODEL).strip()


def build_backend_command(
    backend: str,
    backend_info: Dict[str, object],
    read_only: bool,
    model: str,
    effort: str,
    timeout: int,
) -> Tuple[List[str], Dict[str, str]]:
    """Build argv and extra env vars for agy, gemini, or sdk backend."""
    if backend == "agy":
        agy_bin = str(backend_info["bin"])
        cmd = [
            agy_bin,
            "-p",
            "Follow the instructions provided on stdin.",
            "--output-format",
            "text",
            "--disable-slash-commands",
            "--mode",
            "plan" if read_only else "accept-edits",
            "--print-timeout",
            f"{timeout}s",
        ]
        if model:
            cmd.extend(["--model", model])
        if effort:
            cmd.extend(["--effort", effort])
        return cmd, {}

    if backend == "gemini":
        gemini_bin = str(backend_info["bin"])
        cmd = [
            gemini_bin,
            "-p",
            "Follow the instructions provided on stdin.",
            "--output-format",
            "text",
        ]
        if not read_only:
            cmd.extend(["--approval-mode", "auto_edit"])
        if model:
            cmd.extend(["-m", model])
        return cmd, {}

    if backend == "sdk":
        env_overrides = {"CODEX_AGY_SDK_READ_ONLY": "1" if read_only else "0"}
        if model:
            env_overrides["CODEX_AGY_MODEL"] = model
        return [sys.executable, "-c", _SDK_RUNNER], env_overrides

    raise ValueError(f"Unsupported backend: {backend}")


def _terminate_process_tree(proc: subprocess.Popen[bytes]) -> None:
    """Terminate proc and its descendant processes across Windows and POSIX."""
    if proc.poll() is not None:
        return
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True,
                timeout=10,
            )
        except (OSError, subprocess.SubprocessError):
            proc.kill()
    else:
        try:
            pgid = os.getpgid(proc.pid)
            os.killpg(pgid, signal.SIGTERM)
            try:
                proc.wait(timeout=2)
                return
            except subprocess.TimeoutExpired:
                os.killpg(pgid, signal.SIGKILL)
        except (OSError, subprocess.SubprocessError):
            proc.kill()
    try:
        proc.wait(timeout=5)
    except (OSError, subprocess.SubprocessError):
        pass


def invoke_backend(
    backend: str,
    backend_info: Dict[str, object],
    workdir: Path,
    prompt: str,
    read_only: bool,
    model: str,
    effort: str,
    result_file: Path,
    stdout_file: Path,
    stderr_file: Path,
    timeout: int,
) -> int:
    """Invoke selected backend with file-backed stdio and process-tree timeout protection."""
    cmd, env_overrides = build_backend_command(
        backend=backend,
        backend_info=backend_info,
        read_only=read_only,
        model=model,
        effort=effort,
        timeout=timeout,
    )
    proc_env = os.environ.copy()
    proc_env.update(env_overrides)

    popen_kwargs: Dict[str, object] = {
        "cwd": str(workdir),
        "env": proc_env,
    }
    if os.name == "nt":
        popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        popen_kwargs["start_new_session"] = True

    timed_out = False
    returncode = 1

    with (
        tempfile.TemporaryFile(mode="w+b") as stdin_fh,
        stdout_file.open("wb") as stdout_fh,
        stderr_file.open("wb") as stderr_fh,
    ):
        stdin_fh.write(prompt.encode("utf-8"))
        stdin_fh.flush()
        stdin_fh.seek(0)
        proc = subprocess.Popen(
            cmd,
            stdin=stdin_fh,
            stdout=stdout_fh,
            stderr=stderr_fh,
            **popen_kwargs,
        )
        try:
            returncode = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            _terminate_process_tree(proc)

    if timed_out:
        with stderr_file.open("ab") as fh:
            fh.write(f"\n[TIMEOUT] Backend '{backend}' exceeded {timeout}s timeout.\n".encode("utf-8"))
        return 124

    stdout_text = stdout_file.read_text(encoding="utf-8", errors="replace") if stdout_file.is_file() else ""
    if stdout_text.strip():
        result_file.write_text(stdout_text, encoding="utf-8")
    return returncode


def handle_preflight(args: argparse.Namespace) -> int:
    """Check Antigravity CLI, Gemini CLI, Python SDK, and Git availability."""
    selected, backends = select_backend(args.backend)
    git_bin = resolve_git_bin()
    info = {
        "ok": selected is not None,
        "platform": platform.system(),
        "requested_backend": args.backend,
        "selected_backend": selected,
        "backends": backends,
        "git_bin": git_bin,
        "default_model": DEFAULT_MODEL or "(backend default)",
        "default_effort": DEFAULT_EFFORT or "high",
        "install_hints": INSTALL_HINTS if selected is None else {},
    }

    if args.json:
        print(json.dumps(info, ensure_ascii=False, indent=2))
    else:
        print(f"ok={info['ok']}")
        print(f"selected_backend={selected}")
        print(f"git_bin={git_bin}")
        if selected is None:
            for name, hint in INSTALL_HINTS.items():
                print(f"hint.{name}={hint}")
    return 0 if info["ok"] else 1


def handle_scout(args: argparse.Namespace) -> int:
    """Read-only wide-context codebase reconnaissance."""
    workdir = Path(args.workdir).resolve()
    if not workdir.is_dir():
        print(f"ERROR: workdir not found: {workdir}", file=sys.stderr)
        return 2

    effort = resolve_effort(args.effort, "high")
    model = resolve_model(args.model)
    git_bin = resolve_git_bin()

    template = load_reference_template("scout-prompt.md")
    prompt = render_template(
        template,
        {
            "WORKDIR_CONTEXT": get_workdir_context(git_bin, workdir),
            "QUERY": args.query.strip(),
            "TARGET_SCOPE": (args.scope or "Entire repository (focus on relevant modules)").strip(),
        },
    )

    run_dir = create_run_dir(workdir, "scout", runs_dir=args.runs_dir, git_bin=git_bin)
    prompt_file = run_dir / "prompt.md"
    result_file = run_dir / "result.md"
    stdout_file = run_dir / "stdout.log"
    stderr_file = run_dir / "stderr.log"
    prompt_file.write_text(prompt, encoding="utf-8")

    started = time.monotonic()
    selected_backend: Optional[str] = None
    if args.dry_run:
        selected_backend = args.backend
        result_file.write_text(
            "## Executive Answer\n- Dry-run scout prompt generated.\n",
            encoding="utf-8",
        )
        exit_code = 0
    else:
        selected_backend, backends = select_backend(args.backend)
        if not selected_backend:
            print(
                "ERROR: No Antigravity/Gemini backend found. Run `preflight` for setup hints.",
                file=sys.stderr,
            )
            return 1
        exit_code = invoke_backend(
            backend=selected_backend,
            backend_info=backends[selected_backend],  # type: ignore[arg-type]
            workdir=workdir,
            prompt=prompt,
            read_only=True,
            model=model,
            effort=effort,
            result_file=result_file,
            stdout_file=stdout_file,
            stderr_file=stderr_file,
            timeout=args.timeout,
        )

    duration_s = round(time.monotonic() - started, 2)
    summary = {
        "mode": "scout",
        "read_only": True,
        "backend": selected_backend,
        "model": model or "(backend default)",
        "effort": effort,
        "dry_run": args.dry_run,
        "exit_code": exit_code,
        "duration_seconds": duration_s,
        "run_dir": str(run_dir),
        "result_file": str(result_file),
    }
    summary_path = write_summary(run_dir, summary)
    print(f"RUN_DIR={run_dir}")
    print(f"SUMMARY_JSON={summary_path}")
    print(f"BACKEND={selected_backend}")
    return exit_code


def handle_research(args: argparse.Namespace) -> int:
    """Read-only external docs and architectural trade-off research."""
    workdir = Path(args.workdir).resolve()
    if not workdir.is_dir():
        print(f"ERROR: workdir not found: {workdir}", file=sys.stderr)
        return 2

    effort = resolve_effort(args.effort, "high")
    model = resolve_model(args.model)
    git_bin = resolve_git_bin()

    template = load_reference_template("research-prompt.md")
    prompt = render_template(
        template,
        {
            "WORKDIR_CONTEXT": get_workdir_context(git_bin, workdir),
            "TOPIC": args.topic.strip(),
            "CONSTRAINTS": (args.constraints or "None specified").strip(),
        },
    )

    run_dir = create_run_dir(workdir, "research", runs_dir=args.runs_dir, git_bin=git_bin)
    prompt_file = run_dir / "prompt.md"
    result_file = run_dir / "result.md"
    stdout_file = run_dir / "stdout.log"
    stderr_file = run_dir / "stderr.log"
    prompt_file.write_text(prompt, encoding="utf-8")

    started = time.monotonic()
    selected_backend: Optional[str] = None
    if args.dry_run:
        selected_backend = args.backend
        result_file.write_text(
            "## Recommendation\n- Dry-run research prompt generated.\n",
            encoding="utf-8",
        )
        exit_code = 0
    else:
        selected_backend, backends = select_backend(args.backend)
        if not selected_backend:
            print(
                "ERROR: No Antigravity/Gemini backend found. Run `preflight` for setup hints.",
                file=sys.stderr,
            )
            return 1
        exit_code = invoke_backend(
            backend=selected_backend,
            backend_info=backends[selected_backend],  # type: ignore[arg-type]
            workdir=workdir,
            prompt=prompt,
            read_only=True,
            model=model,
            effort=effort,
            result_file=result_file,
            stdout_file=stdout_file,
            stderr_file=stderr_file,
            timeout=args.timeout,
        )

    duration_s = round(time.monotonic() - started, 2)
    summary = {
        "mode": "research",
        "read_only": True,
        "backend": selected_backend,
        "model": model or "(backend default)",
        "effort": effort,
        "dry_run": args.dry_run,
        "exit_code": exit_code,
        "duration_seconds": duration_s,
        "run_dir": str(run_dir),
        "result_file": str(result_file),
    }
    summary_path = write_summary(run_dir, summary)
    print(f"RUN_DIR={run_dir}")
    print(f"SUMMARY_JSON={summary_path}")
    print(f"BACKEND={selected_backend}")
    return exit_code


def handle_build(args: argparse.Namespace) -> int:
    """Fast, low-boilerplate implementation with --allow whitelist verification."""
    workdir = Path(args.workdir).resolve()
    brief_path = Path(args.brief).resolve()
    if not workdir.is_dir():
        print(f"ERROR: workdir not found: {workdir}", file=sys.stderr)
        return 2
    if not brief_path.is_file():
        print(f"ERROR: brief file not found: {brief_path}", file=sys.stderr)
        return 2

    git_bin = resolve_git_bin()
    if not git_bin:
        print("ERROR: git binary required for build whitelist verification.", file=sys.stderr)
        return 2

    effort = resolve_effort(args.effort, "high")
    model = resolve_model(args.model)
    allow_patterns = [p for p in args.allow if p.strip()]
    if not allow_patterns:
        print("ERROR: At least one --allow path/pattern is required.", file=sys.stderr)
        return 2

    try:
        git_root = resolve_git_toplevel(git_bin, workdir)
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    brief_text = brief_path.read_text(encoding="utf-8")
    allow_lines = "\n".join(f"- `{p}`" for p in allow_patterns)
    prompt = (
        "You are executing a **contracted `build` task** for the lead engineer (Codex).\n"
        "Strict contract rules:\n"
        "1. ONLY create or modify files matching the Allowed Files Whitelist below.\n"
        "2. Write clean, direct, idiomatic code—avoid redundant defensive boilerplate.\n"
        "3. Do NOT touch unrelated files, config/secret files, or `.dual-engine/` artifacts.\n"
        "4. Run the verification command specified in the brief and report real output.\n\n"
        f"## Enforced Allowed Files Whitelist\n{allow_lines}\n\n"
        f"{brief_text}\n"
    )

    run_dir = create_run_dir(workdir, "build", runs_dir=args.runs_dir, git_bin=git_bin)
    prompt_file = run_dir / "prompt.md"
    result_file = run_dir / "result.md"
    stdout_file = run_dir / "stdout.log"
    stderr_file = run_dir / "stderr.log"
    prompt_file.write_text(prompt, encoding="utf-8")

    ignore_prefixes: Optional[List[str]] = None
    try:
        rel_run = run_dir.resolve().relative_to(git_root).as_posix()
        ignore_prefixes = [f"{rel_run}/"]
    except ValueError:
        ignore_prefixes = None

    pre_snapshot = snapshot_git_status(git_bin, workdir, ignore_prefixes=ignore_prefixes)

    started = time.monotonic()
    selected_backend: Optional[str] = None
    if args.dry_run:
        selected_backend = args.backend
        result_file.write_text(
            "## Implemented\n- Dry-run build brief prepared.\n",
            encoding="utf-8",
        )
        exit_code = 0
    else:
        selected_backend, backends = select_backend(args.backend)
        if not selected_backend:
            print(
                "ERROR: No Antigravity/Gemini backend found. Run `preflight` for setup hints.",
                file=sys.stderr,
            )
            return 1
        exit_code = invoke_backend(
            backend=selected_backend,
            backend_info=backends[selected_backend],  # type: ignore[arg-type]
            workdir=workdir,
            prompt=prompt,
            read_only=False,
            model=model,
            effort=effort,
            result_file=result_file,
            stdout_file=stdout_file,
            stderr_file=stderr_file,
            timeout=args.timeout,
        )

    post_snapshot = snapshot_git_status(git_bin, workdir, ignore_prefixes=ignore_prefixes)
    touched_files = compute_touched_files(pre_snapshot, post_snapshot)
    unexpected_files = [
        p for p in touched_files if not matches_allow_patterns(p, allow_patterns)
    ]
    scope_violation = len(unexpected_files) > 0
    if scope_violation and exit_code == 0:
        exit_code = 4

    duration_s = round(time.monotonic() - started, 2)
    summary = {
        "mode": "build",
        "read_only": False,
        "backend": selected_backend,
        "model": model or "(backend default)",
        "effort": effort,
        "dry_run": args.dry_run,
        "exit_code": exit_code,
        "duration_seconds": duration_s,
        "allow_patterns": allow_patterns,
        "touched_files": touched_files,
        "unexpected_files": unexpected_files,
        "scope_violation": scope_violation,
        "run_dir": str(run_dir),
        "result_file": str(result_file),
    }
    summary_path = write_summary(run_dir, summary)
    print(f"RUN_DIR={run_dir}")
    print(f"SUMMARY_JSON={summary_path}")
    print(f"BACKEND={selected_backend}")
    print(f"SCOPE_VIOLATION={str(scope_violation).lower()}")
    if unexpected_files:
        print(f"UNEXPECTED_FILES={','.join(unexpected_files)}")
    return exit_code


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="orchestrate.py",
        description="Codex x Antigravity / Gemini capability-driven orchestrator.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_pre = sub.add_parser("preflight", help="Inspect available Antigravity/Gemini backends and git.")
    p_pre.add_argument("--json", action="store_true", help="Output JSON instead of key=value lines.")
    p_pre.add_argument("--backend", default=DEFAULT_BACKEND, choices=VALID_BACKENDS, help="Preferred backend.")

    p_scout = sub.add_parser("scout", help="Read-only wide-context codebase reconnaissance.")
    p_scout.add_argument("--workdir", default=".", help="Target repository directory.")
    p_scout.add_argument("--query", required=True, help="What to map or diagnose.")
    p_scout.add_argument("--scope", default=None, help="Optional directories, logs, or entrypoints to focus on.")
    p_scout.add_argument("--backend", default=DEFAULT_BACKEND, choices=VALID_BACKENDS, help="Backend override.")
    p_scout.add_argument("--model", default=None, help="Optional model override.")
    p_scout.add_argument("--effort", default=None, choices=VALID_EFFORTS, help="Reasoning effort (default: high).")
    p_scout.add_argument("--timeout", type=int, default=600, help="Subprocess timeout in seconds.")
    p_scout.add_argument("--runs-dir", default=None, help="Optional run artifact root outside workdir.")
    p_scout.add_argument("--dry-run", action="store_true", help="Generate prompt and summary without invoking backend.")

    p_res = sub.add_parser("research", help="Read-only external docs and architectural trade-off research.")
    p_res.add_argument("--workdir", default=".", help="Target repository directory.")
    p_res.add_argument("--topic", required=True, help="Research topic or comparison question.")
    p_res.add_argument("--constraints", default=None, help="Optional constraints or acceptance criteria.")
    p_res.add_argument("--backend", default=DEFAULT_BACKEND, choices=VALID_BACKENDS, help="Backend override.")
    p_res.add_argument("--model", default=None, help="Optional model override.")
    p_res.add_argument("--effort", default=None, choices=VALID_EFFORTS, help="Reasoning effort (default: high).")
    p_res.add_argument("--timeout", type=int, default=600, help="Subprocess timeout in seconds.")
    p_res.add_argument("--runs-dir", default=None, help="Optional run artifact root outside workdir.")
    p_res.add_argument("--dry-run", action="store_true", help="Generate prompt and summary without invoking backend.")

    p_bld = sub.add_parser("build", help="Fast, low-boilerplate build/UI implementation with --allow whitelist.")
    p_bld.add_argument("--workdir", default=".", help="Target git repository directory.")
    p_bld.add_argument("--brief", required=True, help="Path to build-brief.md.")
    p_bld.add_argument(
        "--allow",
        action="append",
        required=True,
        help="Allowed relative path, directory prefix (ending with /), or glob pattern. Repeatable.",
    )
    p_bld.add_argument("--backend", default=DEFAULT_BACKEND, choices=VALID_BACKENDS, help="Backend override.")
    p_bld.add_argument("--model", default=None, help="Optional model override.")
    p_bld.add_argument("--effort", default=None, choices=VALID_EFFORTS, help="Reasoning effort (default: high).")
    p_bld.add_argument("--timeout", type=int, default=900, help="Subprocess timeout in seconds.")
    p_bld.add_argument("--runs-dir", default=None, help="Optional run artifact root outside workdir.")
    p_bld.add_argument("--dry-run", action="store_true", help="Generate prompt and summary without invoking backend.")

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "preflight":
        return handle_preflight(args)
    if args.command == "scout":
        return handle_scout(args)
    if args.command == "research":
        return handle_research(args)
    if args.command == "build":
        return handle_build(args)
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
