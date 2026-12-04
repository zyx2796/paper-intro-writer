---
name: weekly-skill
description: >-
  围绕真实科研材料完成可核验的「引言与相关工作（Introduction & Related Work）」起草、改写、结构重组、补引用与贡献核对（v3.0）。
  当用户或评测任务要求：写引言、写相关工作、引言与相关工作联合写作或改稿、按技术路线分组比较文献、从文献局限推导研究空白（Research Gap）、
  核对本文贡献与图表实验对齐、补充或规范文内引用（IEEE/GB-T 7714/APA/LaTeX BibTeX）、中英双语引言写作、
  draft/revise Introduction and Related Work、literature grouping、citation grounding 时触发。
  本技能采用「确定性材料与结构化题录抽取 → 分组比较矩阵与空白推导中间态 → 上下文数字语义绑定与引文逐条核验编译 → 14项机器自检」四步闭环，
  输出显式四小节成稿 manuscript.md、独立可编译 manuscript.tex、结构化 references.bib、result.json、evidence_and_comparison_matrix.md 与 selfcheck.json；
  严禁编造池外文献、夸大倍数/百分比或滥用免检锚点，材料缺口、转述层边界与冲突一律显式标注。纯全文翻译、纯语法润色、纯数值计算复现任务不触发本技能。
---

# intro-related-work-writer — 证据锚定的引言与相关工作写作（v3.0）

将零散的论文底稿、实验图表与候选文献库组织成**立得住、分得清、说得实、对得上**的可发表级「引言与相关工作」，同时为每一条论断、定量数字、引用题录和改稿保留可独立复核的证据链。

| 核心底线 | 解决的基础 Agent 典型通病 | v2.1 确定性落地与门禁机制 |
|---|---|---|
| **立得住**（研究背景） | “近年来受到广泛关注/随着科技飞速发展”等空转套话 | 强制三层递进（领域脉络 → 具体场景与技术约束 → 当下迫切性）；正则黑名单命中即判 `fail` |
| **分得清**（相关工作） | `[1]提出了…` / `张三等人提出了…` / `前人提出了…` 等流水账拼接 | 先建 `comparison_dimensions` 与 ≥2 路线组横向对比取舍；内置 5 类中英句列流水账检测器，命中直接阻断通过 |
| **说得实**（研究空白） | 空白与前文脱节，或指向不存在的组号/未讨论文献 | 每条 `GAP` 强制校验引用完整性（`derived_from_groups` 必须存在于 `groups[].group_id`，`derived_from_cite_keys` 必须已在相关工作讨论） |
| **对得上**（贡献与引用） | 贡献把“显著提升”夸大为“提升3倍”、题录未拆解、假引文靠免检锚点绕过 | **上下文语义数字绑定**（数值+倍数/百分比类型+同句实体关键词共现校验）+ 多体裁参考文献字段拆解 + 封堵非空假引文 `needs_confirm` 免检 |
| **省得出**（评测预算友好） | 手抄逐字引文在 64 轮/900s 预算下超时失败、结构化字段重复劳动 | **自动引文定位 auto-grounding**：管线在权威语料按作者/年份/标题检索 verbatim 原句并标注 `file:line` 锚点（`uncertainty` 留痕 `replaced_unverified_input`）；分组/空白/贡献缺项时确定性结构回填与段落合成，agent 只写 prose 与轻量结构化字段 |

---

## 0. 触发判断与边界识别（动手前必检）

1. **先读输入指令与契约**：检查 `/input/case.json` 与 `/input/task.md`（若存在），确认 `case_id`、任务动作（新建起草 / 初稿改写 / 补引用 / 格式转换 / 双语对照）、目标文体/受众、引用格式与 `output_contract` 必需字段。
2. **应当触发**：撰写或重构引言（Introduction）、相关工作（Related Work）、文献综述对比段、研究空白推导、本文贡献条目核对、引用对齐与格式化。
3. **不应触发**：纯全文逐段翻译、不改结构的纯语言润色、纯实验参数提取或代码数值复现。
4. **局部子任务适配**：若任务仅要求局部动作（如仅重构相关工作或仅核对贡献），仍在 `writing_plan.json` 中保持完整四节结构（其余已有原文的节如实保留原文事实并在 `uncertainty` 注明任务范围），确保成稿四小节与 `output_contract` 字段完整非空。

---

## 1. 标准执行流程（适配 64 轮请求 / 900 秒预算的最小闭环）

> 平台评测默认挂载路径通常为 `/skills/weekly-skill`（本地或独立目录时以本 `SKILL.md` 所在目录为 `SKILL_DIR`）。**第一步必须先跑 `start`，在 1 秒内完成全量扫描并落盘保底 `partial` 版 `result.json`。**

### Step 1：确定性扫描、结构化题录与上下文数字池构建

```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
if [ ! -f "$SKILL_DIR/scripts/run_pipeline.py" ]; then
  SKILL_DIR="$(dirname "$(find /skills /app -name run_pipeline.py 2>/dev/null | head -n 1)")/.."
fi
python3 -B "$SKILL_DIR/scripts/run_pipeline.py" start \
  --case /input/case.json --task /input/task.md \
  --root /input --work /app/work --out /app/output
```

`start` 自动完成五件事：
1. 扫描 `/input` 下全部实际文件（自动检测标签与实际内容不符并记入 `uncertainty`；自动将既有问题初稿隔离于权威事实源之外，防止问题初稿的伪造数字自我洗白）；
2. 多通道提取 PDF（双栏感知 + NFKC 连字归一 + `pymupdf`/`pdfplumber`/`pypdf`/`pdftotext`/OCR 五级回退）、DOCX、LaTeX、Markdown、JSON 文本至 `/app/work/extracted_texts/`；
3. 解析 `.bib`、`.ris`、JSON/CSV 及论文文末 `References`（自动拆解 Nature/APA/IEEE/GB-T 格式的 `authors`、`title`、`venue`、`volume`、`pages`、`year`、`doi` 与规范 `cite_key`），生成 `/app/work/citation_pool.json`；
4. 构建**带原句语境与关键词的定量数字池**（`fact_pool.json -> number_occurrences`，含英文 `twofold`/`three times` 等倍数词映射）及 `/app/work/brief.md`、`/app/work/writing_plan.json`；
5. 立即落盘保底 `/app/output/result.json`（`status="partial"`，无材料时诚实返回 `status="unable"`）。

### Step 2：定向精读事实底稿与文献池

```bash
python3 -B "$SKILL_DIR/scripts/run_pipeline.py" inspect --work /app/work --citations
python3 -B "$SKILL_DIR/scripts/run_pipeline.py" inspect --work /app/work --keyword "Results" --max-chars 6000
```

- 区分一手与转述证据边界：若输入仅含本文底稿 PDF 而未附带被引文献的独立摘要/全文（`evidence_tier="metadata_only"`），引文逐字核验仅核实到“本文对前人工作的转述层”（编译器自动标记 `grounding_scope="secondary_target_manuscript"` 并记入 `uncertainty`），**严禁脱离本文已知上下文虚构被引文献的实验细节**。

### Step 3：撰写四段文稿（prose-first 主路径，预算友好）

**你唯一必须交付的是四段高质量 prose**——直接写入 `/app/work/writing_plan.json` 对应的 `prose` 字段（用 `python3` 读改写回，或按模板手填），其余结构化字段全部**可选**：

1. `research_background.prose`（渲染为 `1.1 研究背景`）：领域脉络 → 具体瓶颈约束 → 当下迫切性三层递进，零套话（"近年来受到广泛关注"式开头会被门禁直接拦截）。
2. `related_work.prose`（渲染为 `2 相关工作`）：按技术路线分组比较，段内用 `[@cite_key]` 标注引用，使用对比连接词（`相比/然而/受限于/whereas/however`）横向分析取舍，严禁连续 3 句以上单篇摘要平铺。
3. `research_gap.prose`（渲染为 `3 研究空白与切入点`）：由前文已引文献的局限推出空白，写明本文填补路径（"本文提出…"句式）。
4. `contributions.prose`（渲染为 `4 本文主要贡献`）：可核对的贡献条目，**定量数字（倍数/百分比）必须来自权威材料**——编译器按上下文语义绑定核验，无依据的"提升 3 倍"会直接判 fail。

**省下的行政工作由编译器自动完成**（实测全部自动命中并留痕 `uncertainty`）：
- **逐字引文**：无需手抄任何 verbatim 引文；auto-grounding 从权威语料自动定位原句并标 `file:line` 锚点。你若填写引文则逐字核验，核验失败自动替换为真引文（`replaced_unverified_input` 留痕）。
- **分组结构**：`groups` 留空时从 prose 引用键自动回填 `GAUTO*` 组（`auto_derived` 标记）。
- **空白链与贡献条目**：`gaps`/`items` 留空时从对应 prose 自动派生（`GAUTO-GAP1`/`C-AUTO*`，均标 `auto_derived`）。
- **contract 字段与题录**：`[@cite_key]` 自动重排编号并生成结构化 `references`；`contract_answers` 未填字段从成稿自动回填。

**预算充足时才做增强**（提升分组质量分）：手填 `related_work.groups`（≥2 路线组 + 每组 `core_finding`/`applicable_conditions`/`limitation`）与 `comparison_dimensions`（≥3 维度）。字段类型务必与模板一致（列表字段必须是 JSON 数组），类型错误的字段会被安全纠正并在 `uncertainty` 记 `writing_plan_type_coercion`。
- **初稿改写任务必填 `change_records`**（改前/改后/理由）。

### Step 4：上下文核验编译与 14 项硬门禁自检

```bash
python3 -B "$SKILL_DIR/scripts/run_pipeline.py" finalize \
  --case /input/case.json --work /app/work --out /app/output
```

- 检查终端返回的 `selfcheck_passed` 与 `fail_count`：若退出码为 `2`，按 `failed_checks` 中的 `fix_hint` 逐条修正 `writing_plan.json` 并重跑 `finalize`，直至 `fail_count == 0`（通常只需 1 次迭代）。
- 交付前快速核对 `result.json`：`status` 应为 `complete`；`uncertainty` 中的 `auto_grounded_quote`/`auto_derived_*` 条目记录了自动定位与结构回填过程；`contract_coverage` 确认 `output_contract` 无遗漏字段。
- **兜底纪律**：即使 `finalize` 报编译器错误，`/app/output` 也会有诚实 partial 的 `result.json` 与 start 阶段保底产物；此时修正 `writing_plan.json`（字段类型对齐模板）后重跑 `finalize`。若重跑仍失败，按 `references/fields_and_contract.md` 的输出契约**手工写 `/app/output/result.json`**（四节文稿 + `references` + `uncertainty` + `case_id` 原样回填，`status` 如实标 `partial` 并写明受阻点）——任何情况下 `/app/output` 都不得空手而归。

---

## 2. 上下文数字绑定、引文核验与 `needs_confirm` 治理规则

1. **定量数字上下文语义绑定（P0 核心门禁）**：
   - 正文中的每个定量数值（特别是**倍数 `X倍`/`X-fold`** 与**百分比 `X%`**）不仅数值本身须有依据，其**语义类型（倍数对倍数、百分比对百分比）及所在句的实体/关键词**必须与权威源文档句子或已验证引文共现；仅因全文某处碰巧出现裸数字 `'3'` 而写出无依据的“提升 3 倍”会被直接判 `fail`。
2. **严禁伪造引文与滥用 `needs_confirm`**：
   - 凡填写非空 `source_quote`，无论 `source_anchor` 如何设置，一律与源语料比对，伪造引文必判 `unverified`（`fail`）。
   - 仅当某条目确属 `metadata_only` 无摘要正文可摘且 `source_quote` 留空时，才允许 `source_anchor="needs_confirm"`；编译器会自动将其同步写入 `human_confirm` 与 `uncertainty`，且全篇 `needs_confirm` 占比超过 `30%` 直接触发门禁失败。
3. **转述层核验透明披露**：当仅凭主论文内部转述核验被引文献时，系统自动标注 `secondary_target_manuscript`，绝不夸大为已核对被引文献一手原文。

---

## 3. 异常处理速查表（详见 `references/edge_cases_and_recovery.md`）

| 异常场景 | 识别信号 | 标准处置动作 |
|---|---|---|
| 输入目录无任何实质材料 | `has_readable_material=false` | 保持 `status="unable"`，写明缺失文件类型，绝不凭题目猜写 |
| 候选文献库为空（`pool_total=0`） | `citation_pool.json` 为 `[]` | 需外引处标 `[CITATION_NEEDED: ...]` 并记入 `human_confirm`，零编造题录 |
| 文献仅有题录无摘要/全文 | `evidence_tier="metadata_only"` | 仅按标题归类路线或基于主论文既有转述引用，标注 `secondary_target_manuscript` |
| 两篇文献或底稿内部冲突 | 结论相反或摘要/表格数值不一 | 双边并列记录锚点与差值，写入 `uncertainty` 与 `human_confirm` |
| 目标期刊/引用格式未指定 | 未声明具体体裁 | 默认输出显式四小节 Markdown `[1]` + 独立可编译 `.tex`/`.bib`，记录默认假设 |
| 扫描版 PDF 或文件标签错位 | `ocr_tesseract` / `label_content_mismatch` | 按实际内容归类并记录 OCR 字符噪声提示 |

---

## 4. 标准交付物与资源索引

`/app/output` 固定产出：
- `result.json`：含 `case_id`、`status`、`output_contract` 全量字段、四节文稿、路线矩阵、Gap 链、贡献锚点、上下文数字绑定表、结构化 `references`、`change_records`、`uncertainty`、`human_confirm`。
- `manuscript.md`：显式包含研究背景、相关工作、研究空白、本文贡献及结构化参考文献的可编辑成稿。
- `manuscript.tex` & `references.bib`：含完整导言区（`\documentclass`）可独立编译（亦可摘取 `\section` 嵌入主文）的 LaTeX 源码与无尾逗号规范 BibTeX。
- `evidence_and_comparison_matrix.md`：含路线矩阵、空白链、贡献表、正文数字上下文绑定表五合一核对单。
- `selfcheck.json`：14 项硬门禁自检报告。

### 配套文档、评测工具与示例
- [`references/fields_and_contract.md`](./references/fields_and_contract.md) · [`references/argumentation_and_citations.md`](./references/argumentation_and_citations.md) · [`references/edge_cases_and_recovery.md`](./references/edge_cases_and_recovery.md) · [`references/baseline_failures_and_eval.md`](./references/baseline_failures_and_eval.md)
- [`scripts/evaluate_ab.py`](./scripts/evaluate_ab.py) & [`benchmarks/ab_evaluation_report.md`](./benchmarks/ab_evaluation_report.md)：本地公开论文真实 A/B 对照评测器与实测报告（仅用于验证方法增益，非平台正式测试集结果）
- [`templates/writing_plan_template.json`](./templates/writing_plan_template.json) · [`templates/author_review_checklist.md`](./templates/author_review_checklist.md) · [`examples/minimal_case/README_EXAMPLE.md`](./examples/minimal_case/README_EXAMPLE.md)
