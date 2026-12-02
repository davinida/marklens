"""엔진 규칙 v1.4.14 의 다섯(통합 모델 설계 §7-24, 2026-12-02) — 비교용 이름의 닮은 글자
(latin_confusables)·음절마다 띄운 이름(syllable_join), X1 가운데 포함(x1_inner_contain)·어순이 바뀐
결합(x1_swapped_order). 회사 형태를 뗀 이름을 후보 풀·유명 상표 확인에도(company_form_pools)는 엔진
쪽이라 backend/tests/test_rules_v1414_engine.py. 되돌리기 MARKLENS_RULES=v1.4.13 은 다섯을 끈다.
"""

from __future__ import annotations

import pytest
from src import rules
from src.axes import pair_axes as pa
from src.axes import x1_phonetic as x1

ENVS = (rules.ENV, rules.ITEMS_ENV, "MARKLENS_FAMOUS_TOKENS", "MARKLENS_X3_SCORER")
CYRILLIC_A = chr(0x0410)  # 라틴 A 와 모양이 같은 키릴 대문자


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ENVS:
        monkeypatch.delenv(name, raising=False)


# --------------------------------------------------------------- latin_confusables (M-19 ①)

def test_confusable_letters_mixed_with_latin_become_latin():
    assert pa.fold_confusables("ST" + CYRILLIC_A + "RBUCKS") == "STARBUCKS"
    mixed = "S" + chr(0x0422) + CYRILLIC_A + "RBU" + chr(0x0421) + "KS"  # 키릴 셋
    assert pa.fold_confusables(mixed) == "STARBUCKS"
    assert pa.fold_confusables("c" + chr(0x03BF) + "ffee") == "coffee"  # 그리스 오미크론
    # 모두 키릴인 낱말(다른 문자 체계의 이름)은 그대로
    moscow = "".join(map(chr, (0x041C, 0x041E, 0x0421, 0x041A, 0x0412, 0x0410)))
    assert pa.fold_confusables(moscow) == moscow
    assert pa.fold_confusables("블루 커피") == "블루 커피"


def test_compare_name_follows_the_rule_items(monkeypatch):
    name = "ST" + CYRILLIC_A + "RBUCKS"
    assert pa.compare_name(name) == "STARBUCKS"
    assert pa.clean_name(name) == name  # 화면·입력 원문에 쓰는 정리는 그대로
    monkeypatch.setenv(rules.ENV, "v1.4.13")
    assert pa.compare_name(name) == name


# --------------------------------------------------------------- syllable_join (M-19 ②)

@pytest.mark.parametrize("text,joined", [
    ("블 루 커 피", "블루커피"),
    ("참 블 루 coffee 김 밥", "참블루 coffee 김밥"),
    ("블루 커피", "블루 커피"),  # 두 음절 이상 낱말은 그대로
    ("더 존", "더존"),
    ("A B C", "A B C"),  # 한글 밖 글자는 그대로
    ("블", "블"),  # 한 음절 낱말 하나뿐이면 그대로
])
def test_single_syllable_runs_are_joined(text, joined):
    assert pa.join_single_syllables(text) == joined


def test_spaced_name_compares_like_the_joined_name(monkeypatch):
    from src.axes.distinctiveness import load_distinctiveness

    model = load_distinctiveness()
    spaced = pa.compute_pair_axes("블 루 커 피", "블루커피", model=model)
    assert spaced.name_a == pa.compute_pair_axes("블루커피", "블루커피", model=model).name_a
    monkeypatch.setenv(rules.ENV, "v1.4.13")
    assert pa.compute_pair_axes("블 루 커 피", "블루커피", model=model).name_a == "블 루 커 피"


# --------------------------------------------------------------- X1 (M-21)

def test_inner_containment_catches_the_middle():
    plain = x1.phonetic_similarity("더스타벅스카페", "스타벅스")
    inner = x1.phonetic_similarity("더스타벅스카페", "스타벅스",
                                   variants=frozenset({x1.VARIANT_INNER_CONTAIN}))
    assert plain == pytest.approx(0.5455, abs=1e-4) and inner >= 0.9
    assert inner == x1.phonetic_similarity("스타벅스", "더스타벅스카페",
                                           variants=frozenset({x1.VARIANT_INNER_CONTAIN}))
    # 최소 음절(3)·길이 비율(0.5)은 그대로 — 2음절은 가운데라도 포함 점수 없음
    two = x1.phonetic_similarity("더스타벅스", "스타",
                                 variants=frozenset({x1.VARIANT_INNER_CONTAIN}))
    assert two == x1.phonetic_similarity("더스타벅스", "스타")


def test_swapped_order_is_caught_symmetrically():
    swapped = frozenset({x1.VARIANT_SWAPPED_ORDER})
    assert x1.phonetic_similarity("부산에어", "에어부산") == pytest.approx(0.2)
    value = x1.phonetic_similarity("부산에어", "에어부산", variants=swapped)
    assert value == pytest.approx(x1.SWAP_FACTOR)
    assert value == x1.phonetic_similarity("에어부산", "부산에어", variants=swapped)
    # 3음절 이하·길이가 다르면 그대로
    assert (x1.phonetic_similarity("부산에", "에부산", variants=swapped)
            == x1.phonetic_similarity("부산에", "에부산"))


def test_variants_default_off_and_unknown_refused(monkeypatch):
    assert x1.phonetic_similarity("스타벅스", "스타벅스커피") == x1.phonetic_similarity(
        "스타벅스", "스타벅스커피", variants=frozenset())
    with pytest.raises(ValueError):
        x1.phonetic_similarity("a", "b", variants=frozenset({"two_syllable"}))
    assert pa.x1_variants() == frozenset({x1.VARIANT_INNER_CONTAIN, x1.VARIANT_SWAPPED_ORDER})
    monkeypatch.setenv(rules.ENV, "v1.4.13")
    assert pa.x1_variants() == frozenset()
