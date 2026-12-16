# 变异基准记录（DRC 全绿但有问题）

目的：证明 beyond-drc 能在 **DRC/ERC 全绿** 的板上抓出规则定义的问题，而不是复述 DRC；同时用合理对照确认不误报。
基线板：#3 f103c8t6（25 元件，单页，PCB DRC 0 违规，原理图 DRC 0 error / 0 warn）。外部板仅本地使用，不随仓库分发。

## 工具链

```bash
# 1) 复制工程并改一处原理图/PCB 元件 Value（只动属性，不改连线）
python tools/mutate_sch_value.py "<源工程目录>" out/mutations/M-xxx --designator R2 --value 100k
# 2) 无头会话执行 importChanges，把原理图变更同步到 PCB 并保存（同步后 DRC 才不会报 Netlist Error）
python tools/apply_import_changes.py out/mutations/M-xxx
# 3) 带设计意图参数 + DRC 复核
python scripts/beyond_drc.py review out/mutations/M-xxx --params out/mutations/params_nrst.json --drc --out out/mutations/M-xxx-review
```

说明：只改原理图的 Value 而不同步 PCB，会在 PCB DRC 产生 1 条 `Import Changes / Netlist Error`（实测）；因此变异流程固定包含第 2 步。

## 已执行

### M-001 · FC-I04 上拉阻值过大（R-004 P2）

- 目标规则：`R-004`（FC-I04），声明上拉 `{"pullups":[{"net":"$1N16","rail":"+3.3V","min_ohm":1000,"max_ohm":10000}]}`
- 变异：`R2`（NRST 上拉到 +3.3V）`Value`：`10k` → `100k`（原理图 1 行 + PCB 实例属性 1 处，`importChanges` 同步）
- 文件哈希（sha256 前 12 位）：
  - `sch/f103c8t6/f103c8t6.esch2`：原 `0f3efdff3056` → 变 `ea792f59ccf4`
  - `pcb/PCB1.epcb2`：原 `32c4b348bbdf` → 变 `05074d7f5318`
- 结果对照：

| 项 | 基线（无变异） | 变异 M-001 |
|---|---|---|
| PCB DRC | passed，违规 0 | passed，违规 0 |
| 原理图 DRC | error 0，warn 0 | error 0，warn 0 |
| `summary.drc.all_green` | true | **true** |
| R-004 命中 | 0 | **1 条 P2**：`上拉网络 $1N16 至 +3.3V 的等效阻值 100kΩ 超出声明范围 [1kΩ, 10kΩ]（支路：R2=100k）` |
| verdict | `no_finding_within_scope` | `review_required` |

结论：同一条板、同一组参数，仅一处上拉取值变化，在 DRC/ERC 全绿不变的前提下 R-004 从 0 → 1，verdict 翻转。

### N-001 · 合理对照（声明范围内上拉）

- 同一基线板 + 同一 `pullups` 声明（R2 = 10kΩ 落在 1k–10kΩ 内），DRC/ERC 全绿。
- R-004 命中 0，verdict `no_finding_within_scope`；板上 `J2`/`J3`/`J4` 排针的 3 条 `INFO` 观察保留，不触发 `review_required`。
- 说明：规则按声明范围判定，不把合理的上拉值误报为缺陷。

## 待补（W4 目标：6 缺陷变异 + 6 合理反例 + 3 块原板）

| 方向 | 计划 |
|---|---|
| R-001 缺过去耦 | 在 #6 OPA365 或 #3 上去掉某供电轨的全部对地电容并同步 → R-001 P2 |
| R-002 控制脚悬空 | 断开 EN/BOOT 类控制脚网络并同步 → R-002 P2（inferred） |
| R-003 接口直连 | 去掉排针/连接器与 IC 之间的串联电阻并同步 → R-003 INFO 变化 |
| R-004 缺失支路 | 去除上拉支路并同步 → R-004 P1 |
| 合理反例 | 状态输出悬空（PG/PGOOD）、串联电阻后端、`VREF*` 引脚不按供电脚判定等 |
| 盲测板 | 冻结规则后对 #5 ADS1220 跑一遍：检出 / 误报 / 弃判 三类分别统计 |
