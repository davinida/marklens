"""응답 시간 전·후(한계 정리 S-1·S-2, 2026-12-01) — 같은 프로세스·같은 조건의 엔진 검색 시간과 응답.

    ml/venv/bin/python ml/scripts/latency_dec_check.py            # 실제 엔진, KIPRIS 0(약 10분)
    ml/venv/bin/python ml/scripts/latency_dec_check.py --limit 20 # 묶음마다 앞 20 만(시험)

전 = 발음 풀 가지치기 끔(phonetic_search.PRUNE False)·유형 OCR 을 풀보다 먼저 기다림
(multi_search.CONCURRENT_OCR False), 후 = 둘 다 켬(서비스 기본). 서버 기동과 같게 적재한다(BLAS
1스레드 — main.py BLAS_THREAD_ENV, 엔진·발음·상품·관념 캐시, OCR 리더 데우기). 질의마다 전·후를
번갈아(순서도 번갈아) 돌리고, 돌리기 전마다 X1 음절 점수 캐시를 비운다(처음 보는 이름). 시간은
engine.multi_search 한 번(top_k 5)의 벽시계 시간, 응답은 meta 의 시간 필드만 빼고 글자까지 견준다.

묶음: 이미지만(지어낸 이름 대조군의 이미지 92), 이름+이미지(대조군 200 — 이름과 그 이미지),
이름만(대조군 200 + 설명적 이름 200). 결과: ~/marklens-archive/measure-dec-20261201/latency_dec.json
"""

from __future__ import annotations

import os

for _name in ("OPENBLAS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_name, "1")  # 서버와 같은 BLAS 설정(numpy 를 부르기 전에)

import argparse  # noqa: E402
import json  # noqa: E402
import statistics  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
from datetime import datetime, timezone  # noqa: E402
from pathlib import Path  # noqa: E402

ML_ROOT = Path(__file__).resolve().parent.parent
PROJECT_ROOT = ML_ROOT.parent
for _root in (ML_ROOT, PROJECT_ROOT):
    if str(_root) not in sys.path:
        sys.path.insert(0, str(_root))

TRIALS = ML_ROOT / "data" / "trials"
ARCHIVE = Path.home() / "marklens-archive" / "measure-dec-20261201"
EXIT_MISMATCH = 3


def load_engine():
    from backend.src.core import engine  # noqa: I001 — torch 를 faiss 보다 먼저(엔진이 정한 순서)
    from backend.src.core import goods, ocr, phonetic_search, semantic_search
    from backend.src.core import multi_search as ms

    engine.load_all()
    phonetic_search.load_all()
    goods.load_all()
    semantic_search.load_all()
    warm = ocr.warm_up()
    if warm is not None:
        warm.result()
    return ms, phonetic_search


def queries(limit: int | None) -> dict[str, list[dict]]:
    from scripts import ocr_speed_check as osc
    from scripts import phonetic_prune_check as ppc

    control = json.loads((TRIALS / "named_search_thresholds_control.json")
                         .read_text(encoding="utf-8"))["대조군"]
    path_of = dict(osc.image_sets()["대조군_이미지"])
    named = [*control["이름"]["기준용"], *control["이름"]["확인용"]]
    sets = {
        "이미지만": [{"image": osc.decode(path_of[key])} for key in
                 [*control["이미지"]["기준용"], *control["이미지"]["확인용"]]],
        "이름+이미지": [{"name": item["이름"],
                     "image": osc.decode(TRIALS / "images" / item["이미지"].split(":")[1]
                                         / f"{item['이미지'].split(':')[2]}.png")}
                    for item in named],
        "이름만": [{"name": name} for name in
                [*ppc.query_sets()["대조군"], *ppc.query_sets()["설명적_이름"]]],
    }
    return {label: items[:limit] if limit else items for label, items in sets.items()}


def strip_time(data: dict) -> dict:
    meta = {key: value for key, value in data["meta"].items()
            if key not in ("elapsed_ms", "timings")}
    return {**data, "meta": meta}


def stats(values: list[float]) -> dict:
    ordered = sorted(values)
    return {"중앙값_ms": round(statistics.median(ordered), 1),
            "p95_ms": round(ordered[int(0.95 * (len(ordered) - 1))], 1),
            "최대_ms": round(ordered[-1], 1)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args(argv)
    ms, ps = load_engine()
    from src.axes import x1_phonetic as x1

    def run(inputs: dict, improved: bool) -> tuple[float, dict]:
        x1._syllable_sim_cached.cache_clear()
        ps.PRUNE = improved
        ms.CONCURRENT_OCR = improved
        started = time.perf_counter()
        data = ms.multi_search(**inputs, top_k=5).to_dict()
        return (time.perf_counter() - started) * 1000, data

    sets = queries(args.limit)
    for inputs in [*sets["이미지만"][:3], *sets["이름만"][:3]]:  # 데우기(첫 요청의 지연 적재)
        run(inputs, True)
        run(inputs, False)
    payload: dict = {"시각": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                     "조건": __doc__.split("\n\n")[1].strip(), "묶음": {}}
    total_diff = 0
    for label, items in sets.items():
        before, after, diff, fallback = [], [], [], [0, 0]
        for index, inputs in enumerate(items):
            order = (False, True) if index % 2 == 0 else (True, False)
            results = {}
            for improved in order:
                elapsed, data = run(inputs, improved)
                (after if improved else before).append(elapsed)
                results[improved] = data
                if data["overall"]["query_type"]["source"] == "fallback" and "image" in inputs:
                    fallback[int(improved)] += 1
            if strip_time(results[False]) != strip_time(results[True]):
                diff.append(inputs.get("name") or f"이미지 {index}")
        payload["묶음"][label] = {"질의": len(items), "전": stats(before), "후": stats(after),
                                "응답_다름": len(diff), "다른_질의": diff[:10],
                                "OCR_fallback(전·후)": fallback}
        total_diff += len(diff)
        print(label, payload["묶음"][label], flush=True)
    ps.PRUNE = True
    ms.CONCURRENT_OCR = True
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    (ARCHIVE / "latency_dec.json").write_text(json.dumps(payload, ensure_ascii=False, indent=1)
                                              + "\n", encoding="utf-8")
    return 0 if total_diff == 0 else EXIT_MISMATCH


if __name__ == "__main__":
    raise SystemExit(main())
