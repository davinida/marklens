"""POST /search/v2 — 이미지·상표명·지정상품 유사군 3입력 통합 검색(API 계약 v2)."""

import logging
import re

import anyio
import anyio.to_thread
from fastapi import APIRouter, HTTPException, Query, Request
from python_multipart.multipart import parse_options_header
from starlette.datastructures import FormData
from starlette.datastructures import UploadFile as StarletteUploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.formparsers import MultiPartException, MultiPartParser

from ..core import config, engine, multi_search, validation
from ..core.ratelimit import limiter
from ..schemas.search_v2 import SearchV2Response

router = APIRouter()
logger = logging.getLogger(__name__)

# 사용자에게 보이는 고정 문구(계약 v2 §5-1·§5-6, 견고성 점검 R-P1-1·R-P1-3)
BLANK_IMAGE_DETAIL = "이미지에서 로고를 찾지 못했어요. 로고가 보이는 이미지를 올려 주세요."
MODEL_NOT_READY_DETAIL = "위험도 모델을 준비하지 못했어요. 잠시 뒤 다시 시도해 주세요."
# 사용자 말로 — 필드 이름을 쓰지 않는다(견고성 점검 R-P2-6, 계약 v2 §5-1). 화면의 중계
# (frontend/app/api/search/v2/route.ts)도 같은 문장을 쓴다
EMPTY_QUERY_DETAIL = "로고·상표 이름·업종 중 하나는 넣어 주세요."
TYPE_OVERRIDE_DETAIL = "유형은 문자·도형·결합 중 하나로 골라 주세요."
TOP_K_DETAIL = "결과 개수는 1개에서 20개 사이여야 해요."  # 중계와 같은 문장
# 필드 이름 대신 화면의 말(계약 v2 §4-11) — 조사까지 붙인 주어
FIELD_SUBJECTS = {"image": "로고는", "name": "상표 이름은", "type_override": "유형은",
                  "goods_codes": "유사군 코드는"}
IMAGE_NOT_FILE_DETAIL = "로고는 이미지 파일로 보내 주세요."
NAME_TOO_LONG_DETAIL = "상표 이름은 100자 이하로 입력해 주세요."  # 중계와 같은 문장
# 중계와 같은 문장
GOODS_CODES_DETAIL = "유사군 코드는 G 또는 S와 숫자 4~6자리로, 최대 60개까지 입력해 주세요."
# 글자 필드·파일 수의 상한 — Starlette 기본과 같은 수, 중계도 같은 수(계약 v2 §5-8 G-6)
FORM_FIELD_LIMIT = 1000
REPLACEMENT_CHARACTER = chr(0xFFFD)  # 읽지 못한 글자 자리에 들어가는 대체 문자(U+FFFD)


class _StrictTextParser(MultiPartParser):
    """multipart 의 글자 필드를 본문의 charset(기본 UTF-8)으로 엄격히 읽어 본다 — Starlette 는
    읽지 못하면 Latin-1 로 바꿔 읽어 깨진 글자가 그대로 이름이 됐다(계약 v2 §5-8 G-4). 읽지 못한
    필드 이름을 모은다."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.unreadable: set[str] = set()

    def on_part_end(self) -> None:
        part = self._current_part
        if part.file is None:
            try:
                bytes(part.data).decode(self._charset)
            except (UnicodeDecodeError, LookupError):
                self.unreadable.add(part.field_name)
        super().on_part_end()


def _form_error(message: str) -> HTTPException:
    """폼 파서의 오류 → 사용자 문장 400(필드 수 상한과 그 밖의 읽기 실패)."""
    too_many = message.startswith(("Too many fields", "Too many files"))
    return HTTPException(400, validation.FIELD_LIMIT_DETAIL if too_many
                         else validation.UNREADABLE_REQUEST_DETAIL)


async def _read_form(request: Request) -> tuple[FormData, set[str]]:
    """본문을 폼으로 읽는다 — multipart(글자 필드는 엄격히)와 urlencoded 만. 그 밖의 본문
    (JSON·글·Content-Type 없음)은 400(중계와 같은 문장, 계약 v2 §5-8 G-9). 돌려주는 집합은 읽지
    못한 필드 이름."""
    content_type, _ = parse_options_header(request.headers.get("content-type"))
    try:
        if content_type == b"multipart/form-data":
            parser = _StrictTextParser(request.headers, request.stream(),
                                       max_files=FORM_FIELD_LIMIT, max_fields=FORM_FIELD_LIMIT)
            return await parser.parse(), parser.unreadable
        if content_type == b"application/x-www-form-urlencoded":
            return await request.form(max_fields=FORM_FIELD_LIMIT), set()
    except MultiPartException as exc:
        raise _form_error(exc.message) from None
    except StarletteHTTPException as exc:  # urlencoded 는 Starlette 가 파서 오류를 400 으로 올린다
        raise _form_error(str(exc.detail)) from None
    except Exception:
        raise HTTPException(400, validation.UNREADABLE_REQUEST_DETAIL) from None
    raise HTTPException(400, validation.UNREADABLE_REQUEST_DETAIL)


# CPU 바운드 검색의 동시 실행 상한 리미터.
# 이벤트 루프가 아닌 워커 스레드에서 실행되지만, CLIP 인코딩을 동시에 여러 개
# 돌리면 CPU 스래싱으로 전부 느려지므로 SEARCH_MAX_CONCURRENCY 로 묶는다.
# (이벤트 루프가 있어야 생성 가능한 anyio 버전이 있어 지연 생성)
_search_limiter: anyio.CapacityLimiter | None = None


def _get_search_limiter() -> anyio.CapacityLimiter:
    global _search_limiter
    if _search_limiter is None:
        _search_limiter = anyio.CapacityLimiter(config.SEARCH_MAX_CONCURRENCY)
    return _search_limiter


@router.post(
    "/search/v2", response_model=None,
    responses={200: {"model": SearchV2Response}},
    openapi_extra={"requestBody": {"content": {"multipart/form-data": {"schema": {
        "type": "object", "properties": {
            "image": {"type": "string", "format": "binary"},
            "name": {"type": "string", "maxLength": 100},
            "goods_codes": {"type": "array", "items": {"type": "string"}},
            "type_override": {"type": "string", "enum": ["문자", "도형", "결합"]},
        },
    }}}}},
)
@limiter.shared_limit(config.SEARCH_RATE_LIMIT, scope="search")
async def search_v2_endpoint(
    request: Request,
    top_k: int = Query(default=5, ge=1, le=20),
) -> dict:
    """통합 검색. 응답 모델은 문서용이며 엔진의 결과를 그대로 반환한다."""
    values = request.query_params.getlist("top_k")
    if len(values) > 1 or (values and not re.fullmatch(r"[0-9]+", values[0])):
        raise HTTPException(422, TOP_K_DETAIL)
    length = request.headers.get("content-length", "")
    if length.isdigit() and int(length) > config.MAX_UPLOAD_BYTES + 1024 * 1024:
        raise HTTPException(413, "요청 본문이 너무 커요.")
    form, unreadable = await _read_form(request)
    try:
        for field in ("image", "name", "type_override"):
            if len(form.getlist(field)) > 1:
                raise HTTPException(422, f"{FIELD_SUBJECTS[field]} 한 번만 보낼 수 있어요.")
        for field in ("name", "goods_codes", "type_override"):
            if any(not isinstance(value, str) for value in form.getlist(field)):
                raise HTTPException(422, f"{FIELD_SUBJECTS[field]} 글자로 보내 주세요.")
        image_file = form.get("image")
        if image_file is not None and not isinstance(image_file, StarletteUploadFile):
            raise HTTPException(415, IMAGE_NOT_FILE_DETAIL)
        # 읽지 못한 글자가 든 이름(잘못된 UTF-8·대체 문자 U+FFFD)은 400 — 중계와 같은 문장(G-4)
        raw_name = form.get("name") or ""
        if "name" in unreadable or REPLACEMENT_CHARACTER in raw_name:
            raise HTTPException(400, validation.UNREADABLE_NAME_DETAIL)
        # 서식 문자(Cf)·제어 문자(Cc) 정리·NFC — 엔진·상표명 확인과 같은 정리(R-P1-6·G-1)
        name = multi_search.clean_input_name(raw_name) or None
        if name and len(name) > 100:
            raise HTTPException(422, NAME_TOO_LONG_DETAIL)
        goods = list(dict.fromkeys(
            code.strip().upper()
            for value in form.getlist("goods_codes") for code in value.split(",")
            if code.strip()
        ))
        if len(goods) > 60 or any(not re.fullmatch(r"[GS][0-9]{4,6}", c) for c in goods):
            raise HTTPException(422, GOODS_CODES_DETAIL)
        override = form.get("type_override")
        if override is not None and override not in {"문자", "도형", "결합"}:
            raise HTTPException(422, TYPE_OVERRIDE_DETAIL)
        if image_file is None and not name and not goods:
            raise HTTPException(400, EMPTY_QUERY_DETAIL)
        if not engine.state.ready:
            raise HTTPException(503, validation.ENGINE_NOT_READY_DETAIL)
        if engine.state.index is None or int(engine.state.index.ntotal) == 0:
            raise HTTPException(503, validation.ENGINE_NOT_READY_DETAIL)
        if image_file is not None:
            validation.validate_content_type(image_file)
        async with _get_search_limiter():
            raw = None
            if image_file is not None:
                raw = await image_file.read(config.MAX_UPLOAD_BYTES + 1)
                validation.validate_upload_size(raw)

            def decode_and_search_v2() -> dict:
                try:
                    image = validation.validate_and_decode(raw) if raw is not None else None
                except ValueError:
                    raise HTTPException(400, validation.DAMAGED_IMAGE_DETAIL) from None
                # OCR timeout 후에도 엔진의 작업자가 같은 PIL 객체를 사용할 수 있다.
                # 수명은 엔진/작업자의 참조에 맡기고 응답 시점에 닫지 않는다.
                return engine.multi_search(
                    image=image, name=name, goods_codes=goods or None,
                    type_override=override, top_k=top_k,
                ).to_dict()

            return await anyio.to_thread.run_sync(decode_and_search_v2)
    except HTTPException:
        raise
    except multi_search.EmptyQueryError:
        raise HTTPException(400, EMPTY_QUERY_DETAIL) from None
    except multi_search.BlankImageError:
        # 완전 투명·거의 한 가지 색 — 콘텐츠 품질은 400(계약 v2 §5-1). ValueError 보다 먼저
        raise HTTPException(400, BLANK_IMAGE_DETAIL) from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    except multi_search.ModelNotReadyError:
        # 원인(파일 경로·예외 원문)은 기동 때 multi_search.load_all 이 서버 로그에 남겼다 — 응답은
        # 고정 문구, 여기서는 예외 본문을 다시 남기지 않는다(검색어가 섞일 수 있는 본문 금지 규약)
        logger.error("통합 검색 모델이 준비되지 않아 503 — 원인은 기동 로그")
        raise HTTPException(503, MODEL_NOT_READY_DETAIL) from None
    except RuntimeError as exc:
        # 엔진의 내부 문장 → 사용자 문장
        if str(exc) == "Engine 이 아직 초기화되지 않았어요.":
            raise HTTPException(503, validation.ENGINE_NOT_READY_DETAIL) from None
        logger.error("통합 검색 처리 중 서버 오류 (RuntimeError)")
        raise HTTPException(500, "검색 처리 중 서버 오류가 발생했어요.") from None
    except Exception:
        # 예외 본문/traceback에는 검색어·이미지가 포함될 수 있다.
        logger.error("통합 검색 처리 중 서버 오류")
        raise HTTPException(500, "검색 처리 중 서버 오류가 발생했어요.") from None
    finally:
        await form.close()
