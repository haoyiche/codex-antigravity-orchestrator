<!-- codex-antigravity-orchestrator:start -->
# Codex × Antigravity 双引擎能力互补规则

默认由 **Codex** 直接完成编码与把关，仅在能显著提速或补齐能力短板时调用 `dual-engine` Skill（驱动 Antigravity / Gemini）：

- **默认 Codex 直出**：日常排障、深层算法、并发/竞态、类型推理、小步精准修改与代码审查，由 Codex 直接完成，**禁止**无必要地调用外部引擎。
- **`scout`（全景侦察与压缩）**：面对陌生大仓、跨多模块影响面、超长日志或长规范时，建议启用 `dual-engine` Skill，让 Antigravity / Gemini（只读）吞吐大上下文并压缩成 1 页高密度《代码地图 / 根因线索 / 接口清单》。
- **`research`（外部调研与宏观发散）**：需要查最新框架文档、开源选型对比或产品/交互宏观取舍时，建议启用 `dual-engine` Skill（只读）获取结构化调研结论。
- **`build`（极速清爽初稿 / UI / 脚手架）**：编写新功能初稿、前端/UI 组件、业务脚手架或长文档，希望出码更快且减少过度防御性样板时，建议启用 `dual-engine` Skill，按明确 `--allow` 文件白名单与接口契约交由 Antigravity / Gemini 极速实现，随后由 **Codex 亲自审查 `git diff`、跑测试并只对关键边界做精准加固**。

## 硬性隔离原则

1. **禁止上下文污染**：严禁把冗长对话历史塞给外部引擎；只传递目标范围、契约简报或指定资料。
2. **最小权限边界**：`scout` / `research` 强制只读；`build` 必须锁死 `--allow` 文件白名单与验证命令，并经 Codex 本地 diff 审查与测试验收才算完成。
<!-- codex-antigravity-orchestrator:end -->
