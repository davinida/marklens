"""
MarkLens FastAPI 백엔드 진입점.

실행 (project root 기준):
    cd ~/marklens && source ml/venv/bin/activate && \\
        uvicorn backend.src.main:app --reload

Swagger UI: http://127.0.0.1:8000/docs
"""

import logging
import os
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.exception_handlers import http_exception_handler as default_http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from slowapi.errors import RateLimitExceeded
from starlette.exceptions import HTTPException as StarletteHTTPException

from .core.logging_conf import setup_logging

# 응답 속도(2026-11-30): numpy BLAS 의 스레드를 1로 — 요청마다 작은 행렬 곱(관념 점수·이미지
# 유사도)을 하는데 BLAS 기본 스레드가 torch 와 CPU 를 다퉈 이미지 질의가 느려졌다(이 Mac 에서
# 이미지만 질의 중앙값 302 → 146ms, 결과는 그대로). numpy 를 부르기 전(엔진 import 전)에 정해야
# 하고, 이미 정한 값은 그대로 둔다. OMP_NUM_THREADS·MKL_NUM_THREADS 는 torch 의 스레드도 1로
# 바꿔(따로 재 보니 torch 1스레드는 이미지 질의가 느림) 건드리지 않는다.
BLAS_THREAD_ENV = ("OPENBLAS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS", "NUMEXPR_NUM_THREADS")
for _name in BLAS_THREAD_ENV:
    os.environ.setdefault(_name, "1")

# 앱/라우터 import 전에 로깅부터 구성 (import 시점 로그도 같은 포맷으로)
setup_logging()

from .api import goods as goods_api  # noqa: E402
from .api import health, namecheck, search  # noqa: E402
from .api import phonetic_search as phonetic_search_api  # noqa: E402
from .api import semantic_search as semantic_search_api  # noqa: E402
from .core import (  # noqa: E402
    config,
    engine,
    goods,
    kipris_client,
    ocr,
    phonetic_search,
    semantic_search,
    storage,
    validation,
)
from .core.auth import require_api_key  # noqa: E402
from .core.ratelimit import limiter, rate_limit_exceeded_handler  # noqa: E402
from .core.request_id import (  # noqa: E402
    REQUEST_ID_HEADER,
    RequestIdMiddleware,
    request_id_var,
)

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    startup: 모델 + 인덱스 + 메타데이터 1회 로딩, 이어서 X1 발음 캐시(상표명 → 발음 후보) 구축.
    실패 시 명확한 메시지와 함께 서버 기동을 중단합니다. 상품↔유사군 변환표(/goods/*)와 X3 관념
    임베딩 캐시(/semantic-search)는 없어도 기동하며 해당 엔드포인트만 503 을 냅니다.
    """
    try:
        try:
            engine.load_all()
            phonetic_search.load_all()
        except Exception:
            logger.exception("[FATAL] startup 리소스 로딩 실패")
            raise
        goods.load_all()  # 예외를 내지 않는다 — 변환표가 없으면 state.error 만 남기고 /goods/* 503
        semantic_search.load_all()  # 예외 없음 — 모델 실패·X3 비활성이면 /semantic-search 만 503
        ocr.warm_up()  # 기다리지 않음 — 첫 이미지 요청이 리더 적재로 2초 상한에 걸리지 않게
        yield
    finally:
        # startup 중간 실패에도 이미 열린 DB/HTTP 자원을 정리한다.
        engine.shutdown()
        kipris_client.close_client()


def api_docs_kwargs(environment: str) -> dict:
    """API 문서 주소(/docs·/redoc·/openapi.json) — 운영(production)에서는 끈다(견고성 점검 R-P2-4,
    백엔드는 내부망이지만 이중으로). 개발·시험에서는 FastAPI 기본 그대로."""
    if environment == "production":
        return {"docs_url": None, "redoc_url": None, "openapi_url": None}
    return {}


app = FastAPI(
    title="MarkLens API",
    description=(
        "도형 상표 시각적 유사도 검색 API. "
        "업로드 이미지로 KIPRIS 선행상표 DB에서 Top-K 매칭을 찾고 4단계 등급을 반환."
    ),
    version="0.1.0",
    lifespan=lifespan,
    **api_docs_kwargs(config.ENVIRONMENT),
)


# === 레이트리밋 (slowapi) ===
# limiter 를 app.state 에 두고(slowapi 데코레이터가 요청 시 참조), 한도 초과
# 예외(RateLimitExceeded)를 한국어 429 핸들러에 연결한다. 실제 한도 데코레이터는
# search/namecheck 라우터에 붙어 있다. RateLimitExceeded 는 HTTPException 하위라
# 아래 전역 Exception 핸들러보다 먼저(더 구체적인 타입으로) 디스패치된다.
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)


# === 검증 오류·허용하지 않는 메서드 — 한국어 해요체(견고성 점검 R-P2-6, 계약 v2 §5-1) ===
# FastAPI 기본은 pydantic 의 영어 목록(422)·"Method Not Allowed"(405)다. 상태 코드·헤더(Allow 등)는
# 그대로 두고 detail 만 문장 하나로 바꾼다. 다른 HTTPException 은 FastAPI 기본 처리 그대로.
NOT_FOUND_DETAIL = "요청한 주소를 찾을 수 없어요."
# FastAPI 가 JSON 본문을 읽지 못했을 때 내는 기본 문장(fastapi.routing) — 이 문장일 때만 바꾼다
FASTAPI_BODY_ERROR = "There was an error parsing the body"
# 필드 이름 대신 화면의 말(계약 v2 §4-11) — 조사까지 붙인 주어(2026-12-01). 여기에 없는 필드는
# 이름을 말하지 않고 VALUE_FORMAT_DETAIL 로
FIELD_SUBJECTS = {
    "name": "상표 이름은",
    "top_k": "결과 개수는",
    "limit": "결과 개수는",
    "offset": "시작 위치는",
    "q": "상품 검색어는",
    "nice_class": "류 번호는",
}
VALUE_FORMAT_DETAIL = "보낸 값 가운데 형식에 맞지 않는 것이 있어요."
_VALIDATION_REASONS = {
    "missing": "꼭 넣어 주세요",
    "int_parsing": "숫자로 넣어 주세요",
    "int_type": "숫자로 넣어 주세요",
    "float_parsing": "숫자로 넣어 주세요",
    "float_type": "숫자로 넣어 주세요",
    "bool_parsing": "참·거짓 값으로 보내 주세요",
    "string_type": "글자로 보내 주세요",
    "list_type": "목록으로 보내 주세요",
}
# 본문 자체를 읽지 못한 것 — JSON 이 깨졌거나, 객체가 아니거나, 본문이 없음
_UNREADABLE_BODY_KINDS = {"json_invalid", "model_attributes_type", "dict_type", "missing"}


def validation_detail(path: str, errors: list) -> str:
    """검증 오류(첫 항목) → 사용자 말 문장 하나 — 필드 이름 대신 화면의 말(FIELD_SUBJECTS).
    /search/v2 의 top_k 는 본문의 같은 검사와 같은 문장."""
    first = errors[0] if errors else {}
    kind = str(first.get("type", ""))
    loc = [str(part) for part in first.get("loc", ())
           if not isinstance(part, int) and part not in ("query", "body", "path")]
    field = ".".join(loc)
    if kind == "json_invalid" or (not field and kind in _UNREADABLE_BODY_KINDS):
        return validation.UNREADABLE_REQUEST_DETAIL
    if path == "/search/v2" and field == "top_k":
        return search.TOP_K_DETAIL
    ctx = first.get("ctx") or {}
    bounds = {
        "greater_than_equal": ("ge", "이상이어야 해요"),
        "less_than_equal": ("le", "이하여야 해요"),
        "greater_than": ("gt", "보다 커야 해요"),
        "less_than": ("lt", "보다 작아야 해요"),
        "string_too_long": ("max_length", "자 이하여야 해요"),
        "string_too_short": ("min_length", "자 이상이어야 해요"),
    }
    if kind in bounds and bounds[kind][0] in ctx:
        key, tail = bounds[kind]
        spacer = "" if tail.startswith(("자", "보다")) else " "
        reason = f"{ctx[key]}{spacer}{tail}"
    else:
        reason = _VALIDATION_REASONS.get(kind, "형식에 맞지 않아요")
    subject = FIELD_SUBJECTS.get(field)
    if subject is None:
        return VALUE_FORMAT_DETAIL
    return f"{subject} {reason}."


@app.exception_handler(RequestValidationError)
async def request_validation_handler(request: Request, exc: RequestValidationError):
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content={"detail": validation_detail(request.url.path, list(exc.errors()))},
    )


@app.exception_handler(StarletteHTTPException)
async def http_exception_korean_handler(request: Request, exc: StarletteHTTPException):
    if exc.status_code == status.HTTP_405_METHOD_NOT_ALLOWED:
        allowed = next((value for key, value in (exc.headers or {}).items()
                        if key.lower() == "allow"), "")
        detail = (f"이 주소에는 {request.method} 요청을 보낼 수 없어요. {allowed} 요청만 받아요."
                  if allowed else f"이 주소에는 {request.method} 요청을 보낼 수 없어요.")
        return JSONResponse(status_code=exc.status_code, content={"detail": detail},
                            headers=exc.headers)
    if exc.status_code == status.HTTP_400_BAD_REQUEST and exc.detail == FASTAPI_BODY_ERROR:
        # JSON 본문(상표명 확인·발음·관념 검색)을 읽지 못함 — 잘못된 UTF-8 등. 통합 검색과 같은
        # 문장(2026-12-02 — 그 전 FastAPI 기본 영어 문장 그대로)
        return JSONResponse(status_code=400,
                            content={"detail": validation.UNREADABLE_REQUEST_DETAIL},
                            headers=exc.headers)
    if exc.status_code == status.HTTP_404_NOT_FOUND and exc.detail == "Not Found":
        # 없는 주소의 기본 문구만 바꾼다 — 엔드포인트가 직접 정한 404 문장은 그대로
        return JSONResponse(status_code=404, content={"detail": NOT_FOUND_DETAIL},
                            headers=exc.headers)
    return await default_http_exception_handler(request, exc)


# === 전역 예외 핸들러 ===
# 엔드포인트별 HTTPException 은 그대로 두고, 어디서도 처리되지 않은 예외만
# 여기서 받아 (1) 요청 ID와 함께 traceback 로그 (2) 스택 미노출 JSON 500 반환.
# 이 처리기는 가장 바깥 ServerErrorMiddleware 에서 RequestIdMiddleware 가 끝난 뒤에 돈다. 요청 ID 는
# 미들웨어가 요청 상태에 남긴 값을 읽어 로그 한 줄 동안만 컨텍스트에 되살리고 응답 헤더에도 단다.
@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    rid = getattr(request.state, "request_id", None)
    token = request_id_var.set(rid) if rid else None
    try:
        logger.exception("처리되지 않은 예외: %s %s", request.method, request.url.path)
    finally:
        if token is not None:
            request_id_var.reset(token)
    return JSONResponse(
        status_code=500,
        content={"detail": "서버 내부 오류가 발생했어요. 로그의 요청 ID로 문의하세요."},
        headers={REQUEST_ID_HEADER: rid} if rid else None,
    )


# === 요청 ID ===
# 모든 응답에 X-Request-ID 헤더 + 요청 처리 중 로그 라인에 같은 ID 주입.
app.add_middleware(RequestIdMiddleware)

# === CORS ===
# 허용 오리진은 config.CORS_ALLOW_ORIGINS (env MARKLENS_CORS_ORIGINS, 기본 localhost:3000).
# 과거 하드코딩 "*" 제거 (감사보고서 작업3 1-2, R12).
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ALLOW_ORIGINS,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# === 라우터 등록 ===
# X-API-Key 인증(require_api_key)은 MARKLENS_API_KEY 설정 시에만 활성(미설정이면 무인증).
# /health 는 무인증 유지 — 로드밸런서·부하테스트가 키 없이 상태를 폴링해야 함.
# /search/v2·/name-check·/phonetic-search·/semantic-search·/goods/*, 그리고 활성 시 /images(아래
# 라우트에 Depends 주입)에 인증을 건다.
app.include_router(health.router)
app.include_router(search.router, dependencies=[Depends(require_api_key)])
app.include_router(namecheck.router, dependencies=[Depends(require_api_key)])
app.include_router(phonetic_search_api.router, dependencies=[Depends(require_api_key)])
app.include_router(semantic_search_api.router, dependencies=[Depends(require_api_key)])
app.include_router(goods_api.router, dependencies=[Depends(require_api_key)])

# === 검색 결과 이미지 ===
# 디렉터리 전체를 정적 마운트하지 않고 현재 인덱스에 포함된 키만 제공한다.
# production 템플릿은 재배포 권리 확인 전까지 이 라우트를 비활성화한다.
if config.PUBLIC_RESULT_IMAGES:
    _images_dir = storage.local_path().resolve()
    _images_dir.mkdir(parents=True, exist_ok=True)

    @app.get(
        f"{config.IMAGES_URL_PREFIX}/{{image_key:path}}",
        include_in_schema=False,
        dependencies=[Depends(require_api_key)],
    )
    @limiter.limit(config.IMAGES_RATE_LIMIT)  # 유일하게 무제한이던 경로 — IP 기준 한도
    def indexed_image(request: Request, image_key: str) -> FileResponse:
        if image_key not in engine.state.image_path_set:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
        candidate = storage.local_path(image_key).resolve()
        if not candidate.is_relative_to(_images_dir) or not candidate.is_file():
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
        return FileResponse(
            candidate,
            headers={
                "Cache-Control": "private, max-age=300",
                "X-Content-Type-Options": "nosniff",
            },
        )
