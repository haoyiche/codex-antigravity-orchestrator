---
name: dual-engine
description: Capability-driven orchestrator pairing OpenAI Codex CLI (primary engineer, auditor, and final arbiter) with Antigravity (`agy`), Gemini CLI (`gemini`), or Antigravity Python SDK for `scout` (wide-context codebase reconnaissance), `research` (external/docs & architecture exploration), and `build` (fast, low-boilerplate first drafts, UI, scaffolding, and docs under `--allow` whitelists). Use when Codex needs massive-context compression, fast un-bloated feature/UI drafts before Codex tightens edge cases, or external doc/architecture lookup.
---

# Dual-Engine Orchestrator (Codex × Antigravity / Gemini)

Pair **OpenAI Codex CLI** (deep reasoning, correctness, edge-case hardening, refactoring, final audit) with **Antigravity (`agy` CLI) / Gemini CLI (`gemini`) / Antigravity Python SDK** as three on-demand specialists: `scout`, `research`, and `build`.

## 1. Capability Routing Matrix

| Mode | When to Use | Subcommand | Permission | Default Effort | Codex Follow-Up |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Codex Direct** | Algorithms, concurrency, debugging, type fixes, code review, small edits | *(none — Codex direct)* | — | — | Handle directly; zero external overhead |
| **Scout** | Unfamiliar large repos, multi-module call chains, giant logs/specs | `scout` | Read-only (`plan`) | `high` | Read compressed 1-page map, then edit directly |
| **Research** | Latest framework docs, OSS trade-offs, UI/product architecture | `research` | Read-only (`plan`) | `high` | Apply verified facts & constraints locally |
| **Build** | Fast clean first drafts, frontend UI/CSS, scaffolding, long docs | `build` | Write + `--allow` | `high` | **Review `git diff`, run tests, tighten real edges only** |

## 2. Multi-Backend Auto-Discovery & Configuration

The zero-dependency runner (`<skill_dir>/scripts/orchestrate.py`) selects the first available backend in priority order:

1. **`agy`** — Antigravity CLI (`agy -p ... --mode plan|accept-edits`)
2. **`gemini`** — Gemini CLI (`gemini -p ...`)
3. **`sdk`** — Antigravity Python SDK (`pip install google-antigravity`)

Override via `--backend auto|agy|gemini|sdk` or environment variables:
- `CODEX_AGY_BACKEND` — default backend (`auto`, `agy`, `gemini`, `sdk`)
- `CODEX_AGY_MODEL` — optional model override passed to the backend
- `CODEX_AGY_EFFORT` — reasoning effort (`low`, `medium`, `high`, `max`)
- `CODEX_AGY_RUNS_DIR` — override artifact root outside target worktree
- `CODEX_AGY_BIN`, `CODEX_GEMINI_BIN`, `CODEX_AGY_GIT_BIN` — explicit executable paths

## 3. Preflight

Run `preflight` once per session to inspect installed backends and git:

```bash
python <skill_dir>/scripts/orchestrate.py preflight --json
```

*(Use `python3` on macOS/Linux. Exits non-zero with setup hints if no backend is available.)*

## 4. `scout` — Wide-Context Reconnaissance (Read-Only)

Offload heavy directory reading, cross-module dependency tracing, or giant log triage so Codex stays fast and focused.

```bash
python <skill_dir>/scripts/orchestrate.py scout \
  --workdir <repo_path> \
  --query "Map the auth token refresh flow and all callers across packages/" \
  --scope "packages/auth/, services/gateway/" \
  [--backend auto] [--effort high]
```

Read `result.md` (Executive Answer, Key Files `file:line`, Call/Data Flow, Pitfalls) and proceed directly with edits.

## 5. `research` — External Docs & Macro Trade-offs (Read-Only)

Use when needing current library APIs, ecosystem comparisons, or broad architectural/UI options.

```bash
python <skill_dir>/scripts/orchestrate.py research \
  --workdir <repo_path> \
  --topic "Compare virtualized table libraries compatible with React 19 and SSR" \
  --constraints "Bundle <= 30KB gzipped, keyboard accessible" \
  [--backend auto] [--effort high]
```

## 6. `build` — Fast, Low-Boilerplate Drafts & UI (`--allow` Whitelist)

Leverage Gemini's speed and low defensive boilerplate for new modules, UI/CSS components, scaffolding, or long docs—then let Codex audit and harden critical invariants.

1. Fill out a short `build-brief.md` from `references/build-brief.md` (Goal, Interface Contract, Style Directive, Allowed Files, Verification Command).
2. Run `build` with explicit `--allow` paths:

```bash
python <skill_dir>/scripts/orchestrate.py build \
  --workdir <repo_path> \
  --brief <path/to/build-brief.md> \
  --allow src/components/Dashboard/ --allow src/styles/dashboard.css \
  [--backend auto] [--effort high]
```

3. **Codex Lead Verification Checklist**:
   - Inspect `summary.json`: if `scope_violation` is `true` (`exit_code == 4`), revert `unexpected_files` immediately.
   - Review `git diff` line by line, run the project's test/typecheck/build suite, and add only targeted guards for real edge cases (do not re-bloat clean code).

## 7. Artifacts & Context Hygiene

- Default artifacts go to `<workdir>/.dual-engine/runs/<timestamp>-<mode>/` (auto-excluded locally in `.git/info/exclude`), overridable via `--runs-dir` or `CODEX_AGY_RUNS_DIR`:
  - `summary.json`, `result.md`, `prompt.md`, `stdout.log`, `stderr.log`
- Read ONLY `summary.json` and `result.md` back into context unless `exit_code != 0`.
- Never put `.env`, API keys, private keys, or `auth.json` inside prompts or briefs.
