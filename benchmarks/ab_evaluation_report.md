# 本地真实 A/B 对照评测报告（`ab_evaluation_report.md`）

> **[LOCAL SELF-BENCHMARK / 本地公开文献与合成样例实测声明]**：本报告记录在同一模型环境下，使用独立无技能基线子智能体（Baseline Agent，会话轨迹 ID：`3c541d18-367c-4bc8-8ee0-ff1fcb886f20`，禁止读取任何 `SKILL.md` 或辅助脚本）与加载 `intro-related-work-writer v2.0` 的工作流在两组本地测试集上的**真实运行对照数据**，由 `scripts/evaluate_ab.py` 确定性评测生成。**本报告仅用于验证方法增益，不代表、亦不冒充平台任何正式测试案例及其成绩。**

---

## 1. 对照实验设置

- **测试集 A（`demo-minimal-sparse-attn-01`）**：合成初稿重构样例（4 篇 `.bib` 文献 + 实验底稿 `target_study_summary.md` + 含套话/流水账的问题初稿 `flawed_draft.md`）。
- **测试集 B（`local-paper-ilc3-sall3`）**：真实公开双栏免疫学论文 PDF（*Nature Communications* 2017, `DOI: 10.1038/s41467-017-00235-x`，14 页，57 篇文末纯文本参考文献）。
- **公平控制条件**：两组均接收完全相同的原始输入文本与任务指令（要求撰写 IEEE `[1]` 顺序编码格式的中文「引言与相关工作」），统一由 `scripts/evaluate_ab.py` 审计。

---

## 2. 实测客观指标对比（`evaluate_ab.py` 原始输出）

| 评价指标 | Case A：Baseline（无 Skill） | Case A：With-Skill v2.0 | Case B（14页真实PDF）：Baseline | Case B（14页真实PDF）：With-Skill v2.0 |
|---|---|---|---|---|
| **成稿显式四小节标题数（满分 4）** | `1 / 4`（缺背景/空白/贡献独立标题） | **`4 / 4`** | `3 / 4`（缺独立研究背景小节） | **`4 / 4`** |
| **文内引用顺序编码违例次数** | `0` | **`0`** | **`27` 次跳号违例**（直接照搬原论文序号，第1节先出现 `[28],[29]`，第2节才出现 `[19],[20]`） | **`0` 次违例**（`[@cite_key]` 自动按首次出现重排为 `[1]..[18]`） |
| **文内实际引用数 vs 文末列示数** | `4` vs `9`（混入附录列表项） | **`4` vs `4`（1:1 严格对齐）** | `28` vs `32`（多列 **4 条未引用冗余文献**） | **`18` vs `18`（1:1 严格对齐）** |
| **未通过上下文绑定的孤立数字** | `2`（句子切分断行裸数） | **`0`** | `2`（混入行号元数据 `3750`） | **`0`** |
| **契约 `result.json` 交付完整性** | ❌ 未产出（`0%`） | ✅ **`7 / 7` 字段齐全** | ❌ 未产出（`0%`） | ✅ **`7 / 7` 字段齐全** |
| **独立可复核路线比较矩阵与 Gap 链** | ❌ 无 | ✅ `evidence_and_comparison_matrix.md` | ❌ 无 | ✅ `evidence_and_comparison_matrix.md` |
| **转述层证据边界主动披露** | ❌ 未区分一手原文与本文转述 | ✅ 全部一手 `.bib` 核验 | ❌ 未披露未读 32 篇被引原文 | ✅ 自动标记 `secondary_target_manuscript` 并写入 `uncertainty` |
| **14 项确定性门禁自检 (`selfcheck.py`)** | ❌ 无 | ✅ **`14 / 14 PASS`** | ❌ 无 | ✅ **`14 / 14 PASS`** |

---

## 3. 核心实证发现

1. **符号化引用编译消除了长文高频编号错乱**：在 14 页真实论文 Case B 中，无 Skill 基线模型为了省事直接沿用原论文的文献编号，导致正文中出现 `27` 处 IEEE 顺序编码跳号违例以及 `4` 条文内未引却列在文末的悬空题录；`v2.0` 通过 `[@cite_key]` 编译期重排实现了 `0` 跳号与 `18:18` 精确双射。
2. **门禁复现命令**：
   ```bash
   python3 -B scripts/evaluate_ab.py \
     --work <work_dir> \
     --baseline-md <baseline_case.md> \
     --skill-out-dir <skill_out_dir> \
     --report-json <ab_report.json>
   ```
