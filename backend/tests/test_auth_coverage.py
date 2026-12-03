"""실제 앱(backend.src.main.app)의 모든 라우트가 X-API-Key 인증 의존성을 거치는지 확인한다.

main.py 는 라우터마다 dependencies=[Depends(require_api_key)] 를 손으로 붙인다. 새 라우터를
붙이면서 이 의존성을 빠뜨리면 그 경로만 무인증으로 열리므로, 앱의 라우트 표를 펼쳐
/health 를 뺀 모든 APIRoute 의 의존성에 require_api_key 가 있는지 본다. 문서 경로
(/docs·/openapi.json·/redoc)는 APIRoute 가 아니라 자연히 빠진다.

라우트 표만 읽고 엔진은 띄우지 않는다(lifespan 미실행) — 가짜 ML 모드·실환경 모드 어디서나 돈다.
"""

from fastapi.routing import APIRoute, iter_route_contexts

from backend.src.core.auth import require_api_key
from backend.src.main import app

# 키 없이 열어 두는 경로 — 로드밸런서·부하 시험이 키 없이 상태를 폴링한다
UNAUTHENTICATED_PATHS = {"/health"}

# 키를 요구해야 하는 라우트 수의 하한 — 라우터 다섯(search·namecheck·phonetic_search·
# semantic_search·goods)이 만드는 6개. /images 는 MARKLENS_PUBLIC_RESULT_IMAGES 가 켜져 있을
# 때만 붙으므로 하한에 넣지 않는다. 라우트를 하나도 못 읽어 시험이 헛도는 것을 막는다.
MIN_PROTECTED_ROUTES = 6


def _api_routes() -> list[tuple[str, list[str], list]]:
    """앱의 APIRoute 를 (경로, 메서드, 의존성 call 목록)으로 펼친다.

    include_router 로 붙인 라우트는 app.routes 에 라우터 묶음으로 들어 있어, iter_route_contexts
    로 펼쳐야 라우터 단위 의존성과 라우트 단위 의존성을 합친 dependant 를 볼 수 있다.
    """
    routes = []
    for context in iter_route_contexts(app.routes):
        if not isinstance(context.original_route, APIRoute):
            continue
        calls = [dependency.call for dependency in context.dependant.dependencies]
        routes.append((context.path, sorted(context.methods or ()), calls))
    return routes


def test_every_route_except_health_requires_api_key():
    """/health 를 뺀 모든 APIRoute 의 의존성에 require_api_key 가 들어 있다."""
    protected = [route for route in _api_routes() if route[0] not in UNAUTHENTICATED_PATHS]

    missing = [
        f"{','.join(methods)} {path}"
        for path, methods, calls in protected
        if require_api_key not in calls
    ]
    assert not missing, f"require_api_key 가 빠진 라우트: {missing}"
    assert len(protected) >= MIN_PROTECTED_ROUTES, (
        f"키를 요구하는 라우트가 {len(protected)}개뿐 — 라우트 표를 제대로 읽지 못함: "
        f"{[path for path, _, _ in protected]}"
    )
