"""유명 예외 낱말 v1.4.9(식별력 설계 §10) 확인 — 기준 저장·회귀·보고.

    capture   x3_labse_check.py capture 와 같은 것을 저장하면서, 그 프로세스에서 겹침 규칙이 실제로
              걸린 (낱말, 판정 업종)을 함께 적는다 → <out>/<label>_rule_hits.json
    features  두 학습 특징 폴더(pairs_features.csv·pairs_features_easy.csv)를 견준다 — 바뀐 행 수와
              특징별 바뀐 칸·값의 차
    notices   두 name_words_check dump 의 설명적 이름 안내 종류를 견준다(설명적 표본·대조군)
    famous-rows  유명 상표 확인의 판정 목록 — 확정 때 쓴 확인 묶음(기준용·확인용 표본 전부)을
              확정 조건 W2 로, --root 트리의 코드로(고치기 전 커밋 사본에도 돌리려고 새 프로세스)
    famous    두 유명 상표 확인 판정 목록(famous-rows)을 견준다(다르면 종료 3)
    tokens    옛 목록 대 새 목록 — 새로 든 낱말·빠진 낱말
    expect    4절 (다)의 기대 다섯을 지금 설정의 식별력 판정·엔진으로

KIPRIS 호출 0. 결과는 저장소 밖 폴더(--out, 기본 ~/marklens-archive/famous-tokens-20261129/)와
ml/data/trials/ 에만 둔다.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ML_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = ML_ROOT.parent
for _root in (ML_ROOT, REPO_ROOT):
    if str(_root) not in sys.path:
        sys.path.insert(0, str(_root))

ARCHIVE = Path.home() / "marklens-archive" / "famous-tokens-20261129"
TRIALS = ML_ROOT / "data" / "trials"
FEATURE_FILES = ("pairs_features.csv", "pairs_features_easy.csv")
# 행을 맞추는 열쇠 — 분쟁 쌍은 쌍키, 쉬운 음성은 심판번호(cross:…·db:…)
ROW_KEYS = {"pairs_features.csv": "쌍키", "pairs_features_easy.csv": "심판번호"}
NUMERIC = ("x1", "x2_text", "x3", "x3_raw", "x1_d", "x2_text_d", "x3_d", "x2_text_v2",
           "x2_text_d_v2", "x4", "x2_whole", "x2_fig")
EXIT_STOP = 3


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _write(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


# ---- capture -------------------------------------------------------------------------------------

def install_rule_recorder() -> list[tuple[str, tuple[str, ...]]]:
    """Distinctiveness._famous_withheld 가 True 를 낼 때마다 (낱말, 판정 업종)을 적는다 — 판정은
    (낱말, 업종)마다 캐시되므로 한 프로세스에서 한 번씩만 적힌다."""
    from src.axes import distinctiveness as dx

    hits: list[tuple[str, tuple[str, ...]]] = []
    original = dx.Distinctiveness._famous_withheld

    def recorded(self, token, goods):
        result = original(self, token, goods)
        if result:
            hits.append((token, tuple(sorted(goods))))
        return result

    dx.Distinctiveness._famous_withheld = recorded
    return hits


def command_capture(args) -> int:
    from scripts import x3_labse_check as labse

    hits = install_rule_recorder()
    code = labse.command_capture(args)
    from src.axes import distinctiveness as dx

    distinct = dx.load_distinctiveness(with_goods=True)
    rows = []
    for token, goods in sorted(set(hits)):
        industries = (distinct.famous_industries or {}).get(token, ())
        rows.append({"낱말": token, "판정_업종": list(goods),
                     "브랜드": [industry.brand for industry in industries],
                     "평소_판정": list(distinct.judge(token, goods,
                                                   famous_exception=False).reasons)})
    _write(Path(args.out) / f"{args.label}_rule_hits.json",
           {"시각": _now(), "라벨": args.label, "걸린_쌍": len(rows),
            "낱말별": _count_by_token(rows), "행": rows})
    print(f"겹침 규칙이 걸린 (낱말, 업종) {len(rows)}")
    return code


def _count_by_token(rows: list[dict]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        counts[row["낱말"]] = counts.get(row["낱말"], 0) + 1
    return dict(sorted(counts.items(), key=lambda item: (-item[1], item[0])))


# ---- features ------------------------------------------------------------------------------------

def _read(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def feature_diff(before_dir: Path, after_dir: Path) -> dict:
    """학습 특징 두 벌 — 파일마다 바뀐 행 수, 열마다 바뀐 칸 수와 숫자 열의 차(평균·최대)."""
    out: dict = {}
    for name in FEATURE_FILES:
        before, after = _read(before_dir / name), _read(after_dir / name)
        key = ROW_KEYS[name]
        same_rows = [row[key] for row in before] == [row[key] for row in after]
        assert same_rows, f"{name} 행 순서가 다름"
        columns = [column for column in before[0] if column in after[0]]
        changed_rows = 0
        per_column: dict[str, dict] = {}
        examples = []
        for old, new in zip(before, after):
            diffs = [column for column in columns if old[column] != new[column]]
            if not diffs:
                continue
            changed_rows += 1
            if len(examples) < 25:
                examples.append({"열쇠": old[key], "이름A": old.get("이름A"),
                                 "이름B": old.get("이름B"),
                                 "바뀐_열": {c: [old[c], new[c]] for c in diffs}})
            for column in diffs:
                item = per_column.setdefault(column, {"칸": 0, "차": []})
                item["칸"] += 1
                if column in NUMERIC and old[column] and new[column]:
                    item["차"].append(float(new[column]) - float(old[column]))
        summary = {}
        for column, item in sorted(per_column.items(), key=lambda kv: -kv[1]["칸"]):
            deltas = item["차"]
            summary[column] = {"바뀐_칸": item["칸"]} | ({
                "평균_차": round(sum(deltas) / len(deltas), 4),
                "올라감": sum(1 for d in deltas if d > 0),
                "내려감": sum(1 for d in deltas if d < 0),
                "최대_절대_차": round(max(abs(d) for d in deltas), 4)} if deltas else {})
        out[name] = {"행": len(before), "바뀐_행": changed_rows, "열별": summary, "예": examples}
    return out


def command_features(args) -> int:
    payload = {"시각": _now(), "전": str(args.before), "후": str(args.after),
               **feature_diff(Path(args.before), Path(args.after))}
    _write(Path(args.out) / "features_diff.json", payload)
    for name in FEATURE_FILES:
        part = payload[name]
        print(name, "행", part["행"], "바뀐 행", part["바뀐_행"],
              {column: item["바뀐_칸"] for column, item in part["열별"].items()})
    return 0


# ---- notices -------------------------------------------------------------------------------------

def _dump_rows(path: Path) -> dict[str, dict]:
    """name_words_check dump → {질의: 응답}."""
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        return json.load(handle)["응답"]


def notice_diff(before_path: Path, after_path: Path) -> dict:
    """두 dump 의 설명적 이름 안내 종류(name_words_check.notice_kind) — 묶음별 분포와 바뀐 이름."""
    from scripts import name_words_check as nwc

    before, after = _dump_rows(before_path), _dump_rows(after_path)
    assert list(before) == list(after), "두 dump 의 질의가 다름"
    out: dict = {"질의": len(before), "묶음": {}}
    for query, old in before.items():
        group = query.split(" | ")[0]
        kind_old, kind_new = nwc.notice_kind(old), nwc.notice_kind(after[query])
        part = out["묶음"].setdefault(group, {"질의": 0, "전": {}, "후": {}, "바뀐_이름": []})
        part["질의"] += 1
        part["전"][kind_old] = part["전"].get(kind_old, 0) + 1
        part["후"][kind_new] = part["후"].get(kind_new, 0) + 1
        if kind_old != kind_new:
            part["바뀐_이름"].append([query, kind_old, kind_new])
    for part in out["묶음"].values():
        part["바뀐_수"] = len(part["바뀐_이름"])
    return out


def command_notices(args) -> int:
    payload = {"시각": _now(), **notice_diff(Path(args.before), Path(args.after))}
    _write(Path(args.out) / "notices_diff.json", payload)
    for group, part in payload["묶음"].items():
        print(group, part["질의"], "바뀐", part["바뀐_수"], part["전"], "→", part["후"])
    return 0


# ---- famous --------------------------------------------------------------------------------------

# ---- famous-rows ---------------------------------------------------------------------------------

# --root 트리의 모듈로 돌려야 하므로(고치기 전 커밋 사본) 새 프로세스에서 실행하는 코드
FAMOUS_ROWS_CODE = r"""
import json, sys, time
from pathlib import Path
root, out_path = Path(sys.argv[1]).resolve(), Path(sys.argv[2])
sys.path[:0] = [str(root / "ml"), str(root)]
from src import famous_check as fc
from scripts import famous_check_confirm as fcc
from scripts import famous_check_measure as fm
for module in (fc, fcc, fm):
    assert Path(module.__file__).resolve().is_relative_to(root), module.__file__
started = time.perf_counter()
static = fcc.load_static()
old = fm.frozen_samples()
added = json.loads((fcc.TRIALS / f"{fcc.STEM}_added_samples.json").read_text(encoding="utf-8"))
registry = static["registry"]
matcher = fcc.Matcher(registry, static["dist"], static["floor"],
                      fcc.classes_resolver(static["classes_of"], static["records"]), holdout=True)
thresholds = fcc.thresholds_for("W2")
out = {"트리": str(root), "famous_수": len(static["dist"].famous), "판정": {}}
for half in (fcc.BASE, fcc.HOLDOUT):
    items, dropped = fcc.usable(old, added, registry, matcher, static["applicant_keys"], half)
    for name, group in items.items():
        key = f"{half}·{name}"
        if name == "N5":
            rows = [row.get("W2") for row in fcc.scan(static, group, ("W2",), 8)]
        else:
            rows = []
            for item in group:
                result = fc.decide(matcher.evidence(item), thresholds)
                rows.append({"일치": fm.match_row(result.strongest), "바닥": result.floor})
        out["판정"][key] = [[item.get("이름"), item.get("업종_표시") or "", row]
                          for item, row in zip(group, rows)]
        print(key, len(group), f"{time.perf_counter() - started:.0f}초", flush=True)
out_path.parent.mkdir(parents=True, exist_ok=True)
out_path.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
print("→", out_path, sum(len(v) for v in out["판정"].values()), "행")
"""


def command_famous_rows(args) -> int:
    """확정 때 쓴 확인 묶음의 판정 — 판정 모듈은 식별력 판정을 유명 예외 없이만 부르므로 유명 예외
    낱말 목록이 바뀌어도 같아야 한다(4절 (나)). 약 3분(N5 는 8프로세스)."""
    return subprocess.run([sys.executable, "-c", FAMOUS_ROWS_CODE, str(Path(args.root)),
                           str(Path(args.out))], cwd=Path(args.root)).returncode


def command_famous(args) -> int:
    before = json.loads(Path(args.before).read_text(encoding="utf-8"))["판정"]
    after = json.loads(Path(args.after).read_text(encoding="utf-8"))["판정"]
    differing = {}
    total = 0
    for key, rows in before.items():
        other = after.get(key)
        total += len(rows)
        if other != rows:
            differing[key] = [[a, b] for a, b in zip(rows, other or []) if a != b][:20]
    payload = {"시각": _now(), "행": total, "묶음": len(before),
               "다른_묶음": sorted(differing), "같음": not differing and set(before) == set(after),
               "예": differing}
    _write(Path(args.out) / "famous_diff.json", payload)
    verdict = "같음" if payload["같음"] else f"다름 {sorted(differing)}"
    print("유명 상표 확인 판정", total, "행 —", verdict)
    return 0 if payload["같음"] else EXIT_STOP


# ---- tokens --------------------------------------------------------------------------------------

def command_tokens(args) -> int:
    from src.axes import distinctiveness as dx

    old = dx.famous_tokens()
    new, industries = dx.read_famous_tokens()
    data = json.loads(dx.DEFAULT_FAMOUS_TOKENS_PATH.read_text(encoding="utf-8"))
    payload = {"시각": _now(), "옛": len(old), "새": len(new), "둘_다": len(old & new),
               "새로_든": [[token, sorted({row["브랜드"] for row in data["tokens"][token]})]
                        for token in sorted(new - old)],
               "빠진": sorted(old - new)}
    _write(Path(args.out) / "tokens_diff.json", payload)
    print(f"옛 {len(old)} · 새 {len(new)} · 둘 다 {len(old & new)} · 새로 든 {len(new - old)} · "
          f"빠진 {len(old - new)}")
    return 0


# ---- expect --------------------------------------------------------------------------------------

FRUIT = ("G0211",)  # 신선한 과실·미가공 과일(31류) — 애플 + 과일


def command_expect(args) -> int:
    """기대 다섯 — 식별력 판정(지금 설정)과, 텍사스 BBQ + 음식점은 엔진 검색(전체 등급·배너)
    까지."""
    from src.axes import goods_map as gm

    from scripts import x3_labse_check as labse

    context = labse.load_context()
    ms = context["ms"]
    distinct = ms.state.distinct
    presets = gm.load_business_presets(gm.load_goods_map())

    def codes(preset_id: str) -> list[str]:
        preset = presets.get(preset_id)
        return sorted({code for good in preset.goods for code in good.similarity_codes})

    def judged(token: str, goods) -> dict:
        result = distinct.judge(token, goods)
        return {"점수": result.score, "사유": list(result.reasons),
                "겹침_규칙": distinct.famous_withheld(token, goods)}

    rows = {
        "애플 + 과일": {token: judged(token, FRUIT) for token in ("애플", "apple")},
        "BBQ + 치킨집": {"bbq": judged("bbq", codes("chicken"))},
        "starbucks · 스타벅스": {
            f"{token} · {label}": judged(token, goods) for token in ("starbucks", "스타벅스")
            for label, goods in (("업종 없음", None), ("카페", codes("cafe")))},
        "파리바게뜨 · 크린토피아": {"파리바게뜨 + 빵집": judged("파리바게뜨", codes("bakery")),
                             "크린토피아 + 세탁소": judged("크린토피아", codes("laundry"))},
    }
    data = ms.multi_search(name="텍사스 BBQ", goods_codes=codes("korean_restaurant"),
                           top_k=5).to_dict()
    famous = data.get("famous") or {}
    rows["텍사스 BBQ + 음식점(식당(한식))"] = {
        "낱말": [[w["word"], w["distinctive"], w.get("reason")]
               for w in (data.get("name_words") or {}).get("words", [])],
        "판정": {token: judged(token, codes("korean_restaurant")) for token in ("텍사스", "bbq")},
        "전체_등급": data["overall"]["grade"], "유명_바닥": data["overall"].get("famous_floor"),
        "배너": [{key: match.get(key) for key in ("brand", "level", "basis", "notation", "floor")}
               for match in famous.get("matches", [])],
        "앞_5": [[c["title"], c["risk"]["grade"], c["risk"]["rule_triggers"]]
               for c in data["candidates"]]}
    payload = {"시각": _now(), "모델": ms.state.model.get("version"), "기대": rows}
    _write(Path(args.out) / f"expect_{args.label}.json", payload)
    print(json.dumps(payload, ensure_ascii=False, indent=1))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = parser.add_subparsers(dest="command", required=True)
    capture = sub.add_parser("capture")
    capture.add_argument("--label", required=True)
    capture.add_argument("--out", default=str(ARCHIVE))
    capture.add_argument("--parts", default="scenarios,pairs,bundles,control")
    for name in ("features", "notices", "famous"):
        command = sub.add_parser(name)
        command.add_argument("before")
        command.add_argument("after")
        command.add_argument("--out", default=str(ARCHIVE))
    rows = sub.add_parser("famous-rows")
    rows.add_argument("--root", default=str(REPO_ROOT))
    rows.add_argument("--out", required=True)
    tokens = sub.add_parser("tokens")
    tokens.add_argument("--out", default=str(ARCHIVE))
    expect = sub.add_parser("expect")
    expect.add_argument("--label", required=True)
    expect.add_argument("--out", default=str(ARCHIVE))
    args = parser.parse_args(argv)
    return {"capture": command_capture, "features": command_features, "notices": command_notices,
            "famous": command_famous, "famous-rows": command_famous_rows,
            "tokens": command_tokens,
            "expect": command_expect}[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
