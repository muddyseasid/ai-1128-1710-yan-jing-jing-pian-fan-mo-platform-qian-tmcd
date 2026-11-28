# 签发和排查

1. `GET /api/inbox` 确认隔离原因，`GET /api/model/backcheck` 检查历史表现。
2. `GET /api/plan` 获取待签发计划。在候补和留置中抽查单据去向，核对 `opening = used + remaining + reserved`。
3. 按预览内容原样提交 `budget` 和 `document`，把读到的登记 `version` 填入 `expected_version`。`operator` 填当班签发人。重新提交同一份计划返回原版本和 `replay=true`，使用旧台账请求签发另一份计划返回 409。
4. `GET /api/releases/版本号` 读取实际落库结果。生成 CSV 可用 `docker compose exec -T app python -m lensbench.cli plan --export /tmp/plan.csv`。导出包含签发范围外的候补和留置行。
5. 训练回执撤在「签发历史与续用清单」：先选一份原签版本，再勾训练回执（`GET /api/training-receipts` 列出可撤回的原单 + 修订）。`POST /api/continuations/preview` 返回重训与续用清单，核对 `retrained`、`leakage_guard`、`adjudications` 和每副 `basis`。原样提交 `baseline_version`、`withdrawals`、`budget`、`document`、`expected_version`、`operator` 到 `POST /api/continuations`。重复提交同一撤回集合返回原版本和 `replay=true`；`GET /api/continuations/版本号` 读固定复核版。命令行等价：`receipts`、`continuation --baseline 1 --withdraw 1710-0002:1 [--publish --expect … --document … --operator …]`。
6. `docker compose down` 停止服务。卷 `register` 保留签发版本，本地服务监听环回地址，适合演练和评测。
