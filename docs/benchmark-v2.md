# v0.11.0 Trust & Soundness：GPT-6.3-Astra 评审与修复对照

- 评审输入：v0.10.0 全量运行时代码、参考文档、示例与公开案例（提示词 `.workbuddy/prompt_skill_eval.md`，输出 `.workbuddy/gpt_skill_eval_v010.md`）。
- 评审结论摘要：v0.10 的主要风险不是“规则数量”，而是判定强度超过事实证明能力——区间跨界被判 P0、证据来自典型值、几何近似被当作精算、参数校验分散、报告把未配置规则算作已执行。
- 本轮不新增第 19 条规则，按 GPT 建议把 v0.11.0 定位为 **Trust & Soundness（可信判定版）**。

## GPT 指出的缺陷与处理状态

| # | GPT 指出的缺陷 | 本轮修复 | 验证 |
|---|---|---|---|
| 1 | `validate_params` 只校验 `pullups`；`signals=[]`、`geometry="bad"` 等会崩溃或静默跳过；逆序区间被自动排序 | 新增 `scripts/bdrc/schema.py` 全量严格校验（14 个参数段 + 顶层未知字段 + 嵌套类型/有限值/区间顺序/枚举/引用格式），CLI 统一 `ok:false` 退出码 2 | `tests/test_v011_trust.py::SchemaTests`（25 组畸形输入 + 4 组 CLI 子进程） |
| 2 | R-006 用 `sig_hi - rail_lo` 直接判 P0；多电源域选最低电压轨；未读取 `supply_pin` | 绑定 `roles.supply_pin/supply_net`；多轨未绑定弃判；计算偏移区间 `[sig_lo-rail_hi, sig_hi-rail_lo]`，下限越界才 P0，跨界 P2 inferred | `RelativeSupplyLimitTests`、`IntervalAndRuleTests` |
| 3 | R-005/006 `_ds_number` 对 dict 取任意 min/max；所有同网无源器件也查耐压导致大量未知 | `_ds_limit(field="max")` 明确上限语义；跳过无源位号；声明但不在网表的网络记未知项 | `AbsMaxVoltageTests`、`test_v011_trust` |
| 4 | R-007 不校验声明 `net` 与 victim 实际网络；P0 文案与公式参数不一致；`{min:-5,max:5}` 取 -5mA 导致 0mA 也报 P0 | 校验网络绑定；P0 文案改用下限计算实际使用的区间端点；注入电流限值取 max(abs(边界))；掉电耐受典型值不豁免 | `test_injection_net_mismatch_is_unknown`、`test_symmetric_injection_limit_magnitude_handles_zero_current` |
| 5 | R-008 BFS 只报第一个可达断电轨；状态拼写错误静默忽略 | BFS 遍历全部可达断电轨并逐一路径报告；非 on/off 状态与未知轨名记未知项 | `test_backfeed_path_reports_all_off_targets`、`test_backfeed_path_bad_state_level_is_unknown` |
| 6 | R-009 示例 `timing["3V3.valid_ms"]` 与 `first:"3V3"` 不匹配，只能弃判 | `_event_timing` 支持 `事件名` / `事件名.valid_ms` / `事件名_ms` / 对象形式；缺 timing 时输出未知项 | `PowerSequenceTests`、`constraints.example.json` 可运行 |
| 7 | R-011 校验写成 `vth[0] >= vstep[0]`，`vth` 上限跨界会 math domain error；`104` 被解析为 104F；电阻另一端只要非地就当阶跃源 | 改为 `vth[1] >= vstep[0]`；电容必须带 SI 前缀（裸数字弃判）；声明了 rails/signals 时要求阶跃源网络在声明中 | `RcResetReleaseTests` |
| 8 | R-012 用更高电流的 Vc 点当作峰值下 Vc 判 P0；VRWM 跨界直接 P1；未确认 TVS 回流端 | 仅同脉冲、同电流（±1e-9）条件点可判 P0；更高电流点记未知项并说明“不能证明越界”；VRWM 下限超限 P1、跨界 P2 inferred；回流端非地/非声明轨记未知项 | `TvsProtectionTests`、`TVS-01/02/03` |
| 9 | R-013 任意跨接器件（含电容、检测 IC）都判旁路；额定电压按区间上限直接 P0 | 仅 0Ω 电阻、电感/磁珠、二极管/MOS 计为直流通路旁路；电容不计；阻值未知或有源器件记未知项；额定电压下限超限 P0、跨界 P2 inferred | `FuseProtectionTests`（新增 4 个反例） |
| 10 | R-014 `complete` 缺省视作 true；接受负电流；不校验源器件/负载位号；`float(dict)` 崩溃 | `complete` 必须显式为 true；负载非负且位号在表中；源器件须有引脚连接该轨；额定电流按区间处理，P0 用上界、降额 P1 确定、不确定区间 P2 inferred | `PowerBudgetTests`、`PWR-01/02/03` |
| 11 | R-015 同名引脚 `next()` 任取；不检查电容另一端接地；证据把网络名当焊盘号、写“实测” | 目标引脚匹配不唯一弃判；要求电容位号且另一端接地；证据改为焊盘号与“离线计算” | `GeometryTests`、`GEO-01/02/03` |
| 12 | R-016 允许角色 `net` 覆盖真实网络；`min_vias` 接受小数；未说明未验证铜连接 | 网络与实际不一致弃判；`min_vias` 必须为非负整数；未知项补充“未验证与焊盘铜层直接相连” | `ThermalViaTests` |
| 13 | R-017 一块覆铜不可解析就让整个禁布区跳过；盲埋孔层跨度未处理 | 不可解析覆铜记未知项但仍检查走线/过孔/器件；指定 `layers` 时非 NORMAL 过孔层跨度未知记未知项并跳过该过孔 | `KeepoutPourBooleanTests` |
| 14 | R-018 缺焊盘几何直接返回空，违反“缺数据记未知”；近似几何开路给 deterministic | 缺几何输出未知项；连通组发现降级为 `P1 inferred`（待验证），证据上限 16→32 并提示用 DRC 开路/未布线项复核 | `CopperOpenRuleTests`、公开案例 |
| 15 | 手册事实无身份约束：`pin` 精确性、条件/单位冲突、典型值当保证值 | `datasheet.py` v2：id 唯一、sha256 64 位十六进制、schema_version 1/2、pin 精确匹配、value/unit/condition/kind 冲突、`kind="typical"` 自动降级 P0→P2 inferred | `DatasheetV2Tests`、`test_typical_kind_cannot_support_p0` |
| 16 | `segment_rect_distance` 漏算矩形边到线段内部距离，可制造假开路；POURED 多外环被并成一个节点；描边折线也被并成一个节点 | 距离改为线段到四条边的 `segment_segment_distance` 最小值；新增 `split_region_rings` 按包含深度拆分独立铜岛并挂接孔洞；描边按折线拆节点 | `CopperGeometrySoundnessTests`（含 GPT 给出的 `[0,1]²` 与 `y=1.1` 反例） |
| 17 | 焊盘只旋转中心不旋转轮廓；NPTH 跨层；重复焊盘号覆盖；缺尺寸默认 0；ARC 固定 15° 误差可达 0.17mm | 焊盘按旋转后轴向包围盒修正宽高；`plated=False` 不通孔跨层并记未知；重复焊盘号/缺失尺寸记未知；ARC 按弦高 ≤0.01mm 自适应采样 | `test_fixture_geometry_pads_extracted`、公开 fixture 实测 `C1` 90° 宽高互换、ARC 解析测试 |
| 18 | 报告无条件写“器件手册参数未纳入本次判定”；U 去重不含 `about`；未配置规则也显示 18/18 已执行 | 规则增加 `configured/status`，覆盖率拆为 configured/evaluated/abstained/not_configured，新增 `missing_inputs`；U 去重键加 `about`；尾注按实际 params/datasheet 生成并记录 sha256 | `ReportContractTests`、公开案例 `expected.json` |
| 19 | 现有评测与能力版本错位，缺少覆盖六类能力 + 铜连通的样本矩阵 | 新增 `tools/benchmark_v2.py`：10 类 × 3（违规/反例/缺事实）=30 个预声明合成样本，输出可落盘 JSON 并声明局限 | `python tools/benchmark_v2.py` → 30/30 |

## benchmark_v2 口径

```bash
python tools/benchmark_v2.py --out out/benchmark_v2.json
```

- 样本由独立手写事实构造（不复用被测规则生成期望值），覆盖：绝对耐压、相对供电偏移、断电钳位注入、反灌路径、上电顺序、TVS、保险丝、电源预算、去耦距离、铜层连通。
- 每类 3 个：违规（期望规则/严重度/通道）、合理反例（期望无 finding）、缺事实（期望无 finding 且产生未知项）。
- 输出统计：`by_kind` 三类通过数、脚本 sha256、`scope_note` 明确声明这是**合成事实矩阵**，不替代真实板 DRC 与独立盲测；真实板证据仍以 `docs/validation-boards.md`、`docs/mutations.md`、`docs/blind-test.md` 为准。
- 局限：几何/铜连通样本仍是内存几何字典，不是第二块可公开的真实 `.eprj3` 工程；ADS1220 准盲测冻结于 v0.5.0，尚未对 v0.11 新规则重做冻结盲测（诚实披露，不宣称统计泛化）。

## 明确未做（按 GPT 建议砍掉或延后）

- 不新增浅层规则；不做任意曲线完整覆铜布尔、全量跨页网络/总线重建、差分阻抗/载流签核、通用 PDF 自动抽取、自动改板、MOS 动态仿真。
- 多层的层叠/负片内电层与盲埋孔层跨度推断延后；当前声明限定为已标定双层正片板，超出范围记未知项。
- 对真实板的第二块公开 fixture（PromptBadge 等）仍受授权与隐私约束，本轮不引入。


## v0.12 补充：工程级基准与独立标定计划

- 新增 `tools/benchmark_project.py` 与 `benchmark/project_manifest_v1.json`：在公开 fixture 上通过完整 CLI 运行 13 个预登记案例（5 违规 / 4 反例 / 4 缺事实），覆盖上拉、时序、去耦距离、禁布区与铜层开路；执行前后校验工程全部文件 SHA256 不变，清单含独立手算表，结果写 `out/benchmark_project/results.json`。
- `tools/benchmark_v2.py` 维持 30 个合成样本；TVS 声明允许值超限按 v0.12 语义改为 P1（选型保证缺口），仍 30/30。
- 独立几何标定副本 CAL-A/CAL-B 的执行流程与能/不能宣称的边界见 `docs/calibration-plan.md`；本轮尚未执行，R-018 与铜层顺序保持 inferred。


## v0.14 评测更新（2026-12-18）

- **严格化评估**：`tools/benchmark_v2.py::evaluate` 现在要求违规 finding 精确匹配预期 severity/channel 且该规则无额外同类 finding；counterexample 必须无 finding 且无动态 unknown（只允许 `residual` 标记的顺序/层跨度残留未知项）；unknown 必须命中预登记文本。`ds()` 合成事实显式 `kind=guaranteed`；`PWR-01` 夹具改为最小合计 160>150 以覆盖确定超载 P0。
- **新增公开重放**：`benchmark/replay_manifest_v1.json` + `tools/benchmark_replay.py`，16 个最小手写事实案例直接加载 `benchmark/datasheet_facts_*.json`（官方公开 PDF 抽取的事实），覆盖 R-005/006/007/009/012/013/014/015/018 的违规（9）、反例（4）、弃判（3），无需任何私有本地工程，实际 16/16 通过。它是语义重放，不是工程级/独立盲测。
- **真实手册基准修订**：`benchmark/real_datasheet_manifest.json` 18 例按 v0.14 语义改为 5 违规 / 5 反例 / 8 弃判（ADS1220 钳位模型 assumed → P1 inferred；TPS7A20 recommended → 预算上界 P1 inferred；MF-USMF005-2 PPTC → R-013 弃判），详见 `docs/v014-review.md`。
- **工程基准修复**：`tools/benchmark_project.py` 修复本地根目录缺失时 `Path("")` 被当作存在目录的 bug；跳过/错误结果带 `kind/reasons`，汇总输出 `registered/executed/passed/failed/skipped`；正例要求匹配集合覆盖该规则全部 finding。
