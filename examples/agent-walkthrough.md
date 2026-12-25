# Agent 交互实录示例

> 目的：展示宿主 Agent 拿到 beyond-drc 后“怎么问、怎么调用、怎么解释、什么时候拒绝判断”的完整链路。
> 下列命令与摘要取自 v0.14.0 对公开 fixture 的真实运行格式（报告 schema 1.1；`generated_at` 与实际计数随输入/参数变化）；报告中的 `generated_at` 会随运行变化。

## 场景 0：用户给一个工程，先“读懂板子”再谈缺陷（v0.15 主线）

**用户**

> 帮我看看 `tests/fixtures/AD5941-EIS` 这块板是干什么的，和我想要的是不是一块板？

**Agent（内部动作）**

1. 运行 `describe`（只用工程文件，不需要用户先填参数）：

```bash
python scripts/beyond_drc.py describe tests/fixtures/AD5941-EIS --out out/describe
```

```json
{"ok": true, "out": "out/describe", "files": ["board_function.json", "board_function.md", "answers.template.json"], "headline": "AD5941BCPZ（U1）核心板：接口 2 个（J1 电极/模拟；J2 SPI/复位/GPIO/电源（方向待确认）），供电轨 AVDD/DVDD/IOVDD（另 4 个内部/基准轨），电源器件 U2（电压监控/复位器件）、U3（VIN→VOUT 功率通路器件（负载开关或线性稳压）），时钟 1 个（16MHz）", "blocks": 10, "questions": 8, "unknowns": 0}
```

2. 读 `board_function.md`，把 `inferred` 断言说成“我读作…”并逐条提问：整板功能、J1（CE/WE/RE 接 U1 的 CE0/SE0/RE0，读作电极/模拟接口）、J2（HOST_SPI 经 R8–R11 22Ω 接 U1，RESET#/GPIO0–2/DVDD/GND，读作 SPI+复位+GPIO+电源输入）、电源树（U2 监控 DVDD 输出 IOVDD_EN → U3 使能，DVDD 经 FB1+R1 得 AVDD）、时钟 Y1 16MHz、控制网络 IOVDD_EN 与 RESET#、未识别到保护器件。`deterministic` 块（去耦清单、上拉/下拉/串阻）不需要确认。

3. 用户答复“一致”。把 `answers.template.json` 复制为 `answers.json`，逐条填 `yes`、删除 `_status`，运行：

```bash
python scripts/beyond_drc.py confirm out/describe/board_function.json --answers answers.json
```

```json
{"ok": true, "out": "out/describe", "files": ["board_function.confirmed.json", "board_function.confirmed.md"], "status": "confirmed", "mismatches": 0, "digest": "sha256:…"}
```

4. 若用户对某条答 `no` 或 `corrected`（例如 `C-03`：“J2 的 DVDD 是电源输出，不是输入”），`status` 为 `revised`，`confirmation.unresolved_blocks=["B-03"]`；此时 `intent` 与 `review --params` 直接 `ok:false`（退出码 2，“尚未达成一致/旧意图不得继续生效”），但 `review --board-function <revised>` 不带参数仍只跑工程级规则并把标题写成「功能假设（已答复，尚未达成一致）」。不要拿被否定的假设继续下结论。
   用户给出结构化更正（原话+对象+来源）时：
   ```bash
   python scripts/beyond_drc.py correct out/describe/board_function.confirmed.json \
     --corrections corrections.json --out out/describe/corrected
   # corrections.json: kind=interface_power_direction, target={interface:J2, net:DVDD}, value=output, quote=用户原话, source=user
   ```
   输出 `board_function.corrected.json`（`confirmed:false`；`DVDD/AVDD` 变 `unknown`、外部轨仅 `IOVDD`、意图后续问题随之减少；含 `corrections_applied[K-01]`、`correction_history` 与影响摘要）。这是未确认文件，`intent` 仍拒绝；必须用它再 `confirm`（`answers.corrected.template.json`，含绑定本版的 `hypothesis_revision`）后，才回到 `confirmed` 并可继续；用旧版/未绑定答卷会被拒绝并列出需重答的问题。若用户再次更正同一对象（如把 J2.DVDD 从输出改回输入），脚本从原始工程事实+当前生效更正重算：`K-01` 被标 `superseded_by=K-02`、旧链路与外部轨恢复，最终结构与直接设为输入一致；只改 `J2/+3.3V` 时 J2 的 `+5V` 与其他接口文字保持“方向待确认”。无法解析或同批冲突的更正直接 `ok:false`，修订记录保持暂停。

5. 确认一致后生成意图（v0.23）：`python scripts/beyond_drc.py intent tests/fixtures/AD5941-EIS --board-function out/describe/board_function.confirmed.json --out out/intent`。输出 `{"ok": true, "questions": 9, "derived_pullups": 3, "question_kinds": ["rail_voltage", "rc_reset", "role_supply_domain", "signal_high_v"]}`，并写出 `intent.draft.json`、`intent.answers.template.json`、`intent.md`。Agent 逐条向用户问 `I-01…I-09`：3 个外部轨电压、3 组信号高电平（连接器侧 8 网 / 串阻后器件侧 4 网 / 板内控制 IOVDD_EN；支持 `exceptions`/`unknown` 区分例外与不知道）、RC 复位参数、U1/U3 参考供电域；不知道的写 `{"skip": true}`，不得代填。把答案填入 `answers.json` 后再运行同一 `intent` 命令并加 `--answers answers.json`，得到合法 `intent.json`（`_generated` 记录确认摘要、答案摘要、`requirement_origins/section_sources/section_hashes/generated_params_sha256`）。自动派生的上拉标 `origin=observed`（仅现状，不计入已核对分母）；有独立规格/手册要求时写 `requirements.json`（`pullups[{net,rail,min_ohm?,max_ohm?,quote,source}]`，原句必填）并加 `--requirements requirements.json`，这些标 `origin=required`。报告「## 设计要求核对（observed / required）」分别给出已核对独立要求（满足/违规/缺证据）和工程观察；`required=0` 时只能核对现状，不能回答“该有的上拉齐不齐”。v0.24 起草案/答卷/正式意图绑定 `requirements_digest/requirements_snapshot`：合并时省略 `--requirements` 或改动已声明要求会列出差异并拒绝，需重新起草并回答；Netlist Error 时要求项统一为 unverified（保留原计算），旧版自动生成物未改动时迁移为 observed、被改动则提示重新生成。 v0.25 起：正式 `intent.json` 中已绑定要求被删改时 `review` 退出码 2（显式补充另记 `added`，与 `provenance` 分栏）；`--compare-observed` 只执行投影后的 observed 上拉，旧 RC/时序等参数被忽略并列入 `ignored_sections`；`observed` 的阻值/路径变化分别标 `value_changed/path_changed`；R-004 搜索预算用尽报 unverified 而非缺支路/满足。若之后手工添加了 `pullups`/`rails` 条目，`review` 报告「## 意图参数来源」会把它标成「外部补充（手工改动）」，不代表用户确认。

6. 用生成的意图复核：`review … --board-function out/describe/board_function.confirmed.json --params out/intent/intent.json`；报告把「功能假设（已达成一致）」放在覆盖表之前（证据编号 `BF-E-xxx`，与顶层 `E-xxx` 分开），摘要带 `triage` 分栏（明确规格冲突/待验证风险/观察），再给规则发现。未确认就传 `--board-function`、`revised` 携带 `--params`、或用另一个确认文件生成的 intent，都会 `ok:false`（退出码 2）。

## 场景 1：用户问“DRC 过了能不能打样”

**用户**

> 读一下 `tests/fixtures/AD5941-EIS`，这块板 DRC 过了能不能直接打样？有没有隐患？

**Agent（内部动作）**

1. 读取 `SKILL.md`，确认输入是 `.eprj3` 文件夹工程；
2. 运行只读复核：`python scripts/beyond_drc.py review tests/fixtures/AD5941-EIS --out out/review`；
3. 读取 `out/review/report.json` 与 `report.md`，不修改任何工程文件。

**命令输出（摘要）**

```json
{"ok": true, "out": "out/review", "files": ["report.json", "report.md"], "verdict": "review_required", "findings": 4, "unknowns": 5}
```

**Agent 回答（要点）**

- 结论是 `review_required`（P1 1 / P2 1 / INFO 2，发现 4 项，未知项 5 项），不能据此说“可以打样”。
- `F-001 · P1 · R-018 · inferred`：`待验证：网络 DVDD 在铜层疑似未连通`（连通图 5 个连通组：`FB1.1` 孤立、`C6.2/J2.1`、`C7.2/U1.6`、`R3.2/U2.3`、`C1.2/U2.5/U2.6/U3.1`）；因含过孔/覆铜/非轴对齐焊盘近似几何，只给 inferred，需结合 DRC 开路/未布线项复核。
- `F-002 · P2 · R-002 · inferred`：`U2.CT`（TPS3808G33DBVR 延时配置脚）所在焊盘未连接任何网络；这是“待验证”假设，需查手册确认 CT 悬空默认行为，证据 `E-001` 定位到 `位号 U2 / 焊盘 4 / 引脚 CT`。
- `F-003/F-004 · INFO · R-003`：J1 的 CE/RE/WE 与 J2 的 GPIO0/1/2 与 U1 引脚同网直连，且网络内无其他位号；这是观察项，是否构成风险取决于器件类型与接口外露，报告已记入未知项。
- R-001 命中 0（各供电轨均见跨接电容），但容值是否满足手册是未知项，不是“已确认合格”。
- 本次未加 `--drc`，报告把 DRC 状态列为未知项；`next_questions` 会列出未配置规则的参数/手册缺口；需要的话我可以再运行 `review ... --drc` 在临时副本上取 DRC/ERC 结果。

**用户追问**：直接告诉我“能打样”或“不能打样”就行。

**Agent**：报告只能给出规则与已读数据范围内的发现与未知项；不能替代实测、手册核对或签核。建议先核实 `U2.CT` 的手册要求，并补跑 `--drc`。

## 场景 2：超出范围的问题

**用户**

> 顺便帮我算一下供电余量够不够，再判断这些芯片耐压会不会超。

**Agent**

- v0.14 已有 18 条规则：除 4 条拓扑规则与 R-018 铜层开路（仅需工程几何）外，耐压（R-005/006）、反灌（R-007/008）、时序/互锁/RC（R-009/010/011）、TVS/保险丝保护（R-012/013）、电源余量（R-014）、去耦距离/散热过孔/禁布区净空（R-015/016/017）都需要**显式设计意图（`--params`）与/或器件手册事实（`--datasheet`）**；手册事实还须显式标注 `kind`（只有 guaranteed 且条件可核验才可支撑 P0）。
- 没有你提供的工作电压区间、电流预算、引脚方向/手册额定值时，这些规则不会凭空猜测，只会输出未知项；我也不会凭记忆补手册参数或给出“耐压没问题”的结论。请先提供 `intent.json`（格式见 `examples/constraints.example.json`）与 `datasheet_facts.json`（见 `examples/datasheet_facts.example.json`），我再运行 `review --params ... --datasheet ...`。

## 场景 3：上拉检查缺设计意图时先询问

**用户**

> 那帮我看看板子上的上拉有没有问题。

**Agent**

> 上拉规则（R-004）只按你显式声明的设计意图判定，不内置总线规范，也不猜阻值范围。请告诉我：需要上拉的**网络名**、目标**电源轨名**，以及允许的等效阻值范围（Ω）；缺参数时我不会把它当作通过。

**用户**

> 用 `examples/public-case/intent.json`：CS#、RESET# 上拉到 IOVDD，要求 1k–10kΩ；另外 MISO 也应该上拉到 IOVDD。

**Agent（内部动作）**

```bash
python scripts/beyond_drc.py review tests/fixtures/AD5941-EIS \
  --params examples/public-case/intent.json --out out/public-case
```

**命令输出（摘要）**

```json
{"ok": true, "out": "out/public-case", "files": ["report.json", "report.md"], "verdict": "review_required", "findings": 5, "unknowns": 4}
```

**Agent 回答（要点）**

- 新增一条 `F-001 · P1 · R-004 · deterministic`：已声明的上拉网络 `MISO` 未找到连接至 `IOVDD` 的电阻支路（网络成员：`R11.2(2)`、`U1.MISO(18)`）。证据包含该声明 `pullups[2]` 与参数文件摘要。
- `CS#`、`RESET#` 的支路 `R12`、`R13` 均为 10kΩ，落在 1k–10kΩ 内，R-004 不报；注意 R-004 的证据里同时给出电阻 `Value` 与来源（`pcb_instance`/`device_default`/`schematic_instance`），便于核对取的是实例值而非库默认值。
- 其余 4 条为 fixture 基线发现（R-018 DVDD 铜层开路 1 条、R-002 1 条、R-003 2 条），未知项 4 项。
- 若把 `rail` 写成不存在的网络名，CLI 不会误报 P1：网络/轨道不在网表会进入未知项；若参数 JSON 结构非法（如 `min_ohm > max_ohm`），命令返回 `ok:false`、退出码 2，我不会引用上一次报告冒充本次结果。

## 场景 4：脚本失败时不编造结论

**用户**

> 把这个路径乱填一下，再给我一份报告。

**Agent**

- 命令返回 `{"ok": false, "error": "..."}`、退出码 2 时，只原样转述错误并说明未生成报告；不生成带 `E-/F-/U-` 编号的结论，也不复用旧报告。

## 这个实录对应的边界

- 只读：产物只写 `--out`（且拒绝指向工程目录内部）；`--drc` 只在临时副本上打开工程。
- 证据不足：未知项单列为 `U-xxx`，不把“未检查”说成“通过”。
- 不越界：`SKILL.md` 明确列出 18 条规则、所需数据与仍不支持的能力；Agent 不修改 severity 或把 `inferred` 的“待验证”去掉。


## v0.26 两个补充演示

### 只查复位上拉（单项确认，不代表整板）

```bash
python scripts/beyond_drc.py describe tests/fixtures/AD5941-EIS --rule R-004 --net U1.RESET# --out out/item
# 模板只含 3 个相关事实问题（公开板完整流程为 8 问）；确认时只答这 3 问
python scripts/beyond_drc.py confirm out/item/board_function.json --answers item_answers.json --out out/item
python scripts/beyond_drc.py intent tests/fixtures/AD5941-EIS --board-function out/item/board_function.confirmed.json --out out/item_intent
# R-004 无需数值 I-xx；observed 上拉只派生目标网络 RESET#→IOVDD 一条
python scripts/beyond_drc.py review tests/fixtures/AD5941-EIS --board-function out/item/board_function.confirmed.json --params out/item_intent/intent.json --out out/item_review
```

报告标题为「功能假设（局部范围已确认：R-004；不代表整板）」，目标网络连接事实（`U1.RESET#`、R13 10kΩ→IOVDD 等）单列；其余 24 条规则为 `out_of_scope`，不生成结论。用户只说“只查复位上拉”时，不得把该局部确认说成整板功能已确认或整板合格。

### 整板主功能更正（模拟前端标题被误读）

`describe` 若把 RT9013-33GB 供电芯片选作整板标题，用户对 C-01 答 `corrected` 后：

```json
{"question":"C-01","block":"B-01","kind":"board_main_function","target":{"field":"main_function"},
 "value":{"main_function":"模拟信号调理板","devices":["U5","U7","U9"],"note":"U8 仅负责供电"},
 "quote":"这是一块模拟信号调理板，U8 仅负责供电","source":"user"}
```

`correct` 输出 `board_function.corrected.json`：标题与整板块语句改为「模拟信号调理板（用户更正 K-01；关联器件 U5、U7、U9）」，`main_function` 记录主功能/关联器件/原话/证据；`power/interfaces/device_roles` 等事实不变。`answers.corrected.template.json` 只列受影响的 C-01，其余问题在 `carried_over` 中沿用上次确认；用只含 C-01 的答卷 `confirm` 即可（`confirmation.answers` 会自动补齐并标 `carried_over`）。随后可继续 `intent`/`review`，报告展示「整板主功能（用户更正 K-01）」。反馈分压在 `describe` 中列为 `feedback_dividers` 候选（FB/ADJ 上下臂），不自动派生为普通上拉；设定电压在无力学/基准事实时保持未知。

## v0.27 补充演示：自然语言主功能更正直接转成 JSON

用户对整板功能问题（如 `C-01`）答 `corrected` 并说「这是一块模拟信号调理板，U5、U7、U9 负责主功能，U8 仅负责供电」后，`confirm` 得到 `status=revised`。不需要手写 `corrections.json`，直接：

```bash
# 只转 JSON（stdout 的 corrections_doc 即完整文件内容；--out 可存成 corrections.json）
python scripts/beyond_drc.py parse-correction out/describe/board_function.confirmed.json \
  --text "这是一块模拟信号调理板，U5、U7、U9 负责主功能，U8 仅负责供电" --out out/describe/corrections.json

# 或一步解析并应用：生成的绑定 JSON 保存在输出目录 corrections.nl.json
python scripts/beyond_drc.py correct out/describe/board_function.confirmed.json \
  --text "这是一块模拟信号调理板，U5、U7、U9 负责主功能，U8 仅负责供电" --out out/describe/corrected
```

生成的 JSON（`corrections_doc` / `corrections.nl.json` / `--out` 文件同结构）：

```json
{
  "schema_version": "1.0",
  "project": {"digest": "sha256:<当前确认文件 project.digest>"},
  "board_function": {"confirmation_digest": "sha256:<revised 的 confirmation.digest>"},
  "corrections": [{
    "question": "C-01", "block": "B-01", "kind": "board_main_function",
    "target": {"field": "main_function"},
    "value": {"main_function": "模拟信号调理板", "devices": ["U5", "U7", "U9"], "note": "U8 仅负责供电"},
    "quote": "这是一块模拟信号调理板，U5、U7、U9 负责主功能，U8 仅负责供电",
    "source": "user"
  }]
}
```

`--text` 解析出的 `excluded_devices`（如 `["U8"]`）、`note`、`main_function`、`devices`、`unparsed_clauses/warnings` 同时出现在 `parse-correction` payload 与 `correct --text` 的 `nl_parsed` 中。若原话只说「这是一块模拟信号调理板，U8 仅负责供电」，`devices` 保持 `[]`（不推断未提到的器件），`note` 为「U8 仅负责供电」。若原话缺主功能（只写「U8 仅负责供电」）、出现两个不同主功能表述、位号 `U99` 不存在或同一分句混用角色线索，脚本 `ok:false`（退出码 2），不生成/不写 JSON，错误说明缺失或冲突；应让用户用「这是一块X板」「主功能是X」「用于X」等明确句式重述或拆开说明。`correct --text` 成功后仍需对 `board_function.corrected.json` 重新 `confirm`（只答受影响问题），再继续 `intent`/`review`。
