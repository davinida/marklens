"""X3 관념(의미) 유사도 축 — 두 상표명이 같은 뜻으로 읽히는지를 다국어 임베딩 코사인으로 잰다.

규약(docs/MarkLens_작업가이드_ML.md §공통-2): 입력은 상표명 문자열 2개, 출력은 0.0~1.0 float
(높을수록 유사). 순수 함수·대칭·결정적이며 어떤 입력 문자열에도 예외를 던지지 않는다(결과
메모이즈만). 모델은 첫 호출 때 지연 로드해 프로세스에 캐시하고, 이름별 임베딩은 lru_cache 로
재사용한다. torch·sentence_transformers 는 모델을 만드는 함수 안에서만 import 한다.

판례 → 구현
    관념 유사: 두 표장이 지니는 의미·내용이 같거나 비슷해 수요자가 같은 뜻으로 인식하는 경우.
    한글·영문처럼 표기가 달라도 뜻이 같으면 관념이 유사하다(왕/KING, 사과/APPLE). 외관·호칭·관념
    중 하나만 유사해도 거래 실정상 출처 오인·혼동 우려가 있으면 유사 상표로 본다.
        → X1 과 같은 요부관찰 정규화(normalize_name: 회사 형태·부가어·기능어·extra_generic 제거)로
          표기를 다듬고, 토큰을 공백으로 이어 다국어 임베딩 코사인을 잰다. 발음(G2P)은 쓰지 않는다.
    조어(造語)·기호·도형은 특정한 관념이 없어 관념 대비 자체가 성립하지 않는다(호칭·외관으로만
    판단).
        → 관념 게이트 has_meaning: 정규화 토큰 중 하나라도 실제 단어(wordfreq 빈도표에 있는
          한국어 단어 zipf ≥ ZIPF_MIN_KO, 영어 단어 zipf ≥ ZIPF_MIN_EN)여야 계산한다. 아니면 0.0 —
          유사도 0 이 아니라 **결측**이므로 통합 모델은 has_meaning 으로 먼저 거른다.

점수
    임베딩 코사인은 무관한 이름끼리도 0 이 아니라 모델마다 다른 바닥값 근처에 모인다. DB 상표명
    (has_meaning True) 무작위 200쌍의 코사인 평균을 기준선 c₀ 로 재 두고(BASELINES, 모델별 실측)
    score = clip((cos − c₀) / (1 − c₀), 0, 1) 로 다시 맞춘다. 정규화 텍스트가 같으면 1.0.

게이트 판정 방식(2026-09-30 실측 근거)
    wordfreq.zipf_frequency 는 한국어 입력을 MeCab 으로 형태소 분리한 뒤 합산하므로 조어도 높은
    값이 나온다(스타벅스 3.94 = 스타+벅스, 엘쏘 4.45 = 엘+쏘). 그래서 토큰을 통째로 빈도표에서
    찾는다(get_frequency_dict, zipf = log10(빈도) + 9 — 단일 단어에서는 zipf_frequency 와 같은 값).
    사전에 있는 브랜드(카카오 = cacao, 애플)는 관념이 있는 단어로 보고 비교 대상에 넣는다.
    붙여쓴 합성어 폴백(v1.1, 설계 문서 §2 결정표의 V2b + 4.0): 한국어 토큰이 표제어가 아니면 모든
    분할점에서 두 부분으로 나눠 양쪽이 각각 2음절 이상이고 표제어 zipf ≥ COMPOUND_MIN_ZIPF 이면
    단어로 본다(푸른하늘 → 푸른 하늘). 왼쪽이 관형형이면(검은·행복한) 어미를 뗀 어간(검·행복)으로
    조회하고, 그런 관형형 뒤에는 1음절 명사도 허용한다(행복한집 → 행복한 집). 임베딩 텍스트는
    띄어 쓴 형태를 쓰고 세 부분 이상은 나누지 않는다. 스타벅스(스타 5.19·벅스 3.97)는 4.0 미만이라
    조어로 남는다.
    짧은 조각 배제(v1.3, 2026-09-30 서비스 실측 반영): 영문 토큰은 EN_MIN_LETTERS(3)자 이상일 때만
    단어로 보고(T·e·LG 제외), 한국어 1음절 토큰은 KO_SINGLE_SYLLABLE_NOUNS 에 있을 때만 단어로 본다
    (빈도표의 1음절 조각 유·재 배제, 왕·별·달은 인정).

알려진 한계(v1): 상위개념(과일/사과)·연상(별/커피)·다의어(사과 = apple/apology)는 임베딩이 구분하지
못하거나 과대평가한다. 영어 빈도표에는 자주 쓰이는 브랜드명도 있어(starbucks 3.77, samsung 4.12)
영문 브랜드는 게이트를 통과할 수 있다. 빈도표에 없는 낱말·신조어·부분이 zipf 4.0 미만인 합성어
(카카오프렌즈: 프렌즈 3.88)·목록에 없는 1음절 명사(잔·탑)·2자 이하 영문(dr·bb)은 결측이 된다.
모델을 내려받지 못하는 환경에서는 첫 계산에서 RuntimeError 가 난다(입력 오류가 아니라 환경 오류).
"""

from __future__ import annotations

import functools
import hashlib
import logging
import math
import os
import threading
from collections import OrderedDict
from typing import Final, Protocol

import numpy as np
from wordfreq import get_frequency_dict

from .x1_phonetic import normalize_name

__all__ = ["semantic_similarity", "has_meaning"]

logger = logging.getLogger(__name__)

# =====================================================================================
# 설계 상수 (검토·조정 대상)
# =====================================================================================

# 관념 게이트 임계값(zipf: log10(단어 빈도 per 10^9)). 한국어 빈도표는 zipf 3.01 이상만 수록된
# small 목록이라 2.5 는 사실상 "표에 있는가"이고, 영어(large, 최소 1.01)는 백만 단어당 1회 이상.
ZIPF_MIN_KO: Final = 2.5
ZIPF_MIN_EN: Final = 3.0

# 붙여쓴 합성어 폴백(v1.1, 2026-09-30 결정 — 설계 문서 §2 결정표의 V2b + 4.0): 한국어 토큰이
# 표제어가 아니면 두 부분으로 나눠 양쪽이 각각 COMPOUND_MIN_SYLLABLES 음절 이상이고 표제어 zipf ≥
# COMPOUND_MIN_ZIPF 이면 단어로 본다. 왼쪽이 관형형이면 어간으로 조회하고 그 뒤에는 1음절 명사도
# 허용한다.
COMPOUND_MIN_ZIPF: Final = 4.0
COMPOUND_MIN_SYLLABLES: Final = 2
# 영문 토큰은 이 글자 수 이상일 때만 단어로 본다 — 빈도표에 있는 낱글자·두 글자 조각(t 5.2, e, lg)이
# 게이트를 통과해 무관한 후보를 만드는 것을 막는다(2026-09-30 서비스 실측: 현대 → T 0.574).
EN_MIN_LETTERS: Final = 3
# 한국어 1음절 토큰은 이 목록에 있을 때만 단어로 본다. 빈도표의 1음절 조각(유 4.7·재 4.9 같은 어미·
# 접사·한자어 조각)을 배제하는 목적이며, 관념이 뚜렷한 우리말 명사만 담는다(2026-09-30 결정, 62개).
KO_SINGLE_SYLLABLE_NOUNS: Final[frozenset[str]] = frozenset(
    "왕 별 달 꽃 해 산 강 물 불 눈 비 집 섬 숲 땅 돌 흙 금 은 옥 곰 소 말 개 새 벌 배 "
    "콩 쌀 밥 빵 떡 술 차 꿀 잎 씨 옷 신 손 발 길 꿈 빛 봄 밤 낮 몸 약 책 글 힘 맛 "
    "멋 뼈 피 잠 춤 용 학 문 종".split()
)
# 관형형 어미(마지막 음절). 검은 → 검, 행복한 → 행복 처럼 어미를 뗀 어간을 조회한다.
ADNOMINAL_ENDINGS: Final = frozenset("은는한운인된을할")
# 받침 ㄴ·ㄹ 로 끝나는 관형형(푸른 → 푸르)은 받침을 떼어 본다. 한글 음절 코드의 종성 번호.
_JONG_N: Final = 4
_JONG_L: Final = 8
_HANGUL_BASE: Final = 0xAC00
_HANGUL_COUNT: Final = 11172
_JONG_COUNT: Final = 28

ENV_MODEL: Final = "MARKLENS_X3_MODEL"  # sentence-transformers 모델 이름으로 교체
ENV_FAKE: Final = "MARKLENS_FAKE_ML"  # 값이 있으면 가짜 임베더(테스트·CI, 모델 다운로드 없음)

# 벤치마크(ml/scripts/x3_benchmark.py, 2026-09-30)로 선정한 모델 — v1.4.7 까지 서비스의 관념
# 모델이고, 지금은 이 라이브러리의 기본값(서비스를 거치지 않는 학습 특징·분석 스크립트)과 서비스의
# 되돌리기 설정(MARKLENS_X3_SCORER=minilm)이 쓴다.
DEFAULT_MODEL: Final = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
# 서비스 기본(v1.4.8, 관념 점수 방식 3차 비교 — docs/MarkLens_관념축_점수방식_비교.md §11). 처음
# 쓸 때 HuggingFace 캐시로 내려받는다(약 1.9GB).
LABSE_MODEL: Final = "sentence-transformers/LaBSE"

# 서비스의 관념 점수 방식(backend 설정 MARKLENS_X3_SCORER → pair_axes.compute_pair_axes 의
# x3_scorer).
#   labse  — v1.4.8: LaBSE + 결함 둘 수정 + DB 이름 조각 비교(x3_pieces), 기준선 0.1753
#   minilm — v1.4.7 그대로(되돌리기): 쌍의 약한 낱말을 뺀 글자(semantic_similarity) — 모델은
#            configured_model()(MARKLENS_X3_MODEL, 없으면 MiniLM), 기준선 0.3313
SCORER_LABSE: Final = "labse"
SCORER_MINILM: Final = "minilm"
SCORERS: Final = (SCORER_LABSE, SCORER_MINILM)

# 모델별 기준선 c₀ — DB 상표명 중 has_meaning True 이름에서 무작위 200쌍(seed 0)의 코사인 평균.
# 표에 없는 모델은 0.0(원 코사인)으로 계산하고 경고를 남긴다. MiniLM·e5 는 2026-09-30(DB 577건),
# LaBSE 는 2026-11-29 지금 DB 에서 같은 절차로 다시 잰 값(관념 점수 방식 비교 — 9월 값 0.2049 는
# 그때 DB 의 이름으로 잰 것)으로 고정한다. 서비스는 기동할 때 다시 재지 않는다.
BASELINES: Final[dict[str, float]] = {
    "intfloat/multilingual-e5-base": 0.7716,
    "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2": 0.3313,
    LABSE_MODEL: 0.1753,
}

# 모델이 요구하는 입력 접두어. e5 계열은 대칭 과제(유사도)에 양쪽 모두 "query: " 를 붙인다.
MODEL_PREFIX: Final[dict[str, str]] = {"intfloat/multilingual-e5-base": "query: "}

FAKE_DIM: Final = 256  # 가짜 임베더 차원(문자 3-gram 해시)
FAKE_BASELINE: Final = 0.0
EMBED_CACHE_SIZE: Final = 4096  # DB 1,100건이 모두 들어가는 크기
ENCODE_BATCH_SIZE: Final = 32

_HANGUL_RANGES: Final = ((0xAC00, 0xD7A3), (0x3131, 0x318E), (0x1100, 0x11FF))


# =====================================================================================
# 1. 관념 게이트 — 정규화 토큰이 실제 단어인가
# =====================================================================================


def _language(token: str) -> str | None:
    """토큰의 빈도표 언어: 한글이면 ko, 영문 소문자면 en, 숫자 등은 None(단어가 아님)."""
    if not token:
        return None
    code = ord(token[0])
    if any(low <= code <= high for low, high in _HANGUL_RANGES):
        return "ko"
    if "a" <= token[0] <= "z":
        return "en"
    return None


@functools.lru_cache(maxsize=4)
def _frequency_table(lang: str) -> dict[str, float]:
    return get_frequency_dict(lang)


def token_zipf(token: str) -> float:
    """토큰을 통째로 빈도표에서 찾은 zipf 값(없으면 0.0). 보고·디버깅용."""
    lang = _language(token)
    if lang is None:
        return 0.0
    frequency = _frequency_table(lang).get(token, 0.0)
    return math.log10(frequency) + 9.0 if frequency > 0 else 0.0


def _stem_zipf(part: str) -> float:
    """관형형 어미를 뗀 어간의 표제어 zipf(후보 중 최댓값). 관형형 꼴이 아니면 0.0.

    후보: 마지막 음절이 ADNOMINAL_ENDINGS 면 그 음절을 뗀 것(검은 → 검, 행복한 → 행복),
    마지막 음절의 받침이 ㄴ·ㄹ 이면 받침을 뗀 것(푸른 → 푸르).
    """
    if not part:
        return 0.0
    last = part[-1]
    candidates: list[str] = []
    if last in ADNOMINAL_ENDINGS and len(part) > 1:
        candidates.append(part[:-1])
    code = ord(last) - _HANGUL_BASE
    if 0 <= code < _HANGUL_COUNT and code % _JONG_COUNT in (_JONG_N, _JONG_L):
        candidates.append(part[:-1] + chr(_HANGUL_BASE + code - code % _JONG_COUNT))
    return max((token_zipf(candidate) for candidate in candidates), default=0.0)


def _left_zipf(left: str) -> float:
    """합성어 왼쪽 부분의 zipf: 표제어면 그 값, 아니면 관형형 어간의 값."""
    zipf = token_zipf(left)
    if zipf >= COMPOUND_MIN_ZIPF:
        return zipf
    stem = _stem_zipf(left)
    return stem if stem >= COMPOUND_MIN_ZIPF else zipf


@functools.lru_cache(maxsize=EMBED_CACHE_SIZE)
def _compound_split(token: str) -> tuple[str, str] | None:
    """표제어가 아닌 한국어 토큰을 두 부분으로 나눈다(합성어 폴백). 못 나누면 None.

    1) 모든 분할점에서 양쪽이 각각 COMPOUND_MIN_SYLLABLES 음절 이상이고 zipf(왼쪽은 관형형이면
       어간) ≥ COMPOUND_MIN_ZIPF 인 분할 중 두 부분 zipf 의 최솟값이 가장 큰 것(같으면 앞쪽).
    2) 없으면 관형형(표제어가 아니고 어간이 표제어) + 1음절 이상 명사 분할 중 첫 번째.
    세 부분 이상으로는 나누지 않는다.
    """
    if _language(token) != "ko" or len(token) < COMPOUND_MIN_SYLLABLES + 1:
        return None
    if token_zipf(token) >= ZIPF_MIN_KO:  # 표제어면 나누지 않는다
        return None
    best: tuple[str, str] | None = None
    best_score = 0.0
    for cut in range(COMPOUND_MIN_SYLLABLES, len(token) - COMPOUND_MIN_SYLLABLES + 1):
        left, right = token[:cut], token[cut:]
        score = min(_left_zipf(left), token_zipf(right))
        if score >= COMPOUND_MIN_ZIPF and score > best_score:
            best, best_score = (left, right), score
    if best is not None:
        return best
    for cut in range(COMPOUND_MIN_SYLLABLES, len(token)):
        left, right = token[:cut], token[cut:]
        if (
            token_zipf(left) < COMPOUND_MIN_ZIPF
            and _stem_zipf(left) >= COMPOUND_MIN_ZIPF
            and token_zipf(right) >= COMPOUND_MIN_ZIPF
        ):
            return left, right
    return None


def _is_word(token: str) -> bool:
    lang = _language(token)
    if lang is None:
        return False
    if lang == "en":
        return len(token) >= EN_MIN_LETTERS and token_zipf(token) >= ZIPF_MIN_EN
    if len(token) == 1:  # 1음절은 빈도와 무관하게 명사 목록으로만 판정
        return token in KO_SINGLE_SYLLABLE_NOUNS
    return token_zipf(token) >= ZIPF_MIN_KO or _compound_split(token) is not None


def _expand_token(token: str) -> str:
    """임베딩용 표기: 합성어 폴백으로 나뉜 토큰은 띄어 쓴 형태(푸른하늘 → "푸른 하늘")."""
    parts = _compound_split(token)
    return f"{parts[0]} {parts[1]}" if parts else token


def has_meaning(name: str, *, extra_generic: frozenset[str] = frozenset()) -> bool:
    """정규화 토큰 중 하나라도 실제 단어이면 True. False 인 상표(조어·기호만·한자만·도형)는 X3 를
    결측 처리하고 다른 축만으로 판단한다(X1 의 has_pronunciation 과 같은 역할).

    Args:
        name: 상표명 문자열.
        extra_generic: 상품 의존 보통명칭 집합. 제거된 토큰은 판정에서 빠진다("카페 봄" → 봄).
    """
    tokens = normalize_name(name, extra_generic=frozenset(extra_generic))
    return any(_is_word(token) for token in tokens)


# =====================================================================================
# 2. 임베더 — 실제 모델(지연 로드)과 가짜 모델
# =====================================================================================


class Embedder(Protocol):
    name: str
    dim: int

    def embed_many(self, texts: list[str]) -> np.ndarray:
        """텍스트 목록 → (n, dim) float32 단위 벡터."""


class SentenceTransformerEmbedder:
    """sentence-transformers 모델 래퍼(CPU, 단위 벡터).

    처음 만들 때 모델을 내려받거나 HuggingFace 캐시에서 읽는다.
    """

    def __init__(self, name: str) -> None:
        try:
            from sentence_transformers import SentenceTransformer  # 무거운 import 는 여기서만
        except ImportError as exc:  # pragma: no cover - 설치 누락은 환경 오류
            raise RuntimeError("X3 관념 축에는 sentence-transformers 가 필요합니다") from exc
        self.name = name
        self.prefix = MODEL_PREFIX.get(name, "")
        try:
            self.model = SentenceTransformer(name, device="cpu")
        except Exception as exc:  # 모델 다운로드·캐시 실패 — 입력 오류가 아니라 환경 오류
            raise RuntimeError(f"X3 모델 {name} 을 불러오지 못했습니다: {exc}") from exc

    @property
    def dim(self) -> int:
        getter = getattr(self.model, "get_embedding_dimension", None)  # 6.x 이름, 구버전 폴백
        if getter is None:
            getter = self.model.get_sentence_embedding_dimension
        return int(getter() or 0)

    def embed_many(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        vectors = self.model.encode(
            [self.prefix + text for text in texts],
            batch_size=ENCODE_BATCH_SIZE,
            convert_to_numpy=True,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        return np.asarray(vectors, dtype=np.float32)


class FakeEmbedder:
    """MARKLENS_FAKE_ML 용 결정적 가짜 임베더 — 문자 3-gram 해시 단위 벡터.

    의미는 모르지만 규약(같은 텍스트 → 같은 벡터, 단위 벡터, 예외 없음)은 지켜서 불변식 테스트와
    CI 가 모델 다운로드 없이 돈다. 점수 자체는 의미가 없다.
    """

    name = "fake"
    dim = FAKE_DIM

    def embed_many(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, FAKE_DIM), dtype=np.float32)
        return np.stack([self._vector(text) for text in texts])

    @staticmethod
    def _vector(text: str) -> np.ndarray:
        vector = np.zeros(FAKE_DIM, dtype=np.float32)
        padded = f" {text} "
        for index in range(len(padded) - 2):
            digest = hashlib.blake2b(padded[index : index + 3].encode("utf-8"), digest_size=4)
            code = int.from_bytes(digest.digest(), "big")
            vector[(code >> 1) % FAKE_DIM] += 1.0 if code & 1 else -1.0
        norm = float(np.linalg.norm(vector))
        return vector / norm if norm else vector


def configured_model() -> str:
    """환경변수 MARKLENS_X3_MODEL 이 있으면 그 모델, 없으면 DEFAULT_MODEL. semantic_similarity·
    embed_text·embed_texts(되돌리기 방식 minilm 과 학습 특징)가 쓰는 모델이다 — v1.4.8 의 조각
    비교는 모델을 이름으로 지정한다(vectors·baseline_for)."""
    return os.environ.get(ENV_MODEL, "").strip() or DEFAULT_MODEL


def load_embedder(model_name: str | None = None) -> Embedder:
    """임베더를 새로 만든다(프로세스 캐시 없음). 벤치마크·사전 계산 스크립트용.

    MARKLENS_FAKE_ML 이 설정돼 있으면 model_name 과 무관하게 가짜 임베더를 돌려준다.
    """
    if os.environ.get(ENV_FAKE):
        return FakeEmbedder()
    return SentenceTransformerEmbedder(model_name or configured_model())


_embedder: Embedder | None = None


def _get_embedder() -> Embedder:
    global _embedder
    if _embedder is None:
        embedder = load_embedder()
        if not isinstance(embedder, FakeEmbedder) and embedder.name not in BASELINES:
            logger.warning(
                "X3 모델 %s 의 기준선 c₀ 가 없어 원 코사인을 그대로 씁니다", embedder.name
            )
        _embedder = embedder
    return _embedder


# embed_texts() 로 미리 계산한 벡터(서비스 기동용). _embed_cached 가 임베딩 전에 먼저 여기를 본다.
_precomputed: dict[str, np.ndarray] = {}


# 모델을 이름으로 지정하는 임베딩(v1.4.8 조각 비교 — x3_pieces). 위의 _embedder·_precomputed 와
# 따로 둔다: 서비스 기동 때 DB 글자를 미리 계산해 고정해 두고(pin_vectors — 지우지 않음), 요청에서
# 처음 보는 글자는 크기 제한이 있는 캐시에 둔다. 같은 글자는 한 프로세스에서 한 번만 임베딩된다.
VECTOR_CACHE_SIZE: Final = 5_000
_model_embedders: dict[str, Embedder] = {}
_pinned: dict[tuple[str, str], np.ndarray] = {}
_recent: OrderedDict[tuple[str, str], np.ndarray] = OrderedDict()
_vector_lock = threading.Lock()


def _reset_embedder() -> None:
    """테스트용: 캐시된 임베더와 임베딩을 비운다(환경변수를 바꾼 뒤 호출)."""
    global _embedder
    _embedder = None
    _precomputed.clear()
    _embed_cached.cache_clear()
    with _vector_lock:
        _model_embedders.clear()
        _pinned.clear()
        _recent.clear()


@functools.lru_cache(maxsize=EMBED_CACHE_SIZE)
def _embed_cached(text: str) -> np.ndarray:
    vector = _precomputed.get(text)
    if vector is None:
        vector = _get_embedder().embed_many([text])[0]
        vector.setflags(write=False)
    return vector


def embedder_for(model: str) -> Embedder:
    """그 모델의 임베더(프로세스에 하나, 지연 로드). MARKLENS_FAKE_ML 이면 가짜 임베더."""
    with _vector_lock:
        found = _model_embedders.get(model)
    if found is None:
        found = load_embedder(model)
        with _vector_lock:
            found = _model_embedders.setdefault(model, found)
    return found


def baseline_for(model: str) -> float:
    """그 모델의 기준선 c₀(BASELINES 고정값 — 기동 때 다시 재지 않는다). 가짜 임베더는 0.0, 표에
    없는 모델은 0.0(원 코사인)."""
    if os.environ.get(ENV_FAKE):
        return FAKE_BASELINE
    if model not in BASELINES:
        logger.warning("X3 모델 %s 의 기준선 c₀ 가 없어 원 코사인을 그대로 씁니다", model)
    return BASELINES.get(model, 0.0)


def pin_vectors(texts: list[str], model: str) -> int:
    """DB 글자를 한 배치로 임베딩해 고정해 둔다(서비스 기동·재게시 때). 새로 계산한 수."""
    with _vector_lock:
        missing = [text for text in dict.fromkeys(texts) if (model, text) not in _pinned]
    if missing:
        computed = embedder_for(model).embed_many(missing)
        with _vector_lock:
            for text, vector_ in zip(missing, computed):
                vector_.setflags(write=False)
                _pinned[(model, text)] = vector_
    return len(missing)


def unpin_vectors(model: str) -> None:
    """그 모델로 고정해 둔 DB 글자를 비운다(DB 가 바뀌어 다시 만들기 전)."""
    with _vector_lock:
        for key in [key for key in _pinned if key[0] == model]:
            del _pinned[key]


def vectors(texts: list[str], model: str) -> dict[str, np.ndarray]:
    """글자 목록 → 그 모델의 단위 벡터. 고정해 둔 것·이미 계산한 것은 그대로, 나머지는 한 배치로
    계산해 크기 제한이 있는 캐시에 넣는다."""
    out: dict[str, np.ndarray] = {}
    missing: list[str] = []
    with _vector_lock:
        for text in dict.fromkeys(texts):
            key = (model, text)
            found = _pinned.get(key)
            if found is None:
                found = _recent.get(key)
                if found is not None:
                    _recent.move_to_end(key)
            if found is None:
                missing.append(text)
            else:
                out[text] = found
    if missing:
        computed = embedder_for(model).embed_many(missing)
        with _vector_lock:
            for text, vector_ in zip(missing, computed):
                vector_.setflags(write=False)
                _recent[(model, text)] = vector_
                out[text] = vector_
            while len(_recent) > VECTOR_CACHE_SIZE:
                _recent.popitem(last=False)
    return out


def vector(text: str, model: str) -> np.ndarray:
    """글자 하나의 그 모델 단위 벡터(vectors 와 같은 캐시)."""
    return vectors([text], model)[text]


def embed_text(text: str) -> np.ndarray:
    """임베딩 텍스트(embedding_text 결과) 1개의 단위 벡터(읽기 전용, lru_cache). 서비스 요청용."""
    return _embed_cached(text)


def embed_texts(texts: list[str]) -> np.ndarray:
    """텍스트 목록을 한 배치로 임베딩해 (n, dim) 단위 벡터를 돌려주고 프로세스 캐시에 넣는다.

    서비스 기동 시 DB 이름을 미리 계산하는 용도(backend/src/core/semantic_search.py). 이후
    semantic_similarity·embed_text 는 같은 텍스트를 다시 임베딩하지 않는다.
    """
    missing = [text for text in dict.fromkeys(texts) if text not in _precomputed]
    if missing:
        for text, vector in zip(missing, _get_embedder().embed_many(missing)):
            vector.setflags(write=False)
            _precomputed[text] = vector
    if not texts:
        return np.zeros((0, _get_embedder().dim), dtype=np.float32)
    return np.stack([_precomputed[text] for text in texts])


def _baseline() -> float:
    embedder = _get_embedder()
    if isinstance(embedder, FakeEmbedder):
        return FAKE_BASELINE
    return BASELINES.get(embedder.name, 0.0)


def current_baseline() -> float:
    """현재 임베더의 기준선 c₀(가짜 임베더는 0.0). 서비스가 행렬 곱 결과를 재보정할 때 쓴다."""
    return _baseline()


def embedder_name() -> str:
    """현재 프로세스 임베더의 모델 이름(가짜 임베더는 "fake"). 기동 로그·응답 model 필드용."""
    return _get_embedder().name


# =====================================================================================
# 3. 점수
# =====================================================================================


def recalibrate(cosine: float, baseline: float) -> float:
    """원 코사인 → 0~1 점수: clip((cos − c₀) / (1 − c₀), 0, 1). c₀ 이하는 0, NaN 은 0."""
    if math.isnan(cosine):
        return 0.0
    if baseline >= 1.0:
        return min(max(cosine, 0.0), 1.0)
    return min(max((cosine - baseline) / (1.0 - baseline), 0.0), 1.0)


def embedding_text(name: str, *, extra_generic: frozenset[str] = frozenset()) -> str:
    """실제로 임베딩되는 텍스트(정규화 토큰을 공백으로 이은 것, 합성어는 띄어 씀). 보고·디버깅용."""
    tokens = normalize_name(name, extra_generic=frozenset(extra_generic))
    return " ".join(_expand_token(token) for token in tokens)


def semantic_similarity(
    name_a: str, name_b: str, *, extra_generic: frozenset[str] = frozenset()
) -> float:
    """관념(의미) 유사도. 0.0~1.0, 높을수록 유사. 대칭·결정적이며 어떤 문자열에도 예외 없이 반환.

    둘 다 has_meaning 이어야 계산하고 아니면 0.0(결측). 정규화 텍스트가 같으면 1.0, 다르면
    임베딩 코사인을 모델별 기준선 c₀ 로 재보정한 값. 임베딩은 이름별로 캐시된다.

    Args:
        name_a: 상표명 A.
        name_b: 상표명 B.
        extra_generic: 양쪽에 공통으로 적용할 상품 의존 보통명칭 집합.
    """
    generic = frozenset(extra_generic)
    tokens_a = normalize_name(name_a, extra_generic=generic)
    tokens_b = normalize_name(name_b, extra_generic=generic)
    if not any(_is_word(t) for t in tokens_a) or not any(_is_word(t) for t in tokens_b):
        return 0.0
    text_a = " ".join(_expand_token(t) for t in tokens_a)
    text_b = " ".join(_expand_token(t) for t in tokens_b)
    if text_a == text_b:
        return 1.0
    if text_b < text_a:  # 인자 순서와 무관하게 같은 순서로 계산 → 대칭 보장
        text_a, text_b = text_b, text_a
    cosine = float(np.dot(_embed_cached(text_a), _embed_cached(text_b)))
    return recalibrate(cosine, _baseline())
