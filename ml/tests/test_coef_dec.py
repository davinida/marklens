"""계수·기준 항목 여섯의 시험 도구(ml/scripts/coef_dec.py — 통합 모델 설계 §7-25)의 순수 부분."""

from __future__ import annotations

import pytest

from scripts import coef_dec as cd


def test_rule_names_the_six_plans_and_conditions():
    assert set(cd.RULE["안"]) == set(cd.PLANS) == {"M9", "M10", "M15", "M16", "M1", "D10"}
    assert set(cd.RULE["조건"]) == {"①", "②", "③", "④", "⑤"}
    assert "참고" in cd.RULE["조건"]["⑤"]
    assert len(cd.rule_sha256()) == 64


def test_m10_top_takes_the_upper_quarter_of_queries_with_meaning():
    rows = [{"질의": str(i), "뜻": True, "최고": i / 100} for i in range(100)]
    rows.append({"질의": "x", "뜻": False})
    top = cd.m10_top(rows)
    assert len(top) == 25 and min(r["최고"] for r in top) == 0.75


def _measured(one=0.70, two=0.73, three=(3, 11, 4, 11), demo=None, airbnb="위험", five=0.76):
    return {"①": {"쌍": 266, "비율": one}, "②": {"정밀도": two},
            "③": dict(zip(cd.CONTROL_MODES, three)),
            "④_시연": demo or {"크린토피야": "위험", "스타벅수": "검토 권장",
                              "파리바게트": "위험", "블루커피": "검토 권장"},
            "④_비앤비": airbnb, "⑤": {"AUC": five}}


@pytest.mark.parametrize("plan,passed", [
    (_measured(), True),
    (_measured(one=0.689), False),  # 1%p 넘게 내려감
    (_measured(one=0.6901), True),
    (_measured(two=0.7199), False),
    (_measured(three=(3, 12, 4, 11)), False),  # 이름+업종이 하나 오름
    (_measured(demo={"크린토피야": "검토 권장", "스타벅수": "검토 권장", "파리바게트": "위험",
                     "블루커피": "검토 권장"}), False),
    (_measured(airbnb="검토 권장"), False),
    (_measured(five=0.50), True),  # ⑤ 는 참고 — 넣을지는 ①–④ 로
])
def test_verdict_uses_the_baseline_margins(monkeypatch, plan, passed):
    base = _measured()
    monkeypatch.setattr(cd, "measured", lambda name: plan)
    table = cd.verdict("X", base)
    assert table["①–④"] is passed
    if plan["⑤"]["AUC"] == 0.50:
        assert table["⑤(참고)"] is False
