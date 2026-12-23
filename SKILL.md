---
name: beyond-drc
description: 面向嘉立创EDA专业版 .eprj3 工程的功能理解与只读复核（打板之前）。四步闭环：describe 读工程推断“这块板是做什么的”（电源树/接口/控制/时钟/信号路径，带证据，区分直读事实与按命名推断）→ confirm 让用户确认功能假设并记录不一致项 → intent 从已确认的功能假设自动生成 --params 意图草案（拓扑声明直接派生，数值意图只问少量问题，skip 即不声明）→ review 用已确认功能假设 + 生成的 intent（可选再加手册事实）按 25 条规则深查会导致板子无法工作或工作异常的缺陷（去耦/上拉/耐压/偏移/反灌/上电顺序/互锁/RC复位/保护选型/电源余量/几何布局/同网铜断开/高速与差分走线/参考平面/桩线与分支拓扑/等长组匹配/等长绕线自耦合与间距/拐角与绕线幅度），可选 --drc 无头调用 lceda-pro 取 PCB DRC 与逐页 ERC。当用户说“这块板是干什么的/帮我看懂这个 .eprj3/我想要的电路和它一致吗/DRC 过了能不能打样/帮我看看耐压、反灌、时序、保护、余量、布局/高速线、差分对、等长、参考平面、阻抗”时使用。缺数据一律列未知项；功能假设未确认不得当成事实；不做仿真或实测。
license: Apache-2.0
metadata:
  version: 0.20.0
---

# beyond-drc

打板之前先看懂板子、再查它会不会坏。四步闭环：

1. **`describe`**：只读 `.eprj3`，产出「功能假设」（这块板在做什么）+ 逐条确认问题。
2. **`confirm`**：把功能假设和问题给用户看，收集 `yes / no / corrected`，写出已确认文件；`no/corrected` 列为「不一致项」，指出我读作什么、证据是什么、该核对什么、怎么改。
3. **`intent`**：从已确认的功能假设自动生成 `--params` 意图。能从工程直接推出的拓扑声明（如上拉支路）自动写入；只有真正属于设计意图的数值（轨电压范围、信号高电平、RC 阈值、多电源域 IC 的参考供电域）逐条提问（`I-xx`），回答后合并成 schema 合法的 `intent.json`；`skip` 的条目不被声明，对应规则保持未配置。
4. **`review --params intent.json --board-function <已确认>`**：确认一致后按 25 条规则深查缺陷；每条结论带证据编号，数据不足记未知项。功能假设未经确认、与工程不符，或 intent 不是由该确认文件生成时 `review` 直接拒绝（`ok:false`，退出码 2）。

## 何时使用

- 用户给出 `.eprj3` 工程，问「这块板是做什么的」「帮我读懂它」「它和我想要的是不是一块板」→ 先 `describe` + `confirm`。
- 用户问能不能打样、DRC 过了是否就够、有没有隐患 → `describe` + `confirm`，再 `review`（有 DRC 结果可加 `--drc`）。
- 用户要求检查以下任一类别（前提是提供对应数据）：
  1. **拓扑类（仅需工程）**：去耦电容存在性（R-001）；控制类命名引脚孤立（R-002）；连接器位号与 IC 位号同网（R-003）；声明上拉支路与阻值（R-004，需 `pullups`）。
  2. **耐压**：网络电压区间 vs 引脚绝对最大额定（R-005）；信号相对本地供电偏移（R-006）。
  3. **反灌**：断电钳位注入电流（R-007）；声明状态下二极管/体二极管有向反灌路径（R-008）。
  4. **时序**：声明上电顺序间隔（R-009）；PG→EN 硬件互锁（R-010）；RC 复位释放估算（R-011）。
  5. **保护**：TVS 的 VRWM 与指定脉冲下 Vc 匹配（R-012）；保险丝串联路径、额定电压、分断能力与切断时间（R-013）。
  6. **电源余量**：声明负载预算 vs 源器件额定/降额输出（R-014）。
  7. **布局与铜连通**：去耦电容到目标引脚焊盘中心距（R-015）；散热焊盘区域过孔计数（R-016）；禁布区内被禁止的走线/过孔/覆铜/器件（R-017）；同网络焊盘在铜层分成多个连通组（R-018，仅需工程几何）。
  8. **高速与差分走线（需 `routing`）**：差分对同层/等长/过孔/线宽/耦合比例（R-019）；高速网走线长度/过孔/允许层/线宽（R-020）；高速与差分走线下方参考平面缺口（R-021）；桩线/分支拓扑与点到点要求（R-022）；等长组内长度差（R-023）；等长绕线自耦合间距/耦合长度与邻近网络间距（R-024）；拐角转折角上限与绕线幅度范围/一致性（R-025）。

不适用/不能判断：器件内部结构建模与任意模拟电路求解、栅极动态与完整上电波形仿真、完整三维覆铜布尔、EMC/热分析、按叠层介质计算欧姆级阻抗与三维电磁/眼图仿真（`.eprj3` 不含叠层与介质参数；等长/耦合/参考平面/长度/过孔/线宽等布线几何约束由 R-019~R-021 判定）、焊盘旋转轮廓精算、电平兼容、自动改板、`.epro2`/`.epru` 旧格式、只有截图没有工程文件。遇到这些需求，说明超出范围，不要把未知项说成通过。

## 运行

在仓库根目录执行（Python 3.10+，仅标准库）：

```bash
# ① 读板：功能假设 + 确认问题（只用工程文件，不需要任何参数）
python scripts/beyond_drc.py describe <工程目录或 .eprj3 文件> --out out/describe

# ② 确认：把 answers.template.json 复制为 answers.json，逐条填 yes/no/corrected 后提交
python scripts/beyond_drc.py confirm out/describe/board_function.json --answers answers.json

# ③ 意图草案：从已确认的功能假设生成 --params 草案与问题（I-xx）
python scripts/beyond_drc.py intent <工程> --board-function out/describe/board_function.confirmed.json --out out/intent

# ③' 回答意图问题：把 intent.answers.template.json 复制为 answers.json，填 value 或 {"skip": true}，再合并
python scripts/beyond_drc.py intent <工程> --board-function out/describe/board_function.confirmed.json \
  --answers answers.json --out out/intent            # → out/intent/intent.json（schema 合法）

# ④ 复核：用已确认的功能假设 + 生成的 intent +（可选）手册事实
python scripts/beyond_drc.py review <工程> --board-function out/describe/board_function.confirmed.json \
  --params out/intent/intent.json --out out/review
python scripts/beyond_drc.py review <工程> --board-function … --params intent.json --datasheet datasheet_facts.json --out out/review
python scripts/beyond_drc.py review <工程> --board-function … --params intent.json --drc --out out/review

python scripts/beyond_drc.py facts  <工程目录或 .eprj3 文件> --out out/facts
```

### ① describe：功能假设

- 只用工程文件：元件位号/型号/标称值、符号引脚名、焊盘网络、封装。**不读 `--params`、不读 `--datasheet`**，不借经验默认值。
- 产出 `board_function.json`、`board_function.md`、`answers.template.json`：
  - `summary.headline`：一句话（核心器件 + 接口 + 供电轨 + 时钟）。
  - `blocks[]`：每块一条断言，通道 `deterministic`（直接读出，如去耦电容清单、上拉/串阻、接口到 IC 的信号路径）或 `inferred`（按引脚名/网络名/拓扑推断，如接口用途、电源树、控制网络）。每条断言都带 `evidence`（`E-xxx`）。
  - `power{devices,rails,filter_chains}`：识别电压监控/复位器件（RESET/MR/SENSE/CT + VDD）、开关稳压器（SW+FB）、VIN→VOUT 功率通路器件；轨道来源（连接器引入 / 稳压输出 / 磁珠+电阻等滤波链）、去耦、内部/基准轨（如 `AVDD_REG`、`VREF_*`，由引脚名推断）、按网名推断的电压线索。
  - `interfaces[]`：每个连接器的信号表（网络、角色、经串阻到 IC 引脚的路径）、电源脚、地脚、按命名推断的接口类型（SPI/I2C/UART/USB/SWD/电极/GPIO/复位）。
  - `clocks[]`、`control_nets[]`（使能/复位网络及上拉下拉）、`passives`、`protection.candidates`、`differential_pairs[]`、`unknowns[]`（供电来源未识别、核心器件缺型号、时钟缺频率、多页 Value 冲突、缺页）。
  - `questions[]`（`C-xx`）：**只有 `inferred` 块生成确认问题**；`deterministic` 块是直读事实，不问。
- 汇报时先给一句话，再按 电源树 / 接口 / 控制与时钟 / 未识别项 分段；`inferred` 必须说成“我读作…”，不得说成“板上就是…”。

### ② confirm：把功能假设交给用户确认

- 把 `board_function.md` 的「需要你确认的问题」逐条问用户，**不得替用户答 yes**。
- 把 `answers.template.json` 复制为 `answers.json`，按答复填 `{"C-01": {"answer": "yes"}}` 或 `{"C-02": {"answer": "corrected", "correction": "用户原话"}}`，删除 `_status` 后运行 `confirm`。
- 校验：所有问题必须作答；`answer ∈ {yes,no,corrected}`；`corrected` 必须带 `correction`；未知问题编号/未知字段/模板原样提交/工程摘要不符 → `ok:false`，退出码 2。
- 产出 `board_function.confirmed.json/.md`：`confirmation.status` 为 `confirmed`（全部 yes）或 `revised`（有 no/corrected）。`revised` 时列出 `mismatches[]`：我读作什么、你的答复、相关证据编号、建议核对步骤（先核对工程数据；若是功能判断不同则按用户更正更新理解并重新 `describe`）。
- 用户答 `no/corrected` 说明**理解不一致**：此时先按不一致项核对/更正（改工程或改说明），不要拿原假设继续查缺陷；`confirmation.digest` 防止确认后改动断言。

### ③ intent：从已确认的功能假设自动生成 intent（--params）

- 前提：`--board-function` 必须是已确认且与当前工程一致的文件（`confirmed:true`、摘要一致、工程未变化），否则 `ok:false`（退出码 2）。
- 不带 `--answers` 时写出 `intent.draft.json`（带 `_status="unconfirmed_template"`，**会被 `validate_params` 拒绝，不能直接传给 `review`**）、`intent.answers.template.json`（`I-xx: {"value": null}`）与 `intent.md`（问题与候选清单），JSON 摘要含 `questions`、`derived_pullups`、`question_kinds`。
- 自动派生（无需回答）：`pullups`（由已确认的上拉拓扑直接写入 `{net, rail, _from}`，不含 ohm 范围）；RC 候选的 `target/resistor/capacitor`（来自工程）；`_candidates`（不自动声明，仅列候选）：`roles_supply`、`decoupling_targets`、`thermal_pad`、`interlocks`（pg/en 候选与需确认电平说明）、`power_budget`、`protection`、`signal_nets`、`rc_reset`。
- 问题种类（`I-01` 起，顺序确定性：轨电压 → 信号高电平 → RC 复位 → 参考供电域）：
  - `rail_voltage`（每个 `class=external` 的轨）：回答 `[min,max]` V → `rails.<net>.voltage_v`；
  - `signal_high_v`（一次，覆盖数字/控制信号网：接口信号角色 + 控制网络 + 经串阻扩展）：回答 `[min,max]` V → 每个 `signals.<net>.high_v`；
  - `rc_reset`（对每个可唯一确定的复位网络：1 个上拉电阻 + 1 个对地电容 + 1 个 IC 目标脚）：回答 `{"vstep_v":[..],"vth_v":[..],"min_release_ms":n,"max_release_ms":n}`（可含 `r_tolerance/c_tolerance`）→ `rc_models[]`；
  - `role_supply_domain`（挂在 ≥2 个已声明轨上且有信号引脚的 IC）：回答轨名（`options` 为候选轨）→ `roles.<位号>.supply_by_pad`（该 IC 所有信号焊盘→所选轨）。
- 回答格式：每条要么 `{"value": …}`，要么 `{"skip": true}`（不声明该意图，对应规则保持 `not_configured`）；所有问题必须作答；模板原样提交、缺答、`value` 为 null/空串、`skip` 与 `value` 同时给出、未知编号、工程/确认摘要不符一律 `ok:false`（退出码 2）。
- 合并校验：合并结果调用 `validate_params`（区间逆序/字段非法/未知字段直接 `ok:false` 并指出路径）；`role_supply_domain` 选的轨必须在已声明 `rails` 中，否则报错要求先回答该轨电压或 skip。
- 成功时写出 `intent.json`（`schema_version:2`，`_generated` 记录 `project_digest`、`board_function_confirmation_digest`、`answers_digest`、`answered/skipped`、`sections`；不含 `_status`）与 `intent.md`（回答记录、派生结果、跳过项、仍未声明的段）。
- 交叉校验：`review` 同时收到 `--params`（含 `_generated`）与 `--board-function` 时，若 `board_function_confirmation_digest` 或 `project_digest` 不一致 → `ok:false`（退出码 2），要求基于当前确认文件重新运行 `intent`。手写 params（无 `_generated`）不受影响。

### ④ review：确认后查缺陷

- `--board-function` 必须指向**已确认**文件（`confirmed:true`），并会重算 `confirmation.digest` 与 `project.digest`：未确认、确认后被改动、工程已变化 → `ok:false`（退出码 2），提示重新 `describe` → 确认 → `confirm`。
- 不带 `--board-function` 时行为与 v0.14 相同（仅按 `--params`/`--datasheet` 复核），但推荐走 describe→confirm→intent→review 闭环。
- `--out` 不能位于工程目录内（含符号链接/输出文件回指工程），否则 `ok:false`；`scripts/template_facts.py` 与 `tools/` 派生输出共用同一只读守卫。
- `--params` 支持 `pullups/rails/signals/states/roles/injection_checks/interlocks/rc_models/protection/fuses/timing/sequence_requirements/power_budget/geometry/routing`（`geometry.keepouts` 定义禁布区；`routing` 声明高速网与差分对约束、桩线拓扑、等长组、`meander` 绕线质量与 `corner`/`amplitude` 拐角幅度，格式见 `examples/routing.example.json`）；多数段可由 `intent` 从已确认功能假设自动生成，`routing` 的阈值必须由用户声明。**所有参数段都在启动时做严格 schema 校验**：未知顶层/嵌套字段、类型错误、逆序或非有限区间、非法枚举、缺失必填字段、`timing` 只给 `min_ms` 或互斥的 `min_ms`/`max_ms` 逆序均返回 `ok:false`、退出码 2；`_status="unconfirmed_template"` 的模板会被拒绝。语义层面的位号/引脚/网络名不在工程中则在对应规则里转为未知项。未提供某段时规则标记 `not_configured`（不产生发现与未知项）；`--drc-all-violations` 必须与 `--drc` 同时使用。
- `--datasheet` 读入 `datasheet_facts.json`（schema_version 1/2/3；v3 要求每条显式 kind），每条事实必须带 `source{file,sha256(64位十六进制),revision,page,quote}`；`id` 唯一、`pin` 精确匹配、1 与 1.0 归一后比较；`value/unit/condition/kind` 任一不同即冲突记未知项。`kind` 取值：`guaranteed`（手册保证的绝对最大/限制额定）、`recommended`（推荐工作范围）、`typical`（典型值）、`assumed`（建模假设）、`unspecified`（未声明，默认）。**只有 `kind="guaranteed"` 且无无法离线核验的 condition 键的事实才能支撑 P0**；`typical` 降级 P2 inferred，`recommended/assumed/unspecified` 或带未核验环境条件把 P0 降为 P1 inferred，并在 claim 说明依据哪条事实。
- 手册事实按属性校验值域/单位：电压属性必须 V、电流属性 A/mA、模型必须带 type 与有限 vf_v；倒置/NaN 范围、错误单位、非法 schema 直接拒绝。器件 MPN 优先：有 manufacturer_part 时只用该 MPN 匹配手册，不退回库标题 device。
- `scripts/template_facts.py <工程> --out out/templates` 从工程 facts 生成**未确认**的 `params.template.json` 与 `datasheet_facts.template.json`：只列候选位号/MPN/引脚/网络，所有数值/来源留空并带 `_status`；Agent 必须先逐项向用户确认并删除 `_status`，模板本身不能通过校验。
- `--drc-all-violations`（配合 `--drc`）：把每个 PCB 的完整违规列表写入 `meta.external.drc.pcb[].result.violations` 并校验长度与 `totalCount` 一致（默认只保留前 20 条）。
- `--drc` 在工程临时副本上启动 `lceda-pro` 无头会话（实测 4.1.128），预期 PCB/原理图页数取自 `.eprj3` 索引并逐个打开，任何缺页/打开失败/结果结构异常/完整列表长度不符都会使 `complete=false`、`all_green=false` 并新增未知项。**DRC 联合门控**：`--drc` 先于规则运行；若 DRC 报 `Netlist Error`，依赖网表/元件属性的 deterministic finding（除仅依赖参数的 R-009）降级：P0/P1/P2→`P2 inferred`，INFO 保留 INFO 但 channel 改 inferred，并新增 `about=project` 未知项要求重新同步网表。
- 缺少工程文件或脚本不存在：直接说明，不得编造带 `E-` 编号的结论，也不得引用旧报告。

输出：`report.json`（`schema_version="1.1"` / `meta` / `summary` / `board_function`（未传 `--board-function` 为 `null`）/ `rule_runs` / `missing_inputs` / `next_questions` / `findings` / `unknowns` / `evidence`）与 `report.md`（结论、功能假设（已确认）、覆盖、DRC 状态、发现、未知项、下一步问题、验证清单、证据索引、覆盖范围）。
- `rule_runs[]`：`not_configured`（未提供输入，不执行、不产生未知）、`evaluated`（已检查无发现）、`evaluated_with_unknowns`（有发现，或仅剩固定/残留未知项）、`abstained`（有输入但未形成任何 finding，仅由动态缺失项构成）。
- `findings[]`：`fingerprint` 仅由规则与结构身份（位号/焊盘/网络/事实 ID/归一化参数定位，不含文件路径与数组下标）生成；`target_key`、`reason_code` 与只读 `suggestion{action,requires_confirmation=true,note}`。
- `board_function`：已确认功能假设的一句话说、`status`（confirmed/revised）、确认摘要、块表、答复与不一致项（含建议核对）。
- `unknowns[]`：`id/about/target/field/reason_code/missing/how_to_get`；`next_questions[]` 把未配置输入和未知项汇总成 `{id, rule, target, field, reason_code, question, how_to_get}`，Agent 应直接逐条向用户提问并据答复补参数/手册事实。

## Agent 决策流程

1. 用户只想要网表/连接关系 → 运行 `facts`，不要强行输出风险结论。
2. 用户给工程问“这板子是干什么的 / 帮我读懂 / 像我想要的吗” → `describe`，把功能假设（区分直读与“我读作”）与问题清单给用户，收集答复 → `confirm`。
3. 用户问打样风险或在不在范围内 → 先 `describe` + `confirm`，再 `intent`（生成草案→向用户逐条问 `I-xx`→填 `answers.json`→合并 `intent.json`），最后 `review --board-function <confirmed> --params intent.json`；有 DRC 结果可用时加 `--drc`。**不得**跳过确认直接拿功能假设当事实，也不得替用户回答 `I-xx`。
4. `confirm` 得到 `revised`（用户说 no/corrected）→ 先按不一致项核对工程数据或更新对板子的理解，必要时修正工程后重新 `describe` + `confirm`；不要拿被否定的假设继续下结论。
   用户答不了某个 `I-xx`（不知道电压/阈值）→ 用 `{"skip": true}`，不要填猜测值；被 skip 的意图对应规则会显示为 `not_configured`。
5. 用户要检查上拉/耐压/反灌/时序/保护/余量/布局但没给设计意图或手册事实 → 先询问电压区间、额定值、引脚方向、阈值等；**不得**替用户猜 `rail`、阻值范围、手册数值或默认断电电压，也不得把缺参数当成通过。
6. 脚本返回 `ok:false` 或报告缺失 → 原样报告错误；不要用上一次的报告替代。
7. 报告里的 `P0/P1/P2`、`INFO`、`inferred`、未知项按原文转述，不改 severity；`inferred` 的“待验证”前缀保留。

## 汇报口径

1. 先报 `verdict` 与计数：`review_required`（存在 P0/P1/P2，或 DRC 非全绿/取证不完整，或功能假设 `revised`）、`no_finding_within_scope`（本版本规则与已读数据范围内没有待处理项，可能含 INFO 与未知项）。只有这两种 verdict；输入无法解析时 CLI 返回 `ok:false`，不是报告 verdict。
2. 若报告含 `board_function`：先给一句话与确认状态，`revised` 时先列 `M-xx` 不一致项与核对建议，再谈规则结论。
3. 若 `summary.drc` 非空，先报 `all_green`、`complete`、每个 PCB 的 `state` 与违规数、每页原理图 error/warn 数；`complete=false` 时列出 `issues`，不能称为全绿。
4. 逐条报 `F-xxx`：严重度、规则与失效类、通道、claim、证据编号及定位、影响、验证方法。`inferred` 的“待验证”前缀保留；`INFO` 按观察陈述，不表述为缺陷。
5. 单列未知项 `U-xxx`：缺什么、怎么补；最后给验证清单与证据索引。
6. 覆盖表必须如实：`rules_configured` 才表示规则有输入；未配置的规则（`not_configured`）不得说成“已检查”或“通过”，应结合 `missing_inputs` 向用户说明还缺哪些参数/手册事实；`abstained` 表示因缺数据未下结论。

## 规则表（v0.20）

| 规则 | 失效类 | 检查内容 | 通道 | 严重度 | 输入 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| R-001 | FC-P05 | 供电命名网络上未见任一电容跨接至地（`*VDD`/`VDD*`/`*VCC`/`VCC*`/`VIN`/`VBAT`/`VBUS`/`V+` 引脚；不含 `VREF*`） | deterministic | P2 | facts |
| R-002 | FC-P03 | 控制/延时类命名候选引脚（EN/RESET/CT/BOOT 等）网络为空或仅含自身引脚（未判定引脚方向） | inferred | P2 | facts |
| R-003 | FC-I07 | 信号网络成员仅含连接器位号与 IC 位号，按连接器聚合 | deterministic | INFO | facts |
| R-004 | FC-I04 | 声明的上拉网络缺少至声明电源轨的电阻支路，或并联等效阻值超出声明范围 | deterministic | P1 / P2 | facts + params |
| R-005 | FC-I01 | 网络电压区间超过引脚手册绝对最大额定 | deterministic/inferred | P0 / P2 | facts + params + datasheet |
| R-006 | FC-I01 | 信号相对本地供电偏移区间超过手册允许值（多电源域必须用 `roles.supply_pin/supply_net` 绑定；下限确定越界 P0，区间跨界 P2 inferred） | deterministic/inferred | P0 / P2 | facts + params + datasheet |
| R-007 | FC-P02 | 断电钳位注入电流区间超过引脚允许值；钳位模型仅为 `assumed/typical` 时只能给 P1 inferred（“模型假设”），不称保证下限 | deterministic/inferred | P0 / P1 | facts + params + datasheet |
| R-008 | FC-P02 | 声明状态下已上电轨到断电轨存在模型化方向可达路径（方向可达≠实际导通，未建模压降/偏置/负载） | inferred | P1 | facts + params |
| R-009 | FC-P07 | 声明上电顺序区间不满足最小间隔（拒绝 first==second、空 timing、别名冲突） | deterministic/inferred | P1 / P2 | params |
| R-010 | FC-P07 | 声明的 PG→EN 硬件互锁缺失或连接不符；桥接电阻也检查有效极性 | deterministic/inferred | P1 | facts + params |
| R-011 | FC-P07 | RC 复位释放时间估算超出声明范围（理想阶跃一阶 RC；未声明容差时列未知项，阻容多页值冲突弃判） | inferred | P1 / P2 | facts + params |
| R-012 | FC-P04 | TVS VRWM/Vc 匹配；回流端未确认接地时停止依赖端压的判定；Vc 只认同脉冲同电流条件点，声明允许值超限为 P1 选型保证缺口 | deterministic/inferred | P1 / P2 | facts + params + datasheet |
| R-013 | FC-P04 | 一次性保险丝串联/直流通路旁路/额定电压与分断能力区间/预熔-切断时间；PPTC 事实（`ptc.*`）不适用，直接弃判 | deterministic/inferred | P0 / P1 / P2 | facts + params + datasheet |
| R-014 | FC-P01 | 同时工作负载预算：最小合计>额定才 P0；仅预算上界超额定为 P1 inferred 保证缺口；需 `complete=true`、输出脚、负载确实经直流通路接该轨 | deterministic/inferred | P0 / P1 / P2 | facts + params + datasheet |
| R-015 | FC-G01 | 去耦电容焊盘中心距超过声明阈值（重复焊盘号/目标不唯一/电容未接地弃判） | deterministic | P1 | facts + params + geometry |
| R-016 | FC-G02 | 散热焊盘区域同网络过孔数少于声明要求（按旋转后标称轮廓判断，非轴向包围盒；层跨度残留未知项） | deterministic | P1 | facts + params + geometry |
| R-017 | FC-G03 | 禁布区内走线/过孔/覆铜/器件：走线与旋转矩形焊盘精确相交；非矩形焊盘仅包围盒重叠为 P2 inferred | deterministic/inferred | P1 / P2 | facts + params + geometry |
| R-018 | FC-I08 | 同网络焊盘在铜层未连通/疑似未连通：仅当无过孔/覆铜/近似焊盘且无未解析图元/未知项时给 P1 deterministic（CAL-B 标定）；含过孔/覆铜/非轴对齐焊盘/缺几何/未解析图元为 inferred 或未知项 | deterministic/inferred | P1 | facts + geometry |
| R-019 | FC-G04 | 差分对 `diff_pairs`：两条网须有走线且同层同一层（否则报层不一致/跨层）；`|len_p−len_n|` ≤ `max_skew_mm`；每条网过孔数 ≤ `max_vias`；走线层 ∈ `layers`；线宽 ∈ `[min_width_mm, max_width_mm]`；声明 `coupled` 时同层边缘间距 ≤ `max_gap_mm` 的长度占比 ≥ `min_ratio`（0.1mm 采样，始终 inferred） | deterministic/inferred | P1 | facts + geometry + routing |
| R-020 | FC-G05 | 高速网 `high_speed.nets`：走线总长（中心线，不含过孔垂直段）≤ `max_length_mm`；过孔数 ≤ `max_vias`；走线层 ∈ `layers`；线宽 ∈ `[min_width_mm, max_width_mm]`；几何不完整/网络有未知问题时降 inferred，无走线记未知项 | deterministic/inferred | P1 | facts + geometry + routing |
| R-021 | FC-G06 | 高速网与差分对各成员网：走线中心线下方相邻层（1↔2）参考网络铜（覆铜填充/描边/走线/过孔/焊盘）连续无覆盖长度 ≤ `max_plane_gap_mm`（0.05mm 采样；参考网络与缺口可在 routing 全局或按网/按对覆盖） | inferred | P1 | facts + geometry + routing |
| R-022 | FC-G07 | 高速网与差分对成员网的走线拓扑：按走线中心线/端点（0.02mm 容差）、过孔、焊盘中心建树；悬空桩线或偏离主路径（两最远焊盘终端间直径）的分支长度 ≤ `max_stub_mm`；声明 `topology: "point_to_point"` 时必须恰为 2 个焊盘终端且无分支；环路/多连通部分/终端不足记未知 | deterministic/inferred | P1 | facts + geometry + routing |
| R-023 | FC-G08 | 等长组 `length_groups[]`（`nets ≥ 2`、`max_delta_mm`）：组内走线长度（铜中心线，不含过孔垂直段）最长−最短 ≤ `max_delta_mm`；成员无走线记未知 | deterministic/inferred | P1 | facts + geometry + routing |
| R-024 | FC-G09 | 等长绕线 `meander`（高速网/差分对成员网）：同层平行（≤5°、投影重叠）同网段的最小边缘间距 ≥ `min_self_gap_mm`；声明 `coupling_range_mm`+`max_coupled_length_mm` 时，边缘间距 ≤ coupling_range 的同网平行段重叠长度合计 ≤ 上限；声明 `min_other_gap_mm` 时，与本层其它网络走线（差分对成员排除其配对网）最小边缘间距 ≥ 下限 | deterministic/inferred | P1 | facts + geometry + routing |
| R-025 | FC-G10 | 高速网与差分对成员网：`corner.max_turn_deg` —— 同层走线交汇点（端点 0.001mm 量化、T 型节点切分）最陡转折角（0°直线/45°斜切/90°直角/>90°锐角回折，容差 0.05°）≤ 上限；`amplitude{min_mm,max_mm,max_delta_mm}` —— 同网 U 形相连支腿（≤2 段连接）中心线距在 [min,max] 内且极差 ≤ max_delta_mm | deterministic/inferred | P1 | facts + geometry + routing |

## 边界

- 只读工程目录：不写入、不重命名、不删除；产物只写到 `--out` 指定目录（默认 `out/`），且拒绝 `--out` 指向工程目录内部。
- 功能假设只来自工程文件本身，全部为“假设 + 证据”：`deterministic` 块是直读事实，`inferred` 块必须经用户确认；`confirm` 的 `answers` 必须来自用户答复，不得代答；`--board-function` 只接受已确认且与当前工程一致的文件。
- `routing` 只判声明阈值与几何量：长度为铜中心线长度（不含过孔垂直段），不计算欧姆级阻抗/介质延迟/眼图；参考平面仅按相邻层参考网络铜覆盖判定（未建模叠层、阻抗、缝合孔效应）；仅支持已标定双层 1/2；耦合比例与参考平面覆盖为采样模型（始终 `inferred`），长度/过孔/层/线宽/桩线分支/等长组在几何完备且该网无未知问题时 `deterministic`；题述电阻/叠层参数缺失时不做阻抗数值判断。R-022 拓扑由走线中心线/端点、过孔与焊盘中心构建（容差 0.02mm），未建模焊盘内走线、器件内部连接与鼠线；R-023 等长按中心线总长比较，未折算介质传播延迟与过孔延时；R-024 绕线质量只按同层走线线段几何判定（夹角 ≤5° 的平行段、边缘间距、投影重叠长度；与其它网络取同层线段最小边缘间距，差分对成员排除其配对网），未建模拐角/圆弧、过孔/焊盘、覆铜与三维耦合，自耦合累计长度为成对重叠长度之和；R-025 拐角按相邻走线段方向夹角计算（端点 0.001mm 量化、角度容差 0.05°、T 节点切分，圆弧以折线逐段计入，未识别圆弧半径/倒角尺寸），幅度按 U 形相连支腿（≤2 段连接）的中心线距计算，未建模过孔/焊盘/覆铜与三维场。
- `intent` 只把“已确认假设 + 用户答案”翻译成 params：拓扑声明（pullups、RC 的 target/resistor/capacitor）可自动派生且不带数值要求；数值型意图必须由用户回答，答案非法由 `validate_params` 拒绝，`skip` 即不声明；`_generated` 记录双向摘要并在 `review` 中交叉校验。
- `--drc` 只在工程临时副本上操作；不执行仿真或实测，报告缺少 `--drc` 时把 DRC 状态记为 `U-xxx`。
- 器件手册参数不凭记忆填写：未知即 `U-xxx`，获取方式写入未知项与 finding 的验证字段。
- 规则按失效类别组织，不绑定具体位号或芯片型号；设计意图来自 `--params`，手册事实来自 `--datasheet`。
- 数值一律区间化：仅当区间下限确定越界时才 deterministic P0；区间跨阈值记 inferred（P1/P2），不使用经验默认值（如“去耦必须 <2mm”）。
- 手册事实分保证/推荐/典型/假设/未声明：只有 `guaranteed` 且条件可核验才可支撑 P0；缺失 kind 按 unspecified 处理，`typical` 降 P2 inferred，`recommended/assumed/unspecified` 或环境条件无法核验降 P1 inferred；同条件/引脚/单位冲突一律弃判。
- 多页原理图缺失页或 Value/MPN 冲突会进入 `about=project` 未知项；R-004/R-011 对应冲突器件弃判。
- 独立标定：`tools/calibration.py` 在公开 fixture 副本上通过 lceda-pro 坐标回读、手算距离与完整违规列表差分验证 CAL-A/B/C/D（结果见 `docs/calibration-result.md`）；R-018 仅对无过孔/覆铜/近似焊盘且几何完整的简单路径给 deterministic；R-012/R-013 入口顺序遇覆铜/额外分支焊盘按未知项弃判。
- 几何能力限定为已标定的双层正片板（层 1/2）：焊盘轮廓按旋转后标称尺寸（R-016 精确、R-017 SAT；非矩形仅包围盒并降 P2 inferred），POURED 多铜岛/孔洞奇偶与描边拆分，ARC 弦高 ≤0.01mm；缺坐标/缺失宽高/不可解析图元记未知项并阻断 `exact_simple`。
- 结论限定在本版本规则与已读取数据范围内；单工程只支持一个有效（非空）PCB 板，多个非空 PCB 板直接报错。

## 参考

- `references/scope.md`：实际覆盖与未覆盖边界、只读约定
- `references/architecture.md`：解析口径、facts 字段、参数校验、DRC 完整性
- `references/failure-taxonomy.md`：失效类与规则映射
- `references/output-contract.md`：报告字段、功能假设文件、编号与 verdict 语义
- `docs/status.md`、`docs/decisions.md`：进度与决策记录
- `examples/intent.example.json`、`examples/constraints.example.json`、`examples/datasheet_facts.example.json`、`examples/routing.example.json`：参数与手册事实格式（routing 含 topology/max_stub_mm/length_groups 示例）
