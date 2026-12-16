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
- 解析结果：`python scripts/beyond_drc.py review fixtures/AD5941-EIS --out out/review` → `review_required`，8 发现（P2 ×8）、4 未知项。
- 期望：R-001 命中 0；R-002 命中 1（`U2.CT`）；R-003 命中 7（`J1` CE/RE/WE、`J2` RESET#/GPIO0/GPIO1/GPIO2）。

## 待选（OSHWHub 开源硬件）

- 要求：`.eprj3` 文件夹格式、许可清晰、作者可署名。
- 选定后在此登记，并同步 `docs/decisions.md` OPEN-3。

## 变异基准（DRC 全绿但有问题）

原则：**不造烂板，做最小变异**——在真实工程上改一处，DRC 仍通过，看规则是否命中。

流程：
1. 保存基线工程的 DRC/ERC 结果与输入文件哈希。
2. 每个变异只改一处，记录：改了什么（文件 + 记录定位）、预期命中规则、预期不误报的相邻规则。
3. 跑 DRC，保存结果，确认仍为 0 错误。
4. 跑 beyond-drc，记录：命中 / 漏报 / 误报。
5. 变异登记在下表。

| 变异 ID | 目标失效类 | 修改摘要 | DRC 结果 | 预期规则 | 实测结果 |
|---|---|---|---|---|---|
| M-001 | （待 W4 填写） | | | | |
