"""售后工单判定规则 —— 本项目最核心的部分。

设计原则：
1. 规则是**数据**，不是散落在 if-else 里的隐形经验。每条规则都带 `basis`，
   写清"这条规则是从哪位同事的什么做法里提炼出来的"，可评审、可追溯。
2. 冲突不靠代码顺序解决，靠 `priority` + 明确的兜底策略。
3. 证据不足时**不下结论**，转人工 —— 宁可漏判，不可错判。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

# ---------------------------------------------------------------- 枚举口径

SCENES = {
    "quality": "质量问题",
    "wrong_item": "错发",
    "missing": "少件",
    "damaged": "破损",
    "logistics": "物流慢",
    "subjective": "主观不满",
}

EVIDENCE_RANK = {"none": 0, "doc": 1, "photo": 2, "video": 3}

DECISIONS = {
    "RETURN": "退货退款",
    "REPLACE": "补发",
    "COMPENSATE": "补偿",
    "NEXT_DAY_TODO": "次日待办（待补材料）",
    "REVIEW": "转人工复核",
}

# ---------------------------------------------------------------- 规则结构

Predicate = Callable[[dict[str, Any]], bool]


@dataclass(frozen=True)
class Rule:
    code: str
    decision: str
    priority: int
    # 人类可读的条件说明，直接进判定理由，业务方能核对
    conditions: list[str]
    # 这条规则是怎么来的 —— 面试时最容易被追问的地方
    basis: str
    tests: list[Predicate] = field(default_factory=list)
    requires_human: bool = False
    sla_hours: int = 24

    def evaluate(self, ticket: dict[str, Any]) -> tuple[bool, list[str]]:
        """返回 (是否命中, 命中的条件说明列表)。"""
        passed: list[str] = []
        for text, fn in zip(self.conditions, self.tests):
            if not fn(ticket):
                return False, []
            passed.append(text)
        return True, passed


# ---------------------------------------------------------------- 阈值

AMOUNT_SMALL = 300.0      # 小额：可直接补发/补偿
AMOUNT_APPROVAL = 800.0   # 大额：必须人工审批
SLA_HOURS = 24


def _ev(t: dict[str, Any], *, at_least: str) -> bool:
    return EVIDENCE_RANK.get(t.get("evidence", "none"), 0) >= EVIDENCE_RANK[at_least]


def _scene(t: dict[str, Any], *names: str) -> bool:
    return t.get("scene") in names


# ---------------------------------------------------------------- 规则表
# 优先级从高到低：先兜底风控，再业务判定，最后才是常规处理。

RULES: list[Rule] = [
    Rule(
        code="R00_EXCEED_APPROVAL",
        decision="REVIEW",
        priority=100,
        conditions=[f"索赔金额 > {AMOUNT_APPROVAL:.0f} 元"],
        basis="超过审批权限的金额一律上会，任何岗位不得自行承诺。这条是从一次超权限补偿的事故里补上的。",
        tests=[lambda t: float(t.get("amount", 0)) > AMOUNT_APPROVAL],
        requires_human=True,
        sla_hours=8,
    ),
    Rule(
        code="R01_NO_EVIDENCE",
        decision="NEXT_DAY_TODO",
        priority=90,
        conditions=[
            "场景属于需要凭证的类型（质量问题 / 错发 / 少件 / 破损）",
            "无任何凭证（图片 / 视频 / 单据）",
        ],
        basis=(
            "没有凭证就不下判定，先挂次日待办跟客户要材料，避免口头描述直接触发补发。"
            "注意：物流慢和主观不满本来就不该要凭证，这条规则不能套到它们身上"
            "——这是规则上线后第一批误判暴露出来的。"
        ),
        tests=[
            lambda t: _scene(t, "quality", "wrong_item", "missing", "damaged"),
            lambda t: not _ev(t, at_least="doc"),
        ],
        sla_hours=24,
    ),
    Rule(
        code="R02_RETURN_QUALITY",
        decision="RETURN",
        priority=50,
        conditions=["场景为 质量问题 / 错发", "具备图片或视频凭证"],
        basis="质量问题和错发属于商家责任，标准动作是退货退款，不做补发——补发会让同一问题二次发生。",
        tests=[
            lambda t: _scene(t, "quality", "wrong_item"),
            lambda t: _ev(t, at_least="photo"),
        ],
        sla_hours=48,
    ),
    Rule(
        code="R03_REPLACE_SMALL",
        decision="REPLACE",
        priority=40,
        conditions=[
            "场景为 少件 / 破损",
            f"金额 ≤ {AMOUNT_SMALL:.0f} 元",
            "具备图片或视频凭证",
        ],
        basis="少件和破损走补发比退货更划算：退回运费往往高于货值，客户体验也更好。金额阈值来自单件均价。",
        tests=[
            lambda t: _scene(t, "missing", "damaged"),
            lambda t: float(t.get("amount", 0)) <= AMOUNT_SMALL,
            lambda t: _ev(t, at_least="photo"),
        ],
        sla_hours=24,
    ),
    Rule(
        code="R04_RETURN_DAMAGED_LARGE",
        decision="RETURN",
        priority=39,
        conditions=["场景为 破损", f"金额 > {AMOUNT_SMALL:.0f} 元", "具备图片凭证"],
        basis="大额破损不补发，走退货并走物流索赔流程，否则等于自己承担两次损失。",
        tests=[
            lambda t: _scene(t, "damaged"),
            lambda t: float(t.get("amount", 0)) > AMOUNT_SMALL,
            lambda t: _ev(t, at_least="photo"),
        ],
        sla_hours=48,
    ),
    Rule(
        code="R05_COMPENSATE_LOGISTICS",
        decision="COMPENSATE",
        priority=30,
        conditions=["场景为 物流慢 / 主观不满", "无质量类凭证"],
        basis="非商品质量问题的安抚动作，只给补偿不给退货，避免把非责任问题做成退货成本。",
        tests=[
            lambda t: _scene(t, "logistics", "subjective"),
            lambda t: not _ev(t, at_least="photo"),
        ],
        sla_hours=12,
    ),
]

# 兜底：所有规则都没命中 → 转人工，绝不让引擎硬猜
FALLBACK = Rule(
    code="R99_FALLBACK",
    decision="REVIEW",
    priority=0,
    conditions=["未命中任何已知规则"],
    basis="规则库覆盖不到的情况一律转人工，并把这条工单作为规则迭代的样本反馈给业务。",
    requires_human=True,
    sla_hours=8,
)


def ordered_rules() -> Iterable[Rule]:
    return sorted(RULES, key=lambda r: r.priority, reverse=True)
