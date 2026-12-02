"""식별력·요부 v0.4 — 상표명 토큰마다 식별력 점수(0 약함 ~ 1 강함)를 매기고 요부(식별력 있는
부분)를 고른다. X1·X2 문자 외관·X3 가 `extra_generic` 으로 넘겨받을 "식별력 없는 토큰"을 공급하는
필터다(작업가이드 다빈-3). 축 함수가 아니므로 공통-2 규약(파일 없음)은 적용하지 않고, goods_map
처럼 집계 파일(`shared/distinctiveness/token_stats.json`)을 적재한다. 학습 없음, KIPRIS 호출 없음.

판례 근거 → v0 반영
    - 요부 판단 요소(대법원 2015후1690): 표장의 일부가 수요자에게 강한 인상을 주거나 전체에서 높은
      비중을 차지하는지, 그 부분이 주지·저명하거나 식별력이 없는지 등을 종합한다.
      → v0 는 "식별력이 없는 부분"만 점수로 걸러낸다. 강한 인상·전체 비중은 미반영(한계).
    - 다수 등록·출원공고(대법원 2017후2697): 같은 부분이 다수의 등록·출원공고 상표에 쓰였으면 그
      부분은 식별력이 약하다. 판단 요소는 등록 수, 출원인 수, 그 부분의 본질적 식별력, 지정상품과의
      관계. → 토큰별 서로 다른 출원인 수 A·등장 수 N(심판 목록 42,474건 + DB 1,100건 제목 집계),
      wordfreq 빈도(본질적 식별력), 지정상품 유사군(1호 판정의 상품 상대성)을 점수에 넣는다.
    - 전부 식별력이 없으면 전체로 대비(대법원 2000후2453) → `has_distinctive_part` False 인 이름은
      토큰을 제거하지 않고 전체 문자열로 대비한다(`pair_generic` 이 그 이름의 토큰을 넘기지 않는다).
    - 결합상태(대법원 2015후1690): 식별력 없는 부분들도 결합된 상태로 수요자에게 인식되면 그 결합이
      요부가 될 수 있다 → v0.2 결합 규칙: 약한 토큰 2개 이상이 같은 순서로 양쪽 이름에 있으면 그
      결합을 요부 후보로 보고 `pair_generic` 이 그 토큰들을 넘기지 않는다(`combined_weak_run`;
      Cool Touch / 쿨터치 COOL TOUCH 는 전체로 대비, 단일 토큰·순서가 다르면 미적용). 심결례
      distinct_drop 14건 중 13건이 떼어낸 공통 토큰을 요부·유사 근거로 명시한 데서 왔다.
      v0.3: 한쪽의 붙여쓴 토큰(SLIMLINE·혹달린신발·QUICKPATH)이 다른 쪽의 연속 토큰열(Slim Line·
      혹 달린 신발·QUICK PASS)을 이어 붙인 것과 철자·읽기(토큰별 X1 읽기 연결)로 같거나 유사도
      ≥ 0.9 이면 그 결합도 요부로 본다(`combined_single_match`).
      v0.4(2026-11-23, 견고성 점검 R-P0-2): `combined_weak_run` 은 두 이름 모두에서 연속으로 붙어
      있는 공통 약한 토큰 구간만 묶는다 — 어느 한쪽에서라도 다른 낱말이 끼면 묶지 않는다("맛있는
      커피 전문점" / "맛있는 만두 전문점 장수손만두" 의 맛있는·전문점은 결합이 아님). v0.2–v0.3 의
      부분열 정의는 version 1 로 남긴다(엔진은 계수 JSON 의 weak_run.version 을 쓴다).
    - 상표법 33조 1항: 1호 보통명칭(goods_codes 가 있으면 그 류·유사군의 고시 명칭과 일치할 때만,
      없으면 전역 고시 단일 명칭 일치), 4호 현저한 지리적 명칭(X1 지명표 34 + 시·군·구 목록),
      5호 흔한 성(상위 30 + "~네/~가네/~씨네"), 6호 간단하고 흔한 표장(영문 2자 이하·숫자 2자 이하·
      한글 1음절) → 0점. 3호 기술적 표장(산지·품질·원재료·효능·용도·수량·형상·가격·생산방법·
      가공방법·사용방법·시기를 보통으로 사용하는 방법으로 표시)은 `shared/distinctiveness/
      descriptive_terms.json`(사람이 편집·승인)을 `DESCRIPTIVE_TERMS` 로 적재한다 — 절대적 기술
      표장(Best·No1·Super·최고 … 지정상품 불문)은 0점, 상대적 표장은 지정상품의 류가 항목의
      `classes` 안이면 0점·류가 다르면 영향 없음·상품 미상이면 0.5 상한. 판단 기준·후보 생성·승인
      절차는 docs/MarkLens_식별력_설계.md §3-3.

점수 구성(토큰 하나)
    유명 브랜드 → 1.0 고정. 낱말 목록은 v1.4.9(2026-11-29)부터 유명 상표 등록부의 표기로 만든
    shared/distinctiveness/famous_tokens.json(ml/scripts/famous_tokens_build.py)이고, 판정하는
    업종에서 유명 예외 없이 보통명칭(1호)·기술적 표장(3호)이라 식별력이 없는 낱말은 그 브랜드의
    업종과 판정 업종이 겹치지 않으면 유명 예외를 쓰지 않는다(평소 판정 — 식별력 설계 §10). 되돌리기
    MARKLENS_FAMOUS_TOKENS=legacy 는 그 전의 목록(브랜드표 + famous_brands.txt 의 출원인 핵심 토큰 —
    famous_tokens)과 겹침 규칙 없음.
    33조 1항 유형(1·3·4·5·6호)에 해당 → 0.0.
    사람 검토 제외(weak_token_overrides.json 의 excluded) → 통계 약화 없이 1.0(3호 상품 미상 상한은
    적용 — v0.2 부터 법정 사유가 overrides 보다 앞선다).
    그 외 → 본질적 식별력 × 다수 등록 계수.
        본질적 식별력 = 1 − 0.5 × clamp((zipf − 3.0) / (5.5 − 3.0), 0, 1)  (일반어 0.5 하한, 조어 1)
        다수 등록 계수 = 1 − min(1, A/θ_A) × min(1, N/θ_N)                  (A·N 둘 다 커야 0)
    요부 후보 = 점수 ≥ θ(0.5) 인 토큰. 하나도 없으면 요부 없음(전체 대비).

알려진 한계(v0.4): 3호는 사람이 승인한 목록(상대어 378·절대어 57)만, 강한 인상·전체 비중·결합으로
인한 새 관념 미반영(결합 규칙은 양쪽 토큰열의 공통 부분열과 붙여쓴 결합어 대응만 — 어순이 바뀐
결합(에어부산 / BUSAN AIR)과 X1 읽기가 다른 영문(touch → 타우치)은 미적용), A·N 은 등록원부가
아니라 심판 목록 표본이라 실제보다 작다, 영문 고시 명칭 미대조, 한자 토큰은 버린다.

    token_score("커피", {"G0301"})     # 0.0 — 커피 유사군이면 1호 보통명칭(화장품 유사군이면 아님)
    salient_tokens("스타벅스 커피")      # [("스타벅스", 1.0)] — 유명 브랜드 예외
    has_distinctive_part("GATE")        # 토큰 점수에 따라 False 면 전체 대비
"""

from __future__ import annotations

import contextlib
import contextvars
import copy
import functools
import itertools
import json
import os
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from .korean_brands import KOREAN_BRAND_ROMANIZATION, KOREAN_PLACE_ROMANIZATION
from .x1_phonetic import normalize_name, pronunciation_candidates
from .x2_ortho import decompose_jamo
from .x3_semantic import token_zipf

__all__ = [
    "Distinctiveness", "TokenJudgement", "DescriptiveTerm", "load_distinctiveness", "token_score",
    "salient_tokens", "weak_tokens", "has_distinctive_part", "pair_generic", "combined_weak_run",
    "combined_single_match", "split_goods_suffix", "famous_tokens", "read_famous_tokens",
    "FamousIndustry", "famous_overlap", "famous_tokens_mode", "FAMOUS_TOKENS_MODES",
    "QueryClassTables", "query_class_tables", "query_classes", "representative_classes",
    "FAMOUS_TOKENS_REGISTRY", "FAMOUS_TOKENS_LEGACY", "ENV_FAMOUS_TOKENS",
    "DEFAULT_FAMOUS_TOKENS_PATH", "FAMOUS_TOKENS_VERSION", "FAMOUS_DESCRIPTIVE_REASONS",
    "goods_index", "read_descriptive_terms", "validate_descriptive_terms", "unapproved_terms",
    "update_descriptive_approvals", "read_weak_overrides", "update_weak_overrides",
    "DESCRIPTIVE_TERMS", "DESCRIPTIVE_KINDS", "THETA", "THETA_A", "THETA_N",
    "WEAK_RUN_VERSIONS", "DEFAULT_WEAK_RUN_VERSION", "query_goods", "split_company_forms",
]

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_DIR = REPO_ROOT / "shared" / "distinctiveness"
DEFAULT_STATS_PATH = DEFAULT_DIR / "token_stats.json"
DEFAULT_FAMOUS_PATH = REPO_ROOT / "shared" / "famous_brands.txt"  # 옛 목록(되돌리기 legacy)
ENV_STATS_PATH = "MARKLENS_DISTINCTIVENESS_STATS"
# 유명 예외 낱말(v1.4.9 — 유명 상표 등록부의 표기에서 만든 목록)과 되돌리기 설정
DEFAULT_FAMOUS_TOKENS_PATH = DEFAULT_DIR / "famous_tokens.json"
FAMOUS_TOKENS_VERSION = "famous_tokens_v1"
ENV_FAMOUS_TOKENS = "MARKLENS_FAMOUS_TOKENS"
FAMOUS_TOKENS_REGISTRY = "registry"  # 기본 — 등록부 기준 목록 + 겹침 규칙
FAMOUS_TOKENS_LEGACY = "legacy"  # 되돌리기 — 2026-10-12 의 옛 목록, 겹침 규칙 없음
FAMOUS_TOKENS_MODES = (FAMOUS_TOKENS_REGISTRY, FAMOUS_TOKENS_LEGACY)
# 겹침 규칙(§10): 유명 예외 없이 이 사유로 식별력이 없다고 나오는 낱말만 업종을 본다 — 유명 상표
# 확인이 설명적 사용을 가르는 사유(src.famous_check.DESCRIPTIVE_REASONS)와 같다
FAMOUS_DESCRIPTIVE_REASONS = ("1호 보통명칭", "3호 기술적 표장")
RETAIL_CLASS = 35  # 판매업 — 업종 겹침에서 35류뿐인 유사군은 뺀다(유명 상표 확인과 같음)

# ---- 설계 상수 (검토·조정 대상) ----------------------------------------------------------------
THETA = 0.5  # 요부 후보 임계: 점수 ≥ θ 면 요부 후보, < θ 면 식별력 없는 토큰(extra_generic 으로)
THETA_A = 10  # 다수 등록: 서로 다른 출원인 수 포화점(5/10/20 비교는 build 보고서)
THETA_N = 20  # 다수 등록: 등장 수 포화점(θ_A 의 2배)
ZIPF_LOW = 3.0  # 이 이하 빈도(희귀어·조어)는 본질적 식별력 1
ZIPF_HIGH = 5.5  # 이 이상(아주 흔한 일반어)은 0.5 하한
INTRINSIC_FLOOR = 0.5
MIN_TOKEN_CHARS = 2  # 1글자 토큰은 6호(간단 표장)로 0점이라 집계 대상에서도 뺀다

# ---- 3호 기술적 표장: shared/distinctiveness/descriptive_terms.json 적재(코드엔 로더·검증만) --
DESCRIPTIVE_KINDS: tuple[str, ...] = (
    "산지", "품질", "원재료", "효능", "용도", "수량", "형상", "가격", "생산방법", "가공방법",
    "사용방법", "시기",
)
DEFAULT_DESCRIPTIVE_PATH = DEFAULT_DIR / "descriptive_terms.json"
# 엔진 규칙 v1.4.11 의 식별력 항목(ml/src/rules.py) — 엔진의 채점·관념 캐시·학습 특징이 켠 모델에만
# (load_distinctiveness(engine=True)). 기본 적재와 유명 상표 확인에 넘기는 모델에는 쓰지 않는다.
ENGINE_ITEMS: tuple[str, ...] = ("famous_no_split", "famous_common_terms", "company_forms",
                                 "generic_name_codes", "retail_descriptive_codes",
                                 "famous_piece_generic", "food_service_generic",
                                 "general_retail_descriptive", "company_form_split",
                                 "general_retail_specific", "famous_function_word")
# (A1, v1.4.12) 음식 제공 서비스 유사군 — 변환표 43류의 음식점업 계열(S120602 — 간이음식점업·
# 식당업 … 151건)과 주점업 계열(S120603 — 바서비스업·주점업 … 21건). 질의 유사군에 이것이 있으면
# 먹고 마시는 상품(아래 류)의 1호 명칭을 그 질의의 1호로 본다(피자집 + 오징어튀김·카페 + 파스타).
FOOD_SERVICE_CODES: frozenset[str] = frozenset({"S120602", "S120603"})
# 먹고 마시는 상품의 류 — 29(육·어·가공식품)·30(곡물 가공·과자·커피)·32(음료·맥주)·33(주류).
# 31류(신선 농산물과 함께 살아 있는 식물·동물·사료 — 카페 + 나무가 다시 1호가 됨)는 넣지 않는다.
FOOD_CLASSES: frozenset[int] = frozenset({29, 30, 32, 33})
# (1) 보통 낱말인 유명 낱말을 그 업종의 3호에 — 사람 승인 전(approved false) 추가 목록
DEFAULT_ADDED_TERMS_PATH = DEFAULT_DIR / "descriptive_terms_added.json"
ADDED_TERMS_VERSION = "descriptive_terms_added_v1"
# (2) 회사 형태 낱말 — 모든 업종에서 식별력 없는 말. X1 normalize_name 이 이미 버리는 것(주식회사·
# co·ltd …)은 다른 낱말과 함께면 낱말 목록에 오지 않고, 낱말이 이것뿐일 때만 판정된다. "(주)·㈜" 는
# 기호로 지워져(X1 _COMPANY_MARK_RE) 낱말이 되지 않는다. 붙여 쓴 꼴(마크렌즈주식회사)은 낱말로
# 나뉘지 않아 잡지 못한다(식별력 설계 §12).
COMPANY_FORMS: frozenset[str] = frozenset({
    "주식회사", "유한회사", "합자회사", "합명회사", "사단법인", "재단법인", "협동조합",
    "co", "corp", "inc", "ltd", "llc", "company", "corporation", "limited",
})
COMPANY_FORM_REASON = "회사 형태"
# (v1.4.13 company_form_split — 한계 정리 M-3) 붙여 쓴 한글 회사 형태(마크렌즈주식회사·
# 블루협동조합·주식회사마크렌즈)를 낱말로 뗀다. "(주)·㈜" 는 X1 이 이미 지우고 화면의 뺀 낱말
# (name_words.dropped_words)이 "(주)" 로 보인다. 영문을 붙여 쓴 꼴(MarklensInc)은 낱말 경계를 알 수
# 없어 다루지 않는다(Disco 의 co).
COMPANY_FORMS_HANGUL: tuple[str, ...] = tuple(sorted(
    (word for word in COMPANY_FORMS if not word.isascii()), key=lambda word: (-len(word), word)))
_COMPANY_RUN = re.compile(r"[가-힣]{5,}")  # 회사 형태(4음절) + 1음절 이상
# (v1.4.13 famous_function_word — 한계 정리 F-9) 유명 예외 낱말 가운데 기능어 — 영문 기능어로
FAMOUS_FUNCTION_WORDS: frozenset[str] = frozenset({"les"})  # TOUS LES JOURS(뚜레쥬르)의 관사
FUNCTION_WORD_REASON = "영문 기능어"
# (v1.4.13 general_retail_specific) 쌍 판정 중인 질의의 유사군 — compute_pair_axes·관념 후보 풀·
# 낱말별 식별력(엔진)이 질의 ∪ 후보 업종으로 판정하는 동안 query_goods 로 정한다. 정하지 않으면
# None(넘겨받은 유사군이 곧 질의의 것).
_QUERY_GOODS: contextvars.ContextVar[frozenset[str] | None] = contextvars.ContextVar(
    "marklens_distinct_query_goods", default=None)
ENV_DESCRIPTIVE_PATH = "MARKLENS_DESCRIPTIVE_TERMS"
# 사람 검토(review_ui 약한 토큰 탭)가 "약하지 않다"고 뺀 토큰 — 적재 때 읽어 점수 1.0 으로 둔다
DEFAULT_OVERRIDES_PATH = DEFAULT_DIR / "weak_token_overrides.json"
ENV_OVERRIDES_PATH = "MARKLENS_WEAK_TOKEN_OVERRIDES"
DESCRIPTIVE_UNKNOWN_SCORE = 0.5  # 상대적 기술 표장인데 지정상품을 모르면(또는 류 미지정) 점수 상한
COMBINED_SIMILARITY = 0.9  # v0.3 결합어 판정: 붙여쓴 토큰 vs 이어 붙인 토큰열 철자·읽기 유사도 하한
COMBINED_READINGS_CAP = 64  # 토큰별 읽기 조합 상한(조합 폭발 방지)
# (붙여쓴 토큰, 토큰열) 판정 LRU 상한 — 요청을 넘나들며 같은 쌍을 다시 재지 않는다
COMBINED_CACHE_SIZE = 200_000
# 결합 규칙의 약한 토큰열(combined_weak_run) 정의 — 1: v0.2–v0.3(양쪽 약한 토큰열의 가장 긴 공통
# 부분열, 사이에 다른 낱말이 있어도 묶음), 2: v0.4(2026-11-23 — 두 이름 모두에서 연속으로 붙어 있는
# 공통 약한 토큰 구간만). 엔진은 계수 JSON 의 weak_run.version 을 쓰고(없으면 1), 기본값은 2.
WEAK_RUN_VERSIONS = (1, 2)
DEFAULT_WEAK_RUN_VERSION = 2
SUFFIX_MIN_SYLLABLES = 2  # 접미 분리(E-3): 고시 단일 명칭 접미는 2음절 이상
SUFFIX_MIN_PREFIX = 2  # 접미 분리: 앞부분도 2음절 이상(1음절 앞부분은 오분리가 많아 나누지 않는다)
JUDGE_CACHE_SIZE = 200_000  # 토큰 판정 캐시 상한(넘으면 비운다)
# 유사군 집합 → 판정 캐시 열쇠(대문자·공백 정리) 상한(넘으면 비운다). 같은 집합 객체로 토큰을 여럿
# 판정할 때(쌍의 약한 낱말 — 관념 풀이 요청마다 DB 이름 수백 개와) 열쇠를 다시 만들지 않으려고
# (2026-11-30 B5, 값은 그대로)
GOODS_KEY_CACHE_SIZE = 50_000
_HANGUL_RUN = re.compile(r"[가-힣]{4,}")  # 접미 분리 대상: 붙여쓴 한글 4음절 이상(앞 2 + 접미 2)
NICE_CLASS_RANGE = range(1, 46)


@dataclass(frozen=True, slots=True)
class DescriptiveTerm:
    """3호 항목. kind 는 DESCRIPTIVE_KINDS 중 하나, absolute 면 지정상품 불문 0점(Best·No1·최고 …),
    아니면 classes(류)의 상품에서만 0점. approved 는 사람 승인 여부(미승인도 적용, 보고서에
    표시)."""

    kind: str
    absolute: bool = False
    classes: frozenset[int] | None = None
    note: str = ""
    approved: bool = False


def validate_descriptive_terms(data: dict) -> dict[str, DescriptiveTerm]:
    """JSON({"terms": {토큰: {kind, absolute, classes, note, approved}}}) → 항목 사전. 어긋나면
    ValueError.

    토큰은 X1 정규화 형태(소문자·공백 없는 단일 토큰)여야 한다.
    """
    terms = data.get("terms", data) if isinstance(data, dict) else None
    if not isinstance(terms, dict):
        raise ValueError("descriptive_terms: 'terms' 객체가 필요합니다")
    out: dict[str, DescriptiveTerm] = {}
    for token, item in terms.items():
        if not isinstance(item, dict):
            raise ValueError(f"descriptive_terms[{token!r}]: 객체가 아닙니다")
        if item.get("rejected") is True:  # 사람이 승인 해제한 항목은 적용하지 않는다
            continue
        if normalize_name(token) != [token]:
            raise ValueError(f"descriptive_terms[{token!r}]: 정규화 형태(소문자·공백 없는 단일 "
                             "토큰)가 아닙니다")
        missing = [key for key in ("kind", "absolute") if key not in item]
        if missing:
            raise ValueError(f"descriptive_terms[{token!r}]: 필수 필드 없음 {missing}")
        kind = item["kind"]
        if kind not in DESCRIPTIVE_KINDS:
            raise ValueError(f"descriptive_terms[{token!r}]: kind {kind!r} 는 "
                             f"{'|'.join(DESCRIPTIVE_KINDS)} 중 하나여야 합니다")
        absolute = item["absolute"]
        if not isinstance(absolute, bool):
            raise ValueError(f"descriptive_terms[{token!r}]: absolute 는 true/false")
        classes_raw = item.get("classes")
        classes: frozenset[int] | None = None
        if classes_raw is not None:
            if not isinstance(classes_raw, list) or not all(
                isinstance(c, int) and c in NICE_CLASS_RANGE for c in classes_raw
            ):
                raise ValueError(f"descriptive_terms[{token!r}]: classes 는 1~45 류 정수 "
                                 "목록이거나 null")
            classes = frozenset(classes_raw)
        note = item.get("note", "")
        approved = item.get("approved", False)
        if not isinstance(note, str) or not isinstance(approved, bool):
            raise ValueError(f"descriptive_terms[{token!r}]: note 는 문자열, approved 는 "
                             "true/false")
        out[token] = DescriptiveTerm(kind, absolute, classes, note, approved)
    return out


def resolve_descriptive_path(path: str | os.PathLike[str] | None = None) -> Path:
    if path:
        return Path(path)
    env = os.environ.get(ENV_DESCRIPTIVE_PATH, "").strip()
    return Path(env) if env else DEFAULT_DESCRIPTIVE_PATH


def read_descriptive_terms(
    path: str | os.PathLike[str] | None = None,
) -> dict[str, DescriptiveTerm]:
    """descriptive_terms.json → 항목 사전. 파일이 없으면 {}(3호 미적용)."""
    resolved = resolve_descriptive_path(path)
    if not resolved.exists():
        return {}
    return validate_descriptive_terms(json.loads(resolved.read_text(encoding="utf-8")))


def unapproved_terms(terms: dict[str, DescriptiveTerm]) -> list[str]:
    return sorted(token for token, term in terms.items() if not term.approved)


def update_descriptive_approvals(
    approvals: dict[str, bool], path: str | os.PathLike[str] | None = None, *, memo: str = ""
) -> dict:
    """descriptive_terms.json 의 approved 를 바꾼다(검토 도구용). 해제는 approved false +
    rejected true.

    돌려주는 값: {"승인": n, "해제": n, "없음": [토큰]}. 쓰기 전에 검증해 깨진 파일을 남기지 않는다.
    """
    resolved = resolve_descriptive_path(path)
    data = json.loads(resolved.read_text(encoding="utf-8")) if resolved.exists() else {"terms": {}}
    terms = data.setdefault("terms", {})
    result = {"승인": 0, "해제": 0, "없음": []}
    for token, approved in approvals.items():
        item = terms.get(token)
        if item is None:
            result["없음"].append(token)
            continue
        item["approved"] = bool(approved)
        if approved:
            item.pop("rejected", None)
            result["승인"] += 1
        else:
            item["rejected"] = True
            result["해제"] += 1
        if memo:
            item["review_memo"] = memo
    validate_descriptive_terms(data)
    meta = data.setdefault("meta", {})
    meta["승인"] = sum(1 for t in terms.values() if t.get("approved"))
    meta["해제"] = sum(1 for t in terms.values() if t.get("rejected"))
    resolved.parent.mkdir(parents=True, exist_ok=True)
    resolved.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return result


def resolve_overrides_path(path: str | os.PathLike[str] | None = None) -> Path:
    if path:
        return Path(path)
    env = os.environ.get(ENV_OVERRIDES_PATH, "").strip()
    return Path(env) if env else DEFAULT_OVERRIDES_PATH


def read_weak_overrides(path: str | os.PathLike[str] | None = None) -> frozenset[str]:
    """weak_token_overrides.json 의 excluded 토큰(약하지 않다고 사람이 뺀 것). 파일이 없으면 빈
    집합."""
    resolved = resolve_overrides_path(path)
    if not resolved.exists():
        return frozenset()
    data = json.loads(resolved.read_text(encoding="utf-8"))
    excluded = data.get("excluded", data) if isinstance(data, dict) else data
    if isinstance(excluded, dict):
        return frozenset(str(t) for t in excluded)
    return frozenset(str(t) for t in excluded)


def update_weak_overrides(
    excluded: Iterable[str], kept: Iterable[str] = (), path: str | os.PathLike[str] | None = None,
    *, memo: str = "",
) -> dict:
    """weak_token_overrides.json 갱신(검토 도구용): excluded = 약한 토큰에서 뺄 것, kept = 유지로
    확인한 것. kept 로 넘어온 토큰은 excluded 에서 지운다. 돌려주는 값: {"excluded": n,
    "kept": n}."""
    resolved = resolve_overrides_path(path)
    data = json.loads(resolved.read_text(encoding="utf-8")) if resolved.exists() else {}
    ex = data.setdefault("excluded", {}) if isinstance(data.get("excluded"), dict) else {}
    kp = data.setdefault("kept", {}) if isinstance(data.get("kept"), dict) else {}
    data["excluded"], data["kept"] = ex, kp
    for token in excluded:
        ex[str(token)] = {"memo": memo}
        kp.pop(str(token), None)
    for token in kept:
        kp[str(token)] = {"memo": memo}
        ex.pop(str(token), None)
    resolved.parent.mkdir(parents=True, exist_ok=True)
    resolved.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"excluded": len(ex), "kept": len(kp)}


DESCRIPTIVE_TERMS: dict[str, DescriptiveTerm] = read_descriptive_terms()

# ---- 5호 흔한 성(통계청 2015 기준 상위 30) + 로마자(단어와 겹치지 않는 표기만) ---------
COMMON_SURNAMES: frozenset[str] = frozenset(
    "김 이 박 최 정 강 조 윤 장 임 한 오 서 신 권 황 안 송 전 홍 유 고 문 양 손 배 백 허 남 심"
    .split()
)
COMMON_SURNAMES_ROMAN: frozenset[str] = frozenset(
    "kim lee park choi jung jeong kang cho yoon yun jang lim im oh seo shin kwon hwang ahn jeon "
    "hong yoo yu ko mun yang sohn bae baek heo huh nam shim sim".split()
)
SURNAME_SUFFIXES: tuple[str, ...] = ("가네", "씨네", "네")

# ---- 4호 현저한 지리적 명칭: X1 지명표 34 + 시·도·시·군·구 + 널리 알려진 동·산·강·외국 지명 --
_PLACES_KO = """
서울 부산 대구 인천 광주 대전 울산 세종 경기 강원 충북 충남 전북 전남 경북 경남 제주 충청 전라 경상
수원 성남 의정부 안양 부천 광명 평택 동두천 안산 고양 과천 구리 남양주 오산 시흥 군포 의왕 하남 용인
파주 이천 안성 김포 화성 양주 포천 여주 춘천 원주 강릉 동해 태백 속초 삼척 청주 충주 제천 천안 공주
보령 아산 서산 논산 계룡 당진 전주 군산 익산 정읍 남원 김제 목포 여수 순천 나주 광양 포항 경주 김천
안동 구미 영주 영천 상주 문경 경산 창원 진주 통영 사천 김해 밀양 거제 양산 서귀포
연천 가평 양평 홍천 횡성 영월 평창 정선 철원 화천 양구 인제 고성 양양 보은 옥천 영동 증평 진천 괴산
음성 단양 금산 부여 서천 청양 홍성 예산 태안 완주 진안 무주 장수 임실 순창 고창 부안 담양 곡성 구례
고흥 보성 화순 장흥 강진 해남 영암 무안 함평 영광 장성 완도 진도 신안 군위 의성 청송 영양 영덕 청도
고령 성주 칠곡 예천 봉화 울진 울릉 의령 함안 창녕 남해 하동 산청 함양 거창 합천
종로 중구 용산 성동 광진 동대문 중랑 성북 강북 도봉 노원 은평 서대문 마포 양천 강서 구로 금천 영등포
동작 관악 서초 강남 송파 강동 영도 부산진 동래 해운대 사하 금정 연제 수영 사상 기장 수성 달서 달성
미추홀 연수 남동 부평 계양 강화 옹진 광산 유성 대덕 울주
홍대 이태원 명동 여의도 신촌 압구정 청담 잠실 건대 성수 가로수길 북촌 인사동 남대문 광화문 을지로
한남 연남 망원 한강 한라 백두 설악 지리산 금강 낙동 영산 섬진 독도 한국 대한민국 조선 한반도
파리 뉴욕 런던 도쿄 홍콩 하와이 발리 베를린 로마 밀라노 캘리포니아 텍사스 이탈리아 프랑스 일본 중국
미국 유럽 아시아 아프리카 북경 베이징 상하이 방콕 싱가포르 시드니 토론토 모스크바 마드리드 스위스
""".split()
_PLACES_EN = """
paris newyork london tokyo hongkong hawaii bali berlin roma rome milano milan california texas
italia italy france japan china usa america europe asia africa beijing shanghai bangkok singapore
sydney
toronto moscow madrid swiss switzerland korea jeju dokdo
""".split()
PLACE_NAMES: frozenset[str] = frozenset(
    _PLACES_KO + _PLACES_EN + list(KOREAN_PLACE_ROMANIZATION)
    + list(KOREAN_PLACE_ROMANIZATION.values())
)
PLACE_SUFFIXES: tuple[str, ...] = (
    "특별시", "광역시", "시", "군", "구", "도", "동", "읍", "면", "리",
)

# ---- 유명 브랜드 예외: famous_brands.txt 출원인명에서 상호 핵심 토큰을 뽑을 때 건너뛰는 토큰 --
_FAMOUS_SKIP: frozenset[str] = frozenset({
    "더", "인터", "인두스트리아", "바이에리셰", "가부시키가이샤", "데", "에스", "에이", "비", "씨",
    "브이", "엘엘씨", "인크", "코포레이션", "컴파니", "엘티디", "악티엔게젤샤프트", "테크놀로지스",
    "이노베이트", "말레띠에", "프로퍼티", "시스템스", "리테이링구", "디세노", "텍스틸", "모토렌",
    "베르케", "지도샤", "에프", "앤",
})

_HANGUL = ((0xAC00, 0xD7A3), (0x3131, 0x318E), (0x1100, 0x11FF))


def _script(token: str) -> str:
    """H(한글) / L(영문) / D(숫자) / O."""
    if not token:
        return "O"
    code = ord(token[0])
    if any(low <= code <= high for low, high in _HANGUL):
        return "H"
    if "a" <= token[0] <= "z":
        return "L"
    if "0" <= token[0] <= "9":
        return "D"
    return "O"


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def intrinsic_score(token: str) -> tuple[float, float]:
    """(본질적 식별력, zipf). wordfreq 표제어 빈도가 높은 일반어일수록 낮다(0.5 하한), 조어·숫자는
    1."""
    zipf = token_zipf(token)
    if zipf <= 0.0:
        return 1.0, 0.0
    ratio = _clamp((zipf - ZIPF_LOW) / (ZIPF_HIGH - ZIPF_LOW))
    return 1.0 - INTRINSIC_FLOOR * ratio, zipf


def registration_factor(applicants: int, marks: int, *, theta_a: int = THETA_A,
                        theta_n: int = THETA_N) -> float:
    """다수 등록 계수(2017후2697): 서로 다른 출원인 수 A 와 등장 수 N 이 둘 다 클수록 0 에
    가깝다."""
    if applicants <= 0 or marks <= 0:
        return 1.0
    return 1.0 - min(1.0, applicants / theta_a) * min(1.0, marks / theta_n)


def is_place(token: str) -> bool:
    """4호: 지명 목록 일치, 또는 행정 접미사(시·군·구·도·동…)를 뗀 2글자 이상이 지명."""
    if token in PLACE_NAMES:
        return True
    if _script(token) == "H":
        for suffix in PLACE_SUFFIXES:
            base = token[: -len(suffix)] if token.endswith(suffix) else ""
            if len(base) >= 2 and base in PLACE_NAMES:
                return True
    return False


def is_common_surname(token: str) -> bool:
    """5호: 흔한 성 자체, 성 + 네/가네/씨네(김가네·박네), 로마자 성."""
    if token in COMMON_SURNAMES or token in COMMON_SURNAMES_ROMAN:
        return True
    for suffix in SURNAME_SUFFIXES:
        if token.endswith(suffix) and token[: -len(suffix)] in COMMON_SURNAMES:
            return True
    return False


def is_simple_mark(token: str) -> bool:
    """6호: 영문 2자 이하, 숫자 2자 이하, 한글 1음절(토큰은 문자 종류 경계로 이미 나뉘어
    있다)."""
    script = _script(token)
    if script == "L":
        return len(token) <= 2
    if script == "D":
        return len(token) <= 2
    if script == "H":
        return len(token) <= 1
    return False


@dataclass(frozen=True, slots=True)
class TokenJudgement:
    token: str
    score: float
    reasons: tuple[str, ...]

    @property
    def is_weak(self) -> bool:
        return self.score < THETA


GoodsNameIndex = dict[str, tuple[tuple[int, frozenset[str]], ...]]


def goods_index(goods_map) -> tuple[GoodsNameIndex, dict[str, frozenset[int]]]:
    """변환표 → (단일 토큰 고시 명칭 → ((류, 유사군 코드), …), 유사군 코드 → 류 집합).

    이름·별칭 중 공백 없는 2글자 이상만(토큰 하나와 비교하므로). X1 과 같은 정규화를 쓴다.
    """
    names: dict[str, list[tuple[int, frozenset[str]]]] = {}
    classes: dict[str, set[int]] = {}
    for entry in goods_map.entries:
        codes = frozenset(entry.similarity_codes)
        for code in codes:
            classes.setdefault(code, set()).add(entry.nice_class)
        for text in (entry.name, *entry.aliases):
            tokens = normalize_name(text)
            if len(tokens) != 1 or len(tokens[0]) < MIN_TOKEN_CHARS:
                continue
            names.setdefault(tokens[0], []).append((entry.nice_class, codes))
    return (
        {name: tuple(items) for name, items in names.items()},
        {code: frozenset(items) for code, items in classes.items()},
    )


_RETAIL_NAME = re.compile(
    r"^(.*?)\s*(?:판매대행업|판매알선업|판매업|도매업|소매업|중개업)(?:\(.*\))?$")


def retail_index(goods_map) -> dict[str, frozenset[int]]:
    """변환표 → 35류(판매업) 유사군 코드 → 그 코드의 판매업이 파는 상품의 류(35 말고) — (4) 35류의
    3호를 질의의 유사군으로 좁힐 때 쓴다. 판매업 명칭("가공된 커피 판매업(도소매·중개·대행)")에서
    판매업을 뗀 꼴이 고시 명칭이면 그 명칭의 류(가공된 커피 → 30류). 편의점업·백화점업처럼 상품이
    적히지 않은 판매업은 빈 집합."""
    classes_of: dict[str, set[int]] = {}
    for entry in goods_map.entries:
        classes_of.setdefault(entry.name, set()).add(entry.nice_class)
    out: dict[str, set[int]] = {}
    for entry in goods_map.entries:
        if entry.nice_class != RETAIL_CLASS:
            continue
        match = _RETAIL_NAME.match(entry.name)
        sold = classes_of.get(match.group(1).strip(), set()) if match else set()
        for code in entry.similarity_codes:
            out.setdefault(code, set()).update(sold - {RETAIL_CLASS})
    return {code: frozenset(classes) for code, classes in out.items()}


# (A2, v1.4.12) 종합 판매업 — 변환표 35류 명칭이 모두 이런 꼴이고 파는 상품이 적히지 않은 판매업
# 유사군(retail_index 가 빈 집합 — 지금 변환표에서는 S2090: 편의점업·슈퍼마켓업·백화점업·
# 대형할인마트업·인터넷 종합쇼핑몰업·통신판매중개업)
_GENERAL_RETAIL_NAME = re.compile(r"(?:마트|백화점|편의점|슈퍼마켓|쇼핑몰|통신판매)")


def general_retail_codes(goods_map, retail: dict[str, frozenset[int]] | None = None
                         ) -> frozenset[str]:
    """(A2) 명칭에 파는 상품이 적혀 있지 않은 판매업 유사군 — 35류 명칭이 모두 종합 판매업 꼴이고
    retail_index 의 파는 상품 류가 비는 코드. (4)로 좁히지 않고 v1.4.10 처럼 둔다."""
    retail = retail_index(goods_map) if retail is None else retail
    names: dict[str, list[str]] = {}
    for entry in goods_map.entries:
        if entry.nice_class == RETAIL_CLASS:
            for code in entry.similarity_codes:
                names.setdefault(code, []).append(entry.name)
    return frozenset(code for code, sold in retail.items()
                     if not sold and names.get(code)
                     and all(_GENERAL_RETAIL_NAME.search(name) for name in names[code]))


def read_added_terms(path: str | os.PathLike[str] | None = None,
                     base: dict[str, DescriptiveTerm] | None = None) -> dict[str, DescriptiveTerm]:
    """(1) 추가 3호 항목(descriptive_terms_added.json) — 그 낱말이 원래 3호 목록에도 있으면 류를
    합친다(종류·절대는 원래 항목)."""
    data = json.loads(Path(path or DEFAULT_ADDED_TERMS_PATH).read_text(encoding="utf-8"))
    if data.get("version") != ADDED_TERMS_VERSION:
        raise ValueError(f"descriptive_terms_added: version 은 {ADDED_TERMS_VERSION} 이어야 합니다")
    base = DESCRIPTIVE_TERMS if base is None else base
    out: dict[str, DescriptiveTerm] = {}
    for word, item in data["terms"].items():
        kind = str(item["kind"])
        if kind not in DESCRIPTIVE_KINDS:
            raise ValueError(f"descriptive_terms_added: {word} 의 kind {kind!r} 는 쓸 수 없습니다")
        absolute = bool(item.get("absolute", False))
        classes = None if absolute else frozenset(int(c) for c in item["classes"])
        old = base.get(word)
        if old is not None:
            kind, absolute = old.kind, old.absolute or absolute
            if old.classes is not None and classes is not None:
                classes = classes | old.classes
        out[word] = DescriptiveTerm(kind, absolute, None if absolute else classes,
                                    str(item.get("note", "")), bool(item.get("approved", False)))
    return out


def read_famous_pieces(path: str | os.PathLike[str] | None = None) -> dict[str, tuple[str, ...]]:
    """(5) 유명 예외 낱말 → v1.4.9 의 상품 접미어 분리 조각(famous_tokens.json 의 split_in_engine —
    목록을 만든 때 엔진이 나누던 꼴, 컴포즈커피 → 컴포즈·커피)."""
    data = json.loads(Path(path or DEFAULT_FAMOUS_TOKENS_PATH).read_text(encoding="utf-8"))
    return {str(row["넣은_낱말"]): tuple(str(piece) for piece in row["판정에서_낱말"])
            for row in data.get("split_in_engine", [])}


FAMOUS_TOKEN_SECTION = "[식별력 토큰]"


def famous_token_lines(text: str) -> list[str]:
    """famous_brands.txt 에서 유명 브랜드 토큰을 뽑을 줄.

    절 머리(`[…]` 한 줄)가 있는 파일(2026-11-19 확정본: [브랜드] 표 + [식별력 토큰])은
    [식별력 토큰] 절만 읽는다 — 수집용 브랜드 표를 바꿔도 식별력 출력이 바뀌지 않게.
    절 머리가 없는 옛 형식은 주석이 아닌 모든 줄. 줄 끝 ' # 주석'은 뗀다."""
    section: str | None = None
    sectioned = False
    lines: list[tuple[str | None, str]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        line = re.sub(r"\s+#.*$", "", line).strip()
        if line.startswith("[") and line.endswith("]"):
            section, sectioned = line, True
            continue
        lines.append((section, line))
    if sectioned:
        return [line for name, line in lines if name == FAMOUS_TOKEN_SECTION]
    return [line for _, line in lines]


@dataclass(frozen=True, slots=True)
class FamousIndustry:
    """유명 낱말을 가진 브랜드의 업종 — 겹침 규칙(§10)에 쓴다. 유명 상표 확인이 설명적 사용 예외를
    가를 때와 같은 값(등록부의 이름 일치용 업종·핵심 류·업종 세트의 류, 겹침 하한)."""

    brand: str
    goods_sets: tuple[frozenset[str], ...]
    core_classes: frozenset[int]
    preset_classes: frozenset[int]
    floor: float


def famous_tokens_mode(mode: str | None = None) -> str:
    """유명 예외 낱말의 판 — 인자 > MARKLENS_FAMOUS_TOKENS > registry."""
    value = (mode if mode is not None else os.environ.get(ENV_FAMOUS_TOKENS, "")).strip().lower()
    value = value or FAMOUS_TOKENS_REGISTRY
    if value not in FAMOUS_TOKENS_MODES:
        choices = "·".join(FAMOUS_TOKENS_MODES)
        raise ValueError(f"{ENV_FAMOUS_TOKENS} 는 {choices} 중 하나 (받은 값: {value!r})")
    return value


def read_famous_tokens(path: str | os.PathLike[str] | None = None
                       ) -> tuple[frozenset[str], dict[str, tuple[FamousIndustry, ...]]]:
    """famous_tokens.json → (유명 낱말, 낱말 → 그 낱말을 가진 브랜드의 업종들)."""
    data = json.loads(Path(path or DEFAULT_FAMOUS_TOKENS_PATH).read_text(encoding="utf-8"))
    if data.get("version") != FAMOUS_TOKENS_VERSION:
        raise ValueError(f"famous_tokens: version 은 {FAMOUS_TOKENS_VERSION} 이어야 합니다")
    floor = float(data["goods_floor"])
    industries = {
        name: FamousIndustry(
            brand=name,
            goods_sets=tuple(frozenset(codes) for codes in item["이름_일치_업종"]),
            core_classes=frozenset(int(c) for c in item["핵심_류"]),
            preset_classes=frozenset(int(c) for c in item["업종_세트_류"]),
            floor=floor)
        for name, item in data["brands"].items()}
    tokens: dict[str, tuple[FamousIndustry, ...]] = {}
    for token, rows in data["tokens"].items():
        names = sorted({row["브랜드"] for row in rows})
        tokens[token] = tuple(industries[name] for name in names)
    return frozenset(tokens), tokens


@dataclass(frozen=True, slots=True)
class QueryClassTables:
    """판정 업종(유사군 코드)의 류를 정하는 표 — 서비스의 유명 상표 확인이 질의의 류를 정할 때와
    같은 것(src.famous_runtime.preset_tables·representative_classes): 업종 세트마다 유사군 코드·
    지정상품의 류, 유사군 코드마다 대표 류."""

    codes_of: dict[str, tuple[str, ...]]
    classes_of: dict[str, tuple[int, ...]]
    representative: dict[str, int]


def representative_classes(goods_map) -> dict[str, int]:
    """유사군 코드 → 대표 류(변환표에서 그 코드가 붙은 상품이 가장 많은 류, 같으면 작은 번호) —
    src.famous_runtime.representative_classes 와 같은 식(그쪽이 이 모듈을 불러 여기 둔다)."""
    counts: dict[str, dict[int, int]] = {}
    for entry in goods_map.entries:
        for code in entry.similarity_codes:
            count = counts.setdefault(code, {})
            count[int(entry.nice_class)] = count.get(int(entry.nice_class), 0) + 1
    return {code: min(count, key=lambda nice: (-count[nice], nice))
            for code, count in counts.items()}


def query_class_tables(goods_map, presets=None) -> QueryClassTables:
    """변환표·업종 세트 → 판정 업종의 류를 정하는 표(presets 를 주지 않으면 기본 업종 세트 파일 —
    엔진이 유명 상표 확인에 넘기는 것과 같은 goods_map.load_business_presets)."""
    if presets is None:
        from .goods_map import load_business_presets

        presets = load_business_presets(goods_map)
    codes_of = {preset.id: tuple(sorted({code for good in preset.goods
                                         for code in good.similarity_codes}))
                for preset in presets.presets}
    classes_of = {preset.id: tuple(sorted({good.nice_class for good in preset.goods
                                           if good.nice_class}))
                  for preset in presets.presets}
    return QueryClassTables(codes_of, classes_of, representative_classes(goods_map))


def query_classes(goods: Iterable[str], tables: QueryClassTables | None,
                  code_classes: dict[str, frozenset[int]]) -> frozenset[int]:
    """판정 업종의 류 — 서비스의 유명 상표 확인(src.famous_runtime.classes_from_codes)과 같게: 코드
    집합이 어느 업종 세트의 코드와 같으면 그 세트의 지정상품 류, 아니면 코드마다 대표 류의 합집합.
    표가 없으면(변환표 없이 적재) 그 판정 모듈이 질의의 류를 받지 못했을 때처럼 코드가 붙은 상품의
    류 전부(src.famous_check.goods_classes)."""
    wanted = sorted({str(code).strip().upper() for code in goods or () if str(code).strip()})
    if tables is None:
        return frozenset(k for code in wanted for k in code_classes.get(code, ()))
    same = [preset for preset, codes in tables.codes_of.items() if list(codes) == wanted]
    if same:
        return frozenset(nice for preset in same for nice in tables.classes_of[preset])
    return frozenset(tables.representative[code] for code in wanted
                     if code in tables.representative)


def famous_overlap(goods: frozenset[str], industry: FamousIndustry,
                   code_classes: dict[str, frozenset[int]],
                   classes: frozenset[int] | None = None) -> bool | None:
    """판정 업종(유사군)과 브랜드 업종이 겹치는가 — 유명 상표 확인이 설명적 사용 예외를 가를 때의
    업종 겹침(src.famous_check._overlap)과 같은 계산(그 모듈은 잠겨 있어 여기 같은 식을 둔다):
    35류뿐인 유사군 코드를 양쪽에서 빼고(판정 업종의 류와 브랜드 업종 세트의 류가 둘 다 35류뿐이면
    그대로) 이름 일치용 업종 가운데 유사군 겹침(자카드)이 하한 이상인 것이 있거나, 판정 업종의 류
    (35류 뺌)와 핵심 류가 하나라도 같으면 겹침. classes = 판정 업종의 류(query_classes — 서비스의
    유명 상표 확인과 같은 표로 정한 것; 없으면 코드가 붙은 상품의 류 전부). 판정 업종이 없으면
    None(겹침을 모름)."""
    if not goods:
        return None
    retail = frozenset({RETAIL_CLASS})
    if classes is None:
        classes = query_classes(goods, None, code_classes)
    keep_retail = (bool(classes) and classes <= retail and bool(industry.preset_classes)
                   and industry.preset_classes <= retail)

    def without_retail(codes: Iterable[str]) -> frozenset[str]:
        return frozenset(code for code in codes if code_classes.get(code) != retail)

    query = goods if keep_retail else without_retail(goods)
    value = 0.0
    if query:
        for codes in industry.goods_sets:
            other = codes if keep_retail else without_retail(codes)
            if query and other:
                value = max(value, len(query & other) / len(query | other))
    if value >= industry.floor:
        return True
    if (classes - retail) & industry.core_classes:
        return True
    return False


def famous_tokens(path: Path | None = DEFAULT_FAMOUS_PATH) -> frozenset[str]:
    """옛 유명 브랜드 토큰(2026-10-12 — 되돌리기 MARKLENS_FAMOUS_TOKENS=legacy): 브랜드표 키·값 +
    famous_brands.txt 출원인명의 상호 핵심 토큰(첫 토큰, 회사 형태·국적 표기는 건너뜀). 읽는 줄은
    famous_token_lines. v1.4.9 의 목록은 read_famous_tokens."""
    tokens: set[str] = set(KOREAN_BRAND_ROMANIZATION) | set(KOREAN_BRAND_ROMANIZATION.values())
    if path is not None and Path(path).exists():
        for line in famous_token_lines(Path(path).read_text(encoding="utf-8")):
            core = [t for t in normalize_name(line) if t not in _FAMOUS_SKIP and len(t) >= 2]
            if core:
                tokens.add(core[0])
    return frozenset(tokens)


class Distinctiveness:
    """적재된 식별력 모델: 토큰 통계(A·N) + 유명 브랜드 + 고시 명칭 색인 + 임계."""

    def __init__(
        self,
        stats: dict[str, tuple[int, int]],
        *,
        famous: Iterable[str] = (),
        famous_industries: dict[str, tuple[FamousIndustry, ...]] | None = None,
        class_tables: QueryClassTables | None = None,
        no_split: Iterable[str] = (),
        engine_items: Iterable[str] = (),
        added_terms: dict[str, DescriptiveTerm] | None = None,
        retail_classes: dict[str, frozenset[int]] | None = None,
        general_retail: Iterable[str] = (),
        famous_pieces: dict[str, tuple[str, ...]] | None = None,
        goods_names: GoodsNameIndex | None = None,
        code_classes: dict[str, frozenset[int]] | None = None,
        theta: float = THETA,
        theta_a: int = THETA_A,
        theta_n: int = THETA_N,
        descriptive: dict[str, DescriptiveTerm] | None = None,
        overrides: Iterable[str] = (),
    ) -> None:
        self.stats = {token: (int(a), int(n)) for token, (a, n) in stats.items()}
        self.famous = frozenset(famous)
        # 겹침 규칙(§10)에 쓰는 낱말별 브랜드 업종 — None 이면 규칙 없음(옛 목록·유명 상표 확인의
        # 35류 뺀 사본)
        self.famous_industries = famous_industries
        # 겹침 규칙의 판정 업종 류를 정하는 표(서비스의 유명 상표 확인과 같은 것 — 없으면 류 전부)
        self.class_tables = class_tables
        # 상품 접미어 분리로 쪼개지 않는 낱말(v1.4.10 famous_no_split — 등록부 기준 유명 예외 낱말).
        # 엔진의 채점·학습 특징만 켠다(load_distinctiveness(engine=True)) — 기본 적재와
        # 유명 상표 확인(잠긴 판정 모듈·등록부 만들기)에 넘기는 모델은 비어 있다(without_no_split)
        self.no_split = frozenset(no_split)
        # 엔진 규칙 v1.4.11 의 식별력 항목 가운데 이 모델에서 켜진 것(ENGINE_ITEMS — 엔진 모델만)
        self.engine_items = frozenset(engine_items)
        # (1) 추가 3호 항목(그 낱말의 원래 항목과 류를 합친 것) · (4) 35류 유사군 코드 → 파는
        # 상품의 류
        # · (5) 유명 예외 낱말 → v1.4.9 의 접미어 분리 조각(famous_tokens.json split_in_engine)
        self.added_terms = dict(added_terms or {})
        self.retail_classes = retail_classes or {}
        # (A2, v1.4.12) 종합 판매업 유사군 — 이 유사군이 질의에 있으면 (4)로 좁히지 않는다
        self.general_retail = frozenset(general_retail)
        self.famous_pieces = famous_pieces or {}
        self.overrides = frozenset(overrides)  # 사람 검토가 약한 토큰에서 뺀 것 → 1.0
        self.goods_names: GoodsNameIndex = goods_names or {}
        self.code_classes = code_classes or {}
        self.theta, self.theta_a, self.theta_n = theta, theta_a, theta_n
        self.descriptive = descriptive  # None 이면 모듈 상수 DESCRIPTIVE_TERMS 를 본다
        self._judge_cache: dict[tuple, TokenJudgement] = {}
        self._goods_key_cache: dict[frozenset, frozenset[str]] = {}

    def without_no_split(self) -> Distinctiveness:
        """같은 모델에서 엔진 규칙(v1.4.10 접미어 분리 예외 no_split·v1.4.11 의 식별력 항목)을 모두
        뺀 얕은 사본 — 유명 상표 확인(잠긴 판정 모듈)에 넘겨 v1.4.9 와 같은 판정·분리를 보게 한다.
        통계·목록은 함께 쓴다."""
        if not self.no_split and not self.engine_items:
            return self
        clone = copy.copy(self)
        clone.no_split = frozenset()
        clone.engine_items = frozenset()
        clone.added_terms = {}
        clone._judge_cache = {}
        clone._goods_key_cache = {}
        return clone

    def retail_sells(self, term: DescriptiveTerm, goods_codes: frozenset[str]) -> bool:
        """(4) 질의의 35류 유사군 가운데 그 3호 낱말의 류(35 말고)의 상품을 파는 판매업이 있는가
        (가공된 커피 판매업 S2005 → 30류 ↔ 커피·coffee 류 30·43)."""
        wanted = (term.classes or frozenset()) - {RETAIL_CLASS}
        if not wanted:
            return True  # 35류에만 정해진 낱말(마트·shop·mall …)은 판매업 자체를 설명 — 좁히지 않음
        if "general_retail_descriptive" in self.engine_items and goods_codes & self.general_retail:
            if not self.specific_retail(goods_codes):
                return True  # (A2, v1.4.12) 종합 판매업(편의점업·슈퍼마켓업 …)은 v1.4.10 처럼
            # (v1.4.13 general_retail_specific — 한계 정리 M-5②) 질의에 그 업종의 판매업
            # 유사군이 따로 있으면(옷가게 세트의 의류 판매업 S2043·S2045) 종합 판매업(S2090)으로
            # 넓히지 않는다
        return any(self.retail_classes.get(code, frozenset()) & wanted for code in goods_codes)

    def specific_retail(self, goods_codes: frozenset[str]) -> bool:
        """(v1.4.13 general_retail_specific) 질의의 유사군에 종합 판매업(S2090)이 있고 그 말고 그
        업종의 판매업 유사군(파는 상품의 류가 있는 35류 코드)이 따로 있는가(옷가게 세트). 쌍을
        판정하는 동안(query_goods — 질의 ∪ 후보 업종으로 판정)은 질의의 유사군만으로 본다 — 후보
        업종 때문에 편의점 + 마카롱이 식별력 있는 말이 되거나, 후보의 S2090 이 카페 질의에서 넓히지
        않게 되지 않도록(그런 쌍은 v1.4.12 그대로). 그 밖에는 넘겨받은 유사군(질의 하나만 판정할 때
        — 질의의 유사군)."""
        if "general_retail_specific" not in self.engine_items:
            return False
        query = _QUERY_GOODS.get()
        codes = goods_codes if query is None else query
        return bool(codes & self.general_retail) and any(
            self.retail_classes.get(code) for code in codes - self.general_retail)

    def pair_names(self, name_a: str, name_b: str, goods_codes: Iterable[str] | None = None
                   ) -> tuple[str, str]:
        """(5) v1.4.11: 유명 표기의 조각은 쌍의 공통 약한 낱말일 때만 본다 — 한쪽 이름의 유명 예외
        낱말(쪼개지 않은 꼴)의 v1.4.9 조각 가운데 쌍의 업종에서 약하고 다른 이름에도 낱말로 있는
        것이 있으면, 이 쌍에서는 그 낱말을 조각으로 나눈 이름을 돌려준다(엽기떡볶이 ↔ 맛있는 떡볶이
        → 엽기 떡볶이 — 떡볶이가 양쪽에서 빠짐, v1.4.9 와 같음; 메가커피 ↔ 메가 커피 도 v1.4.9 처럼
        메가 ↔ 메가). 그 밖에는 이름 그대로(투썸플레이스는 쪼개지 않는다)."""
        if "famous_piece_generic" not in self.engine_items or not self.famous_pieces:
            return name_a, name_b
        goods = self._goods_key(goods_codes) or None
        tokens_a, tokens_b = list(_name_tokens(name_a)), list(_name_tokens(name_b))

        def resplit(name: str, own: list[str], other: set[str]) -> str:
            for token in own:
                pieces = self.famous_pieces.get(token)
                if pieces and any(piece in other and self.judge(piece, goods).score < self.theta
                                  for piece in pieces):
                    # 같은 문자의 글자가 앞뒤에 붙지 않은 곳만(동대문엽기떡볶이 안의
                    # 엽기떡볶이는 아님)
                    same = "가-힣" if re.match(r"[가-힣]", token) else "a-z0-9"
                    pattern = f"(?<![{same}]){re.escape(token)}(?![{same}])"
                    name = re.sub(pattern, " ".join(pieces), name, flags=re.IGNORECASE)
            return name

        return resplit(name_a, tokens_a, set(tokens_b)), resplit(name_b, tokens_b, set(tokens_a))

    def listed_descriptive(self, token: str) -> bool:
        """그 낱말이 어느 업종에서든 1호(고시 단일 명칭)·3호(기술적 표장 목록 — 이 모델의 추가 항목
        포함) 목록에 오른 낱말인가(B8 — 업종을 고르면 판정이 달라질 수 있는 낱말). 통계로만 약한
        흔한 낱말은 아니다."""
        descriptive = self.descriptive if self.descriptive is not None else DESCRIPTIVE_TERMS
        return (bool(self.goods_names.get(token)) or token in self.added_terms
                or token in descriptive)

    # ---- 1호 ----
    def is_generic_name(self, token: str, goods_codes: frozenset[str] | None) -> bool:
        items = self.goods_names.get(token)
        if not items:
            return False
        if not goods_codes:
            return True  # 전역: 고시 단일 명칭과 일치
        if "generic_name_codes" in self.engine_items:
            # (3) v1.4.11: 질의의 유사군과 겹치는 고시 명칭만(류만 같으면 아님 — 카페 + 나무).
            # (A1) v1.4.12: 질의에 음식 제공 서비스 유사군이 있으면 먹고 마시는 상품의 명칭도
            food = ("food_service_generic" in self.engine_items
                    and bool(goods_codes & FOOD_SERVICE_CODES))
            return any(codes & goods_codes or (food and nice_class in FOOD_CLASSES)
                       for nice_class, codes in items)
        classes: set[int] = set()
        for code in goods_codes:
            classes.update(self.code_classes.get(code, ()))
        return any(codes & goods_codes or nice_class in classes for nice_class, codes in items)

    # ---- 토큰 ----
    def judge(self, token: str, goods_codes: Iterable[str] | None = None, *,
              famous_exception: bool = True) -> TokenJudgement:
        """토큰 하나의 식별력 판정. (토큰, 유사군) 키로 캐시한다 — 서비스(E-2)가 후보 수십 건마다
        같은
        질의 토큰을 반복 판정하므로. 판정은 적재된 통계·목록만 보는 순수 계산이라 캐시가
        안전하다.

        famous_exception=False 면 유명 브랜드 예외(1.0 고정)를 건너뛰고 나머지 판정을 그대로 한다 —
        유명 상표 확인 단계(src.famous_check)가 "유명하지 않았다면 이 낱말이 그 업종에서 식별력이
        있는가"를 볼 때 쓴다. 기본 True 는 유명 예외를 쓴다 — 겹침 규칙(§10)이 있으면 그 규칙에
        걸린 낱말은 평소 판정."""
        token = unicodedata.normalize("NFKC", str(token or "")).casefold().strip()
        goods = self._goods_key(goods_codes)
        key: tuple = (token, goods) if famous_exception else (token, goods, False)
        if "general_retail_specific" in self.engine_items and goods & self.general_retail:
            # (v1.4.13) 같은 유사군이라도 쌍의 질의 유사군에 따라 (4)의 결과가 다르다
            key += (self.specific_retail(goods),)
        cached = self._judge_cache.get(key)
        if cached is None:
            if len(self._judge_cache) >= JUDGE_CACHE_SIZE:
                self._judge_cache.clear()
            cached = self._judge_uncached(token, goods, famous_exception)
            self._judge_cache[key] = cached
        return cached

    def _goods_key(self, goods_codes: Iterable[str] | None) -> frozenset[str]:
        """판정 캐시의 유사군 열쇠(대문자·공백 정리). frozenset 으로 받으면 그 집합마다 한 번만
        만든다(같은 값 — 2026-11-30 B5)."""
        reusable = isinstance(goods_codes, frozenset)
        if reusable:
            cached = self._goods_key_cache.get(goods_codes)
            if cached is not None:
                return cached
        goods = frozenset(c.strip().upper() for c in (goods_codes or ()) if c and c.strip())
        if reusable:
            if len(self._goods_key_cache) >= GOODS_KEY_CACHE_SIZE:
                self._goods_key_cache.clear()
            self._goods_key_cache[goods_codes] = goods
        return goods

    def _judge_uncached(self, token: str, goods: frozenset[str],
                        famous_exception: bool = True) -> TokenJudgement:
        if not token:
            return TokenJudgement(token, 0.0, ("빈 토큰",))
        if "famous_function_word" in self.engine_items and token in FAMOUS_FUNCTION_WORDS:
            return TokenJudgement(token, 0.0, (FUNCTION_WORD_REASON,))  # (v1.4.13) les
        if famous_exception and token in self.famous:
            if self.famous_industries is not None and goods and self._famous_withheld(token, goods):
                return self._judge_uncached(token, goods, False)
            return TokenJudgement(token, 1.0, ("유명 브랜드",))
        reasons: list[str] = []
        descriptive = DESCRIPTIVE_TERMS if self.descriptive is None else self.descriptive
        cap: float | None = None
        cap_reason = ""
        term = self.added_terms.get(token) or descriptive.get(token)
        if term is not None:
            if term.absolute:
                reasons.append(f"3호 기술적 표장(절대):{term.kind}")
            elif not goods or term.classes is None:
                cap = DESCRIPTIVE_UNKNOWN_SCORE
                cap_reason = (f"3호 기술적 표장({'상품 미상' if not goods else '류 미지정'}):"
                              f"{term.kind}")
            else:
                goods_classes: set[int] = set()
                for code in goods:
                    goods_classes.update(self.code_classes.get(code, ()))
                hit = sorted(goods_classes & term.classes)
                if (hit == [RETAIL_CLASS] and "retail_descriptive_codes" in self.engine_items
                        and not self.retail_sells(term, goods)):
                    # (4) v1.4.11: 35류(판매업)로만 맞으면 질의의 35류 유사군이 그 낱말의 류의
                    # 상품을 파는 판매업일 때만(의류 판매업 + 커피 는 아님)
                    hit = []
                if hit:
                    reasons.append(f"3호 기술적 표장:{term.kind}(류 {','.join(map(str, hit))})")
        if self.is_generic_name(token, goods):
            reasons.append("1호 보통명칭" + ("" if goods else "(전역)"))
        if is_place(token):
            reasons.append("4호 지명")
        if is_common_surname(token):
            reasons.append("5호 흔한 성")
        if is_simple_mark(token):
            reasons.append("6호 간단 표장")
        if "company_forms" in self.engine_items and token in COMPANY_FORMS:
            reasons.append(COMPANY_FORM_REASON)  # (2) v1.4.11: 회사 형태 — 업종 불문
        if reasons:
            return TokenJudgement(token, 0.0, tuple(reasons))
        if token in self.overrides:
            # v0.2: 사람이 "약하지 않다"고 뺀 토큰은 통계 약화(일반어·다수 등록)만 건너뛴다.
            # 33조 1항 사유(위)와 3호 상품 미상 상한(아래)은 그대로 적용된다.
            score = 1.0
            reasons.append("사람 검토 제외(weak_token_overrides)")
        else:
            intrinsic, zipf = intrinsic_score(token)
            applicants, marks = self.stats.get(token, (0, 0))
            factor = registration_factor(
                applicants, marks, theta_a=self.theta_a, theta_n=self.theta_n
            )
            if intrinsic < 1.0:
                reasons.append(f"일반어(zipf {zipf:.1f})")
            if factor < 1.0:
                reasons.append(f"다수 등록(A={applicants}, N={marks})")
            score = intrinsic * factor
        if cap is not None and score > cap:
            score = cap
            reasons.append(cap_reason)
        if not reasons:
            reasons.append("조어")
        return TokenJudgement(token, round(score, 4), tuple(reasons))

    def _famous_withheld(self, token: str, goods: frozenset[str]) -> bool:
        """겹침 규칙(§10): 유명 예외 없이 판정 업종에서 보통명칭(1호)·기술적 표장(3호)이라 식별력이
        없고, 그 낱말을 가진 브랜드 가운데 판정 업종과 업종이 겹치는 브랜드가 없으면 True(유명
        예외를 쓰지 않는다). 그 밖의 사유(지명·흔한 성·간단한 표장·다수 등록·일반어)로 약하면
        False."""
        base = self.judge(token, goods, famous_exception=False)
        if base.score >= self.theta or not any(
                reason.startswith(FAMOUS_DESCRIPTIVE_REASONS) for reason in base.reasons):
            return False
        industries = (self.famous_industries or {}).get(token, ())
        classes = query_classes(goods, self.class_tables, self.code_classes)
        return not any(famous_overlap(goods, industry, self.code_classes, classes)
                       for industry in industries)

    def famous_withheld(self, token: str, goods_codes: Iterable[str] | None = None) -> bool:
        """이 업종에서 겹침 규칙으로 유명 예외를 쓰지 않는 유명 낱말인가(보고·시험용)."""
        token = unicodedata.normalize("NFKC", str(token or "")).casefold().strip()
        goods = frozenset(c.strip().upper() for c in (goods_codes or ()) if c and c.strip())
        return (token in self.famous and self.famous_industries is not None and bool(goods)
                and self._famous_withheld(token, goods))

    def token_score(self, token: str, goods_codes: Iterable[str] | None = None) -> float:
        return self.judge(token, goods_codes).score

    # ---- 접미 분리(서비스 연결 E-3, 2026-10-24 결정: 고시 단일 명칭만) ----
    def split_goods_suffix(self, name: str) -> str:
        """붙여쓴 한글 토큰(3음절 이상)의 끝이 고시 단일 명칭(SUFFIX_MIN_SYLLABLES 음절 이상)과
        같으면
        그 앞에 공백을 넣는다 — 블루커피 → 블루 커피, 스타벅스커피 → 스타벅스 커피. 토큰 전체가
        고시 명칭(커피·아이스크림)이거나 접미가 1음절(블루밍)이면 그대로. 여러 접미가 맞으면 가장
        긴 것. 영문·숫자·혼합 토큰은 건드리지 않고, 변환표 없이 적재됐으면(goods_names 비어 있음)
        원문을 돌려준다. X1·X2 철자·X3 가 같은 분리 토큰을 받도록 축 함수를 부르기 전에 이름에 한 번
        적용한다(pair_axes.compute_pair_axes·pairs_features.name_axes). X1 설계 §4 한계 5 의 접미
        분리 — 약한 토큰 일반이 아니라 고시 단일 명칭만 본다. v1.4.10(ml/src/rules.py
        famous_no_split)부터 유명 예외 낱말(등록부 기준 목록 — 투썸플레이스·메가커피 …)은 나누지
        않는다."""
        if name and "company_form_split" in self.engine_items:
            name = _split_company_forms(name)  # (v1.4.13) 붙여 쓴 한글 회사 형태를 먼저
        if not name or not self.goods_names:
            return name

        def _split(match: re.Match) -> str:
            run = match.group(0)
            if run in self.goods_names or run.casefold() in self.no_split:
                return run  # 고시 명칭 자체·유명 예외 낱말(v1.4.10)은 나누지 않는다
            # 앞부분 SUFFIX_MIN_PREFIX 음절 이상, 접미 SUFFIX_MIN_SYLLABLES 음절 이상 — 가장 긴
            # 접미부터.
            # 앞부분 1음절은 나누지 않는다(처가방 → 처 가방, 스피치 → 스 피치 같은 오분리 실측).
            for cut in range(SUFFIX_MIN_PREFIX, len(run) - SUFFIX_MIN_SYLLABLES + 1):
                suffix = run[cut:]
                if suffix in self.goods_names:
                    return f"{run[:cut]} {suffix}"
            return run

        return _HANGUL_RUN.sub(_split, name)

    # ---- 이름 ----
    def judge_name(
        self, name: str, goods_codes: Iterable[str] | None = None, *, split: bool = True
    ) -> list[TokenJudgement]:
        """이름의 토큰별 판정. 기본은 접미 분리(E-3) 뒤의 토큰; split=False 면 분리 전 토큰(결합
        규칙
        v0.3 이 붙여쓴 결합어를 원형으로도 보기 위해)."""
        text = self.split_goods_suffix(name or "") if split else (name or "")
        return [self.judge(token, goods_codes) for token in _name_tokens(text)]

    def salient_tokens(
        self, name: str, goods_codes: Iterable[str] | None = None
    ) -> list[tuple[str, float]]:
        """요부 후보 = 점수 ≥ θ 인 토큰(이름 순서). 빈 목록이면 요부 없음 → 전체 대비
        (2000후2453)."""
        judgements = self.judge_name(name, goods_codes)
        return [(j.token, j.score) for j in judgements if j.score >= self.theta]

    def weak_tokens(self, name: str, goods_codes: Iterable[str] | None = None) -> frozenset[str]:
        """점수 < θ 인 토큰(extra_generic 으로 넘길 집합)."""
        judgements = self.judge_name(name, goods_codes)
        return frozenset(j.token for j in judgements if j.score < self.theta)

    def has_distinctive_part(self, name: str, goods_codes: Iterable[str] | None = None) -> bool:
        return bool(self.salient_tokens(name, goods_codes))

    def combined_weak_run(
        self, name_a: str, name_b: str, goods_codes: Iterable[str] | None = None, *,
        version: int = DEFAULT_WEAK_RUN_VERSION,
    ) -> tuple[str, ...]:
        """결합 규칙(2015후1690 결합상태): 양쪽 이름에 같은 순서로 있는 약한 토큰 2개 이상의 결합을
        하나의 요부 후보로 본다. 2개 미만이면 ().

        version 2(v0.4, 기본): 두 이름 모두에서 연속으로 붙어 있는 공통 약한 토큰 구간(2개 이상)의
        토큰만 — 어느 한쪽에서라도 다른 낱말(약하든 아니든)이 끼면 묶지 않는다. 그런 구간이 여럿이면
        모두(이름 A 순서, 중복 없이). version 1(v0.2–v0.3): 양쪽 약한 토큰열(이름 순서)의 가장 긴
        공통 부분열 — 사이 낱말은 보지 않는다."""
        if version not in WEAK_RUN_VERSIONS:
            raise ValueError(f"combined_weak_run version 은 {WEAK_RUN_VERSIONS} 중 하나입니다")
        judged_a = self.judge_name(name_a, goods_codes)
        judged_b = self.judge_name(name_b, goods_codes)
        if version == 1:
            weak_a = [j.token for j in judged_a if j.score < self.theta]
            weak_b = [j.token for j in judged_b if j.score < self.theta]
            run = _common_subsequence(weak_a, weak_b)
            return run if len(run) >= 2 else ()
        return _adjacent_weak_runs([(j.token, j.score < self.theta) for j in judged_a],
                                   [(j.token, j.score < self.theta) for j in judged_b])

    def combined_single_match(
        self, name_a: str, name_b: str, goods_codes: Iterable[str] | None = None
    ) -> frozenset[str]:
        """결합 규칙 v0.3(2015후1690 결합상태): 한쪽 이름의 토큰 하나(붙여쓴 결합어 — SLIMLINE·
        ROYALEBEE·혹달린신발)가 다른 쪽의 연속 토큰 2개 이상(약한 토큰 포함)을 이어 붙인 것과 같으면
        그 결합을 하나의 요부로 본다. 같음의 기준: 정규화 철자 동일, 또는 토큰별 읽기를 이은 호칭이
        붙여쓴 토큰의 읽기와 동일(슬림라인 = 슬림+라인), 또는 철자·읽기 편집거리 유사도 ≥
        COMBINED_SIMILARITY. 돌려주는 값은 넘기지 않을 약한 토큰(토큰열의 약한 토큰 + 결합어가
        약하면 그것도)."""
        withheld: set[str] = set()
        # 접미 분리(E-3) 뒤 토큰과 분리 전 토큰 양쪽으로 본다 — 혹달린신발 / 혹 달린 신발 처럼
        # 붙여쓴
        # 결합어가 분리되면(혹달린 신발) 원형으로 맞춰야 토큰열 전체(혹·달린·신발)가 결합으로
        # 잡힌다.
        for split in (True, False):
            judged = {
                name: self.judge_name(name, goods_codes, split=split) for name in (name_a, name_b)
            }
            for spaced, other in ((name_a, name_b), (name_b, name_a)):
                tokens = [j.token for j in judged[spaced]]
                weak = {j.token for j in judged[spaced] if j.score < self.theta}
                if len(tokens) < 2 or not weak:
                    continue
                singles = [(j.token, j.score < self.theta) for j in judged[other]]
                for start in range(len(tokens) - 1):
                    for stop in range(start + 2, len(tokens) + 1):
                        run = tuple(tokens[start:stop])
                        run_weak = [token for token in run if token in weak]
                        if not run_weak:
                            continue
                        for token, single_weak in singles:
                            # 맞아도 더할 토큰이 없으면(이미 모두 넘기지 않기로 함) 재지 않는다 —
                            # 이 규칙의 출력은 넘기지 않을 토큰 집합뿐이라 결과가 같다.
                            if withheld.issuperset(run_weak) and (
                                not single_weak or token in withheld
                            ):
                                continue
                            if _combined_match_cached(token, run):
                                withheld.update(run_weak)
                                if single_weak:
                                    withheld.add(token)
        return frozenset(withheld)

    def pair_generic(
        self, name_a: str, name_b: str, goods_codes: Iterable[str] | None = None, *,
        weak_run_version: int = DEFAULT_WEAK_RUN_VERSION,
    ) -> frozenset[str]:
        """축 연결용: 두 이름의 약한 토큰 합집합. 요부가 하나도 없는 이름은 토큰을 넘기지 않는다
        (전부 식별력이 없으면 전체로 대비 — 2000후2453). 양쪽에 같은 순서로 있는 약한 토큰
        2개 이상의 결합(`combined_weak_run` — weak_run_version 2 는 두 이름 모두에서 붙어 있는
        구간만, 1 은 v0.2–v0.3 부분열)과 붙여쓴 결합어에 대응하는 토큰열(`combined_single_match`,
        v0.3)은 요부 후보로 보아 넘기지 않는다. X1 의 제거 전 전체 결합 후보는 X1 이 유지한다.
        v1.4.11(famous_piece_generic): 유명 표기의 v1.4.9 조각이 이 쌍의 약한 낱말로 다른 이름에도
        있으면 조각으로 나눈 이름에서 찾는다(pair_names — 축 계산 compute_pair_axes 도 같은 이름을
        견준다; 이미 나눈 이름이면 그대로)."""
        name_a, name_b = self.pair_names(name_a, name_b, goods_codes)
        generic: set[str] = set()
        for name in (name_a, name_b):
            if self.has_distinctive_part(name, goods_codes):
                generic |= self.weak_tokens(name, goods_codes)
        generic -= set(self.combined_weak_run(name_a, name_b, goods_codes,
                                              version=weak_run_version))
        generic -= self.combined_single_match(name_a, name_b, goods_codes)
        return frozenset(generic)


@functools.lru_cache(maxsize=COMBINED_CACHE_SIZE)
def _name_tokens(text: str) -> tuple[str, ...]:
    """X1 normalize_name 의 토큰(같은 글자면 같은 값 — 판정 때마다 다시 나누지 않으려고, 2026-11-30
    B5)."""
    return tuple(normalize_name(text))


def _joined_readings(run: list[str]) -> list[str]:
    """토큰별 읽기(X1 `pronunciation_candidates`, 없으면 토큰 그대로)를 이어 붙인 호칭 후보."""
    return list(_joined_readings_cached(tuple(run)))


@functools.lru_cache(maxsize=COMBINED_CACHE_SIZE)
def _joined_readings_cached(run: tuple[str, ...]) -> tuple[str, ...]:
    lists = [pronunciation_candidates(token) or [token] for token in run]
    out = []
    for parts in itertools.product(*lists):
        out.append("".join(parts))
        if len(out) >= COMBINED_READINGS_CAP:
            break
    return tuple(out)


@functools.lru_cache(maxsize=COMBINED_CACHE_SIZE)
def _readings(token: str) -> tuple[str, ...]:
    return tuple(pronunciation_candidates(token) or [token])


@functools.lru_cache(maxsize=COMBINED_CACHE_SIZE)
def _jamo(text: str) -> str:
    return decompose_jamo(text)


def _edit_distance(left: str, right: str) -> int:
    previous = list(range(len(right) + 1))
    for i, a in enumerate(left, 1):
        current = [i]
        for j, b in enumerate(right, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (a != b)))
        previous = current
    return previous[-1]


def _string_similarity(left: str, right: str) -> float:
    """문자열 전체의 편집거리 유사도(한글은 자모 단위). 토큰으로 다시 나누지 않는다 — X2 철자 축의
    분리관찰이 "fire" 대 "fire500mp" 를 1.0 으로 만드는 것을 피한다."""
    a, b = decompose_jamo(left), decompose_jamo(right)
    longest = max(len(a), len(b))
    return 1.0 if longest == 0 else 1.0 - _edit_distance(a, b) / longest


@functools.lru_cache(maxsize=None)
def _max_distance(longest: int) -> int:
    """`1.0 - d / longest >= COMBINED_SIMILARITY`(_string_similarity 와 같은 식·같은
    부동소수 계산)를 만족하는 가장 큰 정수 거리 d. 이 식은 d 에 대해 단조 감소라 "거리 ≤ 이 값" 과
    "유사도 ≥ 하한" 이 같은 판정이다. 하나도 없으면 -1."""
    best = -1
    for distance in range(longest + 1):
        if 1.0 - distance / longest < COMBINED_SIMILARITY:
            break
        best = distance
    return best


def _within_distance(left: str, right: str, limit: int) -> bool:
    """`_edit_distance(left, right) <= limit` 와 같은 판정을 띠(|i−j| ≤ limit) 안만 계산해
    낸다.

    값을 limit + 1 에서 자른 표는 원래 점화식과 같은 값을 갖고(잘린 값끼리의 최솟값), 띠 밖 칸의
    실제 거리는 |i−j| > limit 이며, 한 행의 최솟값은 최종 거리의 하한이라 그 행에서 멈춰도 판정이
    같다."""
    n, m = len(left), len(right)
    if limit < 0 or abs(n - m) > limit:
        return False
    if limit == 0:
        return left == right
    cap = limit + 1
    previous = [j if j <= limit else cap for j in range(m + 1)]
    for i in range(1, n + 1):
        current = [cap] * (m + 1)
        current[0] = i if i <= limit else cap
        row_min = current[0]
        char = left[i - 1]
        for j in range(max(1, i - limit), min(m, i + limit) + 1):
            value = previous[j] + 1
            other = current[j - 1] + 1
            if other < value:
                value = other
            other = previous[j - 1] + (char != right[j - 1])
            if other < value:
                value = other
            if value > cap:
                value = cap
            current[j] = value
            if value < row_min:
                row_min = value
        if row_min > limit:
            return False
        previous = current
    return previous[m] <= limit


def _similar(left: str, right: str) -> bool:
    """`_string_similarity(left, right) >= COMBINED_SIMILARITY` 와 같은 판정(자모 분해는 캐시)."""
    a, b = _jamo(left), _jamo(right)
    longest = max(len(a), len(b))
    if longest == 0:
        return 1.0 >= COMBINED_SIMILARITY
    return _within_distance(a, b, _max_distance(longest))


def _combined_match(single: str, run: Iterable[str]) -> bool:
    """붙여쓴 토큰 single 이 토큰열 run 을 이어 붙인 것과 같은가(v0.3 기준): 정규화 철자 동일 ·
    철자 유사도 ≥ 0.9 · 토큰별 읽기를 이은 호칭이 single 의 읽기와 동일 · 읽기 유사도 ≥ 0.9."""
    return _combined_match_cached(single, tuple(run))


@functools.lru_cache(maxsize=COMBINED_CACHE_SIZE)
def _combined_match_cached(single: str, run: tuple[str, ...]) -> bool:
    """`_combined_match` 의 계산 — (토큰, 토큰열)만의 순수 함수라 LRU 로 요청을 넘나들며
    재사용한다(functools.lru_cache 는 스레드 풀에서 같이 불러도 안전). 2026-11-22 가속: 유사도 ≥ 0.9
    판정을 정수 거리 상한(`_max_distance`)과 띠 편집거리(`_within_distance`)로 — 판정은 이전 식과
    같다."""
    joined = "".join(run)
    if single == joined:
        return True
    if _similar(single, joined):
        return True
    single_readings = _readings(single)
    run_readings = _joined_readings_cached(run)
    if set(single_readings) & set(run_readings):
        return True
    return any(_similar(left, right) for left in single_readings for right in run_readings)


def combined_single_match(
    name_a: str, name_b: str, goods_codes: Iterable[str] | None = None
) -> frozenset[str]:
    return load_distinctiveness().combined_single_match(name_a, name_b, goods_codes)


def _adjacent_weak_runs(left: list[tuple[str, bool]],
                        right: list[tuple[str, bool]]) -> tuple[str, ...]:
    """두 (토큰, 약함) 열에서 연속으로 붙어 있는 공통 약한 토큰 구간(2개 이상)의 토큰 — 이름 A
    순서, 중복 없이(결합 규칙 v0.4). 구간 안의 토큰은 양쪽 모두 약하고 같은 자리 순서로 같아야
    한다 — 어느 한쪽에서라도 다른 낱말이 끼면 구간이 끊긴다."""
    out: list[str] = []
    for i in range(len(left)):
        for j in range(len(right)):
            length = 0
            while (i + length < len(left) and j + length < len(right)
                   and left[i + length][1] and right[j + length][1]
                   and left[i + length][0] == right[j + length][0]):
                length += 1
            if length >= 2:
                for token, _ in left[i:i + length]:
                    if token not in out:
                        out.append(token)
    return tuple(out)


def _common_subsequence(left: list[str], right: list[str]) -> tuple[str, ...]:
    """두 토큰열의 가장 긴 공통 부분열(순서 유지, 인접 불요). 길이가 같은 후보가 여럿이면 앞쪽
    토큰을 우선한다(결정적)."""
    if not left or not right:
        return ()
    table = [[0] * (len(right) + 1) for _ in range(len(left) + 1)]
    for i in range(len(left) - 1, -1, -1):
        for j in range(len(right) - 1, -1, -1):
            if left[i] == right[j]:
                table[i][j] = table[i + 1][j + 1] + 1
            else:
                table[i][j] = max(table[i + 1][j], table[i][j + 1])
    out: list[str] = []
    i = j = 0
    while i < len(left) and j < len(right):
        if left[i] == right[j]:
            out.append(left[i])
            i += 1
            j += 1
        elif table[i + 1][j] >= table[i][j + 1]:
            i += 1
        else:
            j += 1
    return tuple(out)


# ---- 적재 ------------------------------------------------------------------------------------

def resolve_stats_path(path: str | os.PathLike[str] | None = None) -> Path:
    if path:
        return Path(path)
    env = os.environ.get(ENV_STATS_PATH, "").strip()
    return Path(env) if env else DEFAULT_STATS_PATH


def read_stats(path: Path) -> dict[str, tuple[int, int]]:
    """token_stats.json → {토큰: (A, N)}. 파일이 없으면 빈 통계(다수 등록 계수 1)."""
    path = Path(path)
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    tokens = data.get("tokens", data)
    return {token: (int(value[0]), int(value[1])) for token, value in tokens.items()}


def build(
    stats: dict[str, tuple[int, int]], *, goods_map=None, famous: Iterable[str] | None = None,
    famous_industries: dict[str, tuple[FamousIndustry, ...]] | None = None,
    famous_mode: str | None = None, class_tables: QueryClassTables | None = None,
    theta: float = THETA, theta_a: int = THETA_A, theta_n: int = THETA_N,
    overrides: Iterable[str] | None = None, famous_no_split: bool = False, engine: bool = False,
) -> Distinctiveness:
    """famous 를 주면 그 낱말(겹침 규칙은 famous_industries 를 줄 때만), 주지 않으면 famous_mode
    (없으면 MARKLENS_FAMOUS_TOKENS) 의 목록 — registry 는 famous_tokens.json 과 겹침 규칙, legacy 는
    옛 목록과 규칙 없음. 겹침 규칙이 있고 변환표를 주면 판정 업종의 류를 정하는 표(class_tables —
    없으면 변환표와 기본 업종 세트에서)를 함께 둔다. engine(=famous_no_split, v1.4.10 의 이름) 이면
    엔진 규칙의 식별력 항목(ENGINE_ITEMS 가운데 지금 판에서 켜진 것)을 켠다 — 엔진의 채점·관념
    캐시·학습 특징만."""
    goods_names, code_classes = goods_index(goods_map) if goods_map is not None else ({}, {})
    if famous is None:
        if famous_tokens_mode(famous_mode) == FAMOUS_TOKENS_LEGACY:
            famous, famous_industries = famous_tokens(), None
        else:
            famous, famous_industries = read_famous_tokens()
    if class_tables is None and famous_industries is not None and goods_map is not None:
        class_tables = query_class_tables(goods_map)
    # 유명 예외 낱말을 접미어 분리로 쪼개지 않는다(v1.4.10 — 부른 쪽이 famous_no_split 을 켜고,
    # 등록부 기준 목록이고, 규칙 항목이 켜졌을 때만; 옛 목록·되돌리기에서는 예전처럼 나눈다)
    from .. import rules

    engine = engine or famous_no_split
    items = (frozenset(ENGINE_ITEMS) & rules.active_items()) if engine else frozenset()
    no_split = famous if ("famous_no_split" in items and famous_industries is not None) else ()
    # 등록부 기준 목록일 때만 쓰는 항목(옛 목록·되돌리기에서는 예전 그대로)
    if famous_industries is None:
        items -= {"famous_common_terms", "famous_piece_generic", "famous_function_word"}
    return Distinctiveness(
        stats, famous=famous, famous_industries=famous_industries, class_tables=class_tables,
        no_split=no_split, engine_items=items - {"famous_no_split"},
        added_terms=read_added_terms() if "famous_common_terms" in items else None,
        retail_classes=(retail_index(goods_map) if "retail_descriptive_codes" in items
                        and goods_map is not None else None),
        general_retail=(general_retail_codes(goods_map) if "general_retail_descriptive" in items
                        and goods_map is not None else ()),
        famous_pieces=read_famous_pieces() if "famous_piece_generic" in items else None,
        goods_names=goods_names,
        code_classes=code_classes, theta=theta, theta_a=theta_a, theta_n=theta_n,
        overrides=read_weak_overrides() if overrides is None else overrides,
    )


@functools.lru_cache(maxsize=8)
def _load_cached(path_text: str, with_goods: bool, famous_mode: str,
                 items: frozenset[str] = frozenset()) -> Distinctiveness:
    goods_map = None
    if with_goods:
        from .goods_map import load_goods_map

        goods_map = load_goods_map()
    return build(read_stats(Path(path_text)), goods_map=goods_map, famous_mode=famous_mode,
                 engine=bool(items))


def load_distinctiveness(
    path: str | os.PathLike[str] | None = None, *, with_goods: bool = True,
    famous_tokens: str | None = None, famous_no_split: bool = False, engine: bool = False,
) -> Distinctiveness:
    """기본 통계 파일(또는 MARKLENS_DISTINCTIVENESS_STATS)과 변환표로 모델을 적재한다(프로세스
    캐시). famous_tokens = 유명 예외 낱말의 판(registry·legacy — 없으면 MARKLENS_FAMOUS_TOKENS).
    engine(v1.4.10 의 이름 famous_no_split 도 같음) = 엔진 규칙의 식별력 항목을 켠 모델 — 엔진의
    채점·관념 캐시·학습 특징이 켠다(ENGINE_ITEMS 가운데 지금 판에서 켜진 것; 옛 목록이면 등록부
    기준 항목은 빠짐). 기본 적재는 v1.4.9 의 판정 그대로."""
    from .. import rules

    on = (frozenset(ENGINE_ITEMS) & rules.active_items() if (engine or famous_no_split)
          else frozenset())
    return _load_cached(str(resolve_stats_path(path)), with_goods,
                        famous_tokens_mode(famous_tokens), on)


def token_score(token: str, goods_codes: Iterable[str] | None = None) -> float:
    """토큰 식별력 점수 0(약함)~1(강함). 기본 모델 사용."""
    return load_distinctiveness().token_score(token, goods_codes)


def salient_tokens(name: str, goods_codes: Iterable[str] | None = None) -> list[tuple[str, float]]:
    return load_distinctiveness().salient_tokens(name, goods_codes)


def weak_tokens(name: str, goods_codes: Iterable[str] | None = None) -> frozenset[str]:
    return load_distinctiveness().weak_tokens(name, goods_codes)


def has_distinctive_part(name: str, goods_codes: Iterable[str] | None = None) -> bool:
    return load_distinctiveness().has_distinctive_part(name, goods_codes)


@contextlib.contextmanager
def query_goods(codes: Iterable[str] | None):
    """쌍(질의 ∪ 후보 업종)을 판정하는 동안 질의의 유사군을 정해 둔다 — v1.4.13
    general_retail_specific 의 "질의에 그 업종의 판매업 유사군이 따로 있는가"를 질의만으로 보게
    (Distinctiveness.specific_retail). 업종이 없는 질의는 빈 집합 — 그 조건이 거짓이라 v1.4.12 와
    같다."""
    normalized = frozenset(str(code).strip().upper() for code in codes or () if str(code).strip())
    token = _QUERY_GOODS.set(normalized)
    try:
        yield
    finally:
        _QUERY_GOODS.reset(token)


def pair_generic(
    name_a: str, name_b: str, goods_codes: Iterable[str] | None = None, *,
    weak_run_version: int = DEFAULT_WEAK_RUN_VERSION,
) -> frozenset[str]:
    return load_distinctiveness().pair_generic(name_a, name_b, goods_codes,
                                               weak_run_version=weak_run_version)


def combined_weak_run(
    name_a: str, name_b: str, goods_codes: Iterable[str] | None = None, *,
    version: int = DEFAULT_WEAK_RUN_VERSION,
) -> tuple[str, ...]:
    return load_distinctiveness().combined_weak_run(name_a, name_b, goods_codes, version=version)


def split_company_forms(name: str) -> str:
    """붙여 쓴 한글 회사 형태를 낱말로 뗀 이름(v1.4.13 company_form_split 과 같은 분리) — 엔진이
    후보 풀·유명 상표 확인에 넘길 때(v1.4.14 company_form_pools)."""
    return _split_company_forms(name or "")


def _split_company_forms(name: str) -> str:
    """붙여 쓴 한글 회사 형태를 낱말로 뗀다(마크렌즈주식회사 → 마크렌즈 주식회사, 주식회사마크렌즈 →
    주식회사 마크렌즈). 회사 형태만으로 된 낱말은 그대로."""

    def _split(match: re.Match) -> str:
        run = match.group(0)
        for form in COMPANY_FORMS_HANGUL:
            if run.endswith(form):
                return f"{run[:-len(form)]} {form}"
            if run.startswith(form):
                return f"{form} {run[len(form):]}"
        return run

    return _COMPANY_RUN.sub(_split, name)


def split_goods_suffix(name: str) -> str:
    """고시 단일 명칭 접미 분리(블루커피 → 블루 커피). 기본 모델 사용."""
    return load_distinctiveness().split_goods_suffix(name)
