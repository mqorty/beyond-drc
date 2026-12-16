# 变异基准记录（DRC/ERC 全绿但规则应命中）

目的：证明 beyond-drc 能在 **PCB DRC 0 违规、原理图 ERC 0 error** 的板上，
对规则定义的设计问题给出可定位的发现；同时用合理反例确认不误报。

基线板：`#3 f103c8t6`（25 元件、单页、DRC 0/0）、辅助 `#5 ADS1220`（62 元件）、`#6 OPA365 前端`（37 元件）。
三块均为 OSHWHub 开源工程，按协议只在本机做验证，不入公开仓库；见 `docs/validation-boards.md`。

口径：
- `DRC 全绿` = `report.json.summary.drc.all_green=true`：PCB 全部 `passed` 且违规 0，原理图 `error/fatalError=0`。
- 原理图 `warn` 单独列在 `meta.external.drc.sch[].counts.warn`，不阻断，但下文逐条披露。
- 所有变异在**副本**上进行，源工程只读；每次变异由 `lceda-pro` 无头会话完成，
  再用 `importChanges` 同步原理图到 PCB，必要时做 PCB 走线网络修复与重新铺铜，最后 `save()`。
- 复核命令：`python scripts/beyond_drc.py review <变异副本> [--params ...] --drc --out out/bench/<id>`。

## 工具链

| 工具 | 作用 |
| :--- | :--- |
| `tools/mutate_project.py` | 统一变异器：读 JSON 规格，复制工程后在无头会话中执行 `set_value` / `delete_component` / `disconnect_pin` / `short_and_delete`；可选 `pcb_ops`（删走线/过孔、重命名走线网络、补走线、重建覆铜）；写 `mutation.json`（含改动文件前后 sha256） |
| `tools/apply_import_changes.py` | 对副本执行 `pcb_Document.importChanges(undefined, true)` + `save()`，把原理图变更同步到 PCB |
| `tools/mutate_sch_value.py` | 早期单一功能工具（改元件 Value）；保留可用，新变异统一用 `mutate_project.py` |

示例：

```bash
python tools/mutate_project.py out/mutations/specs/D-003.json
python scripts/beyond_drc.py review out/mutations/D-003-f103-c8-missing --params out/mutations/params_nrst.json --drc --out out/bench/D-003
```

统一设计意图参数（f103 变异均使用）：`{"pullups":[{"net":"$1N16","rail":"+3.3V","min_ohm":1000,"max_ohm":10000}]}`。

## 结果总览

### 6 个目标缺陷变异（6/6 产生预期输出，均 DRC 全绿）

| ID | 规则 / 失效类 | 基线板 | 变异（一处设计改动） | DRC PCB / ERC error / warn | 规则输出 | verdict |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| D-001 | R-004 FC-I04 | f103c8t6 | `R2`（NRST 上拉）`10k → 100k` | 0 违规 / 0 error / 0 warn | 新增 1 条 **P2**：等效 100kΩ 超出 `[1kΩ, 10kΩ]` | `review_required` |
| D-002 | R-004 FC-I04 | f103c8t6 | 删除 `R2`（上拉支路） | 0 违规 / 0 error / 0 warn | 新增 1 条 **P1**：$1N16 无至 +3.3V 的电阻支路 | `review_required` |
| D-003 | R-001 FC-P05 | f103c8t6 | 删除 `C8`（+5V 唯一对地电容 10uF） | 0 违规 / 0 error / 0 warn | 新增 1 条 **P2**：+5V 上未见跨接至地的电容 | `review_required` |
| D-004 | R-002 FC-P03 | f103c8t6 | 断开 `U1.BOOT0` 引脚走线（并清理悬空走线/过孔） | 0 违规 / 0 error / 1 warn (`CHECKFLOATPIN`) | 新增 1 条 **P2（inferred）**：U1.BOOT0 焊盘未连接网络 | `review_required` |
| D-005 | R-003 FC-I07 | f103c8t6 | 短接并删除 `R4`（USB 33Ω 串阻）、删除 `R6`（USB 1k 上拉），同步后重命名 PA11 侧走线并补桥接走线、重铺铜 | 0 违规 / 0 error / 2 warn (`SHOWDANDLING`,`ONENETNAME`) | 新增 `J1` 1 条 **INFO**：J1.3→U1.PA11 直连；`J2` 直连脚数 14→15 | `no_finding_within_scope`（INFO-only） |
| D-006 | R-001 FC-P05 | ADS1220 | 删除 `C11`、`C20`（AVDD 两颗 100nF 对地电容） | 0 违规 / 0 error / 222 warn（基线 224） | 新增 1 条 **P2**：AVDD 上未见跨接至地的电容 | `review_required` |

说明：
- D-001~D-003、D-006 的 DRC 与基线一致（0 违规 / 0 error；D-006 的 warn 由基线 224 变为 222），规则从 0 → 1。
- D-004 的 ERC 对悬空引脚给出 1 条 `warn`（`CHECKFLOATPIN`），未阻断；R-002 仍按 `inferred` 给出“待验证”结论、
  位号/焊盘/网络与核实路径。
- D-005 的 R-003 是观察类（INFO），因此 verdict 仍为 `no_finding_within_scope`，检出体现为新出现的连接器 J1 条目；
  为保持 PCB DRC 0 违规，变异规格中包含把原 `USB_P` 8 条走线 + 1 个过孔改属 `PA11`、在 R4 两焊盘间补一段 PA11 走线
  （`2625,-3607.7 → 2625,-3548.7`，宽 10）并 `rebuildAllCopperRegions()`；ERC 因此留下 2 条 dangling/同名网络 warn。
- D-006 的基线 ADS1220 本身有 224 条原理图 warn（旧式记录导出遗留），删两颗电容后为 222 条；PCB 0 违规、ERC 0 error。

### 6 个合理反例（0/6 误报 P0/P1/P2）

| ID | 基线板 | 合理改动 | DRC | 规则输出 | verdict |
| :--- | :--- | :--- | :--- | :--- | :--- |
| N-001 | f103c8t6 | 不改动，仅声明 R2 上拉范围（R2=10k 在 `[1kΩ, 10kΩ]` 内） | 0/0/0 | R-004 0；仅基线 3 条 R-003 INFO | `no_finding_within_scope` |
| N-002 | f103c8t6 | `R2` `10k → 1k`（落在声明下边界，闭区间） | 0/0/0 | R-004 0；3 条 INFO | `no_finding_within_scope` |
| N-003 | f103c8t6 | `R1`（BOOT0 下拉）`10K → 4.7k`（合理 strap 阻值，不当作悬空） | 0/0/0 | R-002 0；3 条 INFO | `no_finding_within_scope` |
| N-004 | f103c8t6 | `R4`（USB 串阻）`33R → 22R`（连接器仍经串阻接 IC） | 0/0/0 | J1 不产生 R-003；仅 J2/J3/J4 3 条 INFO | `no_finding_within_scope` |
| N-005 | f103c8t6 | 删除 `C4/C5/C6/C7` 四颗 100nF，仅保留 `C9` 10uF 给 +3.3V 去耦 | 0/0/0 | R-001 0（仍有一颗跨接电容，不因数量/小容值缺失误报）；3 条 INFO | `no_finding_within_scope` |
| N-006 | OPA365 前端 | `R1` `1kΩ → 2.2kΩ`（模拟信号链阻值调整） | 0 违规 / 0 error / 1 warn（基线 `ATTRMATCHCODE`） | 0 条发现 | `no_finding_within_scope` |

### 3 块原板对照

| 原板 | DRC | 规则输出 | verdict |
| :--- | :--- | :--- | :--- |
| f103c8t6（无参数） | 0 违规 / 0 error / 0 warn | 3 条 R-003 INFO（J2/J3/J4 排针/SWD 直连） | `no_finding_within_scope` |
| ADS1220 | 0 违规 / 0 error / 224 warn | 1 条 R-003 INFO（CN1.5→U1.DOUT/DRDY#） | `no_finding_within_scope` |
| OPA365 前端 | 0 违规 / 0 error / 1 warn | 0 条发现 | `no_finding_within_scope` |

## 逐条证据与哈希

下表的哈希为 `mutation.json.changed_files` 中每个改动文件的 sha256 前 12 位。
原板基准哈希：f103c8t6 `f103c8t6.eprj3=c922a3617b1d`、`pcb/PCB1.epcb2=32c4b348bbdf`、
`sch/f103c8t6/f103c8t6.esch2=0f3efdff3056`；ADS1220 `ADS1220模块 24位ADC SPI.eprj3=b856a5d9b0dc`；
OPA365 `ADC前端信号调理-双极性信号转单端直流抬升_放大电路.eprj3=a464c0df9538`。

| ID | eprj3 | PCB | 原理图 | 关键发现（`id · severity · rule`） |
| :--- | :--- | :--- | :--- | :--- |
| D-001 | `94bcaff2c405` | `f07d38019b9a` | `469dd4165dde` | F-001 · P2 · R-004（上拉 100kΩ 越界） |
| D-002 | `43d4bb25fc4a` | `9bc9f81ad4f9` | `e648b19b6d25` | F-001 · P1 · R-004（缺失上拉支路） |
| D-003 | `b278e81a60b9` | `c48f31a7e7b6` | `f6416853c7df` | F-001 · P2 · R-001（+5V 无对地电容） |
| D-004 | `2223a6bf57c3` | `4bb73579c073` | `19685ac7dcf3` | F-001 · P2 · R-002（U1.BOOT0 悬空） |
| D-005 | `85f8f3a15ae1` | `46643dd09ad5` | `ee0edeb4210e` | R-003 新增 J1；J2 直连脚 14→15 |
| D-006 | `5c6a153b1071` | `22994e44e6f9` | `74e490c436e1` | F-001 · P2 · R-001（AVDD 无对地电容） |
| N-001 | 未改动 | 未改动 | 未改动 | 仅基线 R-003 INFO×3 |
| N-002 | `bb1252033509` | `04b2bd8c6b40` | `91f57219d5fc` | R-004 0 |
| N-003 | `e2ebf2c2da73` | `d11895b48607` | `39898f8366a4` | R-002 0 |
| N-004 | `e50df470cd0c` | `9f3415d794e5` | `da8b2f64874b` | J1 不触发 R-003 |
| N-005 | `66092797aca1` | `b7d0639a43ba` | `0c46a449b57f` | R-001 0 |
| N-006 | `d0b1c45e5d8d` | `e7a790e2d034` | `1f91283af7ee` | 0 条发现 |

各案例的完整报告位于 `out/bench/<ID>/report.json|md`（`out/` 不入库，可用上表命令与哈希复跑核对）。

## 结论与边界

- 6 个目标变异均产生预期输出：其中 5 个使 verdict 由 `no_finding_within_scope` 翻转为 `review_required`（D-001/2/3/4/6），
  D-005 以 INFO 形式新增检出（R-003 语义即观察项，不改变 verdict）；不把它们统称为“6/6 缺陷检出”。
- 6 个合理反例均未新增 P0/P1/P2；f103 的 3 条基线 INFO 保持不变，说明改动本身没有引入误报。
  N-005 仅证明规则边界（仍有跨接电容时不因小容值数量下降误报），不证明删掉四颗 100nF 的设计合理。
- 边界披露：R-002 的变异同时被 ERC 以 warn 提示（`CHECKFLOATPIN`），规则的增量是分类语义、影响说明与核实路径；
  R-003 只输出 INFO，不改变 verdict；D-005 为保持 PCB DRC 全绿做了走线网络重命名/补线/重铺铜，属变异工艺而非设计改动。
- 盲测已完成：对 ADS1220 在冻结规则（`rules.py` sha256 `da3b0f40…`）下完成原板与 4 个预登记隐藏样本的盲测，
  检出 2/2 缺陷、0/2 误报、缺参数时 1 例弃判；详见 `docs/blind-test.md`。
