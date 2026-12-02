"""설명적 이름의 이름 닮음 상한 C''' 의 시험(통합 모델 설계 §7-26, 한계 정리 M-1).

서비스 v1.4.15 를 기준으로 §7-25 와 같은 조건(§7-22-1 의 ①–④, ⑤ 는 참고)·같은 도구
(ml/scripts/coef_dec.py 의 측정·판정)로 잰다. 안·조건·고르기는 결과를 보기 전에 파일로 고정하고
해시를 적는다(ml/data/trials/descriptive_cap/rule.json). 미달이면 다른 변형을 더 만들지 않는다.

    freeze     안·조건·고르기·입력 해시(있으면 거절)
    evaluate   --plan base|C3 — ①–④ 의 원자료(하위 프로세스, §7-25 와 같은 도구). C3 은 엔진 시험
               항목 descriptive_cap 을 켜고(MARKLENS_RULES_ITEMS), 인용상표·분쟁 쌍은 cpairs 의
               C''' 열
    holdout    ⑤(참고) — 3차 확인용 AUC(C''' 는 위험도를 바꾸지 않아 기준과 같음)
    judge      조건 표·고르기 + 보고만 항목(설명적 이름 200·응답 덤프·"커피 + cafe"·내려간 유사
               쌍·§7-25 의 C'' 와 나란히)

KIPRIS 호출 0. 고정 파일·판정은 ml/data/trials/descriptive_cap/(데이터 저장소), 원자료는
~/marklens-archive/descriptive-cap/.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path

ML_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = ML_ROOT.parent
for _root in (ML_ROOT, REPO_ROOT):
    if str(_root) not in sys.path:
        sys.path.insert(0, str(_root))

from scripts import coef_dec as cd  # noqa: E402
from scripts import retrain_dec as rd  # noqa: E402

TRIALS = ML_ROOT / "data" / "trials"
WORK = TRIALS / "descriptive_cap"
ARCHIVE = Path.home() / "marklens-archive" / "descriptive-cap"
EVAL = ARCHIVE / "eval"
FEATURES_DIR = cd.WORK  # §7-25 의 학습 특징(v1.4.14 규칙 = v1.4.15 의 규칙·LaBSE·3차 이미지)
SERVICE_MODEL = REPO_ROOT / "shared" / "model" / "risk_model_v1.4.15.json"
RULE_PATH = WORK / "rule.json"
HOLDOUT_RESULT = ARCHIVE / "holdout.json"
ITEM = "descriptive_cap"
PLANS = ("base", "C3")
EXIT_STOP = 3
EXIT_REFUSED = 4
GRADES = ("안전", "주의", "검토 권장", "위험")
COFFEE_CAFE = "기대 | 커피 + cafe"
# §7-25 의 C''(v1.4.14 기준으로 잰 값 — 나란히 적기만)
CPP_725 = {"①": "68.42%(182/266)", "②": "0.7308(위험 260·유사 190)", "③": "2·10·3·10",
           "설명적 이름 200(이름만·+업종)": "1.5%·1.5%", "덤프 1,023": "내림 116·오름 0",
           "내려간 인용상표(유사)": "Pet in garden ↔ 펫가든 3·B THE BLUE COFFEE ↔ SFG블루커피"}

RULE = {
    "목적": ("한계 정리 M-1(설명적 이름의 헛경고)을 한 번 더 — §7-25 의 C'' 가 ① 에 0.5%p 모자랐던 "
             "까닭(심결 유사 4쌍)을 본 뒤 §7-25 가 다음 안으로 적은 C''' 를 서비스 v1.4.15 "
             "기준으로 "
             "잰다. 실패한 4쌍을 본 뒤 만든 안이라 ① 에 맞춰진 면이 있다 — 처음 보는 데이터의 "
             "확인은 "
             "다음 M-30 에서."),
    "안": (
        "C''' = C''(~/marklens-archive/coef-dec/M1/ 의 engine.patch·descriptive_cap.py 를 v1.4.15 "
        "위에 그대로) + ③. 질의 이름에 요부가 없고 그 쌍에서도 질의 쪽에 요부가 없으면 이름 있는 "
        "판단의 "
        "등급을 주의까지로(업종 규칙 뒤, 이미지 판단·유명 상표 확인과 견주기 전 — C' 와 같은 "
        "자리), "
        "거의 같은 후보는 그대로: ① 이름 전체·문자 종류별 부분(한글 부분·영문 부분)의 모든 짝 "
        "가운데 "
        "통째 소리나 같은 문자끼리의 통째 철자가 0.8 이상 ② 후보의 붙여 쓴 꼴이 질의의 붙여 쓴 "
        "꼴을 "
        "품거나 후보의 통째 읽기가 질의의 통째 읽기를 품음(질의가 짧으면 — 한글 2음절 이하·영문과 "
        "숫자 "
        "3자 이하 — 아님) ③ 질의 이름에서 조각이 아닌 낱말(x3_pieces.is_piece_token 이 빼는 영어 "
        "기능어·숫자·영문 한 글자 — 낱말은 X1 정규화의 회사 형태·부가어를 빼기 전 낱말)을 뺀 꼴로 "
        "② 를 "
        "다시 봄(뺀 것이 없거나 뺀 꼴이 비거나 짧으면 보지 않음). 엔진 시험 항목 descriptive_cap"
        "(src.descriptive_cap), 측정은 MARKLENS_RULES_ITEMS = v1.4.14 의 항목 열아홉 + "
        "descriptive_cap. "
        "인용상표·분쟁 쌍은 model_leftovers_check.py cpairs 의 C''' 열(엔진과 같은 순서)."),
    "고정_전에_본_사실": (
        "③ 은 ② 를 그대로 다시 적용하므로 통째 읽기는 뺀 꼴의 붙여 쓴 꼴의 읽기(famous_check."
        "whole_readings)다 — 'blue coffee' 는 붙여 쓴 꼴 bluecoffee 가 '블루코피'로 읽혀 "
        "SFG블루커피"
        "(읽기 에스에프지블루커피)를 품지 않는다. 'pet garden' 은 '펫가든'으로 읽혀 펫가든을 "
        "품는다. 정의는 "
        "지시 그대로 둔다(낱말마다 읽어 잇는 것은 이 안 밖)."),
    "기준": (
        "서비스 v1.4.15(shared/model/risk_model_v1.4.15.json·엔진 규칙 v1.4.14)를 §7-25 와 같은 "
        "도구로 "
        "다시 잰 값(evaluate --plan base) — 학습 특징은 §7-25 의 것(ml/data/trials/coef_dec/ — "
        "v1.4.15 와 같은 규칙)."),
    "조건": {
        "①": "인용상표 266쌍 검토 권장 이상 비율 ≥ 기준 − 1%p(266쌍이 아니면 멈춤)",
        "②": "'위험' 정밀도(1·2차 분쟁 쌍 491, 가중 없음) ≥ 기준 − 0.01",
        "③": "지어낸 이름 대조군 200 × 네 방식의 검토 권장 이상 수가 방식마다 기준보다 많지 않음",
        "④": "시연 넷이 기준 등급보다 내려가지 않음 · 비앤비 + 숙박 = 위험",
        "⑤": ("참고 — 3차 확인용 AUC ≥ 기준 − 0.05(12월에 한 번 연 표본; C''' 는 위험도를 바꾸지 "
              "않아 기준과 같음 — 통과·미달만 적음)"),
    },
    "고르기": (
        "①–④ 를 모두 넘으면 넣는다 — 엔진 규칙 새 판 v1.4.16(v1.4.14 의 항목 열아홉 + "
        "descriptive_cap)"
        "과 계수 JSON risk_model_v1.4.16.json(v1.4.15 에서 판 이름·규칙 설명만), 되돌리기 "
        "MARKLENS_RULES=v1.4.14(→ v1.4.15). 하나라도 미달이면 넣지 않고 엔진 구현을 되돌려 패치로 "
        "보관한다 — 다른 변형을 더 만들지 않는다."),
    "보고만": (
        "설명적 이름 200 의 검토 권장 이상(이름만·+업종), 응답 덤프 1,023 에서 전체 등급이 "
        "내려간·오른 "
        "응답 수와 예, '커피 + cafe'(기대 예시 — v1.4.15 에서 관념 단독 규칙으로 검토 권장), "
        "1·2·3차 "
        "분쟁 쌍에서 내려간 유사 쌍 목록 — §7-25 의 C'' 값과 나란히."),
}


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _write(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def _load(path: Path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def rule_sha256() -> str:
    text = json.dumps({"RULE": RULE, "PLANS": PLANS, "CPP_725": CPP_725}, ensure_ascii=False,
                      sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def frozen_inputs() -> dict[str, Path]:
    scripts = ML_ROOT / "scripts"
    return {
        "학습_특징": FEATURES_DIR / "pairs_features.csv",
        "쉬운_음성": FEATURES_DIR / "pairs_features_easy.csv",
        "3차_확인용(해시만)": FEATURES_DIR / "pairs_features_holdout3.csv",
        "labels": rd.LABELS, "대조군": cd.CONTROL, "v1.4.15": SERVICE_MODEL,
        **{f"스크립트:{name}": scripts / f"{name}.py" for name in (
            "model_leftovers_check", "x3_labse_check", "name_words_check", "coef_dec",
            "descriptive_cap_check")},
        "엔진:descriptive_cap": ML_ROOT / "src" / "descriptive_cap.py",
        "엔진:rules": ML_ROOT / "src" / "rules.py",
        "엔진:multi_search": REPO_ROOT / "backend" / "src" / "core" / "multi_search.py",
        "엔진:risk_model": ML_ROOT / "src" / "model" / "risk_model.py",
    }


def _sha(path: Path) -> str:
    return rd.file_sha256(path) if path.exists() else "(없음)"


def command_freeze(args) -> int:
    if RULE_PATH.exists() and not args.force:
        print(f"거절: {RULE_PATH} 가 있습니다", file=sys.stderr)
        return EXIT_REFUSED
    payload = {"시각": _now(), "설정_sha256": rule_sha256(), "RULE": RULE, "PLANS": PLANS,
               "CPP_725": CPP_725,
               "입력_sha256": {name: _sha(path) for name, path in frozen_inputs().items()}}
    _write(RULE_PATH, payload)
    _write(ARCHIVE / "rule.json", payload)
    print(json.dumps({"설정_sha256": payload["설정_sha256"], "파일": str(RULE_PATH)},
                     ensure_ascii=False))
    return 0


def check_frozen() -> dict | None:
    """고정본과 설정·데이터 입력이 같은가(스크립트·엔진이 바뀌었으면 적어 두기만 — 넣지 않아
    되돌린 뒤에도 판정을 다시 볼 수 있게)."""
    frozen = _load(RULE_PATH)
    if frozen is None:
        print("거절: 먼저 freeze", file=sys.stderr)
        return None
    if frozen["설정_sha256"] != rule_sha256():
        print("거절: 설정이 고정본과 다릅니다", file=sys.stderr)
        return None
    now = {name: _sha(path) for name, path in frozen_inputs().items()}
    differ = [name for name, value in frozen["입력_sha256"].items() if now.get(name) != value]
    data = [name for name in differ if not name.startswith(("스크립트:", "엔진:"))]
    if data:
        print(f"거절: 입력이 고정본과 다릅니다 — {data}", file=sys.stderr)
        return None
    return {**frozen, "바뀐_스크립트": differ}


def plan_env(plan: str) -> dict:
    from src import rules

    env = {"MARKLENS_RISK_MODEL": str(SERVICE_MODEL)}
    if plan == "C3":
        env["MARKLENS_RULES_ITEMS"] = ",".join((*rules.MODE_ITEMS["v1.4.14"], ITEM))
    return env


def cpairs_to_pairs(column: str = "C'''") -> dict:
    """cpairs 의 C''' 열을 pairs 와 같은 꼴로(cd.measured 가 읽음) — K 열이 기준의 pairs 등급과
    같은지(엔진 식 대조)도 센다."""
    data = json.loads((EVAL / "C3_cpairs.json").read_text(encoding="utf-8"))
    base = _load(EVAL / "base_pairs.json")
    cited = [{**{k: row.get(k) for k in ("심판번호", "쌍키", "라벨", "이름A", "이름B")},
              "등급": row[column], "K": row["K"]} for row in data["인용상표"]]
    disputes = [{**{k: row.get(k) for k in ("심판번호", "쌍키", "유사", "가중", "기준용")},
                 "등급": row[column], "K": row["K"]} for row in data["분쟁_쌍"]]
    check = None
    if base:
        check = {"인용상표_K_다름": sum(a["등급"] != b["K"] for a, b in
                                    zip(base["인용상표"], cited)),
                 "분쟁_쌍_K_다름": sum(a["등급"] != b["K"] for a, b in
                                   zip(base["분쟁_쌍"], disputes)),
                 "수": [len(base["인용상표"]), len(cited), len(base["분쟁_쌍"]),
                       len(disputes)]}
    _write(EVAL / "C3_pairs.json", {"meta": {"출처": f"C3_cpairs.json 의 {column} 열",
                                             "모델": data.get("모델"), "K_대조": check},
                                    "인용상표": cited, "분쟁_쌍": disputes})
    return check or {}


def command_evaluate(args) -> int:
    if check_frozen() is None:
        return EXIT_REFUSED
    plan = args.plan
    py, scripts = sys.executable, ML_ROOT / "scripts"
    env = plan_env(plan)
    parts = args.parts.split(",")
    codes: dict = {}
    if "pairs" in parts:
        if plan == "C3":
            codes["cpairs"] = cd._run([py, str(scripts / "model_leftovers_check.py"), "cpairs",  # noqa: SLF001
                                       "--features", str(FEATURES_DIR), "--label", plan,
                                       "--out", str(EVAL)], REPO_ROOT,
                                      EVAL / f"{plan}_cpairs.log", env)
            if codes["cpairs"] == 0:
                codes["K_대조"] = cpairs_to_pairs()
        else:
            codes["pairs"] = cd._run([py, str(scripts / "model_leftovers_check.py"), "pairs",  # noqa: SLF001
                                      "--features", str(FEATURES_DIR), "--label", plan,
                                      "--out", str(EVAL)], REPO_ROOT,
                                     EVAL / f"{plan}_pairs.log", env)
    if "capture" in parts:
        codes["capture"] = cd._run([py, str(scripts / "x3_labse_check.py"), "capture", "--label",  # noqa: SLF001
                                    plan, "--parts", "scenarios,control,bundles", "--out",
                                    str(EVAL)], REPO_ROOT, EVAL / f"{plan}_capture.log", env)
    if "expect" in parts:
        codes["expect"] = cd._run([py, str(scripts / "model_leftovers_check.py"), "expect",  # noqa: SLF001
                                   "--label", plan, "--out", str(EVAL)], REPO_ROOT,
                                  EVAL / f"{plan}_expect.log", env)
    if "dump" in parts:
        codes["dump"] = cd._run([py, str(scripts / "name_words_check.py"), "dump", "--root",  # noqa: SLF001
                                 str(REPO_ROOT), "--out", str(EVAL / f"nw_dump_{plan}.json.gz")],
                                REPO_ROOT, EVAL / f"{plan}_dump.log", env)
    print(json.dumps({"안": plan, "환경": env, "종료_코드": codes}, ensure_ascii=False))
    failed = [k for k, v in codes.items() if isinstance(v, int) and v != 0]
    return EXIT_STOP if failed else 0


def command_holdout(args) -> int:
    from scripts import train_risk_model_v14 as t4

    frozen = check_frozen()
    if frozen is None:
        return EXIT_REFUSED
    dataset = t4.load_dataset(FEATURES_DIR / "pairs_features_holdout3.csv", None)
    model = json.loads(SERVICE_MODEL.read_text(encoding="utf-8"))
    keys = rd.split_keys()
    scores = rd.holdout_scores(model, dataset.rows)
    prob = [row["p"] for row in scores["행별"]]
    y = [1.0 if row["최종라벨"] == "유사" else 0.0 for row in dataset.rows]
    groups = [keys.get(rd.row_key(row), row["심판번호"]) for row in dataset.rows]
    entry = {**{k: v for k, v in scores.items() if k != "행별"},
             "구간": rd.cluster_auc(prob, y, groups, rounds=2000, seed=0)}
    payload = {"시각": _now(), "주의": "12월(§7-22)에 한 번 연 표본 — 참고 조건. C''' 는 위험도를 "
                                     "바꾸지 않는 등급 규칙이라 두 안이 같다",
               "안": {"base": entry, "C3": entry}}
    _write(HOLDOUT_RESULT, payload)
    _write(WORK / "holdout.json", payload)
    print(json.dumps({"AUC": entry["AUC"], "구간": entry["구간"]["ci95"]}, ensure_ascii=False))
    return 0


def _dump(plan: str) -> dict:
    with gzip.open(EVAL / f"nw_dump_{plan}.json.gz", "rt", encoding="utf-8") as handle:
        return json.load(handle)["응답"]


def dump_changes() -> dict:
    base, new = _dump("base"), _dump("C3")
    up, down, changed = [], [], 0
    for key, before in base.items():
        after = new.get(key)
        if json.dumps(before, sort_keys=True) != json.dumps(after, sort_keys=True):
            changed += 1
        a, b = before["overall"]["grade"], after["overall"]["grade"]
        if GRADES.index(b) > GRADES.index(a):
            up.append({"질의": key, "등급": [a, b]})
        elif GRADES.index(b) < GRADES.index(a):
            down.append({"질의": key, "등급": [a, b]})
    groups = {}
    for item in down:
        group = item["질의"].split(" | ")[0]
        groups[group] = groups.get(group, 0) + 1
    coffee = {"base": (base.get(COFFEE_CAFE) or {}).get("overall", {}).get("grade"),
              "C3": (new.get(COFFEE_CAFE) or {}).get("overall", {}).get("grade")}
    return {"바뀐_응답": changed, "전체_등급_내림": len(down), "전체_등급_오름": len(up),
            "내림_묶음별": groups, "내림_예(앞 15)": down[:15], "오름": up,
            "커피 + cafe": coffee}


def lowered_similar() -> dict:
    """cpairs 의 분쟁 쌍·인용상표 가운데 K(지금) → C''' 로 등급이 내려간 유사 쌍."""
    data = json.loads((EVAL / "C3_cpairs.json").read_text(encoding="utf-8"))
    third = rd.round3_ids()

    def down(row, column):
        return GRADES.index(row[column]) < GRADES.index(row["K"])

    out = {}
    for column in ("C''", "C'''"):
        disputes = [{"심판번호": r["심판번호"], "회차": "3" if r["심판번호"] in third else "1·2",
                     "이름A": r.get("이름A"), "이름B": r.get("이름B"),
                     "등급": [r["K"], r[column]]}
                    for r in data["분쟁_쌍"] if r["유사"] == 1 and down(r, column)]
        cited = [{"심판번호": r["심판번호"], "이름A": r.get("이름A"), "이름B": r.get("이름B"),
                  "라벨": r.get("라벨"), "등급": [r["K"], r[column]]}
                 for r in data["인용상표"] if down(r, column)]
        out[column] = {"분쟁_쌍_내려간_유사": disputes, "인용상표_내려간": cited,
                       "인용상표_검토_권장_이상": data["요약"][column]["인용상표_검토_권장_이상"]}
    return out


def command_judge(args) -> int:
    frozen = check_frozen()
    if frozen is None:
        return EXIT_REFUSED
    cd.EVAL, cd.HOLDOUT_RESULT = EVAL, HOLDOUT_RESULT
    base = cd.measured("base")
    for key in ("①", "②", "③", "④_시연"):
        if key not in base:
            print(f"거절: 기준의 {key} 가 없습니다(evaluate --plan base)", file=sys.stderr)
            return EXIT_REFUSED
    entry = cd.verdict("C3", base)
    payload = {"시각": _now(), "설정_sha256": frozen["설정_sha256"],
               "바뀐_스크립트": frozen["바뀐_스크립트"], "기준": base, "C3": entry,
               "통과": entry["①–④"], "고른_것": "C3 넣음" if entry["①–④"] else "넣지 않음",
               "보고만": {"설명적_이름": {"base": base.get("설명적_이름(보고만)"),
                                      "C3": entry["값"].get("설명적_이름(보고만)")},
                         "덤프": dump_changes(), "내려간_쌍": lowered_similar(),
                         "§7-25_C''": CPP_725,
                         "K_대조": (_load(EVAL / "C3_pairs.json") or {}).get("meta", {})
                         .get("K_대조")}}
    _write(ARCHIVE / "judge.json", payload)
    _write(WORK / "judge.json", payload)
    print(json.dumps({"통과": payload["통과"],
                      "조건": {k: entry[k] for k in ("①", "②", "③", "④", "⑤(참고)")},
                      "값": {k: entry["값"].get(k) for k in ("①", "②", "③", "④_시연",
                                                             "④_비앤비", "설명적_이름(보고만)")},
                      "기준": {k: base.get(k) for k in ("①", "②", "③")}},
                     ensure_ascii=False, indent=1))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    freeze = sub.add_parser("freeze")
    freeze.add_argument("--force", action="store_true")
    evaluate = sub.add_parser("evaluate")
    evaluate.add_argument("--plan", required=True, choices=PLANS)
    evaluate.add_argument("--parts", default="pairs,capture,expect,dump")
    sub.add_parser("holdout")
    sub.add_parser("judge")
    args = parser.parse_args(argv)
    return {"freeze": command_freeze, "evaluate": command_evaluate, "holdout": command_holdout,
            "judge": command_judge}[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
