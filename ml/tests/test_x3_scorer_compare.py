"""관념 점수 방식 비교 스크립트(ml/scripts/x3_scorer_compare.py)의 계산 부분 — 모델·비공개 데이터
없이."""

from __future__ import annotations

import json
import random
from pathlib import Path

import numpy as np
import pytest
from src.axes import x3_semantic as x3

from scripts import x3_scorer_compare as xs


class Letters:
    """시험용 임베딩 — 글자 수를 센 단위 벡터(같은 글자가 많을수록 가깝다)."""

    name = "letters"
    dim = 64

    def embed_many(self, texts):
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for row, text in enumerate(texts):
            for char in text.replace(" ", ""):
                out[row, ord(char) % self.dim] += 1.0
            norm = np.linalg.norm(out[row])
            out[row] = out[row] / norm if norm else out[row]
        return out


def space(baseline: float = 0.0) -> xs.Space:
    return xs.Space(Letters(), baseline)


def ready(pair: xs.Pair, where: xs.Space) -> xs.Space:
    for fixed in (False, True):
        texts = pair.texts(fixed)
        if texts:
            where.prepare(texts)
    return where


# ---- 나누기·묶음 --------------------------------------------------------------------------------

def test_half_is_deterministic_and_roughly_even():
    words = [f"낱말{i}" for i in range(400)]
    halves = [xs.half(word) for word in words]
    assert halves == [xs.half(word) for word in words]
    assert set(halves) == set(xs.HALVES)
    assert 150 < halves.count(xs.BASE) < 250


def test_extra_pool_keeps_dictionary_words_and_drops_banned_and_inflected_forms():
    pool = xs.extra_pool("ko", {"사랑"})
    assert pool == sorted(pool) and len(pool) > 500
    assert "사랑" not in pool  # DB 이름의 낱말·약한 낱말은 뺀다
    assert all(2 <= len(word) <= 4 and word[-1] not in xs.KO_ENDINGS for word in pool)
    low, high = xs.EXTRA_ZIPF
    assert all(low <= x3.token_zipf(word) <= high for word in pool[:200])
    english = xs.extra_pool("en", {"coffee"})
    assert "coffee" not in english
    assert all(word.isascii() and word.islower() and 4 <= len(word) <= 10 for word in english[:300])


def test_sample_extra_is_seeded_and_labels_each_word_with_its_half():
    pools = {"ko": [f"가{i}" for i in range(600)], "en": [f"word{i}" for i in range(600)]}
    first = xs.sample_extra(pools, count=50)
    assert first == xs.sample_extra(pools, count=50)
    assert len(first) == 100 and len({item["질의"] for item in first}) == 100
    assert [item["언어"] for item in first].count("ko") == 50
    assert all(item["반"] == xs.half(item["질의"]) for item in first)


def test_pick_pairs_skips_pairs_that_touch_database_words(monkeypatch):
    monkeypatch.setattr(xs, "PAIRS_PER_GROUP", {"번역_흔한": 2})
    source = {"번역_흔한": [["물", "water"], ["불", "fire"], ["불", "flame"], ["나무", "tree"]]}
    picked, problems = xs.pick_pairs(source, {"water"})
    assert problems == [] and picked["번역_흔한"] == [["불", "fire"], ["나무", "tree"]]
    _, problems = xs.pick_pairs(source, {"water", "fire", "flame"})
    assert problems == ["번역_흔한: 2쌍이 필요한데 1쌍"]


def test_shuffled_pairs_never_keep_the_true_partner():
    pairs = [[f"a{i}", f"b{i}"] for i in range(30)]
    mixed = xs.shuffled_pairs(pairs, random.Random(0))
    assert [first for first, _ in mixed] == [first for first, _ in pairs]
    assert sorted(second for _, second in mixed) == sorted(second for _, second in pairs)
    assert all(first[1:] != second[1:] for first, second in mixed)
    assert xs.shuffled_pairs(pairs[:1], random.Random(0)) == []


def test_build_bundles_splits_everything_and_keeps_the_diagnosis_items(monkeypatch):
    monkeypatch.setattr(xs, "PAIRS_PER_GROUP", {"번역_흔한": 3, "동의어_영문": 2})
    monkeypatch.setattr(xs, "extra_pool", lambda language, banned: sorted(
        word for word in ([f"낱말{i}" for i in range(300)] if language == "ko"
                          else [f"word{i}" for i in range(300)]) if word not in banned))
    whale = {"질의": "고래", "원래_이름": "whale", "범위": "전체", "소리": "다름"}
    diagnosis = {"가_번역어": [whale],
                 "다_무관한_사전어": [{"질의": "낱말1", "언어": "한글"}]}
    source = {"번역_흔한": [["불", "fire"], ["나무", "tree"], ["꽃", "flower"], ["강", "river"]],
              "동의어_영문": [["road", "street"], ["sea", "ocean"], ["anger", "rage"]]}
    records = [{"상표한글명": "whale tree"}]
    bundles, problems = xs.build_bundles(diagnosis, records, {"word3"}, source)
    assert problems == []
    assert bundles["진단"]["가_번역어"][0]["반"] == xs.half("고래")
    extra = [item["질의"] for item in bundles["무관한_사전어_추가"]]
    assert len(extra) == 2 * xs.EXTRA_PER_LANGUAGE
    # 진단 묶음의 것·약한 낱말은 다시 안 뽑는다
    assert "낱말1" not in extra and "word3" not in extra
    rows = bundles["낱말_쌍"]["번역_흔한"]
    assert [row["종류"] for row in rows] == ["번역"] * 3 + ["무작위"] * 3
    assert ["나무", "tree"] not in [row["낱말"] for row in rows]  # DB 이름의 낱말(tree)과 겹침
    assert {row["종류"] for row in bundles["낱말_쌍"]["동의어_영문"]} == {"동의어", "무작위"}
    counts = xs.bundle_counts(bundles)
    assert sum(counts["무관한_사전어_추가"].values()) == 2 * xs.EXTRA_PER_LANGUAGE
    assert sum(counts["낱말_쌍·번역_흔한·무작위"].values()) == 3


def test_settings_hash_covers_the_bundles_and_names_the_rule():
    first = xs.settings_sha256("abc")
    assert first == xs.settings_sha256("abc") and first != xs.settings_sha256("abd")
    text = json.dumps(xs.SETTINGS, ensure_ascii=False)
    for phrase in ("확인용은 이번에 열지 않고", "5% 문턱 통과 비율",
                   "모델을 바꾸는 것으로는 안 된다", "이미 봤다", "대응표"):
        assert phrase in text
    assert set(xs.SETTINGS["방식"]) >= set(xs.METHODS)
    assert xs.SETTINGS["부트스트랩"]["횟수"] == xs.BOOTSTRAP


# ---- 방식 --------------------------------------------------------------------------------------

def test_pair_keeps_the_current_method_and_fixes_the_two_defects():
    # 약한 낱말을 빼면 사전어가 남지 않는 쌍(이름은 같다): 지금 방식은 0점, 고친 방식은 이름 전체로
    pair = xs.Pair("nutra life", "nutra life", frozenset({"life"}))
    assert pair.gate_full and not pair.word_left
    assert pair.texts(False) is None and pair.texts(True) == ("nutra life", "nutra life")
    where = ready(pair, space())
    assert xs.score(pair, where, False) == 0.0
    assert xs.score(pair, where, True) == 1.0


def test_pair_uses_the_reduced_text_when_a_word_is_left_on_both_sides():
    pair = xs.Pair("golden whale", "golden river", frozenset({"golden"}))
    assert pair.word_left and pair.texts(False) == pair.texts(True) == ("whale", "river")
    where = ready(pair, space())
    assert xs.score(pair, where, False) == xs.score(pair, where, True)
    assert 0.0 <= xs.score(pair, where, True) < 1.0


def test_pair_falls_back_for_both_sides_when_only_one_side_loses_its_words():
    pair = xs.Pair("golden whale", "golden qzx", frozenset({"golden"}))
    assert pair.gate_full and not pair.word_left  # 한쪽(qzx)은 사전어가 남지 않는다
    assert pair.texts(True) == ("golden whale", "golden qzx")


def test_no_meaning_gives_no_score_in_every_method():
    pair = xs.Pair("qzxv", "whale", frozenset())
    assert not pair.gate_full and pair.texts(True) is None
    assert xs.score(pair, space(), False) is None and xs.score(pair, space(), True) is None


def test_space_recalibrates_with_its_baseline_and_is_symmetric():
    where = space(0.5)
    where.prepare(["whale", "while", "zzz"])
    assert where.similarity("whale", "whale") == 1.0
    assert where.similarity("whale", "while") == where.similarity("while", "whale")
    raw = xs.Space(Letters(), 0.0)
    raw.prepare(["whale", "while"])
    cosine = raw.similarity("whale", "while")
    assert where.similarity("whale", "while") == pytest.approx(x3.recalibrate(cosine, 0.5))
    assert where.similarity("whale", "zzz") == 0.0  # 기준선 아래는 0
    assert len(where.cache) == 3
    where.prepare(["whale"])  # 이미 계산한 글자는 다시 계산하지 않는다
    assert len(where.cache) == 3


def test_methods_table_matches_the_instruction():
    assert list(xs.METHODS) == ["M0", "M1", "M2", "M3", "M4"]
    assert xs.METHODS["M0"] == ("MiniLM", False) and xs.METHODS["M1"] == ("MiniLM", True)
    assert [xs.EMBEDDERS[name] for name, _ in list(xs.METHODS.values())[2:]] == [
        "sentence-transformers/LaBSE", "intfloat/multilingual-e5-base",
        "sentence-transformers/paraphrase-multilingual-mpnet-base-v2"]
    assert all(fixed for _, fixed in list(xs.METHODS.values())[1:])
    assert xs.EMBEDDERS["MiniLM"] == x3.DEFAULT_MODEL


# ---- 지표 --------------------------------------------------------------------------------------

def test_mid_rank_handles_ties_and_missing_scores():
    scores = [0.9, 0.5, 0.5, None, 0.5, 0.1]
    assert xs.mid_rank(scores, 0) == 1.0
    assert xs.mid_rank(scores, 1) == 3.0  # 2–4위 가운데
    assert xs.mid_rank(scores, 5) == 5.0
    assert xs.mid_rank(scores, 3) == 6.0  # 점수 없음은 맨 뒤
    assert xs.mid_rank([0.0, 0.0, 0.0, 0.0], 2) == 2.5


def test_auc_and_interval():
    assert xs.auc([1.0, 0.9], [0.1, 0.2]) == 1.0
    assert xs.auc([0.1], [0.5, 0.9]) == 0.0
    assert xs.auc([0.5, 0.5], [0.5]) == 0.5
    assert xs.auc([], [0.1]) is None
    rng = np.random.default_rng(0)
    block = xs.auc_interval(rng.normal(1, 1, 200), rng.normal(0, 1, 300), rounds=200)
    assert 0.65 < block["AUC"] < 0.85 and block["ci95"][0] < block["AUC"] < block["ci95"][1]
    assert block["맞는"] == 200 and block["무관한"] == 300
    assert xs.auc_interval([], [0.1])["AUC"] is None


def test_threshold_lets_at_most_the_given_share_of_unrelated_queries_through():
    negative = [i / 100 for i in range(100)]  # 0.00 … 0.99
    cut = xs.threshold(negative, 0.05)
    assert cut == 0.94 and sum(value > cut for value in negative) == 5
    assert xs.threshold(negative, 0.01) == 0.98
    assert xs.threshold([0.3, 0.2, 0.1], 0.05) == 0.3  # 표본이 작으면 하나도 넘지 못하게
    point = xs.operating_point([0.99, 0.95, 0.5, 0.0], negative, 0.05)
    assert point == {"문턱": 0.94, "무관한_질의가_넘는_비율": 0.05, "맞는_짝이_넘는_비율": 0.5}
    assert xs.pass_rate([], 0.5) is None


def cost(**times):
    return {name: times.get(name, 5.0) for name in xs.METHODS}


def test_choose_takes_the_highest_main_metric():
    main = {"M0": 0.20, "M1": 0.30, "M2": 0.70, "M3": 0.55, "M4": 0.50}
    picked = xs.choose(main, cost(), cost())
    assert picked["고른_방식"] == "M2" and picked["M0_보다"] == 0.5 and picked["20%p_이상"]
    assert picked["5%p_안의_방식"] == ["M2"]


def test_choose_prefers_the_lighter_method_within_five_points():
    main = {"M0": 0.20, "M1": 0.30, "M2": 0.70, "M3": 0.66, "M4": 0.64}
    single = cost(M2=30.0, M3=12.0, M4=20.0)
    picked = xs.choose(main, single, cost())
    assert picked["고른_방식"] == "M3" and picked["5%p_안의_방식"] == ["M2", "M3"]
    same_time = xs.choose(main, cost(), {**cost(), "M2": 1800.0, "M3": 1100.0})
    assert same_time["고른_방식"] == "M3"  # 시간이 같으면 파일이 작은 쪽


def test_choose_drops_slow_methods_and_reports_when_the_gain_is_small():
    main = {"M0": 0.20, "M1": 0.30, "M2": 0.90, "M3": 0.35, "M4": 0.33}
    picked = xs.choose(main, cost(M2=80.0), cost())
    assert picked["느려서_뺌"] == ["M2"]
    assert picked["고른_방식"] in ("M1", "M3", "M4") and not picked["20%p_이상"]
    assert "대응표" in picked["결론"]
    nothing = xs.choose(main, {name: 99.0 for name in xs.METHODS}, cost())
    assert nothing["고른_방식"] is None


# ---- 재기 --------------------------------------------------------------------------------------

class PlainNamer:
    """제외 낱말이 없는 이름 다듬기(식별력 모델 없이)."""

    distinct = None

    def name(self, raw: str) -> str:
        return raw.strip().lower()

    def pair(self, name_a, name_b, goods=None, *, weak_run=2) -> xs.Pair:
        return xs.Pair(name_a, name_b, frozenset())


def test_found_table_ranks_the_original_and_separates_pure_translations():
    namer, names = PlainNamer(), ["whale", "river", "garden"]
    items = [{"질의": "whales", "원래_이름": "Whale", "갈래": "전체·다름"},
             {"질의": "qzxv", "원래_이름": "river", "갈래": "부분·다름"},
             {"질의": "garden", "원래_이름": "없는 이름", "갈래": ""}]
    pairs = xs.query_scores(namer, [item["질의"] for item in items], names)
    where = space()
    where.prepare(xs.needed_texts([p for found in pairs.values() for p in found], True))
    table, rows = xs.found_table(items, pairs, names, namer, where, True)
    assert rows[0]["순위"] == 1.0 and rows[0]["가장_높은_이름"] == "whale"
    assert rows[1]["점수"] is None and rows[1]["순위"] == 2.0  # 뜻이 없다고 판정 — 모두 같은 자리
    assert rows[2]["DB_밖"] and rows[2]["순위"] == 3.0
    assert table["전체"]["질의"] == 3 and table["전체"]["1위"] == pytest.approx(1 / 3, abs=1e-4)
    assert table["전체"]["점수_없음"] == 2
    assert table["순수_번역어(소리 다름)"] == {**table["순수_번역어(소리 다름)"], "질의": 1,
                                           "1위": 1.0, "앞_5": 1.0}


def test_best_scores_give_zero_when_the_query_has_no_meaning():
    namer, names = PlainNamer(), ["whale", "river"]
    pairs = xs.query_scores(namer, ["river", "qzxv"], names)
    where = space()
    where.prepare(xs.needed_texts([p for found in pairs.values() for p in found], True))
    rows = xs.best_scores(["river", "qzxv"], pairs, names, where, True)
    assert rows[0] == {"질의": "river", "최고": 1.0, "이름": "river", "뜻_없음": False}
    assert rows[1]["최고"] == 0.0 and rows[1]["뜻_없음"]


def test_word_pair_metrics_report_auc_and_pairs_without_a_score():
    namer = PlainNamer()
    rows = [{"낱말": ["whale", "whales"], "갈래": "번역_흔한", "종류": "번역"},
            {"낱말": ["river", "rivers"], "갈래": "번역_흔한", "종류": "번역"},
            {"낱말": ["whale", "door"], "갈래": "번역_흔한", "종류": "무작위"},
            {"낱말": ["river", "qzxv"], "갈래": "번역_흔한", "종류": "무작위"},
            {"낱말": ["road", "roads"], "갈래": "동의어_영문", "종류": "동의어"},
            {"낱말": ["road", "king"], "갈래": "동의어_영문", "종류": "무작위"}]
    prepared = xs.word_pair_rows(rows, namer)
    where = space()
    where.prepare({text for row in prepared for text in row["그대로"]})
    metrics = xs.word_pair_metrics(prepared, where, True)
    assert set(metrics) == {"번역(전체)", "번역(흔한 명사)", "번역(덜 흔한 명사)", "동의어"}
    assert metrics["번역(흔한 명사)"]["AUC"] == 1.0
    assert metrics["번역(흔한 명사)"]["점수_없음"] == {"맞는": 0, "무관한": 1}  # qzxv 는 뜻 없음
    assert metrics["번역(덜 흔한 명사)"]["AUC"] is None
    assert metrics["동의어"]["참고_낱말_그대로"]["AUC"] == 1.0


def test_needed_texts_skip_identical_and_scoreless_pairs():
    same = xs.Pair("whale", "whale", frozenset())
    none = xs.Pair("qzxv", "whale", frozenset())
    other = xs.Pair("whale", "river", frozenset())
    assert xs.needed_texts([same, none, other], True) == {"whale", "river"}


def test_base_only_and_paths():
    items = [{"질의": "a", "반": "기준용"}, {"질의": "b", "반": "확인용"}]
    assert xs.base_only(items) == [items[0]]  # 확인용은 계산하지 않는다
    archive = Path("/tmp/x3-scorer")
    paths = xs._paths(archive)  # noqa: SLF001
    for name in ("diagnosis", "source", "bundles", "lists", "rows", "texts"):
        assert paths[name].parent == archive
    for name in ("config", "results", "report"):
        assert paths[name].parent == xs.TRIALS
    assert xs.REPO_ROOT not in xs.ARCHIVE.parents


def test_report_text_lists_every_method():
    def item(value):
        point = {"문턱": 0.5, "무관한_질의가_넘는_비율": 0.05, "맞는_짝이_넘는_비율": value}
        block = {"AUC": 0.7, "ci95": [0.6, 0.8]}
        found = {"질의": 2, "1위": 0.5, "앞_5": 1.0, "중앙_순위": 1.5}
        return {"설명": "x", "가_찾기": {"전체": found, "순수_번역어(소리 다름)": found},
                "나_가르기": block, "다_운영점": {"5%": point, "1%": point},
                "라_낱말_쌍": {key: block for key in ("번역(전체)", "번역(흔한 명사)",
                                                    "번역(덜 흔한 명사)", "동의어")},
                "마_분쟁_쌍": block,
                "바_5%_문턱을_넘는_비율": {"흔한_낱말만": 0.1, "지어낸_이름": 0.0}}

    results = {"설정_sha256": "abc", "DB_이름": 3, "질의_수(기준용)": {}, "기준선": {}, "검산": {},
               "판정에서_빠지는_질의(뜻 없음)": {}, "방식": {m: item(0.3) for m in xs.METHODS},
               "비용": {}, "고르기": {"고른_방식": "M2"}}
    text = xs.report_text(results)
    assert all(f"| {method} " in text for method in xs.METHODS)
    assert "0.700 (0.600–0.800)" in text and '"고른_방식": "M2"' in text
