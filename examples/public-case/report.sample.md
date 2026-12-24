# beyond-drc 复核报告：AD5941-EIS

- 结论：`review_required` — 发现需处理或核对的事项，详见下文。（P0 0 / P1 2 / P2 1 / INFO 2，发现 5 项，未知项 4 项）
- 分栏：明确规格冲突 1 项；待验证风险 2 项；观察/偏好 2 项；证据强度 deterministic 3 / inferred 2；未知项 4 项
- 输入：`tests/fixtures/AD5941-EIS`（元件 42 个，网络 36 个）
- 生成：2026-12-24T15:10:48+08:00；beyond-drc 0.24.0；命令：`python scripts/beyond_drc.py review tests/fixtures/AD5941-EIS --params examples/public-case/intent.json --out out/public-case-reproduce`
- 输入哈希：`AD5941-EIS.eprj3` sha256 `ea0e435db6b4…`
- 输入哈希：`pcb/PCB1.epcb2` sha256 `59f05642cf68…`
- 输入哈希：`sch/Schematic1/AD5941 Front End.esch2` sha256 `3a1e90a584d0…`
- 输入哈希：`sch/Schematic1/Schematic1.ecfg` sha256 `75f60b3d9b04…`

## 设计要求核对（observed / required）

- 独立声明要求 3 条：已核对 3 条（满足 2、违规 1），缺证据 0 条（不计入已核对分子）；工程观测声明 0 条（仅现状，不计入分母）。 分母仅统计已声明的上拉独立要求（R-004）；其他规则类别另列，不代表整板全部设计要求。
- 已核对独立要求 3/3；工程观测声明 0 条（不计入分母）；观察漂移 0 条
- 来源规范化：手写参数缺省按 required 3 条
- pullups[0] [已核对·满足 · 支路+阻值] CS# → IOVDD（1000–10000 Ω）：支路存在（R12=10kΩ），等效阻值 10kΩ 在声明范围内；ID REQ:PULLUP:CS#->IOVDD；关联 证据 E-028、E-029、E-030
- pullups[1] [已核对·满足 · 支路+阻值] RESET# → IOVDD（1000–10000 Ω）：支路存在（R13=10kΩ），等效阻值 10kΩ 在声明范围内；ID REQ:PULLUP:RESET#->IOVDD；关联 证据 E-031、E-032、E-033
- pullups[2] [已核对·违规 · 仅支路存在性] MISO → IOVDD：已声明的上拉网络 MISO 未找到连接至 IOVDD 的电阻支路（按声明的设计意图；网络成员：R11.2(2), U1.MISO(18)）；ID REQ:PULLUP:MISO->IOVDD；关联 发现 F-001；证据 E-003、E-001、E-002

## 覆盖与未知项

| 规则 | 失效类 | 检查内容 | 状态 | 发现 | 未知 |
| :--- | :--- | :--- | :--- | ---: | ---: |
| R-001 | FC-P05 | 供电网络上没有跨接至地的电容 | 已检查(含未知) | 0 | 1 |
| R-002 | FC-P03 | 控制类命名候选引脚孤立（空网络或单引脚网络） | 已检查 | 1 | 1 |
| R-003 | FC-I07 | 连接器位号与 IC 位号同网且无其他位号 | 已检查 | 2 | 1 |
| R-004 | FC-I04 | 声明的上拉网络缺少电阻支路或等效阻值越界 | 已检查 | 1 | 0 |
| R-005 | FC-I01 | 引脚电压区间超过手册绝对最大额定 | 未配置 | 0 | 0 |
| R-006 | FC-I01 | 引脚相对供电轨偏移超过手册允许值 | 未配置 | 0 | 0 |
| R-007 | FC-P02 | 断电钳位注入电流区间超过引脚允许值 | 未配置 | 0 | 0 |
| R-008 | FC-P02 | 已上电轨到断电轨存在模型化反灌路径 | 未配置 | 0 | 0 |
| R-009 | FC-P07 | 声明上电顺序不满足最小间隔 | 未配置 | 0 | 0 |
| R-010 | FC-P07 | 声明的 PG→EN 硬件互锁缺失或连接不符 | 未配置 | 0 | 0 |
| R-011 | FC-P07 | RC 复位释放时间估算超出声明范围 | 未配置 | 0 | 0 |
| R-012 | FC-P04 | TVS 参数与正常电压/允许瞬态不匹配 | 未配置 | 0 | 0 |
| R-013 | FC-P04 | 保险丝串联路径/额定电压/分断能力不满足声明 | 未配置 | 0 | 0 |
| R-014 | FC-P01 | 电源轨负载预算超出降额后输出能力 | 未配置 | 0 | 0 |
| R-015 | FC-G01 | 去耦电容焊盘到目标引脚距离超出声明阈值 | 未配置 | 0 | 0 |
| R-016 | FC-G02 | 散热焊盘区域内同网络过孔数少于声明要求 | 未配置 | 0 | 0 |
| R-017 | FC-G03 | 禁布区内存在被禁止的走线/过孔/覆铜/器件 | 未配置 | 0 | 0 |
| R-018 | FC-I08 | 同一网络焊盘在铜层上未连通（开路/断开铜岛） | 已检查 | 1 | 0 |
| R-019 | FC-G04 | 差分对走线不同层/长度差/过孔/线宽/耦合比例不满足声明 | 未配置 | 0 | 0 |
| R-020 | FC-G05 | 高速网走线长度/过孔/层/线宽不满足声明 | 未配置 | 0 | 0 |
| R-021 | FC-G06 | 高速/差分走线下方参考平面存在超过声明的缺口 | 未配置 | 0 | 0 |
| R-022 | FC-G07 | 高速/差分网存在超过声明的桩线/分支或违反点到点拓扑 | 未配置 | 0 | 0 |
| R-023 | FC-G08 | 等长组内走线长度差超过声明 max_delta_mm | 未配置 | 0 | 0 |
| R-024 | FC-G09 | 等长绕线自耦合间距/耦合长度或与其它网络间距不满足声明 | 未配置 | 0 | 0 |
| R-025 | FC-G10 | 高速网拐角转折角/绕线幅度几何质量不满足声明 | 未配置 | 0 | 0 |

规则状态：共 25 条，已配置 5 条（其中已检查 5 条、弃判 0 条），未配置 20 条；4 条有发现，3 条含未知项；未知项 4 项（见文末清单）。

未配置规则的输入需求：
- R-005：需要 `params.rails/signals + datasheet_facts.json` — 声明网络电压区间并在 datasheet_facts.json 中补充引脚绝对最大额定
- R-006：需要 `params.rails + params.signals + datasheet_facts.json (+ roles.supply_pin/supply_net/supply_by_pad)` — 声明供电轨与信号高电平区间，绑定信号参考的本地供电域，并补充 pin.max_offset_from_supply 手册事实
- R-007：需要 `params.injection_checks + datasheet_facts.json` — 声明断电轨电压、驱动电压与串联电阻，并补充钳位/注入电流手册事实
- R-008：需要 `params.roles(diode/mos) + params.states` — 为二极管/功率 MOS 声明方向模型与上电/断电状态
- R-009：需要 `params.timing + params.sequence_requirements` — 声明事件时间区间与最小上电间隔要求
- R-010：需要 `params.interlocks` — 声明 PG→EN 互锁引脚对与有效电平
- R-011：需要 `params.rc_models` — 声明 RC 复位回路、阶跃/阈值区间与释放时间要求
- R-012：需要 `params.protection + datasheet_facts.json` — 声明接口/TVS 保护条目与脉冲条件，并补充 TVS 手册事实
- R-013：需要 `params.fuses + datasheet_facts.json` — 声明保险丝路径与电路条件，并补充保险丝手册事实
- R-014：需要 `params.power_budget + datasheet_facts.json` — 声明逐轨负载预算（complete=true）并补充稳压器输出电流手册事实
- R-015：需要 `params.geometry.decap_max_mm + params.roles(decoupling)` — 声明去耦距离阈值并将去耦电容映射到目标引脚
- R-016：需要 `params.roles(thermal_pad) + geometry` — 声明散热焊盘角色、最少过孔数并确保焊盘/过孔几何可解析
- R-017：需要 `params.geometry.keepouts + geometry` — 声明禁布区区域/源器件与禁止对象类别
- R-019：需要 `params.routing.diff_pairs` — 声明差分对（p/n、max_skew_mm、max_vias、layers、线宽范围、coupled 等）
- R-020：需要 `params.routing.high_speed.nets` — 声明高速网及其约束（max_length_mm / max_vias / layers / 线宽范围）
- R-021：需要 `params.routing.reference_nets + max_plane_gap_mm` — 声明参考网络与允许缺口（可为每个网/差分对单独覆盖）
- R-022：需要 `params.routing.high_speed.nets[].max_stub_mm / topology` — 声明桩线长度上限或 point_to_point 拓扑要求（也可写在 diff_pairs 条目上）
- R-023：需要 `params.routing.length_groups` — 声明等长组（nets 至少 2 个）与其允许长度差 max_delta_mm
- R-024：需要 `params.routing.*.meander` — 声明绕线质量要求 meander{min_self_gap_mm, coupling_range_mm+max_coupled_length_mm, min_other_gap_mm}
- R-025：需要 `params.routing.*.corner / amplitude` — 声明拐角上限 corner.max_turn_deg 或绕线幅度范围 amplitude{min_mm,max_mm,max_delta_mm}

## 发现

### F-001 · P1 · R-004 · FC-I04 · deterministic

已声明的上拉网络 MISO 未找到连接至 IOVDD 的电阻支路（按声明的设计意图；网络成员：R11.2(2), U1.MISO(18)）

- 证据 `E-001`：pcb/PCB1.epcb2 — 位号 R11 / 焊盘 2 / 引脚 2 / 网络 MISO
- 证据 `E-002`：pcb/PCB1.epcb2 — 位号 U1 / 焊盘 18 / 引脚 MISO / 网络 MISO
- 证据 `E-003`：examples/public-case/intent.json — pullups[2]（net=MISO, rail=IOVDD）
- 影响：按声明的外部上拉要求，该网络缺少至目标轨的电阻支路；是否必需取决于设计意图与器件内部上拉。
- 验证：确认 MISO 是否需要外部上拉至 IOVDD；若需要，补接上拉电阻并复检。

### F-002 · P1 · R-018 · FC-I08 · inferred

待验证：网络 DVDD 在铜层疑似未连通：连通图得到 5 个连通组（网表声明 11 个焊盘）：组1: C1.2 (2), U2.5 (SENSE), U2.6 (VDD), U3.1 (VIN) | 组2: C6.2 (2), J2.1 (1) | 组3: C7.2 (2), U1.6 (DVDD) | 组4: R3.2 (2), U2.3 (MR#) | 组5: FB1.1 (1)（含过孔/覆铜或非轴对齐焊盘的近似几何推断，需结合 DRC 开路/未布线项复核）

- 证据 `E-004`：pcb/PCB1.epcb2 — 焊盘 C1.2 (17.145,-20.89)mm net=DVDD
- 证据 `E-005`：pcb/PCB1.epcb2 — 焊盘 U2.5 (15.4939,-21.811)mm net=DVDD
- 证据 `E-006`：pcb/PCB1.epcb2 — 焊盘 U2.6 (15.4939,-20.861)mm net=DVDD
- 证据 `E-007`：pcb/PCB1.epcb2 — 焊盘 U3.1 (20.113,-21.021)mm net=DVDD
- 证据 `E-008`：pcb/PCB1.epcb2 — 焊盘 C6.2 (8.652,-5.334)mm net=DVDD
- 证据 `E-009`：pcb/PCB1.epcb2 — 焊盘 J2.1 (5.5999,-5.3578)mm net=DVDD
- 证据 `E-010`：pcb/PCB1.epcb2 — 焊盘 C7.2 (25.654,-6.669)mm net=DVDD
- 证据 `E-011`：pcb/PCB1.epcb2 — 焊盘 U1.6 (26.4994,-8.3236)mm net=DVDD
- 证据 `E-012`：pcb/PCB1.epcb2 — 焊盘 R3.2 (9.7876,-20.828)mm net=DVDD
- 证据 `E-013`：pcb/PCB1.epcb2 — 焊盘 U2.3 (12.7939,-22.761)mm net=DVDD
- 证据 `E-014`：pcb/PCB1.epcb2 — 焊盘 FB1.1 (27.6211,-22.225)mm net=DVDD
- 影响：网表上属于同一网络的焊盘在 PCB 铜层可能未全部连通，可能存在未布线、断线或仅靠鼠线连接的开路。
- 验证：核对该网络的走线、过孔与覆铜连通性（含覆铜填充/热焊盘连接），或查看 review --drc 的开路/未布线项；补线或修复覆铜后复检。

### F-003 · P2 · R-002 · FC-P03 · inferred

待验证：控制类名称候选引脚 U2.CT（焊盘 4）所在焊盘未连接任何网络（引脚方向未判定），是否允许悬空需查手册

- 证据 `E-015`：pcb/PCB1.epcb2 — 位号 U2 / 焊盘 4 / 引脚 CT / 网络 (未连接)
- 影响：若器件要求该引脚经电容/电阻配置或固定电平，悬空会使延时、软启动或使能状态不确定。
- 验证：查阅 U2（TPS3808G33DBVR）手册中 CT 引脚说明：确认悬空对应的默认行为；若手册要求外接元件，补接后复检。
- 关联未知：U-003

### F-004 · INFO · R-003 · FC-I07 · deterministic

连接器 J1 的 3 个引脚与 IC 位号引脚同处一个网络，且网络成员仅含连接器/IC 位号（未判定器件类型）：1→U1.CE0（CE）; 3→U1.RE0（RE）; 2→U1.SE0（WE）

- 证据 `E-016`：pcb/PCB1.epcb2 — 位号 J1 / 焊盘 1 / 引脚 1 / 网络 CE
- 证据 `E-017`：pcb/PCB1.epcb2 — 位号 U1 / 焊盘 47 / 引脚 CE0 / 网络 CE
- 证据 `E-018`：pcb/PCB1.epcb2 — 位号 J1 / 焊盘 3 / 引脚 3 / 网络 RE
- 证据 `E-019`：pcb/PCB1.epcb2 — 位号 U1 / 焊盘 48 / 引脚 RE0 / 网络 RE
- 证据 `E-020`：pcb/PCB1.epcb2 — 位号 J1 / 焊盘 2 / 引脚 2 / 网络 WE
- 证据 `E-021`：pcb/PCB1.epcb2 — 位号 U1 / 焊盘 45 / 引脚 SE0 / 网络 WE
- 影响：按位号前缀归类，所列位号可能是功能 IC 或保护器件；若为功能 IC 直连，外露接口的瞬态与边沿会直接作用于其引脚（需核对绝对最大额定）。
- 验证：确认所列器件类型（保护器件或功能 IC）与接口外露程度：若为功能 IC 直连，评估串联电阻或 ESD 方案，并核对其引脚绝对最大额定值。
- 关联未知：U-004

### F-005 · INFO · R-003 · FC-I07 · deterministic

连接器 J2 的 3 个引脚与 IC 位号引脚同处一个网络，且网络成员仅含连接器/IC 位号（未判定器件类型）：8→U1.GPIO0（GPIO0_INT0）; 9→U1.GPIO1（GPIO1）; 10→U1.GPIO2（GPIO2）

- 证据 `E-022`：pcb/PCB1.epcb2 — 位号 J2 / 焊盘 8 / 引脚 8 / 网络 GPIO0_INT0
- 证据 `E-023`：pcb/PCB1.epcb2 — 位号 U1 / 焊盘 19 / 引脚 GPIO0 / 网络 GPIO0_INT0
- 证据 `E-024`：pcb/PCB1.epcb2 — 位号 J2 / 焊盘 9 / 引脚 9 / 网络 GPIO1
- 证据 `E-025`：pcb/PCB1.epcb2 — 位号 U1 / 焊盘 20 / 引脚 GPIO1 / 网络 GPIO1
- 证据 `E-026`：pcb/PCB1.epcb2 — 位号 J2 / 焊盘 10 / 引脚 10 / 网络 GPIO2
- 证据 `E-027`：pcb/PCB1.epcb2 — 位号 U1 / 焊盘 21 / 引脚 GPIO2 / 网络 GPIO2
- 影响：按位号前缀归类，所列位号可能是功能 IC 或保护器件；若为功能 IC 直连，外露接口的瞬态与边沿会直接作用于其引脚（需核对绝对最大额定）。
- 验证：确认所列器件类型（保护器件或功能 IC）与接口外露程度：若为功能 IC 直连，评估串联电阻或 ESD 方案，并核对其引脚绝对最大额定值。
- 关联未知：U-004

## 未知项

| 编号 | 关联 | 缺失信息 | 获取方式 |
| :--- | :--- | :--- | :--- |
| U-001 | R-001 | 各供电轨的器件手册去耦容值/数量要求（当前仅核对跨接电容存在性） | 查阅器件手册推荐去耦网络与容值，核对对应 C 位号取值 |
| U-002 | project | lceda-pro DRC/ERC 结果未提供，本报告不复核 DRC 状态 | 在 lceda-pro 中运行 DRC/ERC，或用 review --drc 在临时副本上执行 |
| U-003 | R-002 | U2（TPS3808G33DBVR）手册中 CT 引脚悬空时的行为定义 | 器件手册引脚功能表与应用信息 |
| U-004 | R-003 | 所列器件类型（是否 ESD/保护器件）、接口外露程度与引脚绝对最大额定值 | 器件手册应用信息 + 接口规格说明 |

## 意图参数来源

- 生成记录：`无`；完整性：存在手工改动/无法校验（手写参数文件：每段来源均按外部补充处理，不代表由已确认功能假设生成）
| 参数段 | 来源 | 生成摘要校验 |
| :--- | :--- | :--- |
| pullups | 外部补充（手写 params） | 外部补充/已改动 |

- 变更摘要：手写参数文件：每段来源均按外部补充处理，不代表由已确认功能假设生成。生成文件来自「工程观察/用户确认」，手工新增或改动的条目属于「外部补充」，不代表用户确认过的功能假设。

## 下一步问题（next_questions）

- Q-001 · R-005 · project · `r-005.not_configured`：请提供 params.rails/signals + datasheet_facts.json：声明网络电压区间并在 datasheet_facts.json 中补充引脚绝对最大额定
- Q-002 · R-006 · project · `r-006.not_configured`：请提供 params.rails + params.signals + datasheet_facts.json (+ roles.supply_pin/supply_net/supply_by_pad)：声明供电轨与信号高电平区间，绑定信号参考的本地供电域，并补充 pin.max_offset_from_supply 手册事实
- Q-003 · R-007 · project · `r-007.not_configured`：请提供 params.injection_checks + datasheet_facts.json：声明断电轨电压、驱动电压与串联电阻，并补充钳位/注入电流手册事实
- Q-004 · R-008 · project · `r-008.not_configured`：请提供 params.roles(diode/mos) + params.states：为二极管/功率 MOS 声明方向模型与上电/断电状态
- Q-005 · R-009 · project · `r-009.not_configured`：请提供 params.timing + params.sequence_requirements：声明事件时间区间与最小上电间隔要求
- Q-006 · R-010 · project · `r-010.not_configured`：请提供 params.interlocks：声明 PG→EN 互锁引脚对与有效电平
- Q-007 · R-011 · project · `r-011.not_configured`：请提供 params.rc_models：声明 RC 复位回路、阶跃/阈值区间与释放时间要求
- Q-008 · R-012 · project · `r-012.not_configured`：请提供 params.protection + datasheet_facts.json：声明接口/TVS 保护条目与脉冲条件，并补充 TVS 手册事实
- Q-009 · R-013 · project · `r-013.not_configured`：请提供 params.fuses + datasheet_facts.json：声明保险丝路径与电路条件，并补充保险丝手册事实
- Q-010 · R-014 · project · `r-014.not_configured`：请提供 params.power_budget + datasheet_facts.json：声明逐轨负载预算（complete=true）并补充稳压器输出电流手册事实
- Q-011 · R-015 · project · `r-015.not_configured`：请提供 params.geometry.decap_max_mm + params.roles(decoupling)：声明去耦距离阈值并将去耦电容映射到目标引脚
- Q-012 · R-016 · project · `r-016.not_configured`：请提供 params.roles(thermal_pad) + geometry：声明散热焊盘角色、最少过孔数并确保焊盘/过孔几何可解析
- Q-013 · R-017 · project · `r-017.not_configured`：请提供 params.geometry.keepouts + geometry：声明禁布区区域/源器件与禁止对象类别
- Q-014 · R-019 · project · `r-019.not_configured`：请提供 params.routing.diff_pairs：声明差分对（p/n、max_skew_mm、max_vias、layers、线宽范围、coupled 等）
- Q-015 · R-020 · project · `r-020.not_configured`：请提供 params.routing.high_speed.nets：声明高速网及其约束（max_length_mm / max_vias / layers / 线宽范围）
- Q-016 · R-021 · project · `r-021.not_configured`：请提供 params.routing.reference_nets + max_plane_gap_mm：声明参考网络与允许缺口（可为每个网/差分对单独覆盖）
- Q-017 · R-022 · project · `r-022.not_configured`：请提供 params.routing.high_speed.nets[].max_stub_mm / topology：声明桩线长度上限或 point_to_point 拓扑要求（也可写在 diff_pairs 条目上）
- Q-018 · R-023 · project · `r-023.not_configured`：请提供 params.routing.length_groups：声明等长组（nets 至少 2 个）与其允许长度差 max_delta_mm
- Q-019 · R-024 · project · `r-024.not_configured`：请提供 params.routing.*.meander：声明绕线质量要求 meander{min_self_gap_mm, coupling_range_mm+max_coupled_length_mm, min_other_gap_mm}
- Q-020 · R-025 · project · `r-025.not_configured`：请提供 params.routing.*.corner / amplitude：声明拐角上限 corner.max_turn_deg 或绕线幅度范围 amplitude{min_mm,max_mm,max_delta_mm}
- Q-021 · R-001 · R-001 · `r-001.unknown`：各供电轨的器件手册去耦容值/数量要求（当前仅核对跨接电容存在性）（获取方式：查阅器件手册推荐去耦网络与容值，核对对应 C 位号取值）
- Q-022 · project · project · `project.unknown`：lceda-pro DRC/ERC 结果未提供，本报告不复核 DRC 状态（获取方式：在 lceda-pro 中运行 DRC/ERC，或用 review --drc 在临时副本上执行）
- Q-023 · R-002 · U2 · `r-002.unknown`：U2（TPS3808G33DBVR）手册中 CT 引脚悬空时的行为定义（获取方式：器件手册引脚功能表与应用信息）
- Q-024 · R-003 · R-003 · `r-003.unknown`：所列器件类型（是否 ESD/保护器件）、接口外露程度与引脚绝对最大额定值（获取方式：器件手册应用信息 + 接口规格说明）

## 验证清单

- F-001（R-004）：确认 MISO 是否需要外部上拉至 IOVDD；若需要，补接上拉电阻并复检。
- F-002（R-018）：核对该网络的走线、过孔与覆铜连通性（含覆铜填充/热焊盘连接），或查看 review --drc 的开路/未布线项；补线或修复覆铜后复检。
- F-003（R-002）：查阅 U2（TPS3808G33DBVR）手册中 CT 引脚说明：确认悬空对应的默认行为；若手册要求外接元件，补接后复检。
- F-004（R-003）：确认所列器件类型（保护器件或功能 IC）与接口外露程度：若为功能 IC 直连，评估串联电阻或 ESD 方案，并核对其引脚绝对最大额定值。
- F-005（R-003）：确认所列器件类型（保护器件或功能 IC）与接口外露程度：若为功能 IC 直连，评估串联电阻或 ESD 方案，并核对其引脚绝对最大额定值。
- U-001（R-001）：查阅器件手册推荐去耦网络与容值，核对对应 C 位号取值
- U-002（project）：在 lceda-pro 中运行 DRC/ERC，或用 review --drc 在临时副本上执行
- U-003（R-002）：器件手册引脚功能表与应用信息
- U-004（R-003）：器件手册应用信息 + 接口规格说明

## 证据索引

| 编号 | 来源 | 定位 | 摘录 |
| :--- | :--- | :--- | :--- |
| E-001 | pcb/PCB1.epcb2 | 位号 R11 / 焊盘 2 / 引脚 2 / 网络 MISO | `PAD_NET designator=R11 pad=2 pin=2 net=MISO` |
| E-002 | pcb/PCB1.epcb2 | 位号 U1 / 焊盘 18 / 引脚 MISO / 网络 MISO | `PAD_NET designator=U1 pad=18 pin=MISO net=MISO` |
| E-003 | examples/public-case/intent.json | pullups[2]（net=MISO, rail=IOVDD） | `pullups[2] net=MISO rail=IOVDD params_sha256=c417a5c00280…` |
| E-004 | pcb/PCB1.epcb2 | 焊盘 C1.2 (17.145,-20.89)mm net=DVDD | `pad C1.2 net=DVDD layers=[1]` |
| E-005 | pcb/PCB1.epcb2 | 焊盘 U2.5 (15.4939,-21.811)mm net=DVDD | `pad U2.5 net=DVDD layers=[1]` |
| E-006 | pcb/PCB1.epcb2 | 焊盘 U2.6 (15.4939,-20.861)mm net=DVDD | `pad U2.6 net=DVDD layers=[1]` |
| E-007 | pcb/PCB1.epcb2 | 焊盘 U3.1 (20.113,-21.021)mm net=DVDD | `pad U3.1 net=DVDD layers=[1]` |
| E-008 | pcb/PCB1.epcb2 | 焊盘 C6.2 (8.652,-5.334)mm net=DVDD | `pad C6.2 net=DVDD layers=[1]` |
| E-009 | pcb/PCB1.epcb2 | 焊盘 J2.1 (5.5999,-5.3578)mm net=DVDD | `pad J2.1 net=DVDD layers=[1]` |
| E-010 | pcb/PCB1.epcb2 | 焊盘 C7.2 (25.654,-6.669)mm net=DVDD | `pad C7.2 net=DVDD layers=[1]` |
| E-011 | pcb/PCB1.epcb2 | 焊盘 U1.6 (26.4994,-8.3236)mm net=DVDD | `pad U1.6 net=DVDD layers=[1]` |
| E-012 | pcb/PCB1.epcb2 | 焊盘 R3.2 (9.7876,-20.828)mm net=DVDD | `pad R3.2 net=DVDD layers=[1]` |
| E-013 | pcb/PCB1.epcb2 | 焊盘 U2.3 (12.7939,-22.761)mm net=DVDD | `pad U2.3 net=DVDD layers=[1]` |
| E-014 | pcb/PCB1.epcb2 | 焊盘 FB1.1 (27.6211,-22.225)mm net=DVDD | `pad FB1.1 net=DVDD layers=[1]` |
| E-015 | pcb/PCB1.epcb2 | 位号 U2 / 焊盘 4 / 引脚 CT / 网络 (未连接) | `PAD_NET designator=U2 pad=4 pin=CT net=` |
| E-016 | pcb/PCB1.epcb2 | 位号 J1 / 焊盘 1 / 引脚 1 / 网络 CE | `PAD_NET designator=J1 pad=1 pin=1 net=CE` |
| E-017 | pcb/PCB1.epcb2 | 位号 U1 / 焊盘 47 / 引脚 CE0 / 网络 CE | `PAD_NET designator=U1 pad=47 pin=CE0 net=CE` |
| E-018 | pcb/PCB1.epcb2 | 位号 J1 / 焊盘 3 / 引脚 3 / 网络 RE | `PAD_NET designator=J1 pad=3 pin=3 net=RE` |
| E-019 | pcb/PCB1.epcb2 | 位号 U1 / 焊盘 48 / 引脚 RE0 / 网络 RE | `PAD_NET designator=U1 pad=48 pin=RE0 net=RE` |
| E-020 | pcb/PCB1.epcb2 | 位号 J1 / 焊盘 2 / 引脚 2 / 网络 WE | `PAD_NET designator=J1 pad=2 pin=2 net=WE` |
| E-021 | pcb/PCB1.epcb2 | 位号 U1 / 焊盘 45 / 引脚 SE0 / 网络 WE | `PAD_NET designator=U1 pad=45 pin=SE0 net=WE` |
| E-022 | pcb/PCB1.epcb2 | 位号 J2 / 焊盘 8 / 引脚 8 / 网络 GPIO0_INT0 | `PAD_NET designator=J2 pad=8 pin=8 net=GPIO0_INT0` |
| E-023 | pcb/PCB1.epcb2 | 位号 U1 / 焊盘 19 / 引脚 GPIO0 / 网络 GPIO0_INT0 | `PAD_NET designator=U1 pad=19 pin=GPIO0 net=GPIO0_INT0` |
| E-024 | pcb/PCB1.epcb2 | 位号 J2 / 焊盘 9 / 引脚 9 / 网络 GPIO1 | `PAD_NET designator=J2 pad=9 pin=9 net=GPIO1` |
| E-025 | pcb/PCB1.epcb2 | 位号 U1 / 焊盘 20 / 引脚 GPIO1 / 网络 GPIO1 | `PAD_NET designator=U1 pad=20 pin=GPIO1 net=GPIO1` |
| E-026 | pcb/PCB1.epcb2 | 位号 J2 / 焊盘 10 / 引脚 10 / 网络 GPIO2 | `PAD_NET designator=J2 pad=10 pin=10 net=GPIO2` |
| E-027 | pcb/PCB1.epcb2 | 位号 U1 / 焊盘 21 / 引脚 GPIO2 / 网络 GPIO2 | `PAD_NET designator=U1 pad=21 pin=GPIO2 net=GPIO2` |
| E-028 | examples/public-case/intent.json | pullups[0]（net=CS#, rail=IOVDD） | `pullups[0] net=CS# rail=IOVDD min_ohm=1000 max_ohm=10000 params_sha256=c417a5c00280…` |
| E-029 | pcb/PCB1.epcb2 | 位号 R12 / Value '10kΩ'（来源 device_default） / 焊盘 1 / 引脚 1 / 网络 CS# | `PAD_NET designator=R12 pad=1 value=10kΩ value_source=device_default net=CS#` |
| E-030 | pcb/PCB1.epcb2 | 位号 R12 / Value '10kΩ'（来源 device_default） / 焊盘 2 / 引脚 2 / 网络 IOVDD | `PAD_NET designator=R12 pad=2 value=10kΩ value_source=device_default net=IOVDD` |
| E-031 | examples/public-case/intent.json | pullups[1]（net=RESET#, rail=IOVDD） | `pullups[1] net=RESET# rail=IOVDD min_ohm=1000 max_ohm=10000 params_sha256=c417a5c00280…` |
| E-032 | pcb/PCB1.epcb2 | 位号 R13 / Value '10kΩ'（来源 device_default） / 焊盘 1 / 引脚 1 / 网络 RESET# | `PAD_NET designator=R13 pad=1 value=10kΩ value_source=device_default net=RESET#` |
| E-033 | pcb/PCB1.epcb2 | 位号 R13 / Value '10kΩ'（来源 device_default） / 焊盘 2 / 引脚 2 / 网络 IOVDD | `PAD_NET designator=R13 pad=2 value=10kΩ value_source=device_default net=IOVDD` |

## 覆盖范围与限制

- 数据来源：`.eprj3` 索引与 `pcb/*.epcb2` 记录流（网表、器件属性、符号引脚表）；未读取原理图页图形。
- 未执行 DRC/ERC、仿真或实测；相关结论以器件手册与上电测量为准。
- 未提供 datasheet_facts.json：依赖手册事实的规则未配置或已记入未知项，不得视为通过。
- 已纳入设计意图参数文件 `examples/public-case/intent.json`（sha256 `c417a5c00280…`）；未声明的设计意图不在本次判定范围内。
