"""설명적 이름의 이름 닮음 상한 C'''(엔진 규칙 v1.4.16 항목 descriptive_cap — 통합 모델 설계 §7-26,
한계 정리 M-1). '거의 같음' = 이름 전체·문자 종류별 부분의 통째 값이 기준값 이상이거나 후보가
질의를 품음(C'' — §7-25), 또는 질의에서 조각이 아닌 낱말을 뺀 꼴을 후보가 품음(③)."""

from __future__ import annotations

import pytest
from src import descriptive_cap as dc
from src import rules

from scripts import model_leftovers_check as mlc

NEAR_CASES = [
    ("Cool Touch", "쿨터치 COOL TOUCH", True),  # 영문 부분이 같음(①)
    ("매직 MAGIC", "Magic#", True),  # 질의의 영문 부분(①)
    ("BLACK CUBE", "킴스쿡 블랙큐브", True),  # 후보가 질의의 읽기를 품음(②)
    ("Pet in garden", "펫가든", True),  # in 을 뺀 pet garden 의 읽기 펫가든(③)
    # ③ 도 ② 그대로 — 붙여 쓴 꼴 bluecoffee 의 통째 읽기가 '블루코피'라 품지 않음(§7-26)
    ("B THE BLUE COFFEE", "SFG블루커피", False),
    ("OLED TV", "올레드", False),
    ("커피", "스타벅스커피", False),  # 짧은 질의는 품음으로 보지 않음
    ("A 커피", "스타벅스커피", False),  # 뺀 꼴(커피)도 짧음
    ("맛있는 커피", "블루커피", False),
]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in (rules.ENV, rules.ITEMS_ENV):
        monkeypatch.delenv(name, raising=False)


def test_parts_only_for_names_with_two_scripts():
    assert dc.parts(dc.fc.text_key("쿨터치 COOL TOUCH")) == ("쿨터치", "cooltouch")
    assert dc.parts(dc.fc.text_key("SFG블루커피")) == ("블루커피", "sfg")
    assert dc.parts(dc.fc.text_key("Magic#")) == ()
    assert dc.parts(dc.fc.text_key("블루 커피")) == ()


@pytest.mark.parametrize("query,form", [
    ("B THE BLUE COFFEE", "blue coffee"),  # 영문 한 글자·기능어
    ("Pet in garden", "pet garden"),
    ("더 커피 2024", "더 커피"),  # 숫자
    ("(주)스타벅스 코리아", ""),  # 회사 형태·부가어는 조각이 아닌 낱말이 아님 — 뺀 것 없음
    ("BLACK CUBE", ""),
    ("A", ""),  # 다 빠짐
])
def test_piece_form_drops_only_non_piece_words(query, form):
    assert dc.piece_form(query) == form


@pytest.mark.parametrize("query,candidate,near", NEAR_CASES)
def test_near_same(query, candidate, near):
    assert dc.near_same(query, candidate) is near
    # 측정 스크립트(cpairs 의 C''' 열)도 같은 식
    assert mlc.cppp_near_same(query, candidate) is near
    assert mlc.cppp_piece_form(query) == dc.piece_form(query)


def test_capped_only_when_plain_and_not_near():
    assert dc.capped("위험", pair_plain=True, near=False)
    assert dc.capped("검토 권장", pair_plain=True, near=False)
    assert not dc.capped("주의", pair_plain=True, near=False)
    assert not dc.capped("위험", pair_plain=True, near=True)
    assert not dc.capped("위험", pair_plain=False, near=False)
    assert not dc.capped("위험", pair_plain=True, near=None)


def test_item_is_on_in_v1416_and_off_in_the_rollback(monkeypatch):
    """엔진 규칙 v1.4.16(§7-26)의 항목 — 되돌리기 MARKLENS_RULES=v1.4.14 면 꺼진다."""
    assert rules.ITEMS_V1416 == ("descriptive_cap",) and rules.enabled("descriptive_cap")
    for mode in rules.MODES:
        assert ("descriptive_cap" in rules.MODE_ITEMS[mode]) is (mode == "v1.4.16")
    monkeypatch.setenv(rules.ENV, "v1.4.14")
    assert not rules.enabled("descriptive_cap")
