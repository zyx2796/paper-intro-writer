# 对抗 A/B 实测证据（adversarial_ab）

> **声明**：以下全部数字来自在合成样例 `examples/minimal_case` 上真实运行 `scripts/run_pipeline.py finalize` 的输出（2026-12-03，Windows / Python 3.13，纯标准库），机器可读结果见 `benchmarks/adversarial_ab.json`。**示例结果，非平台正式案例成绩。**

## 实验设计（同输入、同规范、公平对照）

- **输入**：完全相同的案例材料（case.json / task.md / 7 个源文件 / 4 条题录池）与相同的 ingest 产物（`work/` 目录逐字节复制）。
- **Arm BAD（对抗注入组）**：在通过版 `writing_plan.json` 上程序化注入 4 类典型违规——①贡献表述夸大（"提升 2.18 倍"→"大幅暴涨至"，并删除 scope_boundary）；②正文数字改动（2.18→3.5，与 source_quote 失配）；③幽灵引用（`[@beltagy2020longformer]`→`[@fabricated2024nonexistent]`，不在 citation_pool）；④伪造逐字引文（claim CL1 的 source_quote 换成底稿中不存在的英文句子）。
- **Arm GOOD（对照通过组）**：未修改的通过版 plan。

## 实测结果

| 指标 | Arm BAD（注入违规） | Arm GOOD（合规 plan） |
|-|-|-|
| `finalize` 退出码 | **2（拒绝交付）** | **0** |
| `selfcheck fail_count` | **4** | **0** |
| 通过门禁数 | 10 / 14 | **14 / 14** |
| `status` | partial（保底不伪填） | complete |

### 被拦截的 4 类违规（check / fix_hint 全文见 adversarial_ab.json）

| 注入违规 | 命中门禁 | 拦截细节 |
|-|-|-|
| 贡献夸大 + 删除适用边界 | `pillar4_contributions_aligned` | `anchored_with_scope=False`：每条贡献必须带 internal_evidence_anchor 与 scope_boundary |
| 幽灵引用 | `zero_ghost_citations` | 精确点名 `['fabricated2024nonexistent']` 不在 citation_pool |
| 数字改动 2.18→3.5 | `zero_unverified_numbers` | 定位到 "3.5 倍 (multiplier)" 无原文支撑 |
| 伪造逐字引文 | `source_quotes_verified` | `claim:CL1(unverified)`：source_quote 必须是 extracted_texts 的真实逐字子串 |

## 复现步骤

```bash
# 1) start 生成 work/（或复用仓库内 e2e 产物）
python3 scripts/run_pipeline.py start --case examples/minimal_case/case.json \
  --task examples/minimal_case/task.md --root examples/minimal_case --work work --out out
# 2) 用 examples/minimal_case 与 references/fields_and_contract.md 填写 work/writing_plan.json
#    （通过版样例即昨日 e2e 使用的 plan；对抗版按上表注入 4 类违规）
# 3) 分别 finalize，对比 out/selfcheck.json
python3 scripts/run_pipeline.py finalize --case examples/minimal_case/case.json --work work --out out
```

## 结论

14 项确定性门禁对"夸大断言、幽灵引用、无支撑数字、伪造引文"四类高频失败模式**全部精确命中并阻断交付**（退出码 2、状态保底 partial），合规输入则 14/14 一次通过。这就是"写作与核对分离"设计的可验证边界：模型负责写，门禁负责拦。
