# Codex × Antigravity Orchestrator

> **Codex 主程把关 × Antigravity / Gemini 极速特种兵**：以 **能力互补**（而非简单镜像）把 **OpenAI Codex CLI** 与 **Antigravity (`agy`) / Gemini CLI / Antigravity SDK** 结合起来——Codex 专注核心逻辑、深层推理与最终验收，外部引擎负责 **`scout` 大上下文侦察**、**`research` 外部调研** 与 **`build` 极速清爽出码**。

*(如果你主要在 Antigravity IDE 中调用本地 Codex CLI 作为质检门禁，请看姊妹仓库 `antigravity-codex-orchestrator`。)*

---

## 为什么是 `scout` / `research` / `build`？（能力分工）

- **Codex 的强项**：后端逻辑、算法与并发推理、严格边界把控、测试排障；短板是读超大上下文较慢、写新模块/UI 时偏慢且容易堆过重的防御性样板。
- **Antigravity / Gemini 的强项**：超大上下文快速吞吐、联网调研与宏观发散、写新功能初稿/前端 UI 极快且代码紧凑直白。

```mermaid
flowchart TD
    T[开发任务] --> C{交给谁做最合适?}

    C -->|核心逻辑 / 算法 / 并发 / 修 Bug / 审查| CX[Codex 直接完成<br/>零外部调用开销]
    C -->|陌生大仓 / 跨模块追踪 / 长日志| S["orchestrate.py scout<br/>(只读压缩成 1 页代码地图)"]
    C -->|最新文档 / 选型对比 / 架构方案| R["orchestrate.py research<br/>(只读外部调研与权衡)"]
    C -->|新功能初稿 / UI 组件 / 脚手架 / 文档| B["orchestrate.py build<br/>(极速清爽出码 + --allow 白名单)"]

    S --> CX
    R --> CX
    B --> CHK{检查 scope_violation<br/>& Codex 审查 diff + 跑测试}
    CHK -->|无越界 & 关键边界已加固| DONE[验收完成]
```

### 能力路由矩阵

| 模式 | 适用场景 | 子命令 | 权限边界 | 默认强度 | Codex 后续动作 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Codex 直出** | 算法、并发、排障、重构、代码审查、小步修改 | *不调外部引擎* | — | — | 直接执行 |
| **Scout** | 陌生大仓侦察、跨模块调用链、超长报错日志压缩 | `scout` | 只读 (`plan`) | `high` | 读 1 页代码地图后直接精准动刀 |
| **Research** | 查最新库 API、开源对比、UI/产品架构方案 | `research` | 只读 (`plan`) | `high` | 结合本地代码落实方案 |
| **Build** | 极速清爽功能初稿、前端 UI/CSS、脚手架、长文档 | `build` | 写入 + `--allow` | `high` | **检查白名单、审 diff、跑测试、精准加固** |

---

## 多后端自动适配（无需绑死单一 CLI）

`orchestrate.py` 会按优先级自动探测本地可用的 Gemini / Antigravity 后端：

1. **`agy`（推荐）** — 官方 Antigravity CLI（原生复用 Antigravity 账号与 `--mode plan|accept-edits`）
2. **`gemini`** — 开源 Gemini CLI（`npm i -g @google/gemini-cli`）
3. **`sdk`** — Antigravity Python SDK（`pip install google-antigravity`）

---

## 快速安装到 Codex CLI

### Windows (PowerShell)
```powershell
git clone <your-repo-url>
cd codex-antigravity-orchestrator

# 标准安装（安装 Skill 到 ~/.codex/skills/dual-engine，并无损合并规则块到 ~/.codex/AGENTS.md）
.\scripts\install.ps1

# 纯按需 Skill 模式（不修改 ~/.codex/AGENTS.md，覆盖已存在目录可加 -Force）
.\scripts\install.ps1 -NoRules -Force
```

### macOS / Linux (Bash)
```bash
git clone <your-repo-url>
cd codex-antigravity-orchestrator

# 标准安装
bash ./scripts/install.sh

# 纯按需 Skill 模式
bash ./scripts/install.sh --no-rules --force
```

---

## 环境变量配置（可选）

| 变量名 | 说明 | 默认值 |
| :--- | :--- | :--- |
| `CODEX_AGY_BACKEND` | 指定后端（`auto` / `agy` / `gemini` / `sdk`） | `auto` |
| `CODEX_AGY_MODEL` | 覆盖后端使用的模型名称 | 由后端决定 |
| `CODEX_AGY_EFFORT` | 推理强度（`low` / `medium` / `high` / `max`） | `high` |
| `CODEX_AGY_RUNS_DIR` | 指定运行产物目录（也可用 `--runs-dir`） | `<workdir>/.dual-engine/runs` |
| `CODEX_AGY_BIN` / `CODEX_GEMINI_BIN` / `CODEX_AGY_GIT_BIN` | 显式指定二进制路径 | 自动发现 |

---

## 命令行用法示例

### 0. 环境预检（Preflight）
```bash
python ~/.codex/skills/dual-engine/scripts/orchestrate.py preflight --json
```

### 1. `scout` — 大仓侦察与上下文压缩
```bash
python ~/.codex/skills/dual-engine/scripts/orchestrate.py scout \
  --workdir /path/to/repo \
  --query "Map the billing webhook pipeline and retry state machine" \
  --scope "src/billing/, workers/"
```

### 2. `research` — 外部调研与选型
```bash
python ~/.codex/skills/dual-engine/scripts/orchestrate.py research \
  --workdir /path/to/repo \
  --topic "Compare React virtualization options for sticky columns" \
  --constraints "TypeScript strict, SSR safe"
```

### 3. `build` — 极速清爽初稿 / UI（带白名单护栏）
```bash
python ~/.codex/skills/dual-engine/scripts/orchestrate.py build \
  --workdir /path/to/repo \
  --brief ./build-brief.md \
  --allow src/components/Pricing/ \
  --allow tests/test_pricing.tsx
```

---

## 安全与上下文护栏

1. **只读隔离**：`scout` 与 `research` 严格运行在只读/规划模式下（`agy --mode plan` 等）。
2. **`build` 白名单快照与非零退出**：执行前后以 `git status --porcelain=v1 -z -uall --ignored=traditional` 对仓库根目录做 SHA-256 快照并独立记录重命名来源；只要触碰 `--allow` 之外的文件立刻标记 `SCOPE_VIOLATION=true` 并以退出码 **`4`** 返回。
3. **无痕留痕**：产物默认存于 `.dual-engine/runs/`，并自动以字节安全模式写入目标仓库本地 `.git/info/exclude`（不修改仓库的 `.gitignore`）。
4. **安全安装器**：安装脚本按物理路径检查重叠并校验 `.codex-antigravity-orchestrator.json` 所有权，覆盖前拒绝误删非本插件目录；规则注入采用起止注释围栏无损合并进 `~/.codex/AGENTS.md`。

---

## 仓库结构

```text
codex-antigravity-orchestrator/
├── LICENSE
├── README.md
├── rules/
│   └── AGENTS.md
├── scripts/
│   ├── install.ps1
│   └── install.sh
├── skills/
│   └── dual-engine/
│       ├── SKILL.md
│       ├── references/
│       │   ├── build-brief.md
│       │   ├── research-prompt.md
│       │   └── scout-prompt.md
│       └── scripts/
│           └── orchestrate.py
└── tests/
    └── test_orchestrate.py
```

## License

[MIT](LICENSE)
