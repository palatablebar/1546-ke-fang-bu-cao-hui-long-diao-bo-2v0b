# LINEN TRANSFER运行手册

更换班次或复算派单时使用。先确认 `/health` 返回 `ok`，再检查以下入口和凭证中的 `run_id`。

| 文档或路由 | 用途 |
|---|---|
| `sample_data/linen_cages_sample.json` | 同时提供拟合、校准、回放和当班的样例 |
| `GET /api/linenroute/overview` | 默认额度和样例处置 |
| `POST /api/linenroute/run` | 用 `capacity` 和 `strategy` 调整派单，也可同时提供 `records` 与 `as_of` |
| `GET /api/linenroute/stages/<环节>` | 样例的分环节核对，可传相同额度、策略 |

导入 JSON 对象时 `records` 为 1–2500 条单据，`as_of` 为整数工日；默认第 96 日。额度接受 1–60，策略接受 `balanced` 或 `focus`。入站异常保留于第一环节。整批缺少成熟窗口时响应 422 并给出原因。

```sh
docker compose exec -T app python -m linenroute.entry evaluate --input sample_data/linen_cages_sample.json --capacity 9
```

在网页筛选单号、作业区或原因，点击结果中的单号查看完整字段与处置证据。下载 JSON 可检视结果、对照原始资料摘要和模型特征版本。

## 班次余额与整笼调拨

调拨安排环节（第 7 步）同时给出两张表：`整笼调拨单` 是跨店封笼与等待洗房回告清册，`门店班次余量台账` 按门店班次链列出每班换洗占用、团房预留、已承诺外拨与剩余可外拨件数，两表同源，承诺合计必须等于调拨单计划件数之和。

| 原因码 | 含义 | 处置 |
|---|---|---|
| `SHIFT_SEQUENCE_UNRESOLVED` | 同店同工日多张班次单，先后时刻无法确定 | 冲突班次转人工，本批不自动外拨 |
| `STORE_LEDGER_HELD` | 同店存在未决班次，门店余额冻结 | 其余班次一并转人工，等待顺序确认 |
| `等待洗房回告` | 跨店余量无法满足的需求 | 进入欠件清册，回车后再清 |

复算时可任意打乱 `records` 顺序：工日与单号是稳定排序键，重算后的余量台账、调拨单和 `run_id` 必须保持不变。调整当班 `on_hand` 等库存字段只会改变余额台账，不会改变拟合期冻结的 `feature_stamp`。
