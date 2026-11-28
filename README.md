# 眼镜镜片返磨台签

验光加工室班长用这套服务处理待决单据。估算返磨后检偏，筛查余量不足的镜片对子。模型采用梯度提升回归，预估「装配偏心毫米」，派工阶段执行「高折射片须成对占用夹位，边厚余量不足时整副留置」。处方正在复核留置复核，原单号与版本保留在台账中。

## 从样例单据走一遍

```sh
docker compose up -d --build --wait
docker compose exec -T app python -m lensbench.cli plan --summary
docker compose exec -T app pytest -q
```

打开 [业务工作台](http://127.0.0.1:19749/)。选一张待办单据看读数、模型依据和去向，修改额度后重算，核对签发结果和 CSV。签发历史里选原签版本、勾训练回执，可生成「回执撤回后的台签续用清单」：每副去向和依据、重训范围、夹位裁决、停用名单都在一页里。

## 接口

| 路径 | 结果 |
| --- | --- |
| `GET /healthz` | 进程状态、可见单据和登记版本 |
| `GET /api/inbox` | 来源摘要、冲突隔离行和迟到排除统计 |
| `POST /api/inbox/check` | 校验外部 CSV 文本，返回可接受和隔离数量 |
| `GET /api/plan?budget=0` | 零额度演练，留置保留，合规单转候补 |
| `GET /api/tickets/{key}` | 业务读数、点时版本、模型估值和退回原因 |
| `GET /api/model/backcheck` | 留出窗与历史中位数或正例率基线对照 |
| `GET /api/plan.csv` | 导出全量去向 |
| `POST /api/releases` | 提交 `budget`、`document`、`expected_version`、`operator` 签发 |
| `GET /api/releases/{version}` | 固定版本的完整计划 |
| `GET /api/training-receipts` | 可撤回的训练回执（原单 + 修订） |
| `POST /api/continuations/preview` | 撤回训练回执后重训，返回续用清单（不写台账） |
| `POST /api/continuations` | 以原签版本为基线签发续用复核版 |
| `GET /api/continuations/{version}` | 固定版本的续用复核计划 |

[数据与模型约定](docs/SPEC.md) · [模块与边界](docs/DEPTH.md) · [运行和签发](docs/OPERATIONS.md) · [样例数据](sample_data/README.md)。
