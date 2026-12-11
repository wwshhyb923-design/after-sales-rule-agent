"""处理日志 × 审核结果 差异比对。

真实场景里最消耗人力的不是判定，而是"两边对不上"之后的人工核对：
同一个工单，客服日志写补发，审核结果写补偿，钱到底出没出、谁的责任，全靠人翻。

这个模块把对不上的情况分成三类，让每类都有明确的下一步：
- rule_gap       规则没覆盖（引擎不敢判，人工判了）→ 补规则
- rule_conflict  口径冲突（都判了但结论不同）    → 对齐制度
- amount_mismatch 结论一致但金额不一致           → 查执行或查录入
"""

from __future__ import annotations

from typing import Any, Iterable


def compare(
    results: Iterable[dict[str, Any]],
    processing_logs: Iterable[dict[str, Any]],
    audit_results: Iterable[dict[str, Any]],
) -> dict[str, Any]:
    engine_by_ticket = {r["ticket_id"]: r for r in results}
    log_by_ticket = {l["ticket_id"]: l for l in processing_logs}
    audit_by_ticket = {a["ticket_id"]: a for a in audit_results}

    findings: list[dict[str, Any]] = []

    for tid, eng in engine_by_ticket.items():
        log = log_by_ticket.get(tid)
        audit = audit_by_ticket.get(tid)

        if audit is None:
            findings.append(
                {
                    "ticket_id": tid,
                    "type": "missing_audit",
                    "detail": "已有处理动作但无审核记录，流程可能断在审核环节",
                }
            )
            continue

        if log is None:
            findings.append(
                {
                    "ticket_id": tid,
                    "type": "missing_log",
                    "detail": "有审核结果但无处理日志，执行动作缺失或未回填",
                }
            )
            continue

        # 1) 结论层面
        if eng["decision"] != audit["decision"]:
            # 只有"规则库确实没覆盖"才叫缺口；转人工只是流程动作，不算缺口
            if eng["matched_rule"] in ("R99_FALLBACK", "R98_FIELD_GAP"):
                findings.append(
                    {
                        "ticket_id": tid,
                        "type": "rule_gap",
                        "engine": eng["decision_label"],
                        "audit": audit["decision_label"],
                        "detail": f"规则未覆盖（命中 {eng['matched_rule']}），人工判为{audit['decision_label']}",
                    }
                )
            else:
                findings.append(
                    {
                        "ticket_id": tid,
                        "type": "rule_conflict",
                        "engine": eng["decision_label"],
                        "audit": audit["decision_label"],
                        "detail": (
                            f"引擎={eng['decision_label']}（{eng['matched_rule']}），"
                            f"审核={audit['decision_label']}，需对齐制度口径"
                        ),
                    }
                )
            continue

        # 2) 金额层面（结论一致才比，否则金额差异是结论差异的衍生）
        eng_amount = float(log.get("amount", 0))
        audit_amount = float(audit.get("amount", 0))
        if abs(eng_amount - audit_amount) > 0.01:
            findings.append(
                {
                    "ticket_id": tid,
                    "type": "amount_mismatch",
                    "engine_amount": eng_amount,
                    "audit_amount": audit_amount,
                    "diff": round(eng_amount - audit_amount, 2),
                    "detail": f"执行 {eng_amount:.2f} 元，审核 {audit_amount:.2f} 元",
                }
            )

    counts: dict[str, int] = {}
    for f in findings:
        counts[f["type"]] = counts.get(f["type"], 0) + 1

    total = len(engine_by_ticket) or 1
    return {
        "compared": len(engine_by_ticket),
        "findings": findings,
        "counts": dict(sorted(counts.items())),
        "consistency_rate": round(1 - len(findings) / total, 3),
    }


TYPE_LABELS = {
    "rule_gap": "规则未覆盖",
    "rule_conflict": "口径冲突",
    "amount_mismatch": "金额不一致",
    "missing_audit": "缺审核记录",
    "missing_log": "缺处理日志",
}
