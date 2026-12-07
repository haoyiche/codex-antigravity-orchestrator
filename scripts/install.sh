#!/usr/bin/env bash
set -euo pipefail

TARGET_DIR="${HOME}/.codex/skills/dual-engine"
AGENTS_FILE="${HOME}/.codex/AGENTS.md"
NO_RULES=false
FORCE=false

usage() {
  cat <<'EOF'
Usage: install.sh [--target <dir>] [--agents-file <file>] [--no-rules] [--force] [-h|--help]

Options:
  --target <dir>         Skill install directory (default: ~/.codex/skills/dual-engine)
  --agents-file <file>   Global Codex AGENTS.md path (default: ~/.codex/AGENTS.md)
  --no-rules             Skip upserting routing rules into AGENTS.md (pure on-demand Skill mode)
  --force                Overwrite target skill directory if it already exists
  -h, --help             Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --target)
      [[ $# -ge 2 ]] || { echo "Missing value for --target" >&2; exit 2; }
      TARGET_DIR="$2"
      shift 2
      ;;
    --agents-file)
      [[ $# -ge 2 ]] || { echo "Missing value for --agents-file" >&2; exit 2; }
      AGENTS_FILE="$2"
      shift 2
      ;;
    --no-rules)
      NO_RULES=true
      shift
      ;;
    --force)
      FORCE=true
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

SCRIPT_DIR="$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
REPO_ROOT="$(cd -P "${SCRIPT_DIR}/.." && pwd -P)"

resolve_abs_path() {
  local raw="$1"
  if command -v python3 >/dev/null 2>&1; then
    python3 -c 'import os, sys; print(os.path.realpath(os.path.abspath(sys.argv[1])))' "$raw"
    return
  fi

  local probe="$raw"
  local suffix=""
  while [[ ! -e "$probe" ]]; do
    local base
    base="$(basename "$probe")"
    local parent
    parent="$(dirname "$probe")"
    [[ "$parent" != "$probe" ]] || break
    suffix="/${base}${suffix}"
    probe="$parent"
  done

  if [[ -d "$probe" ]]; then
    local phys
    phys="$(cd -P "$probe" && pwd -P)"
    echo "${phys%/}${suffix}"
  elif [[ -e "$probe" ]]; then
    local phys_parent
    phys_parent="$(cd -P "$(dirname "$probe")" && pwd -P)"
    echo "${phys_parent%/}/$(basename "$probe")${suffix}"
  else
    echo "$raw"
  fi
}

is_owned_skill_marker() {
  local marker_path="$1"
  [[ -f "$marker_path" ]] || return 1
  command -v python3 >/dev/null 2>&1 || return 1
  python3 - "$marker_path" <<'PY'
import json, sys
try:
    with open(sys.argv[1], "r", encoding="utf-8") as fh:
        data = json.load(fh)
    sys.exit(0 if isinstance(data, dict) and isinstance(data.get("name"), str) and data["name"] == "codex-antigravity-orchestrator" else 1)
except Exception:
    sys.exit(1)
PY
}

upsert_fenced_block() {
  local dest_file="$1"
  local src_file="$2"
  mkdir -p "$(dirname "$dest_file")"
  if command -v python3 >/dev/null 2>&1; then
    python3 - "$dest_file" "$src_file" <<'PY'
import pathlib, sys
dest = pathlib.Path(sys.argv[1])
block = pathlib.Path(sys.argv[2]).read_text(encoding="utf-8").strip()
start = "<!-- codex-antigravity-orchestrator:start -->"
end = "<!-- codex-antigravity-orchestrator:end -->"
if not dest.exists():
    dest.write_text(block + "\n", encoding="utf-8")
    sys.exit(0)
existing = dest.read_text(encoding="utf-8")
s_idx = existing.find(start)
e_idx = existing.find(end)
if s_idx >= 0 and e_idx > s_idx:
    before = existing[:s_idx].rstrip("\r\n")
    after = existing[e_idx + len(end):].lstrip("\r\n")
    parts = [p for p in (before, block, after) if p]
    dest.write_text("\n\n".join(parts) + "\n", encoding="utf-8")
else:
    trimmed = existing.rstrip("\r\n")
    out = f"{trimmed}\n\n{block}\n" if trimmed else f"{block}\n"
    dest.write_text(out, encoding="utf-8")
PY
    return
  fi

  if [[ ! -f "$dest_file" ]]; then
    cp "$src_file" "$dest_file"
  elif ! grep -q "<!-- codex-antigravity-orchestrator:start -->" "$dest_file"; then
    printf "\n" >> "$dest_file"
    cat "$src_file" >> "$dest_file"
  fi
}

REPO_ROOT="$(resolve_abs_path "${REPO_ROOT}")"
REPO_ROOT="${REPO_ROOT%/}"
TARGET_DIR="$(resolve_abs_path "${TARGET_DIR}")"
TARGET_DIR="${TARGET_DIR%/}"
[[ -n "${TARGET_DIR}" ]] || TARGET_DIR="/"

if [[ "${TARGET_DIR}" == "/" ]]; then
  echo "Refusing to install to filesystem root '/'." >&2
  exit 1
fi

if [[ "${TARGET_DIR}" == "${REPO_ROOT}" || "${REPO_ROOT}" == "${TARGET_DIR}/"* || "${TARGET_DIR}" == "${REPO_ROOT}/"* ]]; then
  echo "Target directory (${TARGET_DIR}) cannot overlap with or wrap the source repository (${REPO_ROOT})." >&2
  exit 1
fi

if [[ -e "${TARGET_DIR}" ]]; then
  if [[ "${FORCE}" != "true" ]]; then
    echo "Target directory already exists: ${TARGET_DIR}" >&2
    echo "Re-run with --force to overwrite." >&2
    exit 1
  fi
  if [[ -n "$(ls -A "${TARGET_DIR}" 2>/dev/null || true)" ]]; then
    if ! is_owned_skill_marker "${TARGET_DIR}/.codex-antigravity-orchestrator.json"; then
      echo "Refusing --force overwrite because '${TARGET_DIR}' is non-empty and does not belong to codex-antigravity-orchestrator." >&2
      exit 1
    fi
  fi
  rm -rf "${TARGET_DIR}"
fi

mkdir -p "${TARGET_DIR}"
cp -R "${REPO_ROOT}/skills/dual-engine/." "${TARGET_DIR}/"
find "${TARGET_DIR}" -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
if [[ -f "${REPO_ROOT}/LICENSE" ]]; then
  cp "${REPO_ROOT}/LICENSE" "${TARGET_DIR}/LICENSE"
fi
printf '{"name":"codex-antigravity-orchestrator","skill":"dual-engine"}\n' > "${TARGET_DIR}/.codex-antigravity-orchestrator.json"

RULES_INSTALLED=false
if [[ "${NO_RULES}" != "true" && -f "${REPO_ROOT}/rules/AGENTS.md" ]]; then
  upsert_fenced_block "${AGENTS_FILE}" "${REPO_ROOT}/rules/AGENTS.md"
  RULES_INSTALLED=true
fi

ORCHESTRATOR_PATH="${TARGET_DIR}/scripts/orchestrate.py"
if [[ -f "${ORCHESTRATOR_PATH}" ]]; then
  chmod +x "${ORCHESTRATOR_PATH}"
fi

echo ""
echo "Installed codex-antigravity-orchestrator skill successfully."
echo "  TargetDir      : ${TARGET_DIR}"
echo "  RulesInstalled : ${RULES_INSTALLED}"
if [[ "${RULES_INSTALLED}" == "true" ]]; then
  echo "  AgentsFile     : ${AGENTS_FILE}"
fi
echo ""
echo "Next step (verify available Antigravity/Gemini backends):"
echo "  python3 \"${ORCHESTRATOR_PATH}\" preflight --json"
