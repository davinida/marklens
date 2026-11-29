"""관념 점수 방식 2차 비교 스크립트(ml/scripts/x3_scorer_compare2.py)의 계산 부분 — 모델·비공개
데이터 없이."""

from __future__ import annotations

import json

import numpy as np
import pytest
from src.axes import x3_semantic as x3

from scripts import x3_scorer_compare as xs
from scripts import x3_scorer_compare2 as x2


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


# ---- 판정 ----------------------------------------------------------------------------------------

def test_p0_is_the_current_judgment():
    for token in ("whale", "naturalism", "삶", "별", "던지기", "투자자들", "푸른하늘", "qzxv",
                  "25", "t"):
        assert x2.is_word(token, "P0") == x3._is_word(token)  # noqa: SLF001


def test_p1_strips_endings_and_lowers_the_english_bar():
    assert not x2.is_word("naturalism", "P0") and x2.is_word("naturalism", "P1")  # zipf 2.79
    assert not x2.is_word("던지기", "P0") and x2.is_word("던지기", "P1")  # 던지
    assert not x2.is_word("투자자들", "P0") and x2.is_word("투자자들", "P1")  # 투자자
    assert not x2.is_word("기획자들", "P1")  # 기획자도 빈도표에 없다
    assert not x2.is_word("흰눈", "P2")  # 2음절은 합성어 폴백 대상이 아니다
    assert x2.en_stripped("berries") == ["berry", "berri", "berrie"]
    assert x2.en_stripped("boxes") == ["box", "boxe"]
    assert x2.en_stripped("its") == []  # 3자 미만은 다시 찾지 않는다
    assert x2.ko_stripped("고래들") == ["고래"] and x2.ko_stripped("들") == []


def test_p2_accepts_frequent_single_syllables_only():
    assert not x2.is_word("삶", "P1") and x2.is_word("삶", "P2")  # zipf 5.26, 목록 밖
    assert x2.is_word("별", "P0")  # 목록에 있는 1음절은 P0 에서도
    rare = next(word for word in x3._frequency_table("ko")  # noqa: SLF001
                if len(word) == 1 and "가" <= word <= "힣"
                and word not in x3.KO_SINGLE_SYLLABLE_NOUNS
                and x3.token_zipf(word) < x2.SINGLE_ZIPF)
    assert not x2.is_word(rare, "P2")


def test_judgments_only_widen():
    words = ["whale", "whales", "naturalism", "삶", "던지기", "qzxv", "고래들", "abc", "죽"]
    for word in words:
        assert x2.is_word(word, "P0") <= x2.is_word(word, "P1") <= x2.is_word(word, "P2")


def test_why_word_names_the_rule():
    assert x2.why_word("whale", "P1") == "P0 에서도"
    assert x2.why_word("던지기", "P1").startswith("끝을 뗌 → 던지")
    assert x2.why_word("삶", "P2").startswith("1음절 빈도")
    assert x2.why_word("naturalism", "P1").startswith("영어 기준 2.5")
    assert x2.why_word("qzxv", "P2") == "뜻 없음"


# ---- 조각 ----------------------------------------------------------------------------------------

def test_pieces_follow_the_rule():
    tokens = ["golden", "whale", "since", "1953", "x", "river"]
    got = x2.pieces(tokens, frozenset({"golden"}))
    assert got[0] == ("golden", "whale", "river")  # ① 이름 전체(기능어·숫자·한 글자 뺌)
    assert ("whale",) in got and ("river",) in got and ("golden",) not in got  # ② 약한 낱말 뺌
    assert ("golden", "whale") in got  # ③ 붙어 있는 두 낱말(약한 낱말이 섞여도 된다)
    assert ("whale", "since") not in got  # 기능어가 든 짝은 없다
    assert ("x", "river") not in got  # 한 글자가 든 짝도
    assert ("whale", "river") not in got  # 붙어 있지 않은 짝은 만들지 않는다
    assert len({x2.text_of(piece) for piece in got}) == len(got)  # 글자가 같으면 하나만


def test_pieces_of_a_single_word_name_is_one_piece():
    assert x2.pieces(["whale"], frozenset()) == [("whale",)]
    assert x2.pieces(["the"], frozenset()) == []


def test_pair2_matches_the_first_session_pair_on_p0():
    for name_a, name_b, generic in [("nutra life", "nutra life", {"life"}),
                                    ("golden whale", "golden river", {"golden"}),
                                    ("golden whale", "golden qzx", {"golden"}),
                                    ("qzxv", "whale", set())]:
        old = xs.Pair(name_a, name_b, frozenset(generic))
        new = x2.Pair2(name_a, name_b, frozenset(generic))
        assert new.texts("P0") == old.texts(True)


def test_pair2_gate_widens_with_the_judgment():
    pair = x2.Pair2("삶", "인생", frozenset())
    assert pair.texts("P0") is None and pair.texts("P2") == ("삶", "인생")


def named(name: str, weak=()) -> x2.Named:
    return x2.Named(name, frozenset(weak))


def test_combo_score_adds_pieces_and_m6_also_splits_the_query():
    where = space()
    query, db = named("snow white"), named("백설 snow")
    pair = x2.Pair2("snow white", "백설 snow", frozenset())
    where.prepare(pair.texts("P0") + tuple(query.texts) + tuple(db.texts))
    m2 = x2.combo_score("M2", "P0", pair, query, db, where)
    m5 = x2.combo_score("M5", "P0", pair, query, db, where)
    m6 = x2.combo_score("M6", "P0", pair, query, db, where)
    assert m2 <= m5 <= m6
    assert m6 == 1.0  # 질의 조각 snow 와 DB 조각 snow 가 같은 글자


def test_combo_score_is_none_when_the_gate_is_off():
    where = space()
    pair = x2.Pair2("qzxv", "whale", frozenset())
    assert x2.combo_score("M6", "P2", pair, named("qzxv"), named("whale"), where) is None


def test_piece_table_matches_the_scalar_score():
    where = space(0.1)
    db_names = ["golden whale river", "snow white", "백설 snow", "qzxv"]
    db = [named(name, weak={"golden"} if "golden" in name else ()) for name in db_names]
    queries = [named("white whale"), named("snow"), named("river 고래")]
    table = x2.PieceTable(db, where)
    for query in queries:
        pairs = [x2.Pair2(query.name, item.name, frozenset()) for item in db]
        for pair in pairs:
            texts = pair.texts("P2")
            if texts:
                where.prepare(texts)
        where.prepare(query.texts + [x2.text_of(query.tokens)])
        for mode in x2.MODES:
            for judge in x2.JUDGES:
                base = x2.m2_scan(judge, pairs, where)
                vector = x2.scan(mode, judge, base, query, table, where)
                scalar = [x2.combo_score(mode, judge, pair, query, item, where)
                          for pair, item in zip(pairs, db)]
                for got, want in zip(vector, scalar):
                    if want is None:
                        assert np.isnan(got)
                    else:
                        assert got == pytest.approx(want, abs=1e-6)


# ---- 지표·고르기 ---------------------------------------------------------------------------------

def test_mid_rank_with_nan():
    values = np.asarray([0.9, 0.5, 0.5, np.nan, 0.5, 0.1])
    assert x2.mid_rank(values, 0) == 1.0 and x2.mid_rank(values, 1) == 3.0
    assert x2.mid_rank(values, 3) == 6.0


def test_found_groups_split_whole_and_partial_translations():
    rows = [{"묶음": "가_번역어", "범위": "전체", "갈래": "전체·다름", "순위": 1.0, "점수": 0.9},
            {"묶음": "가_번역어", "범위": "부분", "갈래": "부분·섞임", "순위": 7.0, "점수": 0.2},
            {"묶음": "나_동의어", "범위": "", "갈래": "", "순위": 2.0, "점수": None}]
    groups = {name: [row for row in rows if test(row)] for name, test in x2.FOUND_GROUPS.items()}
    assert [len(groups[name]) for name in x2.FOUND_GROUPS] == [3, 1, 1, 1, 1]
    summary = x2.found_summary(rows)
    assert summary["1위"] == pytest.approx(1 / 3, abs=1e-4) and summary["뜻_없음"] == 1
    assert summary["중앙_순위"] == 2.0


def test_bootstrap_main_reports_intervals_and_paired_differences():
    rng = np.random.default_rng(0)
    negative = rng.uniform(0, 1, 300)
    reference = rng.uniform(0, 1, 80)
    positives = {x2.REFERENCE: reference, "M5·P0": np.minimum(reference + 0.3, 1.0)}
    negatives = {x2.REFERENCE: negative, "M5·P0": negative}
    out = x2.bootstrap_main(positives, negatives, rounds=200)
    low, high = out["M5·P0"][f"{x2.REFERENCE}_보다_ci95"]
    assert 0 < low < high
    assert out[x2.REFERENCE][f"{x2.REFERENCE}_보다_ci95"] == [0.0, 0.0]


def row(main, weak=0.05, made=0.0, over=20, similar=0.7, ms=20.0):
    return {"주": main, "흔한": weak, "지어낸": made, "분쟁_넘는": over, "분쟁_유사": similar,
            "ms": ms}


def table(**overrides):
    out = {combo: row(0.40) for combo in x2.COMBOS}
    out.update(overrides)
    return out


def test_choose_takes_the_highest_and_prefers_the_simpler_within_five_points():
    picked = x2.choose(table(**{"M5·P1": row(0.60), "M6·P0": row(0.63)}))
    assert picked["1위"] == "M6·P0" and picked["단순한_쪽"] == "M5·P1"
    assert picked["고른_조합"] == "M5·P1" and picked["10%p_이상"]


def test_choose_drops_combos_by_controls_disputes_and_time():
    picked = x2.choose(table(**{"M6·P2": row(0.90, weak=0.11), "M6·P1": row(0.85, made=0.06),
                                "M5·P2": row(0.80, similar=0.54), "M5·P1": row(0.75, ms=51.0),
                                "M5·P0": row(0.70)}))
    assert set(picked["뺀_조합"]) == {"M6·P2", "M6·P1", "M5·P2", "M5·P1"}
    assert picked["고른_조합"] == "M5·P0"


def test_choose_reports_small_dispute_counts_without_dropping():
    picked = x2.choose(table(**{"M5·P0": row(0.70, over=8, similar=0.2)}))
    assert "M5·P0" in picked["보고만"] and "M5·P0" not in picked["뺀_조합"]
    assert picked["고른_조합"] == "M5·P0"


def test_choose_keeps_the_reference_when_the_gain_is_under_ten_points():
    picked = x2.choose(table(**{"M6·P2": row(0.49)}))
    assert picked["단순한_쪽"] == "M6·P2" and not picked["10%p_이상"]
    assert picked["고른_조합"] == x2.REFERENCE


# ---- 묶음·정리 -----------------------------------------------------------------------------------

def test_resolve_weak_only_checks_the_database_and_duplicates():
    records = {"coffee": {"상표한글명": "STARBUCKS COFFEE", "출원번호": "1"},
               "golf": {"상표한글명": "EMO GOLF", "출원번호": "2"}}
    source = [{"약한_낱말": "golf", "질의": "골프 개나리"},
              {"약한_낱말": "coffee", "질의": "커피 거북이"},
              {"약한_낱말": "nope", "질의": "없는 낱말"},
              {"약한_낱말": "golf", "질의": "골프 개나리"}]
    items, problems = x2.resolve_weak_only(source, records, used={"coffee"}, existing=set())
    assert items[0] == {"질의": "골프 개나리", "약한_낱말": "golf", "든_이름": "EMO GOLF",
                        "든_id": "2", "반": xs.half("골프 개나리")}
    assert any("이미 쓴 약한 낱말 'coffee'" in problem for problem in problems)
    assert any("'nope'" in problem for problem in problems)
    assert any("겹치는 질의" in problem for problem in problems)


def test_made_up_items_take_every_baseline_name():
    control = {"대조군": {"이름": {"기준용": [{"이름": "푸른 감귤", "언어": "ko"},
                                         {"이름": "Blue Fig", "언어": "en"}],
                                 "확인용": [{"이름": "열지 않음", "언어": "ko"}]}}}
    items = x2.made_up_items(control)
    assert [item["질의"] for item in items] == ["푸른 감귤", "Blue Fig"]
    assert all(item["반"] == xs.half(item["질의"]) for item in items)


def raw_with(scores: dict[str, dict[str, tuple[float, str]]]) -> dict:
    return {"조합": {combo: {"무관한": [{"질의": query, "최고": score, "이름": name}
                                     for query, (score, name) in rows.items()]}
                     for combo, rows in scores.items()}}


def test_review_unions_the_top_of_every_combo(monkeypatch):
    monkeypatch.setattr(x2, "REVIEW_TOP", 1)
    raw = raw_with({"M2·P0": {"whales": (0.9, "whale"), "기와": (0.5, "기아")},
                    "M5·P0": {"whales": (0.4, "whale"), "기와": (0.8, "기아 차")}})
    review = x2.review_unrelated(raw)
    assert [entry["질의"] for entry in review] == ["whales", "기와"]
    assert review[1]["이름들"] == ["기아", "기아 차"]
    assert review[0]["조합별"]["M5·P0"] == ["whale", 0.4]


def test_removed_queries_takes_only_touching_ones_and_reports_missing():
    review = [{"질의": "whales"}, {"질의": "oranges"}, {"질의": "기와"}]
    labels = {"whales": {"표시": "닿음"}, "oranges": {"표시": "조금"}}
    removed, missing = x2.removed_queries(review, labels)
    assert removed == ["whales"] and missing == ["기와"]
    with pytest.raises(ValueError):
        x2.removed_queries(review, {"whales": {"표시": "같음"}})


def test_settings_hash_and_text():
    first = x2.settings_sha256("a", "b", "c")
    assert first == x2.settings_sha256("a", "b", "c") and first != x2.settings_sha256("a", "b", "d")
    text = json.dumps(x2.SETTINGS, ensure_ascii=False)
    for phrase in ("확인용은 열지 않고", "LaBSE", "닿음인 질의만", "M2 > M5 > M6", "P0 > P1 > P2",
                   "50ms", "10%p"):
        assert phrase in text
    assert x2.COMBOS[0] == x2.REFERENCE and len(x2.COMBOS) == 9


def test_paths_keep_lists_outside_the_repository():
    paths = x2._paths(x2.ARCHIVE)  # noqa: SLF001
    for name in ("source", "bundles", "raw", "review", "review_db", "labels", "labels_db", "lists"):
        assert paths[name].parent == x2.ARCHIVE
    for name in ("config", "check0", "results", "report"):
        assert paths[name].parent == x2.TRIALS
    assert x2.REPO_ROOT not in x2.ARCHIVE.parents


def test_report_text_lists_every_combo():
    def item():
        point = {"문턱": 0.5, "무관한_질의가_넘는_비율": 0.05, "맞는_짝이_넘는_비율": 0.4}
        found = {"질의": 2, "1위": 0.5, "앞_5": 1.0, "중앙_순위": 1.5, "뜻_없음": 0}
        return {"가_찾기": {name: found for name in x2.FOUND_GROUPS},
                "나_운영점": {"5%": {"정리": point, "정리_전": point},
                          "1%": {"정리": point, "정리_전": point}},
                "다_대조": {"흔한_낱말만": {"비율": 0.1}, "지어낸_이름": {"비율": 0.0}},
                "라_분쟁_쌍": {"문턱을_넘는_쌍": 12, "넘는_쌍의_유사_비율": 0.75, "AUC": 0.6,
                          "ci95": [0.5, 0.7]},
                "마_맞는_짝이_뜻_없음": 6, "바_질의_하나_ms": {"중앙": 17.0}}

    results = {"설정_sha256": "abc", "DB_풀": {}, "조합": {combo: item() for combo in x2.COMBOS},
               "고르기": {"고른_조합": "M2·P0"}, "고른_조합의_문턱": {}, "4절_정리": {}, "판정": {},
               "비용": {}, "검산": {}}
    text = x2.report_text(results)
    assert all(f"| {combo} |" in text for combo in x2.COMBOS)
    assert "0.600 (0.500–0.700)" in text and "**40.0%**" in text
