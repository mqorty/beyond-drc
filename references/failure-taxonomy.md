# 失效类目录（failure taxonomy）

编号：`FC-<P|I|G><nn>`；每个失效类对应一条或多条规则 `R-xxx`。

| 失效类 | 名称 | 规则 | 状态 |
| :--- | :--- | :--- | :--- |
| FC-P01 | 供电轨静态超载 / 裕量不足 | R-014 | 已实现（需 `power_budget` + 手册额定） |
| FC-P02 | 多电源域上电/掉电反灌 | R-007 / R-008 | 已实现（需 `injection_checks` / `states` + `roles`；R-008 仅模型化二极管/体二极管） |
| FC-P03 | 控制类命名引脚孤立（悬空/单引脚网络） | R-002 | 已实现 |
| FC-P04 | 保护器件选型与位置 | R-012 / R-013 | 部分实现（TVS 同网络 VRWM/Vc 选型；保险丝串联/旁路/额定/分断/曲线；物理入口顺序记未知项） |
| FC-P05 | 稳压器与去耦配置 | R-001 | 已实现 |
| FC-P07 | 上电/复位时序与使能互锁 | R-009 / R-010 / R-011 | 已实现（需 `timing`/`interlocks`/`rc_models`） |
| FC-I01 | 引脚绝对最大额定越界 | R-005 / R-006 | 已实现（需 `signals`/`rails` + 手册额定） |
| FC-I07 | 外部接口直连器件引脚 | R-003 | 已实现 |
| FC-I04 | 上下拉缺失 / 阻值不当 | R-004 | 已实现（上拉支路与等效阻值） |
| FC-G01 | 去耦电容到引脚的距离 | R-015 | 已实现（焊盘中心距近似） |
| FC-G02 | 散热焊盘缺少过孔 | R-016 | 已实现（轴向包围盒计数；层跨度记未知项） |
| FC-G03 | 晶振 / 天线 / 高频区净空不足 | R-017 | 已实现（禁布区包围盒 vs 走线/过孔/POURED 填充与描边/器件；轴向近似） |
| FC-I08 | 同网络焊盘在铜层未连通（开路/断开铜岛） | R-018 | 已实现（Union-Find 铜连通图；缺几何/覆铜不可解析记未知项；v0.21 修正底面非对称封装局部 Y 镜像变换，消除 F103 Q1 两条假开路） |
| FC-G04 | 差分对走线不同层 / 长度不等 / 过孔过多 / 线宽越界 / 耦合不足 | R-019 | 已实现（需 `routing.diff_pairs` + 离线几何；耦合比例为采样模型） |
| FC-G05 | 高速网走线过长 / 过孔过多 / 偏离允许层 / 线宽越界 | R-020 | 已实现（需 `routing.high_speed` + 离线几何） |
| FC-G06 | 高速 / 差分走线下方参考平面不连续（跨分割/开槽） | R-021 | 已实现（需 `routing.reference_nets/max_plane_gap_mm` + 离线几何；采样模型） |
| FC-G07 | 高速 / 差分网存在超限桩线/分支或违反点到点拓扑 | R-022 | 已实现（需 `max_stub_mm`/`topology` + 离线几何；树拓扑检查） |
| FC-G08 | 等长组内走线长度不匹配 | R-023 | 已实现（需 `length_groups` + 离线几何；中心线长度） |
| FC-G09 | 等长绕线自耦合/间距不足 | R-024 | 已实现（需 `meander` + 离线几何；走线线段几何） |
| FC-G10 | 高速走线拐角过锐 / 绕线幅度不当 | R-025 | 已实现（需 `corner`/`amplitude` + 离线几何；先合并同层同宽无分叉共线连续段，保留原始图元映射；转折角与 U 形支腿中心距；无可测支腿/仅 1 对记未知） |
| FC-P06 / FC-I02 / FC-I03 / FC-I05 / FC-I06 | 反馈分压、电平兼容、双驱动、strap、专用引脚 | — | 候选（未实现） |

字段：**机制**（失效怎么发生）、**DRC 盲区**（为什么 DRC 通过也看不到）、**所需数据**、**判定**、**缺数据时**。

---

## P：电源与上电通路

### FC-P01 供电轨静态超载 / 裕量不足（已实现：R-014）
- 机制：同一电源轨上所有负载电流之和超过前级额定输出（含降额）。
- DRC 盲区：DRC 不做电流计算。
- 所需数据：`params.power_budget`（源器件、逐负载电流区间、降额比例、`complete=true`）、手册 `regulator.output_current_max`。
- 判定：累计各负载最小/最大区间，仅最小合计 > 额定上限（且事实 guaranteed）→ P0；仅最大合计 > 额定 → P1 inferred（预算上界/选型保证缺口，不称确定超载）；最小合计 > 额定×(1−reserve_ratio) → P1，仅上界越降额 → P1 inferred；负值/不完整/负载未接该轨/推荐值或假设值不得 P0；PPTC 事实不适用。缺源/缺手册事实/单位不符 → `U-xxx`。
- 规则实现：`R-014`。

### FC-P02 多电源域上电/掉电反灌（已实现：R-007 / R-008）
- 机制：A 域已上电、B 域未上电时，A 域 IO 经钳位二极管或 MOS 体二极管向 B 域供电；两路电源经体二极管互灌。
- DRC 盲区：需要器件内部结构与电源域关系，DRC 只看网络连通。
- 所需数据：`injection_checks`（victim、`off_voltage_v`、驱动电压区间、总串联电阻）、手册 `pin.clamp_model` / `pin.injection_current_max` / `pin.power_off_tolerant`；`states`（各轨 on/off）与 `roles` 中二极管/功率 MOS 的引脚方向。
- 判定：
  - R-007：`Iinj = max(0,(Vdriver−Voff−Vf)/Rtotal)` 按区间计算；仅 `kind=guaranteed` 钳位事实且钳位模型有保证时，下限 > 允许注入电流 → P0 deterministic；`assumed/typical` 钳位模型（如把 ESD 导通边界当 vf）只输出 P1 inferred“模型假设”，不称保证下限；上限可能超限 → P1 inferred。钳位模型缺失、断电电压未声明（不默认 0V）、电阻缺失或非正、victim 网络不一致 → `U-xxx`。
  - R-008：按声明的二极管（anode→cathode）与 MOS 体二极管方向建图，从 on 轨搜索到 off 轨的路径 → P1 inferred；措辞为“方向可达路径”，不表示实际导通（未建模压降/偏置/栅极/负载）。方向或状态未声明 → `U-xxx`。
- 规则实现：`R-007`（FC-I01 相关注入限值复用）、`R-008`。

### FC-P03 控制类命名引脚孤立（已实现：R-002）
- 机制：EN、RESET、CT、BOOT、CS 等名称的引脚未连接其他器件（网络为空或网络仅含该引脚），或仅靠内部上下拉工作，上电与延时行为可能不确定。
- DRC 盲区：ERC 通常只给泛化的悬空引脚 warn，不区分控制语义与默认行为；DRC 不做逻辑判断。
- 所需数据：引脚连接（网表）、引脚名、器件手册对该引脚悬空行为的定义。
- 判定：引脚名分词命中控制关键词，且其焊盘网络为空或仅含该引脚 → `inferred` finding（P2），claim 以“待验证”开头并注明引脚方向未判定；`net_known=false` 的缺失 PAD_NET 字段记未知项而不是跳过；手册行为写入未知项。
- 规则实现：`R-002`；关键词集合（按名称，不判定输入/输出方向）`EN, ENABLE, ON, OFF, RESET, NRST, RST, MR, BOOT, BOOT0, CT, DELAY, SS, SHDN, WDI, CE, CS`；状态输出 `PG, PGOOD, POK, FAULT` 不参与（悬空常见且合理）。

### FC-P04 保护器件选型与位置（部分实现：R-012）
- 机制：TVS/ESD 位于限流元件之后、反接保护 MOS 的 Vgs 超限、保险丝不在总入口、TVS 工作电压与电源轨不匹配。
- DRC 盲区：DRC 不解析保护链顺序与器件参数。
- 所需数据：`protection`（net、entry、victim、device、pulse、peak_a、可选 `allow_transient_v`）、手册 `tvs.vrwm`、`tvs.clamping_voltage`（condition: pulse/current_a）、victim `pin.abs_max_voltage`。
- 判定：保护器件不在声明网络 → P1 deterministic；正常电压下限 > VRWM → P1 deterministic（事实 guaranteed），区间跨界 → P2 inferred；仅同脉冲同电流条件点 Vc 超限：声明允许值 → P1 deterministic（手册最大保证值选型缺口，不称实际必然过压），victim abs max 近似 → P1 inferred；回流端未确认接地时停止依赖端压的判定并记未知项。缺手册事实、更高/更低电流点未覆盖、脉冲条件不匹配、entry/victim 不同网、TVS 回流端非地 → `U-xxx`。
- 未实现：入口→TVS→victim 的走线顺序精算（铜图/覆铜/T 分支时按残留未知项弃判）、反接保护 Vgs 等。
- 规则实现：`R-012`、`R-013`（保险丝：见下）。
- 补充 R-013 保险丝：params `fuses`（device/input/output、`circuit_voltage_v`、`short_circuit_current_a`、可选 `max_clear_ms`）+ 手册 `fuse.rated_voltage` / `fuse.breaking_capacity` / `fuse.trip_time`（condition `{current_a}`）。仅一次性保险丝适用；手册事实为 `ptc.max_fault_current`/`ptc.rated_voltage`（PPTC）时直接弃判并说明模型不适用。输入输出同网或未跨接 → P1 deterministic；仅 ≤1Ω 电阻/电感/磁珠计为直流通路旁路（电容不计；方向未建模 D/Q 记未知）→ P1 deterministic；电路电压区间下限 > 额定电压区间上限 → P0 deterministic（guaranteed），区间交叉 → P2 inferred；预期短路电流区间下限 > 分断能力区间上限 → P0，区间交叉 → P1 inferred；时间-电流曲线点（电流 ≤ 声明短路电流下限，取最慢）> `max_clear_ms` → P1 inferred（预熔/曲线时间 ≠ 总切断时间）；缺电路电压/短路电流/手册事实/覆盖曲线点 → `U-xxx`；物理入口顺序记残留未知项。

### FC-P05 稳压器与去耦配置（已实现：R-001）
- 机制：LDO/DC-DC 输入输出电容缺失或不满足手册稳定条件；去耦电容距引脚过远。
- DRC 盲区：DRC 不检查容值、ESR 与电容存在性。
- 所需数据：供电引脚（引脚名）、网络、电容（位号前缀 `C`）与对地连接；手册推荐容值。
- 判定：供电命名网络上没有同时连接该网络与地网络的电容 → `deterministic` finding（P2），claim 只陈述“未见跨接电容”，不声称电路必然失效；`VREF*` 不作为供电引脚处理；容值/数量是否满足手册记为未知项。
- 规则实现：`R-001`；供电引脚名匹配 `*VDD` / `VDD*` / `*VCC` / `VCC*`（覆盖 `AVDD`、`VDDA`、`VDD_1`、`VCCIO`）/ `VIN` / `VBAT` / `VBUS` / `V+`；`VREF*` 不计入；地网络名含 `GND` / `VSS`。

### FC-P07 上电/复位时序与使能互锁（已实现：R-009 / R-010 / R-011）
- 机制：上电顺序间隔不足、PG 未真正控制 EN（恒高或固件替代）、RC 复位释放过快或过慢。
- DRC 盲区：DRC 不看时间区间、使能逻辑与 RC 参数。
- 所需数据：
  - R-009：`timing`（事件 → 毫秒区间）与 `sequence_requirements`（first/second/min_delay_ms）。
  - R-010：`interlocks`（pg/en 引脚引用，可选 `pg_active_level`/`en_active_level`）、`rails`。
  - R-011：`rc_models`（target、resistor、capacitor、`vstep_v`、`vth_v`、可选 `r_tolerance`/`c_tolerance`/`min_release_ms`/`max_release_ms`）。
- 判定：R-009 间隙上限不足 → P1 deterministic、下限不足 → P2 inferred；R-010 EN 固定电平或被上下拉固定/直连电平相反 → P1 deterministic，网表未见连接 → P1 inferred，EN 网络含未建模 IC → `U-xxx`；R-011 用 `t=-RC·ln(1−Vth/Vstep)` 计算含容差区间，均以 `inferred` 输出并注明“理想阶跃一阶 RC 估算”；缺阈值/容差非法/网络有额外负载/缺时间要求 → `U-xxx`。
- 规则实现：`R-009`、`R-010`、`R-011`。

### FC-P06 反馈 / 分压网络接错（候选）
- 机制：FB 分压比错误、FB 接到非目标轨、上下拉电阻值使输出偏离设计值。
- DRC 盲区：连通但错误的网络 DRC 全绿。
- 所需数据：稳压器参考电压与公式（手册）、网络拓扑、电阻值。
- 判定：由手册公式重算标称输出并与网络名/设计声明比对；缺手册 → `U-xxx`。

---

## I：引脚级电气边界

### FC-I01 引脚绝对最大额定越界（已实现：R-005 / R-006）
- 机制：引脚电压超过器件绝对最大额定（如 VI > VDD+0.3V）。
- DRC 盲区：DRC 不知道器件耐压。
- 所需数据：`params.signals`（`high_v` 区间）、`params.rails`（`voltage_v` 区间）、`params.roles`（可选 `supply_net`）、手册 `pin.abs_max_voltage` 与 `pin.max_offset_from_supply`。
- 判定：R-005 电压区间下限 > abs max → P0 deterministic，上限越界但下限未越界 → P2 inferred；R-006 信号最高电压 − 供电最低电压 > 允许偏移 → P0 deterministic。缺电压区间或手册事实/冲突/单位不符 → `U-xxx`。
- 规则实现：`R-005`、`R-006`。

### FC-I02 逻辑电平不兼容（候选）
- 机制：驱动端 VOH 低于接收端 VIH，或 VOL 高于 VIL。
- DRC 盲区：不判断电平。
- 所需数据：两侧器件手册 VOH/VOL/VIH/VIL、供电电压。
- 判定：逐项比较；缺参数 → `U-xxx`。

### FC-I03 推挽输出对推挽输出（候选）
- 机制：两个输出脚直连同一网络并驱向相反电平。
- DRC 盲区：网络连通即合法，方向需器件语义。
- 所需数据：引脚方向/类型、开漏/三态配置。
- 判定：需要器件语义；仅凭网络连通只作 `inferred` 提示。

### FC-I04 上下拉缺失 / 阻值不当（已实现：R-004）
- 机制：已声明需要上拉的网络没有通向目标电源轨的电阻支路，或多个上拉并联后等效阻值超出允许范围。
- DRC 盲区：悬空/阻值不当不报错，DRC 不知道总线规范或设计意图。
- 所需数据：设计意图声明（`--params` 的 `pullups`: `net`、`rail`、可选 `min_ohm`/`max_ohm`）、电阻位号（`R`+数字）与 `Value`、网络成员。
- 判定：`net` 与 `rail` 均在网表中且无电阻同时连接两者 → `deterministic` finding（P1，违反明确声明的外部支路要求）；有多条支路时按并联公式 `1/Σ(1/Rᵢ)` 计算等效阻值，超出 `[min_ohm, max_ohm]` → `deterministic` finding（P2）。
- 容错：`net` 或 `rail` 不在网表、`Value` 无法解析（如 `DNP`）、阻值为 0Ω（无论是否声明范围）→ 未知项，不产生 finding。参数 JSON 结构/类型/范围非法（`pullups` 非数组、缺少 `net`/`rail`、非数值、非有限、负值、`min_ohm > max_ohm`）→ CLI 直接报错退出码 2。
- 证据：finding 的证据包含电阻引脚定位、`Value` 与 `value_source`（`pcb_instance` / `device_default` / `schematic_instance`）、以及 `--params` 文件路径与 `pullups[i]` 声明摘要（含参数文件 sha256 前缀）。
- 规则实现：`R-004`；阻值解析支持 `10kΩ`、`4.7k`、`4k7`、`2.2Ω`、`0Ω`、`1MΩ`、`100R`。

### FC-I05 启动配置（strap/BOOT）与预期模式不符（候选）
- 机制：BOOT 脚电平/采样脚状态使芯片进入非预期启动模式。
- DRC 盲区：不关心配置含义。
- 所需数据：启动模式表（手册）、strap 脚连接、目标模式声明。
- 判定：按模式表核对；缺手册 → `U-xxx`。

### FC-I06 专用引脚被当作普通 IO 使用（候选）
- 机制：ADC 输入、基准脚、晶振脚、调试脚被复用为普通信号或接了不允许的负载。
- DRC 盲区：不判断功能。
- 所需数据：符号引脚名 + 手册引脚功能表。
- 判定：引脚名与连接意图比对；模糊处 `inferred`。

### FC-I07 外部接口直连器件引脚（已实现：R-003）
- 机制：连接器引脚与 IC 引脚位于同一信号网络，且该网络没有其他器件；外部瞬态与边沿直接作用于所列器件引脚（若所列器件本身是 ESD/保护器件，则属于保护路径）。
- DRC 盲区：网络连通即合法，DRC 不识别接口防护拓扑。
- 所需数据：连接器位号（`J`/`CN`/`CON`+数字）、IC 位号（`U`/`IC`+数字）、网络成员、供电引脚识别。
- 判定：信号网络同时包含连接器位号与 IC 位号引脚，且网络成员**全部**为连接器/IC 位号（按位号前缀识别，任何其他位号如电阻、电容、保护器件都会使规则不触发）；按连接器聚合为一条 `INFO` 观察，列出 `连接器焊盘→IC.引脚（网络）` 对照；claim 不声称所列器件类型或保护效果。
- 规则实现：`R-003`。

---

## G：布局几何粗检（候选）

### FC-G01 去耦电容到引脚的距离（已实现：R-015）
- 机制：电容存在但离引脚过远，高频回路失效。
- 判定：按 `roles` 中 `decoupling` 的 `target` 与 `geometry.decap_max_mm`，用离线几何焊盘中心距比较；超阈值 → P1 deterministic（注明中心距近似，未含轮廓/走线）；缺焊盘坐标 → `U-xxx`。
- 规则实现：`R-015`。

### FC-G02 散热焊盘缺少过孔 / 铜连接不足（已实现：R-016）
- 机制：带 EP 的封装无过孔或铜面积过小。
- 判定：按 `roles` 中 `thermal_pad` 的焊盘号、`min_vias`/`min_hole_mm`（或 `geometry.thermal_via_min`），用焊盘自身旋转与标称尺寸判断过孔是否位于真实轮廓内（非轴向包围盒），统计同网络且孔径达标的过孔；不足 → P1 deterministic；过孔层跨度/铜层直连无法从记录确认 → 记残留未知项；缺几何/异形焊盘/过孔属性不全 → `U-xxx`。
- 规则实现：`R-016`。

### FC-G03 晶振 / 天线 / 高频区净空不足（已实现：R-017）
- 机制：敏感区域走线、铺铜或器件过近。
- 所需数据：`geometry.keepouts`（`component` 或 `bbox_mm`、可选 `margin_mm` / `layers` / `forbid` / `exempt_components` / `exempt_nets`）与离线几何（走线中心线+线宽、过孔外径、POURED 填充多边形+孔洞/描边连接条、其他器件焊盘）。
- 判定：禁布区（源器件焊盘合并包围盒或显式 bbox 外扩 margin）检查：走线线段到矩形精确距离（含线宽）、过孔圆、覆铜填充（POURED 外环+孔洞奇偶）/描边连接条、其他器件焊盘——旋转 RECT 焊盘用 SAT 精确判定；非矩形焊盘仅包围盒重叠降为 P2 inferred。精确相交 → P1 deterministic，证据列出对象、网络、层与坐标；仅包围盒重叠 → P2 inferred。
- 缺数据：缺源器件焊盘几何/区域定义、工程无任何走线/过孔/覆铜几何、覆铜填充/边界无法解析（仅跳过该条并继续其他对象）、非法 margin/layers/forbid → `U-xxx`。
- 近似说明：非矩形/异形焊盘仍用包围盒；覆铜用 POURED 多边形（多外环/孔洞奇偶）+ 描边折线，ARC 按弦高 ≤0.01mm 自适应采样；无 POURED 的旧几何退回 POUR 边界。
- 规则实现：`R-017`。

### FC-I08 同网络焊盘在铜层未连通（已实现：R-018）
- 机制：网表声明同属一个网络的焊盘在 PCB 铜层分成多个连通组（未布线、断线、仅鼠线连接或覆铜孤岛）。
- DRC 盲区：DRC 通常只报未布线/间距，不给出按铜几何重建的连通组；跨层/覆铜/描边连接需要几何连通图。
- 所需数据：`geometry.json` 的焊盘坐标/尺寸/层与通孔属性、走线（线宽）、过孔（外径、viaType）、POURED 填充（外环+孔洞）与描边连接条；`nets.json` 提供期望焊盘集合。
- 判定：同网络、同层的焊盘/走线/过孔/覆铜填充/描边按近似接触建边（Union-Find）；通孔焊盘与 NORMAL 过孔跨层；焊盘分组 >1 或存在孤立焊盘 → finding。分级：仅当无过孔/覆铜/近似焊盘/未知项且几何完整（无未解析 LINE/VIA/POUR/缺失焊盘）时给 P1 deterministic`exact_simple`（CAL-B 标定）；否则 P1 inferred（待验证）。缺焊盘几何、覆铜填充不可解析、过孔类型非 NORMAL 且无层跨度、未解析图元 → 该网络记 `U-xxx`，不误报开路。
- 坐标校准：底面器件按 `component + R(angle)·local` 计算（经 lceda-pro 4.1.128 对 ADS1220 L4/L5/L6 与 AD5941 C1 实测校准，底面不再额外镜像）。
- 规则实现：`R-018`（`bdrc.copper.build_copper_graph`）；R-012/R-013 复用该图检查入口→保护器件→负载的铜层连通与最短路顺序。

### FC-G04 差分对走线（已实现：R-019）
- 机制：差分对两条网布在不同层、长度差过大（对内偏斜）、过孔过多或不对称、线宽偏离声明范围、长区间未紧耦合，都会破坏差模阻抗与共模抑制。
- DRC 盲区：DRC 只查间距/未布线，不比较两条网的长度差、层一致性、过孔数与耦合比例。
- 所需数据：`params.routing.diff_pairs[]`（`p`/`n`、可选 `name`/`max_skew_mm`/`max_vias`/`layers`/`min_width_mm`/`max_width_mm`/`coupled{max_gap_mm,min_ratio}`）与离线几何（走线段中心线/层/线宽、过孔数）。
- 判定：缺走线 → `U-xxx`；层不一致/跨层、长度差超限、过孔超限、层/线宽越界 → P1 deterministic（几何不完备降 inferred）；耦合比例低于 `min_ratio` → P1 inferred（0.1mm 采样）。
- 规则实现：`R-019`（`bdrc.routing.rule_diff_pair_routing`）。

### FC-G05 高速网走线约束（已实现：R-020）
- 机制：高速单端网走线过长、换层（过孔）过多、偏离允许布线层或线宽越界，带来时延/残桩/阻抗不连续风险。
- 所需数据：`params.routing.high_speed.nets{}`（`max_length_mm`/`max_vias`/`layers`/`min_width_mm`/`max_width_mm`）与离线几何。
- 判定：各项超限 → P1 deterministic（几何不完备或网络有未知问题降 inferred）；无走线 → `U-xxx`；不计算欧姆级阻抗与载流。
- 规则实现：`R-020`（`bdrc.routing.rule_high_speed_routing`）。

### FC-G06 参考平面连续性（已实现：R-021）
- 机制：高速/差分走线下方参考平面被分割、开槽或长段避让掏空，回流路径被迫绕行，环路电感与串扰/辐射增大。
- DRC 盲区：DRC 不评估高速线正下方参考网络铜的连续性。
- 所需数据：`params.routing.reference_nets`（全局或按网/按对）与 `max_plane_gap_mm`；离线几何中的覆铜填充/描边、该网络走线/过孔/焊盘（相邻层）。
- 判定：沿走线中心线 0.05mm 采样，无参考铜的连续长度超过 `max_plane_gap_mm` → P1 inferred；未声明参考网络/缺口或无走线 → `U-xxx`。
- 规则实现：`R-021`（`bdrc.routing.rule_reference_plane`）。

### FC-G07 高速网桩线 / 分支拓扑（已实现：R-022）
- 机制：高速/差分网出现 T 型分支、多余焊盘终端或悬空走线端（桩线），信号在天线残桩上反射/谐振；点到点拓扑被破坏。
- DRC 盲区：DRC 不分析走线拓扑，不会指出分支/悬空端长度。
- 所需数据：`routing.high_speed.nets[].max_stub_mm` / `topology`（或 `diff_pairs[]` 上同名字段）与离线几何（走线、过孔、焊盘中心）。
- 判定：按走线中心线端点（0.02mm 容差）、过孔、焊盘中心切分建图；要求单一连通树（环路/多连通部分/终端不足 → `U-xxx`）。`point_to_point` 须恰 2 个焊盘终端且无分支；`max_stub_mm` 限制偏离主路径（两最远焊盘终端间的直径）的分支长度与悬空桩线长度；超限 → P1 deterministic（几何不完备降 inferred）。
- 规则实现：`R-022`（`bdrc.topology.rule_routing_topology`）。

### FC-G08 等长组内走线长度不匹配（已实现：R-023）
- 机制：并行总线/时钟组内各网走线总长差异过大，通道间时序偏斜，建立/保持余量不足。
- 所需数据：`routing.length_groups[]`（`name`、`nets`≥2、`max_delta_mm`）与离线几何。
- 判定：组内各网铜中心线总长最长−最短 > `max_delta_mm` → P1 deterministic（几何不完备降 inferred）；成员网无走线 → `U-xxx` 并放弃该组；未折算介质延迟与过孔垂直段。
- 规则实现：`R-023`（`bdrc.topology.rule_length_group`）。

### FC-G09 等长绕线自耦合 / 间距不足（已实现：R-024）
- 机制：蛇形/等长绕线的相邻平行段过近（同网自耦合使阻抗下降、延时增量打折）或耦合段过长；绕线贴近其它网络造成串扰。
- DRC 盲区：DRC 只抓制造间距与短路，不评价绕线质量（自耦合间距/耦合长度/对邻近网络的高速间距）。
- 所需数据：`routing.high_speed.nets[].meander` 或 `routing.diff_pairs[].meander`：`min_self_gap_mm`（必填）、`coupling_range_mm`+`max_coupled_length_mm`（成对）、`min_other_gap_mm`；离线几何（走线层/中心线/线宽）。
- 判定：同层线段两两比较（平行 ≤5°、投影重叠 > 0.01mm、非接触/共线）；同网边缘间距 < min_self_gap_mm → P1 deterministic；边缘间距 ≤ coupling_range 的同网平行段重叠合计 > max_coupled_length_mm → P1 deterministic；与本层其它网络（差分对成员排除配对网）最小边缘间距 < min_other_gap_mm → P1 deterministic；几何不完备（或其它网间距检查遇未解析图元）降 inferred；无走线 → `U-xxx`。
- 规则实现：`R-024`（`bdrc.meander.rule_meander_quality`）。

### FC-G10 高速走线拐角过锐 / 绕线幅度不当（已实现：R-025）
- 机制：90° 直角、锐角/回折或过密绕线幅度造成阻抗不连续与自耦合/环路面积异常。
- DRC 盲区：DRC 不评价走线转折角与蛇形幅度几何质量。
- 所需数据：`routing.high_speed.nets[].corner`/`amplitude`（或 `diff_pairs[]` 上同名字段）：`corner{max_turn_deg}`、`amplitude{min_mm,max_mm,max_delta_mm}`；离线几何（走线层/中心线）。
- 判定：交汇点（端点 0.001mm 量化、T 节点切分）最陡转折角 > max_turn_deg+0.05° → P1 deterministic；发夹支腿对（同网平行 ≤5°、投影重叠、一端经 ≤2 段相连）中心线距 < min_mm / > max_mm / 极差 > max_delta_mm → P1 deterministic；几何不完备降 inferred；无走线 → `U-xxx`。
- 规则实现：`R-025`（`bdrc.corner.rule_corner_amplitude`）。v0.21 先合并同层、同宽、无分叉（顶点度=2）的共线连续段（保留原始图元 ID/段索引映射），使物理形状不随编辑器拆段数改变；无可测发夹支腿或仅 1 对支腿无法判极差时记动态未知项，不静默通过。

---

## 新规则入库条件

1. 明确所属 `FC-xx` 与 DRC 盲区理由。
2. 至少 1 个正例（应报）与 1 个负例（不应报）在测试中通过。
3. 缺数据走 `U-xxx`，不产生 finding。
4. 不硬编码位号或芯片型号；参数来自工程文件或显式输入。
