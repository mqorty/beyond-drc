# Fixture 说明

## 什么是 fixture

一份可公开、可复现的 `.eprj3` 工程副本，加上来源/许可记录与期望结果（哪些规则该报、哪些不该报）。

## 入库要求

- 来源与许可明确。
- 记录：名称、来源链接、作者、许可、入库日期、确认人。
- 只保留解析所需文件（索引 `.eprj3` / `.esch2` / `.ecfg` / `.epcb2`），并写清删减项。
- 不包含个人敏感信息。

## 已入库

### AD5941-EIS

- 来源：项目负责人自有工程；负责人确认可作为公开 fixture（2026-12-16）。
- 文件：`AD5941-EIS.eprj3`、`sch/Schematic1/AD5941 Front End.esch2`、`sch/Schematic1/Schematic1.ecfg`、`pcb/PCB1.epcb2`。
- 删减项：原工程目录下的 `.git`、`BOM_*.xlsx`、`PickAndPlace_*.xlsx`、`README.md`、`eprj3-intro.md`、`panel/`。
- 规模：42 元件、36 网络、148 焊盘（128 已连接 + 20 未连接）；PCB 记录流另有 23 条无属性占位 `COMPONENT` 记录，解析时跳过并计入 `ignored_component_records`。
- 解析结果（v0.10.0）：`review tests/fixtures/AD5941-EIS` → `review_required`，P1 1（R-018 DVDD 铜层 5 个连通组）+ P2 1 + INFO 2，共 4 条发现、5 项未知项。
  - R-001 命中 0；R-002 命中 1（`U2.CT`）；R-003 命中 2（`J1` 3 引脚、`J2` GPIO0/1/2）；R-004 无输入记 1 未知项。
  - 带 `examples/intent.example.json`（CS#、RESET# 上拉至 IOVDD，1k–10kΩ）：R-004 通过，发现 3 条、未知项 4 项；声明 `MISO→IOVDD` 时 R-004 输出 1 条 P1。
- 带 `--drc`（lceda-pro 4.1.128 无头会话）：PCB failed，120 条违规（`Safe Spacing` / `copperThickness1oz` 等）；原理图 0 error / 5 warn（`NETOBJECTONGRID`、`CHECKFLOATPIN`）；`all_green=false`。该 fixture 用于解析与规则回归，不作 DRC 全绿基线。

## 外部验证板（本地，不入公开仓库）

6 块 OSHWHub 开源工程已下载到 `Documents\LCEDA-Pro\projects\` 并跑通，来源、许可、规模与规则结果记录在 `docs/validation-boards.md`。按项目协议（GPL/MIT）这些文件不进入公开仓库。

- 本地候选公开 fixture：`PromptBadge-32x8`（4 页原理图、338 元件、112 网络、`unresolved_pins=0`、1 条占位记录），公开入库待负责人确认。

## 变异基准（DRC 全绿但有问题）

原则：**不造烂板，做最小变异**——在真实工程上改一处，DRC 仍通过，看规则是否命中。

流程：
1. 保存基线工程的 DRC/ERC 结果与输入文件哈希。
2. 每个变异只改一处，记录：改了什么（文件 + 记录定位）、预期命中规则、预期不误报的相邻规则。
3. 跑 DRC，保存结果，确认仍为 0 错误。
4. 跑 beyond-drc，记录：命中 / 漏报 / 误报。
5. 变异登记在下表。目标：6 个缺陷变异 + 6 个合理反例 + 3 块原板，其中 1 块留作冻结规则后的盲测。

已执行 6 个目标变异（D-001~D-006）、6 个合理反例（N-001~N-006）与 3 块原板对照，完整记录、命令与文件哈希见 `docs/mutations.md`；ADS1220 冻结规则准盲测见 `docs/blind-test.md`。
