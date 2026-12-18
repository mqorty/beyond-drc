# Agent 交互实录示例

> 目的：展示宿主 Agent 拿到 beyond-drc 后“怎么问、怎么调用、怎么解释、什么时候拒绝判断”的完整链路。
> 下列命令与摘要取自 v0.14.0 对公开 fixture 的真实运行格式（报告 schema 1.1；`generated_at` 与实际计数随输入/参数变化）；报告中的 `generated_at` 会随运行变化。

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
