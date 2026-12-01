"""오류 문구를 사용자 말로(견고성 점검 R-P2-6, 계약 v2 §5-1, 2026-12-01 feat/ui-final).

FAKE_ML 픽스처. HTTP 상태와 헤더는 그대로이고 detail 문장만 바뀐다: 빈 입력·유형 값(필드 이름
없이), 아주 큰 이미지(헤더가 아니라 크기), 검증 오류(pydantic 영어 목록 대신 한국어 문장 하나),
허용하지 않는 메서드(405).
"""

from __future__ import annotations

import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.src.api import search
from backend.src.core import config, validation
from backend.src.main import app, validation_detail


@pytest.fixture(scope="module")
def client(fake_ml_mode):
    if not fake_ml_mode:
        pytest.skip("FAKE_ML 픽스처 전용 테스트")
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def reset_rate_limiter():
    from backend.src.core.ratelimit import limiter

    limiter.reset()


def test_empty_query_and_type_override_speak_plain_words(client):
    empty = client.post("/search/v2", data={"name": "  "})
    assert (empty.status_code, empty.json()["detail"]) == (400, search.EMPTY_QUERY_DETAIL)
    assert search.EMPTY_QUERY_DETAIL == "로고·상표 이름·업종 중 하나는 넣어 주세요."
    typed = client.post("/search/v2", data={"name": "x", "type_override": "unknown"})
    assert (typed.status_code, typed.json()["detail"]) == (422, search.TYPE_OVERRIDE_DETAIL)
    for detail in (search.EMPTY_QUERY_DETAIL, search.TYPE_OVERRIDE_DETAIL):
        assert not any(field in detail for field in ("image", "goods_codes", "type_override"))


def test_huge_image_says_it_is_too_large(client):
    buffer = io.BytesIO()
    Image.new("1", (20000, 20000)).save(buffer, "PNG")  # Pillow 가 연 자리에서 거절하는 크기
    files = {"image": ("big.png", buffer.getvalue(), "image/png")}
    response = client.post("/search/v2", files=files)
    assert response.status_code == 400
    assert response.json()["detail"] == validation.TOO_LARGE_DETAIL
    assert f"{config.MAX_IMAGE_DIM}픽셀" in validation.TOO_LARGE_DETAIL


@pytest.mark.parametrize("query", ["top_k=0", "top_k=21", "top_k=abc"])
def test_top_k_errors_are_one_korean_sentence(client, query):
    response = client.post(f"/search/v2?{query}", data={"name": "x"})
    assert response.status_code == 422
    assert response.json()["detail"] == search.TOP_K_DETAIL


def test_other_validation_errors_are_korean_sentences(client):
    goods = client.get("/goods/search", params={"q": "커피", "limit": 0})
    assert (goods.status_code, goods.json()["detail"]) == (422, "limit는 1 이상이어야 해요.")
    phonetic = client.post("/phonetic-search", json={"name": "x", "top_k": 0})
    assert phonetic.status_code == 422
    assert phonetic.json()["detail"] == "top_k는 1 이상이어야 해요."
    broken = client.post("/phonetic-search", content=b"{",
                         headers={"content-type": "application/json"})
    assert broken.status_code == 422
    assert broken.json()["detail"] == "요청 본문이 JSON 형식에 맞지 않아요."


def test_validation_detail_rules():
    assert validation_detail("/x", [{"type": "missing", "loc": ("body", "name")}]) == \
        "name는 꼭 넣어야 해요."
    assert validation_detail("/x", [{"type": "string_too_long", "loc": ("body", "name"),
                                     "ctx": {"max_length": 100}}]) == "name는 100자 이하여야 해요."
    assert validation_detail("/x", [{"type": "weird", "loc": ("query", "q")}]) == \
        "q는 형식이 맞지 않아요."
    assert validation_detail("/x", []) == "요청 내용이 형식에 맞지 않아요(형식이 맞지 않아요)."


def test_method_not_allowed_keeps_status_and_allow_header(client):
    response = client.get("/search/v2")
    assert response.status_code == 405
    assert response.headers["allow"] == "POST"
    assert response.json()["detail"] == (
        "이 주소에는 GET 요청을 보낼 수 없어요. POST 요청만 받아요.")


def test_other_http_errors_are_unchanged(client):
    response = client.get("/no-such-path")
    assert (response.status_code, response.json()) == (404, {"detail": "Not Found"})
