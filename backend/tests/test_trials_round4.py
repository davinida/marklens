"""정답 데이터 4차 수집(trials_round4, 한계 정리 M-30) — 네트워크·비공개 데이터 없이.

규칙 파일(형식·예산), 섞은 순서의 재현, 기존 정답 쌍을 1·2·3차 라벨까지 넓히기, 받기 가드(규칙·큐·
카운터 달·상한), 세 번째 판정 대상.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from backend.scripts import trials_collect as tc
from backend.scripts import trials_round3 as r3
from backend.scripts import trials_round4 as r4

RULES = r4.load_rules()


def test_rules_file_is_fixed_and_complete():
    assert RULES["version"] == r4.RULES_VERSION
    for key in ("목적", "시작_조건", "공통", "고르기", "예산", "라벨", "평가"):
        assert RULES[key], key
    budget = RULES["예산"]
    assert budget["월"] == "2026-12"
    assert budget["심판사항"]["상한"] == 400 and budget["심판사항"]["사건"] == 200
    assert budget["상표"]["상한"] == 100
    # 틀은 3차 '공통'과 같다(제외의 기존 정답 쌍만 1·2·3차 라벨까지 넓힘, C 예외 없음)
    common3 = r3.load_rules()["공통"]
    for key in ("목록_종류", "심결문유무", "출원번호_앞자리", "청구인당_심결월", "목록_family당"):
        assert RULES["공통"][key] == common3[key], key
    assert "종류" in RULES["고르기"] and "A·B·C·E" in RULES["고르기"]["종류"]
    assert set(RULES["라벨"]["안내_sha256"]) == {"judge_guide_a.md", "judge_guide_b.md",
                                               "judge_guide_c.md"}
    assert RULES["라벨"]["나누기"].startswith("하지 않는다")
    assert "2,000회" in RULES["평가"]["AUC"] and "시드 0" in RULES["평가"]["AUC"]


def test_shuffle_is_fixed_and_ignores_the_input_order():
    pool = [{"심판번호": f"20251000{i:05d}"} for i in range(50)]
    first = r4.shuffled_pool(pool, r4.seed_value())
    again = r4.shuffled_pool(list(reversed(pool)), r4.seed_value())
    assert [r["심판번호"] for r in first] == [r["심판번호"] for r in again]
    assert [r["심판번호"] for r in first] != sorted(r["심판번호"] for r in pool)
    assert r4.seed_value() == int(r4.hashlib.sha256(r4.SEED_TEXT.encode()).hexdigest()[:16], 16)


def test_existing_pairs_include_labelled_rows_of_every_round():
    list_rows = {
        "2025100000001": {"심판번호": "2025100000001", "출원번호": "4020250000001", "등록번호": ""},
        "2025100000002": {"심판번호": "2025100000002", "출원번호": "4020250000002", "등록번호": ""},
    }
    labels = [
        {"심판번호": "2025100000001", "유사여부_확정": "유사", "상표A_번호": "4020250000001"},
        {"심판번호": "2025100000002", "유사여부_확정": "제외", "상표A_번호": ""},
    ]
    received = r3.Received(Path("."), list_rows, set(), {}, labels,
                           [{"심판번호": "2020100000009"}])
    r4.extend_pairs(received)
    assert received.pair_cases == {"2020100000009", "2025100000001"}  # 제외 행의 사건은 아님
    assert "4020250000001" in received.pair_marks()


def _write_plan(base: Path, *, rules_sha: str | None = None, month: str = "2026-12") -> dict:
    tc._write_csv(base / r4.QUEUE_NAME, r4.QUEUE_COLUMNS,
                  [{"심판번호": "2025100000001", "종류": "거절결정불복", "순위": 1}])
    plan = {"규칙_sha256": rules_sha or r3.file_sha(r4.RULES_PATH), "달": month,
            "큐_sha256": r3.file_sha(base / r4.QUEUE_NAME),
            "상한": {"심판사항": 400, "상표": 100}}
    (base / r4.PLAN_NAME).write_text(json.dumps(plan), encoding="utf-8")
    return plan


def _args(base: Path, max_calls: int) -> argparse.Namespace:
    return argparse.Namespace(base=str(base), rules=str(r4.RULES_PATH), max_calls=max_calls)


class FakeSession:
    def __init__(self, cap):
        self.max_calls, self.counted, self.api_calls, self.downloads = cap, 2, 1, 1


def _month(monkeypatch, month: str) -> None:
    from backend.src.core import kipris_client as kc

    monkeypatch.setattr(kc.RateLimiter, "_month_key", staticmethod(lambda *a, **k: month))


def test_run_refuses_changed_rules_queue_or_month(tmp_path, monkeypatch):
    _month(monkeypatch, "2026-12")
    _write_plan(tmp_path, rules_sha="0" * 64)
    assert r4.run_run(_args(tmp_path, 10), session_factory=FakeSession) == r4.EXIT_RULES
    _write_plan(tmp_path)
    (tmp_path / r4.QUEUE_NAME).write_text("심판번호\n2025100000009\n", encoding="utf-8")
    assert r4.run_run(_args(tmp_path, 10), session_factory=FakeSession) == r4.EXIT_RULES
    _write_plan(tmp_path, month="2027-01")
    called = []
    code = r4.run_run(_args(tmp_path, 10), session_factory=lambda cap: called.append(cap))
    assert code == r4.EXIT_TOO_EARLY and called == []
    assert not (tmp_path / r4.STATE_NAME).exists()


def test_run_caps_at_the_plan_and_keeps_a_state(tmp_path, monkeypatch):
    _month(monkeypatch, "2026-12")
    _write_plan(tmp_path)
    seen = {}

    def fake_fetch(args, session):
        seen["queue"] = Path(args.queue).name
        seen["cap"] = session.max_calls
        return 0

    monkeypatch.setattr(tc, "run_fetch", fake_fetch)
    assert r4.run_run(_args(tmp_path, 500), session_factory=FakeSession) == 0
    assert seen == {"queue": r4.QUEUE_NAME, "cap": 400}
    state = json.loads((tmp_path / r4.STATE_NAME).read_text(encoding="utf-8"))
    assert state["호출"] == 2
    state["호출"] = 399
    (tmp_path / r4.STATE_NAME).write_text(json.dumps(state), encoding="utf-8")
    assert r4.run_run(_args(tmp_path, 500), session_factory=FakeSession) == r4.EXIT_STOP


def _label(number: str, a: str, b: str, **extra) -> dict:
    row = {"심판번호": number, "상표B_번호": "", "유사여부_확정": a, "llm_b_유사여부": b,
           "확신도": "high", "llm_b_확신도": "high", "제외사유": "", "llm_b_제외사유": "",
           "유사여부_추정": ""}
    return {**row, **extra}


def test_third_judge_targets_follow_round3_without_subtypes():
    queue = {"1": {}, "2": {}, "3": {}, "4": {tc.AUGMENT_COLUMN: "도형 추정"}, "5": {}}
    rows = [
        _label("1", "유사", "비유사"),
        _label("2", "유사", "유사", 확신도="low"),
        _label("3", "유사", "유사", 유사여부_추정="비유사"),
        _label("4", "비유사", "비유사"),
        _label("5", "유사", "유사", 유사여부_추정="유사"),
        _label("9", "유사", "비유사"),  # 4차 큐가 아님
    ]
    flagged = {row["심판번호"]: reasons for row, reasons in r4.flagged_rows(rows, queue)}
    assert flagged == {"1": ["A≠B"], "2": ["확신도 low"], "3": ["추정과 다름"],
                       "4": ["2등급에서 살아남"]}
