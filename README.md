# 眼镜镜片返磨台签

验光加工室班长用这套服务处理待决单据。估算返磨后检偏，筛查余量不足的镜片对子。模型采用梯度提升回归，预估「装配偏心毫米」，派工阶段执行「高折射片须成对占用夹位，边厚余量不足时整副留置」。处方正在复核留置复核，原单号与版本保留在台账中。

## 从样例单据走一遍

```sh
docker compose up -d --build --wait
docker compose exec -T app python -m lensbench.cli plan --summary
docker compose exec -T app pytest -q
```

打开 [业务工作台](http://127.0.0.1:19749/)。选一张待办单据看读数、模型依据和去向，修改额度后重算，核对签发结果和 CSV。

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

[数据与模型约定](docs/SPEC.md) · [模块与边界](docs/DEPTH.md) · [运行和签发](docs/OPERATIONS.md) · [样例数据](sample_data/README.md)。
