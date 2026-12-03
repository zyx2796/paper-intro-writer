# 最小可运行调用示例（`minimal_case`）

> **[EXAMPLE ONLY / 示意说明]**：本目录下的输入材料与 `example_output_preview.md` 均为专门构造的**最小接口演示样例**，仅用于展示 `intro-related-work-writer` 的完整输入输出契约、命令行调用方式与自检闭环，**不代表、亦不冒充平台任何正式测试案例及其结果**。

---

## 1. 样例文件组成

- `case.json`：示例输入契约（声明 `output_contract` 必需字段）
- `task.md`：示例写作与改稿指令
- `flawed_draft.md`：待重构的问题初稿（含空转套话与逐篇罗列病灶）
- `target_study_summary.md`：本文方法与实验事实底稿（含 Figure 2、Table 1 指标锚点）
- `references.bib`：含两条技术路线共 4 篇文献的示例授信文献池
- `example_output_preview.md`：运行闭环后的示意输出结构节选（已显式标注为示例）

---

## 2. 一键本地复现命令

在任意临时目录（切勿污染提交目录本身）执行：

```bash
python3 ../../scripts/run_pipeline.py start \
  --case ./case.json \
  --task ./task.md \
  --root . \
  --work /tmp/demo_work \
  --out  /tmp/demo_out

python3 ../../scripts/run_pipeline.py inspect --work /tmp/demo_work --citations

# 填充 /tmp/demo_work/writing_plan.json 后执行核验编译与 12 项自检：
python3 ../../scripts/run_pipeline.py finalize \
  --case ./case.json \
  --work /tmp/demo_work \
  --out  /tmp/demo_out
```
