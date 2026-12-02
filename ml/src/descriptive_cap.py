"""설명적 이름의 이름 닮음 상한 — C'''(통합 모델 설계 §7-26, 한계 정리 M-1 — 시험 항목
descriptive_cap). C''(§7-25 — 넣지 않음)에 ③ 을 더한 것이다.

C'(§7-19 — 넣지 않음)와 같은 상한이다. 질의 이름에 요부가 없으면(질의 업종으로 본 낱말 판정이
모두 약함 — 설명적 이름 안내의 "모두"와 같은 판정), 그 쌍에서도 질의 쪽에 요부가 없는 후보의
**이름 있는 판단** 등급을 주의까지로 둔다. 다른 것은 "이름이 거의 같은 후보는 그대로"의 뜻이다 —
C' 는 이름 전체끼리만 견줬는데, C'' 는 §7-19 남은 결정 ①에 적힌 두 가지를 더한다.

    ① 문자 종류마다의 부분 — 이름이 한글과 영문을 함께 쓰면 한글 부분·영문 부분도 따로 견준다
       (Cool Touch ↔ 쿨터치 COOL TOUCH 의 영문 부분 cooltouch). 이름 전체·부분 가운데 어느 짝이든
       통째 소리나 같은 문자끼리의 통째 철자가 기준값 이상이면 거의 같음.
    ② 인용상표(후보)가 질의 이름을 품음 — 질의의 붙여 쓴 꼴이 후보의 붙여 쓴 꼴 안에 그대로
       있거나, 질의의 통째 읽기 하나가 후보의 통째 읽기 하나 안에 그대로 있으면 거의 같음(BLACK
       CUBE ↔ 킴스쿡 블랙큐브). 질의가 짧으면(한글 2음절 이하·영문과 숫자 3자 이하 — 유명 상표
       판정의 길이 구간) 품음으로 보지 않는다.
    ③ (C''' — §7-26) 질의 이름에서 조각이 아닌 낱말(x3_pieces.is_piece_token 이 빼는 영어 기능어·
       숫자·영문 한 글자 — 엔진에 이미 있는 정의, 낱말은 X1 정규화의 회사 형태·부가어를 빼기 전
       낱말)을 뺀 꼴로 ② 를 다시 본다(B THE BLUE COFFEE → blue coffee ↔ SFG블루커피, Pet in garden →
       pet garden ↔ 펫가든). 뺀 것이 없거나, 뺀 꼴이 비거나 짧으면 ③ 은 보지 않는다. §7-25 에서
       C'' 가 내린 심결 유사 4쌍을 본 뒤 만든 안이다.

로고(이미지) 판단·유명 상표 확인으로 정해진 등급은 건드리지 않는다(엔진은 이 상한을 이름 있는
판단에만, 이미지 판단과 견주기 전에 쓴다 — multi_search._candidate_judgment). 통째 소리·철자·읽기·
길이 구간은 유명 상표 확인 모듈의 함수를 읽기만 한다(잠긴 모듈은 고치지 않는다).
"""

from __future__ import annotations

from . import famous_check as fc
from .axes import x1_phonetic as x1
from .axes import x3_pieces

THRESHOLD = 0.8  # 미리 고정(§7-25 — C' 의 두 값 가운데 정밀도 조건을 넘었던 값)
CAP_GRADE = "주의"
TRIGGER = "descriptive_cap"
GRADES = ("안전", "주의", "검토 권장", "위험")
_PART_SCRIPTS = ("H", "L")  # 부분으로 나눌 문자 종류 — 한글·영문(숫자는 부분으로 떼지 않음)

__all__ = ["CAP_GRADE", "THRESHOLD", "TRIGGER", "capped", "contains", "near_same", "parts",
           "piece_form", "query_plain", "similarity"]


def parts(key: str) -> tuple[str, ...]:
    """붙여 쓴 꼴의 문자 종류별 부분 — 한글과 영문이 함께 있을 때만 (한글 부분, 영문 부분),
    아니면 빈 튜플. 부분은 그 문자 종류의 조각을 차례대로 이은 것."""
    pieces = fc.split_pieces(key)
    by_script: dict[str, str] = {}
    for piece in pieces:
        kind = fc._char_class(piece[0])  # noqa: SLF001 — 판정 모듈의 문자 종류(읽기만)
        if kind in _PART_SCRIPTS:
            by_script[kind] = by_script.get(kind, "") + piece
    if len(by_script) < len(_PART_SCRIPTS):
        return ()
    return tuple(by_script[kind] for kind in _PART_SCRIPTS)


def _whole(key_a: str, key_b: str) -> float:
    """C' 의 이름 전체끼리 값 — 통째 소리와 같은 문자 종류끼리의 통째 철자 가운데 큰 값."""
    if not key_a or not key_b:
        return 0.0
    spelling = (fc.whole_spelling(key_a, key_b)
                if fc.script_label(key_a) == fc.script_label(key_b) else 0.0)
    return max(fc.whole_sound(key_a, key_b), spelling)


def similarity(name_a: str, name_b: str) -> float:
    """이름 전체와 문자 종류별 부분의 모든 짝 가운데 가장 큰 통째 값(①) — 0–1."""
    key_a, key_b = fc.text_key(name_a), fc.text_key(name_b)
    if not key_a or not key_b:
        return 0.0
    left = (key_a, *parts(key_a))
    right = (key_b, *parts(key_b))
    return max(_whole(a, b) for a in left for b in right)


def contains(query: str, candidate: str) -> bool:
    """후보가 질의 이름을 품는가(②) — 붙여 쓴 꼴이나 통째 읽기로. 짧은 질의는 아님."""
    key_q, key_c = fc.text_key(query), fc.text_key(candidate)
    if not key_q or not key_c or fc.length_class(key_q) == fc.LENGTH_SHORT:
        return False
    if key_q in key_c:
        return True
    readings_c = fc.whole_readings(key_c)
    return any(reading in other for reading in fc.whole_readings(key_q) for other in readings_c)


def piece_form(query: str) -> str:
    """③ 의 질의 꼴 — X1 정규화의 회사 형태·부가어를 빼기 전 낱말에서 조각이 아닌 낱말
    (x3_pieces.is_piece_token 이 빼는 영어 기능어·숫자·영문 한 글자)을 뺀 것을 띄어 이은 글자.
    뺀 낱말이 없거나 다 빠지면 빈 글자(③ 을 보지 않음)."""
    tokens = x1._normalize_tokens(str(query or ""), frozenset())[0]  # noqa: SLF001 — 제거 전 낱말
    kept = [token for token in tokens if x3_pieces.is_piece_token(token)]
    if not kept or len(kept) == len(tokens):
        return ""
    return " ".join(kept)


def near_same(query: str, candidate: str, limit: float = THRESHOLD) -> bool:
    """이름이 거의 같은 후보인가 — ① 이 기준값 이상이거나 ② 품음이거나 ③ 조각이 아닌 낱말을 뺀
    질의로 품음(짧으면 아님 — contains 가 본다)."""
    if similarity(query, candidate) >= limit or contains(query, candidate):
        return True
    stripped = piece_form(query)
    return bool(stripped) and contains(stripped, candidate)


def query_plain(distinct, split_name: str | None, goods) -> bool:
    """질의 이름에 요부가 없는가 — 질의 업종으로 본 낱말 판정이 모두 약함(업종이 없으면 업종
    없이)."""
    return bool(split_name) and not distinct.has_distinctive_part(split_name, goods or None)


def capped(grade: str, *, pair_plain: bool, near: bool | None) -> bool:
    """이 판단의 등급을 주의까지로 둘지 — 그 쌍에서 질의 쪽에 요부가 없고(pair_plain), 이름이 거의
    같지 않고(near False), 등급이 주의보다 높을 때. 질의 이름 자체에 요부가 없는지는 부르는 쪽이
    본다(near 가 None 이면 계산하지 않은 것 — 상한 없음)."""
    if not pair_plain or near is None or near:
        return False
    return GRADES.index(grade) > GRADES.index(CAP_GRADE)
