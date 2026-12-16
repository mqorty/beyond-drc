# 外部验证板台账（本地验证集）

> 6 块来自 OSHWHub 的开源工程，下载并另存为 `.eprj3` 文件夹工程后置于 `Documents\LCEDA-Pro\projects\`。
> 按项目页协议（GPL / MIT），这些工程**仅作本地验证与变异基准，不进入公开仓库**；本文件只记录名称、来源、哈希与解析统计。
> 记录日期：2026-12-16。

## 总表

| # | 工程 | 来源 / 协议 | 原理图页 / PCB 文件 | 元件 | 网络 | 焊盘行 | 已连 | 未连 | 未解析引脚 | 附加焊盘 | 跳过的空焊盘 PAD_NET | 占位元件 | 默认结论 | 发现 |
| :-- | :--- | :--- | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :--- | :--- |
| 1 | 实验室 MP4560-DCDC（降压模块） | `oshwhub.com/eda_fvklsvars/mp4560-dcdc-mo-kuai-jiang-ya` / GPL-3.0 | 1 / 1 | 41 | 18 | 106 | 100 | 6 | 0 | 0 | 0 | 0 | `review_required` | P2×2 |
| 2 | XL6019 SEPIC 拓扑 升降压电源模块 | `oshwhub.com/waohu/xl6019_sepic_proeda` / MIT | 4 / 2 | 30 | 20 | 101 | 95 | 6 | 0 | 2 | 251 | 0 | `no_finding_within_scope` | 0 |
| 3 | f103c8t6（STM32F103C8T6 最小系统） | `oshwhub.com/karel_link/f103c8t6` / GPL-3.0 | 1 / 1 | 25 | 46 | 144 | 139 | 5 | 0 | 4 | 0 | 0 | `no_finding_within_scope` | INFO×3 |
| 4 | stm32f103rct6 电路板（附带 ST-Link 下载器） | `oshwhub.com/bfwy/stm32f103rct6-dian-lu-ban-fu-dai-stlink-xia-zai-qi` / GPL-3.0 | 2 / 1 | 101 | 102 | 411 | 380 | 31 | 0 | 0 | 0 | 0 | `review_required` | P2×1 |
| 5 | ADS1220 模块 24 位 ADC SPI | `oshwhub.com/xu_duoduo/ads1220-module-24-bit` / GPL-3.0 | 1 / 1 | 62 | 36 | 164 | 156 | 8 | 0 | 0 | 0 | 0 | `no_finding_within_scope` | INFO×1 |
| 6 | ADC 前端信号调理（双极性转单端直流抬升/放大） | `oshwhub.com/erxianqiao-dinosaur/adc-buffer-ref-ldo` / GPL-3.0 | 1 / 1 | 37 | 18 | 108 | 98 | 10 | 0 | 0 | 0 | 0 | `no_finding_within_scope` | 0 |

复跑命令：`python scripts/beyond_drc.py review "<工程目录>" --out out/boards/bN`；`facts` 同理写 `out/boards/bN_facts`。原工程默认不含 `--params`，R-004 各记 1 条未知项。

## 各板发现

- **#1 MP4560**：R-002 命中 2 条 — `U1.EN`、`U2.EN` 焊盘网络为空（`inferred`，需查 MP4560 手册确认 EN 悬空默认状态）。R-001/R-003 无命中。
- **#2 XL6019**：0 条发现。R-002 不再报 `U7.PG`（状态输出类引脚已从规则关键词中移除）。
- **#3 f103c8t6**：R-003 命中 3 条 `INFO` — 排针 J2（14 脚）、J3（15 脚）直连 MCU GPIO，J4（2 脚）为 SWCLK/SWDIO。属于开发板引出排针的结构观察，`INFO` 不触发 `review_required`。
- **#4 stm32f103rct6**：R-001 命中 1 条 — 网络 `USB`（STLINK.VBUS ×2、USB-TTL2.VBUS ×2）上未见跨接至地的电容；`5V`/`3V3` 网络均有电容。作为观察/待核对项保留为 P2。
- **#5 ADS1220**：R-003 命中 1 条 `INFO` — CN1.5 与 `U1.DOUT/DRDY#` 网络 `DOUT` 直连、无其他器件。
- **#6 OPA365 前端**：0 条发现；V+ 供电引脚经 `VCC` 网络已识别并由电容覆盖。

## 解析层新发现（已修复）

| 现象 | 涉及板 | 原因 | 修复 |
| :--- | :--- | :--- | :--- |
| 单板 161 个“未解析引脚”、每颗电容出现 10+ 个空引脚 | #2 | 该工程 `PAD_NET` 含 251 行焊盘号为空的原始记录（`["PAD_NET", 元件id, "", 引用]`），此前被当作真实焊盘 | 跳过空焊盘号行并计入 `ignored_padnet_records`；修复后 `unresolved_pins=0` |
| USB 连接器屏蔽焊盘、LDO 散热焊盘无引脚名 | #3 | 封装有焊盘（7/8/9、TAB=4）但符号未定义对应引脚号，且网络为空 | 未连网络的未映射焊盘计入 `extra_pads`；带网络的未映射焊盘才计入 `unresolved_pins` |
| 多 PCB 文件（其中 `PCB1.epcb2` 0 元件）、4 页原理图 | #2 | 工程含一个空 PCB 与两张原理图目录 | 按 index 合并 PCB 文件；空 PCB 不产生元件；页清单与哈希记入 `project.json` |
| 非标准位号（`STLINK`、`USB-TTL2`、`BOOT`、`DOWN` 等复用块） | #4 | 复用模块/开关/连接器使用自定义位号 | 位号原样保留；连接器识别仍按 `J/CN/CON+数字`，不误判 |

六块板合计：`unresolved_pins=0`；`extra_pads=6`（#2:2，#3:4）；`ignored_padnet_records=251`；全部 `ignored_component_records=0`（除 AD5941-EIS 的 23 条占位记录外）。

## DRC / ERC 实测（`review --drc`，lceda-pro 4.1.128 无头会话，临时副本）

| # | 工程 | PCB 结果 | 原理图 error / warn | `all_green` | 说明 |
| :-- | :--- | :--- | :---: | :---: | :--- |
| 1 | MP4560 | failed：1 条 `Netlist Error`（PCB and schematic netlist does not match） | 0 / 1 | false | 导出的原理图与 PCB 网表不同步 |
| 2 | XL6019 | 两个 PCB 均 failed：各 1 条 `Netlist Error` | 0 / 28（control 20、power 8） | false | 工程内含 1 个空 PCB1 与有效 PCB_XL6019_SEPIC |
| 3 | f103c8t6 | passed，违规 0 | 0 / 0 | **true** | 完全干净：0 违规、0 警告 |
| 4 | stm32f103rct6 | failed：1 条 `Netlist Error` | 0 / 14 | false | 两页原理图各 7 warn |
| 5 | ADS1220 | passed，违规 0 | 0 / 224 | **true** | 警告以旧式记录导出的 `NETOBJECTONGRID` 类为主 |
| 6 | OPA365 前端 | passed，违规 0 | 0 / 1 | **true** | 单页，1 条警告 |

口径：`all_green = PCB 全部 passed 且违规 0 且原理图 error/fatalError 为 0`；原理图 `warn` 计数但不阻断。`Netlist Error` 说明该导出副本的原理图与 PCB 网表不一致（可能需要在客户端重新同步后另存）。

公开 fixture `tests/fixtures/AD5941-EIS` 实测：PCB failed，120 条违规（`Safe Spacing` / `copperThickness1oz` 等）、原理图 0 error / 5 warn，`all_green=false`；仅作解析/规则 fixture，不作 DRC 全绿基线。

## 角色建议

- **变异基线候选**：#3 f103c8t6（25 元件、单页、DRC/ERC 0 违规 0 警告、默认 0 条 P0/P1/P2）为首选；#6 OPA365 前端（37 元件、单页、0 违规 1 警告、默认 0 发现）为备选。
- **盲测板**：#5 ADS1220（62 元件，DC-DC + LDO + 基准 + ADC + SPI，PCB 0 违规，1 条 INFO）或 #3。
- **非全绿样本**：#1、#2、#4 的 `Netlist Error` 可作为“DRC 非全绿”报告演示（`all_green=false` 触发 `review_required`）。
- **回归集**：全部 6 块；规则调整后重跑本表对比发现变化。
