"""다빈-1 정답 데이터 3차 수집(trials_round3) — 네트워크·비공개 데이터 없이.

규칙 파일(형식·정규식), A·C·E 원문 규칙(합성 심결문), 시작 시각·카운터 달 가드, 종류별·전체 상한,
계획표 고르기(C → E → A, 한 사건은 한 번), B 고르기, 사건 단위 나누기.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

import pytest

from backend.scripts import trials_collect as tc
from backend.scripts import trials_round3 as r3

RULES = r3.load_rules()
TEXT_RULES = r3.TextRules.from_rules(RULES)
KINDS = tc.load_kinds(tc.KINDS_CONFIG_PATH)


def _analysis(**extra) -> dict:
    base = {"주문결과": "취소", "결론조문": "34-7:부정", "선등록소멸취소": "0", "결론추론": "",
            "표장유사_소결": "비유사", "상품유사_소결": "", "권리범위_근거": "",
            "상표유형_추정": "문자", "결정축_추정": "호칭|관념", "본문_저명": "0", "본문_주지": "0",
            "본문_부정한목적": "0", "본문_저명주지_실질": "0"}
    return {**base, **extra}


def _text(*sentences: str) -> str:
    body = "\n".join(sentences)
    return ("1. 기초사실\n가. 이 사건 출원상표\n표장: 테스트\n2. 판단\n가. 표장의 유사 여부\n"
            f"{body}\n3. 결론\n이 사건 심판청구는 이유 있다.\n")


def _row(title: str = "sun road", desc: str = "거절결정불복") -> dict:
    return {"심판번호": "2025100000001", "종류": desc, "심결월": "202605", "상표명칭": title}


def _classify(text: str, analysis: dict | None = None, row: dict | None = None, **kw):
    return r3.classify_case(text, analysis or _analysis(), row or _row(), TEXT_RULES, KINDS, **kw)


# ---- 규칙 파일 ------------------------------------------------------------------------------


def test_rules_file_is_fixed_and_complete():
    assert RULES["version"] == r3.RULES_VERSION
    assert RULES["시작_시각"] == "2026-12-01T00:00:00+09:00"
    budget = RULES["예산"]
    assert budget["상한"] == 950 and budget["시연_예비"] + budget["유명_상표_마무리_예비"] \
        + budget["수집"] + budget["여유"] == budget["상한"]
    assert budget["수집_기본_배분"] == {"A": 50, "C": 150, "E": 350, "B": 100}  # 다른 배분안 ①
    assert sum(budget["수집_기본_배분"].values()) == budget["수집"]
    assert set(RULES["종류"]) == {"A", "B", "C", "D", "E"}
    assert "팀원 키는 허락받은 경우에만" in budget["카운터"]
    assert r3.file_sha(r3.RULES_PATH) == r3.file_sha(r3.RULES_PATH)


# ---- A ---------------------------------------------------------------------------------------


def test_a1_needs_dissimilar_marks_and_a_stated_goods_finding():
    stated = _text("양 상표는 외관과 호칭이 서로 다르다.",
                   "이 사건 출원상표의 지정상품과 선등록상표의 지정상품은 서로 동일·유사하다.")
    assert "A" in _classify(stated).types
    skipped = _text("표장이 서로 비유사하므로 지정상품이 동일·유사한지 여부에 관하여 살펴볼 "
                    "필요 없이 7호에 해당하지 아니한다.")
    assert "A" not in _classify(skipped).types
    negative = _text("양 상표는 표장 및 지정상품이 서로 유사하지 않으므로 권리범위에 속하지 "
                     "않는다.")
    assert "A" not in _classify(negative).types
    claimed = _text("청구인은 지정상품이 동일·유사하다고 주장한다.")
    assert "A" not in _classify(claimed).types
    similar_marks = _classify(stated, _analysis(표장유사_소결="유사", 결론조문="34-7:긍정",
                                                주문결과="기각"))
    assert "A" not in similar_marks.types and similar_marks.mark == "유사"


def test_a2_pairs_use_the_goods_overlap_after_labelling():
    assert r3.is_a2({"최종라벨": "비유사", "판단축": "외관|호칭", "x4": "0.4"})
    assert not r3.is_a2({"최종라벨": "비유사", "판단축": "상품", "x4": "0.4"})  # 상품만으로 비유사
    assert not r3.is_a2({"최종라벨": "비유사", "판단축": "외관", "x4": "0.01"})
    assert not r3.is_a2({"최종라벨": "유사", "판단축": "외관", "x4": "1"})
    assert not r3.is_a2({"최종라벨": "비유사", "판단축": "외관", "x4": ""})


# ---- C ---------------------------------------------------------------------------------------


def test_c_needs_a_figure_and_an_appearance_judgement():
    appearance = _text("양 표장은 외관이 서로 상이하다.")
    assert "C" in _classify(appearance, row=_row(title="")).types  # 목록 상표명칭 비어 있음
    assert "C" not in _classify(appearance).types  # 이름 있고 도형 문구 없음
    figure = _text("이 사건 출원상표는 도형만으로 구성된 표장이고, 양 표장은 외관이 서로 상이하다.")
    assert "C" in _classify(figure).types
    generic = _text("문자와 도형부분이 결합된 표장으로, 양 표장은 외관이 서로 상이하다.")
    assert "C" not in _classify(generic).types  # 도형부분만 말한 것은 도형 위주가 아님
    no_appearance = _text("양 표장은 호칭이 서로 다르다.")
    assert "C" not in _classify(no_appearance, _analysis(결정축_추정="호칭"),
                                row=_row(title="")).types


# ---- E ---------------------------------------------------------------------------------------


def test_e_needs_concept_to_decide_against_the_other_axes():
    contrast = _text("양 표장은 외관과 호칭은 다르나 관념이 동일하여 유사하다.")
    verdict = _classify(contrast)
    assert "E" in verdict.types and verdict.subtype == "동의어"
    with_sound = _text("양 표장은 외관은 다르나 호칭 및 관념이 동일하여 유사하다.")
    assert "E" not in _classify(with_sound).types  # 관념이 호칭과 같은 쪽 — 호칭이 가름
    all_three = _text("양 표장은 외관, 호칭, 관념이 모두 상이하다.")
    assert "E" not in _classify(all_three).types
    unjudged = _text("양 상표는 관념의 유사 여부를 판단하기 어렵다.",
                     "양 표장은 호칭이 서로 다르다.")
    assert "E" not in _classify(unjudged).types
    coined = _text("양 상표는 조어 상표이므로 관념상 서로 비유사하다.", "외관이 서로 다르다.")
    assert "E" not in _classify(coined).types
    negative = _text("양 표장은 호칭이 유사하나 관념이 서로 달라 전체적으로 비유사하다.")
    verdict = _classify(negative)
    assert "E" in verdict.types and verdict.subtype == "그 밖"


def test_e_subtypes():
    translation = _text("양 표장은 외관과 호칭은 다르나 영어 단어를 번역하면 관념이 "
                        "동일하다.")
    assert _classify(translation).subtype == "번역어"
    scripts = _text("양 표장은 외관과 호칭은 다르나 관념이 동일하다.")
    # 로마자 대 한글
    assert _classify(scripts, counterpart_name="태양의 길").subtype == "번역어"
    figure = _text("도형의 형상은 다르지만 외관과 호칭은 다르나 관념이 동일하다.")
    assert _classify(figure).subtype == "도형과 문자"


def test_boilerplate_sentences_are_ignored():
    standard = _text("상표의 유사 여부는 외관·호칭·관념을 객관적·전체적·이격적으로 관찰하여 "
                     "판단하여야 "
                     "하므로 외관과 호칭이 다르더라도 관념이 동일하면 유사하다.")
    assert "E" not in _classify(standard).types


def test_grade_gate_follows_the_existing_rules():
    dismissed = _classify(_text("외관과 호칭은 다르나 관념이 동일하다."),
                          _analysis(주문결과="각하"))
    assert dismissed.gate.startswith("3등급") and not dismissed.types
    fame = _classify(_text("외관과 호칭은 다르나 관념이 동일하다."),
                     _analysis(본문_저명주지_실질="1"))
    assert fame.gate.startswith("2등급(인지도)") and not fame.types


def test_polarity_reads_negations():
    assert r3.polarity("유사", "하지아니하다") == "-"
    assert r3.polarity("동일", "하다") == "+"
    assert r3.polarity("상이", "하다") == "-"


# ---- 나누기 -----------------------------------------------------------------------------------


def test_split_is_by_case_and_about_one_in_five():
    keys = [f"T:{2020100000000 + i}" for i in range(2000)]
    held = sum(r3.split_of(k) == "확인용" for k in keys)
    assert 320 <= held <= 480
    assert r3.split_of("T:1") == r3.split_of("T:1")
    assert r3.split_key({"심판번호": "1", "family": "ab12"}) == "F:ab12"
    assert r3.split_key({"심판번호": "1", "family": ""}) == "T:1"
    assert r3.split_key({"기준_출원번호": "4020200000001"}) == "B:4020200000001"


# ---- run 가드·상한 -----------------------------------------------------------------------------


def test_run_refuses_before_the_start_and_in_the_wrong_counter_month():
    start = "2026-12-01T00:00:00+09:00"
    with pytest.raises(r3.Stop) as early:
        r3.check_start(datetime(2026, 11, 30, 23, 59, tzinfo=r3.KST), start, "2026-11", "2026-12")
    assert early.value.code == r3.EXIT_TOO_EARLY
    with pytest.raises(r3.Stop) as month:  # 00:00 KST 뒤지만 카운터는 아직 11월(UTC)
        r3.check_start(datetime(2026, 12, 1, 3, 0, tzinfo=r3.KST), start, "2026-11", "2026-12")
    assert month.value.code == r3.EXIT_TOO_EARLY
    r3.check_start(datetime(2026, 12, 1, 9, 5, tzinfo=r3.KST), start, "2026-12", "2026-12")


def test_remaining_respects_type_and_total_caps():
    plan = {"상한": {"수집_전체": 650, "A": 200, "B": 100, "C": 150, "E": 200}}
    state = {"호출": {"A": 190, "B": 0, "C": 0, "E": 0}}
    assert r3.remaining(state, plan, "A") == 10
    state = {"호출": {"A": 200, "B": 100, "C": 150, "E": 190}}
    assert r3.remaining(state, plan, "E") == 10
    state = {"호출": {"A": 200, "B": 100, "C": 150, "E": 200}}
    assert r3.remaining(state, plan, "E") == 0


def _write_plan(base: Path, *, rules_sha: str | None = None) -> dict:
    plan = {"규칙_sha256": rules_sha or r3.file_sha(r3.RULES_PATH), "달": "2026-12",
            "시작_시각": RULES["시작_시각"],
            "상한": {"수집_전체": 650, "A": 200, "B": 100, "C": 150, "E": 200},
            "종류별": {k: {"호출": {"상대_표장_서지_조회": 4}} for k in ("A", "C", "E")}}
    (base / r3.PLAN_NAME).write_text(json.dumps(plan), encoding="utf-8")
    r3._write_csv(base / r3.QUEUE_NAME, r3.QUEUE_COLUMNS,
                  [{"심판번호": "2025100000001", "종류": "거절결정불복", "계획_종류": "C"},
                   {"심판번호": "2025100000002", "종류": "무효", "계획_종류": "E"}])
    return plan


def _args(base: Path, kind: str, max_calls: int) -> argparse.Namespace:
    return argparse.Namespace(base=str(base), rules=str(r3.RULES_PATH), type=kind,
                              max_calls=max_calls, key_env=None, counter=None)


def test_run_before_the_start_makes_no_session(tmp_path):
    _write_plan(tmp_path)
    called = []
    code = r3.run_run(_args(tmp_path, "C", 10), now=datetime(2026, 11, 29, tzinfo=r3.KST),
                      session_factory=lambda cap: called.append(cap))
    assert code == r3.EXIT_TOO_EARLY and called == []
    assert not (tmp_path / r3.STATE_NAME).exists()


def test_run_refuses_when_the_rules_changed(tmp_path):
    _write_plan(tmp_path, rules_sha="0" * 64)
    assert r3.run_run(_args(tmp_path, "C", 10)) == r3.EXIT_RULES


def test_fetch_uses_the_type_queue_and_keeps_the_lookup_reserve(tmp_path, monkeypatch):
    plan = _write_plan(tmp_path)
    state = r3.load_state(tmp_path / r3.STATE_NAME, "sha")
    seen = {}

    class FakeSession:
        def __init__(self, cap):
            self.max_calls, self.counted, self.api_calls, self.downloads = cap, 6, 3, 3

    def fake_fetch(args, session):
        seen["queue"] = [r["심판번호"] for r in r3._read_csv(Path(args.queue))]
        seen["cap"] = session.max_calls
        return 0

    monkeypatch.setattr(tc, "run_fetch", fake_fetch)
    assert r3.fetch_type("C", plan, state, tmp_path, 500, FakeSession) == 0
    assert seen == {"queue": ["2025100000001"], "cap": 150 - 4}  # 서지 조회 몫 4 를 남김
    assert state["호출"]["C"] == 6
    state["호출"]["C"] = 149
    with pytest.raises(r3.Stop):
        r3.fetch_type("C", plan, state, tmp_path, 500, FakeSession)


# ---- 계획표 ------------------------------------------------------------------------------------


def _pool_row(number: int, title: str, month: str = "202605", desc: str = "거절결정불복") -> dict:
    return {"심판번호": str(number), "종류": desc, "심결월": month, "상표명칭": title}


YIELDS = {
    "A": {"전체": {"쌍_per_원문": 0.07},
          "묶음": {"거절결정불복": {"사건": 100, "쌍_per_원문": 0.1}}},
    "C": {"전체": {"쌍_per_원문": 0.05}, "묶음": {"이름 없음": {"사건": 100, "쌍_per_원문": 0.2},
                                            "이름 있음": {"사건": 100, "쌍_per_원문": 0.01}}},
    "E": {"전체": {"쌍_per_원문": 0.05},
          "묶음": {"뜻 있는 영문": {"사건": 100, "쌍_per_원문": 0.18}}},
}


def test_plan_picks_narrow_pools_first_and_counts_a_case_once():
    pool = [_pool_row(1, ""), _pool_row(2, "sun road"), _pool_row(3, "가나"),
            _pool_row(4, ""), _pool_row(5, "moon")]
    plan = r3.build_plan(pool, {"A": 10, "C": 4, "E": 4, "B": 0}, YIELDS, 0.0,
                         lambda name: name in ("sun road", "moon"),
                         {"상한3_평균": 0.5, "서지_확인_비율": 1.0}, b_base_count=0)
    c_cases = [c["심판번호"] for c in plan["C"]["사건"]]
    e_cases = [c["심판번호"] for c in plan["E"]["사건"]]
    a_cases = [c["심판번호"] for c in plan["A"]["사건"]]
    assert c_cases == ["1", "4"]  # 이름 빈 사건 먼저(4회 = 원문 2건)
    assert set(e_cases) == {"2", "5"}  # 뜻 있는 영문
    assert a_cases == ["3"]  # 남은 것
    assert plan["C"]["호출"]["합"] == 4 and plan["C"]["예상_정답_쌍"] == 0.4
    assert not set(c_cases) & set(e_cases) | set(c_cases) & set(a_cases)


def test_b_plan_and_alternative_grid():
    plan = r3.build_plan([], {"A": 0, "C": 0, "E": 0, "B": 100}, YIELDS, 0.0, lambda _: False,
                         {"상한3_평균": 0.5, "서지_확인_비율": 0.9}, b_base_count=1000)
    assert plan["B"]["이름_검색"] == 66 and plan["B"]["호출"]["합"] == 66 + 33
    grid = r3.allocation_grid(650, 100)
    assert grid and all(sum(a.values()) == 650 and a["B"] == 100 and min(a.values()) >= 50
                        for a in grid)


# ---- B ---------------------------------------------------------------------------------------


def _judge() -> r3.NameJudge:
    return r3.NameJudge(key=lambda s: "".join(ch for ch in s.casefold() if ch.isalnum()),
                        sound=lambda a, b: 0.95 if a[:3] == b[:3] else 0.0,
                        spelling=lambda a, b: 0.8 if a[:3] == b[:3] else 0.0,
                        script=lambda key: "latin")


def test_b_pick_keeps_registered_other_owner_disjoint_classes_and_similar_names():
    base = {"상표명": "Sunroad", "출원인": "갑 주식회사", "류": "30|43"}
    items = [
        {"ApplicationNumber": "1", "Title": "SUNROAD", "ApplicationStatus": "등록",
         "ApplicantName": "을", "GoodClassificationCode": ["09"]},
        {"ApplicationNumber": "2", "Title": "Sunroad", "ApplicationStatus": "등록",
         "ApplicantName": "갑", "GoodClassificationCode": ["09"]},  # 같은 출원인
        {"ApplicationNumber": "3", "Title": "Sunroad", "ApplicationStatus": "등록",
         "ApplicantName": "병", "GoodClassificationCode": ["43"]},  # 류 겹침
        {"ApplicationNumber": "4", "Title": "Sunroad", "ApplicationStatus": "출원",
         "ApplicantName": "정", "GoodClassificationCode": ["25"]},  # 등록 아님
        {"ApplicationNumber": "5", "Title": "Sunrise", "ApplicationStatus": "등록",
         "ApplicantName": "무", "GoodClassificationCode": ["25"]},  # 닮음(가짜 판정)
        {"ApplicationNumber": "6", "Title": "Moon", "ApplicationStatus": "등록",
         "ApplicantName": "기", "GoodClassificationCode": ["25"]},
    ]
    picked = r3._b_pick(items, base, _judge(), {}, 3)
    assert [p["ApplicationNumber"] for p in picked] == ["1", "5"]
    assert picked[0]["_이름"][0] == "같음"


def test_b_offline_pairs_need_other_owner_and_no_goods_overlap():
    records = [
        {"출원번호": "1", "상표한글명": "Sunroad", "출원인": "갑", "류": [30],
         "유사군": ["G0301"]},
        {"출원번호": "2", "상표한글명": "SUNROAD", "출원인": "을", "류": [9],
         "유사군": ["G390802"]},
        {"출원번호": "3", "상표한글명": "Sunroad", "출원인": "갑", "류": [9],
         "유사군": ["G390802"]},
        {"출원번호": "4", "상표한글명": "Sunroad", "출원인": "병", "류": [9],
         "유사군": ["G0301"]},
    ]
    judge = _judge()
    bases = [{**records[0], "_이름": "Sunroad", "_정규화": judge.normalize("Sunroad")}]
    pairs = r3.b_offline_pairs(records, bases, judge, {})
    assert [p["후보_출원번호"] for p in pairs] == ["2"]


def test_applicant_keys_normalize_company_forms():
    assert r3.applicant_keys("주식회사 갑을 | (주)병정", {}) == {"갑을", "병정"}
    assert r3.applicant_keys("ABC Co., Ltd.", {}) == r3.applicant_keys("abc", {})
