"""엔진 규칙 v1.4.14 의 엔진 쪽(통합 모델 설계 §7-24) — 질의 이름의 비교용 꼴과 회사 형태를 뗀
꼴을 후보 풀·유명 상표 확인에 넘기기(company_form_pools). FAKE_ML.

유명 상표 확인에는 다듬은 원문(clean_name)과 다를 때만 바뀐 꼴을 넘긴다 — 바뀌지 않는 질의는
예전처럼 입력 원문이 그대로 간다(잠긴 판정 모듈은 그대로).
"""

from __future__ import annotations

import pytest

from backend.src.core import multi_search as ms

CYRILLIC_A = chr(0x0410)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ("MARKLENS_RULES", "MARKLENS_RULES_ITEMS"):
        monkeypatch.delenv(name, raising=False)


def test_pool_name_splits_attached_company_forms(monkeypatch):
    assert ms._pool_name("스타벅스커피주식회사") == "스타벅스커피 주식회사"
    assert ms._pool_name("블루커피") == "블루커피"
    assert ms._pool_name(None) is None
    monkeypatch.setenv("MARKLENS_RULES", "v1.4.13")
    assert ms._pool_name("스타벅스커피주식회사") == "스타벅스커피주식회사"


def test_famous_name_changes_only_when_the_comparison_form_differs(monkeypatch):
    raw = "  스타벅스커피주식회사 "
    assert ms._famous_name(raw, ms.clean_name(raw)) == "스타벅스커피 주식회사"
    plain = " 블루커피 "
    assert ms._famous_name(plain, ms.clean_name(plain)) == plain  # 입력 원문 그대로
    cyrillic = "ST" + CYRILLIC_A + "RBUCKS"
    assert ms._famous_name(cyrillic, ms.compare_rules(ms.clean_name(cyrillic))) == "STARBUCKS"
    assert ms._famous_name("STARBUCKS", None) is None
    monkeypatch.setenv("MARKLENS_RULES", "v1.4.13")
    assert ms._famous_name(raw, ms.clean_name(raw)) == raw
