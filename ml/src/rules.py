"""엔진 규칙의 판 — 고친 작은 규칙들을 판마다 켜고 끈다(통합 모델 설계 §7-18·§7-20·§7-21·§7-23·
§7-24·§7-26).

판(MARKLENS_RULES)
    v1.4.16  기본 — v1.4.14 의 항목 + 설명적 이름의 이름 닮음 상한 C'''(descriptive_cap, §7-26).
             판 이름은 계수 JSON 과 맞춤(v1.4.15 는 계수 JSON 만의 판 — 규칙은 v1.4.14).
    v1.4.14  v1.4.13 의 항목 + 닮은 글자·음절마다 띄운 이름·X1 가운데 포함·X1 어순이 바뀐
             결합·회사 형태를 뗀 이름을 후보 풀과 유명 상표 확인에도(§7-24).
    v1.4.13  v1.4.12 의 항목 + 붙여 쓴 회사 형태·종합 판매업은 그 업종의 판매업이 있으면
             넓히지 않음·같은 약한 낱말의 관념 상한·기능어 les(§7-23).
    v1.4.12  v1.4.11 의 항목 + (3)(4)가 잘못 좁힌 두 갈래의 보정(§7-21).
    v1.4.11  v1.4.10 의 항목 + 식별력 판정의 정리 다섯(§7-20).
    v1.4.10  v1.4.10 의 항목만(short_spelling·x3_english_names·famous_no_split, §7-18).
    v1.4.9   되돌리기 — 항목을 모두 끈다(v1.4.9 의 엔진 그대로). 예전 되돌리기
             (MARKLENS_FAMOUS_TOKENS=legacy·MARKLENS_X3_SCORER=minilm)를 켜면 MARKLENS_RULES 를 따로
             주지 않아도 v1.4.9 로 본다 — 그 되돌리기들이 예전 판과 바이트까지 같은 응답을 내게.

항목(ITEMS)
    short_spelling     (v1.4.10) 짧은 낱말의 철자 헛경고: 요부 낱말이 둘 이상인 이름에서 짧은 낱말
                       (한글 2음절 이하·로마자와 숫자 4자 이하) 하나가 상대와 한 글자만 다른 것은
                       철자 축의 낱말 비교에 쓰지 않는다(글자 그대로 같으면 그대로) — x2_ortho
    x3_english_names   (v1.4.10) 관념 캐시의 이름을 엔진 후보의 이름과 같게(한글명이 없으면
                       영문명) — backend semantic_search
    famous_no_split    (v1.4.10) 유명 예외 낱말(등록부 기준 목록)은 상품 접미어 분리로 쪼개지
                       않는다 — distinctiveness
    아래 다섯은 v1.4.11 의 식별력 항목 — 엔진의 채점·관념 캐시·학습 특징이 켠 모델에만
    (load_distinctiveness(engine=True)), 기본 적재와 유명 상표 확인에는 쓰지 않는다:
    famous_common_terms      보통 낱말인 유명 낱말을 그 업종의 3호에(descriptive_terms_added.json)
    company_forms            회사 형태 낱말(주식회사·Inc. …)은 업종 불문 식별력 없는 말
    generic_name_codes       1호를 질의의 유사군으로(류만 같은 고시 명칭은 아님 — 카페 + 나무)
    retail_descriptive_codes 35류(판매업)로만 맞는 3호는 질의의 35류 유사군이 그 낱말의 상품을
                             파는 판매업일 때만(의류 + 커피 는 아님)
    famous_piece_generic     쌍의 공통 약한 낱말을 찾을 때만 유명 표기의 v1.4.9 조각을 본다
                             (엽기떡볶이 ↔ … 떡볶이)
    아래 둘은 v1.4.12 — v1.4.11 의 (3)(4)를 보정(엔진 모델에만):
    food_service_generic       질의에 음식 제공 서비스 유사군(S120602·S120603)이 있으면 먹고
                               마시는 상품(29·30·32·33류)의 1호 명칭을 그 질의의 1호로(피자집 +
                               오징어튀김)
    general_retail_descriptive 명칭에 파는 상품이 적히지 않은 종합 판매업 유사군(S2090 편의점업·
                               슈퍼마켓업 …)은 (4)로 좁히지 않음(편의점 + 마카롱)

    아래 넷은 v1.4.13(2026-12-02, 통합 모델 설계 §7-23 — 항목마다 따로 잰 것):
    company_form_split   붙여 쓴 한글 회사 형태(마크렌즈주식회사·블루협동조합)를 낱말로 뗀다 —
                         distinctiveness.split_goods_suffix(축·낱말 판정·뺀 낱말이 같은 이름, 엔진
                         모델에만)
    general_retail_specific 질의의 유사군에 종합 판매업(S2090)과 함께 그 업종의 판매업 유사군이
                         따로 있으면 35류 3호를 넓히지 않는다(옷가게 세트 + 커피는 3호 아님 —
                         엔진 모델에만; 쌍 판정에서도 이 조건은 질의의 유사군만으로 —
                         distinctiveness.query_goods)
    x3_same_weak_cap     관념: 쌍에서 뺀 약한 낱말이 두 이름에 같은 글자로 있으면 점수가 그 낱말을
                         뺀 나머지끼리의 점수를 넘지 않는다(Ember Coffee) — x3_pieces
    famous_function_word 유명 예외 낱말 가운데 기능어 les(TOUS LES JOURS)를 영문 기능어로(엔진
                         모델에만)

    아래 다섯은 v1.4.14(2026-12-02, 통합 모델 설계 §7-24 — 항목마다 따로 재서 조건을 맞춘 것):
    latin_confusables    비교용 이름에서 라틴 글자와 섞인 키릴·그리스 닮은 글자를 라틴으로
                         (STARBUCKS 의 A 를 키릴 글자로 — 한계 정리 M-19 ①) — pair_axes.compare_name
    syllable_join        비교용 이름에서 한 음절 한글 낱말이 이어진 구간을 붙여 견줌(블 루 커 피 —
                         M-19 ②) — pair_axes.compare_name
    x1_inner_contain     X1 포함 검사를 가운데 포함까지(더스타벅스카페 — M-21) — x1_phonetic
    x1_swapped_order     X1 어순이 바뀐 결합(부산에어 / 에어부산 — M-21) — x1_phonetic
    company_form_pools   질의의 붙여 쓴 회사 형태를 뗀 꼴을 후보 풀·유명 상표 확인에도(M-3) —
                         backend multi_search

시험했지만 넣지 않은 것: 관념의 '흔한 말 + 다른 말' 두 낱말 상한(x3_weak_pair — 3차 기준용
번역어·동의어에서 단독 규칙이 켜지는 수가 37 → 31 로 미리 정한 한도 3쌍보다 많이 줄어, 통합 모델
설계 §7-18 2절). v1.4.13 후보 가운데 famous_weak_with_others(약한 표기가 다른 말과 함께면 유명
예외를 안 씀 — 텍사스 BBQ 가 요부 없는 이름이 되어 여전히 위험)는 넣지 않았다(§7-23). v1.4.14
후보 가운데 X1 두 음절 포함(x1_two_syllable — 지어낸 이름 대조군 1.5 → 12.0% 등 조건 3 미달)·붙여 쓴
한글 낱말 끝의 약한 낱말 떼기(hangul_weak_suffix — 치과의 전역 점수가 θ 와 같은 0.5 라 바른치과가
나뉘지 않아 목표 미달)·철자 v3(문자 종류가 다른 토큰은 짝 계산에서 빼기 — 3차 진행 조건 CI 하한
−0.125)는 넣지 않았다(§7-24).

    아래 하나는 v1.4.16(2026-12-02, 통합 모델 설계 §7-26 — 한계 정리 M-1):
    descriptive_cap      설명적 이름의 이름 닮음 상한 C''' — 요부 없는 질의의 이름 있는 판단을
                         주의까지로, 이름 전체·문자 종류별 부분이 거의 같거나 후보가 질의(또는
                         조각이 아닌 낱말을 뺀 질의)를 품으면 그대로(src.descriptive_cap — §7-25 의
                         C'' 는 넣지 않음)

시험 항목(TRIAL_ITEMS — 어느 판에도 들지 않고 MARKLENS_RULES_ITEMS 로만 켠다): 지금은 없다.

MARKLENS_RULES_ITEMS(측정 전용) — 쉼표로 적은 항목만 켠다(가장 새 판일 때). 항목마다 따로 잴 때
쓴다(model_leftovers_check). 서비스에서는 쓰지 않는다.
"""

from __future__ import annotations

import os

ENV = "MARKLENS_RULES"
ITEMS_ENV = "MARKLENS_RULES_ITEMS"
CURRENT = "v1.4.16"
PREVIOUS = "v1.4.9"  # 예전 되돌리기가 뜻하는 판(항목 모두 끔)
ITEMS_V1410 = ("short_spelling", "x3_english_names", "famous_no_split")
ITEMS_V1411 = ("famous_common_terms", "company_forms", "generic_name_codes",
               "retail_descriptive_codes", "famous_piece_generic")
ITEMS_V1412 = ("food_service_generic", "general_retail_descriptive")
ITEMS_V1413 = ("company_form_split", "general_retail_specific", "x3_same_weak_cap",
               "famous_function_word")
ITEMS_V1414 = ("latin_confusables", "syllable_join", "x1_inner_contain", "x1_swapped_order",
               "company_form_pools")
ITEMS_V1416 = ("descriptive_cap",)
ITEMS = ITEMS_V1410 + ITEMS_V1411 + ITEMS_V1412 + ITEMS_V1413 + ITEMS_V1414 + ITEMS_V1416
TRIAL_ITEMS: tuple[str, ...] = ()  # 측정 전용 — 어느 판에도 들지 않음(지금은 없음)
KNOWN_ITEMS = ITEMS + TRIAL_ITEMS
# 판 → 그 판에서 켜지는 항목
MODE_ITEMS: dict[str, tuple[str, ...]] = {"v1.4.16": ITEMS,
                                          "v1.4.14": ITEMS_V1410 + ITEMS_V1411 + ITEMS_V1412
                                          + ITEMS_V1413 + ITEMS_V1414,
                                          "v1.4.13": ITEMS_V1410 + ITEMS_V1411 + ITEMS_V1412
                                          + ITEMS_V1413,
                                          "v1.4.12": ITEMS_V1410 + ITEMS_V1411 + ITEMS_V1412,
                                          "v1.4.11": ITEMS_V1410 + ITEMS_V1411,
                                          "v1.4.10": ITEMS_V1410, "v1.4.9": ()}
MODES = tuple(MODE_ITEMS)
OLDER_ROLLBACKS = (("MARKLENS_FAMOUS_TOKENS", "legacy"), ("MARKLENS_X3_SCORER", "minilm"))

__all__ = ["CURRENT", "ENV", "ITEMS", "ITEMS_ENV", "ITEMS_V1410", "ITEMS_V1411", "ITEMS_V1412",
           "ITEMS_V1413", "ITEMS_V1414", "ITEMS_V1416", "KNOWN_ITEMS", "MODES", "TRIAL_ITEMS",
           "MODE_ITEMS", "PREVIOUS", "active_items", "enabled", "rules_mode"]


def rules_mode(mode: str | None = None) -> str:
    """판 — 인자 > MARKLENS_RULES > 예전 되돌리기가 켜져 있으면 v1.4.9 > 가장 새 판. 모르는 값이면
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
    """그 판에서 켜진 항목. 가장 새 판에서 MARKLENS_RULES_ITEMS 가 있으면 그 가운데 적힌 것만
    (측정 전용)."""
    current = rules_mode(mode)
    items = frozenset(MODE_ITEMS[current])
    if current != CURRENT:
        return items
    raw = os.environ.get(ITEMS_ENV)
    if raw is None:
        return items
    chosen = {item.strip() for item in raw.split(",") if item.strip()}
    unknown = chosen - set(KNOWN_ITEMS)
    if unknown:
        raise ValueError(f"{ITEMS_ENV} 에 모르는 항목: {sorted(unknown)}")
    return frozenset(chosen)


def enabled(item: str, mode: str | None = None) -> bool:
    if item not in KNOWN_ITEMS:
        raise ValueError(f"모르는 규칙 항목: {item!r}")
    return item in active_items(mode)
