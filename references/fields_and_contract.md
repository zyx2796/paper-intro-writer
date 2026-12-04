# 字段字典与输出契约映射规范（`fields_and_contract.md`）

本文档定义 `/app/work/writing_plan.json`（Agent 填写的结构化中间态）与 `/app/output/result.json`（最终交付主文件）的完整字段协议及 `output_contract` 自动回填规则。

---

## 1. `writing_plan.json` 必填结构字典

| 顶层字段 | 类型 | 说明与约束 |
|---|---|---|
| `case_id` | string | 继承自 `/input/case.json` 的案例唯一标识，不可篡改 |
| `task_mode` | string | 取值：`draft_new`（新建起草）\| `revise_draft`（初稿改写/重构）\| `citation_audit`（补引用与核对）\| `bilingual_draft`（双语写作） |
| `title` | string | 文稿标题（如 `"1 引言与相关工作"` 或论文对应节标题） |
| `language` | string | `"zh"` \| `"en"` \| `"bilingual"` |
| `citation_style` | string | `"ieee_numeric"` \| `"gb7714_numeric"` \| `"author_year"` \| `"latex"` |
| `audience_and_genre` | string | 目标受众与体裁（如期刊论文正文、会议长文、学位论文绪论精简版） |
| `research_background` | object | `{domain_context, concrete_problem_and_constraints, why_now_significance, prose}` |
| `related_work` | object | `{comparison_dimensions: string[], groups: Group[], prose: string}` |
| `research_gap` | object | `{gaps: GapItem[], prose: string}` |
| `contributions` | object | `{items: ContribItem[], roadmap_closing: string, prose: string}` |
| `bilingual_translation` | object | `{enabled: bool, secondary_language: string, introduction_prose: string, related_work_prose: string}` |
| `claims_and_citations` | array | 关键事实/数字/背景论断的逐条出处表（`ClaimItem[]`） |
| `change_records` | array | 初稿改写或引用修正差异记录：`[{location, before, after, reason, source}]` |
| `uncertainty` | array | 材料不足、题录缺摘要、多源冲突、默认体裁假设记录 |
| `human_confirm` | array | 需论文作者最终拍板的问题清单（缺文献、指标待测、冲突裁决） |
| `contract_answers` | object | 针对 `case.json -> output_contract` 中非标准自定义键的显式键值回填 |

### 1.1 `related_work.groups[]` 元素结构

```json
{
  "group_id": "G1",
  "route_name": "基于显式物理先验的正则化方法",
  "grouping_rationale": "按核心建模假设与先验引入方式划分",
  "cited_works": [
    {
      "cite_key": "zhang2022physics",
      "core_finding": "引入偏微分残差约束降低了小样本外推误差",
      "applicable_conditions": "已知精确控制方程系数且边界噪声低于5%",
      "limitation": "当边界条件部分未知或存在高频测量噪声时收敛不稳定",
      "source_anchor": "references.bib:14",
      "source_quote": "imposes PDE residual penalties under known boundary parameters"
      ```
      > **v3.0 prose-first 主路径**：`source_quote`/`evidence_quote` 与全部结构化字段（`groups`/`gaps`/`items`）**均可留空**——`finalize` 会自动定位逐字引文（含数字兜底）并从 prose 派生分组 `GAUTO*`、空白链 `GAUTO-GAP1`、贡献条目 `C-AUTO*`（`uncertainty` 全程留痕）。agent 唯一必做的是四段高质量 prose；预算充足时再手填结构化字段提升分组质量分。若填写引文则逐字核验，失败自动替换为真引文并记录 `replaced_unverified_input`。字段类型务必与模板一致：类型错误会被安全纠正并披露 `writing_plan_type_coercion`。
    }
  ],
  "comparative_synthesis": "该路线在小样本可解释性上占优，但强依赖精确先验参数。"
}
```

### 1.2 `research_gap.gaps[]` 元素结构

```json
{
  "gap_id": "GAP1",
  "derived_from_groups": ["G1", "G2"],
  "derived_from_cite_keys": ["zhang2022physics", "liu2023data"],
  "unresolved_bottleneck": "现有显式物理先验方法受限于未知边界噪声（G1），而纯数据驱动模型在分布外工况下缺乏守恒性保证（G2）",
  "how_this_work_fills_gap": "本文提出软硬混合守恒投影层，在不依赖精确边界系数的条件下保证状态更新满足守恒律",
  "basis_type": "evidence_backed"
}
```
- `basis_type` 取值：`"evidence_backed"`（由已引文献局限直接推出）\| `"author_judgment"`（作者方法论判断，已在正文用审慎语气表述）\| `"needs_confirm"`（需补充更多文献验证）。

### 1.3 `contributions.items[]` 元素结构

```json
{
  "contrib_id": "C1",
  "statement": "设计了抗噪守恒投影算子，消除了未知边界扰动下的梯度发散问题",
  "internal_evidence_anchor": "manuscript_notes.md:0018 (§3.2, Figure 2)",
  "evidence_quote": "conservation projection operator stabilizes training under noisy boundaries",
  "scope_boundary": "适用于二阶椭圆与抛物型守恒系统，尚未扩展至强间断激波场景"
}
```

---

## 2. `output_contract` 动态别名自动对齐表

不同案例的 `case.json` 可能声明不同命名的 `output_contract` 字段。`verify_and_compile.py` 内置如下自动映射（若 `contract_answers[key]` 非空，优先采用 `contract_answers[key]`）：

| `output_contract` 常见键名 | 自动绑定的编译产物内容 |
|---|---|
| `manuscript` / `full_text` / `text` / `draft` / `revised_text` / `markdown` | 完整渲染后的引言+相关工作+参考文献 Markdown 文本 |
| `introduction` / `intro` | 完整引言部分（研究背景 + 研究空白 + 本文贡献） |
| `related_work` / `related_works` / `literature_review` | 完整相关工作分组评述文本 |
| `research_background` / `background` | 研究背景节渲染文本 |
| `research_gap` / `gap` / `gaps` / `research_gaps` | 研究空白文本或结构化 `gaps[]` 列表 |
| `contributions` / `contribution` | 结构化贡献对齐列表或贡献段文本 |
| `references` / `citations` / `bibliography` | 正文实际引用并核验通过的规范题录列表 |
| `citation_coverage` | 引用覆盖率、年份跨度、元数据完整数与零幻觉审计摘要 |
| `comparison_matrix` / `related_work_matrix` / `groups` | 相关工作路线分组比较矩阵 |
| `evidence` / `evidence_map` / `claims` / `facts` | 论断-引文-来源锚点逐条映射表 |
| `change_records` / `changes` / `modifications` | 初稿改写差异记录列表 |
| `uncertainty` / `uncertainties` / `limitations` | 材料缺口、冲突与不确定性说明 |
| `human_confirm` / `needs_confirm` / `author_questions` | 待作者人工确认清单 |
| `latex` / `bibtex` / `bilingual` | LaTeX 源码 / BibTeX 条目 / 双语对照稿 |
