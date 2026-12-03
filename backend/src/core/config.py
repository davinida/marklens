"""
백엔드 운영 상수.

업로드 검증, 검색 파라미터, 정적 파일 마운트 경로 등을 한 곳에서 관리합니다.
값의 근거는 각 상수 위 주석에 명시합니다.

env(.env) 에서 오는 값은 pydantic-settings 의 `Settings` 클래스로 모아
**기동(import) 시점에 형식·범위를 검증**합니다(감사보고서 R5). 잘못된 env 는
런타임 깊은 곳이 아니라 여기서 한국어 메시지로 즉시 실패합니다. 검증 후
기존 공개 상수 이름(DATABASE_URL, STORAGE_MODE, CORS_ALLOW_ORIGINS 등)을
그대로 재수출하므로 `config.XXX` 로 참조하는 호출부는 손대지 않습니다.

비밀값(DB 접속 문자열, KIPRIS 키)은 .env 에서 읽습니다 (paths.py 가 1회 로드).
"""

import re
from typing import Literal

from pydantic import Field, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# paths 가 .env 를 load_dotenv 로 os.environ 에 1회 적재한다 — Settings() 가
# 그 값을 읽으므로 반드시 먼저 import 되어야 함.
# (from .core import config, paths 처럼 config 가 먼저 로드되는 경로가 실재한다)
from . import paths  # noqa: F401

# ====================================================================
# 업로드 검증  (env 무관 순수 상수 — 현행 유지)
# ====================================================================

# 허용되는 이미지 MIME 타입. 실제 파일 디코딩(PIL)으로 형식을 다시 검증하므로
# Content-Type 헤더 단독으로 신뢰하지 않지만, 1차 빠른 필터링 용도로 사용.
ALLOWED_IMAGE_MIME_TYPES: set[str] = {
    "image/png",
    "image/jpeg",
    "image/jpg",
    "image/webp",
}

# 디코딩 후 PIL이 식별하는 포맷명(대문자). 최종 형식 검증의 정답지.
ALLOWED_PIL_FORMATS: set[str] = {"PNG", "JPEG", "WEBP"}

# 업로드 파일 크기 상한 (바이트). 10 MiB.
# 근거: KIPRIS 로고 PDF 안 이미지가 대체로 수백 KB ~ 수 MB 수준이며,
# 사용자가 핸드폰으로 찍은 사진도 통상 5 MB 이하. 여유 두고 10 MiB로 설정.
MAX_UPLOAD_BYTES: int = 10 * 1024 * 1024

# 이미지 치수 최소/최대. 너무 작으면 임베딩 품질 저하, 너무 크면 메모리 위험.
# 근거: ml/src/preprocess.py 의 MIN_SIZE=32 / MAX_SIZE=4096 과 일치.
#       (preprocess가 안에서 다시 검증하지만 API 단에서도 사전 차단)
MIN_IMAGE_DIM: int = 32
MAX_IMAGE_DIM: int = 4096

# 디코딩 후 허용하는 총 픽셀 수. 한쪽 변만 짧은 압축 이미지를 포함해
# 메모리 사용량을 치수 검사 단계에서 일정하게 제한한다.
MAX_IMAGE_PIXELS: int = MAX_IMAGE_DIM * MAX_IMAGE_DIM


# ====================================================================
# 검색 파라미터  (env 무관 순수 상수 — 현행 유지)
# ====================================================================

# top-k 허용 범위. 너무 크면 응답 크기 증폭.
MIN_TOP_K: int = 1
MAX_TOP_K: int = 20

# 관념 점수 방식(MARKLENS_X3_SCORER)과 방식별 관념 하한 기본값(MARKLENS_X3_MIN_SCORE 를 비울 때).
X3_SCORERS: tuple[str, ...] = ("labse", "minilm")
X3_MIN_SCORE_DEFAULTS: dict[str, float] = {"labse": 0.7552, "minilm": 0.55}
# 식별력 판정의 유명 예외 낱말(MARKLENS_FAMOUS_TOKENS) — registry(기본, 등록부 기준 목록 + 겹침
# 규칙)·legacy(옛 목록, 규칙 없음 — ml/src/axes/distinctiveness.FAMOUS_TOKENS_MODES 와 같은 값)
FAMOUS_TOKENS_CHOICES: tuple[str, ...] = ("registry", "legacy")
# 엔진 규칙의 판(MARKLENS_RULES) — v1.4.16(기본)·v1.4.14·v1.4.13·v1.4.12·v1.4.11·v1.4.10·
# v1.4.9(되돌리기, ml/src/rules.py MODES 와 같은 값)
RULES_CHOICES: tuple[str, ...] = ("v1.4.16", "v1.4.14", "v1.4.13", "v1.4.12", "v1.4.11", "v1.4.10",
                                  "v1.4.9")


# ====================================================================
# 이미지 정적 파일 서빙  (env 무관 순수 상수 — 현행 유지)
# ====================================================================

# 검색 결과의 이미지를 노출할 URL prefix. main.py 는 디렉터리를 마운트하지 않고 이 prefix
# 아래 라우트 하나로 현재 인덱스에 있는 키만 내준다(PUBLIC_RESULT_IMAGES 활성 시).
# 이 prefix 뒤에 "출원번호.png"가 붙어 클라이언트가 접근.
IMAGES_URL_PREFIX: str = "/images"


# ====================================================================
# env 유래 설정 — 검증되는 Settings 클래스로 집약 (감사보고서 R5)
# ====================================================================

# 레이트리밋 세그먼트 형식: "<정수>[/|per]<선택 배수><단위>".
# slowapi/limits 가 실제로 소비하는 문자열이라 사람이 흔히 틀리는 오타(단위 없음,
# 순수 숫자, 잘못된 구분자)를 여기서 거른다. 예: "10/minute", "30 per hour".
_RATE_LIMIT_SEGMENT_RE = re.compile(
    r"^\s*\d+\s*(?:/|\s+per\s+)\s*\d*\s*"
    r"(?:second|sec|minute|min|hour|hr|day|month|year)s?\s*$",
    re.IGNORECASE,
)


def _validate_rate_limit(value: str) -> str:
    """레이트리밋 문자열('<정수>/<단위>', 세미콜론으로 다중 지정 가능)을 검증한다."""
    segments = [s for s in value.split(";") if s.strip()]
    if not segments:
        raise ValueError(
            "레이트리밋이 비어 있습니다. '<정수>/<단위>' 형식으로 지정하세요 (예: '10/minute')."
        )
    for seg in segments:
        if not _RATE_LIMIT_SEGMENT_RE.match(seg):
            raise ValueError(
                f"레이트리밋 형식이 올바르지 않습니다: {seg.strip()!r}. "
                "'<정수>/<단위>' 형식이어야 합니다 "
                "(단위: second/minute/hour/day/month/year, 예: '10/minute')."
            )
    return value


# env 필드명 → 사용자가 .env 에 적는 실제 환경변수명 (오류 메시지 표기용).
_FIELD_TO_ENV: dict[str, str] = {
    "search_max_concurrency": "MARKLENS_SEARCH_CONCURRENCY",
    "cors_origins_raw": "MARKLENS_CORS_ORIGINS",
    "search_rate_limit": "MARKLENS_SEARCH_RATELIMIT",
    "namecheck_rate_limit": "MARKLENS_NAMECHECK_RATELIMIT",
    "images_rate_limit": "MARKLENS_IMAGES_RATELIMIT",
    "phonetic_rate_limit": "MARKLENS_PHONETIC_RATELIMIT",
    "phonetic_top_k_default": "MARKLENS_PHONETIC_TOP_K_DEFAULT",
    "phonetic_min_similarity": "MARKLENS_PHONETIC_MIN_SIMILARITY",
    "x3_enabled": "MARKLENS_X3_ENABLED",
    "x3_rate_limit": "MARKLENS_X3_RATELIMIT",
    "x3_min_score": "MARKLENS_X3_MIN_SCORE",
    "x3_scorer": "MARKLENS_X3_SCORER",
    "famous_tokens": "MARKLENS_FAMOUS_TOKENS",
    "rules": "MARKLENS_RULES",
    "ocr_enabled": "MARKLENS_OCR_ENABLED",
    "ocr_timeout_seconds": "MARKLENS_OCR_TIMEOUT",
    "easyocr_module_path": "EASYOCR_MODULE_PATH",
    "goods_rate_limit": "MARKLENS_GOODS_RATELIMIT",
    "goods_map_path": "MARKLENS_GOODS_MAP_PATH",
    "goods_presets_path": "MARKLENS_GOODS_PRESETS_PATH",
    "api_key": "MARKLENS_API_KEY",
    "database_url": "DATABASE_URL",
    "environment": "MARKLENS_ENVIRONMENT",
    "public_result_images": "MARKLENS_PUBLIC_RESULT_IMAGES",
}


class Settings(BaseSettings):
    """env 에서 오는 운영값을 검증하는 설정 클래스.

    각 필드는 .env 의 실제 환경변수명(validation_alias)에 1:1 매핑된다.
    paths.py 가 이미 .env 를 os.environ 에 적재하므로 여기서 env_file 은 읽지 않는다
    (로드 지점을 한 곳으로 유지).
    """

    model_config = SettingsConfigDict(
        env_file=None,
        case_sensitive=False,
        extra="ignore",
    )

    # CPU 바운드 검색(CLIP 인코딩 + FAISS)의 동시 실행 상한.
    # 검색은 워커 스레드로 오프로드되는데(이벤트 루프 차단 방지), CPU 추론을
    # 무제한 동시 실행하면 서로 스래싱해 전부 느려진다 → 초과분은 대기열로.
    search_max_concurrency: int = Field(
        default=2, validation_alias="MARKLENS_SEARCH_CONCURRENCY"
    )

    # 허용 오리진(콤마 구분) 원문. 파싱된 리스트는 cors_allow_origins 프로퍼티로 노출.
    # 미설정 시 로컬 프론트 개발 서버(Next.js localhost:3000)만 허용한다.
    # 근거(감사보고서 작업3 1-2, R12): allow_origins=["*"] 하드코딩 제거.
    cors_origins_raw: str = Field(
        default="http://localhost:3000,http://127.0.0.1:3000",
        validation_alias="MARKLENS_CORS_ORIGINS",
    )

    # IP 기준 요청 한도. slowapi 포맷("<정수>/<단위>", 예: "10/minute").
    # 근거(감사보고서 작업3 6-3): /search/v2 는 CPU 바운드(CLIP+FAISS) 보호,
    #   /name-check 는 KIPRIS 월 쿼터(1,000회) 보호가 목적이라 서로 다른 기본값.
    search_rate_limit: str = Field(
        default="10/minute", validation_alias="MARKLENS_SEARCH_RATELIMIT"
    )
    namecheck_rate_limit: str = Field(
        default="30/minute", validation_alias="MARKLENS_NAMECHECK_RATELIMIT"
    )
    # /images 는 결과 화면 하나가 최대 top_k(20)장을 연달아 받는 정적 경로라
    # 한도를 넉넉히 두되, 유일한 무제한 경로로 남겨두지는 않는다.
    images_rate_limit: str = Field(
        default="120/minute", validation_alias="MARKLENS_IMAGES_RATELIMIT"
    )
    # /phonetic-search (X1 호칭 유사도): KIPRIS 쿼터와 무관한 로컬 CPU 계산(요청당 DB 전건
    # ≈ 수백 ms)이라 무제한 노출만 피한다 — /name-check 와 같은 30/minute 기본.
    phonetic_rate_limit: str = Field(
        default="30/minute", validation_alias="MARKLENS_PHONETIC_RATELIMIT"
    )
    # /phonetic-search 기본 반환 건수(요청 top_k 미지정 시, 1~MAX_TOP_K)와 후보 유사도 하한.
    # 하한 0.5 는 X1 설계 문서 §4 의 "무관한 상표 표본 평균 0.31" 과 판례 케이스(0.8 이상)
    # 사이의 임시값 — 정답 데이터(다빈-1)로 재조정 예정.
    phonetic_top_k_default: int = Field(
        default=5, validation_alias="MARKLENS_PHONETIC_TOP_K_DEFAULT"
    )
    phonetic_min_similarity: float = Field(
        default=0.5, validation_alias="MARKLENS_PHONETIC_MIN_SIMILARITY"
    )

    # /semantic-search (X3 관념 유사도, /phonetic-search 와 같은 방식): 기동 시 DB 상표명 중 관념이
    # 있는 것만 임베딩해 캐시한다(v1.4.8 LaBSE — 이름 조각까지, RSS 약 2.6GB; 되돌리기 MiniLM 은
    # 약 1.2GB). 0 이면 적재를 생략하고 엔드포인트만 503.
    x3_enabled: bool = Field(default=True, validation_alias="MARKLENS_X3_ENABLED")
    x3_rate_limit: str = Field(
        default="30/minute", validation_alias="MARKLENS_X3_RATELIMIT"
    )
    # 관념 점수 방식(2026-11-29, 통합 모델 v1.4.8): labse(기본) = LaBSE + 결함 둘 수정 + DB 이름
    # 조각 비교(ml/src/axes/x3_pieces.py) · minilm = v1.4.7 그대로(MiniLM, 이름 전체, 기준선
    # 0.3313)로 되돌린다. 통합 모델 계수 JSON(MARKLENS_RISK_MODEL 을 따로 주지 않으면)과 아래 하한의
    # 기본값도 이 설정을 따른다 — labse 는 v1.4.8 부터의 판(지금 기본 v1.4.15 — 관념 단독 규칙
    # 0.831, v1.4.8–v1.4.14 는 0.8665), minilm 은 v1.4.7(0.7707).
    x3_scorer: str = Field(default="labse", validation_alias="MARKLENS_X3_SCORER")
    # 관념 후보 풀(상위 5)·뜻 유사 목록(/semantic-search)의 점수 하한(0.0~1.0, 재보정 점수). 비우면
    # 방식의 기본값 — labse 0.7552(관념 점수 방식 3차 비교: 무관한 질의 287개의 5% 문턱 0.75510,
    # 구간 0.729–0.789), minilm 0.55(2026-09-30 벤치마크 — 유사 쌍 최솟값 0.617 사과/APPLE 아래·
    # 비유사 최댓값 0.318 위, 무관 후보를 거르려 0.5 에서 올린 값). 반환 상한은 5건 고정.
    x3_min_score: float | None = Field(default=None, validation_alias="MARKLENS_X3_MIN_SCORE")
    # 식별력 판정의 유명 예외 낱말(2026-11-29, 통합 모델 v1.4.9): registry(기본) = 유명 상표
    # 등록부의 표기로 만든 shared/distinctiveness/famous_tokens.json + 겹침 규칙(판정 업종에서
    # 보통명칭·기술적 표장인 유명 낱말은 브랜드 업종과 겹치지 않으면 유명 예외 없음) · legacy =
    # 그 전의 목록(규칙 없음)으로 되돌린다. 계수 JSON 도 따른다(MARKLENS_RISK_MODEL 을 따로 주지
    # 않으면) — legacy 는 v1.4.8, MARKLENS_X3_SCORER=minilm 까지 함께면 v1.4.7(minilm 만 켜면
    # v1.4.7 + 기동 로그 경고).
    famous_tokens: str = Field(default="registry", validation_alias="MARKLENS_FAMOUS_TOKENS")
    # 엔진 규칙의 판(ml/src/rules.py): v1.4.16(기본, 2026-12-02) = v1.4.14 의 항목 + 설명적
    # 이름의 이름 닮음 상한 C'''(descriptive_cap) · v1.4.14 = v1.4.13 의 항목 + 닮은
    # 글자·음절마다 띄운 이름·X1 가운데 포함·X1 어순이 바뀐 결합·회사 형태를 뗀 이름을 후보 풀과
    # 유명 상표 확인에도 · v1.4.13 = v1.4.12 의 항목 + 붙여 쓴 회사 형태·업종의 판매업이 있으면
    # 종합 판매업으로 넓히지 않음·같은 약한 낱말의 관념 상한·기능어 les · v1.4.12 = v1.4.11 의
    # 항목 + (3)(4) 보정
    # 둘 · v1.4.11 = v1.4.10 의 항목 + 식별력 판정의
    # 정리 다섯(보통 낱말 유명 낱말·회사 형태·1호와 35류 3호를 유사군으로·유명 표기 조각) ·
    # v1.4.10 = 짧은 낱말의 철자 헛경고·영문명 관념 캐시·유명 표기 접미어 분리 · v1.4.9 = 모두 끔
    # (계수 JSON 도 그 판). 비우면 예전 되돌리기(MARKLENS_FAMOUS_TOKENS=legacy·
    # MARKLENS_X3_SCORER=minilm)가 켜져 있을 때 v1.4.9, 아니면 v1.4.16.
    rules: str = Field(default="", validation_alias="MARKLENS_RULES")

    # 3입력 통합 검색(API 계약 v2 §2-4, 엔진 E-4)의 표장 유형 판정 OCR(easyocr, 지연 로드). 0 이면
    # OCR 을
    # 돌리지 않고 입력 구성으로 유형을 정한다(이름 있으면 문자, 없으면 도형 — source "fallback").
    # 모델
    # 로드·인식이 시간 상한(초)을 넘으면 그 요청은 fallback 으로 가고 로드는 뒤에서 이어진다. 모델
    # 파일
    # 디렉터리는 EASYOCR_MODULE_PATH(비우면 easyocr 기본 ~/.EasyOCR — 컨테이너는 빌드 때 미리 받아
    # 둔다).
    ocr_enabled: bool = Field(default=True, validation_alias="MARKLENS_OCR_ENABLED")
    ocr_timeout_seconds: float = Field(default=2.0, validation_alias="MARKLENS_OCR_TIMEOUT")
    easyocr_module_path: str = Field(default="", validation_alias="EASYOCR_MODULE_PATH")

    # /goods/search·/goods/classes (상품↔유사군 변환표, 프론트-6): KIPRIS·CPU 모델과 무관한
    # 로컬 메모리 조회(수 ms)지만 자동완성이 키 입력마다 부르므로 무제한은 피한다 —
    # 사람 타자 속도 + 디바운스를 가정한 60/minute 기본.
    goods_rate_limit: str = Field(
        default="60/minute", validation_alias="MARKLENS_GOODS_RATELIMIT"
    )
    # 변환표 파일 경로. 비우면 로더 기본(shared/goods_map/goods_map.json.gz → .json).
    # 파일이 없어도 서버는 기동하고 /goods/* 만 503 을 낸다(core/goods.py).
    goods_map_path: str = Field(default="", validation_alias="MARKLENS_GOODS_MAP_PATH")
    # 업종 세트 JSON 경로. 비우면 shared/goods_map/business_presets.json. 없거나 명칭이 변환표와
    # 어긋나도 기동은 되고(경고 로그 + 해당 항목 제외) 검색 응답의 presets 만 빈다.
    goods_presets_path: str = Field(default="", validation_alias="MARKLENS_GOODS_PRESETS_PATH")

    # 정적 X-API-Key. 설정 시에만 /health 를 뺀 모든 라우터(/search/v2·/name-check·
    # /phonetic-search·/semantic-search·/goods/*)와 활성 시 /images 에서 헤더 일치를 검증
    # (불일치 401). 미설정("")이면 완전 비활성 — 로컬 개발은 무인증 개방. (core/auth.py 참조)
    api_key: str = Field(default="", validation_alias="MARKLENS_API_KEY")

    # DB 접속 문자열. 설정 시 db 모드(상표 메타를 PostgreSQL 에서 조회),
    # 비어 있으면 file 모드(ml/data/kipris_metadata.json 적재).
    # 예: postgresql://postgres:password@127.0.0.1:5432/marklens
    database_url: str = Field(default="", validation_alias="DATABASE_URL")

    # production은 Next BFF 뒤에서만 접근하는 비공개 서비스 계약이다.
    environment: Literal["development", "test", "production"] = Field(
        default="development", validation_alias="MARKLENS_ENVIRONMENT"
    )
    public_result_images: bool = Field(
        default=True, validation_alias="MARKLENS_PUBLIC_RESULT_IMAGES"
    )

    # ---- 검증 규칙 (사람이 실제로 틀리는 것만) --------------------------------

    @field_validator("search_max_concurrency", mode="before")
    @classmethod
    def _check_concurrency(cls, v: object) -> int:
        """양의 정수여야 함(0·음수·비정수는 스래싱/무한 대기를 유발)."""
        try:
            n = int(str(v).strip())
        except (TypeError, ValueError):
            raise ValueError(f"양의 정수여야 합니다 (받은 값: {v!r}).")
        if n < 1:
            raise ValueError(f"1 이상의 정수여야 합니다 (받은 값: {n}).")
        return n

    @field_validator("cors_origins_raw")
    @classmethod
    def _check_cors(cls, v: str) -> str:
        """콤마로 구분된 오리진이 최소 1개는 있어야 함(빈 값이면 CORS가 무력화)."""
        origins = [o.strip() for o in v.split(",") if o.strip()]
        if not origins:
            raise ValueError(
                "허용 오리진이 하나도 없습니다. 콤마로 구분된 URL을 최소 1개 지정하세요 "
                "(예: 'http://localhost:3000')."
            )
        return v

    @field_validator(
        "search_rate_limit",
        "namecheck_rate_limit",
        "images_rate_limit",
        "phonetic_rate_limit",
        "x3_rate_limit",
        "goods_rate_limit",
    )
    @classmethod
    def _check_rate_limit(cls, v: str) -> str:
        return _validate_rate_limit(v)

    @field_validator("phonetic_top_k_default", mode="before")
    @classmethod
    def _check_phonetic_top_k(cls, v: object) -> int:
        """1 ~ MAX_TOP_K 범위의 정수(요청 top_k 와 같은 상한)."""
        try:
            n = int(str(v).strip())
        except (TypeError, ValueError):
            raise ValueError(f"정수여야 합니다 (받은 값: {v!r}).")
        if not MIN_TOP_K <= n <= MAX_TOP_K:
            raise ValueError(f"{MIN_TOP_K}~{MAX_TOP_K} 범위여야 합니다 (받은 값: {n}).")
        return n

    @field_validator("rules", mode="before")
    @classmethod
    def _check_rules(cls, v: object) -> str:
        """v1.4.16·v1.4.14·v1.4.13·v1.4.12·v1.4.11·v1.4.10·v1.4.9(대소문자·앞뒤 공백 무시). 비우면
        "" — 아래 RULES 가 정한다."""
        text = str(v).strip().lower()
        if text and text not in RULES_CHOICES:
            raise ValueError(f"{'·'.join(RULES_CHOICES)} 중 하나여야 합니다 (받은 값: {v!r}).")
        return text

    @field_validator("famous_tokens", mode="before")
    @classmethod
    def _check_famous_tokens(cls, v: object) -> str:
        """registry 또는 legacy(대소문자·앞뒤 공백 무시, 비우면 registry)."""
        text = str(v).strip().lower() or "registry"
        if text not in FAMOUS_TOKENS_CHOICES:
            raise ValueError(
                f"{'·'.join(FAMOUS_TOKENS_CHOICES)} 중 하나여야 합니다 (받은 값: {v!r}).")
        return text

    @field_validator("x3_scorer", mode="before")
    @classmethod
    def _check_x3_scorer(cls, v: object) -> str:
        """labse 또는 minilm(대소문자·앞뒤 공백 무시)."""
        text = str(v).strip().lower()
        if text not in X3_SCORERS:
            raise ValueError(f"{'·'.join(X3_SCORERS)} 중 하나여야 합니다 (받은 값: {v!r}).")
        return text

    @field_validator("phonetic_min_similarity", "x3_min_score", mode="before")
    @classmethod
    def _check_unit_interval(cls, v: object) -> float | None:
        """0.0 ~ 1.0 실수(X1·X3 점수 범위). 관념 하한은 비우면 방식의 기본값."""
        if v is None or (isinstance(v, str) and not v.strip()):
            return None
        try:
            x = float(str(v).strip())
        except (TypeError, ValueError):
            raise ValueError(f"실수여야 합니다 (받은 값: {v!r}).")
        if not 0.0 <= x <= 1.0:
            raise ValueError(f"0.0~1.0 범위여야 합니다 (받은 값: {x}).")
        return x

    @field_validator("database_url")
    @classmethod
    def _check_database_url(cls, v: str) -> str:
        """설정되어 있으면 postgresql 스킴이어야 함(다른 DB 는 이 코드베이스가 미지원)."""
        v = v.strip()
        if v and not v.startswith(("postgresql://", "postgres://")):
            raise ValueError(
                "postgresql 스킴이어야 합니다 "
                "(예: postgresql://user:password@127.0.0.1:5432/marklens)."
            )
        return v

    @model_validator(mode="after")
    def _check_production_boundary(self) -> "Settings":
        if self.environment != "production":
            return self
        if len(self.api_key) < 32:
            raise ValueError(
                "production에서는 32자 이상의 MARKLENS_API_KEY가 필요합니다."
            )
        if not self.database_url:
            raise ValueError(
                "production에서는 공유 상태와 메타데이터를 위한 DATABASE_URL이 필요합니다."
            )
        return self

    @property
    def cors_allow_origins(self) -> list[str]:
        """콤마 구분 원문을 정제된 오리진 리스트로 변환."""
        return [o.strip() for o in self.cors_origins_raw.split(",") if o.strip()]

    @property
    def storage_mode(self) -> str:
        """DATABASE_URL 유무로 결정되는 저장소 모드 문자열('db' | 'file')."""
        return "db" if self.database_url else "file"


def _load_settings() -> Settings:
    """Settings 를 로드하되, 검증 실패는 스택 트레이스 대신 한국어 요약으로 재발생."""
    try:
        return Settings()
    except ValidationError as exc:
        lines: list[str] = []
        for err in exc.errors():
            loc = err.get("loc") or ()
            field = str(loc[0]) if loc else "?"
            env_name = _FIELD_TO_ENV.get(field, field)
            ctx = err.get("ctx") or {}
            # 커스텀 검증기의 ValueError 는 ctx["error"] 에 원문 한국어 메시지가 있다.
            detail = str(ctx["error"]) if "error" in ctx else err.get("msg", "")
            lines.append(f"  - {env_name}: {detail}")
        raise RuntimeError(
            "환경설정(.env) 검증에 실패했습니다. 아래 항목을 수정한 뒤 다시 실행하세요:\n"
            + "\n".join(lines)
            + "\n(형식 설명은 .env.example 의 주석을 참고하세요.)"
        ) from None


settings: Settings = _load_settings()


# ====================================================================
# 공개 상수 재수출 — 기존 이름 그대로 유지 (호출부 `config.XXX` 무변경)
# ====================================================================

# 검색 동시 실행 상한 (env: MARKLENS_SEARCH_CONCURRENCY)
SEARCH_MAX_CONCURRENCY: int = settings.search_max_concurrency

# CORS 허용 오리진 리스트 (env: MARKLENS_CORS_ORIGINS)
CORS_ALLOW_ORIGINS: list[str] = settings.cors_allow_origins

# 인바운드 레이트리밋 (env: MARKLENS_SEARCH_RATELIMIT / MARKLENS_NAMECHECK_RATELIMIT
#                      / MARKLENS_IMAGES_RATELIMIT)
SEARCH_RATE_LIMIT: str = settings.search_rate_limit
NAMECHECK_RATE_LIMIT: str = settings.namecheck_rate_limit
IMAGES_RATE_LIMIT: str = settings.images_rate_limit

# X1 호칭 유사도 /phonetic-search (env: MARKLENS_PHONETIC_RATELIMIT
#   / MARKLENS_PHONETIC_TOP_K_DEFAULT / MARKLENS_PHONETIC_MIN_SIMILARITY)
PHONETIC_RATE_LIMIT: str = settings.phonetic_rate_limit
PHONETIC_TOP_K_DEFAULT: int = settings.phonetic_top_k_default
PHONETIC_MIN_SIMILARITY: float = settings.phonetic_min_similarity

# X3 관념 유사도 /semantic-search (env: MARKLENS_X3_ENABLED / MARKLENS_X3_RATELIMIT
#   / MARKLENS_X3_SCORER / MARKLENS_X3_MIN_SCORE)
X3_ENABLED: bool = settings.x3_enabled
X3_RATE_LIMIT: str = settings.x3_rate_limit
X3_SCORER: str = settings.x3_scorer
X3_MIN_SCORE: float = (settings.x3_min_score if settings.x3_min_score is not None
                       else X3_MIN_SCORE_DEFAULTS[X3_SCORER])

# 식별력 판정의 유명 예외 낱말 (env: MARKLENS_FAMOUS_TOKENS)
FAMOUS_TOKENS: str = settings.famous_tokens
# 엔진 규칙의 판 (env: MARKLENS_RULES — 비우면 예전 되돌리기가 켜져 있을 때 v1.4.9, 아니면 v1.4.16;
# ml/src/rules.py rules_mode 와 같은 규칙)
RULES_EXPLICIT: bool = bool(settings.rules)
RULES: str = settings.rules or (
    "v1.4.9" if (FAMOUS_TOKENS == "legacy" or X3_SCORER == "minilm") else "v1.4.16")

# 3입력 통합 검색 유형 판정 OCR (env: MARKLENS_OCR_ENABLED / MARKLENS_OCR_TIMEOUT /
# EASYOCR_MODULE_PATH)
OCR_ENABLED: bool = settings.ocr_enabled
OCR_TIMEOUT: float = settings.ocr_timeout_seconds
EASYOCR_MODULE_PATH: str = settings.easyocr_module_path.strip()

# 상품↔유사군 변환표 /goods/* (env: MARKLENS_GOODS_RATELIMIT / MARKLENS_GOODS_MAP_PATH)
GOODS_RATE_LIMIT: str = settings.goods_rate_limit
GOODS_MAP_PATH: str = settings.goods_map_path.strip()
GOODS_PRESETS_PATH: str = settings.goods_presets_path.strip()

# 정적 X-API-Key (env: MARKLENS_API_KEY, 미설정 시 인증 비활성)
API_KEY: str = settings.api_key

# DB 접속 문자열 및 저장소 모드 (env: DATABASE_URL)
DATABASE_URL: str = settings.database_url
STORAGE_MODE: str = settings.storage_mode

# 실행 경계 및 결과 이미지 공개 여부.
ENVIRONMENT: str = settings.environment
PUBLIC_RESULT_IMAGES: bool = settings.public_result_images
