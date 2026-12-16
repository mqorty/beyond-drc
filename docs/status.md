# 进度与“立项目标完成情况”素材

> 用于最终压缩成 ≤2000 字的提交材料；此处只记事实与证据位置。

## 更新：2026-12-16（v0.4.0）

| 项 | 状态 | 证据 |
|---|---|---|
| 赛道/形态 | 完成 | AI Agent 赛道，Agent Skill（`SKILL.md`） |
| 仓库与许可 | 完成 | `github.com/mqorty/beyond-drc`，Apache-2.0 |
| `.eprj3` 离线解析 | 完成 | `scripts/bdrc/records.py`、`eprj3.py`；`facts` 产出 `project.json` / `components.json` / `nets.json` |
| fixture 入库 | 完成 | `fixtures/AD5941-EIS/`：42 元件、36 网络、148 焊盘（128 已连 + 20 未连） |
| 规则实现 | 完成 4 条 | R-001 供电网络无跨接对地电容；R-002 控制/延时类引脚未连接；R-003 连接器引脚直连 IC（按连接器聚合，INFO）；R-004 声明的上拉网络缺支路/等效阻值越界 |
| 设计意图参数 | 完成 | `review --params`；`pullups` 声明；`examples/intent.example.json` |
| 报告输出 | 完成 | `report.json`、`report.md`，含证据 `E-xxx` 与未知项 `U-xxx`；INFO 观察不触发 review_required |
| 可运行测试 | 49 个通过 | `python -m unittest discover -s tests -v` |
| 真实工程结果（板 1） | 已复现 | `review fixtures/AD5941-EIS`：`review_required`，P2 1 + INFO 2，未知 5；带 `--params` 声明时 R-004 对 R12/R13 10kΩ 通过、对缺失支路报 P1 |
| 第二块板验证（本地） | 已跑通 | `PromptBadge-32x8`（4 页原理图）：338 元件、112 网络、`unresolved_pins=0`、1 条占位记录；默认复核 0 条 P0/P1/P2、`no_finding_within_scope`；待确认公开授权后入库 |
| 模型评审 | 已执行 | `gpt-6.3-astra` 红队评审；规则模型据此修订（`docs/decisions.md` D-010、D-011） |
| 变异基准 | 待开始 | W4：6 缺陷变异 + 6 合理反例 + 3 块原板 |
| 演示视频 | 待开始 | W5 |
| 2000 字简述 | 素材即本文件 | 截稿前压缩 |

**当前一句话**：`beyond-drc` 可在真实 `.eprj3` 工程上离线运行，从 `.epcb2` 记录流还原网表并运行 4 条带正负例的规则；AD5941-EIS 产出 3 条带证据的发现与 5 项未知项，四页 338 元件的 PromptBadge-32x8 解析零未映射引脚且无误报；49 个测试覆盖解析、规则、参数与报告契约。

## 证据索引

- 决策：`docs/decisions.md`
- 计划：`docs/roadmap.md`
- 输出契约：`references/output-contract.md`
- 失效类目录：`references/failure-taxonomy.md`
- 示例产物：运行 `python scripts/beyond_drc.py review fixtures/AD5941-EIS --out out/review` 生成
- 模型评审记录：`.workbuddy/gpt_w2.md`（本地）
