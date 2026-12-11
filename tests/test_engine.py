"""规则与引擎的回归测试。

规则改一条，这里就该多一条用例 —— 规则库是有版本的，不能靠记忆维护。
"""

from __future__ import annotations

import json
import pathlib
import unittest

from src import diff_audit, engine, rules

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _load(name: str):
    return json.loads((ROOT / "data" / name).read_text(encoding="utf-8"))


def _ticket(**kw):
    base = {
        "ticket_id": "T-TEST",
        "customer_id": "C-1",
        "order_id": "O-1",
        "sku_name": "x",
        "amount": 100,
        "created_at": "2026-10-12T09:00:00",
        "scene": "damaged",
        "evidence": "photo",
    }
    base.update(kw)
    return base


class TestJudgement(unittest.TestCase):
    def test_quality_with_photo_returns(self):
        r = engine.judge(_ticket(scene="quality", evidence="photo", amount=499))
        self.assertEqual(r["decision"], "RETURN")
        self.assertEqual(r["matched_rule"], "R02_RETURN_QUALITY")

    def test_small_missing_replaces(self):
        r = engine.judge(_ticket(scene="missing", evidence="photo", amount=89))
        self.assertEqual(r["decision"], "REPLACE")

    def test_no_evidence_goes_to_todo(self):
        r = engine.judge(_ticket(scene="damaged", evidence="none", amount=299))
        self.assertEqual(r["decision"], "NEXT_DAY_TODO")
        self.assertEqual(r["matched_rule"], "R01_NO_EVIDENCE")

    def test_large_amount_requires_approval_first(self):
        """金额超限的优先级必须高于业务判定，不能被补发规则抢走。"""
        r = engine.judge(_ticket(scene="damaged", evidence="photo", amount=1299))
        self.assertEqual(r["decision"], "REVIEW")
        self.assertEqual(r["matched_rule"], "R00_EXCEED_APPROVAL")

    def test_logistics_compensates(self):
        r = engine.judge(_ticket(scene="logistics", evidence="none", amount=50))
        self.assertEqual(r["decision"], "COMPENSATE")

    def test_large_damaged_returns_not_replaces(self):
        r = engine.judge(_ticket(scene="damaged", evidence="photo", amount=520))
        self.assertEqual(r["decision"], "RETURN")
        self.assertEqual(r["matched_rule"], "R04_RETURN_DAMAGED_LARGE")

    def test_missing_field_short_circuits(self):
        r = engine.judge(_ticket(order_id=""))
        self.assertEqual(r["matched_rule"], "R98_FIELD_GAP")
        self.assertEqual(r["confidence"], 0.0)

    def test_uncovered_case_falls_back_to_human(self):
        """质量问题 + 只有单据没有图，是当前规则库的真实空白，必须转人工而不是硬判。"""
        r = engine.judge(_ticket(scene="quality", evidence="doc", amount=260))
        self.assertEqual(r["decision"], "REVIEW")
        self.assertEqual(r["matched_rule"], "R99_FALLBACK")

    def test_every_rule_has_basis(self):
        """每条规则都要能说清来源，否则就是拍脑袋。"""
        for rule in rules.RULES:
            self.assertTrue(rule.basis.strip(), f"{rule.code} 缺少业务依据")
            self.assertEqual(len(rule.conditions), len(rule.tests))


class TestStudioData(unittest.TestCase):
    def setUp(self):
        self.tickets = _load("tickets.json")
        self.results = engine.judge_many(self.tickets)

    def test_all_tickets_judged(self):
        self.assertEqual(len(self.results), len(self.tickets))

    def test_summary_shape(self):
        s = engine.summarize(self.results)
        self.assertEqual(s["total"], len(self.tickets))
        self.assertGreaterEqual(s["human_review_rate"], 0)
        self.assertLessEqual(s["human_review_rate"], 1)

    def test_audit_finds_known_mismatches(self):
        report = diff_audit.compare(
            self.results,
            _load("processing_logs.json"),
            _load("audit_results.json"),
        )
        self.assertGreater(len(report["findings"]), 0)
        types = set(report["counts"])
        # 样例数据里刻意埋了这四类问题
        self.assertTrue({"rule_gap", "rule_conflict", "amount_mismatch"} <= types)


if __name__ == "__main__":
    unittest.main()
