"""처리되지 않은 예외(전역 500 처리기)에도 요청 ID 가 이어지는지.

전역 Exception 처리기는 Starlette 가 가장 바깥 ServerErrorMiddleware 에서 부르므로
RequestIdMiddleware 가 끝난 뒤에 돈다. 실제 앱(backend.src.main.app)에서 처리되지 않은 예외를 내고,
응답 헤더 X-Request-ID 와 "처리되지 않은 예외" 로그 줄의 요청 ID 가 같은지 본다. 예외가 엔진 앞(본문
읽기)에서 나므로 lifespan(엔진 적재)은 띄우지 않는다. 실제 CLIP·KIPRIS 호출 없음.
"""

import logging
import re

import pytest
from fastapi.testclient import TestClient

from backend.src.api import search
from backend.src.core import config
from backend.src.core.ratelimit import limiter
from backend.src.core.request_id import RequestIdLogFilter, request_id_var
from backend.src.main import app
from backend.src.main import logger as main_logger

SERVER_ERROR_DETAIL = "서버 내부 오류가 발생했어요. 로그의 요청 ID로 문의하세요."
UNHANDLED_LOG_PREFIX = "처리되지 않은 예외"


class _RequestIdRecords(logging.Handler):
    """운영 로그 처리기(logging_conf)와 같은 RequestIdLogFilter 를 달고 레코드를 모은다."""

    def __init__(self) -> None:
        super().__init__()
        self.addFilter(RequestIdLogFilter())
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)

    def unhandled_ids(self) -> list[str]:
        return [record.request_id for record in self.records
                if record.getMessage().startswith(UNHANDLED_LOG_PREFIX)]


@pytest.fixture
def unhandled(monkeypatch):
    """/search/v2 가 본문을 읽는 자리에서 RuntimeError 를 낸다. 이 자리는 엔드포인트의 예외 변환
    try 밖이라(엔진 예외는 엔드포인트가 HTTPException 500 으로 바꾼다) 전역 처리기까지 올라간다."""

    async def broken_read_form(request):
        raise RuntimeError("boom")

    monkeypatch.setattr(search, "_read_form", broken_read_form)
    monkeypatch.setattr(config, "API_KEY", "")
    limiter.reset()
    records = _RequestIdRecords()
    main_logger.addHandler(records)
    try:
        yield records
    finally:
        main_logger.removeHandler(records)
        limiter.reset()


def _client(asgi=app) -> TestClient:
    return TestClient(asgi, raise_server_exceptions=False)


def test_unhandled_500_keeps_incoming_request_id(unhandled):
    response = _client().post("/search/v2", data={"name": "더미상표1"},
                              headers={"X-Request-ID": "t-500"})

    assert response.status_code == 500
    assert response.json() == {"detail": SERVER_ERROR_DETAIL}
    assert response.headers.get("X-Request-ID") == "t-500"
    assert unhandled.unhandled_ids() == ["t-500"]


def test_unhandled_500_without_incoming_id_uses_generated_one(unhandled):
    response = _client().post("/search/v2", data={"name": "더미상표1"})

    assert response.status_code == 500
    generated = response.headers.get("X-Request-ID", "")
    assert re.fullmatch(r"[0-9a-f]{8}", generated)
    assert unhandled.unhandled_ids() == [generated]


def test_request_id_context_is_back_to_default_after_handler(unhandled):
    """처리기가 되살린 요청 ID 는 로그를 남기는 동안만 — 앱을 빠져나온 뒤(같은 작업 안)의 컨텍스트는
    기본값 "-" 라 다음 요청으로 새지 않는다."""
    after_app = []

    async def outer(scope, receive, send):
        try:
            await app(scope, receive, send)
        finally:
            after_app.append(request_id_var.get())

    response = _client(outer).post("/search/v2", data={"name": "더미상표1"},
                                   headers={"X-Request-ID": "t-500"})

    assert response.status_code == 500
    assert after_app == ["-"]
    assert request_id_var.get() == "-"
