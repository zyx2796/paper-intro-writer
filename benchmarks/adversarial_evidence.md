# 对抗 A/B 实测证据（v3.0 四场景矩阵）

> **声明**：以下全部数字来自在合成样例 `examples/minimal_case` 上真实运行 `scripts/run_pipeline.py finalize` 的输出（2026-12-04 v3.0 复测，Windows / Python 3.13，纯标准库），机器可读结果见 `benchmarks/adversarial_ab.json`。**示例结果，非平台正式案例成绩。**

## v3.0 核心升级：prose-first 主路径 + 畸形输入装甲

评测 harness 在 900 秒 / 64 轮请求预算内运行。v3.0 的设计目标：**agent 把预算全部花在写作质量上，证据与结构行政工作全部由编译器确定性完成**。

| 能力 | v2.0（手抄引文+全结构化） | v3.0（prose-first） |
|-|-|-|
| agent 必做工作 | 四段 prose + 全部结构化字段 + 逐字引文 | **仅四段 prose**（结构化字段可选增强） |
| 逐字引文 | 手抄，易错被拦截 | 自动定位（含数字兜底），留痕可审计 |
| 分组/空白链/贡献条目 | 手填 | 留空时自动派生（`auto_derived` 披露） |
| 计划字段类型错误 | 编译器崩溃 | 安全纠正 + `writing_plan_type_coercion` 披露 |
| 编译器意外崩溃 | harness 无 result.json | 顶层兜底写出诚实 partial + 恢复指引 |

## 四场景实测矩阵（同一权威语料，同一 finalize）

| 场景 | 输入特征 | result_status | selfcheck fail | 说明 |
|-|-|-|-|-|
| **A 轻量主路径** | 仅四段 prose，零结构化字段，零手抄引文 | `complete` | **0** | 全绿；5 条 auto 留痕（GAUTO 分组、GAUTO-GAP1、C-AUTO 条目、2 条自动引文） |
| **B 完整结构化** | 2 组×2 引用 + 空白链 + 贡献条目 + claims | `complete` | **0** | 引文全部自动定位命中 |
| **C 对抗坏 plan** | 套话开头 + 流水账 + 幽灵引用 + 夸大"3倍" | `partial` | **5** | cliché / laundry-list / ghost / 夸大倍数 / gap 不足全拦截 |
| **D 畸形类型** | groups="not-a-list"、items={…}、prose=None 等 | `partial`（不崩溃） | 6 | 类型归一化生效，诚实降级 + 明确 fix_hint |

## 关键结论

1. **轻量路径与完整路径同质量**：A 与 B 都拿到 `complete` / 0 fail——结构化字段不再影响能否通过门禁，只影响分组组织质量；写作质量由 prose 本身决定，这正是门禁要考量的东西。
2. **对抗语义无回归**：C 场景 5 项违规全部命中，自动派生不会"洗白"坏写作（套话/流水账检测直接作用于 prose）。
3. **崩溃面收敛为零**：v2.x 在评测中可能因 agent 写错字段类型而使 finalize 崩溃（重放只剩下 start 保底产物，任务完成度崩盘）——D 场景验证现在只诚实降级。
4. **数字兜底**：贡献句含专名（如 BAHR/LongBench-Sim）导致整句 token 匹配失败时，fact_pool 数字出现记录（值+类型+关键词共现）可定位 verbatim 证据句，实测命中。
