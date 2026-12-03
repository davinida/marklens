"""유명 예외 낱말(식별력 판정의 유명 브랜드 예외) — 유명 상표 등록부의 표기로 만든다(v1.4.9).

    build    shared/distinctiveness/famous_tokens.json 을 다시 쓴다
    check    다시 만든 것 = 파일인가(다르면 종료 1 — 등록부·식별력 자료·변환표가 바뀌면 다시 build)
    report   요약 — 브랜드별 낱말 수, 넣지 않은 표기와 까닭, 접미어 분리로 판정에서 나뉘는 표기

규칙(식별력 설계 §10):
  1. 출처는 유명 상표 등록부(shared/famous_registry.json — 읽기만)의 표기 전부(국문·영문·약칭)다.
     옛 목록(shared/famous_brands.txt 의 [식별력 토큰]·X1 브랜드표 —
     distinctiveness.famous_tokens)은 쓰지 않는다(되돌리기 MARKLENS_FAMOUS_TOKENS=legacy 로만 남김).
  2. 표기를 엔진이 낱말을 다듬는 방식(pair_axes.clean_name → x1_phonetic.normalize_name)으로 다듬어
     띄어쓰기 없고 낱말 하나가 되면 그 낱말을 그대로 넣는다(붙여 쓴 표기).
  3. 띄어 쓴 표기와, 기호·문자 종류 경계에서 여러 낱말로 다듬어지는 표기(GS25 → gs·25, 7-ELEVEN →
     7·eleven)는 엔진이 판정하는 낱말(상품 접미어 분리 뒤)마다 그 브랜드 자기 업종(등록부의 식별력
     맥락 Brand.goods_codes — 브랜드 표장의 유사군, 없으면 업종 세트)에서 유명 예외를 뺀 식별력
     판정을 하고 식별력이 있는 낱말(점수 ≥ θ)만 넣는다. 그런 낱말이 하나도 없는 표기는 넣지 않고
     적는다.
  4. 브랜드마다 2절 규칙(유명 낱말과 설명하는 낱말이 겹칠 때)의 업종 겹침에 쓰는 업종을 함께 둔다 —
     유명 상표 확인이 설명적 사용 예외를 가를 때 쓰는 것과 같은 값: 이름 일치용 업종
     (Brand.name_goods_sets — 업종 세트 + "관련 없음"이 아닌 표장 하나하나의 유사군)·핵심 류·업종
     세트의 류, 겹침 하한 = 확정 파일(shared/famous_check_confirmed.json)의 결합_하한 — 서비스의
     유명 상표 확인(src.famous_runtime)이 쓰는 값. 판정 업종의 류는 적재 때 변환표·업종 세트로
     정한다(distinctiveness.query_classes — 서비스의 classes_from_codes 와 같은 식).

KIPRIS 호출 0. 같은 입력이면 같은 파일이 나온다(시험 ml/tests/test_famous_tokens.py).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ML_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = ML_ROOT.parent
for _root in (ML_ROOT, REPO_ROOT):
    if str(_root) not in sys.path:
        sys.path.insert(0, str(_root))

from src import famous_check as fc  # noqa: E402
from src import famous_runtime as fr  # noqa: E402
from src.axes import distinctiveness as dx  # noqa: E402
from src.axes.pair_axes import clean_name  # noqa: E402
from src.axes.x1_phonetic import normalize_name  # noqa: E402

OUT = dx.DEFAULT_FAMOUS_TOKENS_PATH
VERSION = dx.FAMOUS_TOKENS_VERSION
REASON_WHOLE = "붙여 쓴 표기 그대로"
REASON_WORD = "여러 낱말 표기의 낱말 — 자기 업종에서 식별력 있음"
# 판정 결과가 이 자료에 기대므로 함께 적는다(check 가 다시 만들어 견준다)
INPUTS = {
    "등록부": fc.DEFAULT_REGISTRY_PATH,
    "확정_파일": fr.CONFIRMED_PATH,
    "식별력_통계": dx.DEFAULT_STATS_PATH,
    "3호_목록": dx.DEFAULT_DIR / "descriptive_terms.json",
    "사람_검토_제외": dx.DEFAULT_DIR / "weak_token_overrides.json",
    "변환표": REPO_ROOT / "shared" / "goods_map" / "goods_map.json.gz",
}


def _sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def engine_words(text: str, dist: dx.Distinctiveness, *, split: bool) -> list[str]:
    """엔진이 이름을 다듬은 낱말 — split 이면 상품 접미어 분리 뒤(엔진의 judge_name 과 같음)."""
    cleaned = clean_name(text)
    return list(normalize_name(dist.split_goods_suffix(cleaned) if split else cleaned))


def notation_entries(text: str, brand: fc.Brand, dist: dx.Distinctiveness) -> dict:
    """표기 하나 → {"넣은": [(낱말, 까닭, 판정)], "판정": [...], "나뉨": 접미어 분리 뒤 낱말}."""
    raw = engine_words(text, dist, split=False)
    split = engine_words(text, dist, split=True)
    if " " not in text.strip() and len(raw) == 1:
        out = {"넣은": [(raw[0], REASON_WHOLE, None)], "판정": []}
        if split != raw:
            out["나뉨"] = split  # 엔진의 판정(접미어 분리 뒤)에서는 이 낱말로 맞지 않는다
        return out
    judged = []
    kept = []
    for word in split:
        judgement = dist.judge(word, brand.goods_codes or None, famous_exception=False)
        judged.append({"낱말": word, "점수": judgement.score, "사유": list(judgement.reasons)})
        if judgement.score >= dist.theta and word not in {item[0] for item in kept}:
            kept.append((word, REASON_WORD, judgement))
    return {"넣은": kept, "판정": judged}


def build_payload(registry: fc.Registry | None = None, dist: dx.Distinctiveness | None = None,
                  goods_floor: float | None = None) -> dict:
    registry = registry or fc.load_registry()
    dist = dist or dx.load_distinctiveness(with_goods=True, famous_tokens="legacy")
    if goods_floor is None:  # 서비스의 유명 상표 확인과 같은 출처(확정 파일의 결합 하한)
        goods_floor = fr.load_confirmed(fr.CONFIRMED_PATH)[0]["규칙"]["결합_하한"]
    floor = float(goods_floor)
    tokens: dict[str, list[dict]] = {}
    brands: dict[str, dict] = {}
    skipped: list[dict] = []
    split_whole: list[dict] = []
    for brand in registry.brands:
        brands[brand.name] = {
            "업종_세트": brand.preset,
            "이름_일치_업종": sorted({tuple(sorted(codes)) for codes in brand.name_goods_sets}),
            "핵심_류": sorted(brand.core_classes),
            "업종_세트_류": sorted(brand.preset_classes),
            "식별력_맥락": brand.goods_source,
        }
        for notation in brand.notations:
            entry = notation_entries(notation.text, brand, dist)
            if not entry["넣은"]:
                skipped.append({"브랜드": brand.name, "표기": notation.text,
                                "까닭": "낱말이 모두 자기 업종에서 식별력 없음",
                                "판정": entry["판정"]})
                continue
            if "나뉨" in entry:
                split_whole.append({"브랜드": brand.name, "표기": notation.text,
                                    "넣은_낱말": entry["넣은"][0][0],
                                    "판정에서_낱말": entry["나뉨"]})
            for word, reason, judgement in entry["넣은"]:
                item = {"브랜드": brand.name, "표기": notation.text, "까닭": reason}
                if judgement is not None:
                    item["자기_업종_판정"] = {"점수": judgement.score,
                                         "사유": list(judgement.reasons)}
                rows = tokens.setdefault(word, [])
                if all((row["브랜드"], row["표기"]) != (item["브랜드"], item["표기"])
                       for row in rows):
                    rows.append(item)
    for rows in tokens.values():
        rows.sort(key=lambda row: (row["브랜드"], row["표기"]))
    per_brand: dict[str, int] = {name: 0 for name in brands}
    for rows in tokens.values():
        for name in sorted({row["브랜드"] for row in rows}):
            per_brand[name] += 1
    return {
        "version": VERSION,
        "purpose": ("식별력 판정의 유명 브랜드 예외 낱말 — 유명 상표 등록부의 표기에서 만든 것"
                    "(ml/scripts/famous_tokens_build.py, 식별력 설계 §10). 낱말마다 브랜드·원래 "
                    "표기·넣은 까닭, 브랜드마다 2절 규칙(유명 낱말이 판정 업종에서 보통명칭·기술적 "
                    "표장이고 브랜드 업종과 겹치지 않으면 유명 예외를 쓰지 않음)의 업종."),
        "source": {name: {"path": Path(path).relative_to(REPO_ROOT).as_posix(),
                          "sha256": _sha(path)}
                   for name, path in INPUTS.items()},
        "goods_floor": floor,
        "rule": {"유명_예외를_쓰지_않는_사유": list(dx.FAMOUS_DESCRIPTIVE_REASONS),
                 "업종_겹침": "유명 상표 확인의 설명적 사용 예외와 같은 기준 — 35류뿐인 유사군을 "
                           "양쪽에서 빼고(둘 다 35류뿐이면 그대로) "
                           "이름 일치용 업종과의 유사군 겹침 ≥ "
                           "goods_floor, 또는 판정 업종의 류(35류 뺌)와 핵심 류가 겹침",
                 "판정_업종의_류": ("서비스의 유명 상표 확인과 같이 — 유사군 코드 집합이 업종 "
                              "세트의 코드와 같으면 그 세트의 지정상품 류, 아니면 코드마다 대표 "
                              "류(변환표에서 그 코드가 붙은 상품이 가장 많은 류)의 합집합")},
        "counts": {"낱말": len(tokens), "브랜드": len(brands),
                   "표기": sum(len(brand.notations) for brand in registry.brands),
                   "넣지_않은_표기": len(skipped), "브랜드별_낱말": per_brand},
        "tokens": dict(sorted(tokens.items())),
        "brands": dict(sorted(brands.items())),
        "skipped": skipped,
        "split_in_engine": split_whole,
    }


def payload_text(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=1, sort_keys=False) + "\n"


def report(payload: dict) -> str:
    counts = payload["counts"]
    lines = [f"유명 예외 낱말 {counts['낱말']}개 · 브랜드 {counts['브랜드']} · "
             f"표기 {counts['표기']} · 넣지 않은 표기 {counts['넣지_않은_표기']}"]
    for name, count in payload["counts"]["브랜드별_낱말"].items():
        words = sorted(word for word, rows in payload["tokens"].items()
                       if any(row["브랜드"] == name for row in rows))
        lines.append(f"  {name}: {count} — {', '.join(words)}")
    lines.append("넣지 않은 표기:")
    for item in payload["skipped"]:
        why = "; ".join(f"{j['낱말']} {j['점수']} {'·'.join(j['사유'])}" for j in item["판정"])
        lines.append(f"  {item['브랜드']} · {item['표기']} — {why}")
    lines.append("엔진의 상품 접미어 분리로 판정에서 나뉘는 붙여 쓴 표기:")
    for item in payload["split_in_engine"]:
        lines.append(f"  {item['브랜드']} · {item['표기']} → {' '.join(item['판정에서_낱말'])}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    # 표준 출력의 인코딩(Windows 파이프면 cp949)에 없는 글자(—)가 있어도 죽지 않게
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("command", choices=("build", "check", "report"))
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)
    payload = build_payload()
    text = payload_text(payload)
    if args.command == "build":
        args.out.write_text(text, encoding="utf-8")
        print(report(payload))
        print(f"→ {args.out}")
        return 0
    if args.command == "check":
        same = args.out.exists() and args.out.read_text(encoding="utf-8") == text
        print("같음" if same else "다름 — build 로 다시 만든다")
        return 0 if same else 1
    print(report(payload))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
