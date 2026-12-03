"""인바운드 레이트리밋 (slowapi) — R12 시연 하드닝.

감사보고서 작업3 6-3: 인바운드 보호 부재 → 시연 URL 노출 시 차단 요건.
원격 IP 기준으로 요청 한도를 걸어 아래 경로를 보호한다(각 경로 함수의 @limiter 데코레이터).
- POST /search/v2: CPU 바운드(CLIP 인코딩 + FAISS). 폭주하면 서버 전체가 느려진다.
- POST /name-check: KIPRIS 월 1,000회 쿼터를 실시간 소모한다.
- POST /phonetic-search·/semantic-search: 요청마다 DB 전건을 계산하는 로컬 CPU 작업.
- GET /goods/search·/goods/classes: 자동완성이 키 입력마다 부르는 로컬 메모리 조회.
- GET /images/*(PUBLIC_RESULT_IMAGES 활성 시): 결과 화면 하나가 최대 top_k(20)장을 받는다.

저장소는 인메모리(단일 프로세스라 Redis 불요 — 감사보고서 '하지 말 것' 목록).
한도 수치는 config.SEARCH_RATE_LIMIT / NAMECHECK_RATE_LIMIT / PHONETIC_RATE_LIMIT /
X3_RATE_LIMIT / GOODS_RATE_LIMIT / IMAGES_RATE_LIMIT (env 오버라이드 가능).
"""

from fastapi import Request
from fastapi.responses import JSONResponse
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

# 키 함수 = 원격 IP(remote_address). 운영 구성(compose.production.yml)에서 백엔드는 중계 서버
# (Next BFF) 뒤에 있어 모든 요청이 중계 서버 IP 하나로 보인다 — 이 한도는 사이트 전체가 나눠
# 쓰는 상한이고, 사용자별 한도는 gateway(deploy/nginx.conf)가 맡는다.
# headers_enabled 는 기본값(False) 유지 — 활성화하려면 모든 제한 엔드포인트에
# response: Response 파라미터가 필요한데(pydantic 응답 모델과 충돌), 시연 요건인
# '429 + 명확한 메시지'에는 불필요한 침습이라 채택하지 않는다.
limiter = Limiter(key_func=get_remote_address)

# 429 문구의 한도 표기(견고성 점검 R-P1-5 — slowapi 의 영어 "10 per 1 minute" 대신). 숫자는 설정한
# 한도(config.*_RATE_LIMIT 문자열을 slowapi 가 읽은 값)에서, 무엇을 할 수 있는지는 경로에서.
_UNIT_KO = {"second": "초", "minute": "분", "hour": "시간", "day": "일", "month": "달",
            "year": "년"}
_ACTION_KO = (
    ("/search", "검색할"),
    ("/name-check", "상표 이름을 확인할"),
    ("/phonetic-search", "발음이 비슷한 상표를 찾을"),
    ("/semantic-search", "뜻이 비슷한 상표를 찾을"),
    ("/goods", "업종을 찾을"),
    ("/images", "이미지를 불러올"),
)


def _limit_text(request: Request, exc: RateLimitExceeded) -> str:
    """'1분에 10번까지 검색할 수 있어요' — 한도를 읽지 못하면 빈 문자열."""
    item = getattr(getattr(exc, "limit", None), "limit", None)
    try:
        amount, multiples = int(item.amount), int(item.multiples)
        unit = _UNIT_KO[item.GRANULARITY.name]
    except (AttributeError, KeyError, TypeError, ValueError):
        return ""
    path = request.url.path
    action = next((verb for prefix, verb in _ACTION_KO if path.startswith(prefix)), "요청할")
    return f"{multiples}{unit}에 {amount}번까지 {action} 수 있어요"


async def rate_limit_exceeded_handler(
    request: Request, exc: RateLimitExceeded
) -> JSONResponse:
    """한도 초과 시 429 를 한국어 detail 로 반환한다.

    slowapi 기본 핸들러는 영문 'Rate limit exceeded' 를 준다 → 기존 오류 계약
    (모든 detail 이 한국어)과 통일하려고 커스텀한다. 헤더 주입(_inject_headers)은 기본
    핸들러와 같이 부르지만, limiter 가 headers_enabled=False(기본값)라 지금 설정에서는
    Retry-After / X-RateLimit-* 헤더가 붙지 않는다. Retry-After 는 gateway 의 429
    (deploy/nginx.conf 의 @rate_limited)에만 붙는다.
    """
    limit = _limit_text(request, exc)
    response = JSONResponse(
        status_code=429,
        content={
            "detail": "요청이 너무 많아요. 잠시 후 다시 시도하세요."
            + (f" ({limit})" if limit else "")
        },
    )
    # decorator 가 요청 처리 중 set 한 한도 정보. 방어적으로 존재 확인 후 _inject_headers 를
    # 부른다 — headers_enabled=False 라 응답을 헤더 없이 그대로 돌려받는다.
    view_rate_limit = getattr(request.state, "view_rate_limit", None)
    if view_rate_limit is not None:
        response = request.app.state.limiter._inject_headers(response, view_rate_limit)
    return response
