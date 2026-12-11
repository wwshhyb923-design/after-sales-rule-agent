"""工单字段定义与校验。

把"业务上到底需要哪些字段"显式写出来，是规则能跑起来的前提。
缺字段不是报错跳过，而是降级为待补材料 —— 这符合真实业务。
"""

from __future__ import annotations

from typing import Any

# 判定所需的必填字段：缺任何一个都不该由机器下结论
REQUIRED_FIELDS = [
    "ticket_id",
    "customer_id",
    "order_id",
    "sku_name",
    "amount",
    "created_at",
    "scene",
    "evidence",
]

# 选填但影响判定的字段
OPTIONAL_FIELDS = [
    "days_since_delivery",
    "is_repeat_customer",
    "chat_summary",
    "channel",
]

FIELD_LABELS = {
    "ticket_id": "工单号",
    "customer_id": "客户ID",
    "order_id": "订单号",
    "sku_name": "商品",
    "amount": "索赔金额",
    "created_at": "建单时间",
    "scene": "问题场景",
    "evidence": "凭证类型",
    "days_since_delivery": "签收天数",
    "is_repeat_customer": "是否复购客户",
    "chat_summary": "会话摘要",
    "channel": "渠道",
}


def missing_fields(ticket: dict[str, Any]) -> list[str]:
    """返回缺失的必填字段（中文名，便于业务方看报告）。"""
    return [
        FIELD_LABELS.get(f, f)
        for f in REQUIRED_FIELDS
        if ticket.get(f) in (None, "", [])
    ]


def normalize(ticket: dict[str, Any]) -> dict[str, Any]:
    """归一化：金额转 float、场景/凭证转小写、补默认值。

    脏数据是常态，这里只做无损归一化，不做臆测性填充。
    """
    t = dict(ticket)
    try:
        t["amount"] = float(t.get("amount") or 0)
    except (TypeError, ValueError):
        t["amount"] = 0.0
    t["scene"] = str(t.get("scene", "")).strip().lower()
    t["evidence"] = str(t.get("evidence", "none")).strip().lower() or "none"
    t.setdefault("days_since_delivery", None)
    t.setdefault("is_repeat_customer", False)
    t.setdefault("chat_summary", "")
    return t
