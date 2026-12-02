"""질의 이름의 낱말별 식별력 판정을 응답에 실을 꼴로 옮긴다 — 설명적 이름 안내(API 계약 v2 §2-7,
식별력 설계 §9).

여기서는 판정하지 않는다. 식별력 모듈(`src.axes.distinctiveness`)이 낸 낱말별 판정
(`TokenJudgement` — 낱말·점수·사유)을 그대로 받아 세 가지만 정리한다.

    ① 식별력이 있는가 — `TokenJudgement.is_weak`(점수 < θ)의 반대. 엔진이 요부 후보를 고를 때
       (`Distinctiveness.salient_tokens`·`weak_tokens`)와 같은 기준이다. 유명 브랜드 예외로 1.0 을
       받은 낱말은 엔진과 같게 식별력 있음.
    ② 화면에 보일 사유 분류 — 엔진의 사유 코드를 여섯 가지(+ "그 밖")로 묶는다(`REASON_CATEGORIES`).
    ③ 모든 낱말이 식별력 없는 말인지, 일부만 그런지(`NameWords.generic`).

엔진(backend/src/core/multi_search.py)은 후보마다 요부를 정할 때 쓰는 것과 같은 함수
(`Distinctiveness.judge_name` — 상품 접미어 분리 뒤의 낱말)를 **질의의 이름과 질의의 업종만으로**
불러 그 결과를 넘긴다. 후보와 견줄 때는 엔진이 후보의 업종까지 합쳐 판정하므로(1호·3호는 상품에
상대적) 후보에 따라 낱말이 더 빠질 수 있다 — 그 쌍별 결과는 지금처럼 `candidates[].salient` 에
있다.

사유 코드(`TokenJudgement.reasons` 한 항목의 머리)와 분류

    1호 보통명칭 · 1호 보통명칭(전역)                       → 상품 이름
    3호 기술적 표장(절대):종류 · 3호 기술적 표장:종류(류 …)  → 성질·품질
    4호 지명                                               → 지역 이름
    5호 흔한 성                                            → 흔한 성·이름
    6호 간단 표장                                          → 짧고 흔한 글자
    일반어(zipf …) · 다수 등록(A=…, N=…) — 점수가 θ 미만일 때 → 흔히 쓰는 말
    회사 형태(v1.4.11) · 영문 기능어(v1.4.13 — les)            → 흔히 쓰는 말
    그 밖의 코드(지금은 "빈 토큰"뿐 — 이름에서 나온 낱말에는 붙지 않는다)  → 그 밖

    식별력 있는 낱말에만 붙는 코드(분류 없음): 유명 브랜드 · 조어 · 사람 검토 제외(…) ·
    3호 기술적 표장(상품 미상|류 미지정):종류(점수를 0.5 로 누르기만 한다 — 0.5 는 θ 이상)

한 낱말에 사유가 여럿이면 위 표의 순서에서 먼저 맞는 분류를 쓴다("커피"가 카페 업종에서
`3호 기술적 표장:원재료·1호 보통명칭` 이면 상품 이름). 상품 접미어로 뗀 낱말(블루커피 → 블루 /
커피)은 따로 표시하지 않는다 — 떼어 낸 뒤의 낱말로 판정되어 그 업종의 고시 명칭이면 1호(상품 이름),
아니면 다른 사유로 분류된다.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Iterable

from .axes.x1_phonetic import UNIVERSAL_GENERIC, normalize_name

__all__ = [
    "CATEGORIES", "CATEGORY_COMMON", "CATEGORY_GOODS", "CATEGORY_OTHER", "CATEGORY_PERSON",
    "CATEGORY_PLACE", "CATEGORY_QUALITY", "CATEGORY_SHORT", "CAP_REASONS", "DROPPED_KINDS",
    "DroppedWord", "GENERIC_ALL", "GENERIC_NONE", "GENERIC_SOME", "NameWords",
    "REASON_CATEGORIES", "REASON_CODES", "STRONG_REASONS", "WORD_LIMIT", "Word", "category",
    "describe", "dropped_words", "reason_code",
]

# ---- 화면용 사유 분류(응답의 값 그대로) -------------------------------------------------------
CATEGORY_GOODS = "상품 이름"
CATEGORY_QUALITY = "성질·품질"
CATEGORY_COMMON = "흔히 쓰는 말"
CATEGORY_PLACE = "지역 이름"
CATEGORY_PERSON = "흔한 성·이름"
CATEGORY_SHORT = "짧고 흔한 글자"
CATEGORY_OTHER = "그 밖"
CATEGORIES: tuple[str, ...] = (
    CATEGORY_GOODS, CATEGORY_QUALITY, CATEGORY_COMMON, CATEGORY_PLACE, CATEGORY_PERSON,
    CATEGORY_SHORT, CATEGORY_OTHER,
)

# 엔진의 사유 코드(머리) → 분류. 한 낱말에 사유가 여럿이면 이 순서에서 먼저 맞는 것
REASON_CATEGORIES: tuple[tuple[str, str], ...] = (
    ("1호 보통명칭", CATEGORY_GOODS),  # "1호 보통명칭" · "1호 보통명칭(전역)"
    ("3호 기술적 표장", CATEGORY_QUALITY),  # "(절대):종류" · ":종류(류 …)" — 아래 상한 사유는 뺀다
    ("4호 지명", CATEGORY_PLACE),
    ("5호 흔한 성", CATEGORY_PERSON),
    ("6호 간단 표장", CATEGORY_SHORT),
    ("다수 등록", CATEGORY_COMMON),
    ("일반어", CATEGORY_COMMON),
    ("회사 형태", CATEGORY_COMMON),  # 엔진 규칙 v1.4.11 company_forms(주식회사·Inc. …)
    ("영문 기능어", CATEGORY_COMMON),  # 엔진 규칙 v1.4.13 famous_function_word(les)
)
# 점수를 0.5 로 누르기만 하는 사유 — 낱말을 약하게 만들지 못해(0.5 는 θ 이상) 분류에 쓰지 않는다
CAP_REASONS: tuple[str, ...] = ("3호 기술적 표장(상품 미상)", "3호 기술적 표장(류 미지정)")
# 식별력이 있다는 사유 — 약한 낱말에는 붙지 않는다
STRONG_REASONS: tuple[str, ...] = ("유명 브랜드", "사람 검토 제외", "조어")
# 엔진이 내는 사유 코드 전부(긴 머리부터 — reason_code 가 앞에서부터 맞춘다)
REASON_CODES: tuple[str, ...] = (
    "3호 기술적 표장(절대)", *CAP_REASONS, "3호 기술적 표장", "1호 보통명칭(전역)",
    "1호 보통명칭", "4호 지명", "5호 흔한 성", "6호 간단 표장", "일반어", "다수 등록", "회사 형태",
    "영문 기능어", *STRONG_REASONS, "빈 토큰",
)

WORD_LIMIT = 6  # 응답에 싣는 낱말 수의 상한 — 넘는 낱말은 수만 싣는다
GENERIC_ALL = "all"  # 모든 낱말이 낱말 단위로 식별력 없는 말
GENERIC_SOME = "some"  # 일부만
GENERIC_NONE = "none"  # 없음(낱말이 하나도 없을 때도)


def reason_code(reason: str) -> str:
    """사유 원문 한 항목의 코드("3호 기술적 표장:품질(류 30,43)" → "3호 기술적 표장"). 모르는
    사유는 원문 그대로."""
    text = str(reason)
    return next((code for code in REASON_CODES if text.startswith(code)), text)


def category(reasons: Iterable[str]) -> str:
    """식별력 없는 낱말의 화면용 분류 — REASON_CATEGORIES 의 순서에서 먼저 맞는 것, 없으면 그 밖."""
    codes = {reason_code(reason) for reason in reasons} - set(CAP_REASONS)
    for head, name in REASON_CATEGORIES:
        if any(code.startswith(head) for code in codes):
            return name
    return CATEGORY_OTHER


@dataclass(frozen=True, slots=True)
class Word:
    """낱말 하나 — 엔진의 낱말 꼴(정규화: 소문자·문자 종류 경계 분리) 그대로."""

    word: str
    distinctive: bool
    category: str | None  # 식별력이 없을 때만(화면용 분류)
    reason: str  # 엔진의 사유 원문("·" 로 이음 — candidates[].salient.removed[].reason 과 같은 꼴)

    def to_dict(self) -> dict:
        return {"word": self.word, "distinctive": self.distinctive, "category": self.category,
                "reason": self.reason}


# ---- 판정 전에 버린 낱말(계약 v2 §2-7 dropped, 2026-12-01 — 한계 정리 U-11) --------------------
# X1 정규화(normalize_name — 식별력 판정·호칭·관념이 함께 쓴다)가 낱말을 나누기 전·뒤에 버리는 것:
# 회사표시 기호((주)·㈜ …), 회사 형태·부가어·영문 기능어(UNIVERSAL_GENERIC), 한자·다른 글자의 낱말,
# 기호만으로 된 낱말. 판정이 아니라 "어느 낱말을 보지 않았는지"를 화면에 보이려는 것이다 — 이 정리는
# normalize_name 의 결과와 맞춰 본다(남은 낱말이 normalize_name 과 같을 때만 보통 낱말을 뺀 것으로
# 싣는다; 이름의 낱말이 모두 그런 말이면 X1 이 지우지 않으므로 싣지 않는다).
DROPPED_COMPANY = "회사 형태"
DROPPED_EXTRA = "부가어"
DROPPED_FUNCTION = "영문 기능어"
DROPPED_HANJA = "한자"
DROPPED_SCRIPT = "다른 글자"
DROPPED_SYMBOL = "기호"
DROPPED_KINDS: tuple[str, ...] = (
    DROPPED_COMPANY, DROPPED_EXTRA, DROPPED_FUNCTION, DROPPED_HANJA, DROPPED_SCRIPT, DROPPED_SYMBOL,
)
# UNIVERSAL_GENERIC 의 세 묶음(x1_phonetic 의 주석과 같은 나눔 —
# 합이 UNIVERSAL_GENERIC 인지 시험이 본다)
GENERIC_GROUPS: dict[str, frozenset[str]] = {
    DROPPED_COMPANY: frozenset({"주식회사", "유한회사", "합자회사", "co", "ltd", "inc", "corp",
                                "corporation", "company", "llc", "gmbh", "plc", "limited"}),
    DROPPED_EXTRA: frozenset({"코리아", "korea", "인터내셔널", "international", "글로벌", "global",
                              "그룹", "group", "컴퍼니", "홀딩스", "holdings"}),
    DROPPED_FUNCTION: frozenset({"the", "a", "an", "of", "and", "for", "by"}),
}
# X1 의 회사표시 기호와 같은 꼴
_COMPANY_MARK = re.compile(r"\(\s*(?:주|유|합|합자|유한|재|사|의)\s*\)")
_TRADEMARK_SYMBOLS = str.maketrans("", "", "®™℠©")


def _is_separator(ch: str) -> bool:
    return unicodedata.category(ch)[0] in ("P", "S", "Z", "C")


def _script(ch: str) -> str:
    """H 한글 · L 영문 · D 숫자 · O 그 밖 — X1 의 문자 종류와 같은 나눔(라틴 확장 글자는 기본
    글자로)."""
    code = ord(ch)
    if 0xAC00 <= code <= 0xD7A3 or 0x3131 <= code <= 0x318E or 0x1100 <= code <= 0x11FF:
        return "H"
    base = unicodedata.normalize("NFD", ch)[0] if ord(ch) < 0x2E80 else ch
    if "a" <= base <= "z":
        return "L"
    if "0" <= ch <= "9":
        return "D"
    return "O"


def _is_hanja(text: str) -> bool:
    return all(unicodedata.name(ch, "").startswith(("CJK UNIFIED", "CJK COMPATIBILITY"))
               for ch in text)


def _pre_tokens(text: str) -> list[str]:
    """X1 이 보통 낱말을 지우기 전의 낱말(문자 종류 경계로 나눔, 그 밖 글자는 버림, 연속 중복
    한 번)."""
    tokens: list[str] = []
    for chunk in "".join(" " if _is_separator(ch) else ch for ch in text
                         if unicodedata.category(ch)[0] != "M").split():
        run, kind = "", ""
        for ch in chunk:
            current = _script(ch)
            if current != kind:
                if run and kind != "O":
                    tokens.append(run)
                run, kind = "", current
            latin = current == "L" and ord(ch) < 0x2E80
            run += unicodedata.normalize("NFD", ch)[0] if latin else ch
        if run and kind != "O":
            tokens.append(run)
    return [token for index, token in enumerate(tokens) if index == 0 or token != tokens[index - 1]]


@dataclass(frozen=True, slots=True)
class DroppedWord:
    """판정 전에 버린 낱말 — X1 정규화의 꼴(소문자·NFKC; 회사표시 기호는 "(주)" 꼴)과 종류."""

    word: str
    kind: str  # DROPPED_KINDS

    def to_dict(self) -> dict:
        return {"word": self.word, "kind": self.kind}


def dropped_words(name: str | None) -> tuple[DroppedWord, ...]:
    """이름에서 판정 전에 버린 낱말(이름 순서, 같은 낱말은 한 번). 없으면 빈 튜플."""
    if not name:
        return ()
    text = unicodedata.normalize("NFKC", str(name).translate(_TRADEMARK_SYMBOLS)).casefold()
    found: list[tuple[int, DroppedWord]] = []
    for match in _COMPANY_MARK.finditer(text):
        mark = re.sub(r"\s+", "", match.group())
        found.append((match.start(), DroppedWord(mark, DROPPED_COMPANY)))
    rest = _COMPANY_MARK.sub(lambda m: " " * len(m.group()), text)
    for chunk in re.finditer(r"\S+", rest):
        word = chunk.group()
        if all(_is_separator(ch) for ch in word):
            found.append((chunk.start(), DroppedWord(word, DROPPED_SYMBOL)))
            continue
        for run in re.finditer(r"[^\s]+", "".join(
                ch if (not _is_separator(ch) and _script(ch) == "O"
                       and unicodedata.category(ch)[0] == "L") else " " for ch in word)):
            kind = DROPPED_HANJA if _is_hanja(run.group()) else DROPPED_SCRIPT
            found.append((chunk.start() + run.start(), DroppedWord(run.group(), kind)))
    pre = _pre_tokens(rest)
    kept = [token for token in pre if token not in UNIVERSAL_GENERIC]
    # X1 이 실제로 지운 보통 낱말만(모두 그런 말이면 지우지 않는다)
    if kept and kept == normalize_name(name):
        position = 0
        for token in pre:
            if token in UNIVERSAL_GENERIC:
                kind = next(group for group, words in GENERIC_GROUPS.items() if token in words)
                at = text.find(token, position)
                found.append((at if at >= 0 else len(text), DroppedWord(token, kind)))
                position = max(position, at + 1)
    out: list[DroppedWord] = []
    for _, word in sorted(found, key=lambda item: item[0]):
        if word not in out:
            out.append(word)
    return tuple(out)


@dataclass(frozen=True, slots=True)
class NameWords:
    """질의 이름의 낱말별 판정(이름 순서, 같은 낱말은 한 번)과 판정 전에 버린 낱말."""

    words: tuple[Word, ...]
    dropped: tuple[DroppedWord, ...] = ()

    @property
    def generic(self) -> str:
        """식별력 없는 낱말이 전부(all)·일부(some)·없음(none)."""
        weak = sum(1 for word in self.words if not word.distinctive)
        if not weak:
            return GENERIC_NONE
        return GENERIC_ALL if weak == len(self.words) else GENERIC_SOME

    def to_dict(self, limit: int = WORD_LIMIT) -> dict:
        """응답의 name_words(계약 v2 §2-7) — 낱말은 앞에서 limit 개까지, 나머지는 수와 함께
        선택 필드 more_words 로(그런 낱말이 있을 때만), 판정 전에 버린 낱말은 선택 필드
        dropped 로(있을 때만)."""
        rest = self.words[limit:]
        out = {
            "generic": self.generic,
            "words": [word.to_dict() for word in self.words[:limit]],
            "more": len(rest),
            "more_generic": sum(1 for word in rest if not word.distinctive),
        }
        if rest:
            out["more_words"] = [word.to_dict() for word in rest]
        if self.dropped:
            out["dropped"] = [word.to_dict() for word in self.dropped]
        return out


def describe(judgements: Iterable, name: str | None = None) -> NameWords:
    """`Distinctiveness.judge_name` 의 결과(TokenJudgement 목록)를 응답에 실을 꼴로. 판정 값은
    바꾸지 않는다 — 식별력 여부는 is_weak 그대로, 분류는 사유 코드에서. name(판정한 이름)을 넘기면
    판정 전에 버린 낱말(dropped_words)도 담는다."""
    words: list[Word] = []
    seen: set[str] = set()
    for judgement in judgements:
        if judgement.token in seen:  # 같은 낱말이 떨어져 두 번 나오면 한 번만
            continue
        seen.add(judgement.token)
        weak = bool(judgement.is_weak)
        words.append(Word(
            word=judgement.token, distinctive=not weak,
            category=category(judgement.reasons) if weak else None,
            reason="·".join(judgement.reasons)))
    return NameWords(tuple(words), dropped_words(name))
