# v0.14.0 Soundness & Reproducibility：GPT-6.3-Astra 评审与修复对照

- 评审输入：v0.13.0 全量运行时代码、文档、真实手册事实与基准清单（`.workbuddy/prompt_v014.md`，输出 `.workbuddy/gpt_v014_plan.md`）。
- 评审核心结论：v0.13 的最主要风险是**部分手册事实被赋予了原文没有的保证性质**（ADS1220 0.3V 导通边界当 Vf 上限 → 确定 45mA P0；TPS7A20 300mA 推荐值当全条件保证 → 确定超载 P0；PPTC Imax 当熔断器分断能力），并且 benchmark 把这些错误预期固化为满分；其次才是只读守卫缺口、标定自证和 Agent 可用性。
- 本轮定位：**不新增第 19 条规则**，按 GPT 排序完成五组修复。

## 评审问题与处理

| # | GPT 指出的缺陷 | v0.14 修复 | 验收 |
|---|---|---|---|
| 1 | `datasheet.py` 缺少 kind 自动当 `guaranteed`；`typical` 之外无 recommended/assumed；条件不参与判定；1 vs 1.0 误冲突 | schema 3 强制显式 kind；缺失→`unspecified`；值域/单位/区间/NaN 严格校验；`_fact_blockers` 要求 `guaranteed` 且无可核验之外的 condition；`_canon` 归一 1/1.0 | `DatasheetStrengthTests` 5 项 |
| 2 | ADS1220 ESD 0.3V 是“不导通边界”不是保证 Vf，R-007 45mA 下限 P0 错误 | 事实 `DS-ADS-004` 改 `kind=assumed`；R-007 对非保证钳位只输出 P1 inferred“钳位模型假设”，不再称“下限” | `test_assumed_clamp_model_is_inferred_not_p0`；真实基准 RD-INJ-01 修订为 P1 inferred |
| 3 | TPS7A20 300mA 是 Recommended Operating Conditions，不是全条件保证；R-014 未累计最小合计 | 事实 `DS-ADS-007` 改 `kind=recommended`；R-014 区分最小/最大合计：最小>额定才 P0，仅上界超→P1 inferred 保证缺口；推荐值 P0→P1 inferred | `test_r014_upper_bound_is_gap_and_min_is_certain`、`test_recommended_and_assumed_facts_downgrade_p0` |
| 4 | MF-USMF005-2 是自恢复 PPTC，Imax 不应命名 `fuse.breaking_capacity` | 事实改为 `ptc.max_fault_current`/`ptc.rated_voltage`；R-013 识别 PPTC 直接弃判并说明模型不适用 | 真实基准 RD-FUSE-01/02/03 全部 unknown；`test_r013_ptc_is_not_fuse...` |
| 5 | 只读契约被 `template_facts.py` 打破；工具与输出符号链接未统一防护；CLI 过晚检查 out | 新增 `io_guard.py::ensure_output_safe`，CLI/模板/基准/标定/派生工具共用；CLI 在解析/DRC/规则前校验 out；拒绝符号链接与回指工程 | `test_output_guard_rejects_project_inside...` |
| 6 | schema `timing` 逆序或只给 `min_ms` 可通过；嵌套拼写错误静默；未确认模板可当参数 | `_check_keys` 拒绝嵌套未知字段；timing 成对/互斥校验；`_status=unconfirmed_template` 被 validate 拒绝 | `test_schema_rejects_inverted_timing...` |
| 7 | 多页缺页/Value 冲突未入门控；R-006 `supply_by_pad` 指向未连接轨可造 P0；重名引脚取第一个 | `eprj3` 统计 `sheets_declared/parsed/missing`；run_rules 输出 project 未知项；R-004/R-011 冲突器件弃判；R-006 校验参考轨实际连接；`_find_pin` 仅唯一匹配 | `test_r006_supply_by_pad_must_connect_to_rail`、`test_duplicate_pin_names...`、`test_dnp_cap_and_value_conflicts` |
| 8 | R-013 额定/分断按标量 min 直接 P0，区间交叉语义错 | `_ds_rating_interval` 返回 `[lo,hi]`；下限超上限 P0，区间交叉 P2/P1 inferred | `test_r013...range_rating_crosses`；`test_rated_voltage_interval_crossing_is_inferred` |
| 9 | R-014 只查位号存在不查供电关系；负载经磁珠/电感下游被拒 | 负载须在 `rail` 的直流通路域（直接连接，或经 ≤1Ω 电阻/电感/磁珠单跳/多跳 DC 域） | `test_r014_rejects_load_not_on_rail_but_follows_series_bead` |
| 10 | R-010 桥接电阻不检查极性；R-011 无容差默认 0 不列 U；R-012 回流非地仍继续判定；R-008 措辞暗示实际导通 | 桥接按 active level 检查；R-011 缺容差列未知项但保留标称估算；R-012 回流非地直接弃判；R-008 改“方向可达≠实际导通” | R-010/R-011/R-012 新测试；`tests/test_p1_rules.py` |
| 11 | 缺坐标/宽高默认 0 造几何；shape=None 未算近似；未解析图元不阻断 `exact_simple`；POUR 层漏记；R-016/R-017 轴向包围盒假阴/假阳 | geometry 记录 `unparsed_primitives`/`incomplete_pads`、跳过缺坐标几何、POUR 层入 `layers_seen`；copper 将未解析图元记未知并使 `exact_simple=false`；R-016 用旋转标称轮廓；R-017 旋转矩形 SAT、非矩形仅包围盒降 P2 inferred | `test_copper_exact_simple_requires_complete_geometry`、`test_r017_rotated_pad_exact_vs_bbox_only` |
| 12 | DRC 期望页数来自编辑器自报；完整列表长度不校验；Netlist 门控误伤 R-009 且忽略 INFO | expected 取自 `.eprj3` 索引；`allViolations/violationsComplete` 校验；门控排除 R-009，INFO 保留 INFO 改 channel | `test_netlist_gate_keeps_r009_and_marks_info`、`tests/test_report.py` |
| 13 | `benchmark_project.resolve_project` 本地缺失返回 `Path("")`（当前目录存在）不 skip；错误缺 kind；汇总无 executed/skipped | 返回 `None`；跳过/错误结果带 kind/reasons；summary 含 registered/executed/passed/failed/skipped；输出目录过守卫 | `test_benchmark_project_resolution_and_public_replay` |
| 14 | benchmark_v2 反例允许整条规则未知也通过；benchmark_project 正例不拒绝额外误报 | 评估要求违规无额外同类；反例要求无 finding 且无动态 unknown（仅允许 residual）；项目基准正例要求匹配集与 findings 等长 | `tools/benchmark_v2.py` 30/30；`tools/benchmark_project.py` 18/18（5 违规/5 反例/8 弃判）；`benchmark_replay.py` 16/16 |
| 15 | 本地 18 例依赖私有工程，外部无法复现 | 新增 `benchmark/replay_manifest_v1.json` + `tools/benchmark_replay.py`：16 个公开最小事实重放（使用公开官方手册 JSON，无需本地工程）；本地工程缺失正常 `skipped` 并在汇总单列 | 重放 16/16；`test_public_replay` |
| 16 | CAL-B/C 仅总数差分；CAL-D 同值即通过；原始 fixture 哈希未纳入最终 ok | DRC 用 `all_violations=True` 完整签名多重集差分；恢复后签名集合等于基线；CAL-D 固定真值 33/1/0/54；最终 ok 要求 fixture 哈希不变 | 标定结果见 `docs/calibration-result.md` |
| 17 | 报告指纹仍含路径/数组下标；缺 next_questions、target/reason_code；R-016 等状态语义粗糙 | schema 1.1；`_stable_tokens` 结构身份指纹；`next_questions`、`missing_inputs` 全字段、unknown `target/field/reason_code`；仅动态未知为 abstained，固定/残留未知为 evaluated_with_unknowns | `test_report_schema_fingerprint_reason_codes_and_questions`、`tests/test_v012_evidence.py` |

## 已知基准分数变化（诚实披露）

- 真实手册基准 `benchmark/real_datasheet_manifest.json` 仍为 18 个预登记案例，但按 v0.14 语义修订预期：**5 违规 / 5 反例 / 8 弃判**（原 6/6/6）。`RD-INJ-01` 从“P0”改为 P1 inferred 模型假设；`RD-PWR-01` 从 P0 改为 P1 inferred 预算保证缺口；`RD-FUSE-01/02/03` 全部改为 unknown（PPTC 不适用）。不为保持满分保留错误语义。
- `benchmark_v2` 仍 30 例，修正 `PWR-01` 夹具为最小合计超额定（160>150）以测试确定 P0；其余 29 例按新语义复核。
- 本地工程缺失时 `benchmark_project` 明确输出 `registered / executed / skipped`，不再崩溃或假执行。

## 明确砍掉/延后

不新增浅层规则；不做完整旋转异形焊盘布尔/多层负片/跨页总线/通用 PDF 提取/浪涌传播仿真/自动改板；不承诺工程级 18 例可外部直接复现（以公开重放 16 例 + 公开 fixture CLI 13 例作为外部可复现证据）。
