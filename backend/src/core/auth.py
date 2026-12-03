"""정적 X-API-Key 인증 의존성 — R12 시연 하드닝.

감사보고서 작업3 1-1: 전 엔드포인트 무인증 개방 → 외부 시연 URL 이 생기는
순간 차단 요건. 유저 시스템이 없으므로 JWT/OAuth 대신 정적 키 1개로 처리한다
(감사보고서 '하지 말 것' 목록).

활성 조건: 환경변수 MARKLENS_API_KEY(=config.API_KEY)가 설정된 경우에만 검증.
미설정이면 완전 비활성 — 기존처럼 무인증 개방(로컬 개발 편의).

적용 범위(main.py 에서 라우터/라우트별 Depends 주입):
- 보호: /health 를 뺀 모든 라우터 — /search/v2, /name-check, /phonetic-search,
        /semantic-search, /goods/search·/goods/classes.
        /images 도 활성(PUBLIC_RESULT_IMAGES) 시 같은 키로 보호된다 — BFF 가
        서버 측에서 키를 실어 프록시하므로 브라우저는 키를 알 필요가 없다.
- 제외: /health(로드밸런서·부하테스트가 키 없이 폴링해야 함),
        /docs·/openapi.json·/redoc(개발·시험에서만 열린다 — production 에서는
        main.api_docs_kwargs 가 문서 주소를 끈다).
  → 제외는 '이 의존성을 주입하지 않는 것'으로 자연히 처리된다(별도 예외 목록 불필요).
"""

import secrets

from fastapi import Header, HTTPException, status

from . import config

# 검증할 헤더 이름. FastAPI 는 파라미터명 x_api_key → 헤더 x-api-key(대소문자 무시)로 매핑.
API_KEY_HEADER = "X-API-Key"


async def require_api_key(x_api_key: str | None = Header(default=None)) -> None:
    """MARKLENS_API_KEY 설정 시 X-API-Key 헤더 일치를 요구한다.

    - 키 미설정: 즉시 통과(인증 비활성).
    - 키 설정 + 헤더 누락/불일치: 401.
    - 키 설정 + 헤더 일치: 통과.
    """
    expected = config.API_KEY
    if not expected:
        return  # 키 미설정 → 인증 비활성 (로컬 개발 기본)
    # 상수시간 비교 — 정적 키 1개지만 타이밍 비교 회피는 공짜다.
    # 바이트로 비교 — 헤더는 latin-1 로 읽힌 글자열이라 원래 바이트로(비ASCII 글자열은 TypeError)
    if x_api_key is None or not secrets.compare_digest(
        x_api_key.encode("latin-1", "replace"), expected.encode("utf-8")
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="유효한 X-API-Key 헤더가 필요해요.",
        )
