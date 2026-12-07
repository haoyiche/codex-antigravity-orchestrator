# Build Brief

> Fill this contract before running `build`. Keep types/interfaces crisp and let the builder write clean, concise code without excessive defensive boilerplate.

## Goal
- <1-3 sentences describing the feature, UI component, scaffold, or documentation to create/update>

## Interface Contract & Types
- <Exact function signatures, props, API payloads, routes, or CLI flags Codex expects>

## Style Directive (Concise & Low-Boilerplate)
- Write idiomatic, direct, readable code matching the existing repository style.
- Avoid redundant null/type re-checks on internal invariants or bloated try/except wrappers; keep error handling strictly at system boundaries.
- Preserve unrelated existing comments, docstrings, and public signatures.

## Allowed Files (Strict Whitelist)
- `<relative/path/to/file_or_dir/>`
- `<relative/path/to/test_or_doc>`

*(Only files listed here and passed via `--allow` may be modified or created. Any edit outside this list triggers `SCOPE_VIOLATION` and exit code `4`.)*

## Forbidden Zones
- Do NOT touch backend/core files outside `--allow`, lockfiles, CI configs, `.env`, or auth/secret files.
- <Add task-specific forbidden paths>

## Verification Command
```bash
<exact build / test / typecheck command to run after writing>
```

## Required Report Format
Return a concise final summary:
1. **Implemented**: Key files/components created or updated (2-4 bullets)
2. **Design Choices**: Notable UI, structure, or trade-off decisions
3. **Verification**: Exact command run and observed output
4. **Edge Cases Left for Lead Audit**: Any intentional assumptions or boundary checks for Codex to verify
