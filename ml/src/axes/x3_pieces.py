"""관념(뜻) 점수 v1.4.8 — LaBSE + 결함 둘 수정 + DB 이름 조각 비교.

관념 점수 방식 3차 비교(docs/MarkLens_관념축_점수방식_비교.md §11)에서 고른 M5·P0 을 서비스에 옮긴
것. 2차 비교 스크립트(ml/scripts/x3_scorer_compare2.py 의 Pair2·pieces·PieceTable)와 같은 식이어야
한다 — 서비스가 스크립트와 같은 점수를 내는지는 ml/scripts/x3_labse_check.py scores 로 잰다.

점수(쌍 하나, 질의 A · DB 이름 B, 둘 다 접미 분리 뒤의 이름):
    1. 판정 — 두 이름 모두 "뜻이 있다"(관념 축의 사전어 판정 `x3_semantic._is_word`, 이름 전체의
       낱말로). 아니면 점수 없음(None).
    2. 쌍의 글자(결함 둘 수정) — 쌍의 약한 낱말(pair_generic)을 뺀 낱말에 양쪽 모두 사전어가 남으면
       그 글자끼리, 어느 한쪽이라도 남지 않으면 양쪽 모두 이름 전체로 견준다. 판정과 점수가 같은
       글자를 본다(지금 방식은 남지 않으면 0점이었다).
    3. 조각 — B 의 조각: ① 이름 전체 ② 약한 낱말을 뺀 낱말 하나하나 ③ 원래 이름에서 바로 붙어 있는
       두 낱말(약한 낱말이 섞여도 된다). 영어 기능어·숫자·영문 한 글자는 어느 조각에서도 뺀다(①은
       그것들을 뺀 낱말들, ③은 둘 다 빼지 않는 낱말인 짝만). 붙여 쓴 말은 새로 나누지 않는다. 뜻이
       있는 조각만 쓴다. 조각의 약한 낱말 = 식별력 모델이 이름마다(업종 없이) 약하다고 한 낱말.
       질의는 조각 내지 않는다 — 질의 이름 전체의 글자와 B 의 조각 각각을 견준다.
    4. 점수 = max(2 의 점수, 3 의 점수들). 글자가 같으면 1, 아니면 임베딩 코사인을 기준선으로 다시
       맞춘 값(x3_semantic.recalibrate — LaBSE 기준선 0.1753).

모델은 이름으로 지정한다(MODEL — x3_semantic.vectors·baseline_for). x3_semantic 의 configured_model
(MARKLENS_X3_MODEL)은 되돌리기 방식(semantic_similarity)만의 것이라 여기에 쓰지 않는다.
"""

from __future__ import annotations

import functools
import re
import threading
from collections import OrderedDict
from dataclasses import dataclass
from typing import Callable

import numpy as np

from . import x3_semantic as x3
from .x1_phonetic import normalize_name

__all__ = ["FUNCTION_WORDS", "MODEL", "NamePieces", "cap_texts", "full_text", "is_piece_token",
           "name_pieces",
           "pair_texts", "pieces", "pieces_for", "reduced_text", "score", "score_many",
           "similarity", "text_of", "weak_of"]

MODEL = x3.LABSE_MODEL

# 조각에서 빼는 영어 기능어(관사·전치사·접속사·대명사 한정사) — 2차 비교 스크립트와 같은 목록
FUNCTION_WORDS = frozenset(
    "the a an of and or but nor for by since to in on at with from into onto over under as "
    "is are was were be been am my your our its his her their this that these those".split())
PIECES_CACHE_SIZE = 20_000  # 이름 → 조각 캐시(DB 이름 1,469건 + 질의)

Vector = Callable[[str], np.ndarray]


def is_piece_token(token: str) -> bool:
    return not (token in FUNCTION_WORDS or token.isdigit() or re.fullmatch(r"[a-z]", token))


def text_of(tokens) -> str:
    """임베딩하는 글자 — 낱말을 공백으로 잇고 합성어 폴백으로 나뉜 낱말은 띄어 쓴다."""
    return " ".join(x3._expand_token(token) for token in tokens)  # noqa: SLF001


def full_text(name: str) -> str:
    """이름 전체의 글자(질의 쪽 조각 비교에 쓰는 글자)."""
    return text_of(normalize_name(name))


def reduced_text(name: str, generic: frozenset[str]) -> str:
    """약한 낱말(generic)을 뺀 이름의 글자 — 다 빠지면 normalize_name 이 낱말을 그대로 남긴다."""
    return text_of(normalize_name(name, extra_generic=generic))


def _has_word(tokens) -> bool:
    return any(x3._is_word(token) for token in tokens)  # noqa: SLF001 — 관념 축의 사전어 판정


def pieces(tokens: list[str], weak: frozenset[str]) -> list[tuple[str, ...]]:
    """이름의 조각(낱말 묶음) — ① 이름 전체 ② 약한 낱말을 뺀 낱말 하나하나 ③ 붙어 있는 두 낱말.
    글자가 같은 조각은 하나만. 기능어·숫자·영문 한 글자는 어느 조각에서도 뺀다."""
    kept = [token for token in tokens if is_piece_token(token)]
    out: list[tuple[str, ...]] = []
    if kept:
        out.append(tuple(kept))
    out += [(token,) for token in kept if token not in weak]
    out += [(left, right) for left, right in zip(tokens, tokens[1:])
            if is_piece_token(left) and is_piece_token(right)]
    seen: set[str] = set()
    unique = []
    for piece in out:
        text = text_of(piece)
        if text not in seen:
            seen.add(text)
            unique.append(piece)
    return unique


@dataclass(frozen=True)
class NamePieces:
    """이름 하나(접미 분리 뒤)의 낱말·전체 글자·뜻 있는 조각 글자."""

    name: str
    tokens: tuple[str, ...]
    full_text: str
    texts: tuple[str, ...]  # 뜻이 있는 조각의 글자(조각 순서)
    meaningful: bool  # 이름 전체에 사전어가 있는가(관념 축의 판정)


def weak_of(model, name: str) -> frozenset[str]:
    """조각의 약한 낱말 — 식별력 모델이 업종 없이 약하다고 한 낱말."""
    return frozenset(judged.token for judged in model.judge_name(name, None) if judged.is_weak)


def name_pieces(name: str, weak: frozenset[str]) -> NamePieces:
    tokens = tuple(normalize_name(name))
    texts = tuple(text_of(piece) for piece in pieces(list(tokens), weak) if _has_word(piece))
    return NamePieces(name=name, tokens=tokens, full_text=text_of(tokens), texts=texts,
                      meaningful=_has_word(tokens))


_pieces_cache: OrderedDict[tuple[int, str], NamePieces] = OrderedDict()
_pieces_lock = threading.Lock()


def pieces_for(name: str, model) -> NamePieces:
    """이름 → 조각(식별력 모델마다 캐시 — 요청 스레드가 함께 써도 되게 잠금)."""
    key = (id(model), name)
    with _pieces_lock:
        found = _pieces_cache.get(key)
    if found is None:
        found = name_pieces(name, weak_of(model, name))
        with _pieces_lock:
            _pieces_cache[key] = found
            while len(_pieces_cache) > PIECES_CACHE_SIZE:
                _pieces_cache.popitem(last=False)
    return found


def clear_cache() -> None:
    """시험·재적재용."""
    with _pieces_lock:
        _pieces_cache.clear()


# 이름·뺄 낱말 → 토큰, 토큰 → 글자·사전어 여부를 같은 값으로 다시 쓰는 캐시 — 관념 풀이 요청마다
# DB 이름 수백 개와 쌍의 글자를 만든다(2026-11-30 B5, 값은 그대로)
TEXT_CACHE_SIZE = 200_000


@functools.lru_cache(maxsize=TEXT_CACHE_SIZE)
def _tokens(name: str, generic: frozenset[str] = frozenset()) -> tuple[str, ...]:
    return tuple(normalize_name(name, extra_generic=generic))


@functools.lru_cache(maxsize=TEXT_CACHE_SIZE)
def _text(tokens: tuple[str, ...]) -> str:
    return text_of(tokens)


@functools.lru_cache(maxsize=TEXT_CACHE_SIZE)
def _word_in(tokens: tuple[str, ...]) -> bool:
    return _has_word(tokens)


def warm(name: str) -> None:
    """DB 이름 쪽 토큰·글자를 미리 계산해 둔다(관념 캐시를 만들 때 — 요청에서는 같은 값을 꺼내
    쓴다, 2026-11-30 B5)."""
    tokens = _tokens(name)
    _word_in(tokens)
    _text(tokens)


def pair_texts(name_a: str, name_b: str, generic: frozenset[str]) -> tuple[str, str] | None:
    """쌍에서 견줄 글자(결함 둘 수정) — 판정이 꺼지면 None."""
    generic = frozenset(generic)
    full_a, full_b = _tokens(name_a), _tokens(name_b)
    if not (_word_in(full_a) and _word_in(full_b)):
        return None
    left_a, left_b = _tokens(name_a, generic), _tokens(name_b, generic)
    if _word_in(left_a) and _word_in(left_b):
        return _text(left_a), _text(left_b)
    return _text(full_a), _text(full_b)


def cap_texts(name_a: str, name_b: str, generic: frozenset[str]) -> tuple[str, str] | None:
    """(v1.4.13 x3_same_weak_cap — 한계 정리 M-11) 쌍의 약한 낱말 가운데 두 이름에 같은
    글자로 있는 낱말을 뺀 나머지 글자 둘 — 그런 낱말이 없거나 한쪽이 그 낱말뿐이면 None. 점수는 이
    두 글자의 점수를 넘지 않는다(Ember Coffee ↔ PAIK'S COFFEE — coffee 하나로 높던 점수).
    번역어·동의어처럼 같은 글자가 아닌 쌍(안녕 달걀 ↔ HELLO EGG)은 건드리지 않는다."""
    full_a, full_b = _tokens(name_a), _tokens(name_b)
    shared = frozenset(set(full_a) & set(full_b) & set(generic))
    if not shared:
        return None
    left_a, left_b = _tokens(name_a, shared), _tokens(name_b, shared)
    if left_a == full_a or left_b == full_b:  # 다 빠지면 normalize_name 이 낱말을 그대로 남긴다
        return None
    return _text(left_a), _text(left_b)


def similarity(text_a: str, text_b: str, *, vector: Vector, baseline: float) -> float:
    """두 글자의 점수 — 같으면 1, 아니면 코사인을 기준선으로 다시 맞춘 값(순서와 무관)."""
    if text_a == text_b:
        return 1.0
    if text_b < text_a:
        text_a, text_b = text_b, text_a
    cosine = float(np.dot(vector(text_a), vector(text_b)))
    return x3.recalibrate(cosine, baseline)


def _best(texts: tuple[str, str], query_text: str, pieces_b: NamePieces, vector: Vector,
          baseline: float) -> float:
    best = similarity(*texts, vector=vector, baseline=baseline)
    for piece_text in pieces_b.texts:
        best = max(best, similarity(query_text, piece_text, vector=vector, baseline=baseline))
    return best


def score(name_a: str, name_b: str, generic: frozenset[str], pieces_b: NamePieces, *,
          vector: Vector | None = None, baseline: float | None = None,
          same_weak_cap: bool = False) -> float | None:
    """질의 A · DB 이름 B 의 관념 점수(위 1–4). 판정이 꺼지면 None. same_weak_cap 이면 cap_texts 의
    상한(v1.4.13)."""
    texts = pair_texts(name_a, name_b, generic)
    if texts is None:
        return None
    query_text = full_text(name_a)
    capped = cap_texts(name_a, name_b, generic) if same_weak_cap else None
    if vector is None:
        found = x3.vectors([*texts, query_text, *pieces_b.texts, *(capped or ())], MODEL)
        vector = found.__getitem__
    baseline = x3.baseline_for(MODEL) if baseline is None else baseline
    best = _best(texts, query_text, pieces_b, vector, baseline)
    if capped is not None:
        best = min(best, similarity(*capped, vector=vector, baseline=baseline))
    return best


def score_many(name_a: str, items: list[tuple[str, frozenset[str], NamePieces]], *,
               same_weak_cap: bool = False) -> list[float | None]:
    """질의 A 하나와 DB 이름 여럿 — items = [(이름 B, 쌍의 약한 낱말, B 의 조각)]. 처음 보는 글자를
    한 배치로 임베딩할 뿐 값은 score 와 같다."""
    query_text = full_text(name_a)
    texts = [pair_texts(name_a, name_b, generic) for name_b, generic, _ in items]
    caps = [cap_texts(name_a, name_b, generic) if same_weak_cap and pair is not None else None
            for pair, (name_b, generic, _) in zip(texts, items)]
    needed = [query_text]
    for pair, capped, (_, _, pieces_b) in zip(texts, caps, items):
        if pair is not None:
            needed += [*pair, *pieces_b.texts, *(capped or ())]
    found = x3.vectors(needed, MODEL)
    baseline = x3.baseline_for(MODEL)
    out: list[float | None] = []
    for pair, capped, (_, _, pieces_b) in zip(texts, caps, items):
        if pair is None:
            out.append(None)
            continue
        best = _best(pair, query_text, pieces_b, found.__getitem__, baseline)
        if capped is not None:
            best = min(best, similarity(*capped, vector=found.__getitem__, baseline=baseline))
        out.append(best)
    return out
