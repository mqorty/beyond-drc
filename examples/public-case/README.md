# 公开复现案例：AD5941-EIS + 上拉声明

本目录是一个完全公开、可离线复现的复核案例，完全由公开 fixture
（仓库中位于 `tests/fixtures/AD5941-EIS`，项目负责人自有工程，已授权公开；发布 ZIP 中随案例位于 `examples/public-case/AD5941-EIS`）与一份设计意图参数组成。`reproduce.py` 会自动定位这两处路径。

## 文件

| 文件 | 说明 |
| :--- | :--- |
| `intent.json` | `--params` 设计意图：声明 `CS#`、`RESET#` 上拉至 `IOVDD`（1k–10kΩ），并声明 `MISO` 上拉至 `IOVDD`（未给范围） |
| `expected.json` | 期望的稳定输出（verdict、计数、每条规则发现/未知、finding 摘要） |
| `report.sample.md` | 一次真实运行的报告样例（`generated_at` 会随运行变化） |
| `reproduce.py` | 运行命令并与 `expected.json` 比对（仅标准库） |

## 复现

在仓库根目录执行：

```bash
python examples/public-case/reproduce.py
```

等价手工命令：

```bash
python scripts/beyond_drc.py review tests/fixtures/AD5941-EIS \
  --params examples/public-case/intent.json --out out/public-case
```

## 预期结果（v0.10.0）

- `verdict = review_required`；`P0 0 / P1 2 / P2 1 / INFO 2`，发现 5 项，未知项 4 项。
- 核心是 **R-004 P1**：声明上拉的 `MISO` 网络（成员 `R11.2(2)`、`U1.MISO(18)`）没有连接至 `IOVDD` 的电阻支路。
  证据除网络成员外，还包含 `pullups[2]` 声明摘要与参数文件 sha256 前缀。
- `CS#`、`RESET#` 的电阻支路（`R12`、`R13` 均 10kΩ）在声明的 1k–10kΩ 范围内，不产生 R-004 发现。
- 另外 4 条是 fixture 的基线结果：R-018 P1（`DVDD` 网络在铜层分成 5 个连通组，`FB1.1` 等孤立）、R-002 P2（`U2.CT` 孤立，inferred，待查手册）与 2 条 R-003 INFO（J1、J2 与 U1 的直连观察）。
- 未知项：R-001 去耦容值要求、R-002 手册默认行为、R-003 器件类型/绝对最大额定、以及未传 `--drc` 的 DRC 状态。

## 说明

- 该案例用于演示规则、证据编号、参数声明与未知项处理，不依赖本机 `lceda-pro`；v0.10 的参数/手册驱动规则（R-005~R-017）在未提供对应 params 段时不适用；R-018 铜层连通规则仅依赖工程几何，故本案例为 5 条发现。
- 需要 DRC/ERC 证据时追加 `--drc`；本 fixture 的 PCB DRC 有 120 条违规，只作解析与规则回归样本，不作“DRC 全绿”基线（DRC 全绿变异证据见 `docs/mutations.md` 与 `docs/blind-test.md`）。
- 参数文件若格式非法（如 `pullups` 非数组、`min_ohm > max_ohm`），CLI 返回 `ok:false` 与退出码 2。
