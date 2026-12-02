"""엔진 규칙 v1.4.14 후보의 목표 사례(통합 모델 설계 §7-24) — 보고용 조회. KIPRIS 0.

    ml/venv/bin/python ml/scripts/rules_v1414_check.py --label <이름> [--out <폴더>]

켤 항목은 앞에 MARKLENS_RULES_ITEMS(측정 전용 — ml/src/rules.py)로. 고치기 전 기준은 그 커밋
사본에 이 파일을 복사해 그 트리에서 돌린다(이 파일은 지금 트리의 모듈만 부른다 — 새 함수가 없으면
건너뛴다).

  M-19 ①  "STARBUCKS" 와 키릴 닮은 글자를 섞은 둘 — 전체 등급 + 상위 5개 출원번호(이름만)
  M-19 ②  "블루커피" 와 "블 루 커 피" — 같은 기준
  M-21    X1 단독 값(지금 켜진 X1 변형으로)과 서비스 쌍 값(compute_pair_axes, 업종 없음) —
          더스타벅스카페 / 스타벅스 · 스타 / 스타벅스 · 바른치과 / BARUN DENTAL ·
          부산에어 / 에어부산
  M-3     "스타벅스커피주식회사" 와 "스타벅스커피"(이름만) — 등급·상위 5·유명 상표 배너
결과: <out>/probe_<label>.json
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ML_ROOT = Path(__file__).resolve().parent.parent
PROJECT_ROOT = ML_ROOT.parent
for _root in (ML_ROOT, PROJECT_ROOT):
    if str(_root) not in sys.path:
        sys.path.insert(0, str(_root))

ARCHIVE = Path.home() / "marklens-archive" / "rules-v1414-20261202"
SAME_NAMES = {
    "M-19 ① 닮은 글자": ["STARBUCKS", "ST" + chr(0x0410) + "RBUCKS",
                       "S" + chr(0x0422) + chr(0x0410) + "RBU" + chr(0x0421) + "KS"],
    "M-19 ② 음절마다 띄움": ["블루커피", "블 루 커 피"],
    "M-3 붙여 쓴 회사 형태": ["스타벅스커피", "스타벅스커피주식회사"],
}
X1_PAIRS = (("더스타벅스카페", "스타벅스"), ("스타", "스타벅스"), ("바른치과", "BARUN DENTAL"),
            ("부산에어", "에어부산"))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def search_row(ms, **inputs) -> dict:
    data = ms.multi_search(**inputs, top_k=5).to_dict()
    famous = data.get("famous") or {}
    return {"등급": data["overall"]["grade"],
            "상위_5": [c["id"] for c in data["candidates"]],
            "앞_5": [(c["id"], c["title"], c["risk"]["grade"]) for c in data["candidates"]],
            "배너": [(m.get("brand"), m.get("level"), m.get("notation"))
                   for m in famous.get("matches", [])],
            "유명_바닥": data["overall"].get("famous_floor")}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--label", required=True)
    parser.add_argument("--out", default=str(ARCHIVE))
    args = parser.parse_args(argv)
    from scripts import x3_labse_check as xl

    context = xl.load_context()
    ms = context["ms"]
    from backend.src.core import config  # noqa: I001 — 엔진을 적재한 뒤
    from src import rules
    from src.axes import pair_axes as pa
    from src.axes.x1_phonetic import phonetic_similarity

    distinct = ms.state.distinct
    variants = pa.x1_variants() if hasattr(pa, "x1_variants") else frozenset()
    out: dict = {"시각": _now(), "라벨": args.label, "모델": ms.state.model.get("version"),
                 "규칙_항목": sorted(rules.active_items()), "X1_변형": sorted(variants)}
    for title, names in SAME_NAMES.items():
        rows = {name: search_row(ms, name=name) for name in names}
        first = rows[names[0]]
        out[title] = {"행": rows, "같은_판정": {
            name: (row["등급"], row["상위_5"]) == (first["등급"], first["상위_5"])
            for name, row in rows.items()}}
    scorer = getattr(config, "X3_SCORER", "minilm")
    x1: dict = {}
    for a, b in X1_PAIRS:
        axes = pa.compute_pair_axes(a, b, model=distinct, x3_scorer=scorer)
        alone = (phonetic_similarity(a, b, variants=variants) if variants
                 else phonetic_similarity(a, b))
        x1[f"{a} ↔ {b}"] = {"X1_단독": round(alone, 4), "서비스_쌍": axes.x1,
                            "분리": [axes.name_a, axes.name_b], "약한_낱말": sorted(axes.generic)}
    out["M-21"] = x1
    path = Path(args.out) / f"probe_{args.label}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"→ {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
