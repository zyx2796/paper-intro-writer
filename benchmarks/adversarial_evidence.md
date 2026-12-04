# 对抗 A/B 实测证据（adversarial_ab，v2.1 复测）

> **声明**：以下全部数字来自在合成样例 `examples/minimal_case` 上真实运行 `scripts/run_pipeline.py finalize` 的输出（2026-12-04 复测，Windows / Python 3.13，纯标准库），机器可读结果见 `benchmarks/adversarial_ab.json`。**示例结果，非平台正式案例成绩。**

## v2.1 核心升级：自动引文定位（auto-grounding）

v2.0 要求 agent 为每条引用**手抄逐字 source_quote**，这在 900 秒 / 64 轮请求评测预算下是最主要的超时与失败来源。v2.1 起 `finalize` 改为**确定性自动定位**：

| 能力 | v2.0 | v2.1 实测 |
|-|-|-|
| 组内引文逐字证据 | agent 手抄（易错、耗时） | `auto_ground_citation_quote` 在权威语料中按 作者姓+年份+标题词 检索，自动填入 verbatim 句 + `file:line` 锚点 |
| 贡献/论断证据句 | agent 手抄 | `auto_ground_sentence` 按陈述 token 重叠度 + 数字共现检索 |
| 引文被替换的留痕 | — | `uncertainty[].type=auto_grounded_quote`（含 `replaced_unverified_input` 标记），编造引文被替换为真引文且如实记录 |
| 结构回填 | — | 分组缺失时从 prose 引用键回填 `GAUTO*` 组（标注 auto_derived）；结构化字段齐全但 prose 缺失时确定性合成段落 |

## 实验设计（同输入、同规范、公平对照）

- **输入**：完全相同的案例材料（case.json / task.md / 7 个源文件 / 4 条题录池）。
- **Arm GOOD（v2.1 通过组）**：agent 只填 4 段 prose + 2 组结构化字段 + gap + contribution，**全程未手抄任何逐字引文**（0 条手抄，6 条由管线自动定位）。
- **Arm BAD（对抗注入组）**：注入 4 类典型违规——①套话开头（"随着…飞速发展"）；②相关工作流水账（3+ 连续单篇复述）；③幽灵引用（`fakeghost2025` 不在 citation_pool）；④贡献夸大（"性能提升 3 倍"无原文支撑）+ 伪造逐字引文（底稿中不存在的句子）。

## 实测结果（2026-12-04）

| 指标 | Arm BAD（注入违规） | Arm GOOD（合规 plan，0 手抄引文） |
|-|-|-|
| `selfcheck fail_count` | **6** | **0** |
| 通过门禁数 | 8 / 14 | **14 / 14** |
| `status` | partial（保底不伪填） | **complete** |
| 自动定位引文数 | —（编造引文被替换留痕） | **6 / 6** |

### 被拦截的违规（check / detail 全文见 adversarial_ab.json）

| 注入违规 | 命中门禁 | 拦截细节 |
|-|-|-|
| 套话开头 | `pillar1_background_grounded` | `cliche_hits=1`：黑名单正则命中 |
| 相关工作流水账 | `pillar2_related_work_grouped` | `laundry_list=True`：3+ 连续单篇复述且无比较综合 |
| 幽灵引用 | `zero_ghost_citations` | 精确点名 `['fakeghost2025']` 不在 citation_pool |
| 夸大数字 3 倍 | `zero_unverified_numbers` | 定位到 "3倍 (multiplier)" 无权威语料支撑 |
| 伪造逐字引文 | `source_quotes_verified` | `contrib:C1(unverified)`：底稿被排除在权威语料外，不可自我验证 |
| 引文缺失 | `source_quotes_verified` | `rw:fakeghost2025(missing_quote)`：池外键不做自动定位 |

### 编造引文的"替换留痕"行为（v2.1 新增）

BAD 组中 `child2019sparse` 的编造引文未出现在失败清单，因为管线将其**替换**为从权威语料自动定位的逐字原句，并在 `result.json.uncertainty` 中记录 `replaced_unverified_input=true`。交付物保持全真引文，替换过程可审计。

## 复现步骤

```bash
# 1) start 生成 work/
python3 scripts/run_pipeline.py start --case examples/minimal_case/case.json \
  --task examples/minimal_case/task.md --root examples/minimal_case --work work --out out
# 2) 只填 prose + 轻量结构化字段（不抄任何引文），或按 adversarial_ab.json 注入违规
# 3) 分别 finalize，对比 out/selfcheck.json 与 out/result.json.uncertainty
python3 scripts/run_pipeline.py finalize --case examples/minimal_case/case.json --work work --out out
```
