"""命令行入口。

    python -m src.cli judge    --tickets data/tickets.json
    python -m src.cli audit    --tickets data/tickets.json \
                              --logs data/processing_logs.json \
                              --audits data/audit_results.json
    python -m src.cli explain  --ticket-id T-1003
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
from typing import Any

from . import diff_audit, engine, rules

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _load(path: str) -> Any:
    p = pathlib.Path(path)
    if not p.is_absolute():
        p = ROOT / p
    return json.loads(p.read_text(encoding="utf-8"))


def _w(text: str) -> int:
    """显示宽度：中日韩字符按 2 格算，否则表格会歪。"""
    return sum(2 if ord(c) > 0x2E80 else 1 for c in str(text))


def _pad(text: str, width: int) -> str:
    return str(text) + " " * max(0, width - _w(text))


def _fmt_table(results: list[dict[str, Any]]) -> str:
    cols = (10, 20, 26, 8)
    head = (
        _pad("工单号", cols[0])
        + _pad("结论", cols[1])
        + _pad("命中规则", cols[2])
        + _pad("置信度", cols[3])
        + "理由"
    )
    lines = [head, "-" * 108]
    for r in results:
        lines.append(
            _pad(r["ticket_id"], cols[0])
            + _pad(r["decision_label"], cols[1])
            + _pad(r["matched_rule"], cols[2])
            + _pad(r["confidence"], cols[3])
            + "；".join(r["reasons"])
        )
    return "\n".join(lines)


def cmd_judge(args: argparse.Namespace) -> int:
    tickets = _load(args.tickets)
    results = engine.judge_many(tickets)
    print(_fmt_table(results))
    print()
    summary = engine.summarize(results)
    print("汇总：")
    for k, v in summary.items():
        print(f"  {k}: {v}")
    if args.out:
        pathlib.Path(args.out).write_text(
            json.dumps({"results": results, "summary": summary},
                       ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"\n已写入 {args.out}")
    return 0


def cmd_audit(args: argparse.Namespace) -> int:
    tickets = _load(args.tickets)
    results = engine.judge_many(tickets)
    report = diff_audit.compare(
        results, _load(args.logs), _load(args.audits)
    )
    print(f"比对 {report['compared']} 张工单，一致率 {report['consistency_rate']:.1%}")
    print(f"异常分布：{report['counts'] or '无'}\n")
    for f in report["findings"]:
        label = diff_audit.TYPE_LABELS.get(f["type"], f["type"])
        print(f"[{label}] {f['ticket_id']} — {f['detail']}")
    if args.out:
        pathlib.Path(args.out).write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"\n已写入 {args.out}")
    return 0


def cmd_explain(args: argparse.Namespace) -> int:
    tickets = _load(args.tickets)
    target = next((t for t in tickets if t["ticket_id"] == args.ticket_id), None)
    if target is None:
        print(f"未找到工单 {args.ticket_id}", file=sys.stderr)
        return 2
    result = engine.judge(target)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print("\n规则依据：")
    for rule in [*rules.RULES, rules.FALLBACK]:
        if rule.code == result["matched_rule"]:
            print(f"  {rule.code} — {rule.basis}")
            break
    return 0


def cmd_rules(_: argparse.Namespace) -> int:
    print(f"规则库共 {len(rules.RULES)} 条（按优先级排序）：\n")
    for rule in rules.ordered_rules():
        flag = " [需人工]" if rule.requires_human else ""
        print(f"{rule.code:<24}{rules.DECISIONS[rule.decision]}{flag}")
        for c in rule.conditions:
            print(f"    · {c}")
        print(f"    依据：{rule.basis}\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="after-sales-rule-agent")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("judge", help="批量判定工单")
    p.add_argument("--tickets", default="data/tickets.json")
    p.add_argument("--out")
    p.set_defaults(func=cmd_judge)

    p = sub.add_parser("audit", help="处理日志与审核结果差异比对")
    p.add_argument("--tickets", default="data/tickets.json")
    p.add_argument("--logs", default="data/processing_logs.json")
    p.add_argument("--audits", default="data/audit_results.json")
    p.add_argument("--out")
    p.set_defaults(func=cmd_audit)

    p = sub.add_parser("explain", help="解释单张工单的判定过程")
    p.add_argument("--ticket-id", required=True)
    p.add_argument("--tickets", default="data/tickets.json")
    p.set_defaults(func=cmd_explain)

    p = sub.add_parser("rules", help="列出规则库与依据")
    p.set_defaults(func=cmd_rules)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
