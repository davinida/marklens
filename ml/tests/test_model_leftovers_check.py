"""측정 스크립트 ml/scripts/model_leftovers_check.py 의 C'(설명적 이름의 이름 닮음 상한 — 시험했지만
넣지 않음, 통합 모델 설계 §7-19)와 4절 빈틈 가정(식별력 설계 §11)의 순수 부분."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import model_leftovers_check as mlc

REPO_ROOT = Path(__file__).resolve().parents[2]
PRESETS = REPO_ROOT / "shared" / "goods_map" / "business_presets.json"


def test_whole_name_similarity_is_for_the_whole_name():
    assert mlc.cprime_similarity("FOX", "FOX") == 1.0
    assert mlc.cprime_similarity("SNOW FACTORY", "snow factory") == 1.0
    assert mlc.cprime_similarity("맛있는 떡볶이", "땡초 동대문 엽기떡볶이") < 0.8
    # 두 문자로 같이 쓴 이름은 이름 전체로 보면 낮다 — C' 가 실제 분쟁을 내린 까닭(§7-19)
    assert mlc.cprime_similarity("Cool Touch", "쿨터치 COOL TOUCH") < 0.8
    assert mlc.cprime_similarity("", "FOX") == 0.0


@pytest.mark.parametrize("grade,pair_plain,similarity,limit,expected", [
    ("위험", True, 0.5, 0.9, True),
    ("검토 권장", True, 0.85, 0.9, True),
    ("검토 권장", True, 0.85, 0.8, False),  # 기준값 이상이면 그대로
    ("주의", True, 0.1, 0.9, False),
    ("위험", False, 0.1, 0.9, False),
    ("위험", True, None, 0.9, False),
])
def test_cap_rule(grade, pair_plain, similarity, limit, expected):
    assert mlc.cprime_capped(grade, pair_plain=pair_plain, similarity=similarity,
                             limit=limit) is expected


def test_common_gap_table_uses_known_presets_and_flags_wrong_transliterations():
    known = {preset["id"] for preset in json.loads(PRESETS.read_text(encoding="utf-8"))}
    for word, (presets, extra, kind, absolute) in mlc.COMMON_GAPS.items():
        assert set(presets) <= known, word
        assert kind and all(1 <= c <= 45 for c in extra)
        assert absolute == (not presets and not extra), word  # 업종 없이 넣는 것은 지명(절대)뿐
    # 사람이 본 음역 표시는 7절의 빈틈 낱말(영문 1호·3호)에만
    assert {"cherry", "berry", "baby"} <= set(mlc.MANUAL_TRANSLITERATION_FLAGS)
    assert mlc.GAP_CASES == ("transliteration", "common")
