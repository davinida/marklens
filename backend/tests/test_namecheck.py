"""상표명 확인 API 계약 테스트. 외부 네트워크를 사용하지 않는다."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor

from cachetools import TTLCache
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.src.api import namecheck
from backend.src.core import engine, kipris_client, storage


def _reset_cache(monkeypatch):
    monkeypatch.setattr(namecheck, "_cache", TTLCache(maxsize=16, ttl=60))
    monkeypatch.setattr(
        engine, "lookup_trademarks_by_application_numbers", lambda numbers: {}
    )


def test_engine_file_lookup_normalizes_application_number(monkeypatch):
    trademark = {
        "출원번호": "40-2021-0000001",
        "이미지파일": "4020210000001.png",
    }
    monkeypatch.setattr(engine.state, "ready", True)
    monkeypatch.setattr(engine.state, "storage_mode", "file")
    monkeypatch.setattr(
        engine.state, "trademark_lookup", {"4020210000001.png": trademark}
    )

    result = engine.lookup_trademarks_by_application_numbers(
        ["4020210000001", "invalid"]
    )

    assert result == {"4020210000001": trademark}


def test_openapi_exposes_post_body_and_get_is_removed():
    app = FastAPI()
    app.include_router(namecheck.router)
    openapi = app.openapi()
    operations = openapi["paths"]["/name-check"]

    assert "requestBody" in operations["post"]
    assert operations["post"].get("deprecated") is not True
    # deprecated GET 호환 경로는 한 릴리스 유지 후 제거됨(질의가 URL 로그에 남는 문제)
    assert "get" not in operations
    candidate_properties = openapi["components"]["schemas"]["NameCheckCandidate"][
        "properties"
    ]
    assert {
        "application_number",
        "registration_number",
        "application_date",
        "registration_date",
        "title",
        "status",
        "mark_type",
        "applicant",
        "right_holder",
        "nice_classes",
        "vienna_codes",
        "similarity_codes",
        "exact_title_match",
        "is_registered",
        "local_image_url",
    } == set(candidate_properties)


def test_complete_name_check_response_and_cache(monkeypatch):
    _reset_cache(monkeypatch)
    result = kipris_client.NameSearchResult(
        items=[{"Title": "마크렌즈", "ApplicationStatus": "등록"}],
        total_found=1,
        complete=True,
    )
    calls = []
    monkeypatch.setattr(
        kipris_client,
        "name_match_search",
        lambda query: (calls.append(query), result)[1],
    )

    first = namecheck._run_name_check("  마크렌즈  ")
    second = namecheck._run_name_check("마크렌즈")

    assert calls == ["마크렌즈"]
    assert first.complete is True
    assert first.scanned_count == 1
    assert first.total_found == 1
    assert first.cached is False
    assert second.cached is True
    assert second.checked_at == first.checked_at
    assert second.source == namecheck.SOURCE_NAME
    assert "1건" in first.message
    assert first.exact_title_count == 1
    assert first.status_counts == {"등록": 1}
    assert first.candidates_returned == 1
    assert first.candidates_truncated is False


def test_distinct_name_forms_do_not_share_cache_without_provider_equivalence(monkeypatch):
    _reset_cache(monkeypatch)
    result = kipris_client.NameSearchResult(
        items=[{"Title": "BBQ", "ApplicationStatus": "등록"}],
        total_found=1,
        complete=True,
    )
    calls: list[str] = []
    monkeypatch.setattr(
        kipris_client,
        "name_match_search",
        lambda query: (calls.append(query), result)[1],
    )

    full_width = namecheck._run_name_check("ＢＢＱ")
    lower_case = namecheck._run_name_check("bbq")
    trimmed = namecheck._run_name_check("  BBQ  ")
    exact_repeat = namecheck._run_name_check("BBQ")

    assert calls == ["ＢＢＱ", "bbq", "BBQ"]
    assert full_width.query == "ＢＢＱ" and full_width.cached is False
    assert lower_case.query == "bbq" and lower_case.cached is False
    assert trimmed.query == "BBQ" and trimmed.cached is False
    assert exact_repeat.query == "BBQ" and exact_repeat.cached is True
    assert all(
        response.exact_registered_count == 1
        for response in (full_width, lower_case, trimmed, exact_repeat)
    )


def test_concurrent_same_name_uses_single_upstream_call(monkeypatch):
    _reset_cache(monkeypatch)
    result = kipris_client.NameSearchResult([], 0, True)
    entered = threading.Event()
    calls = []

    def slow_search(query):
        calls.append(query)
        entered.set()
        time.sleep(0.05)
        return result

    monkeypatch.setattr(kipris_client, "name_match_search", slow_search)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(namecheck._run_name_check, "동시요청")
        assert entered.wait(timeout=1)
        second = pool.submit(namecheck._run_name_check, "동시요청")
        responses = [first.result(timeout=2), second.result(timeout=2)]

    assert calls == ["동시요청"]
    assert sorted(response.cached for response in responses) == [False, True]


def test_concurrent_distinct_names_are_not_serialized(monkeypatch):
    """전역 락 시절엔 서로 다른 질의도 줄 서서 기다렸다 — per-key 락 회귀 방지."""
    _reset_cache(monkeypatch)
    result = kipris_client.NameSearchResult([], 0, True)
    slow_entered = threading.Event()
    release_slow = threading.Event()
    calls = []

    def blocking_search(query):
        calls.append(query)
        if query == "느린질의":
            slow_entered.set()
            assert release_slow.wait(timeout=2)
        return result

    monkeypatch.setattr(kipris_client, "name_match_search", blocking_search)
    with ThreadPoolExecutor(max_workers=2) as pool:
        slow = pool.submit(namecheck._run_name_check, "느린질의")
        assert slow_entered.wait(timeout=1)
        # 느린 질의가 업스트림을 잡고 있는 동안에도 다른 질의는 완료돼야 한다
        fast_response = pool.submit(namecheck._run_name_check, "빠른질의").result(
            timeout=2
        )
        release_slow.set()
        slow_response = slow.result(timeout=2)

    assert sorted(calls) == ["느린질의", "빠른질의"]
    assert fast_response.cached is False and slow_response.cached is False
    # 사용이 끝난 질의 키 락은 참조 계수로 회수되어 무한 성장하지 않는다
    assert namecheck._upstream_locks == {}


def test_cache_expires_when_index_is_republished(monkeypatch):
    """캐시 키에 게시 토큰(load_token)이 섞여, 재게시 후 이전 항목을 반환하지 않는다."""
    _reset_cache(monkeypatch)
    result = kipris_client.NameSearchResult([], 0, True)
    calls = []
    monkeypatch.setattr(
        kipris_client,
        "name_match_search",
        lambda query: (calls.append(query), result)[1],
    )
    monkeypatch.setattr(engine.state, "load_token", "generation-1")

    namecheck._run_name_check("재게시질의")
    cached = namecheck._run_name_check("재게시질의")
    assert cached.cached is True and len(calls) == 1

    monkeypatch.setattr(engine.state, "load_token", "generation-2")
    refreshed = namecheck._run_name_check("재게시질의")
    assert refreshed.cached is False and len(calls) == 2


def test_post_route_accepts_json_body(monkeypatch):
    _reset_cache(monkeypatch)
    monkeypatch.setattr(
        kipris_client,
        "name_match_search",
        lambda query: kipris_client.NameSearchResult([], 0, True),
    )
    app = FastAPI()
    app.state.limiter = namecheck.limiter
    app.include_router(namecheck.router)

    with TestClient(app) as client:
        response = client.post("/name-check", json={"name": "마크렌즈"})

    assert response.status_code == 200
    assert response.json()["query"] == "마크렌즈"
    assert response.json()["complete"] is True


def test_candidates_expose_allowlisted_bibliography_and_local_image(monkeypatch):
    _reset_cache(monkeypatch)
    items = [
        {
            "ApplicationNumber": "40-2021-0000001",
            "RegistrationNumber": "4012340000",
            "ApplicationDate": "20210105",
            "RegistrationDate": "20230519",
            "Title": "BBQ",
            "ApplicationStatus": "등록",
            "TrademarkDivisionCode": "도형복합",
            "ApplicantName": "주식회사 제너시스비비큐",
            "RegistrationRightholderName": "주식회사 제너시스비비큐",
            "GoodClassificationCode": ["29", "43"],
            "ViennaCode": ["260101"],
            "SimilarCode": ["G0701", "S120602"],
            # 일회성 원천 URL은 절대 API 응답에 그대로 노출하지 않는다.
            "ImagePath": "http://plus.kipris.or.kr/fileToss.jsp?arg=secret",
            "ThumbnailPath": "http://plus.kipris.or.kr/fileToss.jsp?arg=thumb",
        }
    ]
    monkeypatch.setattr(
        kipris_client,
        "name_match_search",
        lambda query: kipris_client.NameSearchResult(items, 1, True),
    )
    monkeypatch.setattr(
        engine,
        "lookup_trademarks_by_application_numbers",
        lambda numbers: {
            "4020210000001": {
                "출원번호": "4020210000001",
                "이미지파일": "4020210000001.png",
            }
        },
    )
    monkeypatch.setattr(
        engine.state, "image_path_set", {"4020210000001.png"}
    )
    monkeypatch.setattr(storage, "public_url", lambda key: f"/images/{key}")

    response = namecheck._run_name_check("bbq")
    payload = response.model_dump(mode="json")

    assert payload["status_counts"] == {"등록": 1}
    assert payload["exact_title_count"] == 1
    assert payload["candidates_returned"] == 1
    candidate = payload["candidates"][0]
    assert candidate == {
        "application_number": "4020210000001",
        "registration_number": "4012340000",
        "application_date": "20210105",
        "registration_date": "20230519",
        "title": "BBQ",
        "status": "등록",
        "mark_type": "도형복합",
        "applicant": "주식회사 제너시스비비큐",
        "right_holder": "주식회사 제너시스비비큐",
        "nice_classes": ["29", "43"],
        "vienna_codes": ["260101"],
        "similarity_codes": ["G0701", "S120602"],
        "exact_title_match": True,
        "is_registered": True,
        "local_image_url": "/images/4020210000001.png",
    }
    encoded = response.model_dump_json()
    assert "fileToss.jsp" not in encoded
    assert "ImagePath" not in encoded
    assert "ThumbnailPath" not in encoded


def test_candidate_limit_prioritizes_exact_matches(monkeypatch):
    _reset_cache(monkeypatch)
    monkeypatch.setattr(namecheck, "CANDIDATE_LIMIT", 2)
    items = [
        {"Title": "BBQ CHICKEN", "ApplicationStatus": "등록"},
        {"Title": "BBQ", "ApplicationStatus": "거절"},
        {"Title": "bbq", "ApplicationStatus": "등록"},
    ]
    monkeypatch.setattr(
        kipris_client,
        "name_match_search",
        lambda query: kipris_client.NameSearchResult(items, 3, True),
    )

    response = namecheck._run_name_check("BBQ")

    assert [candidate.title for candidate in response.candidates] == ["bbq", "BBQ"]
    assert response.candidates_returned == 2
    assert response.candidates_truncated is True
    assert response.scanned_count == 3
    assert response.exact_title_count == 2


def test_upstream_image_is_not_used_without_local_index_match(monkeypatch):
    _reset_cache(monkeypatch)
    monkeypatch.setattr(
        kipris_client,
        "name_match_search",
        lambda query: kipris_client.NameSearchResult(
            [
                {
                    "ApplicationNumber": "4020210000001",
                    "Title": "BBQ",
                    "ApplicationStatus": "등록",
                    "ImagePath": "https://plus.kipris.or.kr/fileToss.jsp?arg=opaque",
                }
            ],
            1,
            True,
        ),
    )

    response = namecheck._run_name_check("BBQ")

    assert response.candidates[0].local_image_url is None


def test_local_image_lookup_failure_keeps_kipris_candidates(monkeypatch):
    _reset_cache(monkeypatch)
    monkeypatch.setattr(
        kipris_client,
        "name_match_search",
        lambda query: kipris_client.NameSearchResult(
            [
                {
                    "ApplicationNumber": "4020210000001",
                    "Title": "BBQ",
                    "ApplicationStatus": "등록",
                }
            ],
            1,
            True,
        ),
    )

    def fail_lookup(_numbers):
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(engine, "lookup_trademarks_by_application_numbers", fail_lookup)

    response = namecheck._run_name_check("BBQ")

    assert response.total_found == 1
    assert response.candidates[0].title == "BBQ"
    assert response.candidates[0].local_image_url is None


def test_incomplete_result_uses_neutral_message(monkeypatch):
    _reset_cache(monkeypatch)
    monkeypatch.setattr(
        kipris_client,
        "name_match_search",
        lambda query: kipris_client.NameSearchResult([], 200, False),
    )

    response = namecheck._run_name_check("확인중")

    assert response.complete is False
    assert response.scanned_count == 0
    assert "확정할 수 없어요" in response.message
    assert "발견되지 않았어요" not in response.message


def test_incomplete_result_reports_confirmed_match_as_minimum(monkeypatch):
    _reset_cache(monkeypatch)
    monkeypatch.setattr(
        kipris_client,
        "name_match_search",
        lambda query: kipris_client.NameSearchResult(
            [{"Title": "BBQ", "ApplicationStatus": "등록"}],
            700,
            False,
        ),
    )

    response = namecheck._run_name_check("BBQ")

    assert response.exact_registered_count == 1
    assert "최소 1건" in response.message
    assert "전체 건수는 확정할 수 없어요" in response.message


def test_message_distinguishes_exact_nonregistered_from_registered_contains(monkeypatch):
    _reset_cache(monkeypatch)
    monkeypatch.setattr(
        kipris_client,
        "name_match_search",
        lambda query: kipris_client.NameSearchResult(
            [
                {"Title": "BBQ", "ApplicationStatus": "거절"},
                {"Title": "BBQ CHICKEN", "ApplicationStatus": "등록"},
            ],
            2,
            True,
        ),
    )

    response = namecheck._run_name_check("BBQ")

    assert response.exact_title_count == 1
    assert response.exact_registered_count == 0
    assert response.registered_count == 1
    assert "정확히 같은 등록 상표 이름은 없지만" in response.message
    assert "정확히 같은 이름은 없지만" not in response.message


def test_configuration_error_maps_to_503(monkeypatch):
    _reset_cache(monkeypatch)

    def fail(_query):
        raise kipris_client.KiprisConfigError("KIPRIS 설정 오류")

    monkeypatch.setattr(kipris_client, "name_match_search", fail)

    try:
        namecheck._run_name_check("마크렌즈")
    except HTTPException as exc:
        assert exc.status_code == 503
        assert exc.detail == "KIPRIS 상표 이름 확인 서비스가 준비되지 않았어요."
    else:
        raise AssertionError("KiprisConfigError가 HTTP 503으로 변환되지 않았습니다.")


# ---- 한도와 오류의 세 경로(2026-11-30 — KIPRIS 를 부르지 않는다) ---------------------------------

LIMIT_XML = ("<response><header><resultCode>22</resultCode>"
             "<resultMsg>LIMITED_NUMBER_OF_SERVICE_REQUESTS_EXCEEDS_ERROR</resultMsg>"
             "</header></response>")


def _status_and_detail(monkeypatch, fail) -> tuple[int, str]:
    _reset_cache(monkeypatch)
    monkeypatch.setattr(kipris_client, "name_match_search", fail)
    try:
        namecheck._run_name_check("마크렌즈")
    except HTTPException as exc:
        return exc.status_code, exc.detail
    raise AssertionError("HTTPException 이 나지 않았습니다.")


def test_limit_code_response_without_body_is_read_as_the_limit_code():
    """KIPRIS 한도 초과 응답은 body 없이 온다 — 그 코드를 읽기 전에 "body가 없습니다"로 떨어지지
    않는다. 정상 코드인데 body 가 없으면 예전처럼 프로토콜 오류."""
    try:
        kipris_client.check_result_code(LIMIT_XML)
    except kipris_client.KiprisError as exc:
        assert not isinstance(exc, kipris_client.KiprisProtocolError)
        assert exc.result_code == kipris_client.RESULT_CODE_LIMIT_EXCEEDED == "22"
    else:
        raise AssertionError("한도 초과 코드가 오류가 되지 않았습니다.")
    ok_without_body = "<response><header><resultCode>00</resultCode></header></response>"
    try:
        kipris_client.check_result_code(ok_without_body)
    except kipris_client.KiprisProtocolError as exc:
        assert "body" in str(exc)
    else:
        raise AssertionError("body 없는 정상 응답이 통과했습니다.")


def test_kipris_server_limit_maps_to_429_with_its_own_message(monkeypatch):
    def fail(_query):
        kipris_client.check_result_code(LIMIT_XML)  # 실제 오류 응답 꼴에서 나는 예외 그대로
        raise AssertionError("unreachable")

    status_code, detail = _status_and_detail(monkeypatch, fail)
    assert status_code == 429
    assert detail == ("KIPRIS 이번 달 조회 한도를 다 써서 지금은 이름을 확인할 수 없어요. "
                      "매달 1일에 초기화돼요.")


def test_local_budget_keeps_the_local_message(monkeypatch):
    def fail(_query):
        raise kipris_client.CallBudgetExceeded("월 예산 초과")

    status_code, detail = _status_and_detail(monkeypatch, fail)
    assert status_code == 429 and detail != namecheck.KIPRIS_LIMIT_MESSAGE
    assert detail == namecheck.BUDGET_LIMIT_MESSAGE
    # 해요체 한 문장, 언제 다시 되는지는 약속하지 않는다(2026-12-02 동결 정리)
    assert detail.endswith("요.") and detail.count(". ") == 0
    assert "초기화" not in detail and "한도" not in detail


def test_other_kipris_errors_stay_502(monkeypatch):
    def fail(_query):
        raise kipris_client.KiprisError("KIPRIS 오류 resultCode=99", result_code="99")

    status_code, detail = _status_and_detail(monkeypatch, fail)
    assert status_code == 502
    assert detail == "KIPRIS 상표 이름 확인 서비스 응답을 확인하지 못했어요."
