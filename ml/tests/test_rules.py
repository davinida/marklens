"""엔진 규칙의 판(src/rules.py — 통합 모델 설계 §7-18·§7-20·§7-23·§7-24)과 v1.4.10 항목 가운데
식별력·철자 쪽(v1.4.11 의 식별력 정리 다섯·v1.4.12 의 보정 둘은 test_distinct_cleanup.py, v1.4.13 의
넷은 test_rules_v1413.py, v1.4.14 의 다섯은 test_rules_v1414.py).

- 판: 기본 v1.4.14, v1.4.13·v1.4.12·v1.4.11·v1.4.10 은 그 판의 항목만, MARKLENS_RULES=v1.4.9 는
  모두 끔, 예전 되돌리기(유명 예외 낱말 legacy·관념 점수 minilm)가 켜져 있으면 따로 주지 않아도
  v1.4.9, 모르는 값은 기동을 막음. 항목만 켜기
  (MARKLENS_RULES_ITEMS)는 측정 전용.
- short_spelling(1절): 요부 낱말이 둘 이상인 이름에서 짧은 낱말 하나가 상대와 한 글자만 다른 것은
  철자 축의 낱말 비교에 쓰지 않는다 — "둥근 별빛" ↔ "당근". 글자 그대로 같으면 그대로.
- famous_no_split(4절): 유명 예외 낱말(등록부 기준 목록)은 상품 접미어 분리로 쪼개지 않는다 —
  엔진의 채점과 학습 특징만 켠다(load_distinctiveness(famous_no_split=True)). 기본 적재와 유명
  상표 확인(잠긴 판정 모듈·등록부 만들기)에 넘기는 모델은 예전처럼 나눈다.
영문명 관념 캐시(x3_english_names)는 backend/tests/test_x3_labse_engine.py. 관념의 두 낱말 상한
(x3_weak_pair)은 시험했지만 넣지 않았다(통합 모델 설계 §7-18 2절).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from src import rules
from src.axes import distinctiveness as dx
from src.axes import goods_map as gm
from src.axes.pair_axes import compute_pair_axes
from src.axes.x2_ortho import orthographic_similarity

ENVS = (rules.ENV, rules.ITEMS_ENV, "MARKLENS_FAMOUS_TOKENS", "MARKLENS_X3_SCORER")
REPO_ROOT = Path(__file__).resolve().parents[2]
GOODS_MAP = REPO_ROOT / "shared" / "goods_map" / "goods_map.json.gz"


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ENVS:
        monkeypatch.delenv(name, raising=False)


# --------------------------------------------------------------------------- 판


def test_default_is_v1416_with_every_item():
    assert rules.rules_mode() == rules.CURRENT == "v1.4.16"
    assert rules.active_items() == frozenset(rules.ITEMS)
    assert all(rules.enabled(item) for item in rules.ITEMS)
    assert rules.ITEMS == (rules.ITEMS_V1410 + rules.ITEMS_V1411 + rules.ITEMS_V1412
                           + rules.ITEMS_V1413 + rules.ITEMS_V1414 + rules.ITEMS_V1416)
    assert rules.ITEMS_V1416 == ("descriptive_cap",)  # §7-26
    assert rules.TRIAL_ITEMS == ()
    assert rules.MODE_ITEMS["v1.4.14"] == rules.ITEMS[:-1]
    assert rules.ITEMS_V1413 == ("company_form_split", "general_retail_specific",
                                 "x3_same_weak_cap", "famous_function_word")
    assert rules.ITEMS_V1414 == ("latin_confusables", "syllable_join", "x1_inner_contain",
                                 "x1_swapped_order", "company_form_pools")
    assert not set(rules.ITEMS_V1414) & set(rules.ITEMS_V1410 + rules.ITEMS_V1411
                                            + rules.ITEMS_V1412 + rules.ITEMS_V1413)
    assert not set(rules.ITEMS_V1411) & set(rules.ITEMS_V1410)
    assert not set(rules.ITEMS_V1412) & (set(rules.ITEMS_V1410) | set(rules.ITEMS_V1411))
    assert not set(rules.ITEMS_V1413) & set(rules.ITEMS_V1410 + rules.ITEMS_V1411
                                            + rules.ITEMS_V1412)


def test_v1414_rollback_turns_off_only_the_descriptive_cap(monkeypatch):
    """v1.4.14 판(되돌리기 MARKLENS_RULES=v1.4.14 — 계수 JSON v1.4.15)은 v1.4.16 의 descriptive_cap
    만 끈다(§7-26)."""
    monkeypatch.setenv(rules.ENV, "v1.4.14")
    assert rules.active_items() == frozenset(rules.ITEMS) - {"descriptive_cap"}
    assert not rules.enabled("descriptive_cap") and rules.enabled("company_form_pools")


def test_v1413_turns_on_its_own_items(monkeypatch):
    """v1.4.13 판(되돌리기 MARKLENS_RULES=v1.4.13)은 v1.4.14 의 다섯을 끈다."""
    monkeypatch.setenv(rules.ENV, "v1.4.13")
    assert rules.active_items() == frozenset(rules.ITEMS_V1410 + rules.ITEMS_V1411
                                             + rules.ITEMS_V1412 + rules.ITEMS_V1413)
    assert not any(rules.enabled(item) for item in rules.ITEMS_V1414)
    monkeypatch.setenv(rules.ITEMS_ENV, "short_spelling")  # 항목 변수는 가장 새 판에서만
    assert rules.enabled("x3_same_weak_cap")


def test_v1412_turns_on_its_own_items(monkeypatch):
    """v1.4.12 판(되돌리기 MARKLENS_RULES=v1.4.12)은 v1.4.13 의 셋을 끈다."""
    monkeypatch.setenv(rules.ENV, "v1.4.12")
    assert rules.active_items() == frozenset(rules.ITEMS_V1410 + rules.ITEMS_V1411
                                             + rules.ITEMS_V1412)
    assert not any(rules.enabled(item) for item in rules.ITEMS_V1413 + rules.ITEMS_V1414)


def test_v1410_turns_on_only_its_own_items(monkeypatch):
    """v1.4.10 판은 그 판의 항목만 — v1.4.11 의 식별력 정리 다섯은 끔. 항목 변수는 가장 새 판에서만
    읽는다."""
    monkeypatch.setenv(rules.ENV, "v1.4.10")
    assert rules.active_items() == frozenset(rules.ITEMS_V1410)
    assert not any(rules.enabled(item) for item in
                   rules.ITEMS_V1411 + rules.ITEMS_V1412 + rules.ITEMS_V1413 + rules.ITEMS_V1414)
    assert rules.enabled("short_spelling")
    monkeypatch.setenv(rules.ITEMS_ENV, "short_spelling")
    assert rules.active_items() == frozenset(rules.ITEMS_V1410)


def test_v1411_turns_on_its_own_items(monkeypatch):
    """v1.4.11 판은 v1.4.10·v1.4.11 의 항목만 — v1.4.12 의 보정 둘은 끔(되돌리기
    MARKLENS_RULES=v1.4.11)."""
    monkeypatch.setenv(rules.ENV, "v1.4.11")
    assert rules.active_items() == frozenset(rules.ITEMS_V1410 + rules.ITEMS_V1411)
    assert not any(rules.enabled(item) for item in
                   rules.ITEMS_V1412 + rules.ITEMS_V1413 + rules.ITEMS_V1414)


def test_rollback_turns_every_item_off(monkeypatch):
    monkeypatch.setenv(rules.ENV, " V1.4.9 ")
    assert rules.rules_mode() == rules.PREVIOUS
    assert rules.active_items() == frozenset()
    assert not any(rules.enabled(item) for item in rules.ITEMS)
    assert rules.rules_mode("v1.4.16") == rules.CURRENT  # 인자가 먼저


@pytest.mark.parametrize("name,value", [("MARKLENS_FAMOUS_TOKENS", "legacy"),
                                        ("MARKLENS_X3_SCORER", "MiniLM")])
def test_older_rollbacks_imply_v149(monkeypatch, name, value):
    """예전 되돌리기는 예전 판과 바이트까지 같은 응답이어야 해서 규칙도 v1.4.9 로 본다."""
    monkeypatch.setenv(name, value)
    assert rules.rules_mode() == rules.PREVIOUS and rules.active_items() == frozenset()
    monkeypatch.setenv(rules.ENV, "v1.4.16")  # 따로 주면 그것
    assert rules.rules_mode() == rules.CURRENT


def test_unknown_values_are_refused(monkeypatch):
    monkeypatch.setenv(rules.ENV, "v1.5")
    with pytest.raises(ValueError, match=rules.ENV):
        rules.rules_mode()
    monkeypatch.setenv(rules.ENV, "v1.4.16")
    monkeypatch.setenv(rules.ITEMS_ENV, "short_spelling, nope")
    with pytest.raises(ValueError, match="nope"):
        rules.active_items()
    with pytest.raises(ValueError):
        rules.enabled("nope")


def test_items_env_turns_on_only_the_listed_items(monkeypatch):
    monkeypatch.setenv(rules.ITEMS_ENV, "short_spelling,famous_no_split")
    assert rules.active_items() == frozenset({"short_spelling", "famous_no_split"})
    monkeypatch.setenv(rules.ITEMS_ENV, "")
    assert rules.active_items() == frozenset()
    monkeypatch.setenv(rules.ENV, "v1.4.9")  # 되돌리기에서는 항목 변수와 상관없이 모두 끔
    monkeypatch.setenv(rules.ITEMS_ENV, "short_spelling")
    assert rules.active_items() == frozenset()


# --------------------------------------------------------------------------- 1절 짧은 낱말


def test_short_word_one_letter_off_is_not_a_spelling_match():
    """요부 낱말 둘 이상 + 그 가운데 짧은 낱말(한글 2음절 이하) 하나가 한 글자만 다름 → 낱말 비교에
    안 씀(이름 전체 비교는 그대로). 대칭."""
    before = orthographic_similarity("둥근 별빛", "당근")
    after = orthographic_similarity("둥근 별빛", "당근", short_near=True)
    assert before == pytest.approx(0.8333, abs=1e-4)  # 낱말 '둥근' ↔ '당근' 한 글자 다름
    assert after < 0.75 and after == orthographic_similarity("당근", "둥근 별빛", short_near=True)
    assert after == pytest.approx(orthographic_similarity("둥근별빛", "당근"))  # 이름 전체


@pytest.mark.parametrize("a,b", [
    ("당근 별빛", "당근"),  # 글자 그대로 같으면 그대로
    ("둥근", "당근"),  # 낱말 하나뿐인 이름은 그대로
    ("스타벅스 커피", "스타박스"),  # 긴 낱말(4음절)은 그대로
])
def test_exact_or_single_or_long_words_keep_their_score(a, b):
    assert orthographic_similarity(a, b, short_near=True) == orthographic_similarity(a, b)


def test_short_latin_word_counts_up_to_four_characters():
    assert orthographic_similarity("gate hello", "game") == pytest.approx(0.75)
    assert orthographic_similarity("gate hello", "game", short_near=True) < 0.75
    # 다섯 글자 낱말은 짧은 낱말이 아니다
    assert (orthographic_similarity("gates hello", "games", short_near=True)
            == orthographic_similarity("gates hello", "games"))


def test_pair_axes_follow_the_rules_switch(monkeypatch):
    distinct = dx.load_distinctiveness()
    new = compute_pair_axes("둥근 별빛", "당근", model=distinct)
    monkeypatch.setenv(rules.ENV, "v1.4.9")
    old = compute_pair_axes("둥근 별빛", "당근", model=distinct)
    assert old.x2_text == pytest.approx(0.8333, abs=1e-4)
    assert new.x2_text < 0.75 and new.x1 == old.x1 and new.x3 == old.x3


# --------------------------------------------------------------------------- 4절 유명 표기


@pytest.fixture(scope="module")
def goods_map():
    """저장소의 변환표 그대로 — 백엔드 시험 환경은 MARKLENS_GOODS_MAP_PATH 를 작은 가짜로 바꾸므로
    (CLAUDE.md §5) 접미어 분리를 보는 시험은 파일을 직접 읽는다."""
    if not GOODS_MAP.exists():
        pytest.skip("변환표 없음")
    return gm.load_goods_map(GOODS_MAP)


def _model(goods_map, famous_mode: str | None = None, *,
           famous_no_split: bool = True) -> dx.Distinctiveness:
    """지금 환경 변수의 규칙으로 새로 만든 식별력 모델(프로세스 캐시를 쓰지 않는다) — 기본은
    엔진의 채점과 같게 접미어 분리 예외를 켠다."""
    return dx.build(dx.read_stats(dx.resolve_stats_path()), goods_map=goods_map,
                    famous_mode=famous_mode, famous_no_split=famous_no_split)


SPLIT_NOTATIONS = ("컴포즈커피", "이디야커피", "동대문엽기떡볶이", "엽기떡볶이", "코카콜라",
                   "투썸플레이스", "메가커피")


def test_famous_tokens_are_not_split_by_the_goods_suffix(goods_map):
    """등록부 기준 유명 예외 낱말 일곱(famous_tokens.json 의 split_in_engine)은 v1.4.10 에서 한
    낱말로 판정된다. 유명 예외 낱말이 아닌 이름은 예전처럼 나눈다."""
    distinct = _model(goods_map)
    for name in SPLIT_NOTATIONS:
        assert distinct.split_goods_suffix(name) == name
        judged = distinct.judge_name(name)
        assert [j.token for j in judged] == [name] and judged[0].reasons == ("유명 브랜드",)
    assert distinct.split_goods_suffix("블루커피") == "블루 커피"
    assert distinct.split_goods_suffix("투썸플레이스 케이크") == "투썸플레이스 케이크"


def test_famous_split_rollback_and_legacy_list(monkeypatch, goods_map):
    monkeypatch.setenv(rules.ENV, "v1.4.9")
    assert _model(goods_map).split_goods_suffix("투썸플레이스") == "투썸플 레이스"
    monkeypatch.delenv(rules.ENV)
    monkeypatch.setenv(rules.ITEMS_ENV, "short_spelling")
    assert _model(goods_map).split_goods_suffix("코카콜라") == "코카 콜라"
    monkeypatch.delenv(rules.ITEMS_ENV)
    # 옛 목록(legacy)에서는 예전처럼 나눈다 — 예전 되돌리기의 응답이 예전 판과 같게
    assert _model(goods_map, "legacy").split_goods_suffix("메가커피") == "메가 커피"


def test_load_cache_follows_the_rules(monkeypatch):
    """프로세스 캐시는 켬/끔마다 따로 — 판을 바꾸면 다른 모델."""
    new = dx.load_distinctiveness(famous_no_split=True)
    monkeypatch.setenv(rules.ENV, "v1.4.9")
    old = dx.load_distinctiveness(famous_no_split=True)
    assert old is not new and old.no_split == frozenset() and new.no_split == new.famous


def test_default_load_and_the_famous_check_keep_the_old_split(goods_map):
    """기본 적재(famous_no_split 없음)와 유명 상표 확인에 넘기는 사본은 예전처럼 나눈다 — 잠긴
    판정 모듈의 표기 조각(_notation_pieces)과 등록부 만들기가 v1.4.9 와 같은 분리를 본다."""
    assert dx.load_distinctiveness().no_split == frozenset()
    plain = _model(goods_map, famous_no_split=False)
    assert plain.split_goods_suffix("투썸플레이스") == "투썸플 레이스"
    engine = _model(goods_map)
    copy = engine.without_no_split()
    assert copy is not engine and copy.no_split == frozenset() and engine.no_split
    assert copy.split_goods_suffix("투썸플레이스") == "투썸플 레이스"
    assert copy.stats is engine.stats and copy.goods_names is engine.goods_names
    assert plain.without_no_split() is plain


def test_famous_tokens_file_still_records_the_seven_splits():
    """famous_tokens.json 의 split_in_engine 은 목록을 만든 때의 기록(v1.4.9 판정)이라 그대로 —
    v1.4.9 계수 파일의 sha256 이 그 파일에 묶여 있다."""
    import json

    data = json.loads(dx.DEFAULT_FAMOUS_TOKENS_PATH.read_text(encoding="utf-8"))
    assert {row["넣은_낱말"] for row in data["split_in_engine"]} == set(SPLIT_NOTATIONS)
