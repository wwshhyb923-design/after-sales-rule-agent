"""判定引擎：把一张工单跑过规则表，产出可解释的结论。

产出结构刻意包含 `reasons` 与 `matched_rule`，
因为业务方不信任"黑盒告诉你补发"，他们要看到"因为哪条规则、凭什么"。
"""

from __future__ import annotations

from typing import Any, Iterable

from .rules import DECISIONS, FALLBACK, RULES, Rule, ordered_rules
from .schema import missing_fields, normalize


def judge(ticket: dict[str, Any]) -> dict[str, Any]:
    """对单张工单做判定。"""
    t = normalize(ticket)

    gaps = missing_fields(t)
    if gaps:
        # 字段不全，连规则都不该跑 —— 直接进待补材料
        return {
            "ticket_id": t.get("ticket_id"),
            "decision": "NEXT_DAY_TODO",
            "decision_label": DECISIONS["NEXT_DAY_TODO"],
            "matched_rule": "R98_FIELD_GAP",
            "confidence": 0.0,
            "reasons": [f"缺少必填字段：{'、'.join(gaps)}"],
            "requires_human": False,
            "sla_hours": 24,
        }

    for rule in ordered_rules():
        hit, reasons = rule.evaluate(t)
        if hit:
            return _result(t, rule, reasons)

    return _result(t, FALLBACK, ["规则库无匹配项"])


def _result(t: dict[str, Any], rule: Rule, reasons: list[str]) -> dict[str, Any]:
    return {
        "ticket_id": t.get("ticket_id"),
        "decision": rule.decision,
        "decision_label": DECISIONS[rule.decision],
        "matched_rule": rule.code,
        "confidence": _confidence(rule, t),
        "reasons": reasons,
        "basis": rule.basis,
        "requires_human": rule.requires_human,
        "sla_hours": rule.sla_hours,
    }


def _confidence(rule: Rule, t: dict[str, Any]) -> float:
    """置信度只用于排序人工复核队列，不代表概率意义上的准确率。

    规则命中得越早（优先级越高）、条件越具体，给的分越高；
    转人工和待补材料的置信度一律压低，避免被当成结论直接执行。
    """
    if rule.decision in ("REVIEW", "NEXT_DAY_TODO"):
        return 0.2
    base = 0.6 + 0.05 * len(rule.conditions)
    if t.get("is_repeat_customer"):
        base += 0.05
    return round(min(base, 0.95), 2)


def judge_many(tickets: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    return [judge(t) for t in tickets]


def summarize(results: list[dict[str, Any]]) -> dict[str, Any]:
    """汇总：各结论占比、需人工比例、平均置信度。

    这三个数是给主管看的 —— 规则覆盖率一降，就说明业务变了、规则该迭代了。
    """
    total = len(results) or 1
    by_decision: dict[str, int] = {}
    by_rule: dict[str, int] = {}
    for r in results:
        by_decision[r["decision_label"]] = by_decision.get(r["decision_label"], 0) + 1
        by_rule[r["matched_rule"]] = by_rule.get(r["matched_rule"], 0) + 1

    human = sum(1 for r in results if r["requires_human"])
    auto_resolved = total - human - sum(
        1 for r in results if r["decision"] == "NEXT_DAY_TODO"
    )
    return {
        "total": len(results),
        "by_decision": by_decision,
        "by_rule": dict(sorted(by_rule.items())),
        "human_review_rate": round(human / total, 3),
        "auto_resolved_rate": round(auto_resolved / total, 3),
        "avg_confidence": round(
            sum(r["confidence"] for r in results) / total, 3
        ),
        "uncovered_rules": [
            r["ticket_id"] for r in results if r["matched_rule"] == FALLBACK.code
        ],
    }
