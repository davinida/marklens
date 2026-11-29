"""관념 점수 v1.4.8(LaBSE + 조각 비교) 확인 — 기준 저장·회귀·확인용(설계 문서 §7-16).

    capture   지금 프로세스의 서비스(설정 그대로 — 되돌리기는 MARKLENS_X3_SCORER=minilm)로 응답을
              저장:
              시나리오 16종 × top_k 5·20 응답 32개(시간 값 제외, 바이트 비교용), 지어낸 이름 대조군
              200(v1.4.1)의 입력 조합 넷, 3차 비교 기준용 묶음(번역어·동의어 이름만·이름+업종, 흔한
              낱말만, 지어낸 이름, 무관한 질의 — 관념 단독 규칙을 끈 같은 검색과 함께), 인용상표
              266쌍·분쟁 쌍의 등급(학습 특징에 지금 서비스의 관념 점수를 넣어)
    compare   두 capture 를 견준다(4절 (가)(다)(라)(마)(바))
    scores    4절 (나) — 서비스의 관념 점수 함수와 2차 비교 스크립트의 M5·P0 점수를 모든 (질의, DB
              이름)에서 견준다
    freeze5   5절 — 확인용을 열기 전에 조건·설정을 고정(해시)
    holdout   5절 — 확인용 묶음을 지금 프로세스의 서비스로 한 번 잰다(v1.4.8·v1.4.7 각각)
    judge5    5절 — 두 holdout 결과로 조건 ①–③ 판정
    refit     6절 — 새 점수로 관념 계수만 다시 맞춘 값과 구간(진단 3절과 같은 방법, 기준용)

KIPRIS 호출 0. 결과는 저장소 밖 폴더(--out, 기본 ~/marklens-archive/x3-labse-20261129/)와
ml/data/trials/ 에만 둔다.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np

ML_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = ML_ROOT.parent
for _root in (ML_ROOT, REPO_ROOT):
    if str(_root) not in sys.path:
        sys.path.insert(0, str(_root))

from src.model import risk_model as rm  # noqa: E402

from scripts import x3_scorer_compare as xs  # noqa: E402

TRIALS = ML_ROOT / "data" / "trials"
ARCHIVE = Path.home() / "marklens-archive" / "x3-labse-20261129"
CONTROL = TRIALS / "named_search_thresholds_control.json"
SECOND_ARCHIVE = Path.home() / "marklens-archive" / "x3-scorer-2-20261129"
THIRD_RESULTS = TRIALS / "x3_scorer3_results.json"
REVIEW, RISK = "검토 권장", "위험"
X3_RULE = "standalone_x3"
TOP_K = 5
MODES = (("이름만", False, False), ("이름+업종", False, True), ("이름+이미지", True, False),
         ("이름+이미지+업종", True, True))
EXIT_STOP = 3
EXIT_REFUSED = 4


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def at_least(grade: str | None, floor: str) -> bool:
    return grade is not None and rm.GRADES.index(grade) >= rm.GRADES.index(floor)


def share(count: int, total: int) -> float | None:
    return round(count / total, 4) if total else None


def _write(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


# ---- 묶음 ----------------------------------------------------------------------------------------

def bundle_queries(half: str) -> dict:
    """1·2차 비교 묶음의 그 절반(기준용·확인용) — 번역어·동의어(원래 상표 id·업종 포함), 흔한
    낱말만, 지어낸 이름, 무관한 질의(정리하지 않은 채)."""
    first = json.loads((xs.ARCHIVE / "bundles.json").read_text(encoding="utf-8"))
    second = json.loads((SECOND_ARCHIVE / "bundles2.json").read_text(encoding="utf-8"))

    def pick(items):
        return [item for item in items if item["반"] == half]

    found = [{"질의": item["질의"], "원래_이름": item["원래_이름"], "원래_ids": item["원래_ids"],
              "업종": item.get("업종") or [], "묶음": name, "범위": item.get("범위", ""),
              "갈래": (f"{item.get('범위', '')}·{item.get('소리', '')}"
                     if name == "가_번역어" else "")}
             for name in ("가_번역어", "나_동의어") for item in pick(first["진단"][name])]
    return {"found": found,
            "무관한": [item["질의"] for item in pick(first["진단"]["다_무관한_사전어"])]
            + [item["질의"] for item in pick(first["무관한_사전어_추가"])],
            "흔한_낱말만": [item["질의"] for item in pick(first["진단"]["라_흔한_낱말만"])]
            + [item["질의"] for item in pick(second["라_흔한_낱말만_추가"])],
            "지어낸_이름": [item["질의"] for item in pick(second["마_지어낸_이름_대조군"])]}


# ---- 검색 ----------------------------------------------------------------------------------------

class Searcher:
    """엔진 한 프로세스 — multi_search 를 부르면서 그 안의 search_pool 결과도 받아 둔다."""

    def __init__(self, ms):
        self.ms = ms
        self.last_pool = None
        original = ms.search_pool

        def wrapped(*args, **kwargs):
            self.last_pool = original(*args, **kwargs)
            return self.last_pool

        ms.search_pool = wrapped

    def run(self, top_k: int = TOP_K, **inputs) -> dict:
        result = self.ms.multi_search(top_k=top_k, **inputs)
        data = result.to_dict()
        pool = self.last_pool
        return {"전체": data["overall"]["grade"], "유명_바닥": data["overall"].get("famous_floor"),
                "앞": [[c["id"], c["risk"]["grade"]] for c in data["candidates"]],
                "풀": [pool_row(candidate) for candidate in pool.candidates],
                "뜻_없음_안내": any(c.startswith("상표 이름이 사전에 없는") for c in
                                 data["overall"]["caveats"]),
                "관념_풀": pool.counts.get("semantic")}


def pool_row(candidate) -> list:
    """풀 후보 한 줄 — [id, 카드 등급, p 등급 자리, 등급 안 위치, x2_img, 규칙, x3, 업종 다름
    표시]."""
    cross = candidate.cross_goods or {}
    return [candidate.id, candidate.grade, int(candidate.rank[0]),
            round(float(candidate.rank[1]), 6),
            candidate.axes.get("x2_img"), list(candidate.rule_triggers), candidate.axes.get("x3"),
            bool(cross.get("flagged"))]


def without_x3_rule(model: dict) -> dict:
    """같은 모델에서 관념 단독 규칙만 끈 사본(관념 때문에 오른 전체 등급을 가르기 위해)."""
    out = copy.deepcopy(model)
    out["standalone_thresholds"]["x3_d"] = None
    return out


def load_context():
    from scripts import nameless_shared_threshold as nsh

    return nsh._context(rm.resolve_model_path())  # noqa: SLF001 — 같은 엔진·표본 A 적재


def capture_scenarios(context, searcher) -> dict:
    from scripts import named_shared_threshold as second

    ms = context["ms"]
    out = {}
    suggested = None
    for key, title, inputs in second.scenario_inputs(ms, context["service"]):
        if inputs.get("name") == "@S3":
            inputs["name"] = suggested
        for top_k in (5, 20):
            data = ms.multi_search(**inputs, top_k=top_k).to_dict()
            if key == "S3":
                suggested = data["overall"]["query_type"].get("suggested_name")
            data["meta"].pop("elapsed_ms")
            out[f"{key} {title} · top_k {top_k}"] = data
    return out


def capture_control(context, searcher) -> list[dict]:
    control = json.loads(CONTROL.read_text(encoding="utf-8"))
    a_by_key = {query.key: query for query in context["A"]}
    rows = []
    for half in ("기준용", "확인용"):
        for item in control["대조군"]["이름"][half]:
            image = context["service"](a_by_key[item["이미지"]].path.read_bytes())
            goods = sorted(item["유사군"]) or None
            row = {"이름": item["이름"], "반": half, "방식": {}}
            for mode, with_image, with_goods in MODES:
                row["방식"][mode] = searcher.run(
                    name=item["이름"], image=image if with_image else None,
                    goods_codes=goods if with_goods else None)
            rows.append(row)
    return rows


def capture_bundles(context, searcher, half: str) -> dict:
    """묶음 검색 — 각 질의를 지금 모델로, 그리고 관념 단독 규칙만 끈 모델로 한 번 더."""
    from scripts import nameless_shared_threshold as nsh

    ms = context["ms"]
    sets = bundle_queries(half)
    plain = ms.state.model
    quiet = without_x3_rule(plain)
    out: dict = {"found": [], "무관한": [], "흔한_낱말만": [], "지어낸_이름": []}
    for item in sets["found"]:
        entry = {"질의": item["질의"], "원래_ids": item["원래_ids"], "묶음": item["묶음"],
                 "범위": item["범위"], "갈래": item["갈래"]}
        for label, goods in (("이름만", None), ("이름+업종", sorted(item["업종"]) or None)):
            entry[label] = searcher.run(name=item["질의"], goods_codes=goods)
            with nsh.using_model(ms, quiet):
                entry[label + "·관념_규칙_끔"] = searcher.run(name=item["질의"], goods_codes=goods)
        out["found"].append(entry)
    for group in ("무관한", "흔한_낱말만", "지어낸_이름"):
        for query in sets[group]:
            entry = {"질의": query, "이름만": searcher.run(name=query)}
            with nsh.using_model(ms, quiet):
                entry["이름만·관념_규칙_끔"] = searcher.run(name=query)
            out[group].append(entry)
    return out


def service_x3(ms, name_a: str, name_b: str, goods: frozenset[str] | None,
               weak_run: int) -> tuple[float, bool]:
    """지금 서비스의 관념 점수(쌍의 약한 낱말은 그 업종·결합 규칙으로) — (x3_raw, 양쪽에 뜻)."""
    from backend.src.core import config as service_config

    extra = ({"x3_scorer": service_config.X3_SCORER}
             if hasattr(service_config, "X3_SCORER") else {})  # v1.4.7 코드에는 설정이 없다
    axes = ms.compute_pair_axes(name_a, name_b, model=ms.state.distinct, goods_a=goods,
                                weak_run_version=weak_run, x3_enabled=True, **extra)
    return float(axes.x3_raw), bool(axes.has_meaning_both)


def labelled_goods() -> dict:
    import csv

    with xs.LABELS.open(encoding="utf-8", newline="") as handle:
        return {(row["심판번호"], row.get("상표B_번호", "") or ""): frozenset(
            code.strip() for field in ("goods_codes_this", "goods_codes_prior")
            for code in (row.get(field) or "").split(";") if code.strip())
            for row in csv.DictReader(handle)}


def capture_pairs(context) -> dict:
    """인용상표 266쌍과 분쟁 쌍 — 학습 특징의 관념 값을 지금 서비스의 관념 점수로 바꿔(쌍의 업종,
    결합 규칙 1 = 학습 특징과 같은 약한 낱말) 엔진과 같은 식의 등급
    (named_goods_product.engine_grade)."""
    from scripts import goods_cap as gc
    from scripts import named_goods_product as ngp
    from scripts import train_risk_model as tr
    from scripts import train_risk_model_v14 as t4
    from scripts import x3_diagnosis as xd

    ms = context["ms"]
    model = ms.state.model
    goods_by_key = labelled_goods()
    rows = t4.load_dataset(tr.DEFAULT_FEATURES, tr.DEFAULT_EASY).rows

    def renamed(row) -> dict:
        features = t4.service_features(row, image_column=t4.RAW_IMAGE)
        features["mark_type"] = "결합-문자요부" if features["x2_whole"] is not None else "문자"
        name_a = (row.get("이름A") or "").strip()
        name_b = (row.get("이름B") or "").strip()
        goods = goods_by_key.get((str(row["심판번호"]), str(row.get("상대번호") or "")))
        x3, both = service_x3(ms, name_a, name_b, goods or None, 1)
        return {**features, "x3_d": x3 if both else features.get("x3_d"),
                "_저장값": features.get("x3_d"), "_양쪽에_뜻": both}

    case_ids = {query.key.split(":")[1] for query in context["A"]}
    cited = []
    for row in rows:
        if row.get("pair_source") != "trial" or str(row.get("심판번호")) not in case_ids:
            continue
        if not tr.has_name(row):
            continue
        features = renamed(row)
        stored = features.pop("_저장값")
        both = features.pop("_양쪽에_뜻")
        cited.append({"심판번호": str(row.get("심판번호")), "상대번호": row.get("상대번호"),
                      "쌍키": row.get("쌍키"), "라벨": row.get("최종라벨"),
                      "이름A": row.get("이름A"), "이름B": row.get("이름B"),
                      "x3": features.get("x3_d"), "저장_x3": stored, "양쪽에_뜻": both,
                      "등급": ngp.engine_grade(features, model)})
    assert len(cited) == len(gc.cited_pairs(case_ids)), "인용상표 쌍 수가 goods_cap 과 다르다"
    disputes = []
    data = xd.load_rows()
    base = xd.baseline_mask(data["y"], data["groups"])
    for index, row in enumerate(data["rows"]):
        if data["easy"][index] or not data["named"][index]:
            continue
        features = renamed(row)
        stored = features.pop("_저장값")
        both = features.pop("_양쪽에_뜻")
        disputes.append({"심판번호": str(row["심판번호"]), "쌍키": row.get("쌍키"),
                         "유사": int(data["y"][index]), "가중": float(data["weight"][index]),
                         "기준용": bool(base[index]), "x3": features.get("x3_d"),
                         "저장_x3": stored, "양쪽에_뜻": both,
                         "등급": ngp.engine_grade(features, model)})
    return {"인용상표": cited, "분쟁_쌍": disputes}


def command_capture(args) -> int:
    from backend.src.core import config as service_config

    out_dir = Path(args.out)
    started = time.perf_counter()
    context = load_context()
    ms = context["ms"]
    searcher = Searcher(ms)
    label = args.label
    meta = {"라벨": label, "시각": _now(), "모델": ms.state.model.get("version"),
            "관념_방식": getattr(service_config, "X3_SCORER", "(설정 없음 — v1.4.7 코드)"),
            "관념_하한": service_config.X3_MIN_SCORE,
            "단독_규칙_x3": (ms.state.model.get("standalone_thresholds") or {}).get("x3_d")}
    parts = args.parts.split(",")
    if "scenarios" in parts:
        scenarios = capture_scenarios(context, searcher)
        (out_dir / f"{label}_scenarios32.json").parent.mkdir(parents=True, exist_ok=True)
        (out_dir / f"{label}_scenarios32.json").write_text(
            json.dumps(scenarios, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"  시나리오 {len(scenarios)} ({time.perf_counter() - started:.0f}초)", flush=True)
    if "pairs" in parts:
        _write(out_dir / f"{label}_pairs.json", {"meta": meta, **capture_pairs(context)})
        print(f"  인용상표·분쟁 쌍 ({time.perf_counter() - started:.0f}초)", flush=True)
    if "bundles" in parts:
        _write(out_dir / f"{label}_bundles.json",
               {"meta": meta, **capture_bundles(context, searcher, xs.BASE)})
        print(f"  기준용 묶음 ({time.perf_counter() - started:.0f}초)", flush=True)
    if "control" in parts:
        _write(out_dir / f"{label}_control.json",
               {"meta": meta, "행": capture_control(context, searcher)})
    if "images" in parts:  # perf 가 쓰는 대조군 이미지 경로
        _write(out_dir / "control_images.json",
               {query.key: str(query.path) for query in context["A"]})
        print(f"  대조군 ({time.perf_counter() - started:.0f}초)", flush=True)
    print(json.dumps({**meta, "걸린_시간_s": round(time.perf_counter() - started, 1)},
                     ensure_ascii=False))
    return 0


# ---- 4절 (나)(다) — 점수 함수가 스크립트와 같은가 ----------------------------------------------

def script_m5_p0(sets: dict, records: list[dict]) -> tuple[list[str], dict[str, np.ndarray]]:
    """2차 비교 스크립트(고치지 않음)의 클래스·함수로 M5·P0 — 3차 비교 compute_labse 와 같은 차림
    (DB 이름 = 상표한글명을 다듬은 이름 가운데 P0 으로 뜻이 있는 것, 쌍의 약한 낱말은 업종 없이)."""
    from src.axes import distinctiveness as dx
    from src.axes import x3_semantic as x3

    from scripts import x3_scorer_compare2 as x2

    distinct = dx.load_distinctiveness()
    namer = xs.Namer(distinct)
    all_names = sorted({namer.name(str(record.get("상표한글명") or "")) for record in records
                        if str(record.get("상표한글명") or "").strip()} - {""})
    named_all = {name: x2.Named(name, x2.weak_of(distinct, name)) for name in all_names}
    pool = [name for name in all_names if named_all[name].meaningful("P0")]
    queries = all_queries(sets)
    cleaned = {query: namer.name(query) for query in queries}
    named_query = {query: x2.Named(cleaned[query], x2.weak_of(distinct, cleaned[query]))
                   for query in queries}
    pairs = {query: [x2.Pair2(cleaned[query], name, distinct.pair_generic(
        cleaned[query], name, None, weak_run_version=xs.WEAK_RUN_SERVICE)) for name in pool]
        for query in queries}
    space = xs.Space(x3.SentenceTransformerEmbedder(x2.LABSE), x2.BASELINE)
    texts: set[str] = set()
    for rows in pairs.values():
        for pair in rows:
            found = pair.texts("P0")
            if found and found[0] != found[1]:
                texts.update(found)
    for item in named_query.values():
        texts.update(item.texts + [x2.text_of(item.tokens)])
    space.prepare(texts)
    table = x2.PieceTable([named_all[name] for name in pool], space)
    values = {}
    for query in queries:
        base = x2.m2_scan("P0", pairs[query], space)
        values[query] = x2.scan("M5", "P0", base, named_query[query], table, space)
    return pool, values


def all_queries(sets: dict) -> list[str]:
    return list(dict.fromkeys([item["질의"] for item in sets["found"]] + sets["무관한"]
                              + sets["흔한_낱말만"] + sets["지어낸_이름"]))


def service_scores(pool: list[str], queries: list[str], *, goods_of=None) -> dict[str, np.ndarray]:
    """서비스의 관념 점수 함수(뜻 유사 목록·관념 후보 풀과 같은 semantic_search.labse_scores) —
    판정이 꺼지면 NaN. goods_of(이름) 가 있으면 그 이름의 업종(엔진처럼 쌍의 약한 낱말에), 없으면
    업종 없이."""
    from src.axes import distinctiveness as dx
    from src.axes import x3_pieces

    from backend.src.core import semantic_search

    distinct = dx.load_distinctiveness(with_goods=True)
    entries = [semantic_search.SemanticEntry(
        application_number=f"{index:05d}", name=name, image_key=None, applicant=None,
        nice_classes=(), text=x3_pieces.full_text(name), split=name,
        goods=frozenset(goods_of(name)) if goods_of else frozenset(),
        pieces=x3_pieces.pieces_for(name, distinct)) for index, name in enumerate(pool)]
    out = {}
    for query in queries:
        values = semantic_search.labse_scores(query, entries, None)
        out[query] = np.asarray([np.nan if value is None else value for value in values])
    return out


def command_scores(args) -> int:
    """(나) 모든 (질의, DB 이름)에서 서비스 = 스크립트(1e-6), (다) 그 점수로 3차 표의 켜짐 수."""
    from scripts import x3_scorer_compare3 as x3c

    started = time.perf_counter()
    sets = x3c.load_queries(x3c._paths(x3c.ARCHIVE))  # noqa: SLF001
    records = xs.load_records()
    pool, script = script_m5_p0(sets, records)
    print(f"  스크립트 M5·P0: 질의 {len(script)} × 이름 {len(pool)} "
          f"({time.perf_counter() - started:.0f}초)", flush=True)
    saved = np.load(x3c.ARCHIVE / "unrelated_scores.npz", allow_pickle=False)
    saved_pool = [str(name) for name in saved["pool"]]
    replay = np.stack([np.where(np.isnan(script[query]), 0.0, script[query])
                       for query in sets["무관한"]])
    queries = all_queries(sets)
    service = service_scores(pool, queries)
    print(f"  서비스 함수 ({time.perf_counter() - started:.0f}초)", flush=True)
    diffs, gate = [], 0
    worst = (0.0, None)
    for query in queries:
        a, b = script[query], service[query]
        gate += int(np.sum(np.isnan(a) != np.isnan(b)))
        both = ~np.isnan(a) & ~np.isnan(b)
        if both.any():
            diff = np.abs(a[both] - b[both])
            diffs.append(diff)
            if float(diff.max()) > worst[0]:
                index = int(np.flatnonzero(both)[int(np.argmax(diff))])
                worst = (float(diff.max()), [query, pool[index], float(a[index]), float(b[index])])
    diffs = np.concatenate(diffs) if diffs else np.zeros(0)
    # 엔진은 쌍의 약한 낱말을 후보 업종으로(이름만 넣은 질의) — 같은 함수로 업종을 넣으면
    # 달라지는 쌍
    goods_by_name: dict[str, set[str]] = {}
    from src.axes import distinctiveness as dx
    from src.axes.pair_axes import clean_name

    from backend.src.core.multi_search import valid_goods

    distinct = dx.load_distinctiveness(with_goods=True)
    for record in records:
        raw = str(record.get("상표한글명") or "").strip()
        if raw:
            name = distinct.split_goods_suffix(clean_name(raw))
            goods_by_name.setdefault(name, set()).update(valid_goods(record.get("유사군"))[0])
    with_goods = service_scores(pool, queries, goods_of=lambda name: goods_by_name.get(name, ()))
    moved = [(query, pool[index], float(service[query][index]), float(with_goods[query][index]))
             for query in queries
             for index in np.flatnonzero(np.abs(np.nan_to_num(service[query], nan=-1.0)
                                                - np.nan_to_num(with_goods[query], nan=-1.0))
                                         > 1e-9)]
    tau = rm.load_model(rm.V148_MODEL_PATH)["standalone_thresholds"]["x3_d"]
    removed = set(json.loads(THIRD_RESULTS.read_text(encoding="utf-8"))["1절"]["닿음으로_뺌"])

    def counts(scores: dict[str, np.ndarray]) -> dict:
        position = {name: index for index, name in enumerate(pool)}
        namer_split = {item["원래_이름"]: distinct.split_goods_suffix(clean_name(item["원래_이름"]))
                       for item in sets["found"]}
        found = [scores[item["질의"]][position[namer_split[item["원래_이름"]]]]
                 for item in sets["found"] if namer_split[item["원래_이름"]] in position]
        out = {"번역어·동의어": [int(np.sum(np.nan_to_num(found, nan=0.0) >= tau)), len(found)]}
        for group, queries_ in (("흔한_낱말만", sets["흔한_낱말만"]),
                                ("지어낸_이름", sets["지어낸_이름"]),
                                ("무관한_질의(정리)",
                                 [q for q in sets["무관한"] if q not in removed])):
            hit = sum(1 for query in queries_ if np.nanmax(np.nan_to_num(scores[query], nan=0.0))
                      >= tau)
            out[group] = [hit, len(queries_)]
        return out

    payload = {
        "시각": _now(), "질의": len(queries), "DB_이름": len(pool), "쌍": int(diffs.size),
        "판정이_다른_쌍": gate, "최대_차": float(diffs.max()) if diffs.size else 0.0,
        "1e-6_넘는_쌍": int(np.sum(diffs > 1e-6)), "가장_큰_차의_쌍": worst[1],
        "스크립트_다시_계산_=_3차_저장값": {
            "같은_DB_이름": saved_pool == pool,
            "최대_차": float(np.max(np.abs(replay - saved["M5_P0"]))) if saved_pool == pool
            else None},
        "켜짐(서비스_함수·업종_없이)": counts(service),
        "켜짐(스크립트)": counts(script),
        "후보_업종으로_달라지는_쌍": {"수": len(moved), "예": moved[:40]},
        "켜짐(서비스_함수·후보_업종)": counts(with_goods),
        "단독_규칙_기준": tau,
    }
    _write(Path(args.out) / "scores_check.json", payload)
    print(json.dumps({key: value for key, value in payload.items()
                      if key not in ("후보_업종으로_달라지는_쌍",)}, ensure_ascii=False, indent=1))
    print("후보 업종으로 달라지는 쌍", len(moved), moved[:10])
    ok = gate == 0 and payload["1e-6_넘는_쌍"] == 0
    return 0 if ok else EXIT_STOP


# ---- 4절 compare ---------------------------------------------------------------------------------

DEMO = {"크린토피야": "F2", "스타벅수": "F1", "파리바게트": "F3", "블루커피": "S1"}


def _load(out_dir: Path, label: str, part: str):
    path = out_dir / f"{label}_{part}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def old_order(rows: list[list]) -> list[list]:
    """같은 후보를 v1.4.7 정렬 키로(p 로 정한 등급 → 등급 안 위치 → x2_img → 출원번호)."""
    return sorted(rows, key=lambda row: (-row[2], -row[3],
                                         -(row[4] if row[4] is not None else -1.0), row[0]))


def order_change(run: dict, top_k: int = TOP_K) -> dict | None:
    """그 검색에서 후보 순서 원칙 때문에 앞 top_k 가 달라졌는가 — 달라졌으면 앞으로 온 후보(카드
    등급 > p 등급)의 규칙."""
    rows = run["풀"]
    new = [row[0] for row in rows[:top_k]]
    before = [row[0] for row in old_order(rows)]
    old = before[:top_k]
    if new == old:
        return None
    # 앞으로 온 후보 = 카드 등급이 p 로 정한 등급보다 높고(단독·도형 규칙) 예전 자리보다 앞에 온 것
    moved = [row for index, row in enumerate(rows[:top_k])
             if rm.GRADES.index(row[1]) > row[2] and before.index(row[0]) > index]
    rules = sorted({rule for row in moved for rule in row[5]
                    if rule.startswith("standalone_") or rule == "figure_x2_img"})
    return {"새로_든_후보": sum(row[0] not in old for row in moved), "규칙": rules}


def runs_of(bundles: dict | None, control: dict | None) -> list[tuple[str, str, dict]]:
    """(묶음, 질의, 검색) — 관념 규칙을 끈 검색은 뺀다."""
    out = []
    if bundles:
        for item in bundles["found"]:
            for label in ("이름만", "이름+업종"):
                out.append((f"찾기·{label}", item["질의"], item[label]))
        for group in ("무관한", "흔한_낱말만", "지어낸_이름"):
            for item in bundles[group]:
                out.append((group, item["질의"], item["이름만"]))
    if control:
        for row in control["행"]:
            for mode, run in row["방식"].items():
                out.append((f"대조군·{mode}", row["이름"], run))
    return out


def risk_precision(rows: list[dict], only_base: bool) -> dict:
    picked = [row for row in rows if row["기준용"] or not only_base]
    risk = [row for row in picked if row["등급"] == RISK]
    similar = sum(row["유사"] for row in risk)
    weight = sum(row["가중"] for row in risk)
    return {"쌍": len(picked), "위험": len(risk), "그_가운데_유사": similar,
            "정밀도": share(similar, len(risk)),
            "정밀도_사건_가중": (round(sum(row["가중"] * row["유사"] for row in risk) / weight, 4)
                         if weight else None)}


def compare_payload(out_dir: Path, before: str, after: str) -> dict:  # noqa: C901, PLR0912
    payload: dict = {"시각": _now(), "전": before, "후": after}
    scen_a, scen_b = _load(out_dir, before, "scenarios32"), _load(out_dir, after, "scenarios32")
    pairs_a, pairs_b = _load(out_dir, before, "pairs"), _load(out_dir, after, "pairs")
    bund_a, bund_b = _load(out_dir, before, "bundles"), _load(out_dir, after, "bundles")
    ctrl_a, ctrl_b = _load(out_dir, before, "control"), _load(out_dir, after, "control")
    if scen_a and scen_b:
        changed = {}
        for key, data in scen_a.items():
            if not key.endswith(f"top_k {TOP_K}"):
                continue
            other = scen_b[key]
            first = lambda d: d["candidates"][0]["title"] if d["candidates"] else None  # noqa: E731
            top = lambda d: [c["id"] for c in d["candidates"]]  # noqa: E731
            diff = {}
            if data["overall"]["grade"] != other["overall"]["grade"]:
                diff["전체"] = [data["overall"]["grade"], other["overall"]["grade"]]
            if first(data) != first(other):
                diff["1위"] = [first(data), first(other)]
            if top(data) != top(other):
                diff["앞_5"] = {"뺌": [c["title"] for c in data["candidates"]
                                     if c["id"] not in top(other)],
                               "더함": [c["title"] for c in other["candidates"]
                                      if c["id"] not in top(data)],
                               "순서만": set(top(data)) == set(top(other))}
            if diff:
                changed[key.split(" · ")[0]] = diff
        payload["(마)_시나리오_바뀐_것"] = changed
        demo = {}
        for name, key in DEMO.items():
            grade_a = next(v for k, v in scen_a.items() if k.startswith(key + " ")
                           and k.endswith(f"top_k {TOP_K}"))["overall"]
            grade_b = next(v for k, v in scen_b.items() if k.startswith(key + " ")
                           and k.endswith(f"top_k {TOP_K}"))["overall"]
            demo[name] = {"전": [grade_a["grade"], grade_a.get("risk")],
                          "후": [grade_b["grade"], grade_b.get("risk")],
                          "내려감": rm.GRADES.index(grade_b["grade"])
                          < rm.GRADES.index(grade_a["grade"])}
        payload["(라)_시연_넷"] = demo
    if pairs_a and pairs_b:
        cited_a, cited_b = pairs_a["인용상표"], pairs_b["인용상표"]
        assert [r["쌍키"] for r in cited_a] == [r["쌍키"] for r in cited_b]
        review_a = sum(at_least(r["등급"], REVIEW) for r in cited_a)
        review_b = sum(at_least(r["등급"], REVIEW) for r in cited_b)
        down = [{"심판번호": a["심판번호"], "이름A": a["이름A"], "이름B": a["이름B"],
                 "라벨": a["라벨"], "등급": [a["등급"], b["등급"]], "x3": [a["x3"], b["x3"]]}
                for a, b in zip(cited_a, cited_b)
                if rm.GRADES.index(b["등급"]) < rm.GRADES.index(a["등급"])]
        up = [{"심판번호": a["심판번호"], "이름A": a["이름A"], "이름B": a["이름B"],
               "라벨": a["라벨"], "등급": [a["등급"], b["등급"]], "x3": [a["x3"], b["x3"]]}
              for a, b in zip(cited_a, cited_b)
              if rm.GRADES.index(b["등급"]) > rm.GRADES.index(a["등급"])]
        payload["(라)_인용상표"] = {
            "쌍": len(cited_a), "검토_권장_이상": [share(review_a, len(cited_a)),
                                             share(review_b, len(cited_b))],
            "차(%p)": round((share(review_b, len(cited_b)) - share(review_a, len(cited_a)))
                            * 100, 2),
            "내려간_쌍": down, "올라간_쌍": up}
        payload["(라)_위험_정밀도"] = {
            "이름_있는_분쟁_쌍_전체": [risk_precision(pairs_a["분쟁_쌍"], False),
                               risk_precision(pairs_b["분쟁_쌍"], False)],
            "진단_기준용": [risk_precision(pairs_a["분쟁_쌍"], True),
                       risk_precision(pairs_b["분쟁_쌍"], True)]}
    if ctrl_a and ctrl_b:
        table = {}
        for mode, _, _ in MODES:
            grades_a = [row["방식"][mode]["전체"] for row in ctrl_a["행"]]
            grades_b = [row["방식"][mode]["전체"] for row in ctrl_b["행"]]
            a = share(sum(at_least(g, REVIEW) for g in grades_a), len(grades_a))
            b = share(sum(at_least(g, REVIEW) for g in grades_b), len(grades_b))
            table[mode] = {"질의": len(grades_a), "검토_권장_이상": [a, b],
                           "차(%p)": round((b - a) * 100, 2),
                           "위험": [sum(g == RISK for g in grades_a),
                                  sum(g == RISK for g in grades_b)],
                           "오른_질의": [row["이름"] for row, g1, g2 in
                                     zip(ctrl_a["행"], grades_a, grades_b)
                                     if rm.GRADES.index(g2) > rm.GRADES.index(g1)][:20],
                           "내려간_질의": sum(rm.GRADES.index(g2) < rm.GRADES.index(g1)
                                         for g1, g2 in zip(grades_a, grades_b))}
        payload["(라)_지어낸_이름_대조군"] = table
    if bund_b or ctrl_b:
        orders: dict = {"검색": 0, "앞이_바뀐_검색": 0, "규칙별": {}, "묶음별": {}}
        for group, _, run in runs_of(bund_b, ctrl_b):
            orders["검색"] += 1
            change = order_change(run)
            if change is None:
                continue
            orders["앞이_바뀐_검색"] += 1
            key = "·".join(change["규칙"]) or "(규칙 없음)"
            orders["규칙별"][key] = orders["규칙별"].get(key, 0) + 1
            orders["묶음별"][group] = orders["묶음별"].get(group, 0) + 1
        payload["(마)_순서_원칙으로_앞_5가_바뀐_검색"] = orders
    if (bund_a or ctrl_a) and (bund_b or ctrl_b):
        cross = {"앞_5_업종_다름_표시": [0, 0], "풀_업종_다름_표시": [0, 0], "검색": 0}
        meaning = {"이름": 0, "뜻_없음_안내가_바뀐_이름": []}
        for (group, query, run_a), (_, query_b, run_b) in zip(runs_of(bund_a, ctrl_a),
                                                               runs_of(bund_b, ctrl_b)):
            assert query == query_b
            cross["검색"] += 1
            for index, run in enumerate((run_a, run_b)):
                top = {row[0] for row in run["앞"]}
                cross["앞_5_업종_다름_표시"][index] += sum(
                    1 for row in run["풀"] if row[7] and row[0] in top)
                cross["풀_업종_다름_표시"][index] += sum(1 for row in run["풀"] if row[7])
            meaning["이름"] += 1
            if run_a["뜻_없음_안내"] != run_b["뜻_없음_안내"]:
                meaning["뜻_없음_안내가_바뀐_이름"].append(query)
        meaning["뜻_없음_안내가_바뀐_이름"] = sorted(set(meaning["뜻_없음_안내가_바뀐_이름"]))
        payload["(마)_업종_다름_표시"] = cross
        payload["(마)_뜻_없음_안내"] = meaning
    if bund_a and bund_b:
        payload["(바)_기준용_묶음"] = {before: bundle_effects(bund_a),
                                    after: bundle_effects(bund_b)}
        payload["(다)_검색에서_관념_단독_규칙"] = {before: search_triggers(bund_a),
                                          after: search_triggers(bund_b)}
    return payload


def _removed() -> set[str]:
    return set(json.loads(THIRD_RESULTS.read_text(encoding="utf-8"))["1절"]["닿음으로_뺌"])


def bundle_effects(bundles: dict) -> dict:
    """(바) — 번역어·동의어로 검색했을 때 원래 상표가 앞 5 안에 검토 권장 이상, 무관한·흔한 낱말만
    질의에서 관념 때문에 전체 등급이 오른 비율(관념 단독 규칙을 끈 같은 검색보다 높음)."""
    out: dict = {}
    for label in ("이름만", "이름+업종"):
        hit = 0
        for item in bundles["found"]:
            ids = set(item["원래_ids"])
            hit += any(cid in ids and at_least(grade, REVIEW)
                       for cid, grade in item[label]["앞"])
        out[f"번역어·동의어_{label}_원래_상표_앞_5_검토_권장_이상"] = [
            hit, len(bundles["found"]), share(hit, len(bundles["found"]))]
    removed = _removed()
    for group in ("무관한", "흔한_낱말만", "지어낸_이름"):
        items = bundles[group]
        if group == "무관한":
            items = [item for item in items if item["질의"] not in removed]
        rose = [item["질의"] for item in items
                if rm.GRADES.index(item["이름만"]["전체"])
                > rm.GRADES.index(item["이름만·관념_규칙_끔"]["전체"])]
        out[f"{group}_관념_때문에_전체_등급_오름"] = [len(rose), len(items),
                                              share(len(rose), len(items)), rose[:20]]
    return out


def search_triggers(bundles: dict) -> dict:
    """(다) — 검색(이름만)에서 관념 단독 규칙이 켜진 수: 번역어·동의어는 원래 상표 후보에서,
    나머지는 풀의 어느 후보에서든. 무관한 질의는 3차 비교처럼 닿음 25 를 뺀 287."""
    found = 0
    in_pool = 0
    for item in bundles["found"]:
        ids = set(item["원래_ids"])
        rows = [row for row in item["이름만"]["풀"] if row[0] in ids]
        in_pool += bool(rows)
        found += any(X3_RULE in row[5] for row in rows)
    out = {"번역어·동의어": [found, len(bundles["found"])], "원래_상표가_풀에_있음": in_pool}
    removed = _removed()
    for group in ("흔한_낱말만", "지어낸_이름", "무관한"):
        items = bundles[group]
        if group == "무관한":
            items = [item for item in items if item["질의"] not in removed]
        hit = sum(any(X3_RULE in row[5] for row in item["이름만"]["풀"]) for item in items)
        out[group if group != "무관한" else "무관한_질의(정리)"] = [hit, len(items)]
    return out


def command_compare(args) -> int:
    out_dir = Path(args.out)
    payload = compare_payload(out_dir, args.before, args.after)
    _write(out_dir / f"compare_{args.before}_{args.after}.json", payload)
    print(json.dumps(payload, ensure_ascii=False, indent=1)[:args.limit])
    return 0


# ---- 6절 refit — 새 점수로 관념 계수만 다시 맞추기(보고만) -------------------------------------

def new_feature_x3(rows: list[dict]) -> list[str]:
    """학습 특징 행마다 관념 값(x3_d)을 새 점수로 — 학습 특징을 만든 식(pairs_features.name_axes:
    접미 분리 뒤 이름, 쌍의 업종, 결합 규칙 1)에서 관념 점수만 x3_pieces 로 바꿔 다시 계산한다."""
    from src.axes import distinctiveness as dx
    from src.axes import x3_pieces
    from src.axes import x3_semantic as x3

    from scripts import pairs_features as pf

    distinct = dx.load_distinctiveness()
    label_rows = pf.read_csv(pf.DEFAULT_LABELS)
    goods_by_key = {pf.pair_key(row): pf._codes(row.get("goods_codes_this"))  # noqa: SLF001
                    | pf._codes(row.get("goods_codes_prior"))  # noqa: SLF001
                    for row in pf.target_rows(label_rows)}
    easy_rows = pf.read_csv(pf.DEFAULT_OUT.with_name(pf.DEFAULT_OUT.stem + "_easy.csv"))
    features = pf.read_csv(pf.DEFAULT_OUT)
    db_records = pf.read_db_records(pf.DEFAULT_METADATA)
    easy_goods = {old["심판번호"]: (goods_a or frozenset()) | (goods_b or frozenset())
                  for old, (goods_a, goods_b) in zip(
                      easy_rows, pf.easy_pair_goods(easy_rows, features, label_rows, db_records))}
    original = x3.semantic_similarity

    def pieces_similarity(name_a: str, name_b: str, *, extra_generic=frozenset()) -> float:
        value = x3_pieces.score(name_a, name_b, frozenset(extra_generic),
                                x3_pieces.pieces_for(name_b, distinct))
        return 0.0 if value is None else value

    out = []
    x3.semantic_similarity = pieces_similarity
    try:
        for row in rows:
            if row["pair_source"] == "trial":
                goods = goods_by_key.get(row.get("쌍키"), frozenset())
            else:
                goods = easy_goods.get(row["심판번호"], frozenset())
            axes = pf.name_axes(row.get("이름A") or "", row.get("이름B") or "", goods, distinct)
            out.append(axes["x3_d"])
    finally:
        x3.semantic_similarity = original
    return out


def command_refit(args) -> int:
    from scripts import train_risk_model as tr
    from scripts import train_risk_model_v14 as t4
    from scripts import x3_diagnosis as xd

    started = time.perf_counter()
    model = rm.load_model(rm.DEFAULT_MODEL_PATH)
    data = xd.load_rows()
    base = xd.baseline_mask(data["y"], data["groups"])
    boot = t4.Bootstrap(data["groups"], args.bootstrap, xd.SEED)
    stored = [float(row.get("x3_d")) for row in data["rows"]]  # 학습 특징의 값(이름 없으면 NaN)
    replaced = [float(value) if value not in ("", None) else float("nan")
                for value in new_feature_x3(data["rows"])]
    data = {**data, "values": [rm.design_values(tr.row_features({**row, "x3_d": value}))
                               for row, value in zip(data["rows"], replaced)]}
    changed = sum(1 for old, new in zip(stored, replaced)
                  if not (np.isnan(old) and np.isnan(new)) and not abs(old - new) < 5e-5)
    meaning = [values["miss_x3"] == 0.0 for values in data["values"]]
    payload = {"시각": _now(), "모델": model["version"], "부트스트랩": args.bootstrap,
               "행": len(data["rows"]), "관념_값이_바뀐_행": changed,
               "양쪽에_뜻이_있는_행": int(sum(meaning)),
               "기준용_행": int(base.sum()), "계수": xd.refit(data, base, model, boot),
               "걸린_시간_s": round(time.perf_counter() - started, 1)}
    _write(Path(args.out) / "refit_x3.json", payload)
    _write(TRIALS / "x3_labse_refit.json", payload)
    print(json.dumps(payload, ensure_ascii=False, indent=1))
    return 0


# ---- 4절 (사) — 기동·메모리·응답 시간 ---------------------------------------------------------

def _rss_mb() -> dict:
    """지금 RSS 와 지금까지의 최대 RSS(MB)."""
    import resource

    import psutil

    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024 / 1024  # macOS 는 바이트
    return {"지금": round(psutil.Process().memory_info().rss / 1024 / 1024, 1),
            "최대": round(peak, 1)}


def command_perf(args) -> int:
    """서버 lifespan 과 같은 적재(엔진·발음 캐시·업종·관념 캐시) 시간·RSS, 요청 100개(지어낸 이름
    대조군 기준용 100 — 입력 조합 넷을 돌아가며)의 응답 시간. --blas-threads 1 이면 numpy BLAS 를
    1스레드로(2차 비교에서 본 BLAS·torch 다툼이 서비스에도 있는지). 이미지 경로는 capture --parts
    images 가 만든 control_images.json."""
    import contextlib

    from threadpoolctl import threadpool_limits

    started = time.perf_counter()
    from backend.src.core import config as service_config
    from backend.src.core import (
        engine,  # noqa: I001 — engine 이 torch 를 faiss 보다 먼저 올린다
        goods,
        phonetic_search,
        semantic_search,
    )

    engine.load_all()
    phonetic_search.load_all()
    goods.load_all()
    semantic_search.load_all()
    from backend.src.core import multi_search as ms

    load_s = round(time.perf_counter() - started, 1)
    rss_loaded = _rss_mb()
    control = json.loads(CONTROL.read_text(encoding="utf-8"))
    from scripts import nameless_search_thresholds as nst

    image_paths = json.loads((Path(args.out) / "control_images.json").read_text(encoding="utf-8"))
    decode = nst.decoders()[0]
    items = control["대조군"]["이름"]["기준용"][:100]
    requests = []
    for index, item in enumerate(items):
        mode, with_image, with_goods = MODES[index % len(MODES)]
        image = decode(Path(image_paths[item["이미지"]]).read_bytes()) if with_image else None
        goods = (sorted(item["유사군"]) or None) if with_goods else None
        requests.append((mode, {"name": item["이름"], "image": image, "goods_codes": goods}))
    limit = (threadpool_limits(limits=args.blas_threads, user_api="blas") if args.blas_threads
             else contextlib.nullcontext())
    last: dict = {}
    original = ms.search_pool

    def wrapped(*pool_args, **pool_kwargs):  # 단계별 시간은 후보 풀 결과(PoolResult.timings)에
        last["pool"] = original(*pool_args, **pool_kwargs)
        return last["pool"]

    ms.search_pool = wrapped
    times, stages = [], {}
    with limit:
        for _, inputs in requests[:5]:  # 데우기(서버 lifespan 의 데우기와 같은 몫) — 세지 않음
            ms.multi_search(top_k=TOP_K, **inputs)
        for mode, inputs in requests:
            clock = time.perf_counter()
            ms.multi_search(top_k=TOP_K, **inputs)
            times.append((time.perf_counter() - clock) * 1000)
            for stage, value in last["pool"].timings.items():
                stages.setdefault(stage, []).append(value)
    data = np.asarray(times)
    payload = {
        "시각": _now(), "관념_방식": service_config.X3_SCORER,
        "모델": ms.state.model.get("version"), "BLAS_스레드": args.blas_threads or "기본",
        "적재_s": load_s, "적재_뒤_RSS_MB": rss_loaded, "요청_뒤_RSS_MB": _rss_mb(),
        "관념_캐시": {"건수": len(semantic_search.state.entries),
                   "미리_임베딩한_글자": semantic_search.state.pinned,
                   "적재_ms": round(semantic_search.state.load_ms)},
        "요청": len(times), "중앙값_ms": round(float(np.median(data)), 1),
        "95번째_ms": round(float(np.percentile(data, 95)), 1),
        "최대_ms": round(float(data.max()), 1),
        "단계_중앙값_ms": {stage: round(float(np.median(values)), 1)
                       for stage, values in stages.items()},
        "단계_95번째_ms": {stage: round(float(np.percentile(values, 95)), 1)
                       for stage, values in stages.items()},
    }
    _write(Path(args.out) / f"perf_{args.label}.json", payload)
    print(json.dumps(payload, ensure_ascii=False, indent=1))
    return 0


# ---- 5절 확인용 — 열기 전에 조건·설정을 고정하고 한 번만 연다 ------------------------------------

HOLDOUT_CONFIG = TRIALS / "x3_labse_holdout_config.json"
HOLDOUT_RESULTS = TRIALS / "x3_labse_holdout_results.json"
HOLDOUT_SETTINGS = {
    "목적": "관념 점수 v1.4.8 의 확인용 — 열기 전에 이 "
        "설정과 조건을 파일로 고정하고 해시를 적는다. "
            "확인용은 한 번만 연다(방식마다 holdout 한 번, "
            "결과 파일이 있으면 거절). 결과를 본 뒤에는 "
            "기준값(단독 규칙 0.8665·하한 0.7552)과 구현을 "
            "바꾸지 않는다. 조건을 하나라도 못 맞추면 "
            "멈추고 보고한다 — 기준값을 확인용에 맞춰 고치지 않는다.",
    "묶음": {
        "번역어·동의어": "1차 비교 bundles.json 진단 "
            "가_번역어·나_동의어 가운데 반 == 확인용(질의 글자 "
                     "sha256 첫 바이트 홀수 — 1·2차 비교가 나눈 그대로). 원래 상표 = 원래_ids",
        "흔한_낱말만": "1차 진단 라_흔한_낱말만 + 2차 "
            "bundles2.json 라_흔한_낱말만_추가, 반 == 확인용",
        "지어낸_이름": "2차 bundles2.json 마_지어낸_이름_대조군, 반 == 확인용",
        "무관한_질의": "1차 진단 다_무관한_사전어 + "
            "무관한_사전어_추가, 반 == 확인용 — 정리하지 않은 "
                   "채로(뜻이 닿는 질의를 빼지 않는다)",
        "분쟁_쌍": "관념축 진단(x3_diagnosis)의 확인용 — "
            "v1.4 학습 행을 묶음 단위 층화 5겹(seed 0)으로 "
                 "나눈 첫 겹(baseline_mask 가 False) 가운데 이름 있는 분쟁 쌍(쉬운 음성 아님)이고 "
                 "양쪽에 뜻이 있는 쌍(관념 판정 has_meaning_both — 두 방식이 같은 판정)",
    },
    "비교": "v1.4.8(기본 설정 — labse, 단독 규칙 0.8665, 하한 0.7552) 대 v1.4.7(되돌리기 "
            "MARKLENS_X3_SCORER=minilm — MiniLM, 0.7707, 0.55). 같은 묶음을 따로 띄운 프로세스에서",
    "검색": "통합 검색 multi_search(이름만 — 업종·이미지 "
        "없이, top_k 5). 번역어·동의어는 보고용으로 "
            "이름+업종(묶음의 업종)도",
    "단독_규칙이_켜짐(검색 단위 — 4절 (다)와 같은 정의)": {
        "번역어·동의어": "원래 상표의 후보가 검색 풀에 "
            "있고 그 후보의 rule_triggers 에 standalone_x3",
        "흔한_낱말만·지어낸_이름·무관한_질의": "검색 풀의 "
            "어느 후보든 rule_triggers 에 standalone_x3",
        "분쟁_쌍": "학습 특징에 그 방식의 관념 점수를 넣은 "
            "엔진 같은 식(named_goods_product.engine_grade)"
                 "의 관념 값 ≥ 그 방식의 단독 규칙 기준값",
    },
    "조건": {
        "①": "번역어·동의어에서 단독 규칙이 켜지는 비율이 v1.4.8 > v1.4.7",
        "②": "흔한 낱말만 같은 질의와 지어낸 이름에서 단독 "
            "규칙이 켜지는 비율이 각각 5% 이하(v1.4.8)",
        "③": "정리하지 않은 무관한 질의에서 단독 규칙이 켜지는 비율이 5% 이하(v1.4.8)",
    },
    "한도": 0.05,
    "보고만": ["분쟁 쌍에서 단독 규칙이 켜진 수와 그 가운데 유사 비율(두 방식)",
             "번역어·동의어로 검색했을 때 원래 상표가 앞 5 안에 검토 권장 이상으로 나오는 비율"
             "(이름만·이름+업종, 두 방식)"],
}
IMPLEMENTATION = ("ml/src/axes/x3_pieces.py", "ml/src/axes/x3_semantic.py",
                  "ml/src/axes/pair_axes.py", "ml/src/axes/distinctiveness.py",
                  "backend/src/core/semantic_search.py", "backend/src/core/multi_search.py",
                  "backend/src/core/config.py", "ml/src/model/risk_model.py",
                  "shared/model/risk_model_v1.4.8.json", "shared/model/risk_model_v1.4.7.json")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def holdout_inputs() -> dict[str, Path]:
    from scripts import train_risk_model as tr

    return {"bundles": xs.ARCHIVE / "bundles.json", "bundles2": SECOND_ARCHIVE / "bundles2.json",
            "pairs_features": Path(tr.DEFAULT_FEATURES), "pairs_easy": Path(tr.DEFAULT_EASY),
            "labels": xs.LABELS}


def holdout_hashes() -> dict:
    return {"설정_sha256": hashlib.sha256(json.dumps(HOLDOUT_SETTINGS, ensure_ascii=False,
                                                     sort_keys=True).encode()).hexdigest(),
            "스크립트_sha256": _sha(Path(__file__)),
            "구현_sha256": {name: _sha(REPO_ROOT / name) for name in IMPLEMENTATION},
            "입력_sha256": {name: _sha(path) for name, path in holdout_inputs().items()}}


def command_freeze5(args) -> int:
    if HOLDOUT_CONFIG.exists() and not args.force:
        print(f"이미 고정됨: {HOLDOUT_CONFIG} (--force 는 결과를 보기 전에만)")
        return EXIT_REFUSED
    if any(Path(args.out).glob("holdout_*.json")):
        print("확인용 결과가 이미 있어 다시 고정하지 않는다")
        return EXIT_REFUSED
    payload = {"시각": _now(), "설정": HOLDOUT_SETTINGS, **holdout_hashes()}
    _write(HOLDOUT_CONFIG, payload)
    print(json.dumps({key: payload[key] for key in ("시각", "설정_sha256", "스크립트_sha256")},
                     ensure_ascii=False))
    print("고정 파일 sha256:", _sha(HOLDOUT_CONFIG))
    return 0


def _frozen_ok() -> dict | None:
    if not HOLDOUT_CONFIG.exists():
        print("고정 파일이 없다 — freeze5 먼저")
        return None
    frozen = json.loads(HOLDOUT_CONFIG.read_text(encoding="utf-8"))
    now = holdout_hashes()
    problems = [key for key in now if frozen.get(key) != now[key]]
    if problems:
        print("고정한 뒤 바뀐 것:", problems)
        for key in problems:
            if isinstance(now[key], dict):
                print("  ", key, [name for name in now[key]
                                  if now[key][name] != (frozen.get(key) or {}).get(name)])
        return None
    return frozen


def holdout_disputes(context) -> list[dict]:
    """확인용 분쟁 쌍 가운데 양쪽에 뜻이 있는 쌍 — 지금 서비스의 관념 점수로."""
    from scripts import named_goods_product as ngp
    from scripts import train_risk_model_v14 as t4
    from scripts import x3_diagnosis as xd

    ms = context["ms"]
    model = ms.state.model
    goods_by_key = labelled_goods()
    data = xd.load_rows()
    base = xd.baseline_mask(data["y"], data["groups"])
    out = []
    for index, row in enumerate(data["rows"]):
        if base[index] or data["easy"][index] or not data["named"][index]:
            continue
        name_a, name_b = (row.get("이름A") or "").strip(), (row.get("이름B") or "").strip()
        goods = goods_by_key.get((str(row["심판번호"]), str(row.get("상대번호") or "")))
        x3, both = service_x3(ms, name_a, name_b, goods or None, 1)
        if not both:
            continue
        features = t4.service_features(row, image_column=t4.RAW_IMAGE)
        features["mark_type"] = "결합-문자요부" if features["x2_whole"] is not None else "문자"
        features["x3_d"] = x3
        out.append({"심판번호": str(row["심판번호"]), "쌍키": row.get("쌍키"),
                    "유사": int(data["y"][index]), "x3": round(x3, 6),
                    "켜짐": x3 >= float(model["standalone_thresholds"]["x3_d"]),
                    "등급": ngp.engine_grade(features, model)})
    return out


def command_holdout(args) -> int:
    from backend.src.core import config as service_config

    frozen = _frozen_ok()
    if frozen is None:
        return EXIT_REFUSED
    label = "v148" if service_config.X3_SCORER == "labse" else "v147"
    out_path = Path(args.out) / f"holdout_{label}.json"
    if out_path.exists():
        print(f"확인용은 한 번만 연다 — 이미 있음: {out_path}")
        return EXIT_REFUSED
    started = time.perf_counter()
    context = load_context()
    ms = context["ms"]
    searcher = Searcher(ms)
    sets = bundle_queries(xs.HALVES[1])
    results: dict = {"found": [], "흔한_낱말만": [], "지어낸_이름": [], "무관한": []}
    for item in sets["found"]:
        entry = {"질의": item["질의"], "원래_ids": item["원래_ids"], "묶음": item["묶음"]}
        for mode, goods in (("이름만", None), ("이름+업종", sorted(item["업종"]) or None)):
            entry[mode] = searcher.run(name=item["질의"], goods_codes=goods)
        results["found"].append(entry)
    for group in ("흔한_낱말만", "지어낸_이름", "무관한"):
        for query in sets[group]:
            results[group].append({"질의": query, "이름만": searcher.run(name=query)})
    payload = {"시각": _now(), "라벨": label, "모델": ms.state.model.get("version"),
               "관념_방식": service_config.X3_SCORER, "관념_하한": service_config.X3_MIN_SCORE,
               "단독_규칙_x3": ms.state.model["standalone_thresholds"]["x3_d"],
               "고정_설정_sha256": frozen["설정_sha256"], **results,
               "분쟁_쌍": holdout_disputes(context),
               "걸린_시간_s": round(time.perf_counter() - started, 1)}
    _write(out_path, payload)
    print(f"확인용 {label}: 번역어·동의어 {len(results['found'])}, 흔한 낱말만 "
          f"{len(results['흔한_낱말만'])}, 지어낸 이름 {len(results['지어낸_이름'])}, 무관한 "
          f"{len(results['무관한'])}, 분쟁 쌍 {len(payload['분쟁_쌍'])} "
          f"({payload['걸린_시간_s']}초)")
    return 0


def holdout_rates(result: dict) -> dict:
    found = [any(X3_RULE in row[5] for row in item["이름만"]["풀"]
                 if row[0] in set(item["원래_ids"])) for item in result["found"]]
    out = {"번역어·동의어": [sum(found), len(found), share(sum(found), len(found))]}
    for group in ("흔한_낱말만", "지어낸_이름", "무관한"):
        hits = [any(X3_RULE in row[5] for row in item["이름만"]["풀"]) for item in result[group]]
        out[group] = [sum(hits), len(hits), share(sum(hits), len(hits))]
    for mode in ("이름만", "이름+업종"):
        hit = sum(any(cid in set(item["원래_ids"]) and at_least(grade, REVIEW)
                      for cid, grade in item[mode]["앞"]) for item in result["found"])
        out[f"보고만_원래_상표_앞_5_검토_권장_이상({mode})"] = [
            hit, len(result["found"]), share(hit, len(result["found"]))]
    disputes = result["분쟁_쌍"]
    on = [row for row in disputes if row["켜짐"]]
    out["보고만_분쟁_쌍"] = {"양쪽에_뜻이_있는_쌍": len(disputes), "켜짐": len(on),
                        "그_가운데_유사": sum(row["유사"] for row in on),
                        "유사_비율": share(sum(row["유사"] for row in on), len(on))}
    return out


def command_judge5(args) -> int:
    frozen = _frozen_ok()
    if frozen is None:
        return EXIT_REFUSED
    out_dir = Path(args.out)
    new = json.loads((out_dir / "holdout_v148.json").read_text(encoding="utf-8"))
    old = json.loads((out_dir / "holdout_v147.json").read_text(encoding="utf-8"))
    limit = HOLDOUT_SETTINGS["한도"]
    rates = {"v148": holdout_rates(new), "v147": holdout_rates(old)}
    conditions = {
        "①": rates["v148"]["번역어·동의어"][2] > rates["v147"]["번역어·동의어"][2],
        "②": rates["v148"]["흔한_낱말만"][2] <= limit and rates["v148"]["지어낸_이름"][2] <= limit,
        "③": rates["v148"]["무관한"][2] <= limit,
    }
    payload = {"시각": _now(), "고정_설정_sha256": frozen["설정_sha256"],
               "고정_파일_sha256": _sha(HOLDOUT_CONFIG), "비율": rates, "조건": conditions,
               "통과": all(conditions.values())}
    _write(HOLDOUT_RESULTS, payload)
    _write(out_dir / "holdout_judge.json", payload)
    print(json.dumps(payload, ensure_ascii=False, indent=1))
    return 0 if payload["통과"] else EXIT_STOP


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = parser.add_subparsers(dest="command", required=True)
    capture = sub.add_parser("capture")
    capture.add_argument("--label", required=True)
    capture.add_argument("--out", default=str(ARCHIVE))
    capture.add_argument("--parts", default="scenarios,pairs,bundles,control")
    scores = sub.add_parser("scores")
    scores.add_argument("--out", default=str(ARCHIVE))
    compare = sub.add_parser("compare")
    compare.add_argument("before")
    compare.add_argument("after")
    compare.add_argument("--out", default=str(ARCHIVE))
    compare.add_argument("--limit", type=int, default=20000)
    refit = sub.add_parser("refit")
    refit.add_argument("--out", default=str(ARCHIVE))
    refit.add_argument("--bootstrap", type=int, default=1000)
    perf = sub.add_parser("perf")
    perf.add_argument("--label", required=True)
    perf.add_argument("--out", default=str(ARCHIVE))
    perf.add_argument("--blas-threads", type=int, default=0)
    freeze5 = sub.add_parser("freeze5")
    freeze5.add_argument("--out", default=str(ARCHIVE))
    freeze5.add_argument("--force", action="store_true")
    for name in ("holdout", "judge5"):
        sub.add_parser(name).add_argument("--out", default=str(ARCHIVE))
    args = parser.parse_args(argv)
    return {"capture": command_capture, "scores": command_scores, "compare": command_compare,
            "refit": command_refit, "perf": command_perf, "freeze5": command_freeze5,
            "holdout": command_holdout, "judge5": command_judge5}[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
