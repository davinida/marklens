"""정답 데이터 4차(무작위 분쟁 표본, 한계 정리 M-30) 평가 — 보고용 측정.

서비스(엔진·계수·판정)는 바꾸지 않는다. 이 스크립트는 KIPRIS 를 부르지 않는다(상대 표장 서지 조회는
trials_enrich 로 따로). 정의는 backend/scripts/trials_round4_rules.json 의 '평가'(받기 전에 고정 —
해시는 trials/round4_plan.json). 4차는 학습·기준값 고르기·채택 결정에 쓰지 않는다.

실행 (프로젝트 루트에서 차례로 — 앞에 ml/venv/bin/python ml/scripts/round4_eval.py):
    check      먼저 — 3차 재현: trial_images_check 의 학습 특징(round3_images)·v1.4.12 로 §7-22-1 의
               3차 값(AUC 0.692, 107행·60사건)이 나오는지(다르면 종료 코드 3)
    images     4차 유사·비유사 사건의 원문 PDF → 두 표장 이미지(trials_extract_images, 최소
               32px) → x2_split — base trials/round4_images(1·2·3차 색인·쌍 파일은 건드리지 않음)
    features   1·2차·3차·4차 이미지 쌍을 이어 pairs_features.py(--weak-run-version 2
               --x3-scorer labse)를 MARKLENS_RULES=v1.4.16·v1.4.12 로 한 번씩(하위 프로세스) →
               trials/round4_eval/<판>/ + 1·2·3차 행이 §7-25 학습 특징(coef_dec)과 같은지
    score      --model v1416|v1415|v1412 — 하위 프로세스(MARKLENS_RULES)에서 행마다 위험도(AUC
               채점)와 서비스 등급(cpairs 와 같은 방법) → trials/round4_eval/score_<판>.json
    report     세 판의 점수 → AUC(사건 단위 부트스트랩)·검토 권장 이상 비율·설명적 이름 상한이
               바꾼 쌍(회차마다) → trials/round4_eval/report.json

산출: ml/data/trials/round4_images/·round4_eval/(데이터 저장소), 사본
~/marklens-archive/round4-random/.
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import json
import os
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ML_ROOT = Path(__file__).resolve().parent.parent
PROJECT_ROOT = ML_ROOT.parent
for _root in (ML_ROOT, PROJECT_ROOT):
    if str(_root) not in sys.path:
        sys.path.insert(0, str(_root))

TRIALS = ML_ROOT / "data" / "trials"
LABELS = TRIALS / "labels.csv"
BASE4 = TRIALS / "round4_images"
WORK = TRIALS / "round4_eval"
ARCHIVE = Path.home() / "marklens-archive" / "round4-random"
PAIRS_12 = TRIALS / "image_pairs_v1.csv"
PAIRS_3 = TRIALS / "round3_images" / "image_pairs_v1.csv"
PAIRS_ALL = BASE4 / "image_pairs_v1_all.csv"
COEF_DEC_FEATURES = TRIALS / "coef_dec" / "pairs_features_all.csv"
ROUND3_FEATURES = TRIALS / "round3_images" / "pairs_features_all.csv"
LINKS = {"labels.csv": TRIALS / "labels.csv", "pdf": TRIALS / "pdf", "images": TRIALS / "images"}
EXIT_MISMATCH = 3
AUC_ROUNDS, AUC_SEED = 2000, 0
REVIEW = ("검토 권장", "위험")
# 판 → (MARKLENS_RULES, 학습 특징 폴더, 계수 JSON 판)
MODELS = {
    "v1416": ("v1.4.16", "v1416", "risk_model_v1.4.16"),
    "v1415": ("v1.4.14", "v1416", "risk_model_v1.4.15"),  # 설명적 이름 상한 없음 — 특징은 같다
    "v1412": ("v1.4.12", "v1412", "risk_model_v1.4.12"),
}
FEATURE_RULES = {"v1416": "v1.4.16", "v1412": "v1.4.12"}
ROUND_GROUPS = {"1·2차": ("1", "2"), "3차": ("3",), "4차": ("4",)}
LIST_KINDS = ("거절결정불복", "무효", "권리범위확인(적극적)", "권리범위확인(소극적)")
# §7-22-1 의 3차 값(trials/round3_images/evaluate.json '후' — v1.4.12, 3차 이미지 포함)
CHECK_EXPECT = {"AUC": 0.6918, "ci95": [0.5297, 0.8184], "행": 107, "유사": 41, "사건(열쇠)": 60}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _r(value, digits: int = 4):
    return None if value is None else round(float(value), digits)


def read_csv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def write_json(path: Path, payload) -> None:
    text = json.dumps(payload, ensure_ascii=False, indent=1, default=str) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    (ARCHIVE / path.name).write_text(text, encoding="utf-8")


def row_key(row: dict) -> tuple[str, str]:
    """학습 특징 행(심판번호·상대번호)과 라벨 행(심판번호·상표B_번호)의 열쇠."""
    other = row.get("상대번호", row.get("상표B_번호", ""))
    return (str(row.get("심판번호") or ""), str(other or ""))


def label_index() -> dict[tuple[str, str], dict]:
    return {row_key(row): row for row in read_csv(LABELS)}


def case_keys(labels: dict[tuple[str, str], dict]) -> dict[tuple[str, str], str]:
    """사건 단위 부트스트랩의 열쇠 — trials_round3.split_key(family, 없으면 심판번호)."""
    from backend.scripts import trials_round3 as r3

    return {key: r3.split_key(row) for key, row in labels.items()}


@contextlib.contextmanager
def linked_base(base: Path = BASE4):
    """base 에 labels.csv·pdf·images 를 trials 쪽으로 잇는 링크를 실행 중에만 둔다."""
    base.mkdir(parents=True, exist_ok=True)
    made = []
    try:
        for name, target in LINKS.items():
            link = base / name
            if not link.exists():
                link.symlink_to(target)
                made.append(link)
        yield base
    finally:
        for link in made:
            link.unlink()


# ---- AUC --------------------------------------------------------------------------------------

def cluster_auc(prob, y, groups) -> dict:
    """§7-22-1 과 같은 함수(retrain_dec.cluster_auc — 가중 없는 AUC, 사건 단위 2,000회·시드 0).
    한 클래스뿐이면 AUC 없음."""
    from scripts import retrain_dec as rd

    if len(set(y)) < 2:
        return {"AUC": None, "ci95": None, "행": len(y), "유사": int(sum(y)),
                "사건(열쇠)": len(set(groups)), "까닭": "한 클래스뿐"}
    return rd.cluster_auc(prob, y, groups, rounds=AUC_ROUNDS, seed=AUC_SEED)


# ---- check: 3차 재현 ----------------------------------------------------------------------------

def command_check(args) -> int:
    """v1.4.12 로 3차 행을 §7-22-1 과 같은 식으로 — 이 스크립트의 채점·묶음 코드가 그때 값과
    같은지."""
    if os.environ.get("MARKLENS_RULES") != "v1.4.12":
        return _respawn("check", "v1.4.12")
    from src.model import risk_model as rm

    from scripts import train_risk_model_v14 as t4

    model = rm.load_model(rm.resolve_model_path())
    assert model["version"] == "risk_model_v1.4.12", model["version"]
    keys = case_keys(label_index())
    data = t4.load_dataset(ROUND3_FEATURES, None)
    third = [row for row in data.rows if str(row.get("회차")) == "3"]
    prob = [rm.risk_score(t4.service_features(row), model).prob for row in third]
    y = [1 if row["최종라벨"] == "유사" else 0 for row in third]
    groups = [keys[row_key(row)] for row in third]
    got = cluster_auc(prob, y, groups)
    same = all(got.get(k) == v for k, v in CHECK_EXPECT.items())
    payload = {"시각": _now(), "기대(§7-22-1)": CHECK_EXPECT, "결과": got, "같음": same}
    write_json(WORK / "check.json", payload)
    print(json.dumps(payload, ensure_ascii=False, indent=1))
    return 0 if same else EXIT_MISMATCH


def _respawn(command: str, rules: str, *extra: str) -> int:
    env = {k: v for k, v in os.environ.items()
           if k not in ("MARKLENS_FAKE_ML", "MARKLENS_RULES_ITEMS", "MARKLENS_RISK_MODEL")}
    env["MARKLENS_RULES"] = rules
    return subprocess.run([sys.executable, __file__, command, *extra], cwd=PROJECT_ROOT,
                          env=env, check=False).returncode


# ---- images ------------------------------------------------------------------------------------

def round4_cases() -> list[str]:
    return sorted({row["심판번호"] for row in read_csv(LABELS)
                   if (row.get("round") or "") == "4"
                   and row.get("유사여부_확정") in ("유사", "비유사")})


def command_images(args) -> int:
    from scripts import trials_extract_images as tei
    from scripts import x2_split

    cases = round4_cases()
    with linked_base() as base:
        extracted = tei.run(base, numbers=cases, min_size=tei.MIN_SIZE, qa=True, seed=0)
        split = x2_split.run(base, seed=0)
    index = read_csv(BASE4 / "image_index.csv")
    reasons = Counter(row.get("사유") or "" for row in index if not row.get("경로"))
    payload = {"시각": _now(), "사건": len(cases), "min_size": tei.MIN_SIZE,
               "색인_행": len(index), "이미지_있음": sum(1 for row in index if row.get("경로")),
               "이미지_없음_사유": dict(reasons), "추출_보고": extracted,
               "쌍": {k: split[k] for k in list(split)[:6]}}
    write_json(WORK / "images.json", payload)
    print(json.dumps({k: v for k, v in payload.items() if k != "추출_보고"}, ensure_ascii=False,
                     indent=1, default=str))
    return 0


# ---- features ----------------------------------------------------------------------------------

def join_image_pairs() -> dict:
    parts = {"1·2차": read_csv(PAIRS_12), "3차": read_csv(PAIRS_3),
             "4차": read_csv(BASE4 / "image_pairs_v1.csv")}
    fields = list(parts["1·2차"][0])
    seen: set[tuple[str, str]] = set()
    for name, rows in parts.items():
        keys = {(row["심판번호"], row["상대번호"]) for row in rows}
        if keys & seen:
            raise RuntimeError(f"{name} 이미지 쌍이 앞 회차와 겹칩니다: {sorted(keys & seen)[:5]}")
        seen |= keys
    with open(PAIRS_ALL, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for rows in parts.values():
            for row in rows:
                writer.writerow({key: row.get(key, "") for key in fields})
    return {name: len(rows) for name, rows in parts.items()}


def build_features(label: str) -> None:
    folder = WORK / label
    folder.mkdir(parents=True, exist_ok=True)
    code = f"""
import sys
sys.path[:0] = [{str(ML_ROOT)!r}, {str(PROJECT_ROOT)!r}]
from scripts import pairs_features as pf
from scripts import round4_eval as r4e
with r4e.linked_base():
    code = pf.main(["--image-pairs", {str(PAIRS_ALL)!r}, "--out",
                    {str(folder / 'pairs_features.csv')!r}, "--weak-run-version", "2",
                    "--x3-scorer", "labse"])
raise SystemExit(code)
"""
    env = {k: v for k, v in os.environ.items()
           if k not in ("MARKLENS_FAKE_ML", "MARKLENS_RULES_ITEMS", "MARKLENS_RISK_MODEL")}
    env["MARKLENS_RULES"] = FEATURE_RULES[label]
    with (folder / "build.log").open("w", encoding="utf-8") as handle:
        result = subprocess.run([sys.executable, "-c", code], cwd=PROJECT_ROOT, env=env,
                                stdout=handle, stderr=subprocess.STDOUT, check=False)
    if result.returncode:
        raise RuntimeError(f"학습 특징 만들기 실패({result.returncode}) — {folder / 'build.log'}")


def changed(before: dict, after: dict) -> dict:
    """같은 열쇠 행의 열별 차이(1e-4 이하 수치 차이는 따로 셈)."""
    rows, small, columns = [], 0, Counter()
    for key, old in before.items():
        new = after.get(key)
        if new is None:
            rows.append({"열쇠": "·".join(key), "열": ["(행 없음)"]})
            continue
        diff = []
        for column, value in old.items():
            other = new.get(column, "")
            if value == other:
                continue
            try:
                if abs(float(value) - float(other)) <= 1e-4 + 1e-9:
                    small += 1
                    continue
            except ValueError:
                pass
            diff.append(column)
        if diff:
            columns.update(diff)
            rows.append({"열쇠": "·".join(key), "이름": f"{old.get('이름A')} ↔ {old.get('이름B')}",
                         "열": diff})
    return {"견준_행": len(before), "바뀐_행": len(rows), "열별": dict(columns.most_common()),
            "1e-4_이하_차이(같다고 봄)": small, "행(앞 20)": rows[:20]}


def command_features(args) -> int:
    counts = join_image_pairs()
    for label in FEATURE_RULES:
        build_features(label)
    built = {label: {row_key(r): r for r in read_csv(WORK / label / "pairs_features.csv")}
             for label in FEATURE_RULES}
    labels = label_index()
    positive = {key for key, row in labels.items()
                if row.get("유사여부_확정") in ("유사", "비유사")}
    by_round = Counter((labels[key].get("round") or "1") for key in positive)
    missing = sorted(key for key in positive if key not in built["v1416"])
    reference = {row_key(r): r for r in read_csv(COEF_DEC_FEATURES)}
    old_keys = {key for key in reference}
    payload = {
        "시각": _now(), "이미지_쌍": counts,
        "학습_특징_행": {label: dict(Counter(str(r.get("회차")) for r in rows.values()))
                     for label, rows in built.items()},
        "라벨_유사·비유사_행(회차)": dict(sorted(by_round.items())),
        "학습_특징에_없는_라벨_행": ["·".join(k) for k in missing],
        "1·2·3차_행: coef_dec(§7-25) → v1416": changed(
            reference, {k: v for k, v in built["v1416"].items() if k in old_keys}),
        "v1416 → v1412(같은 행)": {
            "바뀐_행": changed(built["v1416"], built["v1412"])["바뀐_행"],
            "열별": changed(built["v1416"], built["v1412"])["열별"]},
        "4차_이미지_있음(x2_whole)": sum(1 for key, r in built["v1416"].items()
                                     if (labels.get(key, {}).get("round") == "4")
                                     and r.get("x2_whole")),
    }
    write_json(WORK / "features.json", payload)
    print(json.dumps({k: v for k, v in payload.items() if not isinstance(v, dict)
                      or "행(앞 20)" not in v}, ensure_ascii=False, indent=1))
    return 0


# ---- score -------------------------------------------------------------------------------------

def command_score(args) -> int:
    rules, folder, version = MODELS[args.model]
    if os.environ.get("MARKLENS_RULES") != rules:
        return _respawn("score", rules, "--model", args.model)
    import numpy as np
    from src import rules as engine_rules
    from src.model import risk_model as rm

    from scripts import named_goods_product as ngp
    from scripts import train_risk_model as tr
    from scripts import train_risk_model_v14 as t4
    from scripts import x3_labse_check as xl

    context = xl.load_context()
    ms = context["ms"]
    model, distinct = ms.state.model, ms.state.distinct
    if model.get("version") != version:
        raise RuntimeError(f"모델 판이 {model.get('version')} — {version} 이어야 합니다")
    cap_on = engine_rules.enabled("descriptive_cap")
    labels = label_index()
    keys = case_keys(labels)
    goods_by_key = xl.labelled_goods()

    def codes(text: str | None) -> frozenset[str]:
        return frozenset(c.strip() for c in (text or "").split(";") if c.strip())

    features_path = WORK / folder / "pairs_features.csv"
    data = t4.load_dataset(features_path, None)

    def grades(row) -> dict:
        """cpairs 와 같은 방법 — 이름 있는 판단(업종 규칙 뒤)·이미지만 판단, 설명적 이름 상한."""
        features = t4.service_features(row, image_column=t4.RAW_IMAGE)
        if not tr.has_name(row):
            grade = ngp.engine_grade(features, model)
            return {"이름": False, "K": grade, "등급": grade, "상한": False}
        features["mark_type"] = "결합-문자요부" if features["x2_whole"] is not None else "문자"
        name_a, name_b = (row.get("이름A") or "").strip(), (row.get("이름B") or "").strip()
        goods = goods_by_key.get(row_key(row))
        x3, both = xl.service_x3(ms, name_a, name_b, goods or None, 1)
        features = {**features, "x3_d": x3 if both else features.get("x3_d")}
        result = rm.risk_score(features, model)
        named, pattern = result.grade, result.pattern
        if pattern in ngp.SETS and features.get("x4") is not None:
            pair = rm.risk_score({**features, "x4": None}, model)
            named, _ = ngp.goods_rules(named, features, model, pattern, pair.grade)
        image = None
        if rm.logo_floor_enabled(model) and features.get("x2_whole") is not None:
            image = rm.risk_score(ngp.ns.nameless_features(float(features["x2_whole"]), None),
                                  model).grade
        def top(grade: str) -> str:
            return max(grade, image, key=rm.GRADES.index) if image else grade

        before = top(named)
        assert before == ngp.engine_grade(features, model), "엔진 식과 다름"
        query_plain = cap_on and ms.dc.query_plain(
            distinct, distinct.split_goods_suffix(ms.clean_name(name_a)),
            codes(labels.get(row_key(row), {}).get("goods_codes_this")) or None)
        pair_plain = features.get("has_distinctive_part_a") is False
        near = ms.dc.near_same(name_a, name_b) if query_plain and pair_plain else None
        capped = bool(query_plain) and ms.dc.capped(named, pair_plain=pair_plain, near=near)
        after = top(ms.dc.CAP_GRADE if capped else named)
        return {"이름": True, "K": before, "등급": after, "상한": after != before,
                "질의_요부_없음": bool(query_plain), "쌍_질의_요부_없음": pair_plain,
                "거의_같음": near}

    out = []
    for row in data.rows:
        label = labels.get(row_key(row), {})
        out.append({
            "열쇠": list(row_key(row)), "회차": str(row.get("회차") or ""),
            "종류": label.get("종류") or row.get("종류", ""), "라벨": row["최종라벨"],
            "사건": keys.get(row_key(row), f"T:{row['심판번호']}"),
            "이름A": row.get("이름A", ""), "이름B": row.get("이름B", ""),
            "p": _r(rm.risk_score(t4.service_features(row), model).prob, 6),
            "이미지": not np.isnan(row[t4.RAW_IMAGE]),
            **grades(row)})
    excluded = [{"열쇠": list(row_key(row)), "회차": str(row.get("회차") or ""),
                 "라벨": row["최종라벨"], "까닭": "이름도 이미지도 없음"} for row in data.excluded]
    payload = {"시각": _now(), "판": args.model, "모델": model["version"],
               "MARKLENS_RULES": rules, "설명적_이름_상한": cap_on,
               "학습_특징": str(features_path), "행": out, "매길_수_없는_행": excluded}
    write_json(WORK / f"score_{args.model}.json", payload)
    print(f"{args.model}: 행 {len(out)} · 매길 수 없는 행 {len(excluded)} · 상한이 바꾼 행 "
          f"{sum(r['상한'] for r in out)} → {WORK / f'score_{args.model}.json'}")
    return 0


# ---- report ------------------------------------------------------------------------------------

def blocks(rows: list[dict]) -> dict:
    def auc(subset: list[dict]) -> dict:
        return cluster_auc([r["p"] for r in subset], [1 if r["라벨"] == "유사" else 0
                                                      for r in subset],
                           [r["사건"] for r in subset])

    out = {"전체": auc(rows), "이름_축_있는_행": auc([r for r in rows if r["이름"]]),
           "이미지가_있는_행": auc([r for r in rows if r["이미지"]])}
    for kind in LIST_KINDS:
        subset = [r for r in rows if r["종류"] == kind]
        if subset:
            out[f"목록:{kind}"] = auc(subset)
    return out


def review_rate(rows: list[dict], column: str) -> dict:
    out = {}
    for label in ("유사", "비유사"):
        subset = [r for r in rows if r["라벨"] == label]
        high = sum(r[column] in REVIEW for r in subset)
        out[label] = {"검토_권장_이상": high, "행": len(subset),
                      "비율": _r(high / len(subset)) if subset else None}
    return out


def command_report(args) -> int:
    scores = {label: json.loads((WORK / f"score_{label}.json").read_text(encoding="utf-8"))
              for label in MODELS if (WORK / f"score_{label}.json").exists()}
    payload: dict = {"시각": _now(), "판": list(scores)}
    for label, score in scores.items():
        per_round = {}
        for name, rounds in ROUND_GROUPS.items():
            rows = [r for r in score["행"] if r["회차"] in rounds]
            if not rows:
                continue
            per_round[name] = {"AUC": blocks(rows), "등급": review_rate(rows, "등급"),
                               "매길_수_없는_행": sum(1 for r in score["매길_수_없는_행"]
                                               if r["회차"] in rounds)}
        payload[label] = {"모델": score["모델"], "회차": per_round}
    if "v1416" in scores:
        changed_rows = {}
        for name, rounds in ROUND_GROUPS.items():
            rows = [r for r in scores["v1416"]["행"] if r["회차"] in rounds and r["상한"]]
            changed_rows[name] = {
                label: [{"열쇠": "·".join(r["열쇠"]), "이름": f"{r['이름A']} ↔ {r['이름B']}",
                         "등급": [r["K"], r["등급"]]} for r in rows if r["라벨"] == label]
                for label in ("유사", "비유사")}
        payload["설명적_이름_상한이_바꾼_쌍(v1416)"] = changed_rows
        payload["견줄_값(§7-26 분쟁 쌍 568)"] = ("유사 5·비유사 0 — "
                                               "trials/descriptive_cap/C3_cpairs.json")
    payload["추가(사람 결정 2026-12-02 — 판단축이 '상품'뿐인 행을 뺀 값)"] = addendum(scores)
    write_json(WORK / "report.json", payload)
    print(json.dumps(payload, ensure_ascii=False, indent=1)[:6000])
    return 0


ADDENDUM = TRIALS / "round4_eval_addendum.json"


def addendum(scores: dict) -> dict:
    """trials/round4_eval_addendum.json(결과를 보기 전에 시각과 함께 더한 보고만 항목) — 4차·3차에서
    labels.csv 의 판단축_확정이 정확히 '상품'인 행을 빼고 본 평가와 같은 함수로."""
    if not ADDENDUM.exists():
        return {"없음": str(ADDENDUM)}
    labels = label_index()

    def goods_only(row: dict) -> bool:
        return (labels.get(tuple(row["열쇠"]), {}).get("판단축_확정") or "").strip() == "상품"

    out: dict = {"정의": str(ADDENDUM), "시각": json.loads(
        ADDENDUM.read_text(encoding="utf-8"))["시각"]}
    for label, score in scores.items():
        per_round = {}
        for name in ("4차", "3차"):
            rows = [r for r in score["행"] if r["회차"] in ROUND_GROUPS[name]]
            kept = [r for r in rows if not goods_only(r)]
            per_round[name] = {
                "뺀_행": {"수": len(rows) - len(kept),
                         "라벨": dict(Counter(r["라벨"] for r in rows if goods_only(r)))},
                "AUC(전체)": cluster_auc([r["p"] for r in kept],
                                       [1 if r["라벨"] == "유사" else 0 for r in kept],
                                       [r["사건"] for r in kept]),
                "등급": review_rate(kept, "등급")}
        out[label] = per_round
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "images", "features", "report"):
        sub.add_parser(name)
    score = sub.add_parser("score")
    score.add_argument("--model", required=True, choices=tuple(MODELS))
    args = parser.parse_args(argv)
    commands = {"check": command_check, "images": command_images, "features": command_features,
                "score": command_score, "report": command_report}
    return commands[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
