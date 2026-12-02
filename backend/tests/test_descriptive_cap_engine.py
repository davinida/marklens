"""설명적 이름의 이름 닮음 상한 C'''(엔진 규칙 v1.4.16 항목 descriptive_cap — 통합 모델 설계 §7-26,
한계 정리 M-1)의 엔진 쪽 — FAKE_ML.

- 질의 이름에 요부가 없을 때(QueryContext.descriptive_cap) 그 쌍에서도 질의 쪽에 요부가 없는 이름
  있는 판단의 등급을 주의까지로 두고 규칙 descriptive_cap 을 붙인다. 이름이 거의 같으면(near)
  그대로.
- 로고만·이미지만 판단과는 상한 뒤에 견주므로 이미지로 오른 등급은 그대로 남는다.
- 업종 없이 본 등급(cross_goods)도 같은 판단이라 같은 상한.
- 질의 단위 표시는 규칙 항목이 켜졌을 때만(되돌리기 MARKLENS_RULES=v1.4.14 면 거짓).
"""

from __future__ import annotations

import dataclasses

import pytest
from fastapi.testclient import TestClient

from backend.src.core import multi_search as ms
from backend.src.main import app

rm = ms.rm
NAME = "더미상표1"
CAFE = ["G0502", "S2039"]  # 픽스처 상표와 겹치지 않는 유사군 — 업종이 다르다
# 이름이 매우 닮은 이름 있는 판단(호칭·철자 단독 규칙) — 그 쌍에서 질의 쪽에 요부가 없다
NAMED = {"x1_d": 0.99, "x2_text_d": 0.9, "x3_d": None, "x2_whole": None, "x4": None,
         "has_meaning_both": False, "has_distinctive_part_a": False,
         "has_distinctive_part_b": True, "mark_type": "문자"}


@pytest.fixture(scope="module")
def client(fake_ml_mode):
    if not fake_ml_mode:
        pytest.skip("FAKE_ML 픽스처(더미 9건) 전용 테스트")
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ("MARKLENS_RULES", "MARKLENS_RULES_ITEMS"):
        monkeypatch.delenv(name, raising=False)


def _context(goods=None, **changes) -> ms.QueryContext:
    pooled = ms.search_pool(name=NAME, goods_codes=goods)
    base = ms.make_context(pooled.query_name, pooled.goods, pooled.embedding, pooled.query_type,
                           pooled.x3_on)
    return dataclasses.replace(base, **changes)


def test_cap_applies_to_descriptive_queries_only(client):
    plain = _context(descriptive_cap=True, logo_floor=False, nameless_floor=False)
    off = dataclasses.replace(plain, descriptive_cap=False)
    before, _ = ms._candidate_judgment(NAMED, True, off, None, False)
    assert rm.GRADES.index(before.result.grade) >= rm.GRADES.index("검토 권장")
    capped, _ = ms._candidate_judgment(NAMED, True, plain, None, False)
    assert capped.result.grade == "주의" and ms.DESCRIPTIVE_CAP in capped.triggers
    assert capped.result.prob == before.result.prob  # 위험도·기여도는 그대로, 등급만
    assert capped.triggers[:-1] == before.triggers  # 원래 규칙 뒤에 덧붙임


def test_near_same_name_and_pairs_with_a_salient_query_side_keep_the_grade(client):
    plain = _context(descriptive_cap=True, logo_floor=False, nameless_floor=False)
    before, _ = ms._candidate_judgment(NAMED, True, dataclasses.replace(
        plain, descriptive_cap=False), None, False)
    for features, near in ((NAMED, True), ({**NAMED, "has_distinctive_part_a": True}, False),
                           (NAMED, None)):
        judged, _ = ms._candidate_judgment(features, True, plain, None, near)
        assert judged.result.grade == before.result.grade
        assert ms.DESCRIPTIVE_CAP not in judged.triggers


def test_image_judgments_are_compared_after_the_cap(client):
    """로고가 같으면 이미지만 판단의 등급이 남는다 — 상한은 이름 닮음에만."""
    plain = _context(descriptive_cap=True, logo_floor=True, nameless_floor=False,
                     nameless_level="도형")
    model = ms.state.model
    image_only = ms._judge(ms._image_only_features(0.99, "도형"), model, "도형")
    assert rm.GRADES.index(image_only.result.grade) > rm.GRADES.index("주의")
    judged, _ = ms._candidate_judgment(NAMED, True, plain, 0.99, False)
    assert judged.result.grade == image_only.result.grade
    assert ms.NAMELESS_FLOOR in judged.triggers
    # 이름 없는 판단(질의에 이름이 없거나 후보에 이름이 없음)은 건드리지 않는다
    nameless = {**NAMED, "x1_d": None, "x2_text_d": None, "x2_whole": 0.99}
    left, _ = ms._candidate_judgment(nameless, False, plain, 0.99, False)
    assert ms.DESCRIPTIVE_CAP not in left.triggers


def test_grade_without_goods_follows_the_same_cap(client):
    plain = _context(goods=CAFE, descriptive_cap=True, logo_floor=False, nameless_floor=False)
    features = {**NAMED, "x4": 0.0}
    capped = ms._cross_goods(features, True, plain, None, 0.0, False)
    kept = ms._cross_goods(features, True, plain, None, 0.0, True)
    assert capped["grade_without_goods"] == "주의" and not capped["flagged"]
    assert rm.GRADES.index(kept["grade_without_goods"]) >= rm.GRADES.index("검토 권장")


def test_query_flag_follows_the_rules_switch(client, monkeypatch):
    monkeypatch.setattr(ms.dc, "query_plain", lambda *a, **k: True)
    pooled = ms.search_pool(name=NAME)
    args = (pooled.query_name, pooled.goods, pooled.embedding, pooled.query_type, pooled.x3_on)
    assert ms.make_context(*args).descriptive_cap  # 기본 v1.4.16
    monkeypatch.setenv("MARKLENS_RULES", "v1.4.14")
    assert not ms.make_context(*args).descriptive_cap
    monkeypatch.setenv("MARKLENS_RULES", "v1.4.16")
    assert not ms.make_context(None, *args[1:]).descriptive_cap  # 이름 없는 질의


def test_fixture_names_are_not_descriptive(client):
    """픽스처 이름(더미상표1)은 조어라 상한이 걸리지 않고 응답에 새 규칙이 나오지 않는다."""
    data = ms.multi_search(name=NAME, top_k=5).to_dict()
    assert all(ms.DESCRIPTIVE_CAP not in c["risk"]["rule_triggers"] for c in data["candidates"])
