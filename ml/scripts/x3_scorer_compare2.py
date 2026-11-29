"""관념(뜻) 점수 방식 2차 비교 — 이름을 조각으로도 견주는 방식과 "뜻이 있다" 판정을 넓히는 방식.

1차 비교(ml/scripts/x3_scorer_compare.py)에서 고른 M2(결함 둘을 고침 + LaBSE)에서도 맞는 짝 84개 중
48개가 문턱 아래였다(이름의 일부만 옮긴 번역어, 낱말을 하나씩 옮긴 구, 뜻이 없다고 판정된 질의).
점수 쪽 셋(M2·M5·M6) × 판정 쪽 셋(P0·P1·P2) 아홉 조합을 같은 묶음·같은 잣대로 재서 하나를 고른다.
재고 견줘서 보고만 한다 — 서비스 코드·모델 파일·등급 기준은 바꾸지 않는다. 견줄 방식은 이 스크립트
안에서만 구현한다. 임베딩은 LaBSE 만.

    check0     0절 — 1차 비교의 M2 를 1차 스크립트의 코드로 다시 계산(주 지표 42.9% 확인), "뜻 없음"
               으로 빠진 맞는 짝 여섯의 까닭, 지금 판정이 1음절 한글 낱말을 받는지
    bundles    1절 — 더하는 묶음(흔한 낱말만 같은 질의 100 + 지어낸 이름 대조군 기준용 100)
    freeze     설정(방식·조각 규칙·판정·묶음·지표·정리 방법·고르는 규칙·부트스트랩)을 결과 전에 고정
    run        아홉 조합의 원자료(순위·최고 점수·분쟁 쌍 점수·비용) + 읽을 목록 둘(4절 무관한
               질의 위쪽,
               3절 (마) 판정이 바뀐 DB 이름) — 주 지표는 계산하지 않는다
    summarize  읽고 붙인 표시(저장소 밖 labels_*.json)로 무관한 질의를 정리한 뒤 (가)–(바)·고르기
    report     표 → ml/data/trials/x3_scorer2_report.md

확인용은 열지 않고 계산도 하지 않는다. 묶음 목록·측정 결과의 목록은 저장소 밖 폴더(--archive, 기본
~/marklens-archive/x3-scorer-2-20261129/)에, 결과 표는 ml/data/trials/ 에만 둔다. KIPRIS 호출 0.
"""

from __future__ import annotations

import argparse
import functools
import hashlib
import json
import random
import re
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np

ML_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = ML_ROOT.parent
for _root in (ML_ROOT, REPO_ROOT):
    if str(_root) not in sys.path:
        sys.path.insert(0, str(_root))

from src.axes import x3_semantic as x3  # noqa: E402
from src.axes.x1_phonetic import normalize_name  # noqa: E402

from scripts import x3_scorer_compare as xs  # noqa: E402 — 1차 비교의 묶음·지표·쌍 도구

TRIALS = ML_ROOT / "data" / "trials"
STEM = "x3_scorer2"
ARCHIVE = Path.home() / "marklens-archive" / "x3-scorer-2-20261129"
FIRST_ARCHIVE = xs.ARCHIVE
CONTROL = TRIALS / "named_search_thresholds_control.json"
EXIT_STOP = 3
EXIT_REFUSED = 4

SEED = 0
BOOTSTRAP = 1000
BASE = xs.BASE
LABSE = xs.EMBEDDERS["LaBSE"]
# 1차 비교의 M2 기준선(지금 DB 에서 x3_benchmark 절차로 잰 값 — x3_scorer_results.json 의 쓴_값)
BASELINE = 0.1753
MODES = ("M2", "M5", "M6")
JUDGES = ("P0", "P1", "P2")
COMBOS = tuple(f"{mode}·{judge}" for mode in MODES for judge in JUDGES)
REFERENCE = "M2·P0"

# 조각에서 빼는 것 — 영어 기능어(관사·전치사·접속사·대명사 한정사), 숫자, 영문 한 글자
FUNCTION_WORDS = frozenset(
    "the a an of and or but nor for by since to in on at with from into onto over under as "
    "is are was were be been am my your our its his her their this that these those".split())
EN_ZIPF_P1 = 2.5  # P1 의 영어 빈도 기준(P0 은 x3.ZIPF_MIN_EN 3.0)
KO_SUFFIXES = ("들", "기")  # P1 — 사전에서 바로 찾지 못하면 떼고 다시 찾는 한글 끝
SINGLE_ZIPF = 4.5  # P2 — 1음절 한글 낱말도 이 빈도 이상이면 뜻이 있다고 본다

FALSE_RATES = (0.05, 0.01)
MAIN_RATE = 0.05
REVIEW_TOP = 20  # 4절 — 조합마다 무관한 질의의 위쪽 몇 개를 읽는가
REVIEW_LABELS = ("닿음", "조금", "무관")
DB_LIST = 30  # 3절 (마) — 판정이 바뀐 DB 이름을 몇 개까지 읽는가
DB_LABELS = ("맞음", "틀림", "애매")
CONTROL_MARGIN = 0.05
DISPUTE_MARGIN = 0.15
DISPUTE_MIN = 10
SLOW_MS = 50.0
CLOSE_MARGIN = 0.05
MIN_GAIN = 0.10
COST_QUERIES = 50
COST_WARMUP = 5
LIST_SIZE = 20

SETTINGS = {
    "목적": ("관념(뜻) 점수 방식을 한 번 더 견준다 — 이름을 조각으로도 견주는 방식(M5·M6)과 '뜻이 "
           "있다' 판정을 넓히는 방식(P1·P2)이 남은 맞는 짝을 풀면서 잘못 켜지는 일을 늘리지 않는지 "
           "재서 하나를 고른다. 재고 견줘서 보고만 한다 — 서비스 코드·모델 파일·등급 기준은 바꾸지 "
           "않는다. 임베딩은 LaBSE 만."),
    "나누는_방법": ("질의 글자(UTF-8)의 sha256 첫 바이트가 짝수면 기준용, 홀수면 확인용(1차와 같은 "
                "함수 x3_scorer_compare.half). 확인용은 열지 않고 계산도 하지 않는다."),
    "묶음": {
        "1차_묶음": ("1차 비교의 "
            "묶음(~/marklens-archive/x3-scorer-20261129/bundles.json — 진단 묶음 "
                  "+ 새로 뽑은 무관한 사전어 500)을 그대로. 낱말 쌍은 이번에 쓰지 않는다."),
        "흔한_낱말만_추가": ("진단 세션과 같은 방법으로 "
            "100개 — 식별력 모델이 약하다고 한 DB 이름의 "
                      "낱말 하나의 번역어 + 무관한 낱말(사람이 적은 원본: 저장소 밖 "
                      "weak_only_source.json). 진단 묶음이 쓴 약한 낱말 50개는 다시 쓰지 않는다. "
                      "약한 낱말이 실제로 DB 이름에서 약하다고 나오는지(x3_diagnosis."
                      "weak_token_records)와 질의가 겹치지 않는지 확인한다."),
        "지어낸_이름_대조군": ("named_search_thresholds_control.json "
            "의 기준용 100개 전부(진단 묶음의 "
                        "지어낸 이름 50개를 뽑은 대조군 — 그 50개를 포함)."),
        "더한_묶음도": "위 나누는 방법으로 나눠 기준용만 쓴다.",
    },
    "DB_이름": ("상표한글명을 서비스와 같이 다듬은 "
        "것(clean_name → 접미어 분리) 가운데 그 판정(P0·P1·P2)"
              "에서 뜻이 있는 고유한 이름. 판정이 넓어지면 풀도 넓어진다."),
    "점수_쪽": {
        "M2": ("1차의 M2 그대로 — 쌍의 약한 낱말(pair_generic, "
            "업종 없음, 결합 규칙 2)을 뺀 글자로, "
               "빼고 나서 어느 한쪽이라도 사전어가 남지 "
               "않으면 양쪽 모두 이름 전체로. 같은 글자면 1, "
               "아니면 LaBSE 코사인을 기준선 0.1753 으로 다시 맞춘 값. 판정이 꺼지면 점수 없음."),
        "M5": ("M2 + DB 이름을 조각으로도 견준다. 점수 = "
            "max(M2 점수, 질의 전체 글자와 DB 이름 조각 "
               "각각의 점수). DB 이름 조각: ① 이름 전체 ② "
               "약한 낱말을 뺀 낱말 하나하나 ③ 원래 이름에서 "
               "바로 붙어 있는 두 낱말(약한 낱말이 섞여도 "
               "된다). 영어 기능어(FUNCTION_WORDS)·숫자·영문 "
               "한 글자는 어느 조각에서도 뺀다(①은 그것들을 뺀 낱말들, ③은 둘 다 빼지 않는 낱말인 "
               "짝만). 붙여 쓴 말을 새로 나누지 않는다. 조각마다 그 조합의 판정을 적용해 뜻이 있는 "
               "조각만 쓴다. 질의 전체 글자 = 질의의 정규화 낱말 전부."),
        "M6": ("M5 + 질의도 같은 방법으로 조각을 낸다(① 질의 전체 ② 약한 낱말을 뺀 낱말 하나하나 ③ "
               "붙어 있는 두 낱말). 점수 = max(M2 점수, 질의 조각과 DB 조각의 모든 짝의 점수)."),
        "약한_낱말": ("조각의 '약한 낱말' = 식별력 모델 "
            "judge_name(이름, 업종 없음)이 약하다고 한 낱말"
                   "(쌍과 상관없이 이름마다 한 번). M2 점수의 약한 낱말은 1차와 같이 쌍마다."),
        "조각_1": ("지시의 'M2 가 견주는 글자(이름 전체)'는 "
            "쌍에 따라 약한 낱말을 뺀 글자일 때가 있어, "
                 "조각 ①은 이름 전체 글자로 두고 M2 점수도 늘 후보에 넣는다."),
        "분쟁_쌍": "이름A = 질의, 이름B = DB 쪽(M5 의 조각을 내는 쪽).",
    },
    "판정_쪽": {
        "P0": ("지금 판정(x3._is_word): 한글 2음절 이상은 "
            "빈도표 zipf ≥ 2.5 또는 합성어 폴백, 1음절은 "
               "62개 명사 목록에 있을 때만, 영어는 3자 이상이고 zipf ≥ 3.0."),
        "P1": ("P0 + 사전에서 바로 찾지 못한 한글 낱말은 "
            "끝의 '들'·'기'를 떼고 다시 찾는다(같은 한글 "
               "규칙으로). 영어는 기준을 zipf 2.5 로 낮추고, "
               "바로 찾지 못하면 복수 꼴(ies → y, es, s)을 "
               "떼고(3자 이상) 다시 찾는다."),
        "P2": "P1 + 1음절 한글 낱말도 zipf ≥ 4.5 이면 뜻이 있다고 본다(목록에 없어도).",
        "적용": ("질의와 DB 이름 양쪽에 똑같이 — 이름의 "
            "판정(풀·게이트), M2 의 '약한 낱말을 뺀 뒤 사전어가 "
               "남는가', 조각의 판정 모두. 임베딩하는 글자는 바꾸지 않는다."),
    },
    "재는_것": {
        "가": ("찾기 — 번역어·동의어 질의마다 그 판정의 DB 풀을 뜻 점수로 줄 세웠을 때 원래 상표의 "
              "순위(같은 점수는 가운데 순위, 점수 없음은 "
              "맨 뒤). 1위 비율·앞 5 비율·중앙 순위 — 전체, "
              "이름 전체를 옮긴 번역어(범위 '전체'), 일부만 "
              "옮긴 번역어(범위 '부분'), 동의어, 소리가 "
              "다른 순수 번역어."),
        "나": ("운영점 — 4절에서 정리한 무관한 질의가 그 "
            "조합의 풀에서 얻는 최고 점수(뜻 없음은 0)로 "
              "5%·1% 문턱(큰 순 ⌊rate·n⌋ 번째 다음 값)을 "
              "정하고 맞는 짝(점수 없음은 0)이 넘는 비율. "
              "정리하기 전 묶음으로 낸 값도 나란히. 주 지표의 95% 구간과 M2·P0 과의 차이의 구간"
              "(맞는 짝·무관한 질의를 복원추출 — 조합 사이에 같은 추출을 쓴다)."),
        "다": ("대조 — 흔한 낱말만 같은 질의(진단 기준용 "
            "+ 추가 기준용)와 지어낸 이름(대조군 기준용 "
              "100 의 기준용)이 그 조합의 정리한 5% 문턱을 넘는 비율과 수."),
        "라": ("분쟁 쌍 — 진단의 기준용 가운데 P0 기준으로 "
            "양쪽에 뜻이 있는 쌍(150)으로 묶음을 고정해, "
              "그 조합의 정리한 5% 문턱을 넘는 쌍의 수와 "
              "그 가운데 유사인 비율, 사건 가중 AUC 와 묶음 "
              "부트스트랩 구간. 제외 낱말은 학습 특징과 "
              "같이(쌍의 유사군, 결합 규칙 1). P1·P2 에서 새로 "
              "양쪽에 뜻이 생긴 기준용 쌍은 따로(수·문턱을 넘는 수·그 가운데 유사)."),
        "마": ("판정 — 맞는 짝 가운데 '뜻 없음'(질의나 "
            "원래 상표의 판정이 꺼짐)으로 빠지는 수. DB 의 "
              "다듬은 고유 이름 가운데 P0 에서 뜻이 없고 P1·P2 에서 뜻이 생기는 수와 목록(많으면 "
              f"random.Random(0) 으로 {DB_LIST}개씩 — P1 에서 "
              f"바뀐 것, P2 에서만 더 바뀐 것), 읽고 붙인 "
              "표시(맞음: 그 낱말이 그 이름에서 실제로 그 "
              "뜻으로 읽힘 / 틀림: 이름의 일부·조어·다른 "
              "뜻 / 애매)."),
        "바": ("비용 — 판정마다 DB 풀의 조각 수(뜻 있는 조각, 고유 글자)와 미리 계산하는 시간(그 "
              "글자 전부를 LaBSE 로 계산), 질의 하나를 "
              "계산하는 시간(그 방식이 질의에서 새로 계산할 "
              "글자 — M2·M5 는 질의 전체 하나, M6 은 질의 "
              "조각 전부를 한 번에 — 를 계산하고 풀 전체와의 "
              f"점수를 내는 데까지, 질의 {COST_QUERIES}개의 중앙값; 쌍의 약한 낱말 구하기는 모든 "
              "조합에 같아 뺀다)."),
    },
    "무관한_질의_정리": ("아홉 조합 각각에서 무관한 "
        "질의(진단 기준용 43 + 새로 뽑은 사전어 기준용 269)의 "
                     f"DB 최고 점수 위쪽 {REVIEW_TOP}개를 모아 "
                     f"합친 뒤, 질의와 그 조합들에서 최고 점수를 "
                     "준 DB 이름의 뜻이 닿는지 읽고 '닿음 / 조금 / 무관'으로 나눈다(저장소 밖 "
                     "labels_unrelated.json). 닿음 = 같은 뜻·번역·동의어·단복수·같은 대상의 다른 "
                     "이름(whales ↔ whale), 조금 = 같은 "
                     "분야·연상·상위개념(oranges ↔ apple), 무관 = "
                     "뜻이 닿지 않음. 질의의 최고 이름 가운데 "
                     "하나라도 닿음이면 그 질의는 닿음. 닿음인 "
                     "질의만 모든 조합에서 똑같이 무관한 질의 묶음에서 뺀다. 조금·무관은 그대로."),
    "부트스트랩": {"횟수": BOOTSTRAP, "씨앗": SEED,
               "단위": "(나) 맞는 짝·정리한 무관한 질의 각각 복원추출, (라) 묶음(사건) 복원추출"},
    "고르는_규칙": {
        "주_지표": "(나)의 정리한 5% 문턱 통과 비율.",
        "빼는_조건": [
            (f"(다)의 두 대조 묶음 가운데 하나라도 {REFERENCE} 보다 "
             f"{int(CONTROL_MARGIN * 100)}%p 넘게 높다."),
            (f"(라)에서 문턱을 넘는 쌍의 유사 비율이 "
                f"{REFERENCE} 보다 {int(DISPUTE_MARGIN * 100)}%p "
             f"넘게 낮다 — 단 문턱을 넘는 쌍이 {DISPUTE_MIN}개 미만인 조합은 이 조건을 쓰지 않고 "
             "보고만 한다."),
            f"질의 하나를 계산하는 시간이 {SLOW_MS:.0f}ms 를 넘는다.",
        ],
        "고르기": (f"남은 조합 가운데 주 지표가 가장 높은 "
            f"것. 1위와의 차이가 {int(CLOSE_MARGIN * 100)}%p "
                "안인 조합이 있으면 더 단순한 쪽 — M 을 "
                "먼저 보고(M2 > M5 > M6), 같으면 P(P0 > P1 > "
                "P2)."),
        "결론": (f"고른 조합의 주 지표가 {REFERENCE} 보다 {int(MIN_GAIN * 100)}%p 이상 높지 않으면 "
               f"{REFERENCE} 를 그대로 고른다."),
    },
    "기준선": f"LaBSE {BASELINE}(1차 비교에서 지금 DB 로 잰 값 — 모든 조합에 같다).",
}


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


_round = xs._round  # noqa: SLF001
file_sha256 = xs.file_sha256
share = xs.share


def settings_sha256(first_sha: str, second_sha: str, source_sha: str) -> str:
    payload = {"설정": SETTINGS, "1차_묶음_sha256": first_sha, "더한_묶음_sha256": second_sha,
               "원본_sha256": source_sha}
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()
                          ).hexdigest()


def split_combo(combo: str) -> tuple[str, str]:
    mode, judge = combo.split("·")
    return mode, judge


def simplicity(combo: str) -> tuple[int, int]:
    mode, judge = split_combo(combo)
    return MODES.index(mode), JUDGES.index(judge)


# ---- 판정(P0·P1·P2) ------------------------------------------------------------------------------

def _ko_direct(token: str, judge: str) -> bool:
    if len(token) == 1:
        if token in x3.KO_SINGLE_SYLLABLE_NOUNS:
            return True
        return judge == "P2" and x3.token_zipf(token) >= SINGLE_ZIPF
    return (x3.token_zipf(token) >= x3.ZIPF_MIN_KO
            or x3._compound_split(token) is not None)  # noqa: SLF001 — 관념 축의 합성어 폴백


def ko_stripped(token: str) -> list[str]:
    return [token[:-1] for suffix in KO_SUFFIXES if len(token) > 1 and token.endswith(suffix)]


def en_stripped(token: str) -> list[str]:
    out = []
    if token.endswith("ies"):
        out.append(token[:-3] + "y")
    if token.endswith("es"):
        out.append(token[:-2])
    if token.endswith("s"):
        out.append(token[:-1])
    return [word for word in out if len(word) >= x3.EN_MIN_LETTERS]


@functools.lru_cache(maxsize=200_000)
def is_word(token: str, judge: str) -> bool:
    """그 판정에서 낱말 하나에 뜻이 있는가. P0 은 관념 축의 판정(x3._is_word) 그대로."""
    language = x3._language(token)  # noqa: SLF001
    if language is None:
        return False
    if judge == "P0":
        return x3._is_word(token)  # noqa: SLF001
    if language == "en":
        if len(token) < x3.EN_MIN_LETTERS:
            return False
        if x3.token_zipf(token) >= EN_ZIPF_P1:
            return True
        return any(x3.token_zipf(word) >= EN_ZIPF_P1 for word in en_stripped(token))
    if _ko_direct(token, judge):
        return True
    return any(_ko_direct(word, judge) for word in ko_stripped(token))


def has_word(tokens, judge: str) -> bool:
    return any(is_word(token, judge) for token in tokens)


def why_word(token: str, judge: str) -> str:
    """판정이 켜진 까닭(보고용)."""
    if not is_word(token, judge):
        return "뜻 없음"
    if x3._is_word(token):  # noqa: SLF001
        return "P0 에서도"
    language = x3._language(token)  # noqa: SLF001
    if language == "en":
        if x3.token_zipf(token) >= EN_ZIPF_P1:
            return f"영어 기준 2.5(zipf {x3.token_zipf(token):.2f})"
        stem = next(word for word in en_stripped(token) if x3.token_zipf(word) >= EN_ZIPF_P1)
        return f"복수 꼴을 뗌 → {stem}(zipf {x3.token_zipf(stem):.2f})"
    if _ko_direct(token, judge):
        return f"1음절 빈도(zipf {x3.token_zipf(token):.2f})"
    stem = next(word for word in ko_stripped(token) if _ko_direct(word, judge))
    return f"끝을 뗌 → {stem}(zipf {x3.token_zipf(stem):.2f})"


# ---- 조각 ----------------------------------------------------------------------------------------

def is_piece_token(token: str) -> bool:
    return not (token in FUNCTION_WORDS or token.isdigit() or re.fullmatch(r"[a-z]", token))


def text_of(tokens) -> str:
    return xs.text_of(tokens)


def pieces(tokens: list[str], weak: frozenset[str]) -> list[tuple[str, ...]]:
    """이름의 조각(낱말 묶음) — ① 이름 전체 ② 약한 낱말을 뺀 낱말 하나하나 ③ 붙어 있는 두 낱말.
    글자가 같은 조각은 하나만. 기능어·숫자·영문 한 글자는 어느 조각에서도 뺀다."""
    kept = [token for token in tokens if is_piece_token(token)]
    out: list[tuple[str, ...]] = []
    if kept:
        out.append(tuple(kept))
    out += [(token,) for token in kept if token not in weak]
    out += [(left, right) for left, right in zip(tokens, tokens[1:])
            if is_piece_token(left) and is_piece_token(right)]
    seen: set[str] = set()
    unique = []
    for piece in out:
        text = text_of(piece)
        if text not in seen:
            seen.add(text)
            unique.append(piece)
    return unique


class Named:
    """다듬은 이름 하나 — 낱말, 조각의 약한 낱말, 조각."""

    __slots__ = ("name", "tokens", "weak", "pieces", "texts")

    def __init__(self, name: str, weak: frozenset[str]):
        self.name = name
        self.tokens = list(normalize_name(name))
        self.weak = weak
        self.pieces = pieces(self.tokens, weak)
        self.texts = [text_of(piece) for piece in self.pieces]

    def meaningful(self, judge: str) -> bool:
        return has_word(self.tokens, judge)

    def piece_mask(self, judge: str) -> list[bool]:
        return [has_word(piece, judge) for piece in self.pieces]


def weak_of(distinct, name: str) -> frozenset[str]:
    return frozenset(judged.token for judged in distinct.judge_name(name, None) if judged.is_weak)


class Pair2:
    """1차의 Pair 와 같은 쌍 — 판정을 조합마다 바꿀 수 있게 낱말만 들고 있는다(M1 의 결함 수정)."""

    __slots__ = ("full_a", "full_b", "left_a", "left_b")

    def __init__(self, name_a: str, name_b: str, generic: frozenset[str]):
        self.full_a = tuple(normalize_name(name_a))
        self.full_b = tuple(normalize_name(name_b))
        self.left_a = tuple(normalize_name(name_a, extra_generic=generic))
        self.left_b = tuple(normalize_name(name_b, extra_generic=generic))

    def texts(self, judge: str) -> tuple[str, str] | None:
        if not (has_word(self.full_a, judge) and has_word(self.full_b, judge)):
            return None
        if has_word(self.left_a, judge) and has_word(self.left_b, judge):
            return text_of(self.left_a), text_of(self.left_b)
        return text_of(self.full_a), text_of(self.full_b)


def m2_score(pair: Pair2, space: xs.Space, judge: str) -> float | None:
    texts = pair.texts(judge)
    return None if texts is None else space.similarity(*texts)


def recalibrated(cosines: np.ndarray, baseline: float) -> np.ndarray:
    """x3.recalibrate 를 배열로 — clip((cos − c₀)/(1 − c₀), 0, 1)."""
    return np.clip((cosines - baseline) / (1.0 - baseline), 0.0, 1.0)


def piece_score(query_texts: list[str], db_texts: list[str], space: xs.Space) -> float | None:
    """조각 글자들의 모든 짝 가운데 가장 높은 점수(글자가 같으면 1) — 하나도 없으면 None."""
    best = None
    for left in query_texts:
        for right in db_texts:
            value = space.similarity(left, right)
            best = value if best is None else max(best, value)
    return best


def combo_score(mode: str, judge: str, pair: Pair2, query: Named, db: Named,
                space: xs.Space) -> float | None:
    """한 쌍의 그 조합 점수(스칼라 — 분쟁 쌍과 시험용). 판정이 꺼지면 None."""
    base = m2_score(pair, space, judge)
    if base is None or mode == "M2":
        return base
    db_texts = [text for text, keep in zip(db.texts, db.piece_mask(judge)) if keep]
    if mode == "M5":
        query_texts = [text_of(query.tokens)] if query.meaningful(judge) else []
    else:
        query_texts = [text for text, keep in zip(query.texts, query.piece_mask(judge)) if keep]
    extra = piece_score(query_texts, db_texts, space)
    return base if extra is None else max(base, extra)


class PieceTable:
    """DB 풀의 조각을 한 행렬로 — 질의 하나와 이름 전부의 조각 점수를 한 번에."""

    def __init__(self, named: list[Named], space: xs.Space):
        owner, texts, masks = [], [], {judge: [] for judge in JUDGES}
        for index, item in enumerate(named):
            for text, *flags in zip(item.texts, *(item.piece_mask(judge) for judge in JUDGES)):
                owner.append(index)
                texts.append(text)
                for judge, flag in zip(JUDGES, flags):
                    masks[judge].append(flag)
        self.size = len(named)
        self.owner = np.asarray(owner, dtype=np.int64)
        self.texts = texts
        self.ids = {text: number for number, text in enumerate(sorted(set(texts)))}
        self.text_ids = np.asarray([self.ids[text] for text in texts], dtype=np.int64)
        space.prepare(texts)
        self.matrix = (np.stack([space.cache[text] for text in texts]) if texts
                       else np.zeros((0, 1), dtype=np.float32))
        self.masks = {judge: np.asarray(flags, dtype=bool) for judge, flags in masks.items()}
        self.baseline = space.baseline

    def best(self, query_texts: list[str], judge: str, space: xs.Space) -> np.ndarray:
        """이름마다 (질의 글자들 × 뜻 있는 조각)의 최고 점수 — 조각이 없으면 -inf."""
        out = np.full(self.size, -np.inf)
        if not query_texts or not len(self.texts):
            return out
        space.prepare(query_texts)
        vectors = np.stack([space.cache[text] for text in query_texts])
        scores = recalibrated(self.matrix @ vectors.T, self.baseline)
        query_ids = np.asarray([self.ids.get(text, -1) for text in query_texts])
        scores[self.text_ids[:, None] == query_ids[None, :]] = 1.0
        per_piece = scores.max(axis=1)
        per_piece[~self.masks[judge]] = -np.inf
        np.maximum.at(out, self.owner, per_piece)
        return out


def query_texts(mode: str, judge: str, query: Named) -> list[str]:
    if mode == "M5":
        return [text_of(query.tokens)] if query.meaningful(judge) else []
    return [text for text, keep in zip(query.texts, query.piece_mask(judge)) if keep]


def m2_scan(judge: str, pairs: list[Pair2], space: xs.Space) -> np.ndarray:
    """질의 하나 × DB 이름 전부의 M2 점수 — 판정이 꺼지면 NaN."""
    return np.asarray([np.nan if value is None else value
                       for value in (m2_score(pair, space, judge) for pair in pairs)])


def scan(mode: str, judge: str, base: np.ndarray, query: Named, table: PieceTable,
         space: xs.Space) -> np.ndarray:
    """질의 하나 × DB 이름 전부의 그 조합 점수(base = 그 판정의 M2 점수) — 판정이 꺼지면 NaN."""
    base = np.asarray(base, dtype=float)
    if mode == "M2":
        return base
    extra = table.best(query_texts(mode, judge, query), judge, space)
    out = np.fmax(base, np.where(np.isfinite(extra), extra, np.nan))
    out[np.isnan(base)] = np.nan
    return out


# ---- 지표 ----------------------------------------------------------------------------------------

def mid_rank(values: np.ndarray, index: int) -> float:
    """index 번째의 순위(1부터) — 같은 점수는 가운데, 점수 없음(NaN)은 맨 뒤."""
    filled = np.where(np.isnan(values), -1.0, values)
    own = filled[index]
    return 1.0 + float((filled > own).sum()) + (float((filled == own).sum()) - 1.0) / 2.0


def threshold(values, rate: float) -> float:
    return xs.threshold(values, rate)


def pass_rate(values, cut: float) -> float | None:
    return xs.pass_rate(values, cut)


def found_summary(rows: list[dict]) -> dict:
    ranks = [row["순위"] for row in rows]
    return {"질의": len(rows), "1위": share(sum(rank == 1.0 for rank in ranks), len(ranks)),
            "앞_5": share(sum(rank <= 5.0 for rank in ranks), len(ranks)),
            "중앙_순위": _round(float(np.median(ranks)), 1) if ranks else None,
            "뜻_없음": sum(row["점수"] is None for row in rows)}


FOUND_GROUPS = {
    "전체": lambda row: True,
    "번역어·이름_전체": lambda row: row["묶음"] == "가_번역어" and row["범위"] == "전체",
    "번역어·일부": lambda row: row["묶음"] == "가_번역어" and row["범위"] == "부분",
    "동의어": lambda row: row["묶음"] == "나_동의어",
    "순수_번역어(소리 다름)": lambda row: row["갈래"] == "전체·다름",
}


def bootstrap_main(positives: dict[str, np.ndarray], negatives: dict[str, np.ndarray], *,
                   rounds: int = BOOTSTRAP, seed: int = SEED) -> dict:
    """주 지표(5% 문턱 통과)의 구간과 M2·P0 과의 차이의 구간 — 조합 사이에 같은 추출."""
    rng = np.random.default_rng(seed)
    n_pos = len(next(iter(positives.values())))
    n_neg = len(next(iter(negatives.values())))
    draws = {combo: [] for combo in positives}
    for _ in range(rounds):
        pos_index = rng.integers(0, n_pos, n_pos)
        neg_index = rng.integers(0, n_neg, n_neg)
        for combo in positives:
            cut = threshold(negatives[combo][neg_index], MAIN_RATE)
            draws[combo].append(float((positives[combo][pos_index] > cut).mean()))
    reference = np.asarray(draws[REFERENCE])
    out = {}
    for combo, values in draws.items():
        values = np.asarray(values)
        out[combo] = {"ci95": [_round(np.percentile(values, 2.5)),
                               _round(np.percentile(values, 97.5))],
                      f"{REFERENCE}_보다_ci95": [_round(np.percentile(values - reference, 2.5)),
                                                _round(np.percentile(values - reference, 97.5))]}
    return out


def dispute_block(scores: np.ndarray, rows: list[dict], cut: float, rounds: int) -> dict:
    from scripts import train_risk_model_v14 as t4

    y = np.asarray([row["유사"] for row in rows])
    weight = np.asarray([row["가중"] for row in rows])
    over = scores > cut
    out = {"쌍": len(rows), "유사": int(y.sum()), "문턱을_넘는_쌍": int(over.sum()),
           "그_가운데_유사": int((over & (y == 1)).sum()),
           "넘는_쌍의_유사_비율": share(int((over & (y == 1)).sum()), int(over.sum()))}
    if len(rows) >= 2 and 0 < y.sum() < len(rows):
        boot = t4.Bootstrap(np.asarray([row["묶음"] for row in rows]), rounds, SEED)
        _, tie = np.unique(scores, return_inverse=True)
        pos, neg = (y == 1).astype(float), (y == 0).astype(float)
        out["AUC"] = _round(t4.weighted_auc(scores, y, weight))
        out["ci95"] = t4._ci(boot.values(  # noqa: SLF001
            lambda w: t4._tie_auc(tie, w * pos, w * neg),  # noqa: SLF001
            np.ones(len(rows), dtype=bool), weight))
    return out


def choose(table: dict[str, dict]) -> dict:
    """고르는 규칙(SETTINGS) — table[조합] = {주, 흔한, 지어낸, 분쟁_넘는, 분쟁_유사, ms}."""
    ref = table[REFERENCE]
    dropped: dict[str, list[str]] = {}
    report_only: dict[str, str] = {}
    for combo, row in table.items():
        reasons = []
        for key, label in (("흔한", "흔한 낱말만"), ("지어낸", "지어낸 이름")):
            if row[key] is not None and ref[key] is not None and \
                    row[key] - ref[key] > CONTROL_MARGIN + 1e-12:
                reasons.append(f"{label} +{(row[key] - ref[key]) * 100:.1f}%p")
        if row["분쟁_유사"] is not None and ref["분쟁_유사"] is not None:
            gap = ref["분쟁_유사"] - row["분쟁_유사"]
            if row["분쟁_넘는"] < DISPUTE_MIN:
                report_only[combo] = (f"문턱을 넘는 쌍 "
                    f"{row['분쟁_넘는']}개(<{DISPUTE_MIN}) — 유사 비율 "
                                      f"차 {gap * 100:+.1f}%p 는 보고만")
            elif gap > DISPUTE_MARGIN + 1e-12:
                reasons.append(f"분쟁 쌍 유사 비율 −{gap * 100:.1f}%p")
        if row["ms"] > SLOW_MS:
            reasons.append(f"질의 하나 {row['ms']:.1f}ms")
        if reasons:
            dropped[combo] = reasons
    eligible = [combo for combo in table if combo not in dropped]
    best = max(table[combo]["주"] for combo in eligible)
    leader = max(eligible, key=lambda combo: table[combo]["주"])
    close = sorted((combo for combo in eligible
                    if best - table[combo]["주"] <= CLOSE_MARGIN + 1e-12), key=simplicity)
    picked = close[0]
    gain = table[picked]["주"] - ref["주"]
    final = picked if gain >= MIN_GAIN - 1e-12 else REFERENCE
    return {"뺀_조합": dropped, "보고만": report_only, "남은_조합": eligible, "1위": leader,
            "1위_주_지표": _round(best), "5%p_안의_조합": close, "단순한_쪽": picked,
            f"{REFERENCE}_보다": _round(gain), "10%p_이상": bool(gain >= MIN_GAIN - 1e-12),
            "고른_조합": final, "고른_조합의_주_지표": _round(table[final]["주"])}


# ---- 묶음 ----------------------------------------------------------------------------------------

def resolve_weak_only(source: list[dict], weak_records: dict[str, dict], used: set[str],
                      existing: set[str]) -> tuple[list[dict], list[str]]:
    """사람이 적은 원본을 DB 와 맞춘다 — (묶음, 문제 목록)."""
    out, problems, seen = [], [], set()
    for item in source:
        word, query = item["약한_낱말"], item["질의"]
        record = weak_records.get(word)
        if record is None:
            problems.append(f"DB 이름에서 약한 낱말로 나오지 않는 '{word}'")
            continue
        if word in used:
            problems.append(f"진단 묶음이 이미 쓴 약한 낱말 '{word}'")
        if query in seen or query in existing:
            problems.append(f"겹치는 질의 '{query}'")
        seen.add(query)
        out.append({"질의": query, "약한_낱말": word,
                    "든_이름": str(record.get("상표한글명")).strip(),
                    "든_id": str(record["출원번호"]), "반": xs.half(query)})
    return out, problems


def made_up_items(control: dict) -> list[dict]:
    return [{"질의": row["이름"], "언어": row.get("언어"), "반": xs.half(row["이름"])}
            for row in control["대조군"]["이름"]["기준용"]]


def bundle_counts(bundles: dict) -> dict:
    return {name: {half: sum(1 for item in items if item["반"] == half) for half in xs.HALVES}
            for name, items in bundles.items() if isinstance(items, list)}


# ---- 명령 ----------------------------------------------------------------------------------------

def _paths(archive: Path) -> dict[str, Path]:
    return {"first": FIRST_ARCHIVE / "bundles.json", "source": archive / "weak_only_source.json",
            "bundles": archive / "bundles2.json", "config": TRIALS / f"{STEM}_config.json",
            "check0": TRIALS / f"{STEM}_check0.json", "raw": archive / "raw.json",
            "review": archive / "review_unrelated.json",
            "review_db": archive / "review_db_changes.json",
            "labels": archive / "labels_unrelated.json", "labels_db": archive / "labels_db.json",
            "results": TRIALS / f"{STEM}_results.json", "report": TRIALS / f"{STEM}_report.md",
            "lists": archive / "lists.json", "cost": archive / "cost.json"}


def _write(path: Path, payload) -> None:
    xs._write(path, payload)  # noqa: SLF001


def _inputs() -> dict[str, Path]:
    out = dict(xs._inputs())  # noqa: SLF001
    out["대조군"] = CONTROL
    return out


def base_only(items: list[dict]) -> list[dict]:
    return [item for item in items if item["반"] == BASE]


def command_check0(args) -> int:
    """0절 — 1차 스크립트의 코드(x3_scorer_compare)로 M2 를 다시 계산하고 판정을 살핀다."""
    from src.axes import distinctiveness as dx

    paths = _paths(args.archive)
    started = time.perf_counter()
    bundles = json.loads(paths["first"].read_text(encoding="utf-8"))
    records = xs.load_records()
    namer = xs.Namer(dx.load_distinctiveness())
    names = xs.db_names(records, namer)
    diagnosis = {name: base_only(items) for name, items in bundles["진단"].items()}
    found = [{**item, "묶음": name,
              "갈래": (f"{item.get('범위', '')}·{item.get('소리', '')}"
                     if name == "가_번역어" else "")}
             for name in ("가_번역어", "나_동의어") for item in diagnosis[name]]
    unrelated = [item["질의"] for item in diagnosis["다_무관한_사전어"]] + [
        item["질의"] for item in base_only(bundles["무관한_사전어_추가"])]
    pairs = xs.query_scores(namer, [item["질의"] for item in found] + unrelated, names)
    embedder = x3.SentenceTransformerEmbedder(LABSE)
    measured = xs.measure_baseline(embedder, records)
    space = xs.Space(embedder, BASELINE)
    space.prepare(xs.needed_texts([pair for row in pairs.values() for pair in row], True))
    table, rows = xs.found_table(found, pairs, names, namer, space, True)
    negative = [row["최고"] for row in xs.best_scores(unrelated, pairs, names, space, True)]
    positive = [row["점수"] or 0.0 for row in rows]
    first = json.loads((TRIALS / "x3_scorer_results.json").read_text(encoding="utf-8"))
    no_meaning = [row for row in rows if row["점수"] is None]
    reasons = {}
    for row in no_meaning:
        query = namer.name(row["질의"])
        reasons[row["질의"]] = [gate_detail(token) for token in normalize_name(query)]
    out = {"시각": _now(), "DB_이름(P0)": len(names), "맞는_짝": len(rows),
           "무관한_질의": len(negative),
           "기준선": {"쓴_값": BASELINE, "지금_다시_잰_값": measured},
           "M2_다시": {f"{int(rate * 100)}%": xs.operating_point(positive, negative, rate)
                     for rate in FALSE_RATES},
           "M2_1차": first["방식"]["M2"]["다_운영점"], "M2_찾기_다시": table,
           "뜻_없음으로_빠진_맞는_짝": {row["질의"]: row["원래"] for row in no_meaning},
           "뜻_없음의_까닭": reasons,
           "1음절_규칙": {"목록_크기": len(x3.KO_SINGLE_SYLLABLE_NOUNS),
                       "규칙": "1음절 한글은 빈도와 무관하게 62개 명사 목록에 있을 때만 뜻이 있다",
                       "목록에_없는_예": {word: _round(x3.token_zipf(word), 2)
                                    for word in ("삶", "죽", "숨", "쉼", "결", "철")
                                    if word not in x3.KO_SINGLE_SYLLABLE_NOUNS},
                       "빈도_4.5_이상인_1음절(빈도표)": single_syllable_census()},
           "걸린_시간_s": round(time.perf_counter() - started, 1)}
    _write(paths["check0"], out)
    print(json.dumps({key: out[key] for key in ("M2_다시", "M2_1차", "뜻_없음으로_빠진_맞는_짝")},
                     ensure_ascii=False))
    return 0


def gate_detail(token: str) -> dict:
    language = x3._language(token)  # noqa: SLF001
    info = {"낱말": token, "언어": language, "zipf": _round(x3.token_zipf(token), 2),
            "P0": is_word(token, "P0"), "P1": is_word(token, "P1"), "P2": is_word(token, "P2")}
    if language == "ko":
        if len(token) == 1:
            listed = token in x3.KO_SINGLE_SYLLABLE_NOUNS
            info["까닭"] = ("1음절인데 62개 명사 목록에 없음" if not listed
                         else "목록에 있음")
        elif x3.token_zipf(token) < x3.ZIPF_MIN_KO:
            split = x3._compound_split(token)  # noqa: SLF001
            info["까닭"] = ("빈도표에 없음(zipf < 2.5), 합성어 폴백도 안 됨"
                          + (" — 2음절이라 폴백 대상이 아님" if len(token) == 2 else "")
                          if split is None else "합성어 폴백")
        info["끝을_뗀_꼴"] = {word: _round(x3.token_zipf(word), 2) for word in ko_stripped(token)}
    elif language == "en":
        info["까닭"] = (f"영어 zipf {x3.token_zipf(token):.2f} < 3.0"
                      if x3.token_zipf(token) < x3.ZIPF_MIN_EN else "")
    info["P1_P2_까닭"] = {judge: why_word(token, judge) for judge in ("P1", "P2")}
    return info


def single_syllable_census() -> dict:
    table = x3._frequency_table("ko")  # noqa: SLF001
    singles = [word for word in table if len(word) == 1 and "가" <= word <= "힣"]
    high = [word for word in singles if x3.token_zipf(word) >= SINGLE_ZIPF]
    return {"1음절_항목": len(singles), "zipf_4.5_이상": len(high),
            "그_가운데_목록에_없음": len([w for w in high if w not in x3.KO_SINGLE_SYLLABLE_NOUNS])}


def command_bundles(args) -> int:
    from src.axes import distinctiveness as dx

    from scripts import x3_diagnosis as xd

    paths = _paths(args.archive)
    source = json.loads(paths["source"].read_text(encoding="utf-8"))
    first = json.loads(paths["first"].read_text(encoding="utf-8"))
    diagnosis_source = json.loads((xd.ARCHIVE / "bundles_source.json").read_text(encoding="utf-8"))
    used = {item["약한_낱말"] for item in diagnosis_source["라_흔한_낱말만"]}
    existing = {item["질의"] for items in first["진단"].values() for item in items}
    existing |= {item["질의"] for item in first["무관한_사전어_추가"]}
    records = xd.load_records()
    weak_records = xd.weak_token_records(records, dx.load_distinctiveness())
    weak_only, problems = resolve_weak_only(source["라_흔한_낱말만_추가"], weak_records, used,
                                            existing)
    control = json.loads(CONTROL.read_text(encoding="utf-8"))
    made = made_up_items(control)
    diagnosis_made = {item["질의"] for item in first["진단"]["마_지어낸_이름"]}
    if not diagnosis_made <= {item["질의"] for item in made}:
        problems.append("진단 묶음의 지어낸 이름이 대조군 기준용에 다 들어 있지 않다")
    bundles = {"라_흔한_낱말만_추가": weak_only, "마_지어낸_이름_대조군": made}
    print(json.dumps(bundle_counts(bundles), ensure_ascii=False))
    for problem in problems:
        print("문제:", problem)
    if problems:
        return EXIT_STOP
    _write(paths["bundles"], bundles)
    print("더한 묶음 sha256", file_sha256(paths["bundles"]))
    return 0


def command_freeze(args) -> int:
    paths = _paths(args.archive)
    if paths["config"].exists() and not args.force:
        print(f"거절: {paths['config']} 가 있습니다(--force — 결과를 본 뒤라면 보고할 것)",
              file=sys.stderr)
        return EXIT_REFUSED
    shas = {name: file_sha256(paths[name]) for name in ("first", "bundles", "source")}
    bundles = json.loads(paths["bundles"].read_text(encoding="utf-8"))
    config = {"설정_sha256": settings_sha256(shas["first"], shas["bundles"], shas["source"]),
              "고정한_때": _now(), "1차_묶음_sha256": shas["first"],
              "더한_묶음_sha256": shas["bundles"], "원본_sha256": shas["source"],
              "설정": SETTINGS, "더한_묶음_수": bundle_counts(bundles),
              "스크립트_sha256": file_sha256(Path(__file__)),
              "1차_스크립트_sha256": file_sha256(Path(xs.__file__)),
              "입력_sha256": {name: file_sha256(path) for name, path in _inputs().items()}}
    _write(paths["config"], config)
    print("설정 sha256", config["설정_sha256"])
    return 0


def _frozen(paths: dict) -> dict | None:
    if not paths["config"].exists():
        print("거절: 먼저 freeze", file=sys.stderr)
        return None
    config = json.loads(paths["config"].read_text(encoding="utf-8"))
    shas = {name: file_sha256(paths[name]) for name in ("first", "bundles", "source")}
    if config["설정_sha256"] != settings_sha256(shas["first"], shas["bundles"], shas["source"]):
        print("거절: 설정이나 묶음 목록이 고정본과 다릅니다(freeze --force 는 결과를 본 뒤의 변경 "
              "— 보고할 것)", file=sys.stderr)
        return None
    changed = [name for name, path in _inputs().items()
               if file_sha256(path) != config["입력_sha256"].get(name)]
    if changed:
        print(f"거절: 고정한 뒤 입력이 바뀌었습니다: {changed}", file=sys.stderr)
        return None
    return config


def dispute_rows(namer, distinct) -> tuple[list[dict], list[dict], dict]:
    """(고정한 150쌍, 그 밖의 기준용 쌍 가운데 이름이 둘 다 있는 쌍, 정보) — 쌍마다 Pair2·Named."""
    import csv

    from scripts import x3_diagnosis as xd

    data = xd.load_rows()
    base = xd.baseline_mask(data["y"], data["groups"])
    with xs.LABELS.open(encoding="utf-8", newline="") as handle:
        goods_by_key = {(row["심판번호"], row.get("상표B_번호", "") or ""): frozenset(
            code.strip() for field in ("goods_codes_this", "goods_codes_prior")
            for code in (row.get(field) or "").split(";") if code.strip())
            for row in csv.DictReader(handle)}
    fixed, others = [], []
    for index, row in enumerate(data["rows"]):
        if not base[index] or data["easy"][index]:
            continue
        values = data["values"][index]
        name_a = namer.distinct.split_goods_suffix(row.get("이름A") or "")
        name_b = namer.distinct.split_goods_suffix(row.get("이름B") or "")
        if not name_a.strip() or not name_b.strip():
            continue
        goods = goods_by_key.get((row["심판번호"], row.get("상대번호") or ""), frozenset())
        generic = distinct.pair_generic(name_a, name_b, goods or None,
                                        weak_run_version=xs.WEAK_RUN_FEATURES)
        item = {"쌍": Pair2(name_a, name_b, generic),
                "A": Named(name_a, weak_of(distinct, name_a)),
                "B": Named(name_b, weak_of(distinct, name_b)),
                "유사": 1.0 if xd.pair_label(row) == "유사" else 0.0,
                "가중": float(row["_w"]), "묶음": row["_group"], "저장값": float(values["x3_d"])}
        (fixed if values["miss_x3"] == 0.0 else others).append(item)
    return fixed, others, {"기준용_분쟁_쌍": int((base & ~data["easy"]).sum())}


def command_run(args) -> int:  # noqa: C901, PLR0915 — 단계가 많을 뿐 순서대로
    from src.axes import distinctiveness as dx

    paths = _paths(args.archive)
    config = _frozen(paths)
    if config is None:
        return EXIT_REFUSED
    out_path = args.out or paths["raw"]
    if out_path.exists() and not args.force:
        print(f"거절: {out_path} 가 있습니다(--force)", file=sys.stderr)
        return EXIT_REFUSED
    started = time.perf_counter()
    limit = args.limit
    first = json.loads(paths["first"].read_text(encoding="utf-8"))
    second = json.loads(paths["bundles"].read_text(encoding="utf-8"))
    records = xs.load_records()
    distinct = dx.load_distinctiveness()
    namer = xs.Namer(distinct)

    # DB 이름 — P2 풀(가장 넓다)을 만들고 판정마다 그 안에서 고른다
    all_names = sorted({namer.name(str(record.get("상표한글명") or "")) for record in records
                        if str(record.get("상표한글명") or "").strip()} - {""})
    named_all = {name: Named(name, weak_of(distinct, name)) for name in all_names}
    pool = [name for name in all_names if named_all[name].meaningful("P2")]
    in_pool = {judge: np.asarray([named_all[name].meaningful(judge) for name in pool])
               for judge in JUDGES}
    if not all(in_pool["P0"] <= in_pool["P1"]) or not all(in_pool["P1"] <= in_pool["P2"]):
        print("멈춤: 판정이 넓어지는데 풀이 줄었다", file=sys.stderr)
        return EXIT_STOP
    position = {name: index for index, name in enumerate(pool)}

    diagnosis = {name: base_only(items)[:limit] for name, items in first["진단"].items()}
    found = [{"질의": item["질의"], "원래_이름": item["원래_이름"], "묶음": name,
              "범위": item.get("범위", ""),
              "갈래": (f"{item.get('범위', '')}·{item.get('소리', '')}"
                     if name == "가_번역어" else "")}
             for name in ("가_번역어", "나_동의어") for item in diagnosis[name]]
    unrelated = [item["질의"] for item in diagnosis["다_무관한_사전어"]] + [
        item["질의"] for item in base_only(first["무관한_사전어_추가"])[:limit]]
    weak_only = [item["질의"] for item in diagnosis["라_흔한_낱말만"]] + [
        item["질의"] for item in base_only(second["라_흔한_낱말만_추가"])[:limit]]
    made = [item["질의"] for item in base_only(second["마_지어낸_이름_대조군"])[:limit]]
    groups = {"무관한": unrelated, "흔한_낱말만": weak_only, "지어낸_이름": made}
    queries = list(dict.fromkeys([item["질의"] for item in found] + unrelated + weak_only + made))
    cleaned = {query: namer.name(query) for query in queries}
    named_query = {query: Named(cleaned[query], weak_of(distinct, cleaned[query]))
                   for query in queries}
    pairs = {query: [Pair2(cleaned[query], name, distinct.pair_generic(
        cleaned[query], name, None, weak_run_version=xs.WEAK_RUN_SERVICE)) for name in pool]
        for query in queries}
    print(f"  쌍 준비: 질의 {len(queries)} × DB 풀(P2) {len(pool)} "
          f"({time.perf_counter() - started:.0f}초)", flush=True)
    fixed, others, dispute_info = dispute_rows(namer, distinct)

    embedder = x3.SentenceTransformerEmbedder(LABSE)
    space = xs.Space(embedder, BASELINE)
    texts: set[str] = set()
    for rows in pairs.values():
        for pair in rows:
            for judge in JUDGES:
                found_texts = pair.texts(judge)
                if found_texts and found_texts[0] != found_texts[1]:
                    texts.update(found_texts)
    for item in named_query.values():
        texts.update(item.texts)
        texts.add(text_of(item.tokens))
    for item in fixed + others:
        for judge in JUDGES:
            found_texts = item["쌍"].texts(judge)
            if found_texts:
                texts.update(found_texts)
        texts.update(item["A"].texts + item["B"].texts + [text_of(item["A"].tokens)])
    space.prepare(texts)
    table = PieceTable([named_all[name] for name in pool], space)
    print(f"  임베딩 {len(space.cache)}개·DB 조각 {len(table.texts)} "
          f"({time.perf_counter() - started:.0f}초)", flush=True)

    raw: dict = {"설정_sha256": config["설정_sha256"],
                 "스크립트_sha256(고정 때)": config["스크립트_sha256"],
                 "스크립트_sha256(잴 때)": file_sha256(Path(__file__)), "시작": _now(),
                 "스모크": bool(limit), "DB_다듬은_고유_이름": len(all_names),
                 "DB_풀": {judge: int(in_pool[judge].sum()) for judge in JUDGES},
                 "질의_수(기준용)": {"번역어·동의어": len(found),
                                **{key: len(value) for key, value in groups.items()},
                                "분쟁_쌍(고정)": len(fixed)},
                 **dispute_info, "조합": {}}
    target_index = {}
    for item in found:
        target = namer.name(item["원래_이름"])
        target_index[item["질의"]] = position.get(target)
    base_cache: dict[tuple[str, str], np.ndarray] = {}

    def values_of(mode: str, judge: str, query: str) -> np.ndarray:
        if (query, judge) not in base_cache:
            base_cache[(query, judge)] = m2_scan(judge, pairs[query], space)
        return scan(mode, judge, base_cache[(query, judge)], named_query[query], table, space)

    for combo in COMBOS:
        mode, judge = split_combo(combo)
        mask = in_pool[judge]
        pool_names = [name for name, keep in zip(pool, mask) if keep]
        block: dict = {"찾기": [], **{name: [] for name in groups}}
        for item in found:
            values = values_of(mode, judge, item["질의"])[mask]
            index = target_index[item["질의"]]
            pool_index = int(mask[:index].sum()) if index is not None and mask[index] else None
            if pool_index is None:
                row = {"순위": float(len(pool_names)), "점수": None, "DB_밖": True}
            else:
                score = values[pool_index]
                row = {"순위": mid_rank(values, pool_index),
                       "점수": None if np.isnan(score) else float(score)}
            filled = np.where(np.isnan(values), -1.0, values)
            best = int(np.argmax(filled))
            block["찾기"].append({"질의": item["질의"], "원래": item["원래_이름"],
                                "묶음": item["묶음"], "범위": item["범위"], "갈래": item["갈래"],
                                **row, "가장_높은_이름": pool_names[best],
                                "가장_높은_점수": None if np.isnan(values[best])
                                else float(values[best])})
        for group, members in groups.items():
            for query in members:
                values = values_of(mode, judge, query)[mask]
                filled = np.where(np.isnan(values), 0.0, values)
                best = int(np.argmax(filled))
                block[group].append({"질의": query, "최고": float(filled[best]),
                                     "이름": pool_names[best],
                                     "뜻_없음": bool(np.isnan(values).all())})
        block["분쟁_쌍"] = [_or_zero(combo_score(mode, judge, item["쌍"], item["A"], item["B"],
                                                space)) for item in fixed]
        newly = [item for item in others
                 if item["쌍"].texts("P0") is None and item["쌍"].texts(judge) is not None]
        block["새로_양쪽에_뜻"] = [{"점수": _or_zero(combo_score(mode, judge, item["쌍"], item["A"],
                                                             item["B"], space)),
                                 "유사": item["유사"]} for item in newly]
        raw["조합"][combo] = block
        print(f"  {combo} 끝 ({time.perf_counter() - started:.0f}초)", flush=True)
    raw["분쟁_쌍_표지"] = [{"유사": item["유사"], "가중": item["가중"], "묶음": item["묶음"]}
                       for item in fixed]
    raw["검산"] = {
        "분쟁_쌍_고정_수": len(fixed),
        "P0_풀_=_1차_DB_이름": pool_names_equal(pool, in_pool["P0"], records, namer),
        "고정한_분쟁_쌍이_P0_에서_모두_양쪽에_뜻": all(item["쌍"].texts("P0") is not None
                                              for item in fixed),
        "그_밖의_쌍인데_P0_에서_양쪽에_뜻(어긋남)": sum(item["쌍"].texts("P0") is not None
                                                for item in others),
        **first_session_check(raw["조합"][REFERENCE], limit)}
    raw["판정"] = judgment_stats(found, groups, named_query, named_all, all_names, namer,
                                 target_index, pool)
    raw["비용"] = cost(space, embedder, table, in_pool, [named_query[q] for q in queries],
                     [named_all[name] for name in pool])
    raw["걸린_시간_s"] = round(time.perf_counter() - started, 1)
    raw["끝"] = _now()
    _write(out_path, raw)
    if not limit:
        _write(paths["review"], review_unrelated(raw))
        _write(paths["review_db"], raw["판정"]["DB_바뀐_이름_목록"])
    print(json.dumps({"읽을_무관한_질의": len(review_unrelated(raw)),
                      "DB_판정_바뀜": raw["판정"]["DB_바뀐_수"],
                      "걸린_시간_s": raw["걸린_시간_s"]}, ensure_ascii=False))
    return 0


def first_session_check(block: dict, limit: int | None) -> dict:
    """M2·P0 = 1차 비교의 M2 인가 — 질의마다 점수·최고 점수의 최대 차."""
    path = FIRST_ARCHIVE / "rows.json"
    if limit or not path.exists():
        return {}
    first = json.loads(path.read_text(encoding="utf-8"))["M2"]
    old_found = {row["질의"]: row["점수"] for row in first["찾기"]}
    old_best = {row["질의"]: row["최고"] for row in first["무관한"]}
    found_gap = max(abs((row["점수"] or 0.0) - (old_found[row["질의"]] or 0.0))
                    for row in block["찾기"])
    none_same = all((row["점수"] is None) == (old_found[row["질의"]] is None)
                    for row in block["찾기"])
    best_gap = max(abs(row["최고"] - old_best[row["질의"]]) for row in block["무관한"])
    return {"M2·P0_대_1차_M2_맞는_짝_점수_최대_차": _round(found_gap, 6),
            "M2·P0_대_1차_M2_뜻_없음_같음": none_same,
            "M2·P0_대_1차_M2_무관한_최고_점수_최대_차": _round(best_gap, 6)}


def _or_zero(value: float | None) -> float:
    return 0.0 if value is None else float(value)


def pool_names_equal(pool: list[str], mask: np.ndarray, records: list[dict], namer) -> bool:
    return [name for name, keep in zip(pool, mask) if keep] == xs.db_names(records, namer)


def judgment_stats(found, groups, named_query, named_all, all_names, namer, target_index,
                   pool) -> dict:
    out: dict = {"맞는_짝이_뜻_없음": {}, "질의가_뜻_없음": {}}
    for judge in JUDGES:
        lost = []
        for item in found:
            query_ok = named_query[item["질의"]].meaningful(judge)
            target = namer.name(item["원래_이름"])
            target_ok = target in named_all and named_all[target].meaningful(judge)
            if not (query_ok and target_ok):
                lost.append(item["질의"])
        out["맞는_짝이_뜻_없음"][judge] = {"수": len(lost), "질의": lost}
        out["질의가_뜻_없음"][judge] = {
            group: sum(not named_query[query].meaningful(judge) for query in members)
            for group, members in groups.items()}
    changed = {}
    for judge in ("P1", "P2"):
        changed[judge] = [name for name in all_names if not named_all[name].meaningful("P0")
                          and named_all[name].meaningful(judge)]
    p2_only = [name for name in changed["P2"] if name not in set(changed["P1"])]
    rng = random.Random(SEED)

    def listed(names: list[str], judge: str) -> list[dict]:
        picked = names if len(names) <= DB_LIST else sorted(rng.sample(names, DB_LIST))
        return [{"이름": name, "켜진_낱말": {token: why_word(token, judge)
                                         for token in named_all[name].tokens
                                         if is_word(token, judge) and not is_word(token, "P0")}}
                for name in picked]

    out["DB_바뀐_수"] = {"P1": len(changed["P1"]), "P2": len(changed["P2"]),
                       "P2_에서만_더": len(p2_only)}
    out["DB_바뀐_이름_목록"] = {"P1": listed(changed["P1"], "P1"),
                            "P2_에서만_더": listed(p2_only, "P2")}
    return out


def cost(space, embedder, table: PieceTable, in_pool, queries: list[Named],
         pool_named: list[Named]) -> dict:
    """(바) — 미리 계산하는 시간과 질의 하나를 계산하는 시간."""
    out: dict = {"DB_조각(고유 글자)": {}, "미리_계산_s": {}, "질의_하나_ms": {}}
    for judge in JUDGES:
        names = [item for item, keep in zip(pool_named, in_pool[judge]) if keep]
        whole = sorted({text_of(item.tokens) for item in names})
        pieces_ = sorted({text for item in names
                          for text, keep in zip(item.texts, item.piece_mask(judge)) if keep})
        out["DB_조각(고유 글자)"][judge] = {"이름_전체": len(whole), "조각": len(pieces_)}
        for mode, texts in (("M2", whole), ("M5·M6", pieces_)):
            began = time.perf_counter()
            embedder.embed_many(texts)
            out["미리_계산_s"][f"{mode}·{judge}"] = round(time.perf_counter() - began, 2)
    space.prepare([text_of(item.tokens) for item in pool_named])
    whole_matrix = np.stack([space.cache[text_of(item.tokens)] for item in pool_named])
    sample = queries[:COST_QUERIES]

    def one(combo: str, query: Named) -> float:
        mode, judge = split_combo(combo)
        texts = query_texts("M6" if mode == "M6" else "M5", judge, query) or [
            text_of(query.tokens)]
        began = time.perf_counter()
        vectors = embedder.embed_many([text + " " for text in texts])
        if mode == "M2":
            recalibrated(whole_matrix @ vectors.T, space.baseline).max(axis=1)
        else:
            scores = recalibrated(table.matrix @ vectors.T, space.baseline).max(axis=1)
            scores[~table.masks[judge]] = -np.inf
            best = np.full(table.size, -np.inf)
            np.maximum.at(best, table.owner, scores)
        return (time.perf_counter() - began) * 1000.0

    from threadpoolctl import (
        threadpool_limits,  # 설치돼 있는 것(scikit-learn 의존) — 새 의존성 아님
    )

    timings: dict[str, list[float]] = {combo: [] for combo in COMBOS}
    # numpy 의 BLAS 스레드(10개)가 행렬 곱 뒤에 돌며 기다리는 동안 다음 임베딩(torch)이 느려진다
    # (같은 질의 임베딩 17ms → 47ms) — 점수 계산의 BLAS 를 한 스레드로 묶고 잰다
    with threadpool_limits(limits=1, user_api="blas"):
        embedder.embed_many(["준비"] * 8)  # 처음 몇 번은 준비에 든다
        for query in sample[:COST_WARMUP]:
            for combo in COMBOS:
                one(combo, query)
        for index, query in enumerate(sample):  # 조합 순서를 질의마다 돌려 한 조합이 덕을 보지 않게
            for combo in COMBOS[index % len(COMBOS):] + COMBOS[:index % len(COMBOS)]:
                timings[combo].append(one(combo, query))
    for combo, values in timings.items():
        out["질의_하나_ms"][combo] = {"중앙": round(float(np.median(values)), 2),
                                    "95%": round(float(np.percentile(values, 95)), 2)}
    return out


def command_cost(args) -> int:
    """(바) 비용만 따로 띄운 프로세스에서 다시 잰다(run 안의 값은 계산이 끝난 직후라 바쁘다)."""
    from src.axes import distinctiveness as dx

    paths = _paths(args.archive)
    if _frozen(paths) is None:
        return EXIT_REFUSED
    first = json.loads(paths["first"].read_text(encoding="utf-8"))
    records = xs.load_records()
    distinct = dx.load_distinctiveness()
    namer = xs.Namer(distinct)
    all_names = sorted({namer.name(str(record.get("상표한글명") or "")) for record in records
                        if str(record.get("상표한글명") or "").strip()} - {""})
    named_all = [Named(name, weak_of(distinct, name)) for name in all_names]
    pool = [item for item in named_all if item.meaningful("P2")]
    in_pool = {judge: np.asarray([item.meaningful(judge) for item in pool]) for judge in JUDGES}
    diagnosis = {name: base_only(items) for name, items in first["진단"].items()}
    queries = [item["질의"] for name in ("가_번역어", "나_동의어") for item in diagnosis[name]]
    named_query = [Named(namer.name(query), weak_of(distinct, namer.name(query)))
                   for query in queries[:COST_QUERIES]]
    embedder = x3.SentenceTransformerEmbedder(LABSE)
    space = xs.Space(embedder, BASELINE)
    table = PieceTable(pool, space)
    out = cost(space, embedder, table, in_pool, named_query, pool)
    out["잰_곳"] = ("따로 띄운 프로세스(command cost), run 이 끝난 뒤 — 점수 계산의 BLAS 는 한 "
                  "스레드(threadpoolctl), 조합 순서는 질의마다 돌림, 질의 5개로 데운 뒤")
    out["시각"] = _now()
    _write(paths["cost"], out)
    print(json.dumps(out["질의_하나_ms"], ensure_ascii=False))
    return 0


def review_unrelated(raw: dict) -> list[dict]:
    """4절 — 조합마다 무관한 질의 위쪽 REVIEW_TOP 개를 모아 합친 목록(질의마다 조합별 최고 이름)."""
    picked: dict[str, dict] = {}
    for block in raw["조합"].values():
        top = sorted(block["무관한"], key=lambda row: (-row["최고"], row["질의"]))[:REVIEW_TOP]
        for row in top:
            picked.setdefault(row["질의"], {"질의": row["질의"], "조합별": {}})
    for combo, block in raw["조합"].items():  # 고른 질의는 모든 조합의 최고 이름을 함께 적는다
        for row in block["무관한"]:
            if row["질의"] in picked:
                picked[row["질의"]]["조합별"][combo] = [row["이름"], _round(row["최고"])]
    for entry in picked.values():
        entry["이름들"] = sorted({name for name, _ in entry["조합별"].values()})
        entry["가장_높은_점수"] = max(score for _, score in entry["조합별"].values())
    return sorted(picked.values(), key=lambda entry: -entry["가장_높은_점수"])


def removed_queries(review: list[dict], labels: dict) -> tuple[list[str], list[str]]:
    """(닿음으로 빼는 질의, 표시가 없는 질의)."""
    missing = [entry["질의"] for entry in review if entry["질의"] not in labels]
    bad = [query for query, label in labels.items() if label.get("표시") not in REVIEW_LABELS]
    if bad:
        raise ValueError(f"표시가 셋 가운데 하나가 아니다: {bad}")
    return sorted(query for query, label in labels.items() if label["표시"] == "닿음"), missing


def command_summarize(args) -> int:  # noqa: C901 — 표가 많을 뿐
    paths = _paths(args.archive)
    config = _frozen(paths)
    if config is None:
        return EXIT_REFUSED
    raw = json.loads((args.raw or paths["raw"]).read_text(encoding="utf-8"))
    review = review_unrelated(raw)
    labels = json.loads(paths["labels"].read_text(encoding="utf-8")) if paths["labels"].exists() \
        else {}
    removed, missing = removed_queries(review, labels)
    if missing and not raw["스모크"]:
        print(f"거절: 표시가 없는 질의 {len(missing)}개 — {paths['labels']}", file=sys.stderr)
        return EXIT_REFUSED
    db_labels = json.loads(paths["labels_db"].read_text(encoding="utf-8")) \
        if paths["labels_db"].exists() else {}
    removed_set = set(removed)
    cost_path = paths["cost"]
    if cost_path.exists() and not raw["스모크"]:
        raw["비용_run_안"] = raw["비용"]
        raw["비용"] = json.loads(cost_path.read_text(encoding="utf-8"))
    results: dict = {"설정_sha256": raw["설정_sha256"], "스모크": raw["스모크"], "시각": _now(),
                     "DB_풀": raw["DB_풀"], "질의_수(기준용)": raw["질의_수(기준용)"],
                     "검산": raw["검산"],
                     "4절_정리": {"읽은_질의": len(review), "닿음으로_뺌": removed,
                               "표시_수": {label: sum(1 for item in labels.values()
                                                   if item["표시"] == label)
                                         for label in REVIEW_LABELS}},
                     "조합": {}}
    positives, negatives = {}, {}
    marks = raw["분쟁_쌍_표지"]
    for combo, block in raw["조합"].items():
        positive = np.asarray([row["점수"] or 0.0 for row in block["찾기"]])
        negative_all = np.asarray([row["최고"] for row in block["무관한"]])
        negative = np.asarray([row["최고"] for row in block["무관한"]
                               if row["질의"] not in removed_set])
        positives[combo], negatives[combo] = positive, negative
        cut = threshold(negative, MAIN_RATE)
        points = {}
        for rate in FALSE_RATES:
            label = f"{int(rate * 100)}%"
            points[label] = {"정리": xs.operating_point(positive, negative, rate),
                             "정리_전": xs.operating_point(positive, negative_all, rate)}
        controls = {}
        for group in ("흔한_낱말만", "지어낸_이름"):
            values = [row["최고"] for row in block[group]]
            controls[group] = {"수": len(values), "넘음": int(sum(v > cut for v in values)),
                               "비율": pass_rate(values, cut)}
        found = {name: found_summary([row for row in block["찾기"] if test(row)])
                 for name, test in FOUND_GROUPS.items()}
        disputes = dispute_block(np.asarray(block["분쟁_쌍"]), marks, cut, args.bootstrap)
        newly = block["새로_양쪽에_뜻"]
        newly_over = [row for row in newly if row["점수"] > cut]
        results["조합"][combo] = {
            "가_찾기": found, "나_운영점": points,
            "주_지표": points["5%"]["정리"]["맞는_짝이_넘는_비율"],
            "다_대조": controls, "라_분쟁_쌍": disputes,
            "라_새로_양쪽에_뜻": {"쌍": len(newly), "유사": int(sum(row["유사"] for row in newly)),
                             "문턱을_넘는_쌍": len(newly_over),
                             "그_가운데_유사": int(sum(row["유사"] for row in newly_over))},
            "마_맞는_짝이_뜻_없음": raw["판정"]["맞는_짝이_뜻_없음"][split_combo(combo)[1]]["수"],
            "바_질의_하나_ms": raw["비용"]["질의_하나_ms"][combo]}
    intervals = bootstrap_main(positives, negatives, rounds=args.bootstrap)
    for combo, item in results["조합"].items():
        item["주_지표_구간"] = intervals[combo]
    table = {combo: {"주": item["주_지표"], "흔한": item["다_대조"]["흔한_낱말만"]["비율"],
                     "지어낸": item["다_대조"]["지어낸_이름"]["비율"],
                     "분쟁_넘는": item["라_분쟁_쌍"]["문턱을_넘는_쌍"],
                     "분쟁_유사": item["라_분쟁_쌍"]["넘는_쌍의_유사_비율"],
                     "ms": item["바_질의_하나_ms"]["중앙"]}
             for combo, item in results["조합"].items()}
    results["고르기"] = choose(table)
    results["판정"] = {"질의가_뜻_없음": raw["판정"]["질의가_뜻_없음"],
                     "맞는_짝이_뜻_없음": raw["판정"]["맞는_짝이_뜻_없음"],
                     "DB_바뀐_수": raw["판정"]["DB_바뀐_수"],
                     "DB_읽은_표시": db_label_counts(raw["판정"]["DB_바뀐_이름_목록"], db_labels)}
    results["비용"] = raw["비용"]
    if "비용_run_안" in raw:
        results["비용_run_안(쓰지 않음)"] = raw["비용_run_안"]["질의_하나_ms"]
    chosen = results["고르기"]["고른_조합"]
    lists = chosen_lists(raw["조합"][chosen], removed_set, labels,
                         threshold(negatives[chosen], MAIN_RATE))
    results["고른_조합의_문턱"] = {f"{int(rate * 100)}%": _round(threshold(negatives[chosen], rate))
                             for rate in FALSE_RATES}
    _write(args.out or paths["results"], results)
    if not raw["스모크"]:
        _write(paths["lists"], lists)
    print(json.dumps(results["고르기"], ensure_ascii=False))
    return 0


def db_label_counts(listed: dict, labels: dict) -> dict:
    out = {}
    for group, rows in listed.items():
        counts = {label: 0 for label in (*DB_LABELS, "표시_없음")}
        for row in rows:
            label = labels.get(group, {}).get(row["이름"], {}).get("표시", "표시_없음")
            counts[label if label in counts else "표시_없음"] += 1
        out[group] = counts
    return out


def chosen_lists(block: dict, removed: set[str], labels: dict, cut: float) -> dict:
    missed = sorted((row for row in block["찾기"] if (row["점수"] or 0.0) <= cut),
                    key=lambda row: (row["점수"] or 0.0, row["질의"]))
    high = sorted((row for row in block["무관한"] if row["질의"] not in removed),
                  key=lambda row: (-row["최고"], row["질의"]))
    return {"문턱_5%": _round(cut), "못_찾는_수": len(missed),
            "못_찾는_맞는_짝": [{key: row.get(key) for key in (
                "질의", "원래", "묶음", "범위", "점수", "순위", "가장_높은_이름", "가장_높은_점수")}
                for row in missed[:LIST_SIZE]],
            "무관한데_높은_쌍": [{**row, "표시": labels.get(row["질의"], {}).get("표시")}
                          for row in high[:LIST_SIZE]]}


def _cell(value, digits: int = 1) -> str:
    return "—" if value is None else f"{value * 100:.{digits}f}%"


def report_text(results: dict) -> str:
    lines = ["# 관념 점수 방식 2차 비교 — 결과 표", "",
             f"설정 sha256 `{results['설정_sha256']}` · DB 풀 {results['DB_풀']}", "",
             "| 조합 | 1위 | 앞 5 | 중앙 순위 | 전체 옮김 "
             "앞 5 | 일부 옮김 앞 5 | **5% 통과(정리)** "
             "| 5% 통과(정리 전) | 1% 통과(정리) | 흔한 낱말만 | 지어낸 이름 | 분쟁 쌍 넘음(유사) "
             "| 분쟁 쌍 AUC | 뜻 없음 | 질의 하나 |",
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|"]
    for combo, item in results["조합"].items():
        found = item["가_찾기"]
        point = item["나_운영점"]
        dispute = item["라_분쟁_쌍"]
        auc = (f"{dispute['AUC']:.3f} ({dispute['ci95'][0]:.3f}–{dispute['ci95'][1]:.3f})"
               if dispute.get("AUC") is not None else "—")
        lines.append(
            f"| {combo} | {_cell(found['전체']['1위'])} | {_cell(found['전체']['앞_5'])} "
            f"| {found['전체']['중앙_순위']} | {_cell(found['번역어·이름_전체']['앞_5'])} "
            f"| {_cell(found['번역어·일부']['앞_5'])} "
            f"| **{_cell(point['5%']['정리']['맞는_짝이_넘는_비율'])}** "
            f"| {_cell(point['5%']['정리_전']['맞는_짝이_넘는_비율'])} "
            f"| {_cell(point['1%']['정리']['맞는_짝이_넘는_비율'])} "
            f"| {_cell(item['다_대조']['흔한_낱말만']['비율'])} "
            f"| {_cell(item['다_대조']['지어낸_이름']['비율'])} "
            f"| {dispute['문턱을_넘는_쌍']}({_cell(dispute['넘는_쌍의_유사_비율'], 0)}) | {auc} "
            f"| {item['마_맞는_짝이_뜻_없음']} | {item['바_질의_하나_ms']['중앙']}ms |")
    lines += ["", "```json", json.dumps({key: results[key] for key in (
        "고르기", "고른_조합의_문턱", "4절_정리", "판정", "비용", "검산")}, ensure_ascii=False,
        indent=1), "```", ""]
    return "\n".join(lines) + "\n"


def command_report(args) -> int:
    paths = _paths(args.archive)
    results = json.loads(paths["results"].read_text(encoding="utf-8"))
    paths["report"].write_text(report_text(results), encoding="utf-8")
    print(paths["report"])
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--archive", type=Path, default=ARCHIVE,
                        help="저장소 밖 폴더(묶음 목록·원자료·읽은 표시·목록)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check0")
    sub.add_parser("bundles")
    freeze = sub.add_parser("freeze")
    freeze.add_argument("--force", action="store_true")
    run = sub.add_parser("run")
    run.add_argument("--limit", type=int, default=None, help="스모크 — 묶음마다 앞 몇 개")
    run.add_argument("--out", type=Path, default=None)
    run.add_argument("--force", action="store_true")
    summarize = sub.add_parser("summarize")
    summarize.add_argument("--raw", type=Path, default=None)
    summarize.add_argument("--out", type=Path, default=None)
    summarize.add_argument("--bootstrap", type=int, default=BOOTSTRAP)
    sub.add_parser("cost")
    sub.add_parser("report")
    args = parser.parse_args(argv)
    return {"check0": command_check0, "bundles": command_bundles, "freeze": command_freeze,
            "run": command_run, "cost": command_cost, "summarize": command_summarize,
            "report": command_report}[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
