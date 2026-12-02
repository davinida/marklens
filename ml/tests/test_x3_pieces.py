"""관념 점수 v1.4.8(src/axes/x3_pieces.py — LaBSE + 결함 둘 수정 + DB 이름 조각 비교) 시험.

A. 규칙(가짜 임베더로도 의미 있는 것): 조각 규칙, 결함 수정(판정과 점수가 같은 글자), 질의는
   조각 내지 않음, 2차 비교 스크립트(ml/scripts/x3_scorer_compare2.py — 고치지 않음)의 M5·P0 과
   같은 값, score_many = score, compute_pair_axes 의 x3_scorer, 벡터 캐시.
B. 실제 모델(MARKLENS_FAKE_ML 이면 건너뜀): 관념 축 벤치마크 쌍을 새 점수로 — 단언값은 새 점수
   분포(유사 쌍 최소 0.820·비유사 최대 0.417, 2026-11-29)에 맞춘 0.8·0.45 다. 되돌리기 방식
   (MiniLM)의 단언 0.6·0.35 는 test_x3_semantic.py 에 그대로 있다.
"""

from __future__ import annotations

import os

import numpy as np
import pytest
from src import rules
from src.axes import x3_pieces as xp
from src.axes import x3_semantic as x3
from src.axes.distinctiveness import load_distinctiveness
from src.axes.pair_axes import clean_name, compute_pair_axes

FAKE_MODE = bool(os.environ.get("MARKLENS_FAKE_ML"))
real_model = pytest.mark.skipif(
    FAKE_MODE, reason="MARKLENS_FAKE_ML: 가짜 임베더 — 실제 모델 점수는 재지 않는다"
)

# 새 점수 분포에 맞춘 단언값(서비스 기준값이 아니다 — 서비스는 단독 규칙 0.8665·하한 0.7552)
SIMILAR_MIN = 0.8
DISSIMILAR_MAX = 0.45
SIMILAR = [
    ("왕", "KING"), ("사과", "APPLE"), ("별", "STAR"), ("바다", "OCEAN"), ("하늘", "SKY"),
    ("봄", "SPRING"), ("달", "MOON"), ("사랑", "LOVE"), ("나무", "TREE"), ("태양", "SUN"),
    ("꽃", "FLOWER"),
]
DISSIMILAR = [
    ("왕", "사과"), ("별", "커피"), ("바다", "나무"), ("사랑", "자동차"), ("하늘", "신발"),
    ("달", "의자"), ("꽃", "컴퓨터"), ("태양", "가방"),
]
NAME_PAIRS = [
    ("푸른 바다", "BLUE OCEAN 횟집"), ("고래", "whale"), ("하늘 정원", "SKY"),
    ("SKY", "하늘 정원"),
    ("카페 봄", "봄 커피"), ("the king", "KING burger"), ("사과 7", "APPLE"),
    ("커피 봄", "커피 엘쏘"),
    ("검은고양이", "BLACK CAT"), ("엘쏘", "사과"), ("사과", "엘쏘"), ("바다", "바다"),
]


@pytest.fixture(scope="module")
def distinct():
    return load_distinctiveness(with_goods=True)


def _names(distinct, a: str, b: str) -> tuple[str, str, frozenset[str]]:
    a = distinct.split_goods_suffix(clean_name(a))
    b = distinct.split_goods_suffix(clean_name(b))
    return a, b, distinct.pair_generic(a, b, None)


# --------------------------------------------------------------------------- A. 규칙


def test_pieces_drop_function_words_digits_single_letters_and_weak_singles():
    tokens = ["the", "blue", "ocean", "7", "x"]
    assert xp.pieces(tokens, frozenset({"blue"})) == [("blue", "ocean"), ("ocean",)]
    # 붙어 있는 두 낱말은 약한 낱말이 섞여도 된다 — 둘 다 빼지 않는 낱말이면
    assert xp.pieces(["푸른", "바다", "횟집"], frozenset({"횟집"})) == [
        ("푸른", "바다", "횟집"), ("푸른",), ("바다",), ("푸른", "바다"), ("바다", "횟집")]
    assert xp.pieces(["of", "7"], frozenset()) == []
    assert xp.pieces(["바다"], frozenset()) == [("바다",)]  # 글자가 같은 조각은 하나만


def test_pieces_equal_the_second_comparison_script():
    from scripts import x3_scorer_compare2 as x2

    cases = [(["the", "blue", "ocean", "7", "x"], frozenset({"blue"})),
             (["푸른", "바다", "횟집"], frozenset({"횟집"})), (["of", "7"], frozenset()),
             (["king", "of", "kings"], frozenset({"kings"})), (["검은고양이"], frozenset())]
    for tokens, weak in cases:
        assert xp.pieces(tokens, weak) == x2.pieces(tokens, weak)
    assert xp.FUNCTION_WORDS == x2.FUNCTION_WORDS


def test_score_equals_the_script_m5_p0(distinct):
    """같은 임베더·기준선이면 서비스 점수 = 2차 비교 스크립트의 combo_score("M5", "P0") — 결함 수정,
    조각, 글자가 같으면 1, 판정이 꺼지면 None 까지."""
    from scripts import x3_scorer_compare as xs
    from scripts import x3_scorer_compare2 as x2

    embedder = x3.FakeEmbedder()
    space = xs.Space(embedder, 0.0)
    cache: dict[str, np.ndarray] = {}

    def vector(text: str) -> np.ndarray:
        if text not in cache:
            cache[text] = embedder.embed_many([text])[0]
        return cache[text]

    for raw_a, raw_b in NAME_PAIRS:
        a, b, generic = _names(distinct, raw_a, raw_b)
        query = x2.Named(a, x2.weak_of(distinct, a))
        db = x2.Named(b, x2.weak_of(distinct, b))
        pair = x2.Pair2(a, b, generic)
        space.prepare(set(query.texts + db.texts + [x2.text_of(query.tokens)]
                          + list(pair.texts("P0") or ())))
        expected = x2.combo_score("M5", "P0", pair, query, db, space)
        got = xp.score(a, b, generic, xp.pieces_for(b, distinct), vector=vector, baseline=0.0)
        if expected is None:
            assert got is None, (raw_a, raw_b)
        else:
            assert got == pytest.approx(expected, abs=1e-9), (raw_a, raw_b)


def test_fix_compares_full_names_when_a_side_has_no_word_left(distinct):
    """약한 낱말을 뺀 뒤 한쪽에 사전어가 없으면 양쪽 이름 전체로 — v1.4.7 은 0점이었다."""
    a, b, generic = "커피 봄", "커피 엘쏘", frozenset({"커피"})
    assert xp.pair_texts(a, b, generic) == ("커피 봄", "커피 엘쏘")
    assert x3.semantic_similarity(a, b, extra_generic=generic) == 0.0
    # 양쪽에 사전어가 남으면 약한 낱말을 뺀 글자끼리
    assert xp.pair_texts("커피 봄", "봄 엘쏘", generic) == ("봄", "봄 엘쏘")
    assert xp.pair_texts("엘쏘", "사과", frozenset()) is None  # 판정은 이름 전체로 — 꺼지면 None
    score = xp.score(a, b, generic, xp.pieces_for(b, distinct))
    assert score is not None and score > 0.0


def test_query_is_not_split_into_pieces(distinct):
    """DB 이름만 조각 낸다 — 질의가 DB 이름의 조각과 같으면 1, 거꾸로는 아니다."""
    pieces = xp.pieces_for("푸른 고래", distinct)
    assert "고래" in pieces.texts
    assert xp.score("고래", "푸른 고래", frozenset(), pieces) == 1.0
    assert xp.score("푸른 고래", "고래", frozenset(), xp.pieces_for("고래", distinct)) < 1.0


def test_only_meaningful_pieces_are_kept(distinct):
    pieces = xp.pieces_for("엘쏘 바다", distinct)
    assert pieces.meaningful and pieces.full_text == "엘쏘 바다"
    assert "엘쏘" not in pieces.texts and "바다" in pieces.texts
    assert not xp.pieces_for("엘쏘", distinct).meaningful


def test_score_many_equals_score(distinct):
    query = distinct.split_goods_suffix(clean_name("푸른 바다"))
    items = []
    for raw in ("BLUE OCEAN 횟집", "바다", "엘쏘", "하늘 정원", "커피 엘쏘"):
        name = distinct.split_goods_suffix(clean_name(raw))
        items.append((name, distinct.pair_generic(query, name, None),
                      xp.pieces_for(name, distinct)))
    assert xp.score_many(query, items) == [xp.score(query, *item) for item in items]


def test_compute_pair_axes_switches_scorer(distinct):
    """기본(minilm)은 v1.4.7 그대로 semantic_similarity, labse 는 x3_pieces — 판정은 같다. 같은 약한
    낱말의 상한(엔진 규칙 v1.4.13 x3_same_weak_cap)은 판을 따른다."""
    cap = rules.enabled("x3_same_weak_cap")
    for raw_a, raw_b in NAME_PAIRS:
        a, b, generic = _names(distinct, raw_a, raw_b)
        old = compute_pair_axes(raw_a, raw_b, model=distinct)
        new = compute_pair_axes(raw_a, raw_b, model=distinct, x3_scorer=x3.SCORER_LABSE)
        assert old.x3_raw == x3.semantic_similarity(a, b, extra_generic=generic)
        expected = xp.score(a, b, generic, xp.pieces_for(b, distinct), same_weak_cap=cap)
        assert new.x3_raw == (0.0 if expected is None else expected)
        assert new.has_meaning_both == old.has_meaning_both == (expected is not None)
        assert (new.x1, new.x2_text, new.x4) == (old.x1, old.x2_text, old.x4)  # 다른 축 그대로


def test_vectors_pin_cache_and_reset(monkeypatch):
    model = "test/pin-model"  # 내려받지 않게 가짜 임베더로(실제 모델 모드에서도)
    monkeypatch.setattr(x3, "load_embedder", lambda model_name=None: x3.FakeEmbedder())
    x3._reset_embedder()  # noqa: SLF001
    assert x3.pin_vectors(["바다", "하늘", "바다"], model) == 2
    assert x3.pin_vectors(["바다"], model) == 0
    pinned = x3.vectors(["바다"], model)["바다"]
    assert pinned.flags.writeable is False
    monkeypatch.setattr(x3, "VECTOR_CACHE_SIZE", 2)
    found = x3.vectors(["별", "달", "꽃"], model)  # 새로 계산한 것만 크기 제한 캐시에
    assert set(found) == {"별", "달", "꽃"} and len(x3._recent) == 2  # noqa: SLF001
    assert x3.vectors(["바다"], model)["바다"] is pinned  # 고정해 둔 것은 지우지 않는다
    x3.unpin_vectors(model)
    assert (model, "바다") not in x3._pinned  # noqa: SLF001
    x3._reset_embedder()  # noqa: SLF001
    assert not x3._recent and not x3._model_embedders  # noqa: SLF001


def test_baselines_are_fixed():
    assert x3.BASELINES[x3.LABSE_MODEL] == 0.1753  # 고정값 — 기동할 때 다시 재지 않는다
    assert xp.MODEL == x3.LABSE_MODEL
    assert x3.DEFAULT_MODEL == "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    if FAKE_MODE:
        assert x3.baseline_for(xp.MODEL) == x3.FAKE_BASELINE
    else:
        assert x3.baseline_for(xp.MODEL) == 0.1753


# --------------------------------------------------------------------------- B. 실제 모델


def _value(distinct, a: str, b: str) -> float:
    a, b, generic = _names(distinct, a, b)
    return xp.score(a, b, generic, xp.pieces_for(b, distinct))


@real_model
@pytest.mark.slow
@pytest.mark.parametrize(("a", "b"), SIMILAR)
def test_benchmark_similar_pairs_score_high(distinct, a, b):
    assert _value(distinct, a, b) >= SIMILAR_MIN


@real_model
@pytest.mark.slow
@pytest.mark.parametrize(("a", "b"), DISSIMILAR)
def test_benchmark_dissimilar_pairs_score_low(distinct, a, b):
    assert _value(distinct, a, b) <= DISSIMILAR_MAX


@real_model
@pytest.mark.slow
def test_benchmark_compounds_hypernyms_and_pieces(distinct):
    for a, b in [("검은고양이", "BLACK CAT"), ("푸른하늘", "BLUE SKY"),
                 ("검은 고양이", "BLACK CAT")]:
        assert _value(distinct, a, b) >= SIMILAR_MIN
    for a, b in [("과일", "사과"), ("동물", "고양이")]:
        assert _value(distinct, a, b) < SIMILAR_MIN  # 상위개념은 유사 쌍보다 낮아야 한다
    # DB 이름의 조각 — "하늘 정원" 의 '하늘' 이 SKY 와 견줘진다(질의 쪽은 조각 내지 않는다)
    assert _value(distinct, "SKY", "하늘 정원") >= SIMILAR_MIN
    assert _value(distinct, "하늘 정원", "SKY") < SIMILAR_MIN


def test_cached_pair_texts_equal_the_plain_computation():
    """2026-11-30 B5 — 쌍의 글자를 캐시로 만들어도 normalize_name 으로 바로 만든 값과 같다."""
    from src.axes.x1_phonetic import normalize_name

    def plain(name_a, name_b, generic):
        full_a, full_b = normalize_name(name_a), normalize_name(name_b)
        if not (xp._has_word(full_a) and xp._has_word(full_b)):  # noqa: SLF001
            return None
        left_a = normalize_name(name_a, extra_generic=generic)
        left_b = normalize_name(name_b, extra_generic=generic)
        if xp._has_word(left_a) and xp._has_word(left_b):  # noqa: SLF001
            return xp.text_of(left_a), xp.text_of(left_b)
        return xp.text_of(full_a), xp.text_of(full_b)

    cases = [("블루 커피", "BLUE COFFEE", frozenset({"커피", "coffee"})),
             ("고래 식당", "whale", frozenset({"식당"})), ("zorbix", "고래", frozenset()),
             ("맛있는 커피 전문점", "맛있는 건강 본죽", frozenset({"맛있는", "전문점"}))]
    for _ in range(2):  # 두 번째는 캐시에서
        for name_a, name_b, generic in cases:
            assert xp.pair_texts(name_a, name_b, generic) == plain(name_a, name_b, generic)
            assert xp.pair_texts(name_a, name_b, set(generic)) == plain(name_a, name_b, generic)
