# intro-related-work-writer v3.0（证据锚定的引言与相关工作写作）

面向科研论文「引言与相关工作（Introduction & Related Work）」起草、重构、引用对齐与贡献核验的可复核 Agent Skill（适配 `product-arena-04-4b82ad21`）。围绕**立得住、分得清、说得实、对得上**四条学术底线，通过确定性解析与 14 项硬门禁将概率性文本生成关进可核验护栏。

---

## 1. v3.0 核心能力与改进亮点

1. **prose-first 主路径（评测预算友好，核心改进）**：
   - agent 的**唯一必做工作**是撰写四段高质量 prose（研究背景/相关工作/研究空白/贡献，内嵌 `[@cite_key]`），全部结构化字段（分组、空白链、贡献条目、逐字引文、contract 字段）均可留空。
   - 实测轻量路径：零手抄引文、零结构化字段 → `status=complete`、selfcheck **0 fail 全绿**（`benchmarks/adversarial_evidence.md` 场景 A）；确定性开销压到最低，把 900s/64 轮预算全部留给写作质量。
2. **自动引文定位（Auto-Grounding）+ 数字兜底**：
   - `finalize` 在权威语料中按作者姓+年份+标题词检索，为每条被引文献、论断与贡献**自动定位逐字原句**并标注 `file:line` 锚点；agent 提供的引文若核验失败，自动替换为真引文并在 `uncertainty` 留痕（`replaced_unverified_input`）。
   - 贡献/论断含数字而整句匹配失败时，回退到 fact_pool 数字出现记录（值+类型+关键词共现）定位 verbatim 证据句——实测含专名长句场景 100% 兜底命中。
3. **确定性结构回填与段落合成（双向保底）**：
   - prose 有而结构缺 → 自动回填：分组 `GAUTO*`、空白链 `GAUTO-GAP1`、贡献条目 `C-AUTO*`（均标 `auto_derived` 并在 `uncertainty` 披露）；结构有而 prose 缺 → 确定性合成段落。
   - 门禁语义不变：幽灵引用、编造数字、套话、流水账仍被硬门禁拦截（对抗复测 5 fail，场景 C）。
4. **畸形输入装甲（运行稳定性）**：
   - `normalize_plan_structure` 把 agent 写错的字段类型（字符串当列表、dict 当 str 等）安全纠正并披露 `writing_plan_type_coercion`；`finalize` 顶层兜底：编译器意外崩溃时仍写出诚实 partial `result.json`（含错误详情与恢复指引），评测 harness 永不空手（场景 D 实测：畸形 plan 不崩溃，partial+明确 fix_hint）。
5. **上下文语义数字绑定（Contextual Number-Sentence Grounding）**：
   - `finalize` 在权威语料中按作者姓+年份+标题词检索，为每条被引文献、每条论断与贡献**自动定位逐字原句**并标注 `file:line` 锚点（实测 6/6 命中）；agent 无需手抄任何 verbatim 引文，消除 900s 预算下的主要超时来源。
   - agent 提供的引文若核验失败，自动替换为真引文并在 `uncertainty` 中留痕（`replaced_unverified_input`），替换过程可审计。
2. **确定性结构回填与段落合成**：
   - 相关工作分组缺失时从 prose 引用键回填 `GAUTO*` 组（`auto_derived` 标记）；结构化字段齐全但 prose 缺失时确定性合成段落——任何"structurally complete"的输入都能得到完整四节成稿。
   - 以上保底不改变门禁语义：幽灵引用、编造数字、套话、流水账仍被 14 项硬门禁拦截（对抗复测：坏 plan 6 fail vs 好 plan 0 fail，见 `benchmarks/adversarial_evidence.md`）。
3. **上下文语义数字绑定（Contextual Number-Sentence Grounding）**：
   - 摒弃裸数字字符串集合匹配；对正文中每一处数值（尤其是倍数 `X倍`/`X-fold` 与百分比 `X%`）同时核验**数值等价性（含英文 `twofold`/`three times` 映射）、量纲类型一致性及同句实体关键词共现**，并隔离待改写问题初稿以防伪造数字自证。
6. **多体裁参考文献自动结构化拆解**：
   - 自动解析 `.bib`、`.ris`、JSON/CSV 以及论文文末纯文本 `References`（支持 Nature/Science、APA、IEEE、GB/T 7714 格式），准确拆分 `authors`、`title`、`venue/journal`、`volume`、`pages`、`year`、`doi` 并生成规范 `cite_key`（如 `artis2015biology`）与无尾逗号纯净 BibTeX。
7. **5 类中英流水账检测与 Gap 指向完整性门禁**：
   - 覆盖 `[1] 提出了…`、`文献[1]提出了…`、`张三等人提出了…`、`Author et al. proposed…`、`前人提出了…另一项工作提出了…` 五类单篇摘要罗列模式；强制核验每条 `Research Gap` 所指向的 `group_id` 与已引文献真实存在。
8. **封堵 `needs_confirm` 免检口与显式四小节渲染**：
   - 任何非空引文一律执行语料核验，绝不允许通过 `source_anchor="needs_confirm"` 豁免假引文；合法的仅题录空引文自动记入 `human_confirm` 与 `uncertainty` 且受 `≤30%` 比例门禁约束。
   - `manuscript.md` 与含完整导言区的独立可编译 `manuscript.tex` 均显式渲染「研究背景、相关工作、研究空白、本文贡献」四个独立层级标题。

---

## 2. 运行依赖与目录结构

- **核心依赖**：Python `>= 3.8` 标准库（**零强制第三方包依赖**）。
- **可选加速/增强（自动探测优雅降级）**：`pymupdf` → `pdfplumber` → `pypdf` → `pdftotext` → `tesseract` OCR；Office 预览支持内置标准库 `.docx` 生成与 `libreoffice` + `pdftoppm` 渲染。

```text
intro-related-work-writer/
├── SKILL.md                                   # Agent 主指令文件（v3.0，prose-first 主路径）
├── README.md                                  # 使用说明、能力边界与维护文档
├── GITHUB_URL.txt                             # 开源仓库地址标识（UTF-8 无 BOM）
├── environment/
│   └── resources.yaml                         # Harbor 资源入口与运行环境声明
├── scripts/
│   ├── run_pipeline.py                        # CLI 总控（start / inspect / finalize / selfcheck）
│   ├── ingest_materials.py                    # 多格式解析、结构化题录拆解、上下文数字池构建
│   ├── verify_and_compile.py                  # 上下文数字绑定、引文核验、多体裁编译
│   ├── selfcheck.py                           # 14 项硬门禁机器自检器
│   └── evaluate_ab.py                         # 基线 vs 加载 Skill 可复现量化对照评测器
├── references/                                # 字段契约、论证引用规范、异常恢复、失败分类学
├── templates/                                 # 结构化中间态 JSON 模板与人工终审清单
├── benchmarks/                                # 本地公开论文真实 A/B 对照实测报告（非平台正式案例）
└── examples/minimal_case/                     # 最小可运行调用示例（标注 EXAMPLE ONLY）
```

---

## 3. 快速调用与 A/B 验证命令

```bash
# 1) 扫描解析材料并落盘保底 partial result.json
python3 -B scripts/run_pipeline.py start \
  --case ./examples/minimal_case/case.json \
  --task ./examples/minimal_case/task.md \
  --root ./examples/minimal_case \
  --work /tmp/w08_work --out /tmp/w08_out

# 2) 填充 /tmp/w08_work/writing_plan.json 后编译并运行 14 项门禁自检
python3 -B scripts/run_pipeline.py finalize \
  --case ./examples/minimal_case/case.json \
  --work /tmp/w08_work --out /tmp/w08_out

# 3) 运行基线 vs Skill 客观量化对照评测
python3 -B scripts/evaluate_ab.py \
  --work /tmp/w08_work \
  --baseline-md /path/to/baseline_output.md \
  --skill-out-dir /tmp/w08_out \
  --report-json /tmp/ab_metrics.json
```

---

## 4. 已知能力边界与诚实限制说明

1. **封闭证据原则**：严格限定仅引用输入材料与授信文献池中可核实的文献；池内缺失代表作时输出 `[CITATION_NEEDED]` 与 `human_confirm` 提示，不联网盲猜未经核实的外部题录。
2. **转述层核验 vs 一手原文核验边界**：当输入仅包含本文底稿 PDF（文末仅有被引文献题录，未附带被引文献的独立摘要或原文 PDF）时，`source_quote` 逐字核验退化为**本文转述层逐字核验**（系统自动标记 `grounding_scope="secondary_target_manuscript"` 并写入 `uncertainty`），**不构成对被引文献一手原文的核对**。
3. **LaTeX 编译说明**：`manuscript.tex` 自带完整 `\documentclass{article}` 导言区以便独立编译预览；若需嵌入大型论文主工程，直接提取 `\section{...}` 正文段配合 `references.bib` 使用即可。

---

## 5. 端到端复算记录（2026-12-03 实测）

在本仓库 `examples/minimal_case` 合成样例上按上述步骤完整复跑（Python 3.x，Windows，纯标准库）：

| 步骤 | 命令 | 结果 |
|---|---|---|
| start | `run_pipeline.py start --case examples/minimal_case/case.json --task .../task.md --root examples/minimal_case` | `status=partial`，7 个源文件解析、citation_pool=4 条、上下文数字 37 处、保底 result.json 落盘 |
| finalize（首轮） | `run_pipeline.py finalize` | `selfcheck fail_count=1`：4 处 `source_quote` 过短或非逐字（`too_short/unverified`）被门禁拦截 |
| 修正为逐字引文后 finalize | 同上 | `selfcheck_passed=true, fail_count=0, warn_count=0`，`status=complete` |
| 产物 | `/app/output` | `manuscript.md`（四小节+IEEE 编号参考文献 4 条）、`manuscript.tex`、`references.bib`、`result.json`（contract 7 字段全回填）、`evidence_and_comparison_matrix.md`、`selfcheck.json` |

门禁拦截实测示例：把底稿中的数字写成 `"2.18"` 这类过短引文，或使用底稿中不存在的英文意译引文，均被 `verify_and_compile.py` 判 `unverified` 并给出 `fix_hint`——证明上下文数字绑定与逐字引文核验真实生效。完整示意输出见 `examples/minimal_case/example_output_preview.md`。

> 注：本 Skill 以 `name: weekly-skill` 作为平台 harness 约定入口名（`/skills/weekly-skill`），能力标识 `intro-related-work-writer v3.0` 保留在正文与 `schema_version` 中。

---

## 附：v3.0 实测记录（2026-12-04）

四场景矩阵（详见 `benchmarks/adversarial_evidence.md` 与 `benchmarks/adversarial_ab.json`）：

| 场景 | 输入 | result_status | selfcheck fail |
|-|-|-|-|
| A 轻量主路径 | 仅四段 prose（零结构化字段、零手抄引文） | complete | **0** |
| B 完整结构化 | 全字段 + claims | complete | **0** |
| C 对抗坏 plan | 套话/流水账/幽灵引用/夸大3倍 | partial | 5（全拦截） |
| D 畸形类型 | 字段类型全错 | partial（不崩溃） | 6（诚实降级+fix_hint） |
