"""관념 점수 v1.4.8(설정 MARKLENS_X3_SCORER — 기본 labse, 되돌리기 minilm)의 엔진 연결 — FAKE_ML.

- 설정: 방식에 따라 관념 하한 기본값(0.7552·0.55)과 계수 JSON 이 정해진다(유명 예외 낱말·엔진
  규칙의 판 설정과 함께 — 기본 v1.4.16, MARKLENS_RULES=v1.4.14 는 v1.4.15, v1.4.13 은 v1.4.13,
  v1.4.12 는 v1.4.12, v1.4.11 은 v1.4.11,
  v1.4.10 은 v1.4.10, v1.4.9 는 v1.4.9,
  MARKLENS_FAMOUS_TOKENS=legacy 는 v1.4.8, minilm 이면 v1.4.7).
- 관념 후보 풀·뜻 유사 목록의 점수 = 후보의 관념 값(compute_pair_axes(..., x3_scorer="labse")) —
  쌍의 약한 낱말은 질의 업종 ∪ 후보 업종.
- 후보 순서 원칙: 카드 등급이 높은 후보가 낮은 후보보다 아래에 오지 않고, 같은 카드 등급 안에서는
  예전 순서. 되돌리기 설정이면 예전 순서 그대로.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.src.core import config, engine, semantic_search
from backend.src.core import multi_search as ms

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def ready(fake_ml_mode):
    if not fake_ml_mode:
        pytest.skip("FAKE_ML 픽스처(더미 9건) 전용 테스트")
    from fastapi.testclient import TestClient

    from backend.src.main import app

    with TestClient(app):
        yield


def _settings(**env: str) -> list[str]:
    """새 프로세스에서 설정을 읽어 [방식, 하한, 계수 JSON 경로의 파일 이름]."""
    code = ("from backend.src.core import config; from src.model import risk_model as rm; "
            "print(config.X3_SCORER, config.X3_MIN_SCORE, "
            "rm.resolve_model_path(x3_scorer=config.X3_SCORER, "
            "famous_tokens=config.FAMOUS_TOKENS, rules=config.RULES).name)")
    clean = {key: value for key, value in os.environ.items()
             if key not in ("MARKLENS_X3_SCORER", "MARKLENS_X3_MIN_SCORE", "MARKLENS_RISK_MODEL",
                            "MARKLENS_FAMOUS_TOKENS", "MARKLENS_RULES", "MARKLENS_RULES_ITEMS")}
    result = subprocess.run(
        [sys.executable, "-c", f"import sys; sys.path.insert(0, 'ml'); {code}"],
        cwd=REPO_ROOT, env={**clean, **env}, capture_output=True, text=True, check=True)
    return result.stdout.split()


def test_settings_follow_the_scorer():
    assert _settings() == ["labse", "0.7552", "risk_model_v1.4.16.json"]
    assert _settings(MARKLENS_RULES="v1.4.14") == ["labse", "0.7552", "risk_model_v1.4.15.json"]
    assert _settings(MARKLENS_RULES="v1.4.13") == ["labse", "0.7552", "risk_model_v1.4.13.json"]
    assert _settings(MARKLENS_RULES="v1.4.12") == ["labse", "0.7552", "risk_model_v1.4.12.json"]
    assert _settings(MARKLENS_RULES="v1.4.11") == ["labse", "0.7552", "risk_model_v1.4.11.json"]
    assert _settings(MARKLENS_RULES="v1.4.10") == ["labse", "0.7552", "risk_model_v1.4.10.json"]
    assert _settings(MARKLENS_RULES="v1.4.9") == ["labse", "0.7552", "risk_model_v1.4.9.json"]
    assert _settings(MARKLENS_RULES=" V1.4.16 ") == ["labse", "0.7552", "risk_model_v1.4.16.json"]
    assert _settings(MARKLENS_FAMOUS_TOKENS="legacy") == ["labse", "0.7552",
                                                         "risk_model_v1.4.8.json"]
    assert _settings(MARKLENS_X3_SCORER="minilm", MARKLENS_FAMOUS_TOKENS="legacy") == [
        "minilm", "0.55", "risk_model_v1.4.7.json"]
    assert _settings(MARKLENS_X3_SCORER="minilm") == ["minilm", "0.55", "risk_model_v1.4.7.json"]
    assert _settings(MARKLENS_X3_SCORER="MiniLM", MARKLENS_X3_MIN_SCORE="0.6") == [
        "minilm", "0.6", "risk_model_v1.4.7.json"]
    assert _settings(MARKLENS_X3_MIN_SCORE="") == ["labse", "0.7552", "risk_model_v1.4.16.json"]
    # v1.4.14 JSON(관념 단독 0.8665)은 따로 준 경로로만 — v1.4.15 의 되돌리기(§7-25)
    assert _settings(MARKLENS_RISK_MODEL=str(REPO_ROOT / "shared/model/risk_model_v1.4.14.json")
                     )[2] == "risk_model_v1.4.14.json"
    assert _settings(MARKLENS_RISK_MODEL=str(REPO_ROOT / "shared/model/risk_model_v1.4.6.json"),
                     MARKLENS_X3_SCORER="minilm")[2] == "risk_model_v1.4.6.json"


def test_labse_cache_takes_the_english_name_without_a_korean_name(ready, monkeypatch):
    """관념 캐시의 이름 = 엔진 후보의 이름(한글명, 없으면 영문명) — v1.4.10 x3_english_names.
    되돌리기(v1.4.9)는 예전처럼 한글명만."""
    records = [{"출원번호": "X1", "상표한글명": "", "상표영문명": "BLUE OCEAN"},
               {"출원번호": "X2", "상표한글명": "바다", "상표영문명": "SEA"},
               {"출원번호": "X3", "상표한글명": "", "상표영문명": "QZXV"}]
    monkeypatch.delenv("MARKLENS_RULES_ITEMS", raising=False)
    monkeypatch.setenv("MARKLENS_RULES", "v1.4.10")
    entries, excluded, _ = semantic_search._labse_entries(records)
    assert [(e.application_number, e.name) for e in entries] == [("X1", "BLUE OCEAN"),
                                                                 ("X2", "바다")]
    assert excluded == 1  # 뜻 없는 영문명은 예전처럼 뺀다
    monkeypatch.setenv("MARKLENS_RULES", "v1.4.9")
    entries, excluded, _ = semantic_search._labse_entries(records)
    assert [e.application_number for e in entries] == ["X2"] and excluded == 2


def test_labse_cache_is_rebuilt_when_the_rules_change(monkeypatch):
    """캐시를 만든 때의 규칙 항목이 지금과 다르면 _fresh 가 거짓 — 다시 만든다."""
    from src import rules

    monkeypatch.delenv("MARKLENS_RULES_ITEMS", raising=False)
    monkeypatch.setattr(config, "X3_SCORER", "labse")
    for key, value in (("ready", True), ("load_token", engine.state.load_token),
                       ("scorer", "labse"), ("rules_items", frozenset(rules.ITEMS))):
        monkeypatch.setattr(semantic_search.state, key, value)
    monkeypatch.setenv("MARKLENS_RULES", "v1.4.16")
    assert semantic_search._fresh()
    # 판이 바뀌면 식별력 항목이 달라져 관념 캐시의 이름 조각이 달라질 수 있다 — 다시 만든다
    monkeypatch.setenv("MARKLENS_RULES", "v1.4.14")
    assert not semantic_search._fresh()
    monkeypatch.setattr(semantic_search.state, "rules_items",
                        frozenset(rules.MODE_ITEMS["v1.4.14"]))
    assert semantic_search._fresh()
    monkeypatch.setenv("MARKLENS_RULES", "v1.4.13")
    assert not semantic_search._fresh()
    monkeypatch.setattr(semantic_search.state, "rules_items",
                        frozenset(rules.MODE_ITEMS["v1.4.13"]))
    assert semantic_search._fresh()
    monkeypatch.setenv("MARKLENS_RULES", "v1.4.12")
    assert not semantic_search._fresh()
    monkeypatch.setattr(semantic_search.state, "rules_items",
                        frozenset(rules.MODE_ITEMS["v1.4.12"]))
    assert semantic_search._fresh()
    monkeypatch.setenv("MARKLENS_RULES", "v1.4.11")
    assert not semantic_search._fresh()
    monkeypatch.setattr(semantic_search.state, "rules_items",
                        frozenset(rules.ITEMS_V1410 + rules.ITEMS_V1411))
    assert semantic_search._fresh()
    monkeypatch.setenv("MARKLENS_RULES", "v1.4.10")
    assert not semantic_search._fresh()
    monkeypatch.setattr(semantic_search.state, "rules_items", frozenset(rules.ITEMS_V1410))
    assert semantic_search._fresh()
    monkeypatch.setenv("MARKLENS_RULES", "v1.4.9")
    assert not semantic_search._fresh()


def test_bad_rules_stops_startup():
    clean = {key: value for key, value in os.environ.items() if key != "MARKLENS_RULES"}
    result = subprocess.run(
        [sys.executable, "-c", "from backend.src.core import config"], cwd=REPO_ROOT,
        env={**clean, "MARKLENS_RULES": "v1.5"}, capture_output=True, text=True)
    assert result.returncode != 0 and "MARKLENS_RULES" in result.stderr


def test_bad_scorer_stops_startup():
    clean = {key: value for key, value in os.environ.items() if key != "MARKLENS_X3_SCORER"}
    result = subprocess.run(
        [sys.executable, "-c", "from backend.src.core import config"], cwd=REPO_ROOT,
        env={**clean, "MARKLENS_X3_SCORER": "bert"}, capture_output=True, text=True)
    assert result.returncode != 0 and "MARKLENS_X3_SCORER" in result.stderr


def test_pool_score_equals_the_candidate_meaning_value(ready):
    """관념 후보 풀·뜻 유사 목록(labse_scores)과 후보의 관념 값(compute_pair_axes)이 같은 점수."""
    from src.axes import x3_pieces
    from src.axes.distinctiveness import load_distinctiveness
    from src.axes.pair_axes import clean_name, compute_pair_axes

    distinct = load_distinctiveness(with_goods=True)
    names = [("푸른 바다 횟집", {"S0101"}), ("바다", set()), ("커피 엘쏘", {"S0101"}),
             ("하늘 정원", {"G0301"}), ("엘쏘", set())]
    entries = []
    for index, (raw, goods) in enumerate(names):
        split = distinct.split_goods_suffix(clean_name(raw))
        entries.append(semantic_search.SemanticEntry(
            application_number=f"40{index:011d}", name=raw, image_key=None, applicant=None,
            nice_classes=(), text=x3_pieces.full_text(split), split=split,
            goods=frozenset(goods), pieces=x3_pieces.pieces_for(split, distinct)))
    for query, goods in (("푸른 바다", None), ("커피 봄", frozenset({"G0301"})), ("하늘", None)):
        scores = semantic_search.labse_scores(query, entries, goods)
        for entry, score in zip(entries, scores):
            axes = compute_pair_axes(query, entry.name, model=distinct, goods_a=goods,
                                     goods_b=entry.goods, x3_scorer="labse")
            assert (score is not None) == axes.has_meaning_both
            if score is not None:
                assert score == axes.x3_raw


def _candidate(appno: str, grade: str, rank: tuple[int, float], x2_img=None, rules=()):
    return SimpleNamespace(id=appno, grade=grade, rank=rank, axes={"x2_img": x2_img},
                           rule_triggers=tuple(rules))


def test_card_order_puts_higher_card_grades_first_and_keeps_order_within_a_grade():
    raised = _candidate("4", "검토 권장", (1, 0.2), rules=("standalone_x3",))  # p 는 주의
    raised_x1 = _candidate("5", "검토 권장", (1, 0.1), rules=("standalone_x1",))
    review = _candidate("2", "검토 권장", (2, 0.1))
    caution = _candidate("1", "주의", (1, 0.9), x2_img=0.8)
    caution_low = _candidate("3", "주의", (1, 0.9), x2_img=0.2)
    pool = [caution_low, raised, caution, raised_x1, review]

    def order(mode):
        return [c.id for c in sorted(pool, key=lambda c: ms._candidate_sort_key(c, order=mode))]

    assert order(None) == ["2", "1", "3", "4", "5"]  # v1.4.7 — p 로 정한 등급 자리
    assert order(ms.CARD_ORDER_ALL) == ["2", "4", "5", "1", "3"]  # 카드 등급 → 예전 순서
    assert order(ms.CARD_ORDER_X3) == ["2", "4", "1", "3", "5"]  # 관념 단독 규칙으로 오른 것만
    for mode in (None, ms.CARD_ORDER_ALL, ms.CARD_ORDER_X3):  # 같은 카드 등급 안 = 예전 순서
        same = [c for c in sorted(pool, key=lambda c: ms._candidate_sort_key(c, order=mode))
                if c.grade == "주의"]
        assert [c.id for c in same] == ["1", "3"]


def test_engine_orders_by_card_grade_and_rollback_keeps_the_old_order(ready, monkeypatch):
    def grades(**inputs):
        return [c for c in ms.search_pool(**inputs).candidates]

    for inputs in ({"name": "더미상표1"}, {"name": "더미상표3 커피", "goods_codes": ["S0101"]}):
        assert ms.card_order() == ms.CARD_ORDER_ALL
        found = grades(**inputs)
        indices = [ms.rm.GRADES.index(c.grade) for c in found]
        assert indices == sorted(indices, reverse=True)
        monkeypatch.setattr(config, "X3_SCORER", "minilm")
        assert ms.card_order() is None
        old = grades(**inputs)
        assert [c.id for c in old] == [c.id for c in sorted(old, key=ms._candidate_sort_key)]
        monkeypatch.setattr(config, "X3_SCORER", "labse")


def test_semantic_cache_follows_the_scorer(ready, monkeypatch):
    """방식이 바뀌면 다음 요청에서 캐시를 다시 만든다 — minilm 은 v1.4.7 의 행렬 캐시 그대로."""
    records = {
        "a.png": {"출원번호": "4020210000001", "상표한글명": "바다", "이미지파일": "a.png",
                  "출원인": "갑", "류": [35], "유사군": ["S0101"]},
        "b.png": {"출원번호": "4020210000002", "상표한글명": "푸른하늘", "이미지파일": "b.png",
                  "출원인": "을", "류": [35]},
        "c.png": {"출원번호": "4020210000003", "상표한글명": "엘쏘", "이미지파일": "c.png",
                  "출원인": "병", "류": [35]},
    }
    monkeypatch.setattr(engine.state, "storage_mode", "file")
    monkeypatch.setattr(engine.state, "trademark_lookup", records)
    monkeypatch.setattr(engine.state, "load_token", "x3-labse-test")
    result = semantic_search.search("바다", 5, 0.0)
    assert semantic_search.state.scorer == "labse" and semantic_search.state.matrix is None
    assert [m.entry.name for m in result.matches][0] == "바다" and result.matches[0].score == 1.0
    assert semantic_search.state.entries[0].goods == frozenset({"S0101"})
    assert semantic_search.state.entries[1].split == "푸른하늘"
    assert semantic_search.state.excluded_no_meaning == 1  # 엘쏘(조어)
    monkeypatch.setattr(config, "X3_SCORER", "minilm")
    old = semantic_search.search("바다", 5, 0.0)
    assert semantic_search.state.scorer == "minilm" and semantic_search.state.matrix is not None
    assert old.matches[0].entry.name == "바다" and old.matches[0].score == 1.0
    monkeypatch.setattr(config, "X3_SCORER", "labse")


def test_startup_warns_when_only_the_meaning_scorer_is_rolled_back(monkeypatch, caplog):
    """되돌리기 설정 조합(2026-11-29 v1.4.9·v1.4.10): 관념 점수만 되돌리면(minilm + registry) 경고,
    둘 다 되돌리거나(minilm + legacy) 기본(labse + registry + 규칙 v1.4.10)·규칙만 되돌리면
    (v1.4.9)·유명 예외 낱말만 되돌리면(labse + legacy) 경고 없음. 계수 JSON 이 설정과 어긋나면(따로
    준 경로) 그 경고, 옛 목록인데 규칙의 판을 v1.4.10 으로 주면 그 경고."""
    import logging

    models = {path: ms.rm.load_model(path) for path in
              (ms.rm.V147_MODEL_PATH, ms.rm.V148_MODEL_PATH, ms.rm.V149_MODEL_PATH,
               ms.rm.V1410_MODEL_PATH, ms.rm.V1411_MODEL_PATH)}

    def warnings(scorer: str, tokens: str, path, rules: str = "v1.4.9") -> list[str]:
        monkeypatch.setattr(config, "X3_SCORER", scorer)
        monkeypatch.setattr(config, "FAMOUS_TOKENS", tokens)
        monkeypatch.setattr(config, "RULES", rules)
        caplog.clear()
        with caplog.at_level(logging.WARNING, logger=ms.logger.name):
            ms._warn_settings(models[path])
        return [record.getMessage() for record in caplog.records]

    assert warnings("labse", "registry", ms.rm.V1411_MODEL_PATH, "v1.4.11") == []
    assert warnings("labse", "registry", ms.rm.V1410_MODEL_PATH, "v1.4.10") == []
    newer = warnings("labse", "registry", ms.rm.V1410_MODEL_PATH, "v1.4.11")
    assert len(newer) == 1 and "MARKLENS_RULES" in newer[0]
    assert warnings("labse", "registry", ms.rm.V149_MODEL_PATH) == []
    assert warnings("labse", "legacy", ms.rm.V148_MODEL_PATH) == []
    assert warnings("minilm", "legacy", ms.rm.V147_MODEL_PATH) == []
    only = warnings("minilm", "registry", ms.rm.V147_MODEL_PATH)
    assert len(only) == 1 and "MARKLENS_FAMOUS_TOKENS=legacy" in only[0]
    mismatch = warnings("labse", "registry", ms.rm.V148_MODEL_PATH)
    assert len(mismatch) == 1 and "MARKLENS_FAMOUS_TOKENS" in mismatch[0]
    rules = warnings("labse", "registry", ms.rm.V149_MODEL_PATH, "v1.4.10")
    assert len(rules) == 1 and "MARKLENS_RULES" in rules[0]
    legacy = warnings("labse", "legacy", ms.rm.V148_MODEL_PATH, "v1.4.10")
    assert len(legacy) == 1 and "MARKLENS_RULES" in legacy[0]


def test_settings_mismatch_blocks_only_undocumented_combinations(monkeypatch):
    """B6(2026-11-30): 설정에서 고른 계수 JSON 이 설정과 어긋나면 기동을 막는다. 문서에 적힌
    되돌리기 조합(기본·MARKLENS_RULES=v1.4.11·v1.4.10·v1.4.9·유명 예외 낱말 legacy·legacy + minilm·
    minilm 만)은 막지 않고, MARKLENS_RISK_MODEL 로 따로 준 파일(v1.4.6 로 띄우기)도 막지 않는다."""
    models = {path: ms.rm.load_model(path) for path in
              (ms.rm.V147_MODEL_PATH, ms.rm.V148_MODEL_PATH, ms.rm.V149_MODEL_PATH,
               ms.rm.V1410_MODEL_PATH, ms.rm.V1411_MODEL_PATH, ms.rm.V1412_MODEL_PATH,
               ms.rm.V1413_MODEL_PATH, ms.rm.V1414_MODEL_PATH, ms.rm.V1415_MODEL_PATH,
               ms.rm.V1416_MODEL_PATH,
               ms.rm.V146_MODEL_PATH)}
    monkeypatch.delenv(ms.rm.ENV_MODEL_PATH, raising=False)

    def mismatch(scorer: str, tokens: str, rules: str, path) -> str | None:
        monkeypatch.setattr(config, "X3_SCORER", scorer)
        monkeypatch.setattr(config, "FAMOUS_TOKENS", tokens)
        monkeypatch.setattr(config, "RULES", rules)
        return ms.settings_mismatch(models[path])

    documented = [("labse", "registry", "v1.4.16", ms.rm.V1416_MODEL_PATH),
                  ("labse", "registry", "v1.4.14", ms.rm.V1415_MODEL_PATH),
                  ("labse", "registry", "v1.4.13", ms.rm.V1413_MODEL_PATH),
                  ("labse", "registry", "v1.4.12", ms.rm.V1412_MODEL_PATH),
                  ("labse", "registry", "v1.4.11", ms.rm.V1411_MODEL_PATH),
                  ("labse", "registry", "v1.4.10", ms.rm.V1410_MODEL_PATH),
                  ("labse", "registry", "v1.4.9", ms.rm.V149_MODEL_PATH),
                  ("labse", "legacy", "v1.4.9", ms.rm.V148_MODEL_PATH),
                  ("minilm", "legacy", "v1.4.9", ms.rm.V147_MODEL_PATH),
                  ("minilm", "registry", "v1.4.9", ms.rm.V147_MODEL_PATH)]
    for combo in documented:
        assert mismatch(*combo) is None, combo
    blocked = [("labse", "legacy", "v1.4.16", ms.rm.V148_MODEL_PATH),
               ("labse", "registry", "v1.4.16", ms.rm.V1415_MODEL_PATH),
               ("labse", "registry", "v1.4.14", ms.rm.V1416_MODEL_PATH),
               ("labse", "legacy", "v1.4.14", ms.rm.V148_MODEL_PATH),
               ("labse", "registry", "v1.4.14", ms.rm.V1413_MODEL_PATH),
               ("minilm", "registry", "v1.4.11", ms.rm.V147_MODEL_PATH),
               ("labse", "registry", "v1.4.13", ms.rm.V1412_MODEL_PATH),
               ("labse", "registry", "v1.4.12", ms.rm.V1411_MODEL_PATH)]
    for combo in blocked:
        assert mismatch(*combo), combo
    monkeypatch.setenv(ms.rm.ENV_MODEL_PATH, str(ms.rm.V146_MODEL_PATH))  # 따로 준 파일은 경고만
    assert mismatch("labse", "registry", "v1.4.14", ms.rm.V146_MODEL_PATH) is None


def test_backend_start_sets_blas_threads_but_not_torch_threads():
    """2026-11-30 B5 — 백엔드 진입점은 numpy BLAS 변수만 기본 1로 두고(이미 정한 값은 그대로),
    torch 스레드도 바꾸는 OMP·MKL 은 건드리지 않는다. 새 프로세스로 본다."""
    code = ("import os\n"
            "os.environ.pop('OPENBLAS_NUM_THREADS', None)\n"
            "os.environ['VECLIB_MAXIMUM_THREADS'] = '3'\n"
            "for k in ('OMP_NUM_THREADS', 'MKL_NUM_THREADS'): os.environ.pop(k, None)\n"
            "import backend.src.main as m\n"
            "e = os.environ\n"
            "print(e['OPENBLAS_NUM_THREADS'], e['VECLIB_MAXIMUM_THREADS'],\n"
            "      'OMP_NUM_THREADS' in e, 'MKL_NUM_THREADS' in e, m.BLAS_THREAD_ENV)\n")
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                            cwd=Path(__file__).resolve().parents[2],
                            env={**os.environ, "MARKLENS_FAKE_ML": "1"}, timeout=300)
    assert result.returncode == 0, result.stderr[-2000:]
    assert result.stdout.strip().splitlines()[-1] == (
        "1 3 False False ('OPENBLAS_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS', 'NUMEXPR_NUM_THREADS')")
