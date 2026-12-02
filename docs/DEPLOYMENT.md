# 部署与运行说明

本项目是命令行批处理程序，不需要数据库、消息队列或常驻 Web 服务。部署目标是一台可访问输入 CSV 和报告目录的主机或 CI runner。

## 运行前提

- Python 3.10 及以上；CI 已覆盖 Python 3.10 和 3.12。
- 对输入 CSV 有读取权限，对 `--output-dir` 的父目录有创建和重命名权限。
- 推荐使用独立虚拟环境，避免与系统 Python 包混用。

## 安装

先按 [uv 官方安装说明](https://docs.astral.sh/uv/getting-started/installation/)安装 uv。随后在仓库根目录执行；项目提交 `uv.lock`，因此开发和部署验收使用锁定同步：

```bash
uv sync --all-extras --locked
```

生产环境若不运行测试，可只安装运行依赖：

```bash
uv sync --locked
```

确认命令已安装：

```bash
uv run sales-pipeline --help
```

## 首次部署验收

提交的 `data/raw/sales_orders.csv` 是可公开使用的演示输入，不包含真实客户资料。以下命令会把报告写入一个独立目录，避免覆盖其他运行产物：

```bash
uv run sales-pipeline data/raw/sales_orders.csv --output-dir reports/demo
uv run python scripts/verify_demo.py --output-dir reports/demo-verified
```

验证脚本会检查 7 个产物及固定业务指标；通过时进程退出码为 `0`。详见 [演示与验证](DEMO.md)。

## 生产运行

```bash
uv run sales-pipeline /srv/sales/incoming/orders.csv \
  --output-dir /srv/sales/reports/current \
  --log-level INFO
```

若任何被拒绝的记录都应阻断下游发布，增加 `--strict`。该模式在发布报告之前即以退出码 `1` 失败，保留原有报告目录不被覆盖；如需保存被拒绝行供排查，需额外指定一个位于报告目录之外的新文件路径：

```bash
uv run sales-pipeline /srv/sales/incoming/orders.csv \
  --output-dir /srv/sales/reports/current \
  --strict \
  --rejected-output /srv/sales/diagnostics/rejected-20261202.csv
```

| 退出码 | 含义 | 建议处理 |
| --- | --- | --- |
| 0 | 处理完成 | 发布或归档本次报告。 |
| 1 | 严格质量门禁或汇总核对失败 | 结合 `--rejected-output`（严格模式）或 `rejected_orders.csv` 与日志排查。 |
| 2 | 输入、模式或命令配置错误 | 修正 CSV 路径、列名或运行参数。 |
| 3 | 报告或诊断导出失败 | 检查输出目录权限、`.sales-pipeline-managed` 托管标记、目录内是否存在未知文件，以及 `--rejected-output` 目标文件是否已存在。 |

## 运维要点

- 输出目录使用“先写入临时目录、再整体替换”的方式，并写入 `.sales-pipeline-managed` 标记；已有非空目录若无该标记或包含未知文件/子目录/符号链接会被拒绝覆盖；同一输出目录应由单一调度任务串行写入。
- 输入文件及 `--rejected-output` 诊断路径均不得位于 `--output-dir` 目录内部。
- 每次运行保存 `pipeline_summary.json`、标准输出/错误日志及原始 CSV 的不可变副本，便于追溯。
- 以绝对路径传入生产输入和输出位置；不要依赖调度器的当前工作目录。
- 运行账号仅需输入目录读权限、报告目录写权限。不要以管理员账号运行。

## 升级与回滚

1. 在隔离环境执行 `uv sync --all-extras --locked`、`uv run python scripts/verify_demo.py` 和完整测试命令。
2. 使用一份生产 CSV 副本输出到新的版本化目录，例如 `/srv/sales/reports/candidate-20260728`。
3. 对比 `pipeline_summary.json`、拒绝记录和聚合报表后，再把调度配置指向新版本。
4. 如需回滚，只将调度配置切回上一个已验证的应用环境和报告目录；原始输入不应被覆盖。
