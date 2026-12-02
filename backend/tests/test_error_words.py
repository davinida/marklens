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
from backend.src.main import (
    NOT_FOUND_DETAIL,
    VALUE_FORMAT_DETAIL,
    api_docs_kwargs,
    app,
    validation_detail,
)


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


GOODS = "/goods/search"


@pytest.mark.parametrize(("method", "path", "kwargs", "detail"), [
    ("get", GOODS, {"params": {"q": "커피", "limit": 0}}, "결과 개수는 1 이상이어야 해요."),
    ("get", GOODS, {"params": {"q": "커피", "offset": -1}}, "시작 위치는 0 이상이어야 해요."),
    ("get", GOODS, {"params": {"nice_class": 46}}, "류 번호는 45 이하여야 해요."),
    ("get", GOODS, {"params": {"q": "가" * 51}}, "상품 검색어는 50자 이하여야 해요."),
    ("get", GOODS, {"params": {"q": "커피", "limit": "x"}}, "결과 개수는 숫자로 넣어 주세요."),
    ("post", "/phonetic-search", {"json": {"name": "x", "top_k": 0}},
     "결과 개수는 1 이상이어야 해요."),
    ("post", "/semantic-search", {"json": {"name": "x", "top_k": 6}},
     "결과 개수는 5 이하여야 해요."),
    ("post", "/phonetic-search", {"json": {"name": ""}}, "상표 이름은 1자 이상이어야 해요."),
    ("post", "/name-check", {"json": {}}, "상표 이름은 꼭 넣어 주세요."),
    ("post", "/name-check", {"json": {"name": 3}}, "상표 이름은 글자로 보내 주세요."),
    ("post", "/phonetic-search", {"content": b"{", "headers": {"content-type": "application/json"}},
     validation.UNREADABLE_REQUEST_DETAIL),
    ("post", "/phonetic-search", {"json": [1]}, validation.UNREADABLE_REQUEST_DETAIL),
])
def test_other_validation_errors_use_screen_words(client, method, path, kwargs, detail):
    """다른 엔드포인트의 검증 오류도 필드 이름 대신 화면의 말(2026-12-01) — 상태 코드 422 그대로."""
    response = getattr(client, method)(path, **kwargs)
    assert (response.status_code, response.json()["detail"]) == (422, detail)
    for field in ("limit", "offset", "nice_class", "top_k", "name", "JSON", "q는"):
        assert field not in detail


def test_validation_detail_rules():
    assert validation_detail("/x", [{"type": "missing", "loc": ("body", "name")}]) == \
        "상표 이름은 꼭 넣어 주세요."
    assert validation_detail("/x", [{"type": "string_too_long", "loc": ("body", "name"),
                                     "ctx": {"max_length": 100}}]) == \
        "상표 이름은 100자 이하여야 해요."
    assert validation_detail("/x", [{"type": "weird", "loc": ("query", "q")}]) == \
        "상품 검색어는 형식에 맞지 않아요."
    # 화면의 말이 없는 필드는 이름을 말하지 않는다
    assert validation_detail("/x", [{"type": "int_parsing", "loc": ("query", "page")}]) == \
        VALUE_FORMAT_DETAIL
    assert validation_detail("/x", [{"type": "extra_forbidden", "loc": ("body", "foo")}]) == \
        VALUE_FORMAT_DETAIL
    assert validation_detail("/x", []) == VALUE_FORMAT_DETAIL
    assert validation_detail("/x", [{"type": "missing", "loc": ("body",)}]) == \
        validation.UNREADABLE_REQUEST_DETAIL


def test_method_not_allowed_keeps_status_and_allow_header(client):
    response = client.get("/search/v2")
    assert response.status_code == 405
    assert response.headers["allow"] == "POST"
    assert response.json()["detail"] == (
        "이 주소에는 GET 요청을 보낼 수 없어요. POST 요청만 받아요.")


def test_unknown_path_is_a_korean_404(client):
    """없는 주소의 기본 문구(Not Found)만 바꾼다 — 상태 코드 그대로(2026-12-01)."""
    response = client.get("/no-such-path")
    assert (response.status_code, response.json()) == (404, {"detail": NOT_FOUND_DETAIL})


# ---- 2026-12-01 fix/robustness-p2 — 남은 필드 이름·MIME 목록(R-P2-6), 운영의 API 문서(R-P2-4)


def _form(*fields):
    return [(name, (None, value)) for name, value in fields]


@pytest.mark.parametrize(("files", "status", "detail"), [
    (_form(("name", "a"), ("name", "b")), 422, "상표 이름은 한 번만 보낼 수 있어요."),
    (_form(("name", "a"), ("type_override", "도형"), ("type_override", "문자")), 422,
     "유형은 한 번만 보낼 수 있어요."),
    ([("name", ("a.txt", b"x", "text/plain"))], 422, "상표 이름은 글자로 보내 주세요."),
    ([("goods_codes", ("a.txt", b"x", "text/plain"))], 422, "유사군 코드는 글자로 보내 주세요."),
    (_form(("image", "not-a-file")), 415, search.IMAGE_NOT_FILE_DETAIL),
    (_form(("name", "가" * 101)), 422, search.NAME_TOO_LONG_DETAIL),
    (_form(("goods_codes", "G123")), 422, search.GOODS_CODES_DETAIL),
])
def test_field_messages_use_screen_words(client, files, status, detail):
    response = client.post("/search/v2", files=files)
    assert (response.status_code, response.json()["detail"]) == (status, detail)
    for field in ("image", "name", "type_override", "goods_codes"):
        assert field not in detail


def test_duplicate_image_says_logo(client):
    png = io.BytesIO()
    Image.new("RGB", (64, 64), "red").save(png, "PNG")
    files = [("image", ("a.png", png.getvalue(), "image/png")),
             ("image", ("b.png", png.getvalue(), "image/png"))]
    response = client.post("/search/v2", files=files)
    assert response.status_code == 422
    assert response.json()["detail"] == "로고는 한 번만 보낼 수 있어요."


def test_unsupported_image_type_does_not_list_mime_types(client):
    gif = io.BytesIO()
    Image.new("RGB", (64, 64), "blue").save(gif, "GIF")
    for content_type in ("image/gif", "image/png"):  # 헤더로 거절·내용(형식)으로 거절
        files = {"image": ("a.gif", gif.getvalue(), content_type)}
        response = client.post("/search/v2", files=files)
        assert response.status_code == 415
        assert response.json()["detail"] == validation.UNSUPPORTED_TYPE_DETAIL
        assert "image/" not in response.json()["detail"] and "허용" not in response.json()["detail"]


def test_api_docs_are_off_in_production():
    from fastapi import FastAPI

    assert api_docs_kwargs("production") == {"docs_url": None, "redoc_url": None,
                                             "openapi_url": None}
    with TestClient(FastAPI(**api_docs_kwargs("production"))) as production:
        for path in ("/docs", "/redoc", "/openapi.json"):
            assert production.get(path).status_code == 404
    with TestClient(FastAPI(**api_docs_kwargs("development"))) as development:
        for path in ("/docs", "/redoc", "/openapi.json"):
            assert development.get(path).status_code == 200
    assert api_docs_kwargs("test") == {}


# ---- 2026-12-01 fix/robustness-p2 2차 — 계약 공백의 위험해 보인 곳(G-1·G-4·G-6·G-8·G-9)·남은 문구


BOUNDARY = "marklens-test-boundary"


def _raw_multipart(*parts: tuple[str, bytes, str | None, str | None]) -> tuple[bytes, dict]:
    """(필드, 바이트, 파일 이름, Content-Type) — 바이트를 그대로 싣는다(잘못된 UTF-8·
    Content-Type 없음)."""
    body = b""
    for field, data, filename, content_type in parts:
        disposition = f'form-data; name="{field}"'
        if filename is not None:
            disposition += f'; filename="{filename}"'
        body += f"--{BOUNDARY}\r\nContent-Disposition: {disposition}\r\n".encode()
        if content_type is not None:
            body += f"Content-Type: {content_type}\r\n".encode()
        body += b"\r\n" + data + b"\r\n"
    body += f"--{BOUNDARY}--\r\n".encode()
    return body, {"content-type": f"multipart/form-data; boundary={BOUNDARY}"}


def _search_names(client, name_field: bytes) -> tuple[int, dict]:
    body, headers = _raw_multipart(("name", name_field, None, None))
    response = client.post("/search/v2", content=body, headers=headers)
    return response.status_code, response.json()


def _candidates(payload: dict) -> list:
    return [(c.get("application_number"), c.get("grade"), c.get("risk"))
            for c in payload.get("candidates", [])]


def test_control_characters_in_the_name_are_cleaned_like_the_relay(client):
    """G-1: ANSI 제어 시퀀스는 통째로, 탭·줄 바꿈은 공백, 나머지 제어 문자는 지운 뒤 — 같은 결과."""
    esc = chr(0x1B)
    status, plain = _search_names(client, "블루 커피".encode())
    assert status == 200
    for dirty in (f"{esc}[31m블루 커피{esc}[0m", "블루\t커피", "블루\n커피", f"블{chr(0)}루 커피",
                  f"블루 {chr(0x7F)}커피"):
        status, payload = _search_names(client, dirty.encode())
        assert status == 200, dirty
        assert _candidates(payload) == _candidates(plain), repr(dirty)


@pytest.mark.parametrize("raw", [
    b"\xff\xfe\xfd",                      # 잘못된 UTF-8 만
    "블루".encode() + b"\xc3",             # 끝이 잘린 UTF-8
    chr(0xFFFD).encode(),                   # 대체 문자만(브라우저가 바꿔 읽은 것)
    ("블루" + chr(0xFFFD) + "커피").encode(),  # 대체 문자가 든 이름
])
def test_unreadable_name_is_a_400(client, raw):
    """G-4: 이름을 UTF-8 로 엄격히 읽고 실패하면(대체 문자가 들어 있어도) 400 — 중계와 같은 문장."""
    status, payload = _search_names(client, raw)
    assert (status, payload["detail"]) == (400, validation.UNREADABLE_NAME_DETAIL)


def test_readable_latin_and_korean_names_are_not_rejected(client):
    """엄격히 읽어도 올바른 UTF-8 (é·한글·이모지)은 그대로 받는다."""
    for name in ("café", "블루커피", "😀 coffee"):
        status, _ = _search_names(client, name.encode())
        assert status == 200, name


def test_invalid_percent_encoding_in_an_urlencoded_name_is_a_400(client):
    response = client.post("/search/v2", content=b"name=%FF%FE",
                           headers={"content-type": "application/x-www-form-urlencoded"})
    assert (response.status_code, response.json()["detail"]) == (
        400, validation.UNREADABLE_NAME_DETAIL)


def test_unreadable_goods_codes_still_get_the_goods_message(client):
    """읽지 못한 글자 400 은 이름에만 — 다른 글자 필드는 원래 검사(유사군 코드 형식 422)."""
    body, headers = _raw_multipart(("goods_codes", b"G\xff", None, None))
    response = client.post("/search/v2", content=body, headers=headers)
    assert (response.status_code, response.json()["detail"]) == (422, search.GOODS_CODES_DETAIL)


@pytest.mark.parametrize("count,status", [(1000, 200), (1001, 400)])
def test_field_limit_is_1000_on_multipart_and_urlencoded(client, count, status):
    """G-6: 글자 필드 1,000개까지 — 넘으면 400 사용자 문장(중계와 같은 상한·문장)."""
    multipart = client.post("/search/v2", files=_form(*[("goods_codes", "G0101")] * count))
    body = "&".join(["goods_codes=G0101"] * count).encode()
    urlencoded = client.post("/search/v2", content=body,
                             headers={"content-type": "application/x-www-form-urlencoded"})
    for response in (multipart, urlencoded):
        assert response.status_code == status
        if status == 400:
            assert response.json()["detail"] == validation.FIELD_LIMIT_DETAIL


def test_image_without_content_type_is_a_415(client):
    """G-8: 이미지 파트에 Content-Type 이 없으면 415 — 중계와 같다(그 전에는 내용으로 판정해
    200)."""
    png = io.BytesIO()
    Image.new("RGB", (64, 64), "red").save(png, "PNG")
    body, headers = _raw_multipart(("image", png.getvalue(), "a.png", None))
    response = client.post("/search/v2", content=body, headers=headers)
    assert (response.status_code, response.json()["detail"]) == (
        415, validation.UNSUPPORTED_TYPE_DETAIL)


@pytest.mark.parametrize("content,headers", [
    ('{"name": "블루커피"}'.encode(), {"content-type": "application/json"}),
    ("name=블루커피".encode(), {"content-type": "text/plain"}),
    (b"", {}),
    (b"--x--", {"content-type": "multipart/form-data"}),  # 경계(boundary) 없음
])
def test_a_body_that_is_not_a_form_gets_the_relay_sentence(client, content, headers):
    """G-9: multipart·urlencoded 가 아닌 본문(Content-Type 없음 포함)과 읽지 못한 multipart 는 400 —
    중계와 같은 문장(그 전 API 는 빈 입력 문장·`multipart 폼을 읽을 수 없어요.`)."""
    response = client.post("/search/v2", content=content, headers=headers)
    assert (response.status_code, response.json()["detail"]) == (
        400, validation.UNREADABLE_REQUEST_DETAIL)


@pytest.mark.parametrize(("method", "path", "kwargs"), [
    ("post", "/search/v2", {"data": {"name": "블루커피"}}),
    ("post", "/phonetic-search", {"json": {"name": "블루커피"}}),
    ("post", "/semantic-search", {"json": {"name": "블루커피"}}),
])
def test_engine_not_ready_says_plain_words(client, monkeypatch, method, path, kwargs):
    """503 의 엔진 준비 전 문장 — 검색·발음·뜻이 같은 문장, 상태 코드 그대로(2026-12-01)."""
    from backend.src.core import engine

    monkeypatch.setattr(engine.state, "ready", False)
    response = getattr(client, method)(path, **kwargs)
    assert (response.status_code, response.json()["detail"]) == (
        503, validation.ENGINE_NOT_READY_DETAIL)
    assert "Engine" not in response.json()["detail"] and "초기화" not in response.json()["detail"]


def test_goods_search_without_query_or_class_uses_screen_words(client):
    response = client.get("/goods/search")
    assert response.status_code == 422
    assert response.json()["detail"] == "상품 검색어(1~50자)나 류 번호(1~45) 중 하나는 넣어 주세요."


# ---- 2026-12-02 chore/final-freeze — 남은 기술 용어 문장(한계 정리 U-13·O-8 의 남은 것)


def _png(size: int = 64) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (size, size), "green").save(buffer, "PNG")
    return buffer.getvalue()


def _no_jargon(detail: str) -> None:
    for word in ("인덱스", "캐시", "디코딩", "bytes", "There", "parsing"):
        assert word not in detail, (word, detail)


def test_empty_index_says_the_engine_sentence(client, monkeypatch):
    """색인이 비었을 때(503)도 엔진 준비 전 문장 — 상태 코드 그대로."""
    from types import SimpleNamespace

    monkeypatch.setattr(search.engine, "state",
                        SimpleNamespace(ready=True, index=SimpleNamespace(ntotal=0)))
    response = client.post("/search/v2", data={"name": "블루커피"})
    assert (response.status_code, response.json()["detail"]) == (
        503, validation.ENGINE_NOT_READY_DETAIL)


def test_phonetic_cache_not_ready_says_the_engine_sentence(client, monkeypatch):
    from backend.src.core import phonetic_search

    def not_ready(*_args, **_kwargs):
        raise RuntimeError("cache")

    monkeypatch.setattr(phonetic_search, "search", not_ready)
    response = client.post("/phonetic-search", json={"name": "블루커피"})
    assert (response.status_code, response.json()["detail"]) == (
        503, validation.ENGINE_NOT_READY_DETAIL)


def test_semantic_cache_not_ready_says_the_engine_sentence(client, monkeypatch):
    """캐시만 아직이면 엔진 준비 전 문장 하나 — 모델을 못 불러온 것 같은 다른 사유는 사유를
    붙인 그대로."""
    from backend.src.core import semantic_search

    def not_ready(*_args, **_kwargs):
        raise RuntimeError(validation.ENGINE_NOT_READY_DETAIL)

    monkeypatch.setattr(semantic_search.state, "enabled", True)
    monkeypatch.setattr(semantic_search.state, "error", "")
    monkeypatch.setattr(semantic_search, "search", not_ready)
    response = client.post("/semantic-search", json={"name": "블루커피"})
    assert (response.status_code, response.json()["detail"]) == (
        503, validation.ENGINE_NOT_READY_DETAIL)

    def broken(*_args, **_kwargs):
        raise RuntimeError("모델을 불러오지 못했어요.")

    monkeypatch.setattr(semantic_search, "search", broken)
    response = client.post("/semantic-search", json={"name": "블루커피"})
    assert response.json()["detail"] == "뜻 유사도 검색을 쓸 수 없어요. 모델을 불러오지 못했어요."


@pytest.mark.parametrize(("raw", "status"), [
    (b"not an image at all", 415),  # 이미지로 열리지 않음
    (_png()[:120], 400),  # 헤더는 열리지만 내용이 잘림
])
def test_unreadable_image_says_the_screen_sentence(client, raw, status):
    response = client.post("/search/v2", files={"image": ("a.png", raw, "image/png")})
    assert (response.status_code, response.json()["detail"]) == (
        status, validation.DAMAGED_IMAGE_DETAIL)
    _no_jargon(response.json()["detail"])


def test_too_big_file_says_the_limit_in_megabytes(client):
    raw = _png() + b"\0" * (config.MAX_UPLOAD_BYTES + 1 - len(_png()))
    response = client.post("/search/v2", files={"image": ("a.png", raw, "image/png")})
    assert (response.status_code, response.json()["detail"]) == (
        413, "파일이 너무 커요. 10MB 이하로 올려주세요.")
    assert validation.file_too_big_detail() == "파일이 너무 커요. 10MB 이하로 올려주세요."


@pytest.mark.parametrize("path", ["/name-check", "/phonetic-search", "/semantic-search"])
def test_unreadable_json_body_says_the_search_sentence(client, path):
    """JSON 본문의 잘못된 UTF-8 — FastAPI 기본 영어 문장 대신 통합 검색과 같은 문장(상태 400
    그대로)."""
    response = client.post(path, content=b'{"name": "\xff\xfe"}',
                           headers={"content-type": "application/json"})
    assert (response.status_code, response.json()["detail"]) == (
        400, validation.UNREADABLE_REQUEST_DETAIL)
