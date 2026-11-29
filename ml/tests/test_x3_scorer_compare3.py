"""관념 점수 방식 3차 스크립트(ml/scripts/x3_scorer_compare3.py)의 계산 부분 — 모델·비공개 데이터
없이."""

from __future__ import annotations

import json

import numpy as np
import pytest

from scripts import x3_scorer_compare3 as x3c


def rows(values: dict[str, tuple[float, str]]) -> list[dict]:
    return [{"질의": query, "최고": score, "이름": name} for query, (score, name) in values.items()]


def test_top_queries_take_the_upper_quarter_with_ties():
    data = rows({f"q{i}": (i / 10, "n") for i in range(8)})  # 0.0 … 0.7
    assert x3c.top_queries(data) == {"q7", "q6"}  # ⌈0.25·8⌉ = 2 번째 값 0.6 이상
    data.append({"질의": "tie", "최고": 0.6, "이름": "n"})
    assert x3c.top_queries(data) == {"q7", "q6", "tie"}  # ⌈0.25·9⌉ = 3 → 0.6 이상 모두
    assert x3c.top_queries([]) == set()


def test_judge_table_hides_scores_merges_pairs_and_shuffles_with_a_seed():
    # 질의 4개 → 방식마다 위쪽 ⌈0.25·4⌉ = 1개: M2 는 기와, M5 는 a — 둘 다 대상
    m2 = rows({"기와": (0.95, "기아"), "a": (0.3, "x"), "b": (0.1, "y"), "c": (0.0, "w")})
    m5 = rows({"기와": (0.2, "기아 차"), "a": (0.95, "z"), "b": (0.1, "y"), "c": (0.0, "w")})
    table = x3c.judge_table({"M2·P0": m2, "M5·P0": m5})
    assert table == x3c.judge_table({"M2·P0": m2, "M5·P0": m5})  # 씨앗 고정
    assert {(row["질의"], row["이름"]) for row in table} == {
        ("기와", "기아"), ("기와", "기아 차"), ("a", "x"), ("a", "z")}
    assert all(set(row) == {"번호", "질의", "이름"} for row in table)  # 점수·방식 없음
    assert [row["번호"] for row in table] == list(range(1, len(table) + 1))


def test_query_labels_take_the_closest_label():
    table = [{"번호": 1, "질의": "기와", "이름": "기아"},
             {"번호": 2, "질의": "기와", "이름": "기와집"},
             {"번호": 3, "질의": "tens", "이름": "7 ELEVEN"}, {"번호": 4, "질의": "x", "이름": "y"}]
    labels = {"1": {"표시": "무관"}, "2": {"표시": "닿음"}, "3": {"표시": "조금"},
              "4": {"표시": "무관"}}
    assert x3c.query_labels(table, labels) == {"기와": "닿음", "tens": "조금", "x": "무관"}
    with pytest.raises(ValueError):
        x3c.query_labels(table[:1], {"1": {"표시": "같음"}})


def test_service_value_is_the_next_four_decimal_number():
    assert x3c.service_value(0.77324) == pytest.approx(0.7733)
    assert x3c.service_value(0.7732) == pytest.approx(0.7733)  # 같은 값이면 한 칸 위(≥ 로 켜지므로)
    assert x3c.service_value(0.0) == pytest.approx(0.0001)


def test_rescale_goes_through_the_cosine():
    value = x3c.rescale(0.5, 0.2, 0.3)
    assert value == pytest.approx(((0.2 + 0.5 * 0.8) - 0.3) / 0.7)
    assert x3c.rescale(0.5, 0.2, 0.2) == pytest.approx(0.5)


def test_choose_needs_both_conditions():
    def table(m2_5, m2_1, m5_5, m5_1):
        return {"M2·P0": {"5%": m2_5, "1%": m2_1}, "M5·P0": {"5%": m5_5, "1%": m5_1}}

    assert x3c.choose(table(0.45, 0.35, 0.60, 0.33))["고른_방식"] == "M5·P0"
    assert x3c.choose(table(0.45, 0.35, 0.60, 0.30))["고른_방식"] == "M5·P0"  # −5%p 는 넘지 않음
    assert x3c.choose(table(0.45, 0.35, 0.60, 0.29))["고른_방식"] == "M2·P0"  # 1% 가 너무 낮음
    assert x3c.choose(table(0.45, 0.35, 0.549, 0.40))["고른_방식"] == "M2·P0"  # 5% 이득 부족
    picked = x3c.choose(table(0.45, 0.35, 0.55, 0.35))
    assert picked["5%_조건(≥ +10%p)"] and picked["고른_방식"] == "M5·P0"


def test_counts_and_triggers():
    assert x3c.control_counts([0.1, 0.8, 0.9], 0.8) == {"수": 3, "넘음": 1, "비율": 0.3333}
    out = x3c.dispute_counts([0.9, 0.8, 0.1], [1, 0, 1], 0.8)
    assert out == {"넘는_쌍": 1, "그_가운데_유사": 1, "유사_비율": 1.0}
    assert x3c.dispute_counts([0.9, 0.8], [1, 0], 0.8, at_least=True)["넘는_쌍"] == 2
    assert x3c.triggered([0.77, 0.7707, 0.9], 0.7707) == {"수": 3, "켜짐": 2, "비율": 0.6667}


def test_paired_bootstrap_uses_the_same_draws_for_both_methods():
    rng = np.random.default_rng(0)
    neg = rng.uniform(0, 1, 300)
    pos = rng.uniform(0, 1, 84)
    same = {"맞는": pos, "무관한": neg, "흔한": rng.uniform(0, 1, 70),
            "지어낸": rng.uniform(0, 1, 50)}
    out = x3c.paired_bootstrap({"M2·P0": same, "M5·P0": same}, rounds=100)
    assert all(interval == [0.0, 0.0] for interval in out.values())
    better = {**same, "맞는": np.minimum(pos + 0.3, 1.0)}
    out = x3c.paired_bootstrap({"M2·P0": same, "M5·P0": better}, rounds=100)
    assert out["5%_통과"][0] > 0


def test_cut_interval_brackets_the_threshold():
    neg = np.random.default_rng(1).uniform(0, 1, 500)
    low, high = x3c.cut_interval(neg, 0.01, rounds=200)
    assert low <= x3c.threshold(neg, 0.01) <= high


def test_settings_hash_and_text():
    first = x3c.settings_sha256({"first": "a", "second": "b"})
    assert first == x3c.settings_sha256({"first": "a", "second": "b"})
    assert first != x3c.settings_sha256({"first": "a", "second": "c"})
    text = json.dumps(x3c.SETTINGS, ensure_ascii=False)
    for phrase in ("확인용은 열지 않고", "점수·방식·순위·맞은 조각은 싣지 않는다", "desert",
                   "1% 조건",
                   "0.7707", "0.55", "닿음인 질의만"):
        assert phrase in text
    assert x3c.METHODS == ("M2·P0", "M5·P0")


def test_paths_keep_rows_and_labels_outside_the_repository():
    paths = x3c._paths(x3c.ARCHIVE)  # noqa: SLF001
    for name in ("rows", "vectors", "table", "labels", "lists"):
        assert paths[name].parent == x3c.ARCHIVE
    for name in ("config", "check0", "results", "report"):
        assert paths[name].parent == x3c.TRIALS
    assert x3c.REPO_ROOT not in x3c.ARCHIVE.parents
