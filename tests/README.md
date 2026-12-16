# 测试说明

## 运行（目标）

```bash
python -m unittest discover -s tests -v
```

- 只用标准库 `unittest`，离线、无 GUI、无网络。
- 输出 schema 校验可后续再加，仍不引入运行期网络依赖。

## 约定

- 测试分两类：单元测试（解析器/单条规则，输入为 `tests/data/` 的小样本）、集成测试（对 `fixtures/` 的整板跑并比对 golden）。
- `tests/golden/` 存期望报告；golden 变更必须在 commit message 说明原因。
- 每条规则至少两条用例：**正例**（应产出 finding）与**负例**（不应产出，防误报）；缺数据的路径要有 `unknown` 用例。
- 测试不得写回 `fixtures/`；产物写临时目录。
- 每个 fixture 入库存基线后，先加一条“解析不崩、计数正确”的冒烟测试。

## 现状

尚未实现任何测试。W1 目标：≥3 条通过（解析冒烟 + 1 条规则正/负例 + 报告结构）。
