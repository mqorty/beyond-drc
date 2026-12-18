# CAL-A/B/C/D 独立标定结果（v0.14.0，2026-12-18）

工具：`tools/calibration.py --out out/calibration`（本机 `lceda-pro` 4.1.128 无头会话，仅在 `out/calibration/` 的公开 fixture 副本上操作；原始 `tests/fixtures/AD5941-EIS` 文件哈希在运行前后一致，`fixture_unchanged=true`，sha256 前缀 `d60f21dda6890fde…`）。
结果：**28/28 项检查通过**（CAL-A 6 + CAL-B 10 + CAL-C 6 + CAL-D 6），产物在本地 `out/calibration/`（不入库）。

## CAL-A：坐标、距离、净空与只读（6/6）

| 检查 | 结果 | 证据 |
|---|---|---|
| CAL-A-01 编辑器线段坐标 = 离线 geometry | 通过 | `HOST_MISO L1 (5.573,-11.6164)→(8.8639,-11.6164)` mm，宽 0.254mm；编辑器回读与 `geometry.json` ≤0.003mm 一致 |
| CAL-A-02 编辑器过孔数 = 离线过孔数 | 通过 | 104 = 104 |
| CAL-A-03 去耦距离手算真值 | 通过 | `C1.2 (17.145,-20.890)` → `U2.6 (15.4939,-20.861)` 手算 `sqrt(1.6511²+0.029²)=1.651mm`，离线 1.6514mm |
| CAL-A-04 覆盖走线的禁布区冲突 | 通过 | bbox `[7.0,-11.6,8.0,-11.0]` 命中 1 条 |
| CAL-A-05 圆角近失不误报 | 通过 | 线端点到禁布区角点 `sqrt(0.1²+0.1²)=0.1414mm` > 线半宽 0.127mm；bbox `[8.9639,-11.5164,9.8639,-10.6164]` 命中 0、未知 0 |
| CAL-A-06 标定期间副本文件不变 | 通过 | 前后哈希一致 |

## CAL-B：删线/恢复，R-018 + 完整违规列表差分（10/10）

DRC 使用 `all_violations=True` 导出完整违规列表，以 `(errorType, ruleName, obj1Type, obj1, obj2Type, obj2)` 多重集做差分，不再只比较总数。

| 检查 | 结果 |
|---|---|
| 基线 DRC（副本） | PCB 120 违规，`complete=true`，`passed=false`（真实失败不被误判为取证不完整） |
| 编辑器删除 `HOST_MISO` 长线段并保存 | `deleted=true, saved=true, remainingAfter=1`，回读仅剩 `de5b66c6e9d44aa8` |
| R-018 删线后 | 命中 `HOST_MISO` 2 个连通组（J2.6 / R11.1）；无过孔/覆铜/近似焊盘/未知项 → `P1 deterministic`（CAL-B 标定） |
| DRC 差分 | 120 → 122；**新增 2 条违规签名**（`new_signature_count=2`）；恢复后签名多重集与基线完全一致（`signatures_match=true`） |
| 恢复线段并保存 | 新图元 `5fd48a66aaac03fd`，回读 2 条线段 |
| 恢复后 R-018 | 不再命中且无相关未知项 |

## CAL-C：删桥接过孔（6/6）

| 检查 | 结果 |
|---|---|
| 删除 `RESET#` 桥接过孔 `0abdae15b89b868f` (17.145,-12.8579mm) 并保存 | 回读该网络仅剩 1 个过孔 `804b16e62f5ec3bf` |
| R-018 | `RESET#` 2 个连通组（C19.2/R13.1/U1.22 与 J2.7），因网络含过孔保持 **P1 inferred** |
| DRC 差分 | 120 → 122；新增 2 条违规签名 |

## CAL-D：覆铜重建往返（6/6，固定真值）

| 检查 | 期望 | 重建前 | 重建后 |
|---|---|---|---|
| 编辑器 `rebuildAllCopperRegions()` 并保存 | 成功 | — | `rebuilt=true, saved=true` |
| GND 焊盘数 | 33 | 33 | 33 |
| GND 连通组数 | 1 | 1 | 1 |
| GND 相关未知项 | 0 | 0 | 0 |
| POURED 解析 fill 数 | 54 | 54 | 54（2 条 POUR 记录） |
| 原始 fixture 哈希 | 不变 | — | 一致 |

## 结论与可信度分级

- R-018 按几何完整性分级：无过孔/覆铜/近似焊盘、无未解析图元/未知项且几何完整的简单路径给 `P1 deterministic`（CAL-B）；含过孔、覆铜、非轴对齐焊盘、缺失几何或未解析图元为 `inferred` 或未知项（公开 fixture `DVDD` 仍为 P1 inferred，5 个连通组）。
- 独立真值来自编辑器坐标回读、手算表、完整违规签名差分与固定期望计数，不由 `geometry.py`/`copper.py` 自证。
- 仍保持 inferred/U：R-012/R-013 的覆铜/T 分支入口顺序、多层/负片/盲埋孔层跨度、非矩形焊盘真实轮廓；`--drc-all-violations` 已验证长度与 `totalCount` 一致。
