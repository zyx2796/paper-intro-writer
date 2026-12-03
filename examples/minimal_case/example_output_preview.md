# 最小示例示意输出节选（EXAMPLE OUTPUT PREVIEW — 非正式案例结果）

> **声明**：以下内容仅为在 `examples/minimal_case` 合成样例上运行 `intro-related-work-writer` 后的**接口与格式示意输出（EXAMPLE ONLY）**，不冒充任何正式评测结果。

## 实际生成的 manuscript.md（示意输出）

```markdown
# 1 引言与相关工作

## 1 引言

### 1.1 研究背景

长文档推理（32k~64k 词元）已成为检索问答与跨页文档理解的常见负载[1]。自注意力的二次复杂度使解码吞吐受显存带宽限制，而在单张 24GB 消费级 GPU 上这一约束尤为突出。已有的稀疏注意力方法虽降低计算量，但静态步长或哈希路由带来不规则访存，实际延迟收益受限[2]。因此，如何在硬件对齐的访存模式下兼顾吞吐与检索精度，是当前长序列推理落地的迫切问题。

## 2 相关工作

稀疏长序列注意力可分为两条技术路线。静态模式稀疏注意力（G1）方面，[1] 将注意力分解为固定步长稀疏模式，复杂度降至 O(n·sqrt(n))，但静态步长位置无法随输入语义动态调整；[3] 以滑动窗口结合预选全局标记实现线性扩展，但全局位置需人工指定，漏标的跨段交互将被忽略。内容自适应路由注意力（G2）则按输入内容选择稀疏位置：[2] 用局部敏感哈希动态分组相近 query/key，复杂度 O(n log n)，但多轮哈希与不规则访存在 GPU 上引入显著延迟；[4] 以在线聚类实现内容自适应路由，而质心更新与非连续索引限制了实际硬件加速。相比静态路线，动态路由更贴合内容语义；然而两者共同的取舍在于：静态模式访存规则但遗漏内容依赖，动态路由贴合内容却破坏硬件对齐访存。

## 3 研究空白与切入点

综合 G1 与 G2：静态模式稀疏注意力访存规则但无法覆盖输入相关长程依赖，内容自适应路由贴近内容却带来不规则访存延迟。二者均未同时满足硬件对齐访存与内容自适应长程交互。针对这一空白，本文在 Section 3.2 提出块对齐混合窗口-低秩路由模块（BAHR，Figure 2）：将序列划分为连续 128-token 硬件对齐块，局部窗口保留连续张量核计算，仅对跨块远距交互执行轻量低秩块摘要匹配。

## 4 本文主要贡献

本文贡献如下：(1) 提出块对齐混合窗口-低秩路由模块 BAHR（Section 3.2, Figure 2），以 128-token 硬件对齐块保留规则访存，仅对跨块远距交互执行轻量低秩块摘要匹配，适用于单卡长文档推理，尚未验证多机多卡场景；(2) 在 LongBench-Sim 32k 评测（Table 1）中，相比稠密基线将单卡端到端解码吞吐提升 2.18 倍，注意力显存占用降低 58.4%，检索问答准确率保持在稠密基线的 99.1%（68.4 vs 69.0），结论限于该基准与 24GB 单卡设置；(3) 通过块大小消融（Figure 3）刻画适用边界：稀疏预算低于 8% 或包含极细粒度单字符跨页精确拷贝任务时，块级摘要出现约 3.6% 召回下降。

## 参考文献

[1] Child, Rewon, Gray, Scott, Radford, Alec, Sutskever, Ilya, "Generating Long Sequences with Sparse Transformers," *arXiv preprint*, 2019.
[2] Kitaev, Nikita, Kaiser, Lukasz, Levskaya, Anselm, "Reformer: The Efficient Transformer," *International Conference on Learning Representations*, 2020.
[3] Beltagy, Iz, Peters, Matthew E., Cohan, Arman, "Longformer: The Long-Document Transformer," *arXiv preprint*, 2020.
[4] Roy, Aurko, Saffar, Mohammad, Vaswani, Ashish, Grangier, David, "Efficient Content-Based Sparse Attention with Routing Transformers," *Transactions of the Association for Computational Linguistics*, 2021.

```

## result.json 关键字段（示意输出，节选）

```json
{
  "schema_version": "intro-related-work-writer/2.0",
  "case_id": "demo-minimal-sparse-attn-01",
  "status": "complete",
  "status_reason": "All four rhetorical sections, grouped related-work comparisons, gap derivations, contribution anchors, contextual number bindings, structured reference metadata, and output_contract fields verified.",
  "compiled_at": "2026-12-03T12:21:45Z",
  "introduction": "### 1.1 研究背景\n\n长文档推理（32k~64k 词元）已成为检索问答与跨页文档理解的常见负载[1]。自注意力的二次复杂度使解码吞吐受显存带宽限制，而在单张 24GB 消费级 GPU 上这一约束尤为突出。已有的稀疏注意力方法虽降低计算量，但静态步长或哈希路由带来不规则访存，实际延迟收益受限[2]。因此，如何在硬件对齐的访存模式下兼顾吞吐与检索精度，是当前长序列推理落地的迫切问题。\n\n### 1.2 研究空白与切入点\n\n综合 G1 与 G2：静态模式稀疏注意力访存规则但无法覆盖输入相关长程依赖，内容自适应路由贴近内容却带来不规则访存延迟。二者均未同时满足硬件对齐访存与内容自适应长程交互。针对这一空白，本文在 Section 3.2 提出块对齐混合窗口-低秩路由模块（BAHR，Figure 2）：将序列划分为连续 128-token 硬件对齐块，局部窗口保留连续张量核计算，仅对跨块远距交互执行轻量低秩块摘要匹配。\n\n### 1.3 本文主要贡献\n\n本文贡献如下：(1) 提出块对齐混合窗口-低秩路由模块 BAHR（Section 3.2, Figure 2），以 128-token 硬件对齐块保留规则访存，仅对跨块远距交互执行轻量低秩块摘要匹配，适用于单卡长文档推理，尚未验证多机多卡场景；(2) 在 LongBench-Sim 32k 评测（Table 1）中，相比稠密基线将单卡端到端解码吞吐提升 2.18 倍，注意力显存占用降低 58.4%，检索问答准确率保持在稠密基线的 99.1%（68.4 vs 69.0），结论限于该基准与 24GB 单卡设置；(3) 通过块大小消融（Figure 3）刻画适用边界：稀疏预算低于 8% 或包含极细粒度单字符跨页精确拷贝任务时，块级摘要出现约 3.6% 召回下降。",
  "related_work": "稀疏长序列注意力可分为两条技术路线。静态模式稀疏注意力（G1）方面，[1] 将注意力分解为固定步长稀疏模式，复杂度降至 O(n·sqrt(n))，但静态步长位置无法随输入语义动态调整；[3] 以滑动窗口结合预选全局标记实现线性扩展，但全局位置需人工指定，漏标的跨段交互将被忽略。内容自适应路由注意力（G2）则按输入内容选择稀疏位置：[2] 用局部敏感哈希动态分组相近 query/key，复杂度 O(n log n)，但多轮哈希与不规则访存在 GPU 上引入显著延迟；[4] 以在线聚类实现内容自适应路由，而质心更新与非连续索引限制了实际硬件加速。相比静态路线，动态路由更贴合内容语义；然而两者共同的取舍在于：静态模式访存规则但遗漏内容依赖，动态路由贴合内容却破坏硬件对齐访存。",
  "references": [
    {
      "cite_key": "child2019sparse",
      "entry_type": "inproceedings",
      "authors": [
        "Child, Rewon",
        "Gray, Scott",
        "Radford, Alec",
        "Sutskever, Ilya"
      ],
      "authors_display": "Child, Rewon, Gray, Scott, Radford, Alec, Sutskever, Ilya",
      "first_author_surname": "Child",
      "year": "2019",
      "title": "Generating Long Sequences with Sparse Transformers",
      "venue": "arXiv preprint",
      "volume": "",
      "pages": "",
      "doi": "",
      "url": "",
      "summary_or_abstract": "Introduces factorized fixed-stride sparse attention patterns reducing complexity from quadratic to O(n sqrt(n)), but static stride positions cannot adapt dynamically to input-dependent long-range semantic dependencies.",
      "evidence_tier": "abstract_or_notes_provided",
      "source_file": "references.bib",
      "source_anchor": "references.bib:1",
      "in_text_number": 1
    },
    {
      "cite_key": "kitaev2020reformer",
      "entry_type": "inproceedings",
      "authors": [
        "Kitaev, Nikita",
        "Kaiser, Lukasz",
        "Levskaya, Anselm"
      ],
      "authors_display": "Kitaev, Nikita, Kaiser, Lukasz, Levskaya, Anselm",
      "first_author_surname": "Kitaev",
      "year": "2020",
      "title": "Reformer: The Efficient Transformer",
      "venue": "International Conference on Learning Representations",
      "volume": "",
      "pages": "",
 
...(truncated for preview)
```

## selfcheck.json（示意输出，节选）

```json
{
  "schema_version": "intro-related-work-selfcheck/2.0",
  "case_id": "demo-minimal-sparse-attn-01",
  "result_status": "complete",
  "passed": true,
  "fail_count": 0,
  "warn_count": 0,
  "checks": [
    {
      "check": "result_json_schema",
      "severity": "pass",
      "passed": true,
      "detail": "case_id='demo-minimal-sparse-attn-01', status='complete'",
      "fix_hint": ""
    },
    {
      "check": "output_contract_complete",
      "severity": "pass",
      "passed": true,
      "detail": "Missing contract keys: []",
      "fix_hint": ""
    },
    {
      "check": "editable_artifacts_and_four_headings",
      "severity": "pass",
      "passed": true,
      "detail": "manuscript.md_ok=True, matrix_ok=True, four_headings_visible=True",
      "fix_hint": ""
    },
    {
      "check": "pillar1_background_grounded",
      "severity": "pass",
      "passed": true,
      "detail": "background_chars=180, cliche_hits=0",
      "fix_hint": ""
    },
    {
      "check": "pillar2_related_work_grouped",
      "severity": "pass",
      "passed": true,
      "detail": "rw_chars=339, groups=2 (need>=2), dims=4, laundry_list=False []",
      "fix_hint": ""
    },
    {
      "ch
...(truncated for preview)
```

> 以上为在本合成样例上真实运行 `scripts/run_pipeline.py` start → 填写 writing_plan.json → finalize 的输出节选，可按 README_EXAMPLE.md 的步骤复现。
