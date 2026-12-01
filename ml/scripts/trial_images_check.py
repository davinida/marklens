"""정답 데이터 3차 원문 이미지(한계 정리 M-17)와 상표 유형 판정 일치율(M-27) — 보고용 측정.

서비스(엔진·모델 계수·판정)는 바꾸지 않는다. KIPRIS 호출 0. 실제 CLIP·OCR·관념 모델.

실행 (프로젝트 루트에서 순서대로 — 앞에 ml/venv/bin/python ml/scripts/trial_images_check.py):
    extract    3차 원문 PDF → 두 표장 이미지(1·2차와 같은 방법)
    split      OCR·도형 크롭·CLIP 쌍 점수(x2_split, 1·2차와 같은 열)
    features   학습 특징 다시(재학습 입력과 같은 설정) + 1·2차 행 대조
    evaluate   v1.4.12 — 3차 AUC(auc3 와 같은 방법·시드)·C 재현율, 전·후
    types      엔진 OCR 유형 판정 대 라벨 상표유형(이 사건 표장끼리)

방법:
  extract   labels.csv 의 3차(round 3) 유사·비유사 행의 사건마다 trials_extract_images.run(최소
            32px — 1·2차 v1 과 같은 값). 1·2차의 색인·쌍 파일(trials/image_index.csv·
            image_pairs.csv)을 덮지 않게 base 를 trials/round3_images/ 로 따로 두고(labels.csv·pdf·
            images 는 실행 중에만 trials 쪽으로 잇는 링크), 이미지는 1·2차와 같은
            trials/images/{심판번호}/ 에 저장한다.
  split     같은 base 에서 x2_split.run — this·상대 자동유형·OCR 글자·도형 크롭·전체 이미지 CLIP
            코사인(x2_whole) 등 1·2차 image_pairs_v1.csv 와 같은 열.
  features  1·2차 image_pairs_v1.csv 와 3차 것을 이어 붙여 pairs_features.py(--weak-run-version 2
            --x3-scorer labse — 재학습 입력 retrain_dec/pairs_features_all.csv 와 같은 설정)로 다시
            만든다. 1·2차 행은 재학습 입력과 모든 열이 같아야 한다(넷째 자리 1 이하의 수치 차이는
            따로 적고 같다고 본다 — 다르면 종료 코드 3).
  evaluate  retrain_dec.py auc3 와 같은 채점(rm.risk_score(t4.service_features(행), v1.4.12).prob,
            가중 없는 AUC, 사건 단위 — 나누기 열쇠 — 부트스트랩 2,000회·시드 0·퍼센타일)을 이미지
            축을 채우기 전(재학습 입력)과 후(이 스크립트의 특징)에 같은 코드로 잰다(전 값이
            auc3_v1412.json 과 다르면 종료 코드 3). C 재현율은 retrain_dec.figure_recall 과 같은
            정의(도형계 유사·판단축에 외관·두 이미지 — 사진 규칙 전 값, 이름 없는 이미지만 판단이
            검토 권장 이상)를 1·2차와 1·2·3차로.
  types     엔진이 이미지 질의에 쓰는 OCR(backend ocr._detect_sync — 서비스와 같은 배율·리더)
            결과의 자동 유형(mark_type.auto_type: 문자·도형·결합 + 요부)을 이 사건 표장 이미지
            (this.png)에서 구해, 같은 표장의 라벨 상표유형_확정(LLM pass a — 문자·결합-문자요부·
            결합-도형요부·도형)과 견준다.
산출: trials/round3_images/(데이터 저장소) — 색인·쌍·특징·extract/features/evaluate/types.json.
      사본은 ~/marklens-archive/measure-dec-20261201/.
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import json
import math
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ML_ROOT = Path(__file__).resolve().parent.parent
PROJECT_ROOT = ML_ROOT.parent
for _root in (ML_ROOT, PROJECT_ROOT):
    if str(_root) not in sys.path:
        sys.path.insert(0, str(_root))

TRIALS = ML_ROOT / "data" / "trials"
BASE3 = TRIALS / "round3_images"
LABELS = TRIALS / "labels.csv"
PAIRS_V1_OLD = TRIALS / "image_pairs_v1.csv"
PAIRS_V1_ALL = BASE3 / "image_pairs_v1_all.csv"
FEATURES_NEW = BASE3 / "pairs_features_all.csv"
ARCHIVE = Path.home() / "marklens-archive" / "measure-dec-20261201"
LINKS = {"labels.csv": TRIALS / "labels.csv", "pdf": TRIALS / "pdf", "images": TRIALS / "images"}
EXIT_MISMATCH = 3
FIGURE_TYPES = ("도형", "결합-도형요부")
TYPE3 = {"문자": "문자", "결합-문자요부": "결합", "결합-도형요부": "결합", "도형": "도형"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _r(value, digits: int = 4):
    return None if value is None else round(float(value), digits)


def read_csv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def write_json(name: str, payload: dict) -> None:
    text = json.dumps(payload, ensure_ascii=False, indent=1)
    (BASE3 / name).write_text(text + "\n", encoding="utf-8")
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    (ARCHIVE / name).write_text(text + "\n", encoding="utf-8")


@contextlib.contextmanager
def linked_base():
    """base(trials/round3_images)에 labels.csv·pdf·images 를 trials 쪽으로 잇는 링크를 실행
    중에만 둔다 — 데이터 저장소에 링크가 남지 않게."""
    BASE3.mkdir(parents=True, exist_ok=True)
    made = []
    try:
        for name, target in LINKS.items():
            link = BASE3 / name
            if not link.exists():
                link.symlink_to(target)
                made.append(link)
        yield BASE3
    finally:
        for link in made:
            link.unlink()


def round3_cases() -> list[str]:
    rows = read_csv(LABELS)
    return sorted({r["심판번호"] for r in rows
                   if (r.get("round") or "") == "3"
                   and r.get("유사여부_확정") in ("유사", "비유사")})


# ---- extract · split --------------------------------------------------------------------------

def command_extract(args) -> int:
    from scripts import trials_extract_images as tei

    cases = round3_cases()
    with linked_base() as base:
        report = tei.run(base, numbers=cases, min_size=tei.MIN_SIZE, qa=True, seed=0)
    index = read_csv(BASE3 / "image_index.csv")
    reasons = Counter(r.get("사유") or "" for r in index if not r.get("경로"))
    report = {"시각": _now(), "사건": len(cases), "min_size": tei.MIN_SIZE,
              "색인_행": len(index), "이미지_있음": sum(1 for r in index if r.get("경로")),
              "이미지_없음_사유": dict(reasons), "추출_보고": report}
    write_json("extract.json", report)
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0


def command_split(args) -> int:
    from scripts import x2_split

    with linked_base() as base:
        report = x2_split.run(base, seed=0)
    print(json.dumps({k: report[k] for k in list(report)[:6]}, ensure_ascii=False, indent=1,
                     default=str))
    return 0


# ---- features ---------------------------------------------------------------------------------

def command_features(args) -> int:
    from scripts import pairs_features as pf
    from scripts import retrain_dec as rd

    old = read_csv(PAIRS_V1_OLD)
    new = read_csv(BASE3 / "image_pairs_v1.csv")
    fields = list(old[0])
    overlap = ({(r["심판번호"], r["상대번호"]) for r in old}
               & {(r["심판번호"], r["상대번호"]) for r in new})
    if overlap:
        print(f"1·2차와 겹치는 쌍 {len(overlap)}", file=sys.stderr)
        return EXIT_MISMATCH
    with open(PAIRS_V1_ALL, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in [*old, *new]:
            writer.writerow({key: row.get(key, "") for key in fields})
    with linked_base():
        code = pf.main(["--image-pairs", str(PAIRS_V1_ALL), "--out", str(FEATURES_NEW),
                        "--weak-run-version", "2", "--x3-scorer", "labse"])
    if code:
        return code
    before = {rd.row_key(r): r for r in read_csv(rd.FEATURES_ALL)}
    after = {rd.row_key(r): r for r in read_csv(FEATURES_NEW)}
    keys = rd.split_keys()
    old_keys = [k for k in before if k not in keys]
    def gap(a: dict, b: dict | None) -> tuple[list[str], list[str]]:
        """(다른 열, 1e-4 이하 수치 차이 열) — 관념 점수는 넷째 자리 반올림이 실행마다 흔들릴
        수 있다."""
        big, small = [], []
        for column, value in a.items():
            other = (b or {}).get(column, "")
            if value == other:
                continue
            try:
                (small if abs(float(value) - float(other)) <= 1e-4 + 1e-9 else big).append(column)
            except ValueError:
                big.append(column)
        return big, small

    differ = [k for k in old_keys if gap(before[k], after.get(k))[0]]
    tiny = {"·".join(k): gap(before[k], after.get(k))[1] for k in old_keys
            if not gap(before[k], after.get(k))[0] and gap(before[k], after.get(k))[1]}
    third = [k for k in after if k in keys]
    changed_cols = Counter(c for k in third for c in after[k]
                           if (before.get(k) or {}).get(c, "") != after[k].get(c, ""))
    payload = {"시각": _now(), "이미지_쌍": {"1·2차": len(old), "3차": len(new)},
               "1·2차_행": len(old_keys), "1·2차_행_다름": len(differ),
               "1·2차_다른_행(앞 10)": ["·".join(k) for k in differ[:10]],
               "1·2차_1e-4_이하_차이(같다고 봄)": tiny,
               "3차_행": len(third), "3차_바뀐_열": dict(changed_cols.most_common()),
               "3차_이미지_있음(x2_whole)": sum(1 for k in third if after[k].get("x2_whole")),
               "열_순서_같음": (list(next(iter(before.values())))
                              == list(next(iter(after.values()))))}
    write_json("features.json", payload)
    print(json.dumps(payload, ensure_ascii=False, indent=1))
    return EXIT_MISMATCH if differ else 0


# ---- evaluate ---------------------------------------------------------------------------------

def figure_recall(model: dict, rows: list[dict], rounds: tuple[str, ...]) -> dict:
    """retrain_dec.figure_recall 과 같은 정의 — 회차만 인자로."""
    from src.model import risk_model as rm

    from scripts import named_search_thresholds as first
    from scripts import nameless_shared_threshold as ns

    picked = []
    for row in rows:
        value = row.get("x2_whole_raw")
        if (row.get("pair_source") != "trial" or row.get("회차") not in rounds
                or row.get("최종라벨") != "유사"
                or (row.get("상표유형") or "") not in FIGURE_TYPES
                or "외관" not in (row.get("판단축") or "")
                or value is None or (isinstance(value, float) and math.isnan(value))):
            continue
        grade = first.nameless_final_grade(ns.nameless_features(float(value), None), model)
        picked.append((row, grade))
    high = [row for row, grade in picked if rm.GRADES.index(grade) >= rm.GRADES.index("검토 권장")]
    return {"쌍": len(picked), "사건": len({row["심판번호"] for row, _ in picked}),
            "검토_권장_이상": len(high), "비율": _r(len(high) / len(picked)) if picked else None,
            "등급": dict(Counter(grade for _, grade in picked)),
            "회차별": {r: [sum(1 for row, g in picked if row["회차"] == r
                              and rm.GRADES.index(g) >= rm.GRADES.index("검토 권장")),
                          sum(1 for row, _ in picked if row["회차"] == r)] for r in rounds}}


def image_only_grades(model: dict, rows: list[dict]) -> list[dict]:
    """3차 C 행(모두 비유사)처럼 보고만 할 행 — 이름 없는 이미지만 판단의 등급."""
    from scripts import named_search_thresholds as first
    from scripts import nameless_shared_threshold as ns

    out = []
    for row in rows:
        value = row.get("x2_whole_raw")
        has = value is not None and not (isinstance(value, float) and math.isnan(value))
        out.append({"열쇠": f"{row['심판번호']}·{row['상대번호']}", "최종라벨": row["최종라벨"],
                    "상표유형": row.get("상표유형"), "판단축": row.get("판단축"),
                    "x2_whole_raw": _r(value) if has else None,
                    "이미지만_등급": (first.nameless_final_grade(ns.nameless_features(float(value),
                                                                              None), model)
                                if has else None)})
    return out


def command_evaluate(args) -> int:
    import numpy as np
    from src.model import risk_model as rm

    from scripts import retrain_dec as rd
    from scripts import train_risk_model_v14 as t4

    model = rd.service_model()
    keys = rd.split_keys()
    splits = rd.round3_splits()

    def block(subset: list[dict]) -> dict:
        prob = [rm.risk_score(t4.service_features(row), model).prob for row in subset]
        y = [1.0 if row["최종라벨"] == "유사" else 0.0 for row in subset]
        groups = [keys[rd.row_key(row)] for row in subset]
        return rd.cluster_auc(prob, y, groups, rounds=rd.AUC3_ROUNDS, seed=rd.AUC3_SEED)

    def kinds(subset: list[dict]) -> dict:
        return dict(Counter(splits[rd.row_key(row)]["수집종류"] for row in subset))

    def measure(path: Path) -> tuple[dict, list[dict]]:
        data = t4.load_dataset(path, None)
        third = [row for row in data.rows if rd.row_key(row) in keys]
        out = [row for row in data.excluded if rd.row_key(row) in keys]
        hold = [row for row in third if splits[rd.row_key(row)]["나누기"] == "확인용"]
        train = [row for row in third if splits[rd.row_key(row)]["나누기"] != "확인용"]
        with_image = [row for row in third if not np.isnan(row[t4.RAW_IMAGE])]
        result = {
            "3차_전체": {**block(third), "수집종류": kinds(third),
                       "이미지_축_있음": len(with_image),
                       "사진_규칙으로_이미지_축_뺌": sum(1 for row in with_image
                                                if np.isnan(row["x2_whole"])),
                       "뺀_행(이름도 이미지도 없음)": {"수": len(out), "수집종류": kinds(out),
                                                "열쇠": [f"{r['심판번호']}·{r['상대번호']}"
                                                        for r in out]}},
            "3차_확인용": {**block(hold), "수집종류": kinds(hold)},
            "3차_학습용": {**block(train), "수집종류": kinds(train)},
            "C_재현율": {"1·2차": figure_recall(model, data.rows, ("1", "2")),
                      "1·2·3차": figure_recall(model, data.rows, ("1", "2", "3"))},
        }
        c_rows = [row for row in [*third, *out] if splits[rd.row_key(row)]["수집종류"] == "C"]
        result["3차_C_행(이미지만_판단)"] = image_only_grades(model, c_rows)
        return result, third

    before, _ = measure(rd.FEATURES_ALL)
    after, third = measure(FEATURES_NEW)
    stored = json.loads((rd.WORK / "auc3_v1412.json").read_text(encoding="utf-8"))
    same = (before["3차_전체"]["AUC"] == stored["3차_전체"]["AUC"]
            and before["3차_전체"]["ci95"] == stored["3차_전체"]["ci95"]
            and before["3차_전체"]["행"] == stored["3차_전체"]["행"])
    payload = {"시각": _now(), "모델": model["version"],
               "채점": "retrain_dec.py auc3 와 같은 식·같은 부트스트랩(사건 단위 2,000회, 시드 0)",
               "전(재학습 입력 — 3차 이미지 없음)": before, "후(3차 이미지 채움)": after,
               "전_값이_auc3_v1412.json_과_같음": same}
    write_json("evaluate.json", payload)
    print(json.dumps(payload, ensure_ascii=False, indent=1))
    return 0 if same else EXIT_MISMATCH


# ---- types (M-27) -----------------------------------------------------------------------------

def type_breakdown(results: list[dict]) -> dict:
    """틀린 표장을 (라벨 → 엔진, OCR 이 읽은 글자 면적) 갈래로 — 글자 0·5% 미만·그 이상. 짧은 변
    80px 기준과 회차별 일치도."""
    def text_band(item: dict) -> str:
        if item["text_ratio"] == 0:
            return "글자 0"
        return "글자 5% 미만" if item["text_ratio"] < 0.05 else "글자 5% 이상"

    wrong = [i for i in results if TYPE3[i["라벨"]] != i["엔진"]]
    kinds = Counter(f"{TYPE3[i['라벨']]} → {i['엔진']} · {text_band(i)}" for i in wrong)

    def agree(items: list[dict]) -> list[int]:
        return [sum(1 for i in items if TYPE3[i["라벨"]] == i["엔진"]), len(items)]

    return {"틀림": len(wrong), "갈래": dict(kinds.most_common()),
            "짧은_변_80px_미만": agree([i for i in results if min(i["폭"], i["높이"]) < 80]),
            "짧은_변_80px_이상": agree([i for i in results if min(i["폭"], i["높이"]) >= 80]),
            "회차별(일치·표장)": {r: agree([i for i in results if i["회차"] == r])
                            for r in sorted({i["회차"] for i in results})}}


def command_types(args) -> int:
    from PIL import Image

    from backend.src.core import ocr

    labels = read_csv(LABELS)
    by_case: dict[str, list[dict]] = {}
    for row in labels:
        if (row.get("상표유형_확정") or "") in TYPE3:
            by_case.setdefault(row["심판번호"], []).append(row)
    marks = []
    for index_path, prefix in ((TRIALS / "image_index.csv", TRIALS), (BASE3 / "image_index.csv",
                                                                     TRIALS)):
        for row in read_csv(index_path):
            if row.get("role") == "this" and row.get("경로") and row["심판번호"] in by_case:
                marks.append((row["심판번호"], prefix / row["경로"]))
    results = []
    for number, path in sorted(set(marks)):
        rows = by_case[number]
        label_counts = Counter(r["상표유형_확정"] for r in rows)
        label = label_counts.most_common(1)[0][0]
        with Image.open(path) as source:
            image = source.copy()
        started = time.perf_counter()
        detection = ocr._detect_sync(image)
        elapsed = (time.perf_counter() - started) * 1000
        kind4 = (detection.kind if detection.kind != "결합"
                 else f"결합-{detection.dominant}요부")
        results.append({
            "심판번호": number, "회차": rows[0].get("round"), "라벨": label,
            "라벨_행마다_다름": len(label_counts) > 1, "llm_b": rows[0].get("llm_b_상표유형") or "",
            "엔진": detection.kind, "엔진_요부": kind4,
            "text_ratio": _r(detection.text_ratio), "fig_ratio": _r(detection.fig_ratio),
            "글자": detection.text, "폭": image.width, "높이": image.height,
            "ms": round(elapsed, 1)})

    def table(key_label, key_engine, classes) -> dict:
        matrix = {a: {b: 0 for b in classes} for a in classes}
        for item in results:
            matrix[key_label(item)][key_engine(item)] += 1
        hit = sum(matrix[c][c] for c in classes)
        return {"행=라벨·열=엔진": matrix, "일치": hit, "표장": len(results),
                "일치율": _r(hit / len(results)) if results else None,
                "라벨별_재현율": {c: _r(matrix[c][c] / sum(matrix[c].values()))
                             if sum(matrix[c].values()) else None for c in classes}}

    three = table(lambda i: TYPE3[i["라벨"]], lambda i: i["엔진"], ["문자", "결합", "도형"])
    four = table(lambda i: i["라벨"], lambda i: i["엔진_요부"],
                 ["문자", "결합-문자요부", "결합-도형요부", "도형"])
    figure_family = table(lambda i: "도형계" if i["라벨"] in FIGURE_TYPES else "문자계",
                          lambda i: "도형계" if i["엔진_요부"] in FIGURE_TYPES else "문자계",
                          ["문자계", "도형계"])
    llm = [i for i in results if i["llm_b"] in TYPE3]
    breakdown = type_breakdown(results)
    wrong = [i for i in results if TYPE3[i["라벨"]] != i["엔진"]]
    payload = {
        "시각": _now(), "표장": len(results),
        "회차별": dict(Counter(i["회차"] for i in results)),
        "라벨_행마다_다른_사건": sum(1 for i in results if i["라벨_행마다_다름"]),
        "세_갈래(문자·결합·도형)": three, "네_갈래(결합은 요부까지)": four,
        "문자계·도형계": figure_family,
        "참고_LLM_pass_a_대_pass_b(같은 표장, 세 갈래)": {
            "표장": len(llm), "일치": sum(1 for i in llm if TYPE3[i["라벨"]] == TYPE3[i["llm_b"]])},
        "틀린_갈래": breakdown,
        "틀린_예(앞 12)": wrong[:12],
        "OCR_ms": {"중앙값": _r(sorted(i["ms"] for i in results)[len(results) // 2], 1)
                   if results else None},
        "표장별": results,
    }
    write_json("types.json", payload)
    print(json.dumps({k: v for k, v in payload.items() if k != "표장별"}, ensure_ascii=False,
                     indent=1))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("extract", "split", "features", "evaluate", "types"):
        sub.add_parser(name)
    args = parser.parse_args(argv)
    return {"extract": command_extract, "split": command_split, "features": command_features,
            "evaluate": command_evaluate, "types": command_types}[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
