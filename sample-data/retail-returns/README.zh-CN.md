# 同款台灯，同一时间送达，退货结果却不同

[English](README.md) · [在独立工作区安装和测试这个业务包](../../docs/cli.md#install-a-workspace)

两位顾客在虚构店铺 **Northline Home** 买了同一款 **Arc Desk Lamp** 台灯（`LT-001`）。两盏灯都在 11 月 16 日 12:00 UTC 送达，顾客都在整整 20 天后的 12 月 6 日 12:00 UTC 申请退货。两单都能退吗？

| 订单 | 下单时间（UTC） | 下单时适用的政策 | 截止时间（UTC） | 判定 |
| --- | --- | --- | --- | --- |
| `ORD-A` | 11 月 1 日 09:00 | `RET-01` · 30 天 | 12 月 16 日 12:00 | **可退** |
| `ORD-B` | 11 月 11 日 09:00 | `RET-02` · 14 天 | 11 月 30 日 12:00 | **不可退 · 已超期** |

Northline Home 在 2026 年 11 月 8 日缩短了退货期限。订单的下单时间决定适用哪个政策版本，每条订单明细的送达时间决定退货期限从何时起算。

## 运行演示

启动 Prompt-to-Ontology，打开**电商退货**。后端把三张 CSV 和 [policies.json](policies.json) 导入本地运行时，再按请求计算两单的判定。打开订单详情可查看下单、签收和政策版本的来源，以及计算出的截止日。案例的订单行 ID 和申请时间来自 [questions.json](questions.json)。 [快速开始](../../README.zh-CN.md#快速开始)

使用自己的订单时，[只需三张 CSV 和 policies.json](../../docs/retail-returns-mcp.md#use-your-own-orders)。在 `/returns` 输入订单明细 ID 和 UTC 申请时间即可查询。演示题、验收说明和标准答案均可省略。

## 另外两个场景

四个场景的申请时间均为 `2026-12-06T12:00:00Z`。

| 订单 | 来源记录显示 | 预期判定 |
| --- | --- | --- |
| `ORD-C` | 台灯已发货，来源中缺少送达记录 | `LINE-C` 适用 `RET-02`，因缺少送达时间，无法判定。 |
| `ORD-D` | 台灯和售出不退的备用灯罩 Spare Shade（`SH-001`）均在申请前 8 天送达 | 按 `RET-02`，`LINE-D1` 在 12 月 12 日 12:00 UTC 前可退，含截止时刻。购买时标记为售出不退的 `LINE-D2` 不可退。 |

## 设计本体草稿

1. 在 Prompt-to-Ontology 打开**数据管道 → 设计本体草稿**，一起上传三张来源 CSV。

   | CSV | 记录与关联键 |
   | --- | --- |
   | [orders.csv](orders.csv) | 每个 `order_id` 对应一笔订单，记录 `ordered_at`。 |
   | [order_lines.csv](order_lines.csv) | 每个 `order_line_id` 对应一条购买明细，通过 `order_id` 关联订单，记录 SKU、商品名称和购买时的售出不退状态。 |
   | [fulfillment_events.csv](fulfillment_events.csv) | 每个 `event_id` 对应一次履约事件，通过 `order_line_id` 关联订单明细，记录事件类型和时间。 |

2. 审核草稿中的 `Order` → `OrderLine` → `FulfillmentEvent` 关系。参考模型在订单明细上记录所购 SKU，为订单选择截至 `ordered_at` 最近生效的政策版本。
3. 这个草稿练习使用三张 CSV。电商退货演示独立导入内置数据，Pet Food 工作区使用自己的图谱运行时。 [辅助构建与 Schema 设计](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/blob/main/docs/assisted-build.md)

## 复验判定

在样例数据所在目录运行以下命令。脚本使用 Python 3 标准库，独立于产品运行时和 MCP。

```sh
python3 verify.py
```

在仓库根目录也可以运行 `python3 sample-data/retail-returns/verify.py`。

脚本读取问题、来源记录和政策版本，再与 `gold.json` 中独立保存的预期结果核对每条明细的判定、政策 ID 和来源定位。虚构店铺的退货期限从送达记录起算，精确到 UTC 截止时刻且包含该时刻。购买时标为售出不退的明细不可退。仅有发货记录时，无法据此确认送达。

店铺、订单记录和政策日期均为合成内容。案例借鉴了 Shopify 文档中关于下单时适用的退货规则和售出不退例外的设计。 [Shopify 帮助中心](https://help.shopify.com/en/manual/fulfillment/managing-orders/returns/return-rules)
