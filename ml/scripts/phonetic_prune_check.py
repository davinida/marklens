"""발음 풀 가지치기(한계 정리 S-2) — 결과가 같은지와 시간. KIPRIS 0, 엔진·모델 없이(X1 만).

    ml/venv/bin/python ml/scripts/phonetic_prune_check.py check  # 끔·켬의 상위 20·점수
    ml/venv/bin/python ml/scripts/phonetic_prune_check.py time   # 끔·켬 번갈아(처음 보는 이름)

질의 묶음: 지어낸 이름 대조군 200(named_search_thresholds_control.json 기준용 100 + 확인용 100),
설명적 이름 200(name_words_check_queries.json), 정답 데이터의 질의 이름 전부(labels.csv
상표A_명칭, 1·2·3차). 견주는 것: 엔진의 발음 풀과 같은 호출(search(이름, 20, 0.0))과 발음 검색
엔드포인트의 기본값(search(이름, 5, 0.5))에서 query_candidates·matches(출원번호·점수·순위)가 모두
같은가. 시간은 질의마다 X1 의 음절 점수 캐시(_syllable_sim_cached)를 비우고(처음 보는 이름)
search 의 elapsed_ms 를 끔·켬 번갈아 잰다.
결과: ~/marklens-archive/measure-dec-20261201/phonetic_prune_{check,time}.json
"""

from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path

ML_ROOT = Path(__file__).resolve().parent.parent
PROJECT_ROOT = ML_ROOT.parent
for _root in (ML_ROOT, PROJECT_ROOT):
    if str(_root) not in sys.path:
        sys.path.insert(0, str(_root))

TRIALS = ML_ROOT / "data" / "trials"
METADATA = ML_ROOT / "data" / "kipris_metadata.json"
ARCHIVE = Path.home() / "marklens-archive" / "measure-dec-20261201"
EXIT_MISMATCH = 3


def query_sets() -> dict[str, list[str]]:
    control = json.loads((TRIALS / "named_search_thresholds_control.json")
                         .read_text(encoding="utf-8"))["대조군"]["이름"]
    descriptive = json.loads((TRIALS / "name_words_check_queries.json").read_text(encoding="utf-8"))
    with open(TRIALS / "labels.csv", encoding="utf-8", newline="") as handle:
        labels = list(csv.DictReader(handle))
    return {
        "대조군": list(dict.fromkeys(row["이름"]
                                  for row in [*control["기준용"], *control["확인용"]])),
        "설명적_이름": list(dict.fromkeys(row["name"] for row in descriptive
                                       if row["질의"].startswith("설명적 이름"))),
        "심결_질의_이름": list(dict.fromkeys(row["상표A_명칭"].strip() for row in labels
                                        if row["상표A_명칭"].strip())),
    }


def load_state():
    """엔진 없이 발음 캐시를 메타데이터에서 만든다(load_all 과 같은 항목·같은 색인)."""
    from backend.src.core import engine
    from backend.src.core import phonetic_search as ps

    records = json.loads(METADATA.read_text(encoding="utf-8"))["trademarks"]
    entries, excluded = ps.build_entries(records)
    ps.state.entries = entries
    ps.state.excluded_no_pronunciation = excluded
    ps.state.bounds = ps._BoundIndex(entries)
    ps.state.load_token = engine.state.load_token
    ps.state.ready = True
    return ps


def snapshot(result) -> dict:
    return {"후보": list(result.query_candidates),
            "matches": [(m.rank, m.entry.application_number, m.similarity) for m in result.matches]}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _write(name: str, payload: dict) -> None:
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    (ARCHIVE / name).write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n",
                                encoding="utf-8")


def command_check(args) -> int:
    ps = load_state()
    payload: dict = {"시각": _now(), "레코드": len(ps.state.entries), "묶음": {}}
    total_diff = 0
    for label, names in query_sets().items():
        diff = []
        for top_k, floor in ((20, 0.0), (5, 0.5)):
            for name in names:
                ps.PRUNE = False
                full = snapshot(ps.search(name, top_k, floor))
                ps.PRUNE = True
                pruned = snapshot(ps.search(name, top_k, floor))
                if full != pruned:
                    diff.append({"이름": name, "top_k": top_k, "전": full, "후": pruned})
        payload["묶음"][label] = {"질의": len(names), "다름": len(diff), "다른_예": diff[:5]}
        total_diff += len(diff)
        print(label, len(names), "다름", len(diff), flush=True)
    payload["모두_같음"] = total_diff == 0
    _write("phonetic_prune_check.json", payload)
    return 0 if total_diff == 0 else EXIT_MISMATCH


def command_time(args) -> int:
    from src.axes import x1_phonetic as x1

    ps = load_state()
    ps.search("데우기", 20, 0.0)  # DB 쪽 후보·치환 비용 캐시를 데운다(서버는 기동 때 데움)

    def run(name: str, prune: bool) -> float:
        x1._syllable_sim_cached.cache_clear()  # 처음 보는 이름 — 질의 쪽 짝 점수는 캐시에 없다
        ps.PRUNE = prune
        return ps.search(name, 20, 0.0).elapsed_ms

    def stats(values: list[float]) -> dict:
        ordered = sorted(values)
        return {"중앙값_ms": round(statistics.median(ordered), 1),
                "p95_ms": round(ordered[int(0.95 * (len(ordered) - 1))], 1),
                "최대_ms": round(ordered[-1], 1)}

    payload: dict = {"시각": _now(), "조건": "같은 프로세스, 질의마다 끔·켬 번갈아(순서도 번갈아), "
                     "X1 _syllable_sim_cached 비움", "묶음": {}}
    for label, names in query_sets().items():
        before, after = [], []
        for index, name in enumerate(names):
            order = (False, True) if index % 2 == 0 else (True, False)
            for prune in order:
                (after if prune else before).append(run(name, prune))
        payload["묶음"][label] = {"질의": len(names), "전(가지치기 없음)": stats(before),
                                "후(가지치기)": stats(after)}
        print(label, payload["묶음"][label], flush=True)
    ps.PRUNE = True
    _write("phonetic_prune_time.json", payload)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check")
    sub.add_parser("time")
    args = parser.parse_args(argv)
    return {"check": command_check, "time": command_time}[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
