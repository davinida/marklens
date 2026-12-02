"""엔진 규칙 v1.4.11 — 식별력 판정의 정리 다섯(통합 모델 설계 §7-20, 식별력 설계 §12) — 과
v1.4.12 — (3)(4)가 잘못 좁힌 두 갈래의 보정(§7-21, 식별력 설계 §13): 음식 제공 서비스 유사군이 있는
질의의 먹고 마시는 상품 1호(food_service_generic), 종합 판매업(S2090)은 35류의 3호를 좁히지 않음
(general_retail_descriptive).

다섯 항목은 엔진의 채점·관념 캐시·학습 특징이 켠 모델에만 쓴다(load_distinctiveness(engine=True)).
기본 적재와 유명 상표 확인(잠긴 판정 모듈·등록부 만들기)에 넘기는 모델은 v1.4.9 판정 그대로다.

- famous_common_terms: 보통 낱말인 유명 낱말 12를 그 업종의 3호에(descriptive_terms_added.json —
  2026-11-30 사람 결정으로 17 가운데 hyundai·eleven·toss·토스·compose 를 뺌)
- company_forms: 회사 형태 낱말은 업종 불문 식별력 없는 말
- generic_name_codes: 1호를 질의의 유사군으로 — 카페 세트의 '나무'(31류 G0212)는 1호가 아님
- retail_descriptive_codes: 35류로만 맞는 3호는 질의의 35류 유사군이 그 낱말의 류(35 말고)의 상품을
  파는 판매업일 때만 — 의류 세트의 '커피'는 3호가 아님
- famous_piece_generic: 유명 표기의 v1.4.9 조각이 쌍의 공통 약한 낱말이면 그 쌍만 조각으로 견줌
  (엽기떡볶이 ↔ … 떡볶이), 그 밖에는 유명 표기를 쪼개지 않음(투썸플레이스)

백엔드 시험 환경은 MARKLENS_GOODS_MAP_PATH 를 작은 가짜로 바꾸므로(CLAUDE.md §5) 저장소의 변환표를
직접 읽어 모델을 만든다. 업종은 업종 세트 표(business_presets.json)의 유사군 코드를 그대로 적는다.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from src import rules
from src.axes import distinctiveness as dx
from src.axes import goods_map as gm
from src.axes.pair_axes import compute_pair_axes

ENVS = (rules.ENV, rules.ITEMS_ENV, "MARKLENS_FAMOUS_TOKENS", "MARKLENS_X3_SCORER")
REPO_ROOT = Path(__file__).resolve().parents[2]
GOODS_MAP = REPO_ROOT / "shared" / "goods_map" / "goods_map.json.gz"
CAFE = frozenset({"G0301", "G0502", "S120602", "S2005"})
CLOTHING = frozenset({"G430301", "G430305", "G450101", "G450102", "G4502", "G4503", "G450401",
                      "G4513", "S2043", "S2045", "S2090"})
CONVENIENCE = frozenset({"S2090"})
COFFEE_RETAIL = frozenset({"S2005"})  # 가공된 커피 판매업 …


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
    """지금 환경 변수의 규칙으로 새로 만든 모델(프로세스 캐시를 쓰지 않는다)."""
    return dx.build(dx.read_stats(dx.resolve_stats_path()), goods_map=goods_map, engine=engine)


def _reasons(model, token, goods=None) -> tuple[str, ...]:
    return model.judge(token, goods).reasons


# --------------------------------------------------------------------------- 판·적재


def test_engine_model_turns_on_the_v1411_items_only_for_the_engine(goods_map):
    engine, plain = _model(goods_map), _model(goods_map, engine=False)
    assert engine.engine_items == frozenset(rules.ITEMS_V1411 + rules.ITEMS_V1412
                                            + ("company_form_split", "general_retail_specific",
                                               "famous_function_word"))
    assert plain.engine_items == frozenset() and plain.no_split == frozenset()
    famous = engine.without_no_split()  # 유명 상표 확인에 넘기는 사본
    assert famous.engine_items == frozenset() and famous.added_terms == {}
    assert famous.no_split == frozenset() and famous.stats is engine.stats
    assert dx.load_distinctiveness().engine_items == frozenset()  # 기본 적재는 그대로


def test_rollback_and_single_items(monkeypatch, goods_map):
    monkeypatch.setenv(rules.ENV, "v1.4.10")
    rolled = _model(goods_map)
    assert rolled.engine_items == frozenset() and rolled.no_split  # v1.4.10 의 접미어 예외만
    monkeypatch.setenv(rules.ENV, rules.CURRENT)  # 항목 변수는 가장 새 판에서만 읽는다
    monkeypatch.setenv(rules.ITEMS_ENV, "famous_no_split,company_forms")
    assert _model(goods_map).engine_items == frozenset({"company_forms"})
    monkeypatch.setenv(rules.ITEMS_ENV, "company_forms")  # 접미어 예외를 끄면 no_split 도 없음
    single = _model(goods_map)
    assert single.engine_items == frozenset({"company_forms"}) and single.no_split == frozenset()


def test_legacy_famous_list_drops_the_registry_items(goods_map):
    legacy = dx.build(dx.read_stats(dx.resolve_stats_path()), goods_map=goods_map,
                      famous_mode="legacy", engine=True)
    assert "famous_common_terms" not in legacy.engine_items
    assert "famous_piece_generic" not in legacy.engine_items
    assert "company_forms" in legacy.engine_items


def test_load_cache_is_keyed_by_the_active_items(monkeypatch):
    new = dx.load_distinctiveness(engine=True)
    monkeypatch.setenv(rules.ENV, "v1.4.10")
    old = dx.load_distinctiveness(engine=True)
    assert old is not new and old.engine_items == frozenset()
    assert dx.load_distinctiveness(famous_no_split=True) is old  # v1.4.10 의 이름도 같은 모델


# ------------------------------------------------------------------- (1) 보통 낱말 유명 낱말


def test_added_terms_file_holds_the_twelve_approved_words():
    data = json.loads(dx.DEFAULT_ADDED_TERMS_PATH.read_text(encoding="utf-8"))
    assert data["version"] == dx.ADDED_TERMS_VERSION
    terms = data["terms"]
    assert set(terms) == {"apple", "애플", "당근", "olive", "cola", "카카오", "bbq", "자라",
                          "메가", "현대", "amazon", "아마존"}
    assert all(item["kind"] in dx.DESCRIPTIVE_KINDS and item["approved"] is True
               for item in terms.values())
    assert set(data["meta"]["뺀_낱말"]) == {"hyundai", "eleven", "toss", "토스", "compose"}
    added = dx.read_added_terms()
    # 원래 3호 목록의 낱말은 류를 합친다(apple 은 화장품 3류·건강식품 5류가 더해짐)
    assert dx.DESCRIPTIVE_TERMS["apple"].classes < added["apple"].classes
    assert {3, 5} <= added["apple"].classes and added["amazon"].absolute


def test_common_famous_words_use_the_added_terms(goods_map):
    engine, plain = _model(goods_map), _model(goods_map, engine=False)
    assert _reasons(plain, "amazon", CAFE) == ("유명 브랜드",)
    assert _reasons(engine, "amazon", CAFE) == ("3호 기술적 표장(절대):산지",)
    # 브랜드의 업종과 겹치면 유명 예외 그대로(겹침 규칙 — 식별력 설계 §10)
    assert _reasons(engine, "메가", CAFE) == ("유명 브랜드",)
    # 원래 항목에 합친 류(화장품 3류) — 화장품 세트(G1201·S120907·S128302·S2012)
    cosmetics = frozenset({"G1201", "S120907", "S128302", "S2012"})
    assert _reasons(plain, "apple", cosmetics) == ("3호 기술적 표장:원재료(류 35)",)
    assert _reasons(engine, "apple", cosmetics) == ("3호 기술적 표장:원재료(류 3,35)",)


# --------------------------------------------------------------------------- (2) 회사 형태


@pytest.mark.parametrize("token", sorted(dx.COMPANY_FORMS))
def test_company_forms_are_weak_in_every_industry(goods_map, token):
    engine = _model(goods_map)
    for goods in (None, CAFE, CLOTHING):
        judged = engine.judge(token, goods)
        assert judged.score < engine.theta and dx.COMPANY_FORM_REASON in judged.reasons


def test_company_forms_inside_a_name(goods_map):
    engine, plain = _model(goods_map), _model(goods_map, engine=False)
    assert [j.token for j in engine.judge_name("마크렌즈 협동조합")] == ["마크렌즈", "협동조합"]
    assert engine.weak_tokens("마크렌즈 협동조합") == frozenset({"협동조합"})
    assert plain.weak_tokens("마크렌즈 협동조합") == frozenset()
    # 기호로 쓴 회사 형태는 낱말이 되지 않는다(X1 이 지우고 화면의 뺀 낱말은 "(주)"). 붙여 쓴 꼴은
    # v1.4.13(company_form_split, 2026-12-02)부터 엔진 모델에서 낱말로 뗀다 — test_rules_v1413.py
    assert [j.token for j in engine.judge_name("(주)마크렌즈 ㈜한빛")] == ["마크렌즈", "한빛"]
    assert [j.token for j in engine.judge_name("마크렌즈협동조합")] == ["마크렌즈", "협동조합"]
    assert [j.token for j in plain.judge_name("마크렌즈협동조합")] == ["마크렌즈협동조합"]


# --------------------------------------------------------------------------- (3) 1호


def test_generic_names_need_an_overlapping_similarity_code(goods_map):
    engine, plain = _model(goods_map), _model(goods_map, engine=False)
    # 나무(31류 G0212) — 카페 세트는 31류를 걸치지만 유사군이 겹치지 않는다
    assert _reasons(plain, "나무", CAFE) == ("1호 보통명칭",)
    assert "1호 보통명칭" not in _reasons(engine, "나무", CAFE)
    assert engine.judge("나무", CAFE).score >= engine.theta
    # 유사군이 겹치면 그대로 1호, 업종 없으면 전역
    assert "1호 보통명칭" in _reasons(engine, "커피", CAFE)
    assert engine.is_generic_name("나무", frozenset({"G0212"}))
    assert engine.is_generic_name("나무", None)


# --------------------------------------------------------------------------- (4) 35류의 3호


def test_retail_only_descriptive_terms_need_a_retail_code_that_sells_it(goods_map):
    engine, plain = _model(goods_map), _model(goods_map, engine=False)
    assert _reasons(plain, "커피", CLOTHING) == ("3호 기술적 표장:원재료(류 35)",)
    # 의류 세트에는 종합 판매업 S2090(백화점업 등)도 들어 있다 — v1.4.12(A2)에서는 다시 3호였고,
    # v1.4.13(general_retail_specific)부터 의류 판매업 유사군이 따로 있어 넓히지 않는다
    # (test_rules_v1413.py)
    clothing_retail = CLOTHING - CONVENIENCE
    assert not any(r.startswith("3호") for r in _reasons(engine, "커피", clothing_retail))
    assert not any(r.startswith("3호") for r in _reasons(engine, "커피", CLOTHING))
    # 편의점·마트(S2090)는 종합 판매업 — v1.4.12(A2)부터 v1.4.10 처럼 3호
    assert _reasons(engine, "커피", CONVENIENCE)[0].startswith("3호 기술적 표장")
    # 커피를 파는 판매업(S2005)이면 그대로 3호, 35류 밖의 류로 맞으면 그대로
    assert _reasons(engine, "커피", COFFEE_RETAIL) == ("3호 기술적 표장:원재료(류 35)",)
    assert _reasons(engine, "커피", CAFE)[0].startswith("3호 기술적 표장:원재료(류 30,35,43)")
    # 판매업이 파는 상품의 류로 견주므로 영문 낱말도 같다(coffee ↔ 가공된 커피 판매업 → 30류)
    assert _reasons(engine, "coffee", COFFEE_RETAIL) == ("3호 기술적 표장:원재료(류 35)",)
    assert not any(r.startswith("3호") for r in _reasons(engine, "coffee", clothing_retail))
    coffee = dx.DESCRIPTIVE_TERMS["커피"]
    assert engine.retail_sells(coffee, COFFEE_RETAIL)
    assert not engine.retail_sells(coffee, clothing_retail)
    assert 30 in engine.retail_classes["S2005"] and engine.retail_classes["S2090"] == frozenset()
    # 35류에만 정해진 낱말(판매업 자체를 설명하는 말)은 좁히지 않는다
    for token in ("마트", "shop", "mall"):
        assert dx.DESCRIPTIVE_TERMS[token].classes == frozenset({35})
        assert _reasons(engine, token, CONVENIENCE) == _reasons(plain, token, CONVENIENCE)
        assert _reasons(engine, token, CONVENIENCE)[0].startswith("3호 기술적 표장")


# --------------------------------------------------------------------------- (5) 유명 표기 조각


def test_famous_pieces_are_used_only_for_a_shared_weak_word(goods_map):
    engine = _model(goods_map)
    assert engine.pair_names("떡볶이 독도", "땡초 동대문 엽기떡볶이") == (
        "떡볶이 독도", "땡초 동대문 엽기 떡볶이")
    assert engine.pair_names("메가 커피", "메가커피", CAFE) == ("메가 커피", "메가 커피")
    # 조각이 상대에 없거나 약하지 않으면 그대로 — 투썸플레이스는 쪼개지 않는다
    assert engine.pair_names("레이스 카페", "투썸플레이스", CAFE) == ("레이스 카페",
                                                                  "투썸플레이스")
    assert engine.pair_names("블루 하우스", "컴포즈커피", CAFE) == ("블루 하우스", "컴포즈커피")
    assert engine.split_goods_suffix("투썸플레이스") == "투썸플레이스"
    # 같은 문자의 글자가 붙은 곳은 나누지 않는다(동대문엽기떡볶이 안의 엽기떡볶이)
    assert engine.pair_names("떡볶이 천국", "동대문엽기떡볶이") == ("떡볶이 천국",
                                                              "동대문엽기 떡볶이")


def test_famous_pieces_give_the_v149_comparison(monkeypatch, goods_map):
    """조각으로 견준 쌍의 축은 v1.4.9 와 같다(떡볶이가 양쪽에서 빠짐), v1.4.10 은 품음 0.96."""
    yupgi = "땡초 동대문 엽기떡볶이"
    pairs = (("떡볶이 독도", yupgi, None), ("맛있는 떡볶이", yupgi, None),
             ("메가 커피", "메가커피", CAFE))
    new = {p: compute_pair_axes(p[0], p[1], model=_model(goods_map), goods_a=p[2], goods_b=p[2])
           for p in pairs}
    monkeypatch.setenv(rules.ENV, "v1.4.9")
    old = {p: compute_pair_axes(p[0], p[1], model=_model(goods_map), goods_a=p[2], goods_b=p[2])
           for p in pairs}
    monkeypatch.setenv(rules.ENV, "v1.4.10")
    mid = {p: compute_pair_axes(p[0], p[1], model=_model(goods_map), goods_a=p[2], goods_b=p[2])
           for p in pairs}
    for p in pairs:
        assert (new[p].x1_raw, new[p].x2_text_raw, new[p].generic) == (
            old[p].x1_raw, old[p].x2_text_raw, old[p].generic), p
    assert mid[pairs[0]].x1_raw == pytest.approx(0.96) and new[pairs[0]].x1_raw < 0.5
    assert {(r.token, r.side) for r in new[pairs[0]].removed} >= {("떡볶이", "both")}


# ------------------------------------------------------------- v1.4.12 (A1) 음식 제공 서비스


PIZZA = frozenset({"G0206", "S080101", "S120602"})  # 피자집 세트(피자가게업 S120602)
SOFTWARE = frozenset({"G390802", "S123301"})


def _v1411(monkeypatch, goods_map):
    monkeypatch.setenv(rules.ENV, "v1.4.11")
    model = _model(goods_map)
    monkeypatch.delenv(rules.ENV)
    return model


def test_food_service_codes_are_class_43_food_services(goods_map):
    """음식 제공 서비스 유사군은 변환표에서 확인한 값(지어내지 않음) — 43류 음식점업·주점업."""
    names = {code: [e.name for e in goods_map.entries
                    if code in e.similarity_codes and e.nice_class == 43]
             for code in dx.FOOD_SERVICE_CODES}
    assert "간이음식점업" in names["S120602"] and len(names["S120602"]) > 100
    assert any("주점" in name for name in names["S120603"])
    assert dx.FOOD_CLASSES == frozenset({29, 30, 32, 33})


def test_food_service_queries_see_menu_names_as_generic(monkeypatch, goods_map):
    old, new = _v1411(monkeypatch, goods_map), _model(goods_map)
    for token, goods in (("오징어튀김", PIZZA), ("파스타", CAFE)):
        assert "1호 보통명칭" not in _reasons(old, token, goods)
        assert _reasons(new, token, goods)[0] == "1호 보통명칭"
    # 31류(살아 있는 식물 — 나무)는 그대로 식별력 있음, 음식 제공 서비스가 없는 업종도 그대로
    assert new.judge("나무", CAFE).score >= new.theta
    assert new.judge("컴퓨터", SOFTWARE).score >= new.theta


# ------------------------------------------------------------- v1.4.12 (A2) 종합 판매업


def test_general_retail_codes_from_the_goods_map(goods_map):
    assert dx.general_retail_codes(goods_map) == frozenset({"S2090"})


def test_general_retail_keeps_the_v1410_descriptive_terms(monkeypatch, goods_map):
    old, new = _v1411(monkeypatch, goods_map), _model(goods_map)
    for token in ("마카롱", "만두"):
        assert not any(r.startswith("3호") for r in _reasons(old, token, CONVENIENCE))
        assert _reasons(new, token, CONVENIENCE)[0].startswith("3호 기술적 표장")
    # 상품이 적힌 판매업은 (4) 그대로 — 의류 판매업 + 커피는 3호 아님, 소프트웨어(치즈 Ch_z)도
    assert not any(r.startswith("3호") for r in _reasons(new, "커피", CLOTHING - CONVENIENCE))
    chz = frozenset({"G390802", "S1233", "S123301"})
    assert not any(r.startswith("3호") for r in _reasons(new, "치즈", chz))


def test_goods_key_cache_keeps_the_same_judgement(goods_map):
    """2026-11-30 B5 — 유사군 열쇠를 집합마다 한 번만 만들어도 판정은 같다(목록·집합·소문자
    모두)."""
    model = _model(goods_map)
    codes = ["s120602", " G0502 ", "S2090"]
    expected = frozenset({"S120602", "G0502", "S2090"})
    assert model._goods_key(frozenset(codes)) == expected  # noqa: SLF001
    assert model._goods_key(codes) == model._goods_key(frozenset(codes))  # noqa: SLF001
    for token in ("커피", "파스타", "마카롱", "coffee"):
        listed = model.judge(token, codes)
        fresh = _model(goods_map).judge(token, frozenset(codes))
        assert listed == fresh == model.judge(token, frozenset(codes))
    name = "맛있는 커피 전문점"
    assert dx._name_tokens(name) == tuple(dx.normalize_name(name))  # noqa: SLF001
