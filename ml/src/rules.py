"""엔진 규칙의 판 — v1.4.10(2026-11-29, 통합 모델 설계 §7-18)에서 고친 작은 규칙들을 켜고 끈다.

판(MARKLENS_RULES)
    v1.4.10  기본 — 아래 항목을 켠다.
    v1.4.9   되돌리기 — 항목을 모두 끈다(v1.4.9 의 엔진 그대로). 예전 되돌리기
             (MARKLENS_FAMOUS_TOKENS=legacy·MARKLENS_X3_SCORER=minilm)를 켜면 MARKLENS_RULES 를 따로
             주지 않아도 v1.4.9 로 본다 — 그 되돌리기들이 예전 판과 바이트까지 같은 응답을 내게.

항목(ITEMS — 판 v1.4.10 에서 켜지는 것)
    short_spelling     짧은 낱말의 철자 헛경고: 요부 낱말이 둘 이상인 이름에서 짧은 낱말(한글 2음절
                       이하·로마자와 숫자 4자 이하) 하나가 상대와 한 글자만 다른 것은 철자 축의 낱말
                       비교에 쓰지 않는다(글자 그대로 같으면 그대로) — x2_ortho
    x3_english_names   관념 캐시의 이름을 엔진 후보의 이름과 같게(한글명이 없으면 영문명) —
                       backend semantic_search
    famous_no_split    유명 예외 낱말(등록부 기준 목록)은 상품 접미어 분리로 쪼개지 않는다 —
                       distinctiveness

시험했지만 넣지 않은 것: 관념의 '흔한 말 + 다른 말' 두 낱말 상한(x3_weak_pair — 3차 기준용
번역어·동의어에서 단독 규칙이 켜지는 수가 37 → 31 로 미리 정한 한도 3쌍보다 많이 줄어, 통합 모델
설계 §7-18 2절).

MARKLENS_RULES_ITEMS(측정 전용) — 쉼표로 적은 항목만 켠다(판 v1.4.10 일 때). 항목마다 따로 잴 때
쓴다(model_leftovers_check). 서비스에서는 쓰지 않는다.
"""

from __future__ import annotations

import os

ENV = "MARKLENS_RULES"
ITEMS_ENV = "MARKLENS_RULES_ITEMS"
CURRENT = "v1.4.10"
PREVIOUS = "v1.4.9"
MODES = (CURRENT, PREVIOUS)
ITEMS = ("short_spelling", "x3_english_names", "famous_no_split")
OLDER_ROLLBACKS = (("MARKLENS_FAMOUS_TOKENS", "legacy"), ("MARKLENS_X3_SCORER", "minilm"))

__all__ = ["CURRENT", "ENV", "ITEMS", "ITEMS_ENV", "MODES", "PREVIOUS", "active_items",
           "enabled", "rules_mode"]


def rules_mode(mode: str | None = None) -> str:
    """판 — 인자 > MARKLENS_RULES > 예전 되돌리기가 켜져 있으면 v1.4.9 > v1.4.10. 모르는 값이면
    ValueError(기동을 막는다)."""
    value = (mode if mode is not None else os.environ.get(ENV, "")).strip().lower()
    if not value:
        older = any(os.environ.get(name, "").strip().lower() == old
                    for name, old in OLDER_ROLLBACKS)
        return PREVIOUS if older else CURRENT
    if value not in MODES:
        raise ValueError(f"{ENV} 는 {'·'.join(MODES)} 중 하나 (받은 값: {value!r})")
    return value


def active_items(mode: str | None = None) -> frozenset[str]:
    """그 판에서 켜진 항목. MARKLENS_RULES_ITEMS 가 있으면 그 가운데 적힌 것만(측정 전용)."""
    if rules_mode(mode) != CURRENT:
        return frozenset()
    raw = os.environ.get(ITEMS_ENV)
    if raw is None:
        return frozenset(ITEMS)
    chosen = {item.strip() for item in raw.split(",") if item.strip()}
    unknown = chosen - set(ITEMS)
    if unknown:
        raise ValueError(f"{ITEMS_ENV} 에 모르는 항목: {sorted(unknown)}")
    return frozenset(chosen)


def enabled(item: str, mode: str | None = None) -> bool:
    if item not in ITEMS:
        raise ValueError(f"모르는 규칙 항목: {item!r}")
    return item in active_items(mode)
