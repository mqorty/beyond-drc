# 决策记录（ADR）

> 只记已拍板且影响实现的决定；推翻需新增一条并注明取代关系。

## D-001 赛道与形态（2026-12-16，定稿）
- 赛道：AI Agent（Agent / Skill / Workflow）；形态：**Agent Skill**。

## D-002 定位（2026-12-16，定稿）
- DRC 之后的通用设计复核：读 `.eprj3` 的网表、器件属性与 PCB 数据，输出带证据的报告与验证清单。
- **只读**：不改工程、不自动修复、不自动布局布线、不做全流程生成。

## D-003 数据入口（2026-12-16）
- 实测：`lceda-pro` 的 `invoke` 依赖运行中的编辑器窗口（`doctor` 返回 `connected:false` 时不可用）。
- 采用：**离线纯文本解析 `.eprj3`（`.esch2`/`.epcb2` 行记录）为主干**，`lceda-pro` 作为可选增强（DRC/ERC 结果、官方导出、`format validate`）。

## D-004 V1 范围收窄（2026-12-16）
- 主线一：电源与上电通路；主线二：引脚级电气边界。
- 几何只保留可直接计算的粗检（去耦距离、散热焊盘过孔、晶振/天线净空）。
- 规则以可证伪为准：每条入库前需正例 + 负例。

## D-005 证据与未知项记账（2026-12-16）
- 编号体系 `FC / R / F / E / U`；通道三分 `deterministic / inferred / unknown`。
- 未知项数量与覆盖率进入报告首屏。
- 术语使用可判定的失效类命名（如“控制/延时/复位引脚悬空”），不用“上电安全”。

## D-006 产品不绑定模型（2026-12-16）
- 开发期可使用不同模型分工（架构评审、红队、编码）；运行时产物不依赖任何厂商 API。
- 运行时结构：确定性脚本出事实 → 规则判定 → 宿主模型解释与验证建议。

## D-007 fixture 策略（2026-12-16）
- `AD5941-EIS` 经项目负责人确认作为公开 fixture，已入库 `tests/fixtures/AD5941-EIS/`（测试资源，不随 skill 分发）。
- 可补充 OSHWHub 上的开源硬件工程（需记录作者、链接与许可）。
- “DRC 全绿但有缺陷”的样本通过**对真实板做最小变异**构造，保留变异前基线 DRC 证据。

## D-008 时间线（2026-12-16）
- 团队 1 人；目标 **2027-01-31 前提交**（官方截止 2027-02-12 落在春节假期 02-05～02-13）。
- 每周一个可验证里程碑，见 `docs/roadmap.md`。

## D-009 首个可运行版本（2026-12-16）
- v0.2.0：`.eprj3` 离线解析 + 三条规则（R-001 / R-002 / R-003）+ report.json / report.md + 35 个测试。

## D-010 GPT-6.3-Astra 红队意见与规则模型修订（2026-12-16）
- 由模型 API（`~/.codex/config.toml` 的 `gpt-6.3-astra`）以架构评审/红队身份评审 v0.2，核心结论：
  - 规则数量不是瓶颈；可确定的拓扑事实不能包装成不可确定的工程结论。
  - 事实确定性、风险置信度、后果严重度是三个独立维度；不用 deterministic 暗示缺陷已坐实。
  - 交付目标：少量高可信规则、3 块异构实板、12 个变异样本、可复现评测。
- 据此 v0.3 修订：
  - R-001：仅对 `*VDD`/`*VCC`/`VIN`/`VBAT` 生效，`VREF*` 不作供电脚；严重度 P1 → P2；claim 改为可核对的“未见电容跨接至地”。
  - R-002：claim 改为“所在焊盘未连接任何网络，是否允许悬空需查手册”；只对网表中显式为空的 `PAD_NET` 触发，映射失败的引脚另计 `unresolved_pins`。
  - R-003：仅当网络成员全部是连接器引脚与 IC 引脚时触发（任何其他器件即不报）；按连接器聚合为一条 `INFO` 观察，不再逐引脚 × IC 展开；严重度 P2 → INFO。
  - verdict 语义：仅 `P0/P1/P2` 触发 `review_required`；仅含 `INFO` 时为 `no_finding_within_scope`。
- 结果：AD5941-EIS 由 8 条 P2 收敛为 3 条（1 P2 + 2 INFO）；PromptBadge-32x8 上 R-003 不再误报 USB 保护器件路径。

## D-011 设计意图参数与 R-004（2026-12-16）
- 新增 `review --params <json>`，顶层对象：`{"pullups": [{"net","rail","min_ohm?","max_ohm?"}]}`。
- `R-004`（FC-I04）：声明的上拉网络无通向 `rail` 的电阻支路 → P1 deterministic；多支路并联等效阻值超出声明范围 → P2 deterministic；`Value` 无法解析/网络不在网表/0Ω → 未知项。
- 未提供 `pullups` 时输出一条规则级未知项，不产生 finding。
- 参数文件与 facts 分离：设计意图不写进规则；后续手册事实另建 `datasheet_facts.json`（见 roadmap）。

## D-012 外部验证集与解析加固（2026-12-16）
- 负责人从 OSHWHub 下载 6 块开源工程（GPL-3.0 / MIT），另存 `.eprj3` 后放本机 `Documents\LCEDA-Pro\projects\`；按协议仅作本地验证集，不入公开仓库，台账见 `docs/validation-boards.md`。
- 解析边界（由外部板暴露并修复）：
  - `PAD_NET` 焊盘号为空的行（`["PAD_NET", 元件id, "", 引用]`）跳过并计入 `ignored_padnet_records`（XL6019 251 行）；
  - 未映射焊盘区分：网络非空 → `unresolved_pins`（风险）；网络为空 → `extra_pads`（机械/屏蔽/TAB 焊盘）；
  - 多 PCB 文件合并；空 PCB 不产生元件。
- 规则边界（由外部板暴露并调整）：
  - 供电引脚识别扩展到 `VDD*`/`VCC*` 前缀与 `VDDA`、`VDD_1`、`VBUS`、`V+`；
  - R-002 关键词移除状态输出 `PG/PGOOD/POK/FAULT`（XL6019 的 `U7.PG` 属正常悬空）。
- 结果：六板 `unresolved_pins=0`；发现（默认无 `--params`）：#1 MP4560 P2×2（U1.EN/U2.EN）、#2 XL6019 0、#3 f103c8t6 INFO×3、#4 STM32RCT6 P2×1（`USB` 网络无跨接电容）、#5 ADS1220 INFO×1、#6 OPA365 0。
- 测试 51 个通过（新增空焊盘号过滤合成用例、状态输出不报用例）。

## D-013 DRC/ERC 通过 lceda-pro 无头会话自动取得（2026-12-16）
- 实测可用：`lceda-pro open --path <绝对路径> --headless true` → 轮询 `dmt_Project.waitForReady()` → `openDocument(pcbUuid)` + `pcb_Drc.check(true,false,false)` + `getDrcResult()`；原理图逐页 `sch_Drc.check(true,false,true)`（返回条目按 `type` 区分 `error/fatalError/warn`）。
- `review --drc`：在工程**临时副本**上执行，原目录不被打开/修改；会话结束 `session close --destroy`；结果写入 `meta.external.drc`、`summary.drc`，`report.md` 增加「DRC 状态」段；提供 DRC 后不再输出“DRC 未提供”未知项；`all_green=false` 时 verdict 至少为 `review_required`。
- 口径：`all_green = PCB 全部 passed 且违规 0 且原理图 error/fatalError 0`；sch `warn` 单独计数并列出规则名，不阻断。
- 6 块外部板实测：f103c8t6 / ADS1220 / OPA365 前端 `all_green=true`；MP4560 / XL6019 / stm32f103rct6 各有 1 条 PCB `Netlist Error`（原理图与 PCB 网表不同步）。公开 fixture AD5941-EIS：PCB 120 条违规、sch 0 error / 5 warn，`all_green=false`，不作 DRC 全绿基线。

## D-014 目录分层：skill 载荷与仓库工程资产分开（2026-12-16）
- 成熟 Agent Skill 的解剖是 `SKILL.md + scripts/ + references/ (+ assets/)`；`fixtures/`、`tests/`、`docs/` 属于仓库级质量保障，不属于 skill 运行时载荷。
- 调整：`fixtures/` 整体移入 `tests/fixtures/`（`git mv`），根目录只保留 skill 入口与运行所需的 `scripts/`、`references/`、`examples/`；测试样本不随 skill 分发。
- 测试代码路径同步为 `tests/fixtures/AD5941-EIS`。

## D-015 元件 Value 取值优先级与变异流程（2026-12-16）
- 发现：PCB 文件的 `DEVICE.META.attributes.Value` 是库默认值（f103c8t6 电阻显示 1k），真实实例值在 `COMPONENT.attrs.attrs.Value`（如 R2=10k）以及原理图页 `ATTR Value`。
- 取值优先级改为：PCB `COMPONENT.attrs.attrs.Value` → `DEVICE.META.attributes.Value`，再由原理图页实例 `Value` 覆盖；`stats.schematic_value_overrides` 记录被原理图覆盖的元件数。
- 变异流程：`tools/mutate_sch_value.py` 改原理图与 PCB 实例 Value → `tools/apply_import_changes.py` 用无头会话执行 `pcb_Document.importChanges(undefined,true)` + `save()`（否则 PCB DRC 报 1 条 `Netlist Error`）→ `review --params … --drc`。
- 首个变异 M-001：f103c8t6 的 R2 10k→100k，DRC 仍全绿（PCB 0 违规、原理图 0 error 0 warn），R-004 由 0 命中 → 1 条 P2，verdict 由 `no_finding_within_scope` → `review_required`；对照 N-001（R2 原值 + 同参数）0 命中。详见 `docs/mutations.md`。

## D-016 变异基准 6 缺陷 + 6 反例完成（2026-12-16）
- 工具：`tools/mutate_project.py` 统一变异器（源数据 API 改值/删件/断引脚/短接删件 + `importChanges` 同步 + 可选 PCB 走线网络重命名/补线/重铺铜 + 哈希记录）。
- 6 个缺陷变异均 DRC 全绿（PCB 0 违规、ERC 0 error）：D-001 R-004 阻值越界 P2、D-002 R-004 缺支路 P1、D-003 R-001 +5V 无去耦 P2、D-004 R-002 BOOT0 悬空 P2（ERC 1 warn `CHECKFLOATPIN`）、D-005 R-003 新增 J1 直连 INFO（ERC 2 warn）、D-006 R-001 AVDD 无去耦 P2（基线 224 warn→222）。
- 6 个合理反例 0 误报：N-001 上拉 10k、N-002 边界 1k、N-003 BOOT0 下拉 4.7k、N-004 USB 串阻 22R、N-005 +3.3V 仅留 10uF、N-006 OPA365 R1 2.2kΩ。
- 3 块原板对照（f103c8t6 / ADS1220 / OPA365）均 `no_finding_within_scope`；记录见 `docs/mutations.md`。
- 边界披露：R-003 为 INFO 不改变 verdict；R-002 被 ERC 以 warn 提前提示；D-005 为 DRC 全绿做了 PCB 走线重命名与补线（属变异工艺）。盲测留待后续。

## D-017 ADS1220 冻结规则盲测（2026-12-16）
- 冻结：`git 6a6ade5` / v0.5.0，`rules.py` sha256 `da3b0f40b9edfd10…`，54 测试通过，盲测期间不改规则。
- 原板（无参数，带 DRC）：`no_finding_within_scope`，1 条 R-003 INFO（CN1.5→U1.DOUT/DRDY#，网表复核为真），0 误报，3 条未知项（弃判）；带 `DRDY→DVDD 1k–10kΩ` 参数后 R-004 0 命中、未知项 3→2。
- 预登记隐藏样本 4 个（预期先写入 `out/blind/expectations.json`）：B-001 删 C12/C21 → R-001 P2 DVDD 检出；B-002 删 R13 → 带参数 R-004 P1 DRDY 检出、无参数弃判；B-003 仅删 C20、B-004 R15 10K→4.7k 均 0 误报；四例 DRC PCB 0 违规 / ERC 0 error（222–224 条既有 warn）。
- 披露：ADS1220 在 W2/D-006 已出现，属准盲测；不宣称统计泛化。详见 `docs/blind-test.md`。

## D-018 按 GPT 仓库评审修复可信度与契约（2026-12-16）
- DRC 完整性：`cli_drc.summarize_drc` 重新计算并校验预期 PCB/原理图页数、逐文档成功状态、结果类型与计数；任何缺失/异常使 `complete=false`、`all_green=false`、`issues` 列出原因，并在报告新增未知项；`summary.drc` 增加 `complete/issues`。
- 报告矛盾：有 DRC 时不再写“未执行 DRC/ERC”；无 finding 但有未知项时不再写“无待验证项”；规则级未知项自动补 `about=规则号`；覆盖率改为 `rules_executed/rules_with_findings/rules_with_unknowns`。
- R-004 与参数：CLI 对 `pullups` schema 严格校验（数组/对象/非空字符串/正有限数值/`min<=max`）非法即退出码 2；轨道名不在网表记为未知项而非 P1；0Ω 无论是否给范围均为未知项；电阻证据加入 `Value` 与 `value_source`，finding 证据加入参数文件路径、声明摘要与 sha256 前缀。
- 规则措辞：R-001 `impact` 降为“可能缺少所需去耦”；R-002 改为“控制类名称候选引脚”，覆盖单引脚网络并声明方向未判定，`padNet` 缺失跳过；R-003 改为按位号前缀的成员陈述。
- 解析边界：拒绝多个非空 PCB 板（空 PCB 忽略）；记录 `invalid_padnet_records`/`missing_padnet_fields`/`orphan_padnet_records`；`Value` 记录 `value_source`，多页原理图值冲突写入 `project.json.value_conflicts` 且不覆盖。
- CLI 只读：`--out` 位于工程目录内报错；`meta.command` 记录 `--out` 并对含空格路径加引号。
- 文档：SKILL/README/references 同步到 v0.6.0；`scope.md` 改为四类实际覆盖与明确非目标；`output-contract.md` 删除不可达的 `cannot_review`；修正 ADS1220 警告类型描述。
- 测试 54 → 77，全部通过。

## D-019 公开复现案例、Agent 实录、发布包与 2000 字简述（2026-12-17）
- 公开案例：`examples/public-case/` 基于自有公开 fixture + `intent.json`（CS#/RESET# 上拉到 IOVDD 1k–10kΩ，MISO 上拉缺支路）+ `expected.json` + `reproduce.py` + 报告样例；运行得到 `review_required`（P1 R-004 MISO、P2 R-002 CT、INFO R-003×2）。
- Agent 实录：`examples/agent-walkthrough.md` 展示提问→决策→命令→汇报、缺参数先询问、越界判断拒绝、脚本失败不引用旧报告。
- 发布包：`tools/build_release.py` 白名单打包（`SKILL.md/README/LICENSE/scripts/references/examples`，排除 `tools/tests/docs/out/.git`），ZIP 时间戳固定可复现，生成到 `dist/`（不入库）；新增 3 个发布包测试（总计 80）。
- 2000 字简述：`docs/submission-2000.md`（约 1500 字符）；视频留待 W5/W6。

## D-020 能力升级规划：从拓扑检查到约束验证（2026-12-17）
- 负责人指出仅 4 条拓扑规则不足以证明工程价值；要求补齐耐压、反灌、时序、保护效果、电源余量、布局几何六类能力。
- 已由 GPT-6.3-Astra 生成方案 `docs/capability-plan.md`：保留 R-001~R-004，新增 R-005~R-017；新增 datasheet_facts.json（逐条来源/条件/冲突）、扩展 --params（rails/states/signals/roles/timing/power_budget/protection/geometry）、离线 geometry facts（PAD 坐标变换/LINE/VIA/POUR 连通与距离）；所有数值用区间，缺事实走 U，不伪精确。
- 实施路线：P0 R-005/006/009/014/015（耐压/时序/余量/几何 + 数据层）；P1 R-007/008/010/011/012/016（反灌/时序细项/保护/散热过孔）；P2 R-013/017（保险丝/净空）。

## D-021 v0.7.0 P0 工程约束实现（2026-12-17）
- 新增 `scripts/bdrc/datasheet.py`（datasheet_facts.json 加载/匹配/冲突）与 `scripts/bdrc/geometry.py`（离线 COMPONENT+FOOTPRINT PAD 坐标变换、LINE/VIA/POUR 抽取，单位 mm）。
- 新增规则：R-005/006 耐压与相对供电偏移、R-009 时序间隔、R-014 电源预算、R-015 去耦焊盘中心距；规则在无对应 params/datasheet 时不适用，缺事实输出未知项。
- CLI 新增 `--datasheet`；params 扩展 rails/states/signals/roles/timing/sequence_requirements/power_budget/geometry。
- 测试 80→99；公开案例预期与发布包同步 v0.7.0；P1（反灌/保护/RC/时序细项/散热过孔）及 P2（保险丝/净空）待做。

## D-022 v0.8.0 P1 工程约束实现（2026-12-17）
- 新增规则：R-007 断电钳位注入（`Iinj=max(0,(Vdriver−Voff−Vf)/Rtotal)` 区间；下限超限 P0 deterministic、上限可能超限 P1 inferred；不凭引脚名推断钳位模型，断电电压必须显式声明不默认 0V）；R-008 反灌路径（按 `roles` 声明二极管/体二极管方向建图，NMOS source→drain、PMOS drain→source；P1 inferred，不建模栅极/内部开关）；R-010 PG→EN 互锁（固定电平/上拉固定/直连电平相反/断连/未建模 IC）；R-011 RC 复位释放（`t=-RC·ln(1−Vth/Vstep)` 含声明容差，标注理想阶跃估算，inferred）；R-012 TVS 匹配（VRWM 对正常电压、指定脉冲/峰值下 Vc 对 `allow_transient_v` 或 victim abs max；走线顺序记未知项）；R-016 散热焊盘过孔（轴向包围盒计数；层跨度记录缺失记未知项）。
- 扩展 `datasheet.lookup_all` 与 `geometry` 过孔 `via_type`；新增 `parse_capacitance`、引脚引用解析与分量证据辅助。
- 示例：`examples/constraints.example.json`、`examples/datasheet_facts.example.json`（均为演示数值）。
- 测试 99 → 153（`tests/test_p1_rules.py` 54 个）；公开案例预期与发布包同步 v0.8.0；P2（R-013/R-017）待做。

## D-023 v0.9.0 P2 工程约束实现（2026-12-17）
- 新增 R-013 保险丝：params `fuses`；检查输入/输出同网或未跨接（P1）、并联旁路器件（P1）、额定电压低于声明电路电压（P0）、预期短路电流超分断能力（下限超 P0 / 区间跨上限 P1 inferred）、时间-电流曲线点（电流 ≤ 声明短路电流下限取最慢）vs `max_clear_ms`（P1 inferred）；缺电路电压/短路电流/手册事实/覆盖曲线点 → 未知项；物理入口顺序记未知项。
- 新增 R-017 禁布区净空：params `geometry.keepouts`（`component` 焊盘包围盒或 `bbox_mm`、`margin_mm`、`layers`、`forbid`、`exempt_components`、`exempt_nets`）；检查走线中心线+线宽、过孔外径、覆铜 POUR 边界多边形、其他器件焊盘包围盒相交；缺几何/覆铜边界无法解析/非法参数 → 未知项。
- `geometry.parse_pour_path` 支持 `["R",x,y,w,h...]` 矩形与 `[x,y,"L",...]` 多边形，遇不支持命令返回 None 以触发未知项；`facts` 的 geometry.json 增加 `pours[].polygons`。
- 示例 `constraints.example.json` 增加 `fuses` 与 `geometry.keepouts`，`datasheet_facts.example.json` 增加 `fuse.*`；测试 153 → 186（`tests/test_p2_rules.py` 33 个）；公开案例与文档同步 v0.9.0；发布包 `dist/beyond-drc-0.9.0.zip`。

## D-024 v0.10.0 铜连通图与 POURED 覆铜布尔增强（2026-12-17）
- 几何层：`geometry.py` 解析 POURED 填充（按 `["POURED", pourId]` 关联 POUR；坐标单位经实测为 0.01 inch=0.254mm；`L`/`ARC` 命令按 ≤15° 弦采样；`fill:false` 描边片段保留宽度）；焊盘增加 `layers`/`through`/`pin`；修正底面器件坐标变换：经 lceda-pro 4.1.128 对 ADS1220 L4/L5/L6 与 AD5941 C1 实测，焊盘位置为 `component + R(angle)·local`，底面不再额外镜像（修复前 ADS1220 AGND/DGND/PGND 电感焊盘被误判孤立）。
- 新增 `bdrc.copper`：同网同层焊盘/走线（胶囊）/过孔（圆）/POURED 填充（外环+孔洞奇偶）/描边（带宽度折线）接触建边，通孔焊盘与 NORMAL 过孔跨层，Union-Find 求连通组；代表点最短路用于入口顺序近似；不可解析覆铜、非 NORMAL 过孔、缺焊盘几何使对应网络记未知项而不是误报开路/连通。
- 新增 R-018（FC-I08）同网络焊盘铜层未连通（P1，仅需工程几何）：AD5941 fixture 检出 DVDD 分成 5 个连通组（FB1.1 等）；ADS1220 上 3 个含无封装 LED 的网络转未知项，其余全部连通（无 false positive）。
- R-017 改为优先使用 POURED 填充 + 孔洞奇偶判定（孔洞内 keepout 不误报），描边连接条按线宽检查；无 POURED 的旧几何退回边界多边形。
- R-012/R-013 在有铜几何时检查入口/保护器件/被保护端铜层连通，并用最短路近似判断 TVS 是否位于入口侧/保险丝路径连通；含覆铜或距离接近时仍记未知项。
- 新增 `tests/test_copper.py`（32 个测试），测试 186 → 218；公开案例预期/报告样例、README/SKILL/references/docs 同步 v0.10.0。

## D-025 v0.11.0 可信判定版（GPT-6.3-Astra 评审修复，2026-12-17）
- 用 GPT-6.3-Astra 对 v0.10.0 全量源码与文档做红队评审（`.workbuddy/gpt_skill_eval_v010.md`）：核心结论是判定强度超过事实证明能力，建议暂停扩规则、先做 Trust & Soundness。
- 新增 `scripts/bdrc/schema.py`（14 个参数段全量严格校验，CLI 非法输入统一退出码 2）与 `scripts/bdrc/interval.py`（拒绝逆序/非有限区间，上下限比较语义）。
- 按统一区间语义与具体缺陷修复 R-005~R-018：R-006 供电域绑定与跨界降级；R-007 网络绑定/限值幅值/文案一致；R-008 全目标 BFS；R-009 事件键兼容；R-011 阈值定义域与电容裸数字拒绝；R-012 同条件 Vc 匹配与 VRWM 跨界降级；R-013 旁路分类与额定电压区间语义；R-014 完整性/负值/源负载校验；R-015 唯一目标与接地确认；R-016 网络绑定与整数阈值；R-017 局部弃判；R-018 缺几何未知项并降级为 P1 inferred。
- `datasheet.py` 升级为 v2：id 唯一、sha256 格式、schema_version、pin 精确匹配、value/unit/condition/kind 冲突；`kind="typical"` 不得支撑 P0（自动转 P2 inferred 并标注）。
- `geometry.py`/`copper.py`：修复 `segment_rect_distance` 矩形边-线段内部距离漏算；POURED 多外环按包含深度拆分独立铜岛、描边按折线拆分；焊盘旋转后轴向尺寸、NPTH 不跨层、重复焊盘/缺尺寸记账；ARC 采用弦高 ≤0.01mm 自适应采样。
- `report.py`：规则 `configured/status`、覆盖率拆项、`missing_inputs`、params/datasheet 摘要、未知项去重含 `about`、按实际输入生成尾注；更新公开案例预期与报告样例。
- 新增 `tools/benchmark_v2.py`（30 个合成样本，10 类 × 违规/反例/缺事实）与 `docs/benchmark-v2.md`；测试 218 → 245 全部通过；版本 0.11.0。

## D-026 v0.12.0 证据闭环与独立标定版（GPT-6.3-Astra 第二轮评审，2026-12-17）
- 用 GPT 评审 v0.11.0（`.workbuddy/gpt_v012_plan.md`）：结论是数值计算错误已减少，但事实适用性/保证缺口/铜图置信等级/报告状态仍未闭合；建议 v0.12 定位 Evidence & Calibration，不新增规则。
- 事实与规则：schema 拒绝未知角色、热过孔阈值整数、keepout 仅层 1/2、支持 timing 对象、拒绝 null 段；删除重复 `_ds_number`；R-005 显式事实优先；R-006 `supply_by_pad` 与声明轨校验；R-007 正向限值与空网络；R-008 虚构轨；R-009 别名冲突；R-010 DNP；R-011 vstep 一致性/2F；R-012 脉冲归一、保证值优先、回流接地、最大保证 Vc 超限定为 P1 选型保证缺口；R-013 直流通路分类与 CN；R-014 source_pin 与预算上界措辞。
- 几何/铜图：NPTH 检测、多层 layers_seen 弃判、R-015/016 重复焊盘、R-017 精确圆角距离/通孔焊盘层/逐条覆铜局部弃判；R-012/013 铜断连统一 P1 inferred。
- 报告/DRC：`schema_version=1.0`、稳定 fingerprint、只读 suggestion；未配置规则不执行也不产未知；固定未知纳入状态；DRC 先行、Netlist Error 时确定性 finding 统一降 P2 inferred 并加 project 未知项。
- 工具/基准：`scripts/template_facts.py`；`tools/benchmark_project.py` + `benchmark/project_manifest_v1.json`（公开 fixture 13 个 CLI 案例，5 违规/4 反例/4 缺事实，原工程哈希不变）；`docs/calibration-plan.md` 定义 CAL-A/CAL-B，但本轮未执行无头标定副本，R-018/铜顺序保持 inferred。
- 测试 245 → 270 全部通过；benchmark_v2 30/30；project benchmark 13/13；版本 0.12.0。

## D-027 v0.12.1 CAL-A/CAL-B 独立标定与 DRC 取证完整性修正（2026-12-17）
- 新增 `tools/calibration.py`：在公开 fixture 副本上通过 lceda-pro 4.1.128 无头会话执行 CAL-A（编辑器线段/过孔坐标回读、104 过孔计数、手算去耦距离 1.651mm、圆角近失 0.1414mm>0.127mm 不误报、覆盖走线冲突）与 CAL-B（删 HOST_MISO 长线段→R-018 命中 2 连通组、DRC 120→122；恢复线段→R-018 清除、DRC 回 120），28/28 通过；原始 fixture 哈希不变。
- R-018 按标定分级：无过孔/无覆铜/仅轴对齐矩形焊盘+走线的简单路径给 P1 deterministic（claim 标注 CAL-B）；含过孔/覆铜/非轴对齐焊盘仍 P1 inferred；`copper.net_summary` 增加 has_pour/has_via/exact_simple。
- 修复 `cli_drc.summarize_drc`：PCB `passed=false` 且存在有效 result 时视为取证完整（`complete=true, all_green=false`），不再把真实违规误记为取证不完整。
- 新增 `docs/calibration-result.md`；测试 270→272；benchmark_v2 30/30（CU-01 更新为 deterministic）；project benchmark 13/13；版本 0.12.1。

## D-028 v0.13.0 真实官方手册基准与扩展标定（2026-12-17）
- 下载/读取 7 份官方手册（TI ADS1220/TPS7A20/TPS3808/TPS22918、ADI AD5940/AD5941、Bourns SMAJ5.0CA/MF-USMF005-2），抽取真实最大/限制额定与原文、页码、URL、sha256，生成 `benchmark/datasheet_facts_{public,ads1220,stm32rct6}.json`（PDF 不入库，可凭 URL+sha256 复核）。
- `benchmark/real_datasheet_manifest.json` 用完整 CLI 覆盖耐压 R-005、相对供电 R-006、反灌注入 R-007、余量 R-014、TVS R-012、保险丝 R-013 的违规/反例/弃判共 18 例，实际运行 18/18 通过；本地工程缺失时自动 skipped；stm32 保护链本地派生副本由 `tools/prepare_bench_project.py` 补 3 条走线并保留原始工程不变。
- 标定扩展：`tools/calibration.py` 新增 CAL-C（删 RESET# 桥接过孔：R-018 命中 2 连通组、DRC 120→122、保持 inferred）与 CAL-D（覆铜重建往返：GND 33 焊盘/1 连通组/54 fill 保持）；四套 28/28 通过。新增 `--drc-all-violations` 导出完整违规列表。
- R-012/R-013 入口顺序遇覆铜或额外 T 分支焊盘按未知项弃判；R-018 仅对无过孔/无覆铜轴对齐简单路径给 deterministic。
- 测试 272→277；benchmark_v2 30/30；project benchmark 13/13；real-datasheet benchmark 18/18（原口径，后续由 D-029 修订为 5/5/8）；calibration 24/24（当时口径，D-029 增至 28/28）；版本 0.13.0。

## D-029 v0.14.0 Soundness & Reproducibility（GPT-6.3-Astra 第三轮评审，2026-12-18）
- 评审 `.workbuddy/gpt_v014_plan.md`：核心风险为事实保证性质越界（ADS1220 0.3V 导通边界当 Vf→R-007 P0；TPS7A20 300mA Recommended 当保证→R-014 P0；MF-USMF005-2 PPTC Imax 当 fuse.breaking_capacity→R-013 P0）、只读守卫缺口、标定自证与基准假满分。
- 事实强度：`datasheet.py` schema 3 强制显式 kind（guaranteed/recommended/typical/assumed/unspecified；缺失=unspecified）；值域/单位/区间/NaN/1vs1.0 校验；`_apply_fact_quality` 仅允许 guaranteed+可核验 condition 支撑 P0；R-007 非保证钳位只 P1 inferred；R-014 最小/最大合计与推荐值降级、直流通路域检查；R-013 PPTC 弃判与区间额定/分断语义；R-006 supply_by_pad 连接校验；R-010 桥接极性；R-011 容差未知项与值冲突；R-012 回流端门控；R-008 方向可达措辞。
- 只读/输入：新增 `io_guard.py`，CLI/模板/派生/标定/基准统一只读输出守卫；模板含 injection_checks 占位且 `_status` 被 schema 拒绝；schema 嵌套字段/timing 成对校验；多页缺页/Value 冲突 project 未知项；`_find_pin` 唯一匹配；MPN 优先；DRC expected 取自工程索引与完整列表长度校验；Netlist 门控排除 R-009、INFO 保留 INFO。
- 几何/铜图：缺坐标/宽高不再补 0；记录 unparsed_primitives/incomplete_pads；POUR 层纳入 layers_seen；R-016 旋转标称轮廓；R-017 旋转矩形 SAT、非矩形包围盒重叠 P2 inferred；R-018 exact_simple 要求无未知项且几何完整。
- 报告：schema 1.1；`next_questions`、`missing_inputs` 全字段、finding `target_key/reason_code`、unknown `target/field/reason_code`；稳定指纹仅结构身份；仅动态未知时 abstained，固定/残留未知为 evaluated_with_unknowns。
- 评测：真实手册基准 18 例按新语义修订（5 违规/5 反例/8 弃判）；新增公开最小事实重放 16 例（`benchmark/replay_manifest_v1.json` + `tools/benchmark_replay.py`）；benchmark_v2 严格反例/额外 finding 判定；benchmark_project 修复本地 missing 的 Path("") bug 与 skipped 汇总；calibration 用完整违规列表多重集差分与 CAL-D 固定真值（28 项）。
- 测试 277→300；版本 0.14.0。

## D-030 v0.15.0 回归初衷：先读懂板子并确认功能，再查缺陷（2026-12-23）
- 用户指出偏离初衷：原始目标是「观察 PCB → 描述功能 → 问用户是否一致 → 不一致说哪里错怎么改 → 一致再深查会导致无法工作/异常的布局布线缺陷（含阻抗匹配）」。审计确认：①无功能描述能力，方向反了（意图要用户预填 13 段 `intent.json`，无 `--params` 时 18 条规则仅 4 条可跑）；②`next_questions` 只是补字段不是确认理解；③几何只有 4 条规则、阻抗匹配为零；④v0.11–v0.14 连续四版规则数停在 18，增量约 9000 行全在元层面。
- 决定（用户拍板“从 A 开始重排，进 0.15”）：v0.15 只做 A——补回「功能描述 + 确认门」，不新增规则、不碰可信度设施：
  - 新增 `scripts/bdrc/describe.py`：从工程 facts 推断功能假设（核心/功率器件、电源轨与来源、滤波链、去耦清单、连接器接口与经串阻的信号路径、时钟与负载电容、使能/复位控制网络、上拉下拉串阻、保护器件候选、差分对候选、未知项），每块带 `B-xx` 与 `E-xxx`，通道 deterministic=直读 / inferred=按命名或拓扑推断；只有 inferred 块生成 `C-xx` 问题。
  - 新增 `describe` 与 `confirm` 子命令；`answers.json` 必须全部作答且 `corrected` 带更正；`confirmation.digest` 覆盖 headline+blocks+questions+answers，`project.digest` 为工程文件哈希摘要；`revised` 列出 `M-xx` 不一致项与核对/修改建议。
  - `review --board-function <confirmed>`：未确认、确认后被改动、工程已变化一律 `ok:false` 退出码 2；报告新增 `board_function` 段与「功能假设（用户已确认）」章节（置于覆盖表之前）；`status=revised` 使 verdict 为 `review_required`；不带该参数行为同 v0.14（向后兼容，基准与旧测试不受影响）。
  - 文档：`SKILL.md` 重写为 describe→confirm→review 闭环流程与决策流程；`references/scope.md` 增加功能假设覆盖表；`references/output-contract.md` 增加功能假设文件契约、编号 `B-/C-/M-`、verdict 第三触发条件。
- 验证：`tests/test_v015_describe.py` 21 项新测试；测试 300→321 全通过；benchmark_v2 30/30、公开重放 16/16、工程基准 13/13 未回归；版本 0.15.0。
- 后续（未定）：B 类布线缺陷（载流/差分等长/参考平面回流/时钟走线/ESD 路径/爬电）与 C 类（从已确认功能假设自动生成 intent 草案，把表单降为确认/改数）。**A 是 B 的前提**：不知道哪些是高速/差分/大电流，无法查阻抗匹配。

## D-031 v0.16.0 意图自动生成（已确认功能假设 → --params intent）（2026-12-23）
- 承 D-030 的 C 项（用户拍板“先做 C 自动生成 intent.json”）：新增 `scripts/bdrc/intent.py` 与 CLI `intent`，把 `review` 仍要手写的 14 段 `intent.json` 变为“派生 + 少量问题”。
- 派生（无需回答）：`pullups`（来自已确认上拉拓扑，net/rail/`_from`）；RC 候选的 target/resistor/capacitor（来自工程）；`_candidates` 只列不声明：roles_supply、decoupling_targets、thermal_pad、interlocks（pg/en 候选 + 需确认电平说明）、power_budget、protection、signal_nets、rc_reset。
- 问题（`I-xx`，确定性编号）：外部轨电压、数字/控制信号高电平（一次）、RC 复位参数、多电源域 IC 的参考供电域；答案每条为 `{"value":...}` 或 `{"skip":true}`，必须全部作答；合并结果过 `validate_params`；skip 不写入段，对应规则保持 `not_configured`，不替用户猜数。
- 可信闭环：`intent.draft.json` 带 `_status=unconfirmed_template` 被 schema 拒绝；`intent.json` 带 `_generated{project_digest, board_function_confirmation_digest, answers_digest, answered, skipped, sections}`；`review` 同时收到 `--params` 与 `--board-function` 时交叉校验两个摘要，不一致即 `ok:false`。
- 公开 fixture 实测：7 题（AVDD/DVDD/IOVDD、信号、RC、U1、U3）；全答后 `rules_configured` 4→8（R-004/R-005/R-006/R-011 参与），全 skip 仅 `pullups`（5 条配置）；未给手册事实时 R-005/R-006 列出缺的 `pin.abs_max_voltage`/`pin.max_offset_from_supply` 为未知项而不是判通过；RESET# 因带连接器 J2 仍由 R-011 弃判。
- 测试 321→342（`tests/test_v016_intent.py` 21 项）；三项基准未回归；版本 0.16.0。
- 下一步：B 类布线/阻抗缺陷（载流、差分等长、参考平面回流、时钟走线、ESD、爬电）；intent 尚未覆盖去耦目标/互锁/电源预算等候选（保留 `_candidates`）。

## D-032 v0.17.0 开 B：高速与差分走线（R-019 ~ R-021）（2026-12-23）
- 用户要求“开 B，先查高速和差分走线”。新增 `params.routing`（`reference_nets`/`max_plane_gap_mm`/`high_speed.nets`/`diff_pairs[]`，schema 严格校验）与 `scripts/bdrc/routing.py` 三条规则：
  - R-019（FC-G04）差分对：两网有走线、层一致且单层（否则层不一致/跨层）、`|len_p−len_n| ≤ max_skew_mm`、每网过孔 ≤ `max_vias`、走线层 ∈ `layers`、线宽区间、`coupled{max_gap_mm,min_ratio}` 成对耦合比例（同层边缘间距，0.1mm 采样，始终 inferred）。
  - R-020（FC-G05）高速单端网：长度 ≤ `max_length_mm`、过孔 ≤ `max_vias`、层 ∈ `layers`、线宽区间。
  - R-021（FC-G06）参考平面：沿走线中心线 0.05mm 采样，相邻层参考网络铜（覆铜填充/描边/走线/过孔/焊盘）连续无覆盖长度 ≤ `max_plane_gap_mm`（始终 inferred）。
- 诚实边界：不计算欧姆级阻抗/介质延迟/眼图（`.eprj3` 无叠层/介质参数）；长度为铜中心线长度（不含过孔垂直段）；参考平面只建相邻层参考铜覆盖模型；仅双层 1/2；长度/过孔/层/线宽在 `geometry_complete` 且网络无未知问题时 deterministic，否则 inferred 并写明限因；每规则带固定 residual 未知项说明口径。
- 配套：公开 fixture 的 `examples/routing.example.json`（示例阈值）；`intent` 草案 `_candidates.routing`（高速候选=接口信号含串阻后侧+时钟网；差分对来自功能假设；阈值不自动填）；`report.py` action/reason_code/缺输入；`examples/public-case/expected.json` 升为 21 条规则（R-019~21 not_configured）；`references/{scope,failure-taxonomy}.md`、`SKILL.md`、`README.md` 同步。
- 实测（fixture + routing.example）：R-020 一条 P1 deterministic（SCLK 13.684mm > 12mm）；R-021 一条 P1 inferred（SCLK 下层层 2 GND 覆铜 0.70mm 缺口，对应层 2 走线开槽）；XTALI/XTALO 通过；声明 SCLK/MOSI 为差分对给出 deterministic 长度差 0.319mm>0.1mm 与 inferred 耦合比例 75%/78%<80%。
- 测试 342→379（`tests/test_v017_routing.py` 37 项）；全量通过；benchmark_v2 30/30、重放 16/16、工程基准 13/13、公开复现 OK；版本 0.17.0。
- 下一步候选：R-019~21 的边界补齐（高速网拓扑/分支桩线、等长组内匹配、更精细的耦合段判定、多层/内电层参考平面）；其余 B 类（线宽/过孔载流、爬电距离、ESD 路径、ESD/晶振走线区）；以及断言的“阻抗数值”需叠层参数文件输入。

## D-033 v0.18.0 高速网桩线/分支拓扑（R-022）与等长组匹配（R-023）（2026-12-23）
- 承 D-032 的下一步（用户拍板“先做高速网桩线/分支拓扑和等长组内匹配”）：新增 `scripts/bdrc/topology.py` 与两条规则，`rules.py` 注册 RULES/RULE_UNKNOWNS/rule_configured，`report.py` 补 action/reason_code/缺输入，`schema.py` 扩 `max_stub_mm`/`topology`/`length_groups` 校验。
- R-022（FC-G07）：对声明 `max_stub_mm` 或 `topology` 的高速网/差分对成员网建铜层拓扑树（走线中心线端点 0.02mm 容差切分、过孔、焊盘中心；通孔焊盘按标签去重终端计数）；`point_to_point` 要求恰 2 个焊盘终端且无分支；`max_stub_mm` 限制偏离直径主路径的分支长度与悬空桩线长度；环路/多连通/终端不足记未知；长度口径=中心线，几何不完备降 inferred。
- R-023（FC-G08）：`routing.length_groups[]`（nets≥2 不重复，max_delta_mm 正数）比较组内中心线总长，最长−最短超限 → P1 deterministic（不完备降 inferred）；成员无走线 → 未知并放弃该组。
- 测试 379→402（`tests/test_v018_topology.py` 23 项）；同步 test_rules/test_report/test_v011/test_v017 计数与 public-case expected（23 规则，R-022/R-023 not_configured）；fixture + routing.example（新增 SCLK point_to_point/max_stub_mm 与 SPI 等长组）实测：R-022 0 发现通过、R-023 1 条 deterministic（CS# 14.025 vs MISO 13.173，差 0.852mm > 0.2）；XTALI 声明 point_to_point 命中 3 个焊盘终端（C20.1/U1.XTALI/Y1.OSC1）。
- 验证：402 测试全过；benchmark_v2 30/30、重放 16/16、工程基准 13/13、公开复现 OK；发布包 dist/beyond-drc-0.18.0.zip（40 文件，sha256 105f9f9b…）；版本 0.18.0。
- 仍未做：蛇形等长几何质量、等长相对目标长度/tolerance、桩线到过孔残桩的精确建模、多层/内电层、载流/爬电/ESD、欧姆级阻抗（需叠层参数）。

## D-034 v0.19.0 等长绕线质量：自耦合与间距（R-024）（2026-12-23）
- 用户拍板“先做等长绕线质量，自耦合和间距一起算”。新增 `scripts/bdrc/meander.py` 与 `routing.*.meander`（`high_speed.nets[]` 与 `diff_pairs[]` 均可用；差分对成员各自检查）：
  - `min_self_gap_mm`（必填）：同网平行段最小边缘间距（同层、|sin θ| ≤ sin 5°、投影重叠 > 0.01mm、铜不接触/不共线）；
  - `coupling_range_mm` + `max_coupled_length_mm`（必须成对）：边缘间距 ≤ range 的同网平行段重叠长度合计上限；
  - `min_other_gap_mm`：与本层其它网络走线最小边缘间距（差分对成员排除配对网）。
- 通道：几何完备且该网无未知问题时 deterministic（其它网间距另需无未解析图元），否则 inferred 写明限因；无走线记未知；固定 residual 未知项说明只测走线线段（不含拐角/圆弧、过孔/焊盘、覆铜、三维耦合；自耦合长度为成对重叠合计）。
- 配套：schema 校验 meander；report.py action `review_meander_spacing`/reason `meander_quality`/缺输入；intent routing 说明补 meander；`examples/routing.example.json` 给 SCLK 加 `meander{0.3, 0.25}` → fixture 实测 1 条 P1 deterministic（SCLK 与 CS# 边缘间距 0.220mm < 0.25mm），SCLK 无同网平行段无自耦合告警；公开案例 expected 升 24 条规则。
- 测试 402→421（`tests/test_v019_meander.py` 19 项）；全量通过；benchmark_v2 30/30、重放 16/16、工程基准 13/13、公开复现 OK；版本 0.19.0；发布包 dist/beyond-drc-0.19.0.zip（41 文件，sha256 91276a17…）。
- 仍未做：拐角 45°/圆弧建模、过孔/焊盘邻近、覆铜间距、蛇形幅度/周期几何质量、相对目标长度与介质延时；B 类其余（载流/爬电/ESD/晶振区）。

## D-035 v0.20.0 拐角与绕线幅度几何质量（R-025）（2026-12-23）
- 用户拍板“先做拐角和幅度几何质量深化”。新增 `scripts/bdrc/corner.py` 与 `routing.*.corner`/`amplitude`（high_speed.nets[] 与 diff_pairs[] 均可用）：
  - `corner.max_turn_deg`（必填 0<θ<180）：同层走线交汇点（端点 0.001mm 量化、T 节点把被穿过线段切分）最陡转折角（0°直线/45°斜切/90°直角/>90°锐角回折；容差 0.05° 吸收坐标舍入）≤ 上限；
  - `amplitude{min_mm,max_mm,max_delta_mm}`：同网发夹支腿对（平行 ≤5°、投影重叠、铜不接触、一端经 ≤2 段相连）中心线距范围与极差。
- 通道：几何完备且该网无未知问题时 deterministic，否则 inferred；无走线记未知；residual 未知项说明口径（只测走线线段、未识别圆弧半径/倒角尺寸、未建模过孔/焊盘/覆铜/三维场）。
- 配套：schema 校验 corner/amplitude；report.py action `fix_corner_or_amplitude`/reason `corner_amplitude_quality`/缺输入；intent 说明补字段；`examples/routing.example.json` SCLK 加 corner(45)+amplitude(0.2–2.0)、XTALO 加 corner(45) → fixture 实测 R-025 1 条 P1 deterministic（XTALO 90° 拐角 1 处，(18.988,-8.255)mm）；公开案例 expected 升 25 规则。
- 测试 421→446（`tests/test_v020_corner_amplitude.py` 25 项）；benchmark_v2 30/30、重放 16/16、工程基准 13/13、公开复现 OK；发布包 dist/beyond-drc-0.20.0.zip（42 文件，sha256 1613af71…）；版本 0.20.0。
- 仍未做：圆弧半径/倒角尺寸、拐角等效电长度缩短、过孔/焊盘/覆铜邻近、蛇形周期/密度、相对目标长度容差；B 类其余（载流/爬电/ESD/晶振区）。

## D-036 v0.21.0 评审修复：坐标标定、更正传播、角色/接口、分组、拆段不变性与来源（2026-12-23）
- 依据 `beyond-drc_AI-Agent赛道专业评审_2026-12-23.md` 的六个优先问题（不扩规则数，规则仍 25 条）：
  1. **§3.2 底面三脚非对称封装**：用 lceda-pro 4.1.128 无头会话在 D-001 临时副本回读 Q1（SOT-23：1:(39.37,-37.4)、2:(39.37,37.4)、3:(-39.37,0) mil，中心 (2250.7845,-3382.1415) mil）顶/底面 × 0/90/180/270° 共 8 组焊盘坐标；确认底面 `center + R(angle)·(local_x, −local_y)`（局部 Y 镜像后再旋转），修正 `geometry.py`。旧版把底面当顶面使 Q1.1/Q1.2 两焊盘互换，导致 `$1N12/$1N57` 走线端点看似连到“另一网络焊盘”而报两条 R-018 假开路；修正后 D-001/D-002/N-002 复跑不再报这两条。
  2. **§3.1 纠正传播**：`confirm` 写 `status=revised`、`unresolved_blocks/questions`、mismatch `status=unresolved`；`intent` 拒绝 `revised`；`review --board-function <revised>` 只允许无 `--params` 工程级检查并标题「已答复，尚未达成一致」，带 `--params` 直接 `ok:false`。新增 `correct` 子命令与 `correct=corrections.json`（保留用户原话 `quote`、结构化 `target/value/kind`、`source`、适用问题/块与影响）；`interface_power_direction` 在公开 fixture 上把 J2.DVDD 改为输出后：DVDD/AVDD `class=unknown`、滤波链移除、外部轨仅 IOVDD、意图轨电压问题 3→1 且 U1/U3 参考域问题消失，原工程不变；未确认 corrected 文件仍被 `intent` 拒绝，重 `confirm` 后才恢复；无法解析/对象不符的更正 `ok:false` 且不写出 corrected 文件。
  3. **§3.3 器件分类/接口**：`describe` 生成 `device_roles`（候选带 `support/oppose/selected`），`voltage_supervisor` 需 `SENSE/CT/MR` 等监控专用脚，`NRST+VDD` 只单列反对；MCU 线索作为纯电源角色的反对证据且能成为主器件（F103 `U1` 主控候选）；主器件排序不排除功率器件并把电源器件列入标题；接口信号角色结合串阻后远端引脚名（`DIN/DOUT`）；`interfaces` 增 `unconnected_pads`、电源脚 `direction=undetermined/direction_source=netlist_only`，语句改为焊盘数/已连数/未连焊盘待查、`GND 接 J2.2（共 1 个接地焊盘）`。
  4. **§3.4 意图分组**：`intent` 信号高电平按可观测拓扑分组（connector_side / device_side_after_series / onboard_control_clock / other_signals），每组显式列网络；答案支持 `exceptions/unknown`，越组/重叠/非分组问题使用即拒绝。
  5. **§3.5 R-025 拆段不变性**：`corner._merge_collinear` 合并同层同宽、顶点度=2、共线连续段并保留 `source_indexes/source_ids`；1/2/3/4/7 段 U 形结果一致；无可测支腿或仅 1 对支腿（无法判 max_delta）记动态未知项；文案明确“绕线幅度（U 形支腿中心距）”。
  6. **§3.6 证据作用域/来源/分栏**：报告内嵌功能假设证据改为 `BF-E-xxx`（顶层 `E-xxx` 不变，引用同步改写）；`intent._generated` 增 `section_sources/section_hashes/generated_params_sha256`，`review` 输出 `meta.input.params.provenance` + 「意图参数来源」章节（手工新增/改动标外部补充并给变更摘要）；`summary.triage` 与 finding `assessment` 分开证据强度/后果/下一步。
- 评审记录另建议 `docs/submission-2000.md`/`tests/README.md` 旧计数改为当前值、`SKILL.md` 精简并将规则表/字段细节下沉至 `references/rules.md`（用户指南与研发文档分离，附解压后跨目录调用示例）；同步文档。
- 测试：新增 `tests/test_v021_review.py` 24 项；全量 446→470 通过；benchmark_v2 30/30、公开重放 16/16、工程基准 13/13、公开复现 OK；版本 0.21.0。
- 仍未做：更正类型目前仅接口电源方向（其余仅保留暂停）；R-025 不识别圆弧半径/倒角；非矩形/多层/内电层/盲埋孔仍为原边界；评审中的 U2.CT 手册时间窗交互、盲测/对照实验未在本轮自动实现。

## D-037 v0.22.0 第二轮评审修复：更正重算/来源/乱序合并/分组一致与角色语义（2026-12-23）
- 依据 `beyond-drc_v0.21.0_复审与修改建议.md`（四优先项 + 工程语义 + 分栏），不扩规则（仍 25 条）：
  1. **更正可撤回、限定对象、从事实重算**：`describe_facts(facts, input_display, corrections=...)` 接收当前生效更正序列，电源轨/滤波链/接口标签与针脚文案/标题/块/问题/未知项一次生成，不再对旧文本全局替换；`apply_corrections` 校验当前工程摘要、同批 `(interface, net)` 冲突报错（同值去重），`correction_history` 记录每次更正与被 `superseded_by` 覆盖关系，`active_corrections/corrections_applied` 仅保留最新生效值；同一对象输出→改回输入的最终结构等于从头直接输入（除 K 编号/历史元数据）。F103 仅改 J2/+3.3V 时 J2 的 +5V 与 J1/J3/J4 保持逐字不变；接口多轨方向不一致时逐轨显示。
  2. **答卷版本绑定**：`hypothesis_revision = sha256(project + headline + 生效更正 + 问题清单)` 写入功能假设与 `answers_template`；已更正假设拒绝缺少/不匹配 `hypothesis_revision` 的旧答卷并列出需重答问题（CLI 退出码 2）；`correct` 重算前核对工程摘要。
  3. **来源一致性**：CLI 先 `analyze_params_provenance` 再写 `_meta`；生成与复核统一 `_business_payload`（排除 `_*` 与 `schema_version`）；`verified` 不再要求非空 `section_hashes`，全跳过无业务段时合法并给出 `sections_declared=[]`。
  4. **R-025 乱序合并**：修正逆向遍历恢复正序时方向取反（`entry_end` 直用），新增 698 种等价表示测试（1~4 段全排列×端点正反 442 + 7 段正逆序×端点正反 256）。
  5. **意图 Markdown 与 JSON 一致**：`intent.md` signals 按最终参数实际区间逐网分组列网名与未知网；回答记录显示 `exceptions/unknown`。
  6. **角色/引脚语义**：`_norm_pin` 保留 `+/-`；成对 `+IN/-IN` 作为模拟运放/比较器候选并反对功率通路；`REF*/ADR*/LM40*` 等识别电压基准；仅 `IN/OUT` 无使能/型号线索不选中功率开关并写明证据不足；功率脚映射按角色共用（`VI/VO`、`IN/OUT`）；无源分类复用前置轨道表（`+3.3V/3.3V/3V3` 小数/短写与匿名供电网）；差分对 `USB_*` 汇总为接口候选且极性待核；主器件排序给有角色证据的 IC 加权（XL6019 主器件回到开关稳压器）。
  7. **报告分栏**：`assessment` 增 `judged_object/known_result/system_impact/priority`；确定性结论（含 P2 越界）归 `spec_conflict`，`triage` 不再按 P0/P1 阈值误分。
- 测试：新增 `tests/test_v022_review.py` 15 项；全量 470→485 通过；benchmark_v2 30/30、公开重放 16/16、工程基准 13/13、公开复现 OK；版本 0.22.0。
- 仍未做：结构化更正仍限 `interface_power_direction`（其他否定仍保持暂停并提示工程级入口）；独立需求（`observed` vs `required`）分离、U2.CT 手册时间窗交互演示、三组对照实验与公开最小板仍待后续；R-025 不识别圆弧半径/倒角；不计算欧姆级阻抗。

## D-038 v0.23.0 observed / required 分离：独立要求不再被现状替代（2026-12-23）
- 依据复审 §6「上拉检查仍需要独立要求」与 §2.2：自动意图可从现状派生的上拉不能作为“本来应该有的上拉齐全”的证明；删件后独立要求必须仍然存在。
- **数据模型**：`params.pullups[]` 增可选 `origin ∈ {required, observed}`（缺省 required）、`quote`、`source`；`origin=observed` 禁止带 `min_ohm/max_ohm`（schema 报错）。`intent` 自动派生条目写 `origin:"observed"` 与 `_from`；`--requirements` 文件（`{schema_version:"1.0", pullups:[{net,rail,min_ohm?,max_ohm?,quote,source?}]}`）经 `normalize_requirements` 校验（必填原句 quote、正数/区间、未知字段拒绝），以 `origin:"required"` 与 observed 分条合并，不合并去重。
- **规则/报告**：`rule_pullup_network` 为每条生成 outcome（origin、scope=branch_and_range/branch_only、status=satisfied/violated/unverified、detail、quote/source）存入 `facts["_evaluations"]["pullups"]`；`build_report` 新增 `summary.requirements`（required_declared/required_assessed/required_satisfied/required_violated/required_unverified、observed_declarations、coverage、sections.pullups.items/observed_items、note）与 `## 设计要求核对（observed / required）` 章节。分母仅计 required；`required=0` 明确只核对现状/拓扑一致性，不能回答“该有的上拉齐不齐”。`triage` 分栏不变。
- **意图/来源**：`build_intent_plan(facts, bf, requirements=None)` 增 required_pullups/observed_pullups；`intent.draft.json`/`intent.md` 分列两类（required 显示原句与来源）；`_generated.requirement_origins` 与 `section_sources.pullups` 区分“独立要求/工程观察”，`analyze_params_provenance` 对合并结果仍 `verified=true`。
- **验证**：三变体（R2=100kΩ/删除/1kΩ）共用同一 requirements 文件 → R-004 P2 越界 / P1 缺失 / 无发现，报告 required=1 assessed=1，满足/违规 0/1、0/1、1/0，observed=1/0/1；自动意图三例均 required=0 assessed=0，不计入已核对分母。新增 `tests/test_v023_requirements.py` 9 项；全量 485→494 通过；benchmark_v2 30/30、重放 16/16、工程基准 13/13、公开复现 OK；版本 0.23.0。
- 仍未做：仅 `pullups` 接入 observed/required 分离（其他声明段如 rails/signals/routing 仍按用户回答声明，尚无独立注册规格文件与分母）；未把自然语言规格自动解析为条件；U2.CT 手册时间窗交互、对照实验与公开最小板未做。

## D-039 v0.24.0 深度评审修复：规格绑定、来源迁移、网表门控与 R-004 边界/拓扑（2026-12-24）
- 依据 `beyond-drc_v0.23.0_深度评审与修改建议.md` 的五项首批修复（不扩规则，仍 25 条）：
  1. **规格绑定**：`intent` 计划/草案/`answers.template`/正式 `intent.json` 保存 `requirements_digest` 与 `requirements_snapshot`（按 id 排序规范化）；草案 Markdown 与模板 `_note` 保留完整 `--requirements <文件>` 合并命令；`validate_intent_answers` 校验绑定：缺失且当前有要求拒绝、变更按快照列「移除/新增/修改」并拒绝重答、无规格草案→补充要求记 `requirements_change{kind:added}`；CLI `--requirements` 显式 `null`/非对象退出码 2。
  2. **来源规范化与迁移**：新增 `scripts/bdrc/origins.py`；`run_rules` 入口清空本轮状态并 `normalize_declared_origins`：v0.21/v0.22 未改动生成物（无 origin、带 `_from`、section hash 一致）迁移 `observed`；旧生成物被改/含混拒绝并提示重跑；手写参数缺省 required 标 `legacy_handwritten_default_required`，v0.23+ 生成物中手写补充标 `manual_extension_required`；稳定 ID 默认 `REQ:PULLUP:<net>-><rail>` / `OBS:PULLUP:<net>-><rail>`（可显式 `id`）。
  3. **跨工程与观察漂移**：`review` 只要 params 带 `_generated` 就校验 `project_digest`（不再依赖 `--board-function`）；新增 `--compare-observed` 仅允许纯 observed 旧意图做漂移对比；R-004 对 observed 缺支路只记 `drift`（上次看见、本次未见，不报 P1/不推导补件），同目标由 required 产生规格冲突。
  4. **统一证据门控与状态**：`report._finalize_requirement_outcomes` 在派生汇总前应用 Netlist Error 门控：R-004 全部 required 转 `unverified`、`evidence_valid=false`、保留 `raw_calculation`，计数满足+违规+缺证据=声明数；R-009 保持 netlist-independent；`run_rules` 每轮清空 `facts["_evaluations"]`，同一 facts 第二轮无参数不再残留上轮结果。
  5. **R-004 边界与支路模型**：单支路直接取 `Fraction(str(ohms))`，多支路精确并联比较（6.8kΩ/56kΩ/100kΩ 边界满足）；识别仅含私有中间节点的串联电阻链（2k+3k=5kΩ 满足）；多端电阻缺配对、中间节点有分支、DNP/0Ω/TBD 分别 `unverified` 且原因不同；并联观察 `_from` 合并全部电阻；同 ID 重复去重、冲突版本单条 `unverified`（`reason=conflict`）并带 `versions`；逐条结果关联 `requirement_id/observation_id`、`finding_ids/evidence_ids/unknown_ids`。
  6. **报告与公开案例**：Markdown 单边边界 `≤/≥`；`summary.requirements` 增 `scope`（仅 R-004 上拉类别）、`origin_notes`、`comparison`、`observed_drift`；`examples/public-case/requirements.json` + `reproduce.py` 增加 `intent --requirements` 端到端校验（MISO 仅演示要求）；修正 README 三变体满足/违规顺序与字段完整路径。
- 测试：新增 `tests/test_v024_review.py` 24 项；全量 494→518 通过；benchmark_v2 30/30、公开重放 16/16、工程基准 13/13、公开复现（含 requirements 流程）OK；版本 0.24.0。
- 仍未做：整板主功能结构化更正、单项确认模式、反馈分压支路与普通上拉的用途区分（评审 §三下一功能版）；仅 pullups 有要求分母；未解析自然语言规格；Agent 对照实验未建。

## D-040 v0.25.0 深度评审修复：比较模式输入投影、完整支路搜索、精确解析与规格绑定闭环（2026-12-24）

- 依据 `beyond-drc_v0.24.0_深度评审与修改建议.md` 的下一补丁优先项与证据归属/局部状态项（仍 25 条规则）：
  1. **比较输入投影**：`origins.compare_observed_projection(params)` 仅保留 `schema_version` 与被归一化为 `observed` 的 pullups（含 `_observation_id/_from`）；其他顶层业务段（rc_models/timing/sequence_requirements/rails/signals/roles 等）全部剔除并在 `facts._compare_observed.projection.ignored_sections/ignored_field_counts`、`summary.requirements.comparison`、Markdown 与 CLI payload 列出，不能进入规则。`--compare-observed` 无条件先校验纯 observed（同工程带 required 也拒绝），无 `--params` 退出码 2。普通复核旧 RC 意图时 R-011 为 not_configured；手写 timing 段普通复核产生 R-009 P1，比较模式忽略后 R-009 为 not_configured 且无发现。
  2. **观察漂移分类**：R-004 对 observed 支路除缺支路外，按 `_from` 记录的位号/阻值对比当前可信支路：位号集合变化→`path_changed`、同支路阻值变化→`value_changed`（`drift_kind` 字段）；报告 `observed_drift[]` 带 `drift_kind/observed_recorded/equivalent_ohm`，`sections.pullups.observed_drift_kinds{missing_branch,value_changed,path_changed}`，Markdown 分别显示「工程观察差异 · 阻值变化/路径变化」。仍只记现状、不进要求分母、不产生冲突。
  3. **R-004 完整搜索与预算**：改为迭代 DFS 枚举所有源→目标简单路径，私有检查仍要求中间网表成员恰为相邻两只电阻；单支路/多支路统一精确 `Fraction` 串联与并联；8/9 只串联满足（8k/9kΩ），9kΩ 链与 1kΩ 直连并联得 900Ω P2（2 条路径），32 条 32kΩ 支路并联=1kΩ 满足、33 条≈969.697Ω P2（33 条路径），组件顺序/逆序结果不变。预算 `PULLUP_MAX_PATHS=4096 / STEPS=200000 / EDGES=512`，任一超限即 `unverified`、保留已找到路径与原因，不证明缺失/满足；相关路径内不可信/multi-terminal/分支/DNP/0Ω/TBD 仍 unverified。
  4. **精确解析**：新增 `parse_resistance_exact`（十进制直接转 `Fraction`，`4k02`/`4.02k`/`4020` 均为 4020），`parse_resistance` 保留 float 兼容；`_parse_bound` 返回精确 `Fraction(str(value))`；R-004 内部全部用精确有理数。4020 三格式对边界 4020 满足，4.019k/4021 越界；1.00–10.00kΩ 步长 0.01kΩ 的 901 组合成值在声明上下限等于标称值时全部 satisfied（旧实现 15 个边界误报）。
  5. **规格绑定闭环**：`intent._requirements_change` 要求 `requirements_digest` 与 `requirements_snapshot` 成对出现、类型合法且快照摘要等于声明摘要；缺摘要（即使保留快照）/缺快照/两者冲突均拒绝，仅“草案无独立要求且旧版答卷无两字段”走兼容路径。`origins.verify_generated_requirements` 在 `review` 来源核验阶段核对 `_generated` 的摘要/快照自洽，并以规范化后的当前 required 子集对比快照：移除或修改已绑定要求退出码 2 并提示用 `intent --requirements` 重新生成；显式补充允许并列入 `added`。报告 `meta.input.params.requirements_binding` 与 `provenance` 相互独立，`summary.requirements.binding` 与 Markdown「规格绑定校验」给出原要求保留/补充摘要。
  6. **证据归属与局部状态**：`report._link_key` 使用 `("required", id)` / `("observed", id)` 元组，同名字符串（如 required 显式 `id="OBS:PULLUP:NRST->+3.3V"`）不再把要求发现的 `F-xxx`/证据/未知项挂到观察条目；`origins.normalize_number` 使 1000 与 1000.0 的快照/签名等价（同 ID 不再误判冲突版本，差异值仍冲突）；R-004 路径只检查相关路径上的 Value 冲突/状态，A–B 隔离网络的 R99 冲突不再降低目标上拉可信度（全局 project 未知项保留）；`run_rules` 将 R-004 outcomes/origins/comparison 附着于本轮 `rule_runs[].evaluations`，报告按传入的 `runs` 取状态，两轮执行后逆序渲染仍各自正确。
- 新增 `tests/test_v025_review.py` 20 项；全量 518→538 通过；benchmark_v2 30/30、公开重放 16/16、工程基准 13/13、公开复现 OK；版本 0.25.0。
- 仍未做：整板主功能结构化更正、单项确认模式、反馈分压支路与普通上拉用途区分（评审 §四下一功能版）；仅 pullups 有独立要求分母；自然语言规格自动解析、U2.CT 手册时间窗交互与 Agent 对照实验未建；R-025 不识别圆弧半径/倒角；不计算欧姆级阻抗。

## D-041 v0.26.0 功能版：整板主功能结构化更正、单项确认模式与反馈分压区分（2026-12-24）

- 依据 v0.23/v0.24 评审「随后的功能版」：支持按目标规则确认；允许用户更正整板用途；区分反馈支路与普通上拉。仍 25 条规则。
  1. **反馈分压候选**：`describe` 收集 IC 的 `FB/VFB/ADJ` 引脚网络为 `fb_nets`；电阻一端接反馈网络、另一端为地/轨/输出网络时记入 `passives.feedback_dividers[]`（`feedback_net/other_net/side=ground|rail/purpose=feedback_divider/feedback_pins`），不进入 `pullups/pulldowns`；无源块输出「反馈分压候选（FB/ADJ 反馈脚，不计作普通上拉/下拉；设定电压未计算，缺基准/手册事实）」及证据。开关稳压器追踪 `SW/LX/PIN` 经电感（`role=inductor`）到输出轨，写 `sw_net/vout_net/output_trace` 并参与轨道来源；`intent` 由 `passives.pullups` 派生 observed 时自然不含反馈分压。
  2. **单项确认范围**：`describe_facts(..., focus_rules, target_nets)` 由 `RULE_FOCUS_AREAS` 选相关块区（R-004={power,passive,control}），`target_nets` 解析网络名/`位号.引脚`/唯一引脚名（F103 `NRST`/`U1.NRST`→`$1N16`）并生成 `confirmation_scope{rule_focus,rules,rule_areas,target_nets,target_facts,in_scope_blocks,out_of_scope_blocks,required_questions,skipped_questions,partial=true,whole_board_confirmed=false,label,note}`；块标 `confirmation_scope`，问题仅保留范围块（公开 fixture R-004+RESET# 8→3 问、F103 2 问）；`condition` 允许空问题集。CLI 新增 `describe --rule`（可重复/逗号分隔）与 `--net`（须配 --rule）。`apply_answers`/`answers_template` 记录 `confirmation.scope/partial` 并在模板写 `confirmation_scope`；`answers` 允许并校验该字段。`intent.build_intent_plan` 按 `RULE_INTENT_KINDS` 过滤数值问题（R-004 为 0）并按目标网络过滤 observed 上拉；`review`/`run_rules(only_rules=...)` 只执行目标规则，其余 `status=out_of_scope`（coverage `rules_out_of_scope`），报告标题「功能假设（局部范围已确认：R-004；不代表整板）」、展示目标网络连接事实与范围约束。
  3. **整板主功能更正**：`_validate_correction_doc` 新增 `kind=board_main_function`，要求关联整板功能块（B-01）问题与 mismatch、`target` 为 `{field:main_function}`（兼容 scope/block 校验）、`value` 为字符串或 `{main_function, devices?, note?}`（devices 须在功能假设器件清单内）、保留 quote/source；未知 kind 错误明确列暂停结论、仍可回答的工程事实与恢复条件。`describe_facts` 接收 board correction 后重算 headline、`summary.main_function`、`main_function{label,inferred_label,source,correction_id,devices,quote,note,evidence}`、整板块语句与 `main_function_correction` + BF-E 证据；不改写 power/interfaces/device_roles/clocks/引脚/网络事实。`apply_corrections` 记录 `field=summary.main_function`、value/value_label、result 前后标签与 devices、impact.main_function。
  4. **只重问受影响问题**：`apply_corrections` 比较新旧问题块/claim，未变且有上次答复者写入 `carried_over_answers[]`（含原答案/claim/carried_from_digest/原因），其余写 `affected_questions[]`；`answers_template` 只列受影响问题并单列 `carried_over` 与说明；`apply_answers` 允许仅答受影响项并合并携带答案（确认记录标 `carried_over=true`），允许模板复制时保留 `carried_over/confirmation_scope` 字段；完整作答仍兼容；`confirmation_scope` 存在时纳入 confirmation digest 与 hypothesis_revision。实测模拟前端（本地）：标题从 RT9013 改为「模拟信号调理板（用户更正 K-01；关联器件 U5、U7、U9）」，仅重问 C-01，其余 3 问沿用；CLI fixture 流程同样只重问 C-01。
- 新增 `tests/test_v026_function.py` 17 项；全量 538→555 通过；benchmark_v2 30/30、公开重放 16/16、工程基准 13/13、公开复现 OK；版本 0.26.0。
- 仍未做：自然语言主功能/更正解析（需结构化 JSON）；仅 pullups 有独立要求分母；R-019~025 与器件物理/热/EMC 未扩展；U2.CT 手册时间窗交互与 Agent 对照实验未建。

## D-042 v0.27.0 功能版：自然语言主功能解析，直接转成更正 JSON（2026-12-25）

- 依据：用户要求先做自然语言主功能解析、把修正直接转成 JSON（承 D-041「仍未做：自然语言主功能/更正解析」）。离线、标准库、确定性规则解析，不调用模型、不猜用户意思。
  1. **原话解析 `scripts/bdrc/nl_correct.py`**：按 `，,；;。！!？?` 与句末句点分句（保留 `3.3V` 等小数在句内）。标签模式分 identity（`这是一块X板`/`整板`/`这块板其实是X`/`主功能是X`/`其实是X`/`而是X` 等）与 purpose（`用于/用来/用作 X`）；identity 优先于 purpose，同组出现两个不同表述判歧义并拒绝。`而不是/而非` 前半取标签、后半原文保留为否定说明；`不是A而是B` 取 B、A 原文保留；纯否定分句只作说明。器件线索：含位号且满足「主功能器件/负责主功能/主功能由…」等归入 `devices`；满足「仅/只…供电/电源/辅助」「负责供电」「是电源芯片」「不负责主功能」「不代表主功能」等归入 `excluded_devices` 并把原分句写入 `note`；先剔除排除短语再判包含线索，避免「不负责主功能」被「负责主功能」子串误判；仅提及位号但无角色线索的分句不写入 JSON，只列 `unparsed_clauses/warnings`。位号按功能假设器件清单规范化（大写比对），清单外位号报错。未提到的器件保持 `devices: []`，不推断。
  2. **绑定确认记录的 JSON `build_main_function_correction_doc(bf, text)`**：仅接受 `confirmed=true` 且 `confirmation.status=revised` 的确认文件；定位整板功能块（`area=topology,title=整板功能`，兼容首块），从 `confirmation.mismatches` 取该块问题（缺失报「没有整板功能块的不一致项」、多个报无法确定、均提示下一步且不生成 JSON）。生成 `{schema_version:"1.0", project.digest, board_function.confirmation_digest, corrections:[{question, block, kind:"board_main_function", target:{field:"main_function"}, value:{main_function, devices, note?}, quote, source:"user"}]}`，`quote` 为原话去除首尾空白后的原文（保留内部空白），最后经 `_validate_correction_doc` 校验，生成物可直接交 `correct --corrections`。
  3. **CLI**：新增 `parse-correction <board_function.confirmed.json> --text "原话" [--out 文件] [project]`（只解析不应用；stdout `{ok,status:"correction_json_ready",main_function,devices,excluded_devices,note,parsed{...},corrections_doc,out}`；`--out` 为 JSON 文件路径，走 `ensure_output_safe` 只读守卫，拒绝目录/工程目录内/符号链接）。`correct` 增 `--text`（与 `--corrections` 互斥且必选其一）：解析→应用→写出 corrected 文件，并把生成的绑定 JSON 保存为输出目录下 `corrections.nl.json`，payload 增 `corrections_source:"natural_language"`、`corrections_json`、`nl_parsed{main_function,devices,excluded_devices,note,unparsed_clauses,warnings}`；解析/校验/应用失败退出码 2 且不写任何输出。
  4. **文档**：README v0.27 段与结构、SKILL.md（version 0.27.0、流程/命令/停止条件）、references/{rules,architecture,output-contract}.md、examples/agent-walkthrough.md、docs/submission-2000.md（保持 ≤2000 字符）、tests/README.md。
- 验证：新增 `tests/test_v027_nl_correction.py` 27 项（15 解析：基本标签+仅供电排除、显式器件+排除+否定、身份/用途/英文变体、不是…而是…/而不是/否定、电源管理芯片不被误吞、用途不冲突、缺主功能、未知位号、角色冲突、同句混用拒绝、歧义标签、未解析分句、标签中器件型号不误判位号、器件去重、空/非字符串；6 构建：绑定 JSON 字段与 `apply_corrections` 直接可用、未提器件不推断、非 revised 拒绝、仅其他块修订拒绝、解析失败拒绝、原话内部空白保留；6 CLI：`parse-correction` 输出与写文件且可交 `correct --corrections`、坏原话不写文件、非 revised 拒绝、`correct --text` 全链路重新确认到 `review`、失败无输出、互斥参数）。全量 555→582 通过；benchmark_v2 30/30、公开重放 16/16、工程基准 13/13、公开复现（含 requirements 流程）OK；版本 0.27.0。
- 仍未做：自然语言解析仅覆盖整板主功能（接口电源方向更正仍须写 `corrections.json`；规格/阈值等数值要求仍用 `requirements.json` 手写原句）；规则句式有限，未识别分句只列警告不猜测；仅 pullups 有独立要求分母；R-019~025 与器件物理/热/EMC 未扩展；U2.CT 手册时间窗交互与 Agent 对照实验未建。

## 待定（OPEN）

- **OPEN-1** `facts` 字段在两块板上均已跑通，第二块板入库授权确认后冻结为 v1 schema。
- **OPEN-2** 拼板（panel）数据是否纳入：当前只看单板。
- **OPEN-3** 公开 fixture 扩充：OSHWHub 下载的 6 块开源板按协议仅本地使用（`docs/validation-boards.md`）；本机 `PromptBadge-32x8`（四页、338 元件）仍待负责人确认是否公开为第二块 fixture。
- **OPEN-4** 投稿视频形式（屏幕实录 / 讲解 + 实录）。
