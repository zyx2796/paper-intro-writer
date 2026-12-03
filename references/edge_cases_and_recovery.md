# 异常边界识别与恢复处置手册（`edge_cases_and_recovery.md`）

科研写作现场常遇到材料残缺、文献库受限、多源冲突或体裁不明等非理想输入。本手册规定 8 类高频异常的确定性处置协议，确保绝不靠编造掩盖缺口。

---

## 1. 输入目录无任何实质科研材料（Empty / Missing Source Material）
- **特征**：`/input` 下仅有空的或仅含任务标题的 `case.json`/`task.md`，没有任何论文草稿、实验数据或文献列表。
- **处置**：保留 `start` 输出的 `status = "unable"`，在 `status_reason` 中如实写明缺失的材料类别，并在 `human_confirm` 列出所需补充文件清单。**严禁凭空编造一篇虚拟论文的引言。**

## 2. 文献库为空或仅有 1 篇文献（Empty or Singleton Citation Pool）
- **特征**：作者仅提供了自己的方法/实验底稿，未附带 `.bib` 或参考论文列表（`pool_total == 0`）。
- **处置**：
  1. 绝不调用模型参数记忆编造任何作者姓名、年份、标题或 DOI；
  2. 依据底稿自身提及的对比基线名称建立方法路线分组框架；
  3. 需要文献支撑的位置插入显式占位符 `[CITATION_NEEDED: 需补充XX路线代表性文献]`；
  4. 在 `uncertainty` 记录 `empty_citation_pool`，在 `human_confirm` 逐条列出建议作者检索补充的文献方向。

## 3. 文献仅有题录元数据、无摘要与全文（`metadata_only` References）
- **特征**：如从某篇论文末尾 `References` 提取出的纯题录条目，只有作者、标题、期刊、年份，没有摘要或正文。
- **处置**：
  1. 仅根据论文标题中明确包含的方法词/任务词做宏观方向归类；
  2. **严禁推测该文献的具体实验指标、数据集规模或未在标题体现的内部模块**；
  3. `source_quote` 填写原始题录标题字符串，并在 `uncertainty` 中声明“部分文献仅提供题录元数据，未作超范围细节转述”。

## 4. 两篇文献结论冲突或底稿内部数值冲突（Conflicting Evidence）
- **特征**：文献 A 报告某机制促进响应，文献 B 报告抑制响应；或本文草稿摘要写提升 `12.4%` 而实验表写 `11.8%`。
- **处置**：
  1. **文献间冲突**：这正是极佳的 `Research Gap` 来源！在相关工作中并列呈现双方结论与实验条件差异，各自标注锚点；
  2. **本文内部数值冲突**：绝不私自取平均或静默选一！在 `uncertainty` 与 `human_confirm` 中同时列出两处位置与具体数值（如 `abstract:4 (12.4%) vs table_1.md:9 (11.8%)`），正文暂按主实验表数值并在 `change_records` 记录原因。

## 5. 研究空白缺乏已引文献依据（Unsupported Gap Assertion）
- **特征**：初稿声称“目前尚无人研究 X”，但输入文献池不足以证明“无人研究”，甚至池内已有相关探索。
- **处置**：将绝对化排他断言降级为边界明确的相对空白（如“在本文给定的候选文献范围内，针对条件 Y 与 Z 联合约束下的 X 问题仍缺乏低开销解法”），并将该空白的 `basis_type` 设为 `"author_judgment"` 或 `"needs_confirm"`。

## 6. 目标期刊/会议格式未知（Unspecified Venue / Citation Format）
- **特征**：任务未指明用 IEEE `[1]`、APA `(Author, Year)` 还是 LaTeX `\cite{}`。
- **处置**：正文默认输出通用学术 Markdown + 顺序编码 `[1]`，同时随包产出 `manuscript.tex` + `references.bib`，并在 `uncertainty` 中记录默认体裁选择说明，方便作者零成本切换。

## 7. 跨语种写作与中英双语切换（Cross-Lingual & Bilingual Tasks）
- **特征**：阅读全英文论文与 `.bib` 撰写中文引言，或要求同时交付中英文版本。
- **处置**：
  1. 正文严格使用目标语言，关键专业术语首次出现采用“中文译名（English Term, Abbr.）”；
  2. **所有 `source_quote` 字段保持源材料的原始语言逐字复制**，确保 `verify_and_compile.py` 的逐字核验 100% 命中；
  3. 若任务要求双语，启用 `bilingual_translation` 字段，双语版本共享同一套 `[@cite_key]` 锚点，保证两侧引用编号与事实数值完全同构。

## 8. 扫描版 PDF 或文件标签错位（Scanned PDF / Mislabeled Files）
- **特征**：PDF 无原生文本层（触发 OCR），或 `case.json` 中标为 `draft` 的文件实际是 `.bib`。
- **处置**：`ingest_materials.py` 自动按文件内容识别真实角色并在 `uncertainty` 记录 `label_content_mismatch` 或 `ocr_tesseract` 提示，写作时一律以提取出的真实文件内容为准。
