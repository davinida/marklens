"""유명 예외 낱말 v1.4.9(식별력 설계 §10) — 등록부 기준 목록, 겹침 규칙, 되돌리기.

A. 목록 파일(shared/distinctiveness/famous_tokens.json): 등록부의 표기에서만, 낱말마다 브랜드·표기·
   까닭, 스크립트를 다시 돌리면 같은 파일(새 프로세스 — 시험 환경의 가짜 변환표를 쓰지 않게).
B. 겹침 규칙(가짜 자료): 판정 업종에서 1호·3호로 약하고 브랜드 업종과 겹치지 않으면 유명 예외
   없음, 겹치면 유명 예외, 그 밖의 사유로 약하면 유명 예외, 업종 없으면 유명 예외, 유명 예외를 뺀
   판정 불변.
C. 업종 겹침 = 서비스의 유명 상표 확인이 설명적 사용 예외를 가를 때의 겹침과 같은 계산(판정 업종의
   류를 정하는 표 — 업종 세트의 류·코드별 대표 류 — 와 src.famous_check._overlap).
D. 되돌리기: MARKLENS_FAMOUS_TOKENS=legacy 는 옛 목록·규칙 없음.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from src.axes import distinctiveness as dx
from src.axes.goods_map import GoodsEntry, GoodsMap

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "ml" / "scripts" / "famous_tokens_build.py"


def _clean_env() -> dict[str, str]:
    return {key: value for key, value in os.environ.items() if not key.startswith("MARKLENS_")}


# --------------------------------------------------------------------------- A. 목록 파일


def test_token_file_comes_from_registry_notations():
    data = json.loads(dx.DEFAULT_FAMOUS_TOKENS_PATH.read_text(encoding="utf-8"))
    registry = json.loads((REPO_ROOT / "shared" / "famous_registry.json").read_text(
        encoding="utf-8"))
    notations = {(brand["name"], n["text"]) for brand in registry["brands"]
                 for n in brand["notations"]}
    assert data["version"] == dx.FAMOUS_TOKENS_VERSION
    assert data["counts"]["브랜드"] == len(registry["brands"]) == 58
    assert data["counts"]["표기"] == len(notations) == 129
    for token, rows in data["tokens"].items():
        assert rows and token == token.casefold()
        for row in rows:
            assert (row["브랜드"], row["표기"]) in notations
            assert row["까닭"] in ("붙여 쓴 표기 그대로",
                                 "여러 낱말 표기의 낱말 — 자기 업종에서 식별력 있음")
            if "자기_업종_판정" in row:
                assert row["자기_업종_판정"]["점수"] >= dx.THETA
    assert {"starbucks", "스타벅스", "스벅", "bbq", "비비큐", "파리바게뜨", "크린토피아"} <= set(
        data["tokens"])
    assert "그대로" not in data["tokens"] and "커피" not in data["tokens"]  # 옛 목록·설명 낱말
    skipped = {(item["브랜드"], item["표기"]) for item in data["skipped"]}
    assert skipped == {("GS25", "GS25"), ("맘스터치", "MOM'S TOUCH")}
    assert set(data["brands"]) == {brand["name"] for brand in registry["brands"]}
    assert data["source"]["등록부"]["path"] == "shared/famous_registry.json"


def test_build_script_reproduces_the_file():
    """같은 스크립트를 다시 돌리면 같은 파일(check — 다르면 종료 1)."""
    result = subprocess.run([sys.executable, str(SCRIPT), "check"], cwd=REPO_ROOT,
                            env=_clean_env(), capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    again = subprocess.run(
        [sys.executable, "-c",
         "import sys; sys.path[:0] = ['ml', '.']\n"
         "from scripts import famous_tokens_build as b\n"
         "print(b.payload_text(b.build_payload()) == b.payload_text(b.build_payload()))"],
        cwd=REPO_ROOT, env=_clean_env(), capture_output=True, text=True)
    assert again.stdout.strip().endswith("True"), again.stdout + again.stderr


def test_read_famous_tokens_maps_tokens_to_brand_industries():
    tokens, industries = dx.read_famous_tokens()
    assert set(industries) == tokens
    starbucks = industries["starbucks"]
    assert [item.brand for item in starbucks] == ["스타벅스"]
    assert starbucks[0].floor == pytest.approx(0.0252) and starbucks[0].goods_sets
    assert all(isinstance(codes, frozenset) for codes in starbucks[0].goods_sets)


# --------------------------------------------------------------------------- B·C. 겹침 규칙

GOODS = GoodsMap([
    GoodsEntry("사과", 31, ("G0211",)),
    GoodsEntry("커피", 30, ("G0301",)),
    GoodsEntry("커피 판매업", 35, ("S2003",)),
    GoodsEntry("앱 소프트웨어", 9, ("G390802",)),
    GoodsEntry("음식점업", 43, ("S4301",)),
])
APPLE = dx.FamousIndustry(brand="애플", goods_sets=(frozenset({"G390802"}),),
                          core_classes=frozenset({9}), preset_classes=frozenset({9}),
                          floor=0.0252)
CAFE = dx.FamousIndustry(brand="스타벅스", goods_sets=(frozenset({"G0301", "S2003"}),),
                         core_classes=frozenset(), preset_classes=frozenset({30, 35}),
                         floor=0.0252)
RETAIL = dx.FamousIndustry(brand="편의점", goods_sets=(frozenset({"S2003"}),),
                           core_classes=frozenset(), preset_classes=frozenset({35}),
                           floor=0.0252)


def _model(famous_industries=None, descriptive=None, stats=None) -> dx.Distinctiveness:
    names, classes = dx.goods_index(GOODS)
    terms = {"apple": dx.DescriptiveTerm("원재료", False, frozenset({29, 31}), "", True),
             "bbq": dx.DescriptiveTerm("용도", False, frozenset({43}), "", True)}
    industries = famous_industries if famous_industries is not None else {
        "apple": (APPLE,), "사과": (APPLE,), "bbq": (CAFE,), "서울": (APPLE,), "lg": (APPLE,)}
    return dx.Distinctiveness(stats or {}, famous=set(industries), goods_names=names,
                              famous_industries=industries, code_classes=classes,
                              descriptive=terms if descriptive is None else descriptive)


def test_rule_withholds_famous_exception_for_descriptive_words_in_other_industries():
    model = _model()
    apple = model.judge("apple", {"G0211"})  # 과일에서 3호 원재료, 애플 업종(9류)과 겹치지 않음
    assert apple.score == 0.0 and apple.reasons[0].startswith("3호 기술적 표장")
    assert model.famous_withheld("apple", {"G0211"})
    fruit = model.judge("사과", {"G0211"})  # 1호 보통명칭
    assert fruit.score == 0.0 and fruit.reasons[0].startswith("1호 보통명칭")
    assert model.judge("apple", {"G390802"}).reasons == ("유명 브랜드",)  # 자기 업종 — 1호·3호 아님
    assert model.judge("apple", None).reasons == ("유명 브랜드",)  # 업종 없음 — 겹침을 모름
    assert model.judge("apple", {"G0211"}, famous_exception=False) == apple  # 평소 판정과 같음


def test_rule_keeps_famous_exception_when_industries_overlap():
    model = _model()
    assert model.judge("bbq", {"S4301"}).score == 0.0  # 음식점(43류) 3호 용도 — 카페 업종과 안 겹침
    overlap = dict(model.famous_industries)
    overlap["bbq"] = (dx.FamousIndustry(brand="BBQ", goods_sets=(frozenset({"S4301"}),),
                                        core_classes=frozenset(), preset_classes=frozenset({43}),
                                        floor=0.0252),)
    kept = _model(overlap)
    assert kept.judge("bbq", {"S4301"}).reasons == ("유명 브랜드",)
    assert not kept.famous_withheld("bbq", {"S4301"})
    by_class = dict(overlap)
    by_class["apple"] = (dx.FamousIndustry(brand="애플", goods_sets=(), floor=0.0252,
                                           core_classes=frozenset({31}),
                                           preset_classes=frozenset()),)
    assert _model(by_class).judge("apple", {"G0211"}).reasons == ("유명 브랜드",)  # 핵심 류 겹침


def test_rule_keeps_famous_exception_for_other_weak_reasons():
    model = _model(stats={"서울": (50, 80)})
    assert model.judge("서울", {"G0211"}, famous_exception=False).reasons[0] == "4호 지명"
    assert model.judge("서울", {"G0211"}).reasons == ("유명 브랜드",)  # 지명 — 지금처럼 유명 예외
    assert model.judge("lg", {"G0211"}, famous_exception=False).reasons == ("6호 간단 표장",)
    assert model.judge("lg", {"G0211"}).reasons == ("유명 브랜드",)  # 간단한 표장 — 유명 예외


def test_without_industries_the_old_behaviour_stays():
    names, classes = dx.goods_index(GOODS)
    plain = dx.Distinctiveness({}, famous={"apple"}, goods_names=names, code_classes=classes,
                               descriptive={"apple": dx.DescriptiveTerm(
                                   "원재료", False, frozenset({31}), "", True)})
    assert plain.judge("apple", {"G0211"}).reasons == ("유명 브랜드",)  # 규칙 없음(legacy)
    assert not plain.famous_withheld("apple", {"G0211"})


def test_overlap_matches_the_famous_check_overlap():
    """서비스의 유명 상표 확인(src.famous_runtime.check → src.famous_check._overlap)과 같은 계산 —
    판정 업종의 류를 같은 표(업종 세트의 류·코드별 대표 류)로 정하고, 35류뿐인 코드 빼기·둘 다
    35류뿐이면 그대로·핵심 류까지 같은 값."""
    from src import famous_check as fc
    from src import famous_runtime as fr

    names, code_classes = dx.goods_index(GOODS)
    dist = dx.Distinctiveness({}, goods_names=names, code_classes=code_classes)
    codes_of = {"fruit": ("G0211",), "retail": ("S2003",), "cafe": ("G0301", "S2003")}
    classes_of = {"fruit": (31,), "retail": (35,), "cafe": (30, 35)}
    representative = fr.representative_classes(GOODS)
    assert dx.representative_classes(GOODS) == representative
    tables = dx.QueryClassTables(codes_of, classes_of, representative)

    def brand(industry: dx.FamousIndustry):
        return type("B", (), {"name_goods_sets": industry.goods_sets,
                              "core_classes": tuple(industry.core_classes),
                              "preset_classes": tuple(industry.preset_classes)})()

    for goods in ({"G0211"}, {"G0301"}, {"S2003"}, {"G390802", "S2003"}, {"S4301"},
                  {"G0301", "S2003"}, {"G0211", "S4301"}):
        service, _ = fr.classes_from_codes(sorted(goods), codes_of, classes_of, representative)
        classes = dx.query_classes(goods, tables, code_classes)
        assert classes == frozenset(service), goods
        for industry in (APPLE, CAFE, RETAIL):
            query = fc.prepare_query("x", sorted(goods), service)
            keep = fc._retail_only(classes) and fc._retail_only(  # noqa: SLF001
                industry.preset_classes)
            expected = fc._overlap(query, brand(industry), industry.floor, dist,  # noqa: SLF001
                                   classes, keep)[0]
            assert dx.famous_overlap(frozenset(goods), industry, code_classes,
                                     classes) == expected, (goods, industry.brand)
    assert dx.famous_overlap(frozenset(), APPLE, code_classes) is None


def test_judged_classes_follow_the_service_not_every_class_of_a_code():
    """유사군 코드 하나가 여러 류의 상품에 붙어 있으면 류 전부가 아니라 대표 류(상품이 가장 많은
    류)로 본다 — 서비스의 유명 상표 확인과 같게. 류 전부로 보면 덜 쓰이는 류(9)가 애플의 핵심 류와
    겹쳐 유명 예외가 남는다(2026-11-29 실제 DB 에서 apple 16칸이 이렇게 갈렸음)."""
    goods = GoodsMap([
        GoodsEntry("사과", 31, ("G0211",)),
        GoodsEntry("배", 31, ("G0211",)),
        GoodsEntry("과일 앱", 9, ("G0211",)),
        GoodsEntry("앱 소프트웨어", 9, ("G390802",)),
    ])
    names, code_classes = dx.goods_index(goods)
    terms = {"apple": dx.DescriptiveTerm("원재료", False, frozenset({31}), "", True)}
    tables = dx.query_class_tables(goods, presets=type("P", (), {"presets": ()})())
    assert tables.representative["G0211"] == 31
    common = dict(famous={"apple"}, famous_industries={"apple": (APPLE,)}, goods_names=names,
                  code_classes=code_classes, descriptive=terms)
    service = dx.Distinctiveness({}, class_tables=tables, **common)
    every = dx.Distinctiveness({}, **common)
    assert service.judge("apple", {"G0211"}).score == 0.0  # 대표 류 31 — 애플 업종(9류)과 안 겹침
    assert every.judge("apple", {"G0211"}).reasons == ("유명 브랜드",)  # 류 전부면 9 가 겹침


def test_loaded_rule_uses_the_same_tables_as_the_service_famous_check():
    """실제 자산(새 프로세스 — 시험 환경의 가짜 변환표를 쓰지 않게): 적재한 식별력의 류 표 =
    서비스의 유명 상표 확인이 만드는 표, 업종 세트 25개와 그 둘씩의 합집합에서 겹침 = 그 판정 모듈의
    겹침."""
    code = r"""
import sys; sys.path[:0] = ["ml", "."]
from itertools import combinations
from src import famous_check as fc
from src import famous_runtime as fr
from src.axes import distinctiveness as dx
from src.axes import goods_map as gm
dist = dx.load_distinctiveness(famous_tokens="registry")
goods_map = gm.load_goods_map()
codes_of, classes_of = fr.preset_tables(gm.load_business_presets(goods_map))
representative = fr.representative_classes(goods_map)
tables = dist.class_tables
assert {k: list(v) for k, v in tables.codes_of.items()} == codes_of
assert {k: list(v) for k, v in tables.classes_of.items()} == classes_of
assert tables.representative == representative
registry = {brand.name: brand for brand in fc.load_registry().brands}
floor = fr.load_confirmed()[0]["규칙"]["결합_하한"]
sets = [frozenset(v) for v in codes_of.values()]
sets += [a | b for a, b in combinations(sets, 2)]
checked = 0
for goods in sets:
    service, _ = fr.classes_from_codes(sorted(goods), codes_of, classes_of, representative)
    service = frozenset(service)
    assert dx.query_classes(goods, tables, dist.code_classes) == service
    for token, industries in dist.famous_industries.items():
        for industry in industries:
            brand = registry[industry.brand]
            keep = fc._retail_only(service) and fc._retail_only(brand.preset_classes)
            query = fc.prepare_query("x", sorted(goods), sorted(service))
            expected = fc._overlap(query, brand, floor, dist, service, keep)[0]
            got = dx.famous_overlap(goods, industry, dist.code_classes, service)
            assert got == expected, (token, industry.brand, sorted(goods)[:3])
            checked += 1
print("checked", checked)
"""
    result = subprocess.run([sys.executable, "-c", code], cwd=REPO_ROOT, env=_clean_env(),
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]
    assert "checked" in result.stdout


# --------------------------------------------------------------------------- D. 되돌리기


def test_mode_switch_and_cache(monkeypatch):
    monkeypatch.delenv(dx.ENV_FAMOUS_TOKENS, raising=False)
    assert dx.famous_tokens_mode() == "registry"
    monkeypatch.setenv(dx.ENV_FAMOUS_TOKENS, " LEGACY ")
    assert dx.famous_tokens_mode() == "legacy"
    assert dx.famous_tokens_mode("registry") == "registry"  # 인자가 먼저
    monkeypatch.setenv(dx.ENV_FAMOUS_TOKENS, "nope")
    with pytest.raises(ValueError):
        dx.famous_tokens_mode()
    monkeypatch.delenv(dx.ENV_FAMOUS_TOKENS)
    new = dx.load_distinctiveness(with_goods=False, famous_tokens="registry")
    old = dx.load_distinctiveness(with_goods=False, famous_tokens="legacy")
    assert new is not old  # 판마다 따로 캐시
    assert new.famous == dx.read_famous_tokens()[0] and new.famous_industries
    assert old.famous == dx.famous_tokens() and old.famous_industries is None
    assert new.token_score("starbucks") == 1.0
    assert old.token_score("starbucks") < 1.0  # 옛 목록에는 영문 표기가 없었다
