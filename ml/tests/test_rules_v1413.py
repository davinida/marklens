"""엔진 규칙 v1.4.13 의 넷(통합 모델 설계 §7-23, 2026-12-02) — 붙여 쓴 회사 형태
(company_form_split), 종합 판매업은 그 업종의 판매업이 있으면 넓히지 않음(general_retail_specific),
같은 약한 낱말의 관념 상한(x3_same_weak_cap), 기능어 les(famous_function_word). 식별력 셋은 엔진
모델(load_distinctiveness(engine=True))에만, 기본 적재·유명 상표 확인 사본은 그대로. 되돌리기
MARKLENS_RULES=v1.4.12 는 넷을 끈다.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from src import name_words as nw
from src import rules
from src.axes import distinctiveness as dx
from src.axes import goods_map as gm
from src.axes import x3_pieces
from src.axes.pair_axes import compute_pair_axes

from scripts import pairs_features as pf

ENVS = (rules.ENV, rules.ITEMS_ENV, "MARKLENS_FAMOUS_TOKENS", "MARKLENS_X3_SCORER")
GOODS_MAP = Path(__file__).resolve().parents[2] / "shared" / "goods_map" / "goods_map.json.gz"
BAKERY = frozenset({"G0301", "S2003"})
# 업종 세트의 실제 유사군(shared/goods_map/business_presets.json) — 옷가게는 종합 판매업 S2090 과
# 의류 판매업 S2043·S2045, 편의점·마트는 S2090 하나
CLOTHING = frozenset({"G430301", "G430305", "G450101", "G450102", "G4502", "G4503", "G450401",
                      "G4513", "S2043", "S2045", "S2090"})
CONVENIENCE = frozenset({"S2090"})


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ENVS:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(scope="module")
def goods_map():
    if not GOODS_MAP.exists():
        pytest.skip("변환표 없음")
    return gm.load_goods_map(GOODS_MAP)


def _model(goods_map, *, engine: bool = True) -> dx.Distinctiveness:
    return dx.build(dx.read_stats(dx.resolve_stats_path()), goods_map=goods_map, engine=engine)


# --------------------------------------------------------------- company_form_split (M-3)

@pytest.mark.parametrize(("name", "split"), [
    ("마크렌즈주식회사", "마크렌즈 주식회사"), ("주식회사마크렌즈", "주식회사 마크렌즈"),
    ("블루협동조합", "블루 협동조합"), ("마크렌즈 재단법인", "마크렌즈 재단법인"),
    ("주식회사", "주식회사"), ("(주)블루커피", "(주)블루 커피")])
def test_attached_company_forms_are_split_in_the_engine_model(goods_map, name, split):
    assert _model(goods_map).split_goods_suffix(name) == split


def test_split_company_forms_are_caught_by_the_rule_and_the_dropped_words(goods_map):
    engine = _model(goods_map)
    judged = {j.token: j.reasons for j in engine.judge_name("블루협동조합")}
    assert judged["협동조합"] == (dx.COMPANY_FORM_REASON,)  # 회사 형태 규칙(v1.4.11)
    dropped = nw.dropped_words(engine.split_goods_suffix("마크렌즈주식회사"))
    assert nw.DroppedWord("주식회사", nw.DROPPED_COMPANY) in dropped  # 화면의 뺀 낱말
    assert [j.token for j in engine.judge_name("마크렌즈주식회사")] == ["마크렌즈"]


def test_company_split_only_in_the_engine_model_and_off_on_rollback(goods_map, monkeypatch):
    plain = _model(goods_map, engine=False)
    assert plain.split_goods_suffix("마크렌즈주식회사") == "마크렌즈주식회사"
    copy = _model(goods_map).without_no_split()  # 유명 상표 확인에 넘기는 사본
    assert copy.split_goods_suffix("마크렌즈주식회사") == "마크렌즈주식회사"
    monkeypatch.setenv(rules.ENV, "v1.4.12")
    assert _model(goods_map).split_goods_suffix("마크렌즈주식회사") == "마크렌즈주식회사"


# --------------------------------------------------------- general_retail_specific (M-5②)

def test_general_retail_does_not_widen_when_the_set_has_its_own_retail_codes(goods_map,
                                                                              monkeypatch):
    engine = _model(goods_map)
    coffee = engine.judge("커피", CLOTHING)
    assert not any(reason.startswith("3호") for reason in coffee.reasons)
    # 통계로 흔한 말(일반어·다수 등록)은 업종을 보지 않으므로 여전히 약하다(한계 정리 M-5)
    assert coffee.score < dx.THETA
    assert any(reason.startswith("다수 등록") for reason in coffee.reasons)
    # 편의점·마트(종합 판매업 S2090 하나)는 그대로 — v1.4.12(A2)처럼 3호
    for word in ("커피", "마카롱"):
        assert engine.judge(word, CONVENIENCE).reasons[0].startswith("3호 기술적 표장")
    coffee_term = dx.DESCRIPTIVE_TERMS["커피"]
    assert not engine.retail_sells(coffee_term, CLOTHING)
    assert engine.retail_sells(coffee_term, CONVENIENCE)
    # 유명 상표 확인 사본·기본 적재·되돌리기는 v1.4.12 판정
    assert engine.without_no_split().judge("커피", CLOTHING).reasons[0].startswith("3호")
    assert _model(goods_map, engine=False).judge("커피", CLOTHING).reasons[0].startswith("3호")
    monkeypatch.setenv(rules.ENV, "v1.4.12")
    assert _model(goods_map).judge("커피", CLOTHING).reasons[0].startswith("3호")


def test_general_retail_specific_reads_only_the_query_codes_in_a_pair(goods_map, monkeypatch):
    """쌍은 질의 ∪ 후보 업종으로 판정하지만 "그 업종의 판매업 유사군이 따로 있는가"는 질의의
    유사군만 — 편의점 + 마카롱이 후보 업종(의류 판매업 S2043) 때문에 식별력 있는 말이 되지
    않는다."""
    engine = _model(goods_map)
    clothing_retail = frozenset({"S2043"})
    pair = CONVENIENCE | clothing_retail
    with dx.query_goods(CONVENIENCE):
        assert engine.judge("마카롱", pair).reasons[0].startswith("3호 기술적 표장")
    with dx.query_goods(CLOTHING):  # 옷가게 질의는 그대로 넓히지 않음
        assert not any(r.startswith("3호") for r in engine.judge("커피", pair).reasons)
    axes = compute_pair_axes("블루 마카롱", "마카롱 정원", model=engine, goods_a=CONVENIENCE,
                             goods_b=clothing_retail)
    assert "마카롱" in axes.generic
    # 질의에 S2090 이 없으면(업종을 고르지 않은 질의, 카페 세트의 S2005 처럼 그 업종의 판매업만
    # 있는 질의) 후보의 S2090 으로 넓히는 쌍 판정은 v1.4.12 와 같다
    monkeypatch.setenv(rules.ENV, "v1.4.12")
    old = _model(goods_map)
    monkeypatch.delenv(rules.ENV)
    for query in (None, frozenset({"S2005"}), clothing_retail):
        for codes in (pair, CLOTHING, frozenset({"S2090", "S2007"}), frozenset({"S2090", "S2005"})):
            with dx.query_goods(query):
                for word in ("마카롱", "커피", "bistro", "fast", "만두", "침대", "안경"):
                    assert engine.judge(word, codes) == old.judge(word, codes), (word, query, codes)


def test_training_features_read_the_query_codes_like_the_service(goods_map):
    """학습 특징(pairs_features.name_axes)도 A(질의 자리)의 유사군만으로 general_retail_specific 을
    본다 — 서비스 compute_pair_axes 와 같게(2026-12-02). A 를 주지 않으면 예전처럼 합집합으로."""
    engine = _model(goods_map)
    clothing_retail = frozenset({"S2043"})
    service = compute_pair_axes("블루 마카롱", "마카롱 정원", model=engine, goods_a=CONVENIENCE,
                                goods_b=clothing_retail)
    union = CONVENIENCE | clothing_retail
    row = pf.name_axes("블루 마카롱", "마카롱 정원", union, engine, CONVENIENCE)
    assert "마카롱" in service.generic and "마카롱" in row["weak_a"].split(";")
    old = pf.name_axes("블루 마카롱", "마카롱 정원", union, engine)  # A 없이 — 합집합으로
    assert "마카롱" not in old["weak_a"].split(";")


# --------------------------------------------------------------- famous_function_word (F-9)

def test_les_is_an_english_function_word_not_a_famous_exception(goods_map, monkeypatch):
    engine = _model(goods_map)
    for goods in (None, BAKERY):
        judged = engine.judge("les", goods)
        assert (judged.score, judged.reasons) == (0.0, (dx.FUNCTION_WORD_REASON,))
    assert engine.judge("tous", BAKERY).reasons == ("유명 브랜드",)  # 나머지 표기는 그대로
    assert engine.without_no_split().judge("les", BAKERY).reasons == ("유명 브랜드",)
    monkeypatch.setenv(rules.ENV, "v1.4.12")
    assert _model(goods_map).judge("les", BAKERY).reasons == ("유명 브랜드",)


# --------------------------------------------------------------- x3_same_weak_cap (M-11)

def test_cap_texts_only_when_the_weak_word_is_the_same_string_in_both_names():
    capped = x3_pieces.cap_texts("Ember Coffee", "PAIK'S COFFEE", frozenset({"coffee"}))
    assert capped is not None and "coffee" not in " ".join(capped)
    # 번역어·동의어(같은 글자가 아님)는 상한 없음
    assert x3_pieces.cap_texts("안녕 달걀", "HELLO EGG", frozenset({"달걀", "egg"})) is None
    # 한쪽이 그 낱말뿐이면 상한 없음(이름 전체 비교)
    assert x3_pieces.cap_texts("Coffee", "PAIK'S COFFEE", frozenset({"coffee"})) is None
    assert x3_pieces.cap_texts("Ember Coffee", "PAIK'S COFFEE", frozenset()) is None


def test_score_does_not_exceed_the_rest_when_capped():
    """가짜 임베딩 — coffee 가 든 글자끼리는 같은 방향, 나머지 글자는 서로 직각."""
    basis = {"coffee": np.array([1.0, 0.0, 0.0])}

    def vector(text: str) -> np.ndarray:
        if "coffee" in text:
            return basis["coffee"]
        return np.array([0.0, 1.0, 0.0]) if "ember" in text else np.array([0.0, 0.0, 1.0])

    weak = frozenset({"coffee"})
    pieces_b = x3_pieces.name_pieces("PAIK'S COFFEE", weak)
    plain = x3_pieces.score("Ember Coffee", "PAIK'S COFFEE", weak, pieces_b, vector=vector,
                            baseline=0.1753)
    capped = x3_pieces.score("Ember Coffee", "PAIK'S COFFEE", weak, pieces_b, vector=vector,
                             baseline=0.1753, same_weak_cap=True)
    assert plain is not None and capped is not None and capped < plain
    rest = x3_pieces.similarity(*x3_pieces.cap_texts("Ember Coffee", "PAIK'S COFFEE", weak),
                                vector=vector, baseline=0.1753)
    assert capped == min(plain, rest)


def test_cap_follows_the_rules_item(monkeypatch):
    assert rules.enabled("x3_same_weak_cap")
    monkeypatch.setenv(rules.ENV, "v1.4.12")
    assert not rules.enabled("x3_same_weak_cap")
