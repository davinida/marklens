"""엔진 규칙 v1.4.13 후보 다섯의 목표 사례(통합 모델 설계 §7-23) — 보고용 조회. KIPRIS 0.

    ml/venv/bin/python ml/scripts/rules_v1413_check.py --label <이름> [--out <폴더>]

켤 항목은 앞에 MARKLENS_RULES_ITEMS(측정 전용 — ml/src/rules.py)로. 고치기 전 기준은 그 커밋
사본에 이 파일을 복사해 그 트리에서 돌린다(이 파일은 지금 트리의 모듈만 부른다).

  M-3  붙여 쓴 회사 형태 — 이름의 낱말·뺀 낱말과, 회사 형태를 뗀 이름과의 후보·등급
  M-5② 옷가게 세트의 커피, 편의점·마트 세트(S2090 만)의 판정 — 업종 세트의 실제 유사군으로
  M-11 Ember Coffee ↔ PAIK'S COFFEE 관념 값 · 3차 기준용 번역어·동의어 84쌍의 관념 단독 규칙
       (서비스 함수 — compute_pair_axes, 업종 없음, 원래 상표 가운데 하나라도) · 묶음 파일은
       x3_labse_check capture 의 <label>_bundles.json
  F-9  les 와 업종이 없어 3호에 넣지 않은 낱말 열
  F-10 텍사스 BBQ + 식당(한식)·BBQ 치킨 + 치킨 — 등급·배너·bbq 판정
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

ARCHIVE = Path.home() / "marklens-archive" / "rules-v1413-20261202"
COMPANY_NAMES = (("마크렌즈주식회사", "마크렌즈"), ("주식회사마크렌즈", "마크렌즈"),
                 ("블루협동조합", "블루"), ("(주)블루커피", "블루커피"), ("㈜블루", "블루"),
                 ("블루커피(주)", "블루커피"), ("스타벅스커피주식회사", "스타벅스커피"))
RETAIL_WORDS = ("커피", "coffee", "마카롱", "만두", "안경", "침대", "빵", "치즈")
F9_WORDS = ("les", "기아", "kia", "삼성", "samsung", "hermes", "nike", "mcdonald", "vuitton",
            "zara", "toyota")
F9_PRESETS = ("bakery", "cafe", "clothing", "convenience", None)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def judged(distinct, name: str, goods) -> dict:
    return {"분리": distinct.split_goods_suffix(name),
            "낱말": [[j.token, round(j.score, 4), list(j.reasons)]
                   for j in distinct.judge_name(name, goods)]}


def search_row(ms, **inputs) -> dict:
    data = ms.multi_search(**inputs, top_k=5).to_dict()
    words = data.get("name_words") or {}
    famous = data.get("famous") or {}
    return {"등급": data["overall"]["grade"],
            "앞_5": [(c["id"], c["title"], c["risk"]["grade"]) for c in data["candidates"]],
            "낱말": [(w["word"], w["distinctive"], w.get("reason")) for w in
                   words.get("words", [])],
            "뺀_낱말": [(w["word"], w["kind"]) for w in words.get("dropped", [])],
            "배너": [(m.get("brand"), m.get("level"), m.get("notation"))
                   for m in famous.get("matches", [])]}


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
    from src.axes import goods_map as gm
    from src.axes.pair_axes import compute_pair_axes

    distinct = ms.state.distinct
    presets = gm.load_business_presets(gm.load_goods_map())

    def codes(preset: str | None):
        if preset is None:
            return None
        return sorted({c for good in presets.get(preset).goods for c in good.similarity_codes})

    model = ms.state.model
    tau = (model.get("standalone_thresholds") or {}).get("x3_d")
    out: dict = {"시각": _now(), "라벨": args.label, "모델": model.get("version"),
                 "규칙_항목": sorted(rules.active_items()), "단독_기준_x3": tau}
    # M-3
    out["M-3"] = {name: {"질의": search_row(ms, name=name), "판정": judged(distinct, name, None),
                         "뗀_이름": search_row(ms, name=plain)}
                  for name, plain in COMPANY_NAMES}
    # M-5②
    m5: dict = {}
    for preset in ("clothing", "convenience", "cafe", "bakery"):
        goods = codes(preset)
        m5[preset] = {"유사군": goods, "낱말": {w: [round(distinct.judge(w, goods).score, 4),
                                                list(distinct.judge(w, goods).reasons)]
                                             for w in RETAIL_WORDS}}
    m5["의류 + 커피(검색)"] = search_row(ms, name="블루 커피", goods_codes=codes("clothing"))
    out["M-5②"] = m5
    # M-11
    scorer = getattr(config, "X3_SCORER", "minilm")
    axes = compute_pair_axes("Ember Coffee", "PAIK'S COFFEE", model=distinct, x3_scorer=scorer)
    m11: dict = {"Ember Coffee ↔ PAIK'S COFFEE": {"x3": axes.x3, "단독_규칙": bool(
        axes.x3 is not None and tau is not None and axes.x3 >= tau)}}
    bundles_path = Path(args.out) / f"{args.label}_bundles.json"
    if bundles_path.exists():
        bundles = json.loads(bundles_path.read_text(encoding="utf-8"))
        found, rows = 0, []
        for item in bundles["found"]:
            values = []
            for appno in item["원래_ids"]:
                record = ms.state.by_appno.get(appno)
                if record is None or not record.title:
                    continue
                values.append((record.title, compute_pair_axes(
                    item["질의"], record.title, model=distinct, x3_scorer=scorer).x3))
            best = max((v for _, v in values if v is not None), default=None)
            hit = bool(best is not None and tau is not None and best >= tau)
            found += hit
            rows.append([item["질의"], [t for t, _ in values], best, hit])
        m11["번역어·동의어(서비스 함수, 업종 없음)"] = [found, len(rows)]
        m11["번역어·동의어_쌍"] = rows
    else:
        m11["번역어·동의어(서비스 함수, 업종 없음)"] = "묶음 파일 없음 — capture 를 먼저"
    out["M-11"] = m11
    # F-9
    out["F-9"] = {word: {str(preset): [round(distinct.judge(word, codes(preset)).score, 4),
                                       list(distinct.judge(word, codes(preset)).reasons)]
                         for preset in F9_PRESETS} for word in F9_WORDS}
    out["F-9"]["tous les jours + 빵집(검색)"] = search_row(ms, name="tous les jours",
                                                       goods_codes=codes("bakery"))
    out["F-9"]["레 블루 les + 빵집(판정)"] = judged(distinct, "les blue", codes("bakery"))
    # F-10
    korean, chicken = codes("korean_restaurant"), codes("chicken")
    out["F-10"] = {"텍사스 BBQ + 식당(한식)": search_row(ms, name="텍사스 BBQ", goods_codes=korean),
                   "텍사스 BBQ + 식당(한식) 판정": judged(distinct, "텍사스 BBQ", korean),
                   "BBQ 치킨 + 치킨": search_row(ms, name="BBQ 치킨", goods_codes=chicken),
                   "BBQ 치킨 + 치킨 판정": judged(distinct, "BBQ 치킨", chicken),
                   "현대 반점 + 식당(한식)": search_row(ms, name="현대 반점", goods_codes=korean)}
    path = Path(args.out) / f"probe_{args.label}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"→ {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
