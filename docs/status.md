# 进度与“立项目标完成情况”素材

> 用于最终压缩成 ≤2000 字的提交材料；此处只记事实与证据位置。

## 更新：2026-12-16（v0.4.1）

| 项 | 状态 | 证据 |
|---|---|---|
| 赛道/形态 | 完成 | AI Agent 赛道，Agent Skill（`SKILL.md`） |
| 仓库与许可 | 完成 | `github.com/mqorty/beyond-drc`，Apache-2.0 |
| `.eprj3` 离线解析 | 完成并加固 | `records.py`、`eprj3.py`：跳过空焊盘号 `PAD_NET` 行、区分 `unresolved_pins` / `extra_pads`、多 PCB 与多页工程合并 |
| 公开 fixture | 完成 | `fixtures/AD5941-EIS/`：42 元件、36 网络、148 焊盘（128 已连 + 20 未连） |
| 规则实现 | 完成 4 条 | R-001 供电网络无跨接对地电容（`VDD*/VCC*/AVDD/VBUS/VIN/VBAT/V+`）；R-002 控制/延时类引脚未连接；R-003 连接器引脚直连 IC（按连接器聚合，INFO）；R-004 声明的上拉网络缺支路/等效阻值越界 |
| 设计意图参数 | 完成 | `review --params`；`pullups` 声明；`examples/intent.example.json` |
| 外部验证集 | 6 块板已跑通 | `docs/validation-boards.md`：电源 2（MP4560、XL6019）、MCU 接口 2（f103c8t6、stm32f103rct6+ST-Link）、模拟 2（ADS1220、OPA365 前端）；六板 `unresolved_pins=0` |
| 可运行测试 | 51 个通过 | `python -m unittest discover -s tests -v` |
| 真实工程结果（公开 fixture） | 已复现 | `review fixtures/AD5941-EIS`：`review_required`，P2 1 + INFO 2，未知 5 |
| 六块外部板的规则表现 | 已复现 | #1 P2×2（`U1.EN`、`U2.EN` 悬空待查）；#2 0；#3 INFO×3（GPIO/SWD 排针直连）；#4 P2×1（`USB` 网络无跨接电容）；#5 INFO×1（CN1.5→DOUT）；#6 0 |
| 模型评审 | 已执行 | `gpt-6.3-astra` 红队评审；规则模型据此修订（D-010、D-011、D-012） |
| 变异基准 | 待开始 | W4：6 缺陷变异 + 6 合理反例 + 3 块原板；候选基线见 `docs/validation-boards.md` |
| 演示视频 | 待开始 | W5 |
| 2000 字简述 | 素材即本文件 | 截稿前压缩 |

**当前一句话**：`beyond-drc` 离线解析 7 块真实 `.eprj3` 工程（1 块公开 fixture + 6 块外部验证板），`unresolved_pins` 全部为 0；4 条规则在六块验证板上产生 3 条待核对 P2 与 4 条 INFO，51 个测试覆盖解析边界、规则正负例、参数与报告契约。

## 证据索引

- 决策：`docs/decisions.md`
- 计划：`docs/roadmap.md`
- 外部验证板台账：`docs/validation-boards.md`
- 输出契约：`references/output-contract.md`
- 失效类目录：`references/failure-taxonomy.md`
- 示例产物：运行 `python scripts/beyond_drc.py review fixtures/AD5941-EIS --out out/review` 生成
- 模型评审记录：`.workbuddy/gpt_w2.md`（本地）
