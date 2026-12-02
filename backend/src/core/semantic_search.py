"""X3 관념(의미) 유사도 검색 서비스 — 상표명 임베딩 캐시 + 순위 (phonetic_search.py 와 같은 구조).

흐름
- 기동: main.py lifespan 이 goods.load_all() 다음에 load_all() 을 부른다. 게시된 상표 메타의
  `상표한글명` 가운데 X3 `has_meaning` 이 True 인 레코드만 골라 임베딩 텍스트(embedding_text)를
  한 배치로 임베딩해(x3.embed_texts) 행렬로 둔다. 관념이 없는 레코드(조어·기호·도형)는 제외하고
  건수를 로그로 남긴다. file 모드는 engine.state.trademark_lookup, db 모드는 기동 시 1회
  SELECT(db.fetch_phonetic_rows — 같은 컬럼) 로 적재한다.
- `MARKLENS_X3_ENABLED=0` 이면 적재를 생략하고(모델 다운로드·RSS 약 1.2GB 회피) state.enabled=False,
  엔드포인트는 503 + 이유. 모델을 못 불러와도 서버는 뜨고 이 엔드포인트만 503 을 낸다(goods 와 같은
  방식). `MARKLENS_FAKE_ML` 이면 X3 의 가짜 임베더로 기동한다(테스트·CI).
- 요청: 입력을 has_meaning 으로 거르고(없으면 matches [] + note "관념 없음(조어)"), 임베딩 텍스트
  벡터와 캐시 행렬의 코사인을 한 번에 구해 X3 와 같은 기준선 c₀ 로 재보정 → min_score 이상만 →
  내림차순 → top_k(상한 5). 정규화 텍스트가 같은 레코드는 semantic_similarity 와 같이 1.0.
  X3 가 공개하는 함수만 쓴다(has_meaning·embedding_text·embed_text·embed_texts·current_baseline·
  embedder_name). 엔진이 재게시되면(load_token 변경) 다음 요청에서 캐시를 다시 만든다.

관념 점수 방식(2026-11-29, 통합 모델 v1.4.8 — 설정 MARKLENS_X3_SCORER)
- labse(기본): 점수는 통합 검색이 후보마다 매기는 관념 값(pair_axes.compute_pair_axes(...,
  x3_scorer="labse") = src.axes.x3_pieces)과 같은 식이다 — 이름은 엔진 후보와 같이 다듬고(clean_name
  → 상품 접미어 분리), 쌍의 약한 낱말은 질의 업종 ∪ 후보 업종으로 정하고(목록 /semantic-search 는
  질의 업종이 없어 후보 업종만), 약한 낱말을 뺀 뒤 한쪽이라도 사전어가 없으면 양쪽 이름 전체로,
  후보 이름의 조각(이름 전체·약한 낱말을 뺀 낱말 하나하나·붙어 있는 두 낱말)까지 견줘 가장 높은 값.
  기동 때 DB 이름의 조각·전체·자기 업종으로 약한 낱말을 뺀 글자를 LaBSE 로 미리 임베딩해 고정해
  두고(x3.pin_vectors), 요청마다 DB 이름 전부를 그 식으로 매겨 min_score 이상을 고른다. 하한
  기본값 0.7552(config.X3_MIN_SCORE).
- minilm(되돌리기): 위의 v1.4.7 흐름 그대로(이름 전체의 글자, MiniLM, 기준선 0.3313, 하한 0.55).
"""

import logging
import sys
import threading
import time
from dataclasses import dataclass, field

import numpy as np

from . import config, engine, paths

# ml/src 를 import 경로에 둔다 (engine.py·phonetic_search.py 와 같은 패턴).
if str(paths.ML_ROOT) not in sys.path:
    sys.path.insert(0, str(paths.ML_ROOT))

from src import rules  # noqa: E402
from src.axes import x3_pieces  # noqa: E402
from src.axes import x3_semantic as x3  # noqa: E402
from src.axes.distinctiveness import (  # noqa: E402
    DEFAULT_WEAK_RUN_VERSION,
    load_distinctiveness,
    query_goods,
)
from src.axes.pair_axes import clean_input_name, compare_name  # noqa: E402

logger = logging.getLogger(__name__)

AXIS = "X3"
NOTE = "관념(뜻) 유사도만 반영한 참고 정보"
NOTE_NO_MEANING = "뜻 없음(조어)"
TOP_K_MAX = 5  # 반환 상한(작업 명세)
TOP_K_DEFAULT = TOP_K_MAX
DISABLED_REASON = (
    "MARKLENS_X3_ENABLED=0 — 뜻 유사도 검색이 꺼져 있어요(기동 시 임베딩 캐시 생략)."
)


@dataclass(frozen=True)
class SemanticEntry:
    """임베딩 캐시 1건 — 응답 조립에 필요한 최소 필드와 임베딩 텍스트."""

    application_number: str
    name: str
    image_key: str | None
    applicant: str | None
    nice_classes: tuple[int, ...]
    text: str  # minilm: x3.embedding_text(name) — 행렬 행과 같은 순서 / labse: 이름 전체의 글자
    # labse 만 — 엔진 후보와 같이 다듬은 이름(clean_name → 상품 접미어 분리), 유사군(엔진의
    # valid_goods), 조각(x3_pieces.pieces_for)
    split: str = ""
    goods: frozenset[str] = frozenset()
    pieces: x3_pieces.NamePieces | None = None


@dataclass
class SemanticState:
    entries: list[SemanticEntry] = field(default_factory=list)
    matrix: np.ndarray | None = None  # (n, dim) 단위 벡터, entries 와 같은 순서
    excluded_no_meaning: int = 0
    load_token: str = ""  # 캐시를 만든 시점의 engine.state.load_token
    ready: bool = False
    enabled: bool = True
    error: str = ""  # 준비 실패·비활성 이유 — 503 detail 과 로그에 쓴다
    model: str = ""
    load_ms: float = 0.0
    scorer: str = ""  # 캐시를 만든 관념 점수 방식(labse·minilm)
    rules_items: frozenset[str] = frozenset()  # 캐시를 만든 때 켜진 규칙 항목(ml/src/rules.py)
    pinned: int = 0  # labse: 미리 임베딩해 고정해 둔 글자 수


@dataclass(frozen=True)
class SemanticMatch:
    rank: int
    score: float
    entry: SemanticEntry


@dataclass(frozen=True)
class SemanticSearchResult:
    query: str
    query_text: str
    has_meaning: bool
    matches: list[SemanticMatch]
    searched_count: int
    excluded_no_meaning: int
    top_k: int
    min_score: float
    model: str
    elapsed_ms: float


# 모듈 전역 캐시. main.py lifespan 이 load_all() 로 채운다.
state = SemanticState()
_load_lock = threading.Lock()


def _nice_classes(value: object) -> tuple[int, ...]:
    classes: list[int] = []
    for raw in value if isinstance(value, (list, tuple)) else []:
        text = str(raw).strip()
        if text.isdigit():
            classes.append(int(text))
    return tuple(classes)


def _source_records() -> list[dict]:
    """게시 모드별 상표 레코드(한글 키 dict) 목록 — phonetic_search 와 같은 소스."""
    if engine.state.storage_mode == "db":
        from . import db

        return db.fetch_phonetic_rows()
    return list(engine.state.trademark_lookup.values())


def reset() -> None:
    """테스트·재적재용: 캐시를 비운다(enabled 는 유지)."""
    state.entries = []
    state.matrix = None
    state.excluded_no_meaning = 0
    state.load_token = ""
    state.ready = False
    state.error = ""
    state.model = ""
    state.load_ms = 0.0
    state.scorer = ""
    state.pinned = 0


def _distinct():
    """식별력 모델 — 엔진(multi_search)과 같은 함수·인자(프로세스 캐시라 같은 객체)."""
    return load_distinctiveness(with_goods=True, famous_tokens=config.FAMOUS_TOKENS, engine=True)


def _labse_entries(records: list[dict]) -> tuple[list[SemanticEntry], int, list[str]]:
    """labse 캐시 — (항목, 뜻 없어 뺀 수, 미리 임베딩할 글자). 이름은 엔진 후보의 이름과 같이
    다듬고(상표한글명 → clean_name → 상품 접미어 분리) 그 이름에 뜻이 있는 레코드만 담는다.
    v1.4.10(ml/src/rules.py x3_english_names)부터 한글명이 없으면 영문명 — 엔진 후보의 이름과
    같다."""
    from .multi_search import valid_goods  # 엔진과 같은 유사군 정리(순환 import 를 피해 여기서)

    distinct = _distinct()
    english_names = rules.enabled("x3_english_names")
    entries: list[SemanticEntry] = []
    excluded = 0
    texts: list[str] = []
    for record in records:
        application_number = str(record.get("출원번호") or "").strip()
        if not application_number:
            continue
        name = str(record.get("상표한글명") or "").strip()
        if not name and english_names:  # 엔진 후보의 이름(한글명, 없으면 영문명)과 같게
            name = str(record.get("상표영문명") or "").strip()
        split = distinct.split_goods_suffix(compare_name(name)) if name else ""
        if not split or not x3.has_meaning(split):
            excluded += 1
            continue
        goods = valid_goods(record.get("유사군"))[0]
        pieces = x3_pieces.pieces_for(split, distinct)
        # 미리 임베딩할 글자 — 조각·이름 전체와, 이름만 넣은 질의와 견줄 때 흔한 쌍의 글자(자기
        # 업종으로 약한 낱말을 뺀 것). 다른 글자는 요청에서 처음 볼 때 계산된다(값은 같다).
        own = (distinct.weak_tokens(split, goods or None)
               if distinct.has_distinctive_part(split, goods or None) else frozenset())
        texts += [pieces.full_text, *pieces.texts, x3_pieces.reduced_text(split, own)]
        # 요청마다 쌍의 글자를 만들 때 DB 이름 쪽은 같은 값 — 미리 계산해 둔다(2026-11-30 B5)
        x3_pieces.warm(split)
        entries.append(
            SemanticEntry(
                application_number=application_number,
                name=name,
                image_key=str(record.get("이미지파일") or "").strip() or None,
                applicant=str(record.get("출원인") or "").strip() or None,
                nice_classes=_nice_classes(record.get("류")),
                text=pieces.full_text,
                split=split,
                goods=goods,
                pieces=pieces,
            )
        )
    return entries, excluded, texts


def load_all() -> SemanticState:
    """게시된 상표 메타로 임베딩 캐시를 만든다. 엔진이 준비된 뒤에만 호출한다.

    X3 비활성·모델 실패는 예외를 밖으로 내지 않는다 — 서버는 뜨고 /semantic-search 만 503.
    """
    if not config.X3_ENABLED:
        reset()
        state.enabled = False
        state.error = DISABLED_REASON
        logger.info("X3 관념 캐시 생략 — %s", DISABLED_REASON)
        return state
    if not engine.state.ready:
        raise RuntimeError("엔진이 준비되기 전에는 관념 캐시를 만들 수 없습니다.")
    if config.X3_SCORER == x3.SCORER_LABSE:
        return _load_labse()
    started = time.perf_counter()
    entries: list[SemanticEntry] = []
    excluded = 0
    for record in _source_records():
        application_number = str(record.get("출원번호") or "").strip()
        if not application_number:
            continue
        name = str(record.get("상표한글명") or "").strip()
        if not name or not x3.has_meaning(name):
            excluded += 1
            continue
        entries.append(
            SemanticEntry(
                application_number=application_number,
                name=name,
                image_key=str(record.get("이미지파일") or "").strip() or None,
                applicant=str(record.get("출원인") or "").strip() or None,
                nice_classes=_nice_classes(record.get("류")),
                text=x3.embedding_text(name),
            )
        )
    entries.sort(key=lambda entry: entry.application_number)  # 결정적 순서(동점 정렬용)
    try:
        matrix = x3.embed_texts([entry.text for entry in entries])  # 한 배치 + 프로세스 캐시
        model = x3.embedder_name()
    except Exception:
        reset()
        state.enabled = True
        state.error = "뜻 임베딩 모델을 불러오지 못했습니다(서버 로그 참조)."
        logger.exception("X3 관념 캐시 실패 — /semantic-search 는 503")
        return state
    state.entries = entries
    state.matrix = matrix
    state.excluded_no_meaning = excluded
    state.load_token = engine.state.load_token
    state.ready = True
    state.enabled = True
    state.error = ""
    state.model = model
    state.load_ms = (time.perf_counter() - started) * 1000
    state.scorer = x3.SCORER_MINILM
    state.pinned = 0
    logger.info(
        "X3 관념 캐시 준비: %d건 (관념 없음 %d건 제외, 모델 %s, mode=%s, %.0fms)",
        len(entries),
        excluded,
        model,
        engine.state.storage_mode,
        state.load_ms,
    )
    return state


def _load_labse() -> SemanticState:
    """labse 방식의 캐시 — DB 이름의 조각까지 LaBSE 로 미리 임베딩해 고정한다."""
    started = time.perf_counter()
    try:
        entries, excluded, texts = _labse_entries(_source_records())
        entries.sort(key=lambda entry: entry.application_number)  # 결정적 순서(동점 정렬용)
        x3.unpin_vectors(x3_pieces.MODEL)  # DB 가 바뀌었으면 옛 글자를 버리고 다시
        pinned = x3.pin_vectors(texts, x3_pieces.MODEL)
        model = x3.embedder_for(x3_pieces.MODEL).name
    except Exception:
        reset()
        state.enabled = True
        state.error = "뜻 임베딩 모델을 불러오지 못했습니다(서버 로그 참조)."
        logger.exception("X3 관념 캐시 실패 — /semantic-search 는 503")
        return state
    state.entries = entries
    state.matrix = None
    state.excluded_no_meaning = excluded
    state.load_token = engine.state.load_token
    state.ready = True
    state.enabled = True
    state.error = ""
    state.model = model
    state.load_ms = (time.perf_counter() - started) * 1000
    state.scorer = x3.SCORER_LABSE
    state.rules_items = rules.active_items()
    state.pinned = pinned
    logger.info(
        "X3 관념 캐시 준비: %d건 (관념 없음 %d건 제외, 모델 %s · 이름 조각 비교 — 글자 %d개, "
        "mode=%s, %.0fms)",
        len(entries),
        excluded,
        model,
        pinned,
        engine.state.storage_mode,
        state.load_ms,
    )
    return state


def _fresh() -> bool:
    """캐시가 지금 게시·지금 관념 점수 방식의 것인가."""
    return (state.ready and state.load_token == engine.state.load_token
            and state.scorer == config.X3_SCORER
            and (state.scorer != x3.SCORER_LABSE or state.rules_items == rules.active_items()))


def _ensure_fresh() -> None:
    """엔진이 재게시됐거나 아직 캐시가 없으면 (락 안에서 1회) 다시 만든다."""
    if _fresh():
        return
    with _load_lock:
        if _fresh():
            return
        load_all()
        if not state.ready:
            raise RuntimeError(state.error
                               or "검색 준비가 아직 끝나지 않았어요. 잠시 뒤 다시 시도해 주세요.")


def _scores(query_vector: np.ndarray) -> np.ndarray:
    """캐시 행렬 전건의 재보정 점수 — X3 recalibrate 와 같은 식을 벡터로 계산한다."""
    assert state.matrix is not None
    cosine = np.nan_to_num(state.matrix @ query_vector, nan=0.0)
    baseline = x3.current_baseline()
    if baseline >= 1.0:
        return np.clip(cosine, 0.0, 1.0)
    return np.clip((cosine - baseline) / (1.0 - baseline), 0.0, 1.0)


def labse_scores(query: str, entries: list[SemanticEntry], goods: frozenset[str] | None, *,
                 weak_run_version: int = DEFAULT_WEAK_RUN_VERSION) -> list[float | None]:
    """labse — 질의 하나와 항목마다의 관념 점수(통합 검색의 후보 관념 값과 같은 식). 질의는 엔진과
    같이 다듬고(clean_name → 상품 접미어 분리), 쌍의 약한 낱말은 질의 업종 ∪ 항목 업종으로. 판정이
    꺼진 항목은 None."""
    distinct = _distinct()
    query_split = distinct.split_goods_suffix(compare_name(query))
    query_codes = frozenset(goods or ())
    items = []
    resplit: dict[int, float | None] = {}
    cap = rules.enabled("x3_same_weak_cap")  # (v1.4.13) compute_pair_axes 와 같게
    # (v1.4.13 general_retail_specific) 쌍의 업종으로 판정하되 "질의에 그 업종의 판매업 유사군이
    # 따로 있는가"는 질의의 유사군만으로 — compute_pair_axes 와 같게
    with query_goods(query_codes):
        for index, entry in enumerate(entries):
            pair_goods = (query_codes | entry.goods) or None
            # 유명 표기의 조각이 이 쌍의 공통 약한 낱말이면 이 쌍만 조각으로(v1.4.11
            # famous_piece_generic — 통합 검색의 후보 관념 값 compute_pair_axes 와 같은 식; 드물어
            # 하나씩 매긴다)
            name_a, name_b = distinct.pair_names(query_split, entry.split, pair_goods)
            generic = distinct.pair_generic(name_a, name_b, pair_goods,
                                            weak_run_version=weak_run_version)
            if (name_a, name_b) != (query_split, entry.split):
                resplit[index] = x3_pieces.score(name_a, name_b, generic,
                                                 x3_pieces.pieces_for(name_b, distinct),
                                                 same_weak_cap=cap)
            items.append((entry.split, generic, entry.pieces))
    scores = x3_pieces.score_many(query_split, items, same_weak_cap=cap)
    for index, value in resplit.items():
        scores[index] = value
    return scores


def search(name: str, top_k: int, min_score: float, *, goods: frozenset[str] | None = None,
           weak_run_version: int = DEFAULT_WEAK_RUN_VERSION) -> SemanticSearchResult:
    """입력 상표명과 캐시된 상표명의 X3 유사도 상위 top_k. 입력 정규화·게이트는 X3 에 맡긴다(보이지
    않는 서식 문자 제거·NFC 는 통합 검색·상표명 확인과 같은 clean_input_name — 견고성 점검
    R-P1-6). goods·weak_run_version 은 labse 방식에서만 쓴다(질의 업종 — 통합 검색의 관념 후보
    풀, 식별력 결합 규칙 버전 — 통합 모델 JSON 의 weak_run)."""
    query = clean_input_name(name)
    if not query:
        raise ValueError("상표 이름이 비어 있어요.")
    if not state.enabled:
        raise RuntimeError(state.error or DISABLED_REASON)
    _ensure_fresh()
    if state.scorer == x3.SCORER_LABSE:
        return _search_labse(query, top_k, min_score, goods, weak_run_version)
    started = time.perf_counter()
    has_meaning = x3.has_meaning(query)
    query_text = x3.embedding_text(query) if has_meaning else ""
    matches: list[SemanticMatch] = []
    if has_meaning and state.entries:
        scores = _scores(x3.embed_text(query_text))
        scored: list[tuple[float, SemanticEntry]] = []
        for entry, score in zip(state.entries, scores.tolist()):
            value = 1.0 if entry.text == query_text else float(score)
            if value >= min_score:
                scored.append((value, entry))
        scored.sort(key=lambda item: (-item[0], item[1].application_number))
        matches = [
            SemanticMatch(rank=rank, score=score, entry=entry)
            for rank, (score, entry) in enumerate(scored[: min(top_k, TOP_K_MAX)], 1)
        ]
    return SemanticSearchResult(
        query=query,
        query_text=query_text,
        has_meaning=has_meaning,
        matches=matches,
        searched_count=len(state.entries),
        excluded_no_meaning=state.excluded_no_meaning,
        top_k=min(top_k, TOP_K_MAX),
        min_score=min_score,
        model=state.model,
        elapsed_ms=(time.perf_counter() - started) * 1000,
    )


def _search_labse(query: str, top_k: int, min_score: float, goods: frozenset[str] | None,
                  weak_run_version: int) -> SemanticSearchResult:
    started = time.perf_counter()
    query_split = _distinct().split_goods_suffix(compare_name(query))
    has_meaning = x3.has_meaning(query_split)
    query_text = x3_pieces.full_text(query_split) if has_meaning else ""
    matches: list[SemanticMatch] = []
    if has_meaning and state.entries:
        scores = labse_scores(query, state.entries, goods, weak_run_version=weak_run_version)
        scored = [(float(score), entry) for entry, score in zip(state.entries, scores)
                  if score is not None and score >= min_score]
        scored.sort(key=lambda item: (-item[0], item[1].application_number))
        matches = [
            SemanticMatch(rank=rank, score=score, entry=entry)
            for rank, (score, entry) in enumerate(scored[: min(top_k, TOP_K_MAX)], 1)
        ]
    return SemanticSearchResult(
        query=query,
        query_text=query_text,
        has_meaning=has_meaning,
        matches=matches,
        searched_count=len(state.entries),
        excluded_no_meaning=state.excluded_no_meaning,
        top_k=min(top_k, TOP_K_MAX),
        min_score=min_score,
        model=state.model,
        elapsed_ms=(time.perf_counter() - started) * 1000,
    )
