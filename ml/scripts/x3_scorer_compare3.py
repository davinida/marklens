"""관념(뜻) 점수 방식 3차 — 가린 판정으로 M2·P0 과 M5·P0 을 다시 고르고 서비스 기준값을 정한다.

2차 비교(ml/scripts/x3_scorer_compare2.py)에서 미리 정한 규칙대로 M5·P0 이 골라졌지만 문턱 기준
이득의 대부분이 무관한 질의 정리에서 나왔고, 그 정리 판정은 점수를 본 뒤에 했다. 이번에는 판정표에
질의와 DB 이름만 싣고(점수·방식·순위·맞은 조각 없음, 순서는 섞음) 판정을 마친 뒤에만 점수와 합친다.
재고 정해서 보고만 한다 — 서비스 코드·모델 파일·등급 기준은 바꾸지 않는다. 1·2차 스크립트는 고치지
않고 불러 쓴다.

    freeze     설정(판정 대상 고르기·판정 기준·고르는 규칙·기준값 규칙·부트스트랩)을 결과 전에 고정
    check0     0절 — 세 방식(M0·M2·P0·M5·P0)의 점수를 다시 계산해 저장(저장소 밖), 2차 값이 그대로
               나오는지, 서비스가 관념 점수에 거는 기준값
    table      1절 — 가린 판정표(질의, DB 이름)만 저장소 밖에 쓴다(점수를 찍지 않는다)
    summarize  판정표에 붙인 표시(저장소 밖 labels3.json)로 정리 → 2절 다시 고르기 → 3절 기준값
    report     표 → ml/data/trials/x3_scorer3_report.md

확인용은 열지 않고 계산도 하지 않는다. KIPRIS 호출 0.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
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

from src.axes import x3_semantic as x3  # noqa: E402

from scripts import x3_scorer_compare as xs  # noqa: E402 — 1차(M0 구현·묶음·지표)
from scripts import x3_scorer_compare2 as x2  # noqa: E402 — 2차(M2·M5·P0 구현)

TRIALS = ML_ROOT / "data" / "trials"
STEM = "x3_scorer3"
ARCHIVE = Path.home() / "marklens-archive" / "x3-scorer-3-20261129"
SECOND_ARCHIVE = x2.ARCHIVE
MODEL_JSON = REPO_ROOT / "shared" / "model" / "risk_model_v1.4.7.json"
EXIT_STOP = 3
EXIT_REFUSED = 4

SEED = 0
BOOTSTRAP = 1000
METHODS = ("M2·P0", "M5·P0")
REFERENCE, CANDIDATE = METHODS
TOP_SHARE = 0.25  # 1절 — 정리 전 최고 점수가 이 위쪽에 드는 무관한 질의
LABELS = ("닿음", "조금", "무관")
GAIN_5 = 0.10  # 2절 — M5·P0 의 5% 통과가 이만큼 이상 높고
LOSS_1 = 0.05  # 1% 통과가 이만큼 넘게 낮지 않으면 M5·P0
RATES = {"5%": 0.05, "2%": 0.02, "1%": 0.01}
M0_STANDALONE = 0.7707  # 지금 서비스(계수 JSON standalone_thresholds.x3_d)
M0_FLOOR = 0.55  # 지금 서비스(MARKLENS_X3_MIN_SCORE 기본값)
LABSE_TABLE_BASELINE = x3.BASELINES["sentence-transformers/LaBSE"]  # 관념 축 표의 값(0.2049)

SETTINGS = {
    "목적": ("점수와 방식을 가린 판정으로 무관한 질의를 다시 "
        "정리해 M2·P0 과 M5·P0 가운데 하나를 고르고, 고른 "
           "방식으로 서비스에 쓸 관념 기준값(단독 규칙 "
           "기준·후보 풀 하한·뜻 유사 목록 하한)을 정한다. 재고 "
           "정해서 보고만 한다 — 서비스 코드·모델 파일·등급 기준은 바꾸지 않는다."),
    "묶음": ("1·2차에서 나눈 것 그대로(1차 bundles.json, 2차 "
        "bundles2.json) — 기준용만. 맞는 짝(번역어·동의어) "
           "84, 무관한 질의 312(2차에서 뺀 16 포함), 흔한 "
           "낱말만 같음 73, 지어낸 이름 55, 분쟁 쌍 150(P0 기준 "
           "양쪽에 뜻). 확인용은 열지 않고 계산도 하지 않는다."),
    "방식": {
        "M2·P0": "2차의 M2·P0 그대로(x3_scorer_compare2 의 구현, LaBSE, 기준선 0.1753).",
        "M5·P0": "2차의 M5·P0 그대로.",
        "M0": ("지금 서비스 방식 — 1차 비교 스크립트의 "
            "구현(x3_scorer_compare 의 Pair·score, fixed=False, "
               "MiniLM, 기준선 0.3313). 3절에서 지금 서비스와 견주는 데만 쓴다."),
    },
    "판정_대상": ("기준용 무관한 질의 312개 가운데 정리 "
        "전 최고 점수(그 방식의 DB 풀에서, 뜻 없음은 0)가 "
              "M2·P0 이나 M5·P0 어느 한쪽에서라도 위쪽 25%에 드는 질의 — 큰 순으로 늘어놓아 "
              "⌈0.25·312⌉ = 78 번째 값 이상(같은 값은 모두 "
              "든다). 질의마다 두 방식 각각에서 가장 높은 "
              "점수를 준 DB 이름(다듬은 이름 전체)을 모으고, "
              "같은 (질의, DB 이름) 짝은 하나로 합친다."),
    "판정표": ("질의와 DB 이름만 싣는다 — 점수·방식·순위·맞은 조각은 싣지 않는다. 짝의 순서는 "
            "random.Random(0) 으로 섞고 번호를 붙인다. 판정을 모두 마친 뒤에만 점수와 합친다."),
    "판정_기준": {
        "닿음": ("질의가 그 이름이나 이름 안의 낱말과 "
            "번역어·동의어이거나 같은 대상을 가리킨다(바다와 sea, "
               "기쁨과 joy)."),
        "조금": "같은 갈래이거나 연상될 뿐 뜻은 다르다(월요일과 Sunday, 연필과 eraser).",
        "무관": ("그 밖. 철자나 발음만 비슷한 것(desert 와 "
            "dessert)도 무관 — 이런 무관에는 '철자·발음' "
               "표시를 따로 붙인다(3절의 보고용)."),
        "질의의_표시": "질의의 짝 가운데 하나라도 닿음이면 그 질의는 닿음.",
        "빼기": "닿음인 질의만 두 방식 모두에서 똑같이 "
            "무관한 질의 묶음에서 뺀다. 조금·무관은 그대로.",
    },
    "재는_것_2절": ("정리한 묶음으로 두 방식 각각: 5%·1% "
        "문턱(큰 순 ⌊rate·n⌋ 번째 다음 값 — 2차와 같은 "
                "함수) 통과 비율, 두 대조 묶음이 5%·1% 문턱을 "
                "넘는 비율·수, 분쟁 쌍 150 이 5%·1% 문턱을 "
                "넘는 수와 그 가운데 유사인 비율. 두 방식의 "
                "차이는 짝지은 부트스트랩 구간(맞는 짝·정리한 "
                "무관한 질의·대조 묶음을 각각 복원추출, 두 방식에 같은 추출)."),
    "고르는_규칙": (f"M5·P0 의 5% 문턱 통과가 M2·P0 보다 "
        f"{int(GAIN_5 * 100)}%p 이상 높고, 1% 문턱 통과가 "
                f"M2·P0 보다 {int(LOSS_1 * 100)}%p 넘게 낮지 "
                f"않으면 M5·P0, 아니면 M2·P0. 1% 조건은 서비스의 "
                "단독 규칙이 엄한 문턱에서 쓰이기 때문이다."),
    "기준값_규칙": {
        "단독_규칙": ("고른 방식에서 1절로 정리한 무관한 질의의 "
            "1% 문턱. 서비스 규칙은 '점수 ≥ 기준'이라 문턱을 "
                  "넷째 자리에서 올린 값(문턱보다 큰 가장 작은 "
                  "넷째 자리 수)으로 적는다. 부트스트랩 구간"
                  "(정리한 무관한 질의 복원추출)과 2% 문턱의 값도 나란히."),
        "하한": "후보 풀 하한·뜻 유사 목록 하한 = 같은 묶음의 5% 문턱(같은 방법으로 올림).",
        "척도": ("보정된 점수(clip((cos − c₀)/(1 − c₀), 0, 1), "
            "c₀ = 비교에 쓴 기준선 0.1753). 참고로 원 코사인과 "
               f"관념 축 표의 LaBSE 기준선({LABSE_TABLE_BASELINE})으로 보정한 값도 적는다."),
        "켜짐": ("단독 규칙이 켜진다 = 쌍의 점수 ≥ 기준(질의 "
            "묶음은 DB 풀의 어느 이름과든, 맞는 짝은 원래 "
               "상표와, 분쟁 쌍은 그 쌍)."),
        "견줌": ("같은 묶음에 M0(단독 규칙 0.7707, 하한 0.55)을 "
            "1차 구현으로 돌려 나란히. 무관한 질의는 1절로 "
               "정리한 묶음."),
        "보고만": "1절에서 무관으로 판정됐는데 고른 방식의 점수가 "
            "단독 규칙 기준 이상인 짝과 그 가운데 '철자·발음'.",
    },
    "부트스트랩": {"횟수": BOOTSTRAP, "씨앗": SEED},
    "서비스_기준값(0절)": {
        "단독_규칙": ("계수 JSON standalone_thresholds.x3_d "
            "= 0.7707 — 후보 쌍의 관념 점수(x3_d, 양쪽에 뜻이 "
                  "있을 때)가 이 값 이상이면 그 후보의 등급을 '검토 권장' 이상으로 올린다."),
        "후보_풀_하한": ("MARKLENS_X3_MIN_SCORE 0.55 — 통합 "
            "검색의 관념 풀: 질의 이름과 DB 이름(뜻 있는 이름 "
                     "전체)의 점수 상위 5 가운데 이 값 이상만 후보 풀에 든다."),
        "뜻_유사_목록_하한": ("같은 MARKLENS_X3_MIN_SCORE "
            "0.55 — 이름 확인 패널의 '뜻이 비슷한 후보'"
                       "(/semantic-search) 상위 5 가운데 이 값 이상만 보인다."),
    },
}


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


_round = xs._round  # noqa: SLF001
file_sha256 = xs.file_sha256
share = xs.share
threshold = xs.threshold


def settings_sha256(shas: dict[str, str]) -> str:
    payload = {"설정": SETTINGS, "묶음_sha256": shas}
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()
                          ).hexdigest()


def service_value(cut: float) -> float:
    """서비스 규칙(점수 ≥ 기준)에 쓸 값 — 문턱보다 큰 가장 작은 넷째 자리 수."""
    return math.floor(cut * 1e4 + 1e-9) / 1e4 + 1e-4


def rescale(value: float, baseline: float, other: float) -> float:
    """보정된 점수를 다른 기준선의 척도로(원 코사인을 거쳐)."""
    cosine = baseline + value * (1.0 - baseline)
    return (cosine - other) / (1.0 - other)


def top_queries(rows: list[dict], share_: float = TOP_SHARE) -> set[str]:
    """정리 전 최고 점수 위쪽 share — ⌈share·n⌉ 번째 값 이상(같은 값은 모두)."""
    values = sorted((row["최고"] for row in rows), reverse=True)
    if not values:
        return set()
    cut = values[min(len(values), math.ceil(share_ * len(values))) - 1]
    return {row["질의"] for row in rows if row["최고"] >= cut}


def judge_table(rows_by_method: dict[str, list[dict]], seed: int = SEED) -> list[dict]:
    """가린 판정표 — (질의, DB 이름) 짝만, 섞은 순서, 번호."""
    targets: set[str] = set()
    for rows in rows_by_method.values():
        targets |= top_queries(rows)
    pairs = sorted({(row["질의"], row["이름"]) for rows in rows_by_method.values() for row in rows
                    if row["질의"] in targets and row["이름"]})
    random.Random(seed).shuffle(pairs)
    return [{"번호": index + 1, "질의": query, "이름": name}
            for index, (query, name) in enumerate(pairs)]


def query_labels(table: list[dict], labels: dict) -> dict[str, str]:
    """짝의 표시 → 질의의 표시(하나라도 닿음이면 닿음, 아니면 조금이 있으면 조금, 아니면 무관)."""
    out: dict[str, str] = {}
    for row in table:
        label = labels[str(row["번호"])]["표시"]
        if label not in LABELS:
            raise ValueError(f"{row['번호']}: 표시가 셋 가운데 하나가 아니다 — {label}")
        current = out.get(row["질의"])
        if current is None or LABELS.index(label) < LABELS.index(current):
            out[row["질의"]] = label
    return out


def control_counts(values, cut: float) -> dict:
    values = np.asarray(values, dtype=float)
    return {"수": int(values.size), "넘음": int((values > cut).sum()),
            "비율": _round(float((values > cut).mean())) if values.size else None}


def dispute_counts(scores, similar, cut: float, *, at_least: bool = False) -> dict:
    scores, similar = np.asarray(scores, dtype=float), np.asarray(similar, dtype=float)
    over = scores >= cut if at_least else scores > cut
    hit = int((over & (similar == 1)).sum())
    return {"넘는_쌍": int(over.sum()), "그_가운데_유사": hit,
            "유사_비율": share(hit, int(over.sum()))}


def paired_bootstrap(methods: dict[str, dict], *, rounds: int = BOOTSTRAP, seed: int = SEED
                     ) -> dict:
    """methods[m] = {"맞는", "무관한", "흔한", "지어낸": 배열} — 두 방식에 같은
    추출. 5%·1% 통과와 대조 묶음 비율의 (후보 − 기준) 구간."""
    rng = np.random.default_rng(seed)
    first = methods[REFERENCE]
    sizes = {key: len(first[key]) for key in ("맞는", "무관한", "흔한", "지어낸")}
    keys = ("5%_통과", "1%_통과", "흔한_5%", "흔한_1%", "지어낸_5%", "지어낸_1%")
    draws = {key: [] for key in keys}
    for _ in range(rounds):
        index = {key: rng.integers(0, size, size) for key, size in sizes.items()}
        values = {}
        for method, data in methods.items():
            neg = np.asarray(data["무관한"])[index["무관한"]]
            cut5, cut1 = threshold(neg, 0.05), threshold(neg, 0.01)
            pos = np.asarray(data["맞는"])[index["맞는"]]
            weak = np.asarray(data["흔한"])[index["흔한"]]
            made = np.asarray(data["지어낸"])[index["지어낸"]]
            values[method] = {"5%_통과": (pos > cut5).mean(), "1%_통과": (pos > cut1).mean(),
                              "흔한_5%": (weak > cut5).mean(), "흔한_1%": (weak > cut1).mean(),
                              "지어낸_5%": (made > cut5).mean(), "지어낸_1%": (made > cut1).mean()}
        for key in keys:
            draws[key].append(values[CANDIDATE][key] - values[REFERENCE][key])
    return {key: [_round(np.percentile(vals, 2.5)), _round(np.percentile(vals, 97.5))]
            for key, vals in draws.items()}


def cut_interval(negative, rate: float, *, rounds: int = BOOTSTRAP, seed: int = SEED) -> list:
    rng = np.random.default_rng(seed)
    negative = np.asarray(negative, dtype=float)
    cuts = [threshold(negative[rng.integers(0, negative.size, negative.size)], rate)
            for _ in range(rounds)]
    return [_round(np.percentile(cuts, 2.5)), _round(np.percentile(cuts, 97.5))]


def choose(table: dict[str, dict]) -> dict:
    """고르는 규칙 — table[m] = {"5%": 통과, "1%": 통과}."""
    gain5 = table[CANDIDATE]["5%"] - table[REFERENCE]["5%"]
    gain1 = table[CANDIDATE]["1%"] - table[REFERENCE]["1%"]
    first = gain5 >= GAIN_5 - 1e-12
    second = gain1 >= -LOSS_1 - 1e-12
    return {"5%_차": _round(gain5), "1%_차": _round(gain1), "5%_조건(≥ +10%p)": bool(first),
            "1%_조건(> −5%p 아님)": bool(second),
            "고른_방식": CANDIDATE if first and second else REFERENCE}


def triggered(values, tau: float) -> dict:
    values = np.asarray(values, dtype=float)
    return {"수": int(values.size), "켜짐": int((values >= tau).sum()),
            "비율": _round(float((values >= tau).mean())) if values.size else None}


# ---- 명령 ----------------------------------------------------------------------------------------

def _paths(archive: Path) -> dict[str, Path]:
    return {"first": xs.ARCHIVE / "bundles.json", "second": SECOND_ARCHIVE / "bundles2.json",
            "second_raw": SECOND_ARCHIVE / "raw.json",
            "second_labels": SECOND_ARCHIVE / "labels_unrelated.json",
            "config": TRIALS / f"{STEM}_config.json", "check0": TRIALS / f"{STEM}_check0.json",
            "rows": archive / "rows3.json", "vectors": archive / "unrelated_scores.npz",
            "table": archive / "judge_table.json", "labels": archive / "labels3.json",
            "results": TRIALS / f"{STEM}_results.json", "report": TRIALS / f"{STEM}_report.md",
            "lists": archive / "lists3.json"}


def _write(path: Path, payload) -> None:
    xs._write(path, payload)  # noqa: SLF001


def _inputs() -> dict[str, Path]:
    out = dict(x2._inputs())  # noqa: SLF001
    out["계수_JSON"] = MODEL_JSON
    return out


def _shas(paths: dict) -> dict[str, str]:
    return {name: file_sha256(paths[name]) for name in ("first", "second")}


def command_freeze(args) -> int:
    paths = _paths(args.archive)
    if paths["config"].exists() and not args.force:
        print(f"거절: {paths['config']} 가 있습니다(--force — 결과를 본 뒤라면 보고할 것)",
              file=sys.stderr)
        return EXIT_REFUSED
    shas = _shas(paths)
    config = {"설정_sha256": settings_sha256(shas), "고정한_때": _now(), "묶음_sha256": shas,
              "설정": SETTINGS, "스크립트_sha256": file_sha256(Path(__file__)),
              "2차_스크립트_sha256": file_sha256(Path(x2.__file__)),
              "1차_스크립트_sha256": file_sha256(Path(xs.__file__)),
              "입력_sha256": {name: file_sha256(path) for name, path in _inputs().items()}}
    _write(paths["config"], config)
    print("설정 sha256", config["설정_sha256"])
    return 0


def _frozen(paths: dict) -> dict | None:
    if not paths["config"].exists():
        print("거절: 먼저 freeze", file=sys.stderr)
        return None
    config = json.loads(paths["config"].read_text(encoding="utf-8"))
    if config["설정_sha256"] != settings_sha256(_shas(paths)):
        print("거절: 설정이나 묶음이 고정본과 다릅니다", file=sys.stderr)
        return None
    changed = [name for name, path in _inputs().items()
               if file_sha256(path) != config["입력_sha256"].get(name)]
    if changed:
        print(f"거절: 고정한 뒤 입력이 바뀌었습니다: {changed}", file=sys.stderr)
        return None
    return config


def load_queries(paths: dict) -> dict:
    first = json.loads(paths["first"].read_text(encoding="utf-8"))
    second = json.loads(paths["second"].read_text(encoding="utf-8"))
    diagnosis = {name: x2.base_only(items) for name, items in first["진단"].items()}
    found = [{"질의": item["질의"], "원래_이름": item["원래_이름"], "묶음": name,
              "범위": item.get("범위", ""),
              "갈래": (f"{item.get('범위', '')}·{item.get('소리', '')}"
                     if name == "가_번역어" else "")}
             for name in ("가_번역어", "나_동의어") for item in diagnosis[name]]
    return {"found": found,
            "무관한": [item["질의"] for item in diagnosis["다_무관한_사전어"]]
            + [item["질의"] for item in x2.base_only(first["무관한_사전어_추가"])],
            "흔한_낱말만": [item["질의"] for item in diagnosis["라_흔한_낱말만"]]
            + [item["질의"] for item in x2.base_only(second["라_흔한_낱말만_추가"])],
            "지어낸_이름": [item["질의"] for item in x2.base_only(second["마_지어낸_이름_대조군"])]}


def compute_labse(sets: dict) -> tuple[dict, dict]:
    """M2·P0·M5·P0 — 2차 구현으로. (방식별 행, 무관한 질의의 점수 행렬·이름)."""
    from src.axes import distinctiveness as dx

    records = xs.load_records()
    distinct = dx.load_distinctiveness()
    namer = xs.Namer(distinct)
    all_names = sorted({namer.name(str(record.get("상표한글명") or "")) for record in records
                        if str(record.get("상표한글명") or "").strip()} - {""})
    named_all = {name: x2.Named(name, x2.weak_of(distinct, name)) for name in all_names}
    pool = [name for name in all_names if named_all[name].meaningful("P0")]
    position = {name: index for index, name in enumerate(pool)}
    queries = list(dict.fromkeys([item["질의"] for item in sets["found"]] + sets["무관한"]
                                 + sets["흔한_낱말만"] + sets["지어낸_이름"]))
    cleaned = {query: namer.name(query) for query in queries}
    named_query = {query: x2.Named(cleaned[query], x2.weak_of(distinct, cleaned[query]))
                   for query in queries}
    pairs = {query: [x2.Pair2(cleaned[query], name, distinct.pair_generic(
        cleaned[query], name, None, weak_run_version=xs.WEAK_RUN_SERVICE)) for name in pool]
        for query in queries}
    fixed, _, _ = x2.dispute_rows(namer, distinct)
    space = xs.Space(x3.SentenceTransformerEmbedder(x2.LABSE), x2.BASELINE)
    texts: set[str] = set()
    for rows in pairs.values():
        for pair in rows:
            found = pair.texts("P0")
            if found and found[0] != found[1]:
                texts.update(found)
    for item in named_query.values():
        texts.update(item.texts + [x2.text_of(item.tokens)])
    for item in fixed:
        found = item["쌍"].texts("P0")
        if found:
            texts.update(found)
        texts.update(item["A"].texts + item["B"].texts + [x2.text_of(item["A"].tokens)])
    space.prepare(texts)
    table = x2.PieceTable([named_all[name] for name in pool], space)
    out: dict = {}
    matrices: dict = {}
    for method in METHODS:
        mode, judge = x2.split_combo(method)
        values = {}
        for query in queries:
            base = x2.m2_scan(judge, pairs[query], space)
            values[query] = x2.scan(mode, judge, base, named_query[query], table, space)
        block: dict = {"찾기": []}
        for item in sets["found"]:
            target = position.get(namer.name(item["원래_이름"]))
            row = values[item["질의"]]
            score = None if target is None or np.isnan(row[target]) else float(row[target])
            block["찾기"].append({**{key: item[key] for key in ("질의", "원래_이름", "묶음", "범위",
                                                                "갈래")}, "점수": score})
        for group in ("무관한", "흔한_낱말만", "지어낸_이름"):
            block[group] = []
            for query in sets[group]:
                filled = np.where(np.isnan(values[query]), 0.0, values[query])
                best = int(np.argmax(filled))
                block[group].append({"질의": query, "최고": float(filled[best]),
                                     "이름": pool[best]})
        block["분쟁_쌍"] = [x2._or_zero(x2.combo_score(  # noqa: SLF001
            mode, judge, item["쌍"], item["A"], item["B"], space)) for item in fixed]
        out[method] = block
        matrices[method] = np.stack([np.where(np.isnan(values[query]), 0.0, values[query])
                                     for query in sets["무관한"]])
    out["분쟁_쌍_표지"] = [{"유사": item["유사"], "가중": item["가중"], "묶음": item["묶음"]}
                       for item in fixed]
    return out, {"pool": pool, **matrices}


def compute_m0(sets: dict) -> dict:
    """M0 — 1차 구현(x3_scorer_compare)으로, MiniLM·기준선 0.3313·fixed False."""
    from src.axes import distinctiveness as dx

    records = xs.load_records()
    namer = xs.Namer(dx.load_distinctiveness())
    names = xs.db_names(records, namer)
    queries = list(dict.fromkeys([item["질의"] for item in sets["found"]] + sets["무관한"]
                                 + sets["흔한_낱말만"] + sets["지어낸_이름"]))
    pairs = xs.query_scores(namer, queries, names)
    disputes, _ = xs.dispute_pairs(namer)
    space = xs.Space(x3.SentenceTransformerEmbedder(xs.MINILM), x3.BASELINES[xs.MINILM])
    space.prepare(xs.needed_texts([pair for rows in pairs.values() for pair in rows]
                                  + [row["쌍"] for row in disputes], False))
    _, found_rows = xs.found_table(sets["found"], pairs, names, namer, space, False)
    block = {"찾기": [{"질의": row["질의"], "점수": row["점수"]} for row in found_rows]}
    for group in ("무관한", "흔한_낱말만", "지어낸_이름"):
        block[group] = [{"질의": row["질의"], "최고": row["최고"], "이름": row["이름"]}
                        for row in xs.best_scores(sets[group], pairs, names, space, False)]
    block["분쟁_쌍"] = [xs.score(row["쌍"], space, False) or 0.0 for row in disputes]
    block["분쟁_쌍_유사"] = [row["유사"] for row in disputes]
    return block


def second_metrics(block: dict, removed: set[str]) -> dict:
    positive = [row["점수"] or 0.0 for row in block["찾기"]]
    negative_all = [row["최고"] for row in block["무관한"]]
    negative = [row["최고"] for row in block["무관한"] if row["질의"] not in removed]
    return {"정리_5%": xs.operating_point(positive, negative, 0.05)["맞는_짝이_넘는_비율"],
            "정리_전_5%": xs.operating_point(positive, negative_all, 0.05)["맞는_짝이_넘는_비율"]}


def command_check0(args) -> int:
    paths = _paths(args.archive)
    if _frozen(paths) is None:
        return EXIT_REFUSED
    started = time.perf_counter()
    sets = load_queries(paths)
    rows, matrices = compute_labse(sets)
    rows["M0"] = compute_m0(sets)
    _write(paths["rows"], rows)
    np.savez_compressed(paths["vectors"], pool=np.asarray(matrices["pool"]),
                        **{method.replace("·", "_"): matrices[method] for method in METHODS})
    second = json.loads(paths["second_raw"].read_text(encoding="utf-8"))
    second_labels = json.loads(paths["second_labels"].read_text(encoding="utf-8"))
    removed2 = {query for query, label in second_labels.items() if label["표시"] == "닿음"}
    same = {}
    for method in METHODS:
        old = second["조합"][method]
        found_gap = max(abs((a["점수"] or 0.0) - (b["점수"] or 0.0))
                        for a, b in zip(rows[method]["찾기"], old["찾기"]))
        best_gap = max(abs(a["최고"] - b["최고"]) for a, b in zip(rows[method]["무관한"],
                                                              old["무관한"]))
        names_same = all(a["이름"] == b["이름"] for a, b in zip(rows[method]["무관한"],
                                                              old["무관한"]))
        control_gap = max(abs(a["최고"] - b["최고"]) for group in ("흔한_낱말만", "지어낸_이름")
                          for a, b in zip(rows[method][group], old[group]))
        dispute_gap = max(abs(a - b) for a, b in zip(rows[method]["분쟁_쌍"], old["분쟁_쌍"]))
        same[method] = {"맞는_짝_점수_최대_차": _round(found_gap, 6),
                        "무관한_최고_점수_최대_차": _round(best_gap, 6),
                        "무관한_최고_이름_같음": names_same,
                        "대조_묶음_최대_차": _round(control_gap, 6),
                        "분쟁_쌍_최대_차": _round(dispute_gap, 6),
                        **second_metrics(rows[method], removed2)}
    model = json.loads(MODEL_JSON.read_text(encoding="utf-8"))
    from backend.src.core import config as service_config

    out = {"시각": _now(), "2차_값_다시": same,
           "2차_보고_값": {"M2·P0": {"정리_5%": 0.4524, "정리_전_5%": 0.4286},
                       "M5·P0": {"정리_5%": 0.6786, "정리_전_5%": 0.5}},
           "서비스_기준값": {"단독_규칙_x3_d(계수 JSON)":
                       model["standalone_thresholds"].get("x3_d"),
                       "X3_MIN_SCORE(설정 기본값)": service_config.Settings.model_fields[
                           "x3_min_score"].default,
                       "관념_풀_상위(POOL_SEMANTIC)": 5, "뜻_유사_목록_상위(TOP_K_MAX)": 5},
           "질의_수": {"맞는_짝": len(sets["found"]), **{key: len(sets[key]) for key in (
               "무관한", "흔한_낱말만", "지어낸_이름")}, "분쟁_쌍": len(rows["분쟁_쌍_표지"])},
           "걸린_시간_s": round(time.perf_counter() - started, 1)}
    _write(paths["check0"], out)
    print(json.dumps({"2차_값_다시": same}, ensure_ascii=False))
    return 0


def command_table(args) -> int:
    paths = _paths(args.archive)
    if _frozen(paths) is None:
        return EXIT_REFUSED
    if paths["table"].exists() and not args.force:
        print(f"거절: {paths['table']} 가 있습니다", file=sys.stderr)
        return EXIT_REFUSED
    rows = json.loads(paths["rows"].read_text(encoding="utf-8"))
    table = judge_table({method: rows[method]["무관한"] for method in METHODS})
    _write(paths["table"], table)
    print(json.dumps({"판정_대상_질의": len({row["질의"] for row in table}), "짝": len(table)},
                     ensure_ascii=False))
    return 0


def command_summarize(args) -> int:  # noqa: C901, PLR0915 — 표가 많을 뿐 순서대로
    paths = _paths(args.archive)
    config = _frozen(paths)
    if config is None:
        return EXIT_REFUSED
    rows = json.loads(paths["rows"].read_text(encoding="utf-8"))
    table = json.loads(paths["table"].read_text(encoding="utf-8"))
    labels = json.loads(paths["labels"].read_text(encoding="utf-8"))
    missing = [row["번호"] for row in table if str(row["번호"]) not in labels]
    if missing:
        print(f"거절: 표시가 없는 짝 {len(missing)}개", file=sys.stderr)
        return EXIT_REFUSED
    by_query = query_labels(table, labels)
    removed = {query for query, label in by_query.items() if label == "닿음"}
    second_labels = json.loads(paths["second_labels"].read_text(encoding="utf-8"))
    differ = []
    for query in sorted(set(by_query) | set(second_labels)):
        old = second_labels.get(query, {}).get("표시", "읽지 않음")
        new = by_query.get(query, "대상 밖")
        if (old == "닿음") != (new == "닿음") or (old != new and old != "읽지 않음"
                                                and new != "대상 밖"):
            differ.append({"질의": query, "2차": old, "3차": new})
    results: dict = {"설정_sha256": config["설정_sha256"], "시각": _now(),
                     "1절": {"판정_대상_질의": len(by_query), "짝": len(table),
                            "짝의_표시": {label: sum(1 for item in labels.values()
                                                  if item["표시"] == label) for label in LABELS},
                            "질의의_표시": {label: sum(1 for value in by_query.values()
                                                   if value == label) for label in LABELS},
                            "철자·발음": sum(1 for item in labels.values()
                                         if item.get("철자_발음")),
                            "닿음으로_뺌": sorted(removed), "2차와_다르게": differ}}

    def arrays(method: str) -> dict:
        block = rows[method]
        return {"맞는": np.asarray([row["점수"] or 0.0 for row in block["찾기"]]),
                "무관한": np.asarray([row["최고"] for row in block["무관한"]
                                    if row["질의"] not in removed]),
                "무관한_전": np.asarray([row["최고"] for row in block["무관한"]]),
                "흔한": np.asarray([row["최고"] for row in block["흔한_낱말만"]]),
                "지어낸": np.asarray([row["최고"] for row in block["지어낸_이름"]]),
                "분쟁": np.asarray(block["분쟁_쌍"])}

    similar = [mark["유사"] for mark in rows["분쟁_쌍_표지"]]
    data = {method: arrays(method) for method in METHODS}
    section2 = {}
    for method, item in data.items():
        cuts = {key: threshold(item["무관한"], rate) for key, rate in RATES.items()}
        section2[method] = {
            "문턱": {key: _round(cut) for key, cut in cuts.items()},
            "5%_통과": xs.pass_rate(item["맞는"], cuts["5%"]),
            "1%_통과": xs.pass_rate(item["맞는"], cuts["1%"]),
            "정리_전_5%_통과": xs.operating_point(item["맞는"], item["무관한_전"], 0.05)[
                "맞는_짝이_넘는_비율"],
            "정리_전_1%_통과": xs.operating_point(item["맞는"], item["무관한_전"], 0.01)[
                "맞는_짝이_넘는_비율"],
            "흔한_낱말만": {key: control_counts(item["흔한"], cuts[key]) for key in ("5%", "1%")},
            "지어낸_이름": {key: control_counts(item["지어낸"], cuts[key]) for key in ("5%", "1%")},
            "분쟁_쌍": {key: dispute_counts(item["분쟁"], similar, cuts[key])
                      for key in ("5%", "1%")},
            "무관한_질의_수": int(item["무관한"].size)}
    section2["차의_구간(M5·P0 − M2·P0)"] = paired_bootstrap(
        {method: {key: item[key] for key in ("맞는", "무관한", "흔한", "지어낸")}
         for method, item in data.items()}, rounds=args.bootstrap)
    picked = choose({method: {"5%": section2[method]["5%_통과"], "1%": section2[method]["1%_통과"]}
                     for method in METHODS})
    section2["고르기"] = picked
    results["2절"] = section2

    chosen = picked["고른_방식"]
    item = data[chosen]
    cut1, cut2, cut5 = (threshold(item["무관한"], RATES[key]) for key in ("1%", "2%", "5%"))
    tau, floor = service_value(cut1), service_value(cut5)
    m0 = rows["M0"]
    m0_neg = np.asarray([row["최고"] for row in m0["무관한"] if row["질의"] not in removed])
    m0_arrays = {"맞는": np.asarray([row["점수"] or 0.0 for row in m0["찾기"]]),
                 "흔한": np.asarray([row["최고"] for row in m0["흔한_낱말만"]]),
                 "지어낸": np.asarray([row["최고"] for row in m0["지어낸_이름"]]),
                 "분쟁": np.asarray(m0["분쟁_쌍"]), "무관한": m0_neg}

    def effects(arrays_: dict, tau_: float, floor_: float, similar_) -> dict:
        found_rows = rows[chosen]["찾기"]
        groups = {"번역어": [i for i, row in enumerate(found_rows) if row["묶음"] == "가_번역어"],
                  "동의어": [i for i, row in enumerate(found_rows) if row["묶음"] == "나_동의어"]}
        positive = arrays_["맞는"]
        return {"단독_규칙": {
            "흔한_낱말만": triggered(arrays_["흔한"], tau_),
            "지어낸_이름": triggered(arrays_["지어낸"], tau_),
            "번역어·동의어": triggered(positive, tau_),
            **{name: triggered(positive[index], tau_) for name, index in groups.items()},
            "분쟁_쌍": dispute_counts(arrays_["분쟁"], similar_, tau_, at_least=True),
            "무관한_질의(정리)": triggered(arrays_["무관한"], tau_)},
            "하한": {"번역어·동의어가_하한_이상": triggered(positive, floor_),
                   "흔한_낱말만이_하한_이상": triggered(arrays_["흔한"], floor_),
                   "지어낸_이름이_하한_이상": triggered(arrays_["지어낸"], floor_),
                   "무관한_질의가_하한_이상": triggered(arrays_["무관한"], floor_)}}

    baseline = x2.BASELINE
    section3 = {
        "고른_방식": chosen,
        "단독_규칙_기준": {"값": _round(tau), "1%_문턱": _round(cut1),
                       "1%_문턱_구간": cut_interval(item["무관한"], 0.01, rounds=args.bootstrap),
                       "2%_문턱": _round(cut2),
                       "원_코사인": _round(baseline + tau * (1 - baseline)),
                       f"기준선_{LABSE_TABLE_BASELINE}_척도": _round(
                           rescale(tau, baseline, LABSE_TABLE_BASELINE))},
        "하한(후보 풀·뜻 유사 목록)": {"값": _round(floor), "5%_문턱": _round(cut5),
                               "5%_문턱_구간": cut_interval(item["무관한"], 0.05,
                                                        rounds=args.bootstrap),
                               "원_코사인": _round(baseline + floor * (1 - baseline)),
                               f"기준선_{LABSE_TABLE_BASELINE}_척도": _round(
                                   rescale(floor, baseline, LABSE_TABLE_BASELINE))},
        "고른_방식_효과": effects(item, tau, floor, similar),
        "M0_효과(0.7707·0.55)": effects(m0_arrays, M0_STANDALONE, M0_FLOOR, m0["분쟁_쌍_유사"]),
    }
    vectors = np.load(paths["vectors"])
    pool = [str(name) for name in vectors["pool"]]
    matrix = vectors[chosen.replace("·", "_")]
    queries = [row["질의"] for row in rows[chosen]["무관한"]]
    unrelated_over = []
    for row in table:
        label = labels[str(row["번호"])]
        if label["표시"] != "무관":
            continue
        score = float(matrix[queries.index(row["질의"]), pool.index(row["이름"])])
        if score >= tau:
            unrelated_over.append({"질의": row["질의"], "이름": row["이름"], "점수": _round(score),
                                   "철자_발음": bool(label.get("철자_발음"))})
    section3["보고만_무관인데_기준_이상"] = {
        "수": len(unrelated_over),
        "철자·발음": sum(1 for entry in unrelated_over if entry["철자_발음"])}
    results["3절"] = section3
    _write(args.out or paths["results"], results)
    _write(paths["lists"], {"무관인데_기준_이상": sorted(unrelated_over, key=lambda e: -e["점수"]),
                            "2차와_다르게": differ})
    print(json.dumps({"고르기": picked, "단독_규칙_기준": section3["단독_규칙_기준"]["값"],
                      "하한": section3["하한(후보 풀·뜻 유사 목록)"]["값"]}, ensure_ascii=False))
    return 0


def _pct(value) -> str:
    return "—" if value is None else f"{value * 100:.1f}%"


def report_text(results: dict) -> str:
    s2, s3 = results["2절"], results["3절"]
    lines = ["# 관념 점수 방식 3차 — 가린 판정과 서비스 기준값", "",
             f"설정 sha256 `{results['설정_sha256']}`", "",
             "## 1절", "", "```json", json.dumps(results["1절"], ensure_ascii=False, indent=1),
             "```",
             "", "## 2절", "",
             "| 방식 | 5% 문턱 | 5% 통과 | 1% 문턱 | 1% "
             "통과 | 흔한 낱말만 5%·1% | 지어낸 이름 5%·1% "
             "| 분쟁 쌍 5%(유사) | 분쟁 쌍 1%(유사) |",
             "|---|---:|---:|---:|---:|---|---|---|---|"]
    for method in METHODS:
        item = s2[method]
        lines.append(
            f"| {method} | {item['문턱']['5%']} | {_pct(item['5%_통과'])} | {item['문턱']['1%']} "
            f"| {_pct(item['1%_통과'])} "
            f"| "
            f"{_pct(item['흔한_낱말만']['5%']['비율'])}·{_pct(item['흔한_낱말만']['1%']['비율'])} "
            f"| "
            f"{_pct(item['지어낸_이름']['5%']['비율'])}·{_pct(item['지어낸_이름']['1%']['비율'])} "
            f"| {item['분쟁_쌍']['5%']['넘는_쌍']}({_pct(item['분쟁_쌍']['5%']['유사_비율'])}) "
            f"| {item['분쟁_쌍']['1%']['넘는_쌍']}({_pct(item['분쟁_쌍']['1%']['유사_비율'])}) |")
    lines += ["", "```json", json.dumps({"차의_구간": s2["차의_구간(M5·P0 − M2·P0)"],
                                          "고르기": s2["고르기"]}, ensure_ascii=False, indent=1),
              "```", "", "## 3절", "", "```json", json.dumps(s3, ensure_ascii=False, indent=1),
              "```", ""]
    return "\n".join(lines) + "\n"


def command_report(args) -> int:
    paths = _paths(args.archive)
    results = json.loads(paths["results"].read_text(encoding="utf-8"))
    paths["report"].write_text(report_text(results), encoding="utf-8")
    print(paths["report"])
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--archive", type=Path, default=ARCHIVE,
                        help="저장소 밖 폴더(점수 행·판정표·표시·목록)")
    sub = parser.add_subparsers(dest="command", required=True)
    freeze = sub.add_parser("freeze")
    freeze.add_argument("--force", action="store_true")
    sub.add_parser("check0")
    table = sub.add_parser("table")
    table.add_argument("--force", action="store_true")
    summarize = sub.add_parser("summarize")
    summarize.add_argument("--out", type=Path, default=None)
    summarize.add_argument("--bootstrap", type=int, default=BOOTSTRAP)
    sub.add_parser("report")
    args = parser.parse_args(argv)
    return {"freeze": command_freeze, "check0": command_check0, "table": command_table,
            "summarize": command_summarize, "report": command_report}[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
