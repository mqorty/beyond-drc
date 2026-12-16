# 架构与数据流（architecture）

## 一句话

**确定性脚本负责“事实”，规则负责“判定”，模型负责“解释与红队”**，三者产物分开存放、编号互引。

## 为什么以离线解析为主干

`.eprj3` 是文件夹工程：`.esch2`（原理图页）、`.epcb2`（PCB）、`.epan2`（拼板）是**逐行 JSON 记录流**，位号、引脚、网络、坐标都能直接读出来。而 `lceda-pro` 的 `invoke` 需要编辑器窗口在运行（`doctor` 返回 `connected:false` 时不可用）。所以：

- 主干：Python 标准库直接读工程目录 → `facts.json`，无 GUI、无网络、可复现。
- 增强：`lceda-pro` 只用于它不可替代的事——取 DRC/ERC 结果、官方网表/BOM 导出、`format validate`。
- 两者输出都带来源标记；缺失 CLI 时规则照跑，DRC 相关前置条件记为 `U-xxx`。

## 数据流

```
工程目录 .eprj3
   │  解析器（只读）
   ▼
facts/                     # 确定性事实，可哈希
   ├── project.json        # 页/板/版本/文件清单/哈希
   ├── components.json     # 位号、Value、封装、所在页/板、坐标
   ├── pins.json           # 位号-引脚号-引脚名-网络（含 NC）
   ├── nets.json           # 网络 → 连接列表（谁在驱动，未知）
   ├── power_tree.json     # 电源/地网络识别（规则：网络名 + 稳压器拓扑）
   └── geometry.json       # 板框、层、元件坐标、焊盘坐标、过孔
   │
   │  规则引擎（纯函数，吃 facts + 参数表）
   ▼
findings.json  # R-xxx 命中/未命中/unknown，全部可回放
   │
   │  可选：模型解释、验证计划、红队自查
   ▼
report.json / report.md
```

## 实施约束

- Python ≥ 3.10，**仅标准库**（BOM 的 xlsx 读取如确需第三方库再单独讨论，先做 CSV/Markdown 适配）。
- 同一输入 + 同一版本 → 同一输出（排序稳定，不含时间戳以外的随机项；时间戳集中在 meta）。
- 解析器只读；所有写操作限定在 `out/`。
- 记录流有编辑历史：同一元素可能多版本，取**最大 ticket** 为当前状态；过滤历史残留必须有依据，不能凭“看起来像旧数据”。
- 每条规则一个独立文件/函数，输入是 facts 的子集，输出是 finding 或 `unknown`，**不直接读工程文件**。

## 产物布局（目标）

```
out/review/
├── facts/*.json
├── findings.json
├── report.json
├── report.md
└── meta.json      # 版本、输入哈希、命令、模型（若用）
```

## 目录约定

- `scripts/`：解析器、规则、报告生成；入口单一。
- `fixtures/`：只放入库的工程与变异说明；原始工程来源与授权记录在 `fixtures/README.md`。
- `tests/`：可离线运行的单元/集成测试，golden 文件放 `tests/golden/`。
- `docs/`：决策、路线图、进度。

## 待定（OPEN）

- `facts.json` 的字段是否对外承诺稳定 schema：需在首个 fixture 跑通后冻结 v0。
- 拼板（panel）数据是否纳入 V1：倾向 V1 只看单板，拼板信息仅作提示。
