"""발음 풀 가지치기(한계 정리 S-2, 2026-12-01) — 결과 불변의 가드. 지어낸 이름만 써서 CI 에서도
돈다.

상한(_BoundIndex)이 X1 점수보다 작아지면 가지치기가 결과를 바꿀 수 있다 — X1 의 비용 상수·위치
가중치·포함 점수를 고치면 이 시험이 먼저 알린다. 실제 DB·질의 묶음의 대조는
ml/scripts/phonetic_prune_check.py.
"""

import pytest

from backend.src.core import engine, phonetic_search

# X1 함수는 phonetic_search 가 불러 둔 것을 쓴다(src 를 backend 보다 먼저 부르면 경로가 없다)
phonetic_similarity = phonetic_search.phonetic_similarity
pronunciation_candidates = phonetic_search.pronunciation_candidates

NAMES = [
    "스타벅스", "스타벅스커피", "스타벅수", "스타", "벅스", "커피", "커피빈", "빈커피", "블루커피",
    "블루보틀", "개미", "게미", "개", "게", "왜건", "웨건", "외건", "삼성", "삼송", "산성", "참숯",
    "참숫", "한독유압", "STARBUCKS", "Starbucks Coffee", "BLUE BOTTLE", "Paris Baguette",
    "파리바게뜨", "파리바게트", "CU", "GS25", "지에스25", "이마트24", "BBQ", "비비큐", "KAKAO",
    "카카오", "카카오페이", "페이", "맛있는 만두 전문점 1976 서울 본점 원조 할머니 손맛 그대로",
    "가나다라마바사아자차카타파하" * 4, "ONE WAY TICKET STUDIO", "원웨이", "Tatum", "테이텀",
    "레토", "Leto", "블루밍", "Blooming Air", "아시아내일", "asia tomorrow", "치킨", "치킨집",
    "교촌", "kyochon", "kiochon", "a", "ㅋㅋ", "123",
]
QUERIES = NAMES + ["스타벅스 리저브", "블루", "카페", "만두", "파리", "토마토", "Apollo", "아폴로",
                   "EBA", "에바", "가나다라", "커피 스타", "맛있는 만두"]


@pytest.fixture()
def pruned_state(monkeypatch):
    records = [{"출원번호": f"40{index:011d}", "상표한글명": name}
               for index, name in enumerate(NAMES)]
    entries, _ = phonetic_search.build_entries(records)
    monkeypatch.setattr(phonetic_search.state, "entries", entries)
    monkeypatch.setattr(phonetic_search.state, "bounds", phonetic_search._BoundIndex(entries))
    monkeypatch.setattr(phonetic_search.state, "ready", True)
    monkeypatch.setattr(phonetic_search.state, "load_token", engine.state.load_token)
    monkeypatch.setattr(phonetic_search, "PRUNE", True)
    return entries


def _snapshot(result):
    return [(m.rank, m.entry.application_number, m.similarity) for m in result.matches]


def test_upper_bound_is_never_below_the_x1_score(pruned_state):
    index = phonetic_search.state.bounds
    for query in QUERIES:
        bounds = index.upper_bounds(tuple(pronunciation_candidates(query)))
        for position, entry in enumerate(pruned_state):
            score = phonetic_similarity(query, entry.name)
            assert bounds[position] + 1e-12 >= score, (query, entry.name, bounds[position], score)


@pytest.mark.parametrize(("top_k", "floor"),
                         [(1, 0.0), (3, 0.0), (20, 0.0), (5, 0.5), (100, 0.0)])
def test_pruned_search_equals_the_full_search(pruned_state, monkeypatch, top_k, floor):
    for query in QUERIES:
        monkeypatch.setattr(phonetic_search, "PRUNE", False)
        full = phonetic_search.search(query, top_k, floor)
        monkeypatch.setattr(phonetic_search, "PRUNE", True)
        pruned = phonetic_search.search(query, top_k, floor)
        assert full.query_candidates == pruned.query_candidates
        assert _snapshot(full) == _snapshot(pruned), query


def test_pruning_skips_records_that_cannot_reach_the_top(pruned_state, monkeypatch):
    calls = []
    real = phonetic_search.phonetic_similarity

    def counting(a, b):
        calls.append(b)
        return real(a, b)

    monkeypatch.setattr(phonetic_search, "phonetic_similarity", counting)
    result = phonetic_search.search("스타벅스", 3, 0.0)
    assert [m.entry.name for m in result.matches][0] == "스타벅스"
    assert 0 < len(calls) < len(pruned_state)
