# 演示数据、结果与可复现验证

## 演示输入

[`data/raw/sales_orders.csv`](../data/raw/sales_orders.csv) 包含 15 条合成订单。它有 7 条有效订单和 8 条刻意构造的质量问题，用来覆盖缺失客户、坏日期、非正数量、负价格、未知状态、重复订单和完全重复行等路径。它不是生产数据。

## 一键复现

完成[安装](DEPLOYMENT.md#安装)后，在仓库根目录运行：

```bash
uv run python scripts/verify_demo.py
```

脚本在临时目录执行完整管道，断言所有稳定指标和 7 个输出文件，并在完成后删除临时报告。若希望查看产物：

```bash
uv run python scripts/verify_demo.py --output-dir reports/demo-verified
```

预期关键结果如下。运行标识、时间戳和耗时是运行时生成的，因此不参与断言。

| 指标 | 预期值 |
| --- | ---: |
| 输入订单 | 15 |
| 有效订单 | 7 |
| 拒绝记录 | 8 |
| 毛收入 | 475.28 |
| 已确认销售收入 | 337.28 |
| 唯一客户数 | 5 |
| 畅销产品 | Notebook Set |
| 最高收入产品 | USB-C Hub |

## 实际运行截图

下图来自提交前针对演示 CSV 的真实命令行运行；每次运行的 `run_id` 与耗时会不同。

![演示管道运行结果](assets/demo-run.svg)

## 完整验证

```bash
uv run ruff check src tests scripts
uv run ruff format --check src tests scripts
uv run pytest --cov=sales_pipeline --cov-report=term-missing --cov-fail-under=85
uv run python scripts/verify_demo.py
```

上述命令分别验证静态质量、格式、单元与集成行为、以及提交演示数据的端到端稳定结果。
