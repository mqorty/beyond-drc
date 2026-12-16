# 进度与“立项目标完成情况”素材

> 用于最终压缩成 ≤2000 字的提交材料；此处只记事实与证据位置。

## 更新：2026-12-16（v0.2.0）

| 项 | 状态 | 证据 |
|---|---|---|
| 赛道/形态 | 完成 | AI Agent 赛道，Agent Skill（`SKILL.md`） |
| 仓库与许可 | 完成 | `github.com/mqorty/beyond-drc`，Apache-2.0 |
| `.eprj3` 离线解析 | 完成 | `scripts/bdrc/records.py`、`eprj3.py`；`facts` 产出 `project.json` / `components.json` / `nets.json` |
| fixture 入库 | 完成 | `fixtures/AD5941-EIS/`：42 元件、36 网络、148 焊盘（128 已连 + 20 未连） |
| 规则实现 | 完成 3 条 | R-001 供电网络缺少对地电容；R-002 控制/延时类引脚未连接；R-003 外部连接器与器件引脚直连 |
| 报告输出 | 完成 | `report.json`、`report.md`，含证据 `E-xxx` 与未知项 `U-xxx` |
| 可运行测试 | 35 个通过 | `python -m unittest discover -s tests -v` |
| 真实工程结果 | 已复现 | `review fixtures/AD5941-EIS`：`review_required`，8 发现（全 P2）、4 未知项 |
| 第二块板 | 待开始 | W2，计划取自 OSHWHub |
| 变异基准 | 待开始 | W4，最小变异 + 基线 DRC |
| 演示视频 | 待开始 | W5 |
| 2000 字简述 | 素材即本文件 | 截稿前压缩 |

**当前一句话**：`beyond-drc` 已能在真实 `.eprj3` 工程上离线运行，从 `.epcb2` 记录流还原 42 元件 / 36 网络 / 148 焊盘的网表，三条规则产出 8 项带证据的发现与 4 项未知项，35 个测试覆盖解析、规则正负例与报告契约。

## 证据索引

- 决策：`docs/decisions.md`
- 计划：`docs/roadmap.md`
- 输出契约：`references/output-contract.md`
- 失效类目录：`references/failure-taxonomy.md`
- 示例产物：运行 `python scripts/beyond_drc.py review fixtures/AD5941-EIS --out out/review` 生成
