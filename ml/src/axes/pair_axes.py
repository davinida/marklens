"""쌍별 축 계산 — 서비스(backend/src/core/multi_search.py, API 계약 v2 §2-2)와 학습 특징
(ml/scripts/pairs_features.py::name_axes)이 **같은 식**으로 X1·X2 철자·X3·X4 와 요부(식별력) 정보를
내도록 한 곳에 둔다(계약 v2 §6 E-2).

식(통합 모델 설계 §4-3·식별력 설계 §2 축 연결):
    1. 이름 정리: NFKC·공백 정리 → 고시 단일 명칭 접미 분리(`Distinctiveness.split_goods_suffix`,
    E-3:
       블루커피 → 블루 커피). X1·X2 철자·X3·요부 판정이 모두 이 분리된 이름을 받는다.
    2. 제외 토큰 = `pair_generic(a, b, goods)` — 양쪽의 약한 토큰 합집합(요부 없는 이름은 넘기지
    않음,
       결합 규칙 v0.2·v0.3 이 요부로 되돌린 토큰 제외). goods 는 양쪽 유사군의 합집합(1호 보통명칭은
       상품에 상대적 — 학습도 `goods_codes_this ∪ goods_codes_prior`).
    3. x1 = phonetic_similarity(a, b, extra_generic=제외), x2_text = orthographic_similarity(…),
       x3 = semantic_similarity(…), x4 = goods_similarity(goods_a, goods_b).
    4. 게이트(결측): has_pronunciation·has_spelling·has_meaning 은 학습과 같이 제외 토큰 없이 양쪽
    다
       True 여야 값이 있고, 아니면 None. 모델 입력(`model_features`)은 학습 CSV 와 같은 수치를 쓴다
       —
       x1·x2_text 는 게이트와 무관한 원 값(게이트 꺼짐이면 함수가 0.0), x3 는 원 값 +
       has_meaning_both
       플래그(risk_model.design_values 가 결측 처리), x4 는 양쁙 코드가 있을 때만.
    5. 철자 버전(2026-11-20): x2_text 는 `spelling_version`(기본 1) 정의로 계산한다 — 서비스는 통합
       모델 JSON 이 요구하는 버전(`risk_model.spelling_version`)을 넘기고, `model_features` 가 그
       버전을 `x2_text_version` 으로 실어 런타임이 모델과 맞는지 검사한다(x2_ortho 모듈 설명).
    7. 유명 표기의 조각(2026-11-29, v1.4.11 famous_piece_generic): 한쪽 이름의 유명 예외 낱말
       (v1.4.10 부터 쪼개지 않는 꼴)의 v1.4.9 조각이 이 쌍의 약한 낱말로 다른 이름에도 있으면, 이
       쌍에서만 그 낱말을 조각으로 나눠 견준다(`Distinctiveness.pair_names` — v1.4.9 와 같은 비교).
    6. 관념 점수 방식(2026-11-29, v1.4.8): `x3_scorer` — labse 는 x3_pieces(LaBSE + 결함 둘 수정 +
       후보 이름 조각 비교, 관념 후보 풀·뜻 유사 목록과 같은 점수), minilm(기본)은 v1.4.7 그대로
       (semantic_similarity). 서비스는 설정 MARKLENS_X3_SCORER(기본 labse)를 넘기고, 서비스를
       거치지 않는 학습 특징·분석 스크립트는 기본 minilm 그대로다. 판정(has_meaning_both)은 두
       방식이 같다.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Iterable

from .. import rules
from . import x3_pieces
from . import x3_semantic as x3
from .distinctiveness import DEFAULT_WEAK_RUN_VERSION, Distinctiveness, query_goods
from .x1_phonetic import (
    VARIANT_INNER_CONTAIN,
    VARIANT_SWAPPED_ORDER,
    has_pronunciation,
    phonetic_similarity,
)
from .x2_ortho import DEFAULT_SPELLING_VERSION, has_spelling, orthographic_similarity
from .x4_goods import goods_similarity, has_goods

__all__ = ["RemovedToken", "PairAxes", "clean_input_name", "clean_name", "compare_name",
           "compare_rules",
           "compute_pair_axes", "fold_confusables", "join_single_syllables", "normalize_codes",
           "x1_variants"]

_SPACES = re.compile(r"\s+")
# 이름 속 제어 문자(유니코드 Cc — U+0000–U+001F·U+007F–U+009F, 2026-12-01 견고성 점검
# G-1): 터미널 색 같은 ANSI 제어 시퀀스(ESC [ 매개 0x30–0x3F* 중간 0x20–0x2F* 끝 글자
# 0x40–0x7E)는 통째로 지우고, 탭·줄 바꿈(U+0009–U+000D·U+0085)은 공백으로, 나머지 제어
# 문자는 지운다. 코드 포인트로 적는다(프런트 markName.ts 와 같은 집합)
_ANSI_CSI = re.compile(re.escape(chr(0x1B)) + r"\[[0-?]*[ -/]*[@-~]")
_CONTROL_AS_SPACE = frozenset(map(chr, (*range(0x09, 0x0E), 0x85)))
# (v1.4.14 latin_confusables — 한계 정리 M-19 ①, 견고성 점검 R-P2-9) 라틴 글자와 모양이 같은
# 키릴·그리스 글자 → 라틴(작은 표, 코드 포인트로 — 소스에서 라틴과 구별되게). 측정 전에 고정.
_CONFUSABLE_POINTS: dict[int, str] = {
    # 키릴 대문자(라틴 A B E K M H O P C T X Y S I J 와 모양이 같은 것)
    0x0410: "A", 0x0412: "B", 0x0415: "E", 0x041A: "K", 0x041C: "M", 0x041D: "H", 0x041E: "O",
    0x0420: "P", 0x0421: "C", 0x0422: "T", 0x0425: "X", 0x0423: "Y", 0x0405: "S", 0x0406: "I",
    0x0408: "J",
    # 키릴 소문자(라틴 a e o p c y x s i j h d l 과 모양이 같은 것)
    0x0430: "a", 0x0435: "e", 0x043E: "o", 0x0440: "p", 0x0441: "c", 0x0443: "y", 0x0445: "x",
    0x0455: "s", 0x0456: "i", 0x0458: "j", 0x04BB: "h", 0x0501: "d", 0x04CF: "l",
    # 그리스 대문자(라틴 A B E Z H I K M N O P T Y X 와 모양이 같은 것)·소문자 오미크론(o)
    0x0391: "A", 0x0392: "B", 0x0395: "E", 0x0396: "Z", 0x0397: "H", 0x0399: "I", 0x039A: "K",
    0x039C: "M", 0x039D: "N", 0x039F: "O", 0x03A1: "P", 0x03A4: "T", 0x03A5: "Y", 0x03A7: "X",
    0x03BF: "o",
}
_CONFUSABLE_TABLE = str.maketrans(_CONFUSABLE_POINTS)
_CONFUSABLE_CHARS = frozenset(map(chr, _CONFUSABLE_POINTS))


def clean_input_name(name: object) -> str:
    """입력 상표명의 공통 정리 — 보이지 않는 서식 문자(유니코드 Cf: 폭 없는 공백·폭 없는 (비)결합자·
    낱말 결합자·BOM·부드러운 붙임표·양방향 제어 문자 등)를 지우고, 제어 문자(Cc)는 ANSI 제어
    시퀀스를 통째로 지운 뒤 탭·줄 바꿈은 공백으로·나머지는 지우고(2026-12-01 G-1), NFC 로 맞춘
    뒤 앞뒤 공백을 뗀다(계약 v2 §1 `name`, 견고성 점검 R-P1-6). API(검색·상표명 확인·발음·관념)와
    엔진(clean_name)이 같이 쓴다. 호환 문자·대소문자는 바꾸지 않는다 — 상표명 확인은 이 결과를
    KIPRIS 에 그대로 묻는다."""
    text = "" if name is None else str(name)
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Cf")
    text = _ANSI_CSI.sub("", text)
    text = "".join(" " if ch in _CONTROL_AS_SPACE else ch for ch in text
                   if ch in _CONTROL_AS_SPACE or unicodedata.category(ch) != "Cc")
    return unicodedata.normalize("NFC", text).strip()


def clean_name(name: object) -> str:
    """상표명 정리 — clean_input_name(서식 문자 제거·NFC) 뒤 NFKC 정규화 + 연속 공백 하나로 + 앞뒤
    공백 제거(계약 §1 `name` 처리). 토큰화·대소문자는 축 함수의 normalize_name 에 맡긴다."""
    text = unicodedata.normalize("NFKC", clean_input_name(name))
    return _SPACES.sub(" ", text).strip()


def fold_confusables(text: str) -> str:
    """(v1.4.14 latin_confusables) 낱말(공백 단위)에 ASCII 라틴 글자가 하나 이상 있고 표의
    키릴·그리스 닮은 글자가 섞여 있으면 그 글자를 라틴으로(STARBUCKS 의 A 자리에 키릴 A(U+0410)
    를 넣은 이름 → STARBUCKS). 모두 키릴인
    낱말은 그대로(다른 문자 체계의 이름)."""
    if not any(ch in _CONFUSABLE_CHARS for ch in text):
        return text
    words = text.split(" ")
    for index, word in enumerate(words):
        if (any(ch in _CONFUSABLE_CHARS for ch in word)
                and any(ch.isascii() and ch.isalpha() for ch in word)):
            words[index] = word.translate(_CONFUSABLE_TABLE)
    return " ".join(words)


def _single_syllable(word: str) -> bool:
    return len(word) == 1 and 0xAC00 <= ord(word) <= 0xD7A3


def join_single_syllables(text: str) -> str:
    """(v1.4.14 syllable_join) 한글 한 음절만으로 된 낱말이 둘 이상 이어진 구간을 붙인다
    ("블 루 커 피" → "블루커피", "참 블 루" → "참블루"). 한글 밖 글자·두 음절 이상 낱말은 그대로."""
    words = text.split(" ")
    out: list[str] = []
    run: list[str] = []
    for word in [*words, ""]:
        if word and _single_syllable(word):
            run.append(word)
            continue
        if len(run) >= 2:
            out.append("".join(run))
        else:
            out.extend(run)
        run = []
        if word:
            out.append(word)
    return " ".join(out)


def compare_name(name: object) -> str:
    """비교에 쓰는 이름 — clean_name 뒤 엔진 규칙(v1.4.14)의 비교용 정규화: 닮은 글자를
    라틴으로(latin_confusables), 한 음절 낱말이 이어진 구간을 붙임(syllable_join). 축·후보 풀·관념
    캐시·학습 특징이 쓰고, 입력 원문·화면 표시(후보 이름 — 엔진은 clean_name 의 결과를 보인다)는
    그대로다. 항목이 꺼져 있으면 clean_name 과 같다."""
    return compare_rules(clean_name(name))


def compare_rules(text: str) -> str:
    """compare_name 의 규칙 부분만(이미 다듬은 이름에) — 켜진 항목이 없으면 그대로. 학습 특징
    (pairs_features)은 이름을 다듬지 않고 이것만 적용한다(항목을 끄면 예전 특징과 같게)."""
    if text and rules.enabled("latin_confusables"):
        text = fold_confusables(text)
    if text and rules.enabled("syllable_join"):
        text = join_single_syllables(text)
    return text


def x1_variants() -> frozenset[str]:
    """엔진 규칙(v1.4.14)이 켠 X1 변형 — x1_phonetic.VARIANTS 의 이름."""
    pairs = (("x1_inner_contain", VARIANT_INNER_CONTAIN),
             ("x1_swapped_order", VARIANT_SWAPPED_ORDER))
    return frozenset(variant for item, variant in pairs if rules.enabled(item))


def normalize_codes(codes: Iterable[str] | str | None) -> frozenset[str]:
    """유사군 코드 집합 정리(공백 제거·대문자, 빈 값 제외) — x4_goods 와 같은 규칙."""
    if codes is None:
        return frozenset()
    if isinstance(codes, str):
        codes = [codes]
    return frozenset(c.strip().upper() for c in codes if isinstance(c, str) and c.strip())


@dataclass(frozen=True)
class RemovedToken:
    token: str
    reason: str  # judge().reasons 를 "·" 로 이은 문자열
    side: str  # "query" | "candidate" | "both"


@dataclass(frozen=True)
class PairAxes:
    name_a: str  # 접미 분리까지 적용해 실제로 비교한 이름
    name_b: str
    x1: float | None  # 게이트 적용 표시값(계약 axes.*) — 결측이면 None
    x2_text: float | None
    x3: float | None
    x4: float | None
    x1_raw: float  # 게이트와 무관한 함수 값(학습 CSV x1_d 와 같은 수치)
    x2_text_raw: float
    x3_raw: float
    has_pronunciation_both: bool
    has_spelling_both: bool
    has_meaning_both: bool
    has_goods_both: bool
    has_distinctive_a: bool
    has_distinctive_b: bool
    query_tokens: tuple[str, ...]  # 요부 후보(점수 ≥ θ, 이름 순서)
    candidate_tokens: tuple[str, ...]
    removed: tuple[RemovedToken, ...]
    generic: frozenset[str]
    spelling_version: int = DEFAULT_SPELLING_VERSION  # x2_text 를 계산한 철자 정의 버전

    def model_features(self, *, x2_img: float | None, mark_type: str) -> dict:
        """risk_model.risk_score 입력 — 계수 JSON 입력 정의(x1_d·x2_text_d·x2_whole·x3_d·x4·
        has_meaning_both·has_distinctive_part_a/b·mark_type)와 키 이름을 1:1 로 맞춘다.
        `x2_text_version` 은 x2_text_d 를 계산한 철자 버전(런타임이 모델이 요구하는 버전과 대조)."""
        return {
            "x1_d": self.x1_raw,
            "x2_text_d": self.x2_text_raw,
            "x2_text_version": self.spelling_version,
            "x2_whole": x2_img,
            "x3_d": self.x3_raw,
            "x4": self.x4,
            "has_meaning_both": self.has_meaning_both,
            "has_distinctive_part_a": self.has_distinctive_a,
            "has_distinctive_part_b": self.has_distinctive_b,
            "mark_type": mark_type,
        }


def _reason(model: Distinctiveness, token: str, goods: frozenset[str] | None) -> str:
    return "·".join(model.judge(token, goods).reasons)


def compute_pair_axes(
    name_a: str,
    name_b: str,
    *,
    model: Distinctiveness,
    goods_a: Iterable[str] | str | None = None,
    goods_b: Iterable[str] | str | None = None,
    x3_enabled: bool = True,
    spelling_version: int = DEFAULT_SPELLING_VERSION,
    weak_run_version: int = DEFAULT_WEAK_RUN_VERSION,
    x3_scorer: str = x3.SCORER_MINILM,
) -> PairAxes:
    """질의 이름 A 와 후보 이름 B 의 축 점수·요부 정보. 이름이 비면 호출하지 않는다(엔진이 결측
    처리).

    x3_enabled=False(MARKLENS_X3_ENABLED=0)면 x3 는 None·has_meaning_both False 로 두어 모델이
    관념을
    결측으로 본다. spelling_version 은 x2_text 의 철자 정의(기본 1 — v1.3·v1.4 와 지금 서비스).
    weak_run_version 은 식별력 결합 규칙의 약한 토큰열 정의(기본 2 = v0.4 붙어 있는 구간만,
    1 = v0.2–v0.3 부분열 — 서비스는 통합 모델 JSON 의 weak_run.version,
    `risk_model.weak_run_version`). x3_scorer 는 관념 점수 방식(labse·minilm — 모듈 설명 6).
    낱말 판정은 쌍의 업종(A ∪ B)으로 하되, v1.4.13 general_retail_specific 의 "질의에 그 업종의
    판매업 유사군이 따로 있는가"는 질의 A 의 유사군만으로 본다(query_goods).
    """
    with query_goods(normalize_codes(goods_a)):
        return _compute_pair_axes(name_a, name_b, model=model, goods_a=goods_a, goods_b=goods_b,
                                  x3_enabled=x3_enabled, spelling_version=spelling_version,
                                  weak_run_version=weak_run_version, x3_scorer=x3_scorer)


def _compute_pair_axes(
    name_a: str,
    name_b: str,
    *,
    model: Distinctiveness,
    goods_a: Iterable[str] | str | None,
    goods_b: Iterable[str] | str | None,
    x3_enabled: bool,
    spelling_version: int,
    weak_run_version: int,
    x3_scorer: str,
) -> PairAxes:
    a = model.split_goods_suffix(compare_name(name_a))
    b = model.split_goods_suffix(compare_name(name_b))
    codes_a, codes_b = normalize_codes(goods_a), normalize_codes(goods_b)
    goods = (codes_a | codes_b) or None
    # 유명 표기의 v1.4.9 조각이 이 쌍의 공통 약한 낱말이면 이 쌍에서만 조각으로 견준다(v1.4.11
    # famous_piece_generic — 엽기떡볶이 ↔ … 떡볶이; 그 밖의 쌍은 이름 그대로, 항목이 꺼져 있으면 늘)
    a, b = model.pair_names(a, b, goods)
    generic = model.pair_generic(a, b, goods, weak_run_version=weak_run_version)

    x1_raw = phonetic_similarity(a, b, extra_generic=generic, variants=x1_variants())
    # 짧은 낱말 규칙(v1.4.10 — ml/src/rules.py short_spelling, 되돌리기 MARKLENS_RULES=v1.4.9)
    x2_raw = orthographic_similarity(a, b, extra_generic=generic, version=spelling_version,
                                     short_near=rules.enabled("short_spelling"))
    pron_both = has_pronunciation(a) and has_pronunciation(b)
    spell_both = has_spelling(a) and has_spelling(b)
    if x3_enabled:
        meaning_both = x3.has_meaning(a) and x3.has_meaning(b)
        if x3_scorer == x3.SCORER_LABSE:
            value = x3_pieces.score(a, b, generic, x3_pieces.pieces_for(b, model),
                                    same_weak_cap=rules.enabled("x3_same_weak_cap"))
            x3_raw = 0.0 if value is None else value
        else:
            x3_raw = x3.semantic_similarity(a, b, extra_generic=generic)
    else:
        meaning_both, x3_raw = False, 0.0
    goods_both = has_goods(codes_a) and has_goods(codes_b)
    x4 = goods_similarity(codes_a, codes_b) if goods_both else None

    weak_a = model.weak_tokens(a, goods)
    weak_b = model.weak_tokens(b, goods)
    removed: list[RemovedToken] = []
    seen: set[str] = set()
    for token in [j.token for j in model.judge_name(a, goods)] + [
        j.token for j in model.judge_name(b, goods)
    ]:
        if token in generic and token not in seen:
            seen.add(token)
            side = "both" if token in weak_a and token in weak_b else (
                "query" if token in weak_a else "candidate"
            )
            removed.append(RemovedToken(token, _reason(model, token, goods), side))

    return PairAxes(
        name_a=a,
        name_b=b,
        x1=round(x1_raw, 4) if pron_both else None,
        x2_text=round(x2_raw, 4) if spell_both else None,
        x3=round(x3_raw, 4) if meaning_both else None,
        x4=round(x4, 4) if x4 is not None else None,
        x1_raw=x1_raw,
        x2_text_raw=x2_raw,
        x3_raw=x3_raw,
        has_pronunciation_both=pron_both,
        has_spelling_both=spell_both,
        has_meaning_both=meaning_both,
        has_goods_both=goods_both,
        has_distinctive_a=model.has_distinctive_part(a, goods),
        has_distinctive_b=model.has_distinctive_part(b, goods),
        query_tokens=tuple(token for token, _ in model.salient_tokens(a, goods)),
        candidate_tokens=tuple(token for token, _ in model.salient_tokens(b, goods)),
        removed=tuple(removed),
        generic=generic,
        spelling_version=spelling_version,
    )
