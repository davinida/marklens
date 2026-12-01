"""X1 호칭(발음) 유사도 검색 서비스 — 상표명 발음 후보 캐시 + 순위 (최소 통합).

흐름
- 기동: main.py lifespan 이 engine.load_all() 직후 load_all() 을 부른다. 게시된 상표 메타의
  `상표한글명` 가운데 X1 `has_pronunciation` 이 True 인 레코드만 골라 `pronunciation_candidates`
  를 미리 계산해 메모리에 둔다(출원번호 → 후보). 호칭이 없는 레코드(순수 도형·기호만)는 제외하고
  건수를 로그로 남긴다. file 모드는 engine.state.trademark_lookup, db 모드는 기동 시 1회
  SELECT(db.fetch_phonetic_rows) 로 적재한다.
- 요청: 입력 상표명과 캐시된 각 레코드의 `phonetic_similarity` 를 계산 → min_similarity 이상만
  → 내림차순 → top_k. 점수는 X1 이 공개하는 함수로만 낸다. DB 쪽 발음 후보는 기동 시 계산으로
  X1 내부 lru_cache 에 이미 올라가 있어 요청 시에는 음절 유사도 단계만 반복된다.
- 가지치기(2026-12-01, 한계 정리 S-2 — 결과 불변): 레코드마다 X1 점수의 상한(_BoundIndex — 첫
  음절 연산의 비용과 음절마다의 최소 비용으로 잡은 가중 편집거리의 하한, 포함 점수는 정확히)을
  numpy 로 한꺼번에 구해 상한이 큰 순서로 정확한 점수를 계산하고, 상한이 지금 top_k 번째
  점수(또는 min_similarity)보다 작아지면 멈춘다. 남은 레코드는 점수 ≤ 상한 < top_k 번째라 결과
  (순위·점수·동점의 출원번호 순)가 모두 계산할 때와 같다. 상한은 X1 의 비용 상수·위치 가중치를
  읽는다(X1 내부 함수 `_syllables_only`·`_sub_cost`·`_position_weights`·`_contain_sim` — X1 의
  비용을 바꾸면 tests/test_phonetic_prune.py 의 상한 시험이 알린다).
- KIPRIS 키·네트워크와 무관한 로컬 CPU 계산이다. 엔진이 재게시되면(load_token 변경) 다음
  요청에서 캐시를 다시 만든다.
"""

import logging
import sys
import threading
import time
from dataclasses import dataclass, field

import numpy as np

from . import engine, paths

# ml/src 를 import 경로에 둔다 (engine.py 와 같은 패턴). X1 은 torch·faiss 를 쓰지 않아 가볍다.
if str(paths.ML_ROOT) not in sys.path:
    sys.path.insert(0, str(paths.ML_ROOT))

from src.axes import x1_phonetic as _x1  # noqa: E402 — 가지치기의 상한(비용 상수·가중치)만
from src.axes.pair_axes import clean_input_name  # noqa: E402
from src.axes.x1_phonetic import (  # noqa: E402
    has_pronunciation,
    phonetic_similarity,
    pronunciation_candidates,
)

logger = logging.getLogger(__name__)

AXIS = "X1"
NOTE = "호칭(발음) 유사도만 반영한 참고 정보"


@dataclass(frozen=True)
class PhoneticEntry:
    """발음 캐시 1건 — 응답 조립에 필요한 최소 필드만 보관한다."""

    application_number: str
    name: str
    image_key: str | None
    applicant: str | None
    nice_classes: tuple[int, ...]
    candidates: tuple[str, ...]


class _BoundIndex:
    """레코드 발음 후보의 음절 색인 — X1 점수 상한을 레코드 전부에 한꺼번에 구한다(가지치기용).

    X1 의 음절 점수는 1 − d / (COST_INDEL · Σw) 이고 d 는 연산 비용 × w[min(i, j)] 의 합인
    가중 편집거리다. d 의 하한 둘(어느 것이든 d 이하):
      첫 연산 — (0,0) 에서 나가는 첫 연산은 a0·b0 의 치환이거나 a0 삭제·b0 삽입이고 무게가
        w[0] 이다 → w[0] · min(sub(a0, b0), COST_INDEL).
      음절마다 — 질의 쪽 음절 s 는 치환(비용 ≥ s 와 상대 음절들의 최소 치환 비용)이나
        삭제(COST_INDEL) 중 하나로 꼭 한 번 처리되고, 길이 차만큼 삽입이 더 있다. 모든 무게
        ≥ min(w) → min(w) · (Σ_s min(min_t sub(s, t), COST_INDEL) + COST_INDEL · max(0, 상대
        길이 − 내 길이)), 두 방향 중 큰 값.
    포함 점수(_contain_sim)는 짧은 쪽이 긴 쪽의 앞·뒤일 때만 0 이 아니라 그런 짝을 앞·뒤 사전으로
    찾아 정확히 계산한다(허용 여부는 보지 않음 — 상한이라 넓게). 레코드 상한 = 후보 짝 상한의
    최댓값."""

    def __init__(self, entries: list[PhoneticEntry]) -> None:
        self.max_syllables = _x1.MAX_SYLLABLES
        vocab: dict[str, int] = {}
        flat: list[int] = []
        starts: list[int] = []
        entry_of: list[int] = []
        lengths: list[int] = []
        firsts: list[int] = []
        self.texts: list[str] = []
        self.by_text: dict[str, list[int]] = {}
        self.by_prefix: dict[str, list[int]] = {}
        self.by_suffix: dict[str, list[int]] = {}
        for index, entry in enumerate(entries):
            for text in entry.candidates:
                syllables = _x1._syllables_only(text)[: self.max_syllables]
                if not syllables:
                    continue
                cand = len(self.texts)
                self.texts.append(text)
                entry_of.append(index)
                lengths.append(len(syllables))
                starts.append(len(flat))
                ids = [vocab.setdefault(ch, len(vocab)) for ch in syllables]
                flat.extend(ids)
                firsts.append(ids[0])
                self.by_text.setdefault(text, []).append(cand)
                for size in range(_x1.CONTAIN_MIN_SYLLABLES, len(text)):
                    self.by_prefix.setdefault(text[:size], []).append(cand)
                    self.by_suffix.setdefault(text[-size:], []).append(cand)
        self.vocab = vocab
        self.syllables = list(vocab)
        self.flat = np.asarray(flat, dtype=np.int64)
        self.starts = np.asarray(starts, dtype=np.int64)
        self.entry_of = np.asarray(entry_of, dtype=np.int64)
        self.lengths = np.asarray(lengths, dtype=np.int64)
        self.firsts = np.asarray(firsts, dtype=np.int64)
        self.entries = len(entries)
        # 긴 쪽 음절 수 n 마다 w[0]·min(w)·최대거리(X1 _syllable_sim_cached 와 같은 식)
        top = self.max_syllables + 1
        weights = [_x1._position_weights(n) if n else (1.0,) for n in range(top)]
        self.w_first = np.asarray([w[0] for w in weights])
        self.w_min = np.asarray([min(w) for w in weights])
        self.max_distance = np.asarray([_x1.COST_INDEL * sum(w) for w in weights])

    def _costs(self, syllable: str) -> np.ndarray:
        """min(sub(syllable, v), COST_INDEL) — 색인의 음절 v 전부."""
        return np.minimum(np.fromiter((_x1._sub_cost(syllable, v) for v in self.syllables),
                                      dtype=np.float64, count=len(self.syllables)),
                          _x1.COST_INDEL)

    def upper_bounds(self, query_candidates: tuple[str, ...]) -> np.ndarray:
        """레코드마다 phonetic_similarity(질의, 레코드 이름)의 상한(레코드 순서)."""
        bounds = np.zeros(self.entries)
        if not self.texts:
            return bounds
        indel = _x1.COST_INDEL
        for text in query_candidates:
            syllables = _x1._syllables_only(text)[: self.max_syllables]
            if not syllables:
                continue
            m = len(syllables)
            rows = {s: self._costs(s) for s in set(syllables)}
            mine = np.zeros(len(self.texts))  # 질의 음절마다 상대 음절의 최소 비용 합
            for s, count in ((s, syllables.count(s)) for s in rows):
                mine += count * np.minimum.reduceat(rows[s][self.flat], self.starts)
            theirs = np.add.reduceat(np.min(np.vstack(list(rows.values())), axis=0)[self.flat],
                                     self.starts)  # 상대 음절마다 질의 음절의 최소 비용 합
            mine += indel * np.maximum(0, self.lengths - m)
            theirs += indel * np.maximum(0, m - self.lengths)
            n = np.maximum(self.lengths, m)
            first = self.w_first[n] * rows[syllables[0]][self.firsts]
            low = np.maximum(first, self.w_min[n] * np.maximum(mine, theirs))
            pair = np.clip(1.0 - low / self.max_distance[n], 0.0, 1.0)
            for cand in self._contain_partners(text):
                pair[cand] = max(pair[cand], _x1._contain_sim(text, self.texts[cand]))
            np.maximum.at(bounds, self.entry_of, pair)
        return bounds

    def _contain_partners(self, text: str) -> set[int]:
        """_contain_sim(text, 상대)가 0 이 아닐 수 있는 상대 후보 — 짧은 쪽이 긴 쪽의 앞·뒤."""
        partners = set(self.by_prefix.get(text, ())) | set(self.by_suffix.get(text, ()))
        for size in range(_x1.CONTAIN_MIN_SYLLABLES, len(text)):
            partners.update(self.by_text.get(text[:size], ()))
            partners.update(self.by_text.get(text[-size:], ()))
        return partners


@dataclass
class PhoneticState:
    entries: list[PhoneticEntry] = field(default_factory=list)
    excluded_no_pronunciation: int = 0
    load_token: str = ""  # 캐시를 만든 시점의 engine.state.load_token
    ready: bool = False
    bounds: _BoundIndex | None = None  # 가지치기용 음절 색인(entries 와 같은 순서)


@dataclass(frozen=True)
class PhoneticMatch:
    rank: int
    similarity: float
    entry: PhoneticEntry


@dataclass(frozen=True)
class PhoneticSearchResult:
    query: str
    query_candidates: tuple[str, ...]
    matches: list[PhoneticMatch]
    searched_count: int
    excluded_no_pronunciation: int
    top_k: int
    min_similarity: float
    elapsed_ms: float


# 모듈 전역 캐시. main.py lifespan 이 load_all() 로 채운다.
state = PhoneticState()
_load_lock = threading.Lock()
PRUNE = True  # False 면 레코드 전부를 계산(전·후 측정·시험용 — 결과는 같다)
_BOUND_MARGIN = 1e-9  # 상한과 점수의 부동소수 반올림 차이보다 훨씬 큰 여유


def _nice_classes(value: object) -> tuple[int, ...]:
    classes: list[int] = []
    for raw in value if isinstance(value, (list, tuple)) else []:
        text = str(raw).strip()
        if text.isdigit():
            classes.append(int(text))
    return tuple(classes)


def _source_records() -> list[dict]:
    """게시 모드별 상표 레코드(한글 키 dict) 목록."""
    if engine.state.storage_mode == "db":
        from . import db

        return db.fetch_phonetic_rows()
    return list(engine.state.trademark_lookup.values())


def reset() -> None:
    """테스트·재적재용: 캐시를 비운다."""
    state.entries = []
    state.excluded_no_pronunciation = 0
    state.load_token = ""
    state.ready = False
    state.bounds = None


def build_entries(records: list[dict]) -> tuple[list[PhoneticEntry], int]:
    """상표 레코드(한글 키) → (발음 캐시 항목 — 출원번호 순, 호칭 없어 뺀 수)."""
    entries: list[PhoneticEntry] = []
    excluded = 0
    for record in records:
        application_number = str(record.get("출원번호") or "").strip()
        if not application_number:
            continue
        name = str(record.get("상표한글명") or "").strip()
        if not name or not has_pronunciation(name):
            excluded += 1
            continue
        entries.append(
            PhoneticEntry(
                application_number=application_number,
                name=name,
                image_key=str(record.get("이미지파일") or "").strip() or None,
                applicant=str(record.get("출원인") or "").strip() or None,
                nice_classes=_nice_classes(record.get("류")),
                candidates=tuple(pronunciation_candidates(name)),
            )
        )
    entries.sort(key=lambda entry: entry.application_number)  # 결정적 순서(동점 정렬용)
    return entries, excluded


def load_all() -> PhoneticState:
    """게시된 상표 메타로 발음 캐시를 만든다. 엔진이 준비된 뒤에만 호출한다."""
    if not engine.state.ready:
        raise RuntimeError("엔진이 준비되기 전에는 발음 캐시를 만들 수 없습니다.")
    started = time.perf_counter()
    entries, excluded = build_entries(_source_records())
    state.entries = entries
    state.excluded_no_pronunciation = excluded
    state.bounds = _BoundIndex(entries)
    state.load_token = engine.state.load_token
    state.ready = True
    logger.info(
        "X1 발음 캐시 준비: %d건 (호칭 없음 %d건 제외, mode=%s, %.0fms)",
        len(entries),
        excluded,
        engine.state.storage_mode,
        (time.perf_counter() - started) * 1000,
    )
    return state


def _ensure_fresh() -> None:
    """엔진이 재게시됐거나 아직 캐시가 없으면 (락 안에서 1회) 다시 만든다."""
    if state.ready and state.load_token == engine.state.load_token:
        return
    with _load_lock:
        if state.ready and state.load_token == engine.state.load_token:
            return
        load_all()


def search(name: str, top_k: int, min_similarity: float) -> PhoneticSearchResult:
    """입력 상표명과 캐시된 상표명의 X1 유사도 상위 top_k. 입력 정규화는 X1 에 맡긴다(보이지 않는
    서식 문자 제거·NFC 는 통합 검색·상표명 확인과 같은 clean_input_name — 견고성 점검 R-P1-6)."""
    query = clean_input_name(name)
    if not query:
        raise ValueError("상표 이름이 비어 있어요.")
    _ensure_fresh()
    started = time.perf_counter()
    query_candidates = tuple(pronunciation_candidates(query))
    matches: list[PhoneticMatch] = []
    if query_candidates:
        scored = _ranked(query, query_candidates, top_k, min_similarity)
        matches = [
            PhoneticMatch(rank=rank, similarity=similarity, entry=entry)
            for rank, (similarity, entry) in enumerate(scored[:top_k], 1)
        ]
    return PhoneticSearchResult(
        query=query,
        query_candidates=query_candidates,
        matches=matches,
        searched_count=len(state.entries),
        excluded_no_pronunciation=state.excluded_no_pronunciation,
        top_k=top_k,
        min_similarity=min_similarity,
        elapsed_ms=(time.perf_counter() - started) * 1000,
    )


def _ranked(query: str, query_candidates: tuple[str, ...], top_k: int,
            min_similarity: float) -> list[tuple[float, PhoneticEntry]]:
    """(점수, 항목) 을 (점수 내림차순, 출원번호) 순으로 — top_k 안의 것은 가지치기 여부와 상관없이
    같다. 가지치기면 top_k 개를 넘는 뒤쪽은 일부만 들어 있다(부르는 쪽은 앞 top_k 만 쓴다)."""
    entries = state.entries
    if not PRUNE or state.bounds is None or top_k <= 0:
        scored = [(phonetic_similarity(query, entry.name), entry) for entry in entries]
    else:
        bounds = state.bounds.upper_bounds(query_candidates)
        order = np.lexsort((np.arange(len(entries)), -bounds))  # 상한 내림차순, 같으면 출원번호 순
        scored = []
        kept: list[float] = []  # 지금까지 min_similarity 를 넘은 점수(내림차순)
        for index in order.tolist():
            bound = float(bounds[index]) + _BOUND_MARGIN
            if bound < min_similarity or (len(kept) >= top_k and bound < kept[top_k - 1]):
                break  # 남은 레코드는 점수 ≤ 상한 < 기준 — top_k 에 들 수 없다
            similarity = phonetic_similarity(query, entries[index].name)
            scored.append((similarity, entries[index]))
            if similarity >= min_similarity:
                kept.append(similarity)
                kept.sort(reverse=True)
                del kept[top_k:]
    scored = [item for item in scored if item[0] >= min_similarity]
    scored.sort(key=lambda item: (-item[0], item[1].application_number))
    return scored
