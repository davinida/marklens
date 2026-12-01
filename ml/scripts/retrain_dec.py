"""12월 재학습(통합 모델 설계 §6-1·§7-22) — 1·2·3차 정답 데이터로 통합 모델을 다시 학습하고, 결과를
보기 전에 고정한 조건을 맞춘 안만 넣는다(맞춘 안이 없으면 v1.4.12 그대로).

    inputs    1절 — 학습 특징(pairs_features.py --weak-run-version 2 --x3-scorer labse 로 만든 것)을
              학습용(1·2차 + 3차 학습용)·3차 확인용으로 나누고, 바뀐 행과 까닭·3차에서 더해진 행·
              표시된 행·서비스 판정과 같은지를 보고(조건 없음)
    freeze    2절 — 학습 데이터·구조·등급 기준·안 넷·채택 조건·고르기를 파일로 적고 해시
              (있으면 거절)
    train     R0(여섯 계수 집합)·R3(관념 계수만)의 계수 — 등급 기준 전
    capture   지금 엔진(v1.4.12)으로 대조군 검색의 후보 입력을 남긴다(등급 기준 다시 매기기용)
    thresholds --plan R0|R3 — 등급 기준(이름 있는 공통 검토 권장 §7-6-2, 이름 없는 하한 §7-4-4,
              이름 없는 이미지+업종 §7-12) → 후보 JSON
    pairs·engine --plan … — 채택 조건 ①②(인용상표·분쟁 쌍)·③④(대조군·시연)를 v1.4.10–12 와 같은
              도구로(하위 프로세스, MARKLENS_RISK_MODEL)
    holdout   ⑤ — 3차 확인용을 한 번만 연다(고정 뒤·마지막)
    judge     안마다 조건 표와 고르기

KIPRIS 호출 0. 학습 특징·고정 파일·후보 JSON 은 ml/data/trials/retrain_dec/(데이터 저장소),
측정 원자료는 ~/marklens-archive/retrain-dec-20261201/.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

ML_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = ML_ROOT.parent
for _root in (ML_ROOT, REPO_ROOT):
    if str(_root) not in sys.path:
        sys.path.insert(0, str(_root))

TRIALS = ML_ROOT / "data" / "trials"
WORK = TRIALS / "retrain_dec"
ARCHIVE = Path.home() / "marklens-archive" / "retrain-dec-20261201"
FEATURES_ALL = WORK / "pairs_features_all.csv"  # pairs_features.py 의 출력 그대로(1·2·3차)
FEATURES = WORK / "pairs_features.csv"  # 학습 = 1·2차 + 3차 학습용
EASY = WORK / "pairs_features_easy.csv"
HOLDOUT = WORK / "pairs_features_holdout3.csv"  # 3차 확인용 — 고정 뒤 마지막에 한 번만
EXTRA = WORK / "pairs_features_round3_extra.csv"  # 분석용(학습 입력 아님)
STORED = TRIALS / "pairs_features.csv"  # 지금 학습 특징(597행, 2026-11-20)
STORED_EASY = TRIALS / "pairs_features_easy.csv"
LABELS = TRIALS / "labels.csv"
ROUND3_EXTRA = TRIALS / "round3_label_extra.csv"
AMENDED = TRIALS / "judgments" / "round3_amended_rows.csv"
SERVICE_MODEL = REPO_ROOT / "shared" / "model" / "risk_model_v1.4.12.json"
EXIT_STOP = 3
EXIT_REFUSED = 4

COMPARE_COLUMNS = (
    "최종라벨", "표장라벨", "판단축", "상표유형", "이름A", "이름B", "이름B_출처", "회차", "쌍키",
    "x1", "x2_text", "x2_fig", "x2_whole", "x3", "x4", "x1_d", "x2_text_d", "x3_d",
    "x2_text_v2", "x2_text_d_v2", "has_names", "has_pron_a", "has_pron_b", "has_meaning_a",
    "has_meaning_b", "has_spelling_a", "has_spelling_b", "has_goods", "has_image", "has_fig",
    "has_distinctive_part_a", "has_distinctive_part_b", "weak_a", "weak_b", "사진A", "사진B")
# x3_raw 는 분석용(게이트 없는 MiniLM 코사인)이라 견주지 않는다


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _write(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def file_sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_csv(path: Path) -> list[dict]:
    with Path(path).open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def write_csv(path: Path, rows: list[dict], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def row_key(row: dict) -> tuple[str, str]:
    return (str(row.get("심판번호") or ""), str(row.get("상대번호") or ""))


RULE_PATH = WORK / "rule.json"
GOODS_AUGMENTED = TRIALS / "goods_shortcut_easy_augmented.csv"  # §7-11 같은 업종 음성 449 포함
CONTROL = TRIALS / "named_search_thresholds_control.json"
FLOORS = {"x2_whole": 0.3487, "x4": 0.0252}  # v1.4.12 의 결합 하한 — 구조의 일부로 그대로
NEW_VERSION = "risk_model_v1.5"
PLANS = ("R0", "R1", "R2", "R3")
BASELINE = {"인용상표_검토_권장_이상": 0.6992, "위험_정밀도": 0.7376,
            "대조군": {"이름만": 0.020, "이름+업종": 0.060, "이름+이미지": 0.025,
                    "이름+이미지+업종": 0.060},
            "시연": {"크린토피야": "위험", "스타벅수": "검토 권장", "파리바게트": "위험",
                   "블루커피": "검토 권장"}}
RULE = {
    "목적": ("1·2·3차 정답 데이터로 통합 모델을 다시 학습하고(서비스 v1.4.12 의 판정으로 만든 학습 "
             "특징), 결과를 보기 전에 고정한 조건을 맞춘 안만 넣는다. 맞춘 안이 없으면 v1.4.12."),
    "학습_데이터": (
        "학습 특징 ml/data/trials/retrain_dec/pairs_features.csv = 1·2차 597행 + 3차 학습용 86행"
        "(유사·비유사; pairs_features.py --weak-run-version 2 --x3-scorer labse — 엔진 규칙 "
        "v1.4.12·"
        "유명 예외 낱말 registry·엔진 식별력 모델, 저장소의 식별력 통계 그대로; 3차 행은 이미지를 "
        "뽑지 않아 이미지 축 없음) + 쉬운 음성 700(같은 설정으로 --refresh-easy). 3차 확인용 "
        "21행은 "
        "pairs_features_holdout3.csv 에 따로 — 조건 ⑤ 를 잴 때 한 번만 연다(학습·기준·중간 확인에 "
        "쓰지 않음). round3_label_extra.csv 의 수집종류·관념 하위유형은 분석용(학습 입력 아님)."),
    "구조": (
        "지금 모델과 같다 — 결측 패턴별 계수 집합(이름 있는 base·x2_whole·x4·x2_whole+x4, 이름 "
        "없는 "
        "noname:x2_whole·noname:x2_whole+x4(곱하기 항 L — v1.4.5)), 항 목록은 v1.4.12 JSON 그대로, "
        "판례 사전분포(tr.PRIOR_MU, σ 1.0 — 곱하기 항 μ 0), 단조(tr.monotone_constraints), 이름 "
        "있는 "
        "패턴 사이 축 결합(하한 x2_whole 0.3487·x4 0.0252 = v1.4.12 값 그대로), 이름 없는 두 벌 "
        "사이 "
        "결합, 같은 이름(호칭·철자 1.0 을 더한 이름 있는 로짓 ≥ 이름 없는 로짓), 이름 없는 "
        "이미지+업종의 "
        "(a) 곱하기 항 ≥ 0·(b) 업종 0 → 이미지만 이하, 사건 단위 가중 w = min(1, 3/그 사건의 행 "
        "수), "
        "쉬운 음성 가중 0.5, 사진 규칙(사진이 낀 쌍의 이미지 축 관측 없음 — t4.load_dataset), "
        "패턴당 "
        "소수 클래스 ≥ 50. 규칙은 그대로: 도형 규칙 τ 0.9·단독 축 기준(호칭 0.98·철자 0.75·관념 "
        "0.8665)·logo_floor·weak_run 2·goods_cap·famous_check·엔진 규칙 v1.4.12·유명 예외 낱말 "
        "표시."),
    "안": {
        "R0": (
            "여섯 계수 집합을 모두 새 데이터로(관념 계수 포함). ① 이름 있는 4벌을 함께 적합 — "
            "제약은 "
            "단조 + 이름 있는 축 결합(t4.build_constraints 에서 이름 있는 것만; 이름 없는 블록은 "
            "고정 "
            "자리값) ② 이름 없는 2벌 — train_risk_model_v14_nameless 의 제약(단조·이름 없는 축 "
            "결합·"
            "같은 이름)으로 ①을 고정해 ③ noname:x2_whole+x4 를 goods_product.py 의 변형 L 구조"
            "(곱하기 항 x2_whole×x4·x2_whole×도형계×x4, 제약 (a)(b)(c)·같은 이름)로 ①②의 "
            "noname:x2_whole 을 고정해 다시 — 학습 행은 학습 특징 + 쉬운 음성 700 + 같은 업종 음성 "
            "449(goods_shortcut_easy_augmented.csv 에서 쉬운 음성에 없는 행 그대로 — 이미지·업종 "
            "축만 "
            "쓰임). 교차검증 5겹 × 3반복(tr.folds_for, 묶음 = 심판번호·쌍키, seed 0+반복). "
            "반올림은 "
            "그 스크립트들의 방식(이름 있는 t4.rounded_model_blocks, 이름 없는 "
            "t2.rounded_nameless·결합 "
            "위반은 하위 절편, L 은 goods_product.round_block·repair_intercept)."),
        "R1": ("R0 + 4-b 변형 L(named_goods_product.py 의 L): 이름 있는 x4·x2_whole+x4 를 그 "
               "스크립트의 "
               "절차대로 R0 위에서 다시(새 음성 700 — build_negatives, 이름 축은 학습 특징과 같은 "
               "설정; "
               "고정 집합 = R0 의 base·x2_whole·이름 없는 두 벌; 두 벌 기준 = R0 공통 기준에서 "
               "시작해 "
               "대조군 기준용 M_q 로 올리기만)"),
        "R2": "R0 + 4-b 변형 S(같은 스크립트의 S, 나머지는 R1 과 같음)",
        "R3": ("관념 계수만 새 데이터로 — 이름 있는 4벌마다 x3_diagnosis.fit_x3(offset = v1.4.12 "
               "의 그 "
               "블록 로짓, 관념 계수 μ 0.5·σ 1.0·하한 0, 행 = 그 블록 학습 행 전부 — 진단의 기준용 "
               "마스크는 쓰지 않음), 나머지 계수는 v1.4.12 그대로"),
    },
    "등급_기준": (
        "안마다 새 계수에 맞춰(v1.4.12 는 배포 값 그대로): ① 이름 있는 공통 기준 — 시작값은 R0 은 "
        "R0 OOF(심결+cross+db, 자기 패턴, 사건 가중)에 t4.grade_thresholds_weighted(v1.3 규칙: "
        "위험 "
        "가중 정밀도 ≥ 0.8·지지 30, 미달이면 검토 권장과 1.0 의 중간; 검토 권장 재현율 ≥ 0.9; 주의 "
        "= "
        "그 절반), R3 은 v1.4.12 의 주의·검토 권장·위험. 그 위에 §7-6-2 — 지어낸 이름 대조군 "
        "기준용 "
        "100 의 네 방식(이름만 base·이름+업종 x4·이름+이미지 x2_whole·이름+이미지+업종 x2_whole+x4)"
        "에서 질의마다 M_q = 무관한 후보(이미지 방식은 인용상표·같은 출원인을 뺀 후보, 이름 방식은 "
        "모든 후보 — named_search_thresholds 의 거르기) 중 그 집합으로 채점되는 후보의 그 안 "
        "위험도 "
        "최댓값(후보 입력은 지금 엔진 v1.4.12 검색에서 엔진이 쓴 것 그대로), 집합마다 "
        "fit_cut(10%), "
        "검토 권장 = max(시작값, 네 집합 값의 최댓값), 주의·위험은 시작값 ② 이름 없는 이미지만 "
        "하한 — "
        "§7-4-4(nameless_search_thresholds.py --model <①까지 넣은 안> --dry-run: 표본 A, 이름 알 "
        "때 "
        "등급과 비율 맞춤, 순서가 안 맞으면 그 안은 멈춤) ③ 이름 없는 이미지+업종 — "
        "§7-12(goods_product "
        "의 기준: ②의 이미지만 기준에서 시작, 대조군 표본 A 저유사 이미지 46 × 업종 세트 10 기준용 "
        "M_q 로 목표(검토 권장 10%·위험 2%)를 넘는 등급만 올림) ④ R1·R2 의 이름 있는 "
        "x4·x2_whole+x4 "
        "— named_goods_product 의 '기준'(R0 공통 기준에서 시작)."),
    "공통_채택_조건": {
        "①": ("인용상표 266쌍(표본 A) 검토 권장 이상 ≥ 69.92% − 1%p(= 68.92%) — "
              "model_leftovers_check.py pairs --features retrain_dec(MARKLENS_RISK_MODEL=안), "
              "266쌍이 "
              "아니면 멈춤"),
        "②": ("'위험' 정밀도(같은 출력의 분쟁 쌍 중 1·2차 행 — v1.4.10–12 와 같은 표본, 등급 위험 "
              "중 "
               "유사 비율, 가중 없음) ≥ 0.7376 − 0.01(= 0.7276). 3차 학습용을 더한 값·사건 가중 "
               "값은 "
               "보고만"),
        "③": ("지어낸 이름 대조군 200(기준용 + 확인용) × 네 방식의 전체 등급 검토 권장 이상 비율이 "
              "2.0·6.0·2.5·6.0% 보다 오르지 않음 — x3_labse_check.py capture --parts control(안)"),
        "④": ("시연 넷(크린토피야 위험·스타벅수 검토 권장·파리바게트 위험·블루커피 검토 권장 — "
              "x3_labse_check capture --parts scenarios 의 top_k 5 전체 등급)이 내려가지 않음, "
              "비앤비 + 숙박 = 위험(model_leftovers_check.py expect ②)"),
        "⑤": ("3차 확인용 AUC ≥ v1.4.12 의 같은 값 − 0.05 — pairs_features_holdout3.csv 의 "
              "유사·비유사 "
              "행을 행마다 rm.risk_score(t4.service_features(행), 모델).prob(자기 패턴)로, 가중 "
              "없는 "
              "AUC(같은 값 0.5). 이름도 이미지도 없어 매길 수 없는 행은 빼고 수를 적는다. 사건 "
              "가중 "
              "AUC 는 보고만. 고정 뒤 마지막에 한 번만(결과 파일이 있으면 거절)"),
    },
    "4-b_조건(R1·R2)": (
        "named_goods_product.py 의 RULE 채택_1–채택_7 그대로. 그 글의 '지금(v1.4.5)' = R0(그 위에 "
        "얹는 안 — 등급 기준 포함), '지금_재현' = 같은 절차로 R0 위에서 지금 구조를 다시 학습한 것"
        "(새 음성 없이), 시나리오 검산의 저장값 = 같은 실행 직전에 R0 엔진으로 잰 시나리오"),
    "고르기": (
        "공통 ①–⑤ 와(R1·R2 는) 4-b ①–⑦ 를 모두 넘으면 통과. R1·R2 가 둘 다 통과하면 표본 A "
        "인용상표 "
        "검토 권장 이상(공통 ①의 값)이 높은 쪽(같으면 R1), 하나만이면 그것. 둘 다 못 하면 R0, R0 "
        "도 "
        "못 하면 R3, 다 못 하면 v1.4.12 그대로. 넣는 안의 판 이름 risk_model_v1.5, 되돌리기 "
        "MARKLENS_RISK_MODEL=shared/model/risk_model_v1.4.12.json."),
    "멈춤": ("안의 학습이 수렴하지 않거나(KKT·여유) 반올림 뒤 결합 위반을 절편으로 못 고치거나 "
             "기준 "
             "순서가 맞지 않으면 그 안은 통과하지 못한 것으로 둔다(다른 안은 계속)."),
    "보고만": (
        "관념 — 새 관념 계수와 CI(R0 는 계수 부트스트랩 500 묶음, R3 은 fit_x3 부트스트랩 1000), "
        "관념 단독 기준 0.8665 의 3차 분쟁 쌍(학습용, 확인용은 ⑤ 뒤에 함께) 정밀도·지지 수, "
        "번역어·음역 "
        "3행의 관념 점수. C 재현율 — 1·2차 도형계(도형·결합-도형요부) 유사 쌍 중 판단축에 외관이 "
        "있고 "
        "두 이미지가 다 있는 쌍(사진 규칙 전 값)에서 이미지만 판단(이름 없는 이미지만 집합, "
        "도형계, "
        "도형 규칙 포함 등급)이 검토 권장 이상인 비율 — v1.4.12 와 고른 안, 쌍·사건 수. 도형 규칙 "
        "τ·이름 없는 입력의 위험 하한·업종 제약 (b)의 새 데이터 값. 넣는 안이 있으면 확인 검색 "
        "1,408"
        "(3차 기준용 묶음 608 + 대조군 200 × 4)의 오르내림과 시나리오 32 에서 바뀐 것."),
}


def rule_sha256() -> str:
    return hashlib.sha256(json.dumps({"RULE": RULE, "FLOORS": FLOORS, "BASELINE": BASELINE,
                                      "NEW_VERSION": NEW_VERSION}, ensure_ascii=False,
                                     sort_keys=True).encode("utf-8")).hexdigest()


def frozen_inputs() -> dict[str, Path]:
    scripts = ML_ROOT / "scripts"
    return {
        "학습_특징": FEATURES, "쉬운_음성": EASY, "3차_확인용(해시만)": HOLDOUT,
        "3차_분석용": EXTRA, "같은_업종_음성": GOODS_AUGMENTED, "labels": LABELS,
        "round3_label_extra": ROUND3_EXTRA, "대조군": CONTROL, "v1.4.12": SERVICE_MODEL,
        **{f"스크립트:{name}": scripts / f"{name}.py" for name in (
            "pairs_features", "train_risk_model", "train_risk_model_v14",
            "train_risk_model_v14_nameless", "goods_product", "named_goods_product",
            "x3_diagnosis", "x3_labse_check", "model_leftovers_check",
            "nameless_search_thresholds", "named_search_thresholds", "named_shared_threshold",
            "nameless_shared_threshold", "retrain_dec")},
        "엔진:risk_model": ML_ROOT / "src" / "model" / "risk_model.py",
        "엔진:multi_search": REPO_ROOT / "backend" / "src" / "core" / "multi_search.py",
    }


def command_freeze(args) -> int:
    if RULE_PATH.exists() and not args.force:
        print(f"거절: {RULE_PATH} 가 있습니다", file=sys.stderr)
        return EXIT_REFUSED
    payload = {"시각": _now(), "설정_sha256": rule_sha256(), "RULE": RULE, "FLOORS": FLOORS,
               "BASELINE": BASELINE, "NEW_VERSION": NEW_VERSION,
               "입력_sha256": {name: file_sha256(path) for name, path in frozen_inputs().items()}}
    _write(RULE_PATH, payload)
    _write(ARCHIVE / "rule.json", payload)
    print(json.dumps({"설정_sha256": payload["설정_sha256"], "파일": str(RULE_PATH)},
                     ensure_ascii=False))
    return 0


def check_frozen(*, allow_script_change: bool = True) -> dict | None:
    """고정본과 설정·데이터 입력이 같은지(스크립트는 바뀌었으면 적어 두기만 — 구현을 이어 쓴다)."""
    if not RULE_PATH.exists():
        print("거절: 먼저 freeze", file=sys.stderr)
        return None
    frozen = json.loads(RULE_PATH.read_text(encoding="utf-8"))
    if frozen["설정_sha256"] != rule_sha256():
        print("거절: 설정이 고정본과 다릅니다", file=sys.stderr)
        return None
    now = {name: file_sha256(path) for name, path in frozen_inputs().items()}
    differ = [name for name, value in frozen["입력_sha256"].items() if now.get(name) != value]
    data = [name for name in differ if not name.startswith(("스크립트:", "엔진:"))]
    if data or (differ and not allow_script_change):
        print(f"거절: 입력이 고정본과 다릅니다 — {differ}", file=sys.stderr)
        return None
    return {**frozen, "바뀐_스크립트": differ}


# ---- 3차 나누기 ---------------------------------------------------------------------------------

def round3_splits() -> dict[tuple[str, str], dict]:
    """labels.csv 의 3차 행 → {(심판번호, 상표B_번호): {나누기, 수집종류, 관념_하위유형}}(나누기는
    규칙 파일의 split — trials_round3.split_of(split_key))."""
    from backend.scripts import trials_round3 as r3

    extra = {(r["심판번호"], r["상표B_번호"]): r for r in read_csv(ROUND3_EXTRA)}
    out = {}
    for row in read_csv(LABELS):
        if (row.get("round") or "") != "3":
            continue
        key = (row["심판번호"], row.get("상표B_번호") or "")
        item = extra.get(key, {})
        out[key] = {"나누기": r3.split_of(r3.split_key(row)),
                    "수집종류": item.get("수집종류", ""),
                    "관념_하위유형": item.get("관념_하위유형_최종", "")}
    return out


def command_split(args) -> int:
    """pairs_features.py 출력(FEATURES 자리에 쓴 1·2·3차 전부)을 학습용·3차 확인용으로 나눈다 —
    확인용 행은 학습 파일에 남기지 않는다."""
    source = FEATURES_ALL if FEATURES_ALL.exists() else FEATURES
    rows = read_csv(source)
    fields = list(rows[0])
    splits = round3_splits()
    train, holdout, extra = [], [], []
    for row in rows:
        info = splits.get(row_key(row))
        if info is None:
            train.append(row)
            continue
        extra.append({"심판번호": row["심판번호"], "상대번호": row["상대번호"], **info})
        (holdout if info["나누기"] == "확인용" else train).append(row)
    if source == FEATURES:
        source.rename(FEATURES_ALL)
    write_csv(FEATURES, train, fields)
    write_csv(HOLDOUT, holdout, fields)
    write_csv(EXTRA, extra, ["심판번호", "상대번호", "나누기", "수집종류", "관념_하위유형"])
    print(json.dumps({"전체": len(rows), "학습": len(train), "3차_확인용": len(holdout),
                      "3차_행": len(extra)}, ensure_ascii=False))
    return 0


# ---- 1절 보고 ----------------------------------------------------------------------------------

def changed(before: dict[tuple, dict], after: dict[tuple, dict]) -> dict:
    """같은 열쇠의 행끼리 견준 열 — {바뀐 행 수, 열별 수, 행 목록(앞 40)}."""
    rows, columns = [], Counter()
    for key, old in before.items():
        new = after.get(key)
        if new is None:
            continue
        cols = [c for c in COMPARE_COLUMNS if (old.get(c) or "") != (new.get(c) or "")]
        if cols:
            rows.append({"열쇠": "·".join(key), "이름": f"{old.get('이름A')} ↔ {old.get('이름B')}",
                         "열": cols,
                         "값": {c: [old.get(c), new.get(c)] for c in cols
                               if c in ("x1_d", "x2_text_d", "x3_d", "weak_a", "weak_b",
                                        "has_distinctive_part_a", "has_distinctive_part_b",
                                        "최종라벨", "표장라벨", "이름B")}})
            columns.update(cols)
    return {"바뀐_행": len(rows), "열별": dict(columns.most_common()), "행": rows[:40],
            "없어진_행": sorted("·".join(k) for k in before if k not in after),
            "새_행": len([k for k in after if k not in before])}


def keyed(rows: list[dict]) -> dict[tuple, dict]:
    return {row_key(row): row for row in rows}


def easy_goods(easy_rows: list[dict], trial_rows: list[dict]) -> dict[tuple, frozenset]:
    """쉬운 음성 쌍의 업종 — pairs_features 가 그 쌍의 이름 축을 잴 때 쓴 것(easy_pair_goods)."""
    from scripts import pairs_features as pf

    label_rows = pf.read_csv(pf.DEFAULT_LABELS)
    db_records = pf.read_db_records(pf.DEFAULT_METADATA)
    pairs = pf.easy_pair_goods(easy_rows, trial_rows, label_rows, db_records)
    return {row_key(row): (a or frozenset()) | (b or frozenset())
            for row, (a, b) in zip(easy_rows, pairs)}


def service_equivalence(rows: list[dict], goods_of: dict[tuple, frozenset]) -> dict:
    """학습 특징의 이름 축이 서비스 채점(compute_pair_axes — 엔진 규칙 v1.4.12, LaBSE 관념, 결합
    규칙 2, 엔진의 식별력 모델)과 같은가 — 이름이 있는 행 모두."""
    from src import rules
    from src.axes import distinctiveness as dx
    from src.axes.pair_axes import compute_pair_axes

    from backend.src.core import config as service_config

    distinct = dx.load_distinctiveness(engine=True)
    labels = {(r["심판번호"], r.get("상표B_번호") or ""): r for r in read_csv(LABELS)}
    diffs, checked = [], 0
    for row in rows:
        if not (row.get("이름A") and row.get("이름B")):
            continue
        if row.get("pair_source") == "trial":
            label = labels.get(row_key(row), {})
            goods = [c.strip() for f in ("goods_codes_this", "goods_codes_prior")
                     for c in (label.get(f) or "").split(";") if c.strip()]
        else:
            goods = sorted(goods_of.get(row_key(row), frozenset()))
        axes = compute_pair_axes(row["이름A"], row["이름B"], model=distinct,
                                 goods_a=goods or None, weak_run_version=2,
                                 x3_scorer=service_config.X3_SCORER)
        checked += 1
        expect = {"x1_d": axes.x1_raw, "x2_text_d": axes.x2_text_raw,
                  "has_distinctive_part_a": int(axes.has_distinctive_a),
                  "has_distinctive_part_b": int(axes.has_distinctive_b)}
        if axes.has_meaning_both:
            expect["x3_d"] = axes.x3_raw
        bad = {}
        for column, value in expect.items():
            stored = row.get(column)
            if column.startswith("has_"):
                if str(stored) != str(value):
                    bad[column] = [stored, value]
            elif stored in ("", None) or abs(float(stored) - float(value)) > 5e-5:
                bad[column] = [stored, round(float(value), 4)]
        if bad:
            diffs.append({"열쇠": "·".join(row_key(row)), "다름": bad})
    return {"견준_행": checked, "다른_행": len(diffs), "목록": diffs[:20],
            "엔진_규칙": rules.rules_mode(), "관념": service_config.X3_SCORER,
            "유명_예외_낱말": dx.famous_tokens_mode(None), "결합_규칙": 2}


def command_inputs(args) -> int:
    variants = {name: Path(path) for name, path in
                (item.split("=", 1) for item in (args.variant or []))}
    old = keyed(read_csv(STORED))
    old_easy = keyed(read_csv(STORED_EASY))
    full = keyed(read_csv(FEATURES_ALL))
    easy = keyed(read_csv(EASY))
    chain = [("저장(2026-11-20)", old, old_easy)]
    for name, folder in variants.items():
        chain.append((name, keyed(read_csv(folder / "pairs_features.csv")),
                      keyed(read_csv(folder / "pairs_features_easy.csv"))))
    chain.append(("재학습 입력", full, easy))
    payload: dict = {"시각": _now(), "단계": {}}
    for (name_a, rows_a, easy_a), (name_b, rows_b, easy_b) in zip(chain, chain[1:]):
        payload["단계"][f"{name_a} → {name_b}"] = {
            "분쟁_쌍(1·2차)": changed({k: v for k, v in rows_a.items() if k in old},
                                   {k: v for k, v in rows_b.items() if k in old}),
            "쉬운_음성": changed(easy_a, easy_b)}
    payload["저장 → 재학습 입력"] = {"분쟁_쌍(1·2차)": changed(old, full),
                               "쉬운_음성": changed(old_easy, easy)}
    if args.whatif:
        folder = Path(args.whatif)
        payload["다시_만든_식별력_통계(보고만)"] = {
            "분쟁_쌍": changed(full, keyed(read_csv(folder / "pairs_features.csv"))),
            "쉬운_음성": changed(easy, keyed(read_csv(folder / "pairs_features_easy.csv")))}
    splits = round3_splits()
    third = [row for key, row in full.items() if key in splits]
    payload["3차"] = {
        "행": len(third),
        "나누기·라벨": dict(Counter(f"{splits[row_key(r)]['나누기']}·{r['최종라벨']}"
                                for r in third)),
        "수집종류": dict(Counter(splits[row_key(r)]["수집종류"] for r in third)),
        "이름_축_있음": sum(1 for r in third if r.get("x1_d")),
        "x4_있음": sum(1 for r in third if r.get("x4")),
        "이미지_있음": sum(1 for r in third if r.get("x2_whole")),
        "관념_양쪽(has_meaning)": sum(1 for r in third if r.get("has_meaning_a") == "1"
                                    and r.get("has_meaning_b") == "1"),
        "상표유형": dict(Counter(r.get("상표유형") or "(빔)" for r in third)),
        "회차": dict(Counter(r.get("회차") or "(빔)" for r in third)),
    }
    amended = read_csv(AMENDED)
    payload["표시된_행(보정으로 상품 비유사)"] = [
        {"열쇠": f"{a['심판번호']}·{a['상표B_번호']}",
         "나누기": splits.get((a["심판번호"], a["상표B_번호"]), {}).get("나누기"),
         "최종라벨": full.get((a["심판번호"], a["상표B_번호"]), {}).get("최종라벨"),
         "표장라벨": full.get((a["심판번호"], a["상표B_번호"]), {}).get("표장라벨"),
         "판단축": full.get((a["심판번호"], a["상표B_번호"]), {}).get("판단축"),
         "x4": full.get((a["심판번호"], a["상표B_번호"]), {}).get("x4"),
         "이름_축": bool(full.get((a["심판번호"], a["상표B_번호"]), {}).get("x1_d"))}
        for a in amended]
    payload["서비스와_같은가"] = service_equivalence(
        list(full.values()) + list(easy.values()),
        easy_goods(list(easy.values()), list(full.values())))
    report = json.loads((WORK / "pairs_features_report.json").read_text(encoding="utf-8"))
    payload["특징_보고"] = {k: report.get(k) for k in ("x3_모델", "식별력_결합_규칙", "식별력")}
    _write(ARCHIVE / "inputs.json", payload)
    _write(WORK / "inputs.json", payload)
    short = {"단계": {k: {kk: vv["바뀐_행"] for kk, vv in v.items()}
                    for k, v in payload["단계"].items()},
             "저장 → 재학습 입력": {k: v["바뀐_행"]
                               for k, v in payload["저장 → 재학습 입력"].items()},
             "3차": payload["3차"],
             "서비스와_같은가": {k: v for k, v in payload["서비스와_같은가"].items()
                          if k != "목록"}}
    if args.whatif:
        short["다시_만든_식별력_통계"] = {k: v["바뀐_행"] for k, v in
                                   payload["다시_만든_식별력_통계(보고만)"].items()}
    print(json.dumps(short, ensure_ascii=False, indent=1))
    return 0


# ---- 학습(R0·R3) -------------------------------------------------------------------------------

GOODS_EASY = WORK / "easy_goods_augmented.csv"  # 쉬운 음성 700 + 같은 업종 음성 449(R0 ③)
SEED = 0
R0_BOOTSTRAP = 500
R3_BOOTSTRAP = 1000


def _r(value, digits: int = 4):
    return None if value is None else round(float(value), digits)


def service_model() -> dict:
    from src.model import risk_model as rm

    return rm.validate_model(json.loads(SERVICE_MODEL.read_text(encoding="utf-8")))


def write_goods_easy() -> dict:
    """쉬운 음성 700(다시 계산한 것) + goods_shortcut_easy_augmented.csv 의 쉬운 음성 밖 행
    그대로."""
    easy = read_csv(EASY)
    fields = list(easy[0])
    names = {row["심판번호"] for row in easy}
    extra = [row for row in read_csv(GOODS_AUGMENTED) if row["심판번호"] not in names]
    write_csv(GOODS_EASY, easy + [{f: row.get(f, "") for f in fields} for row in extra], fields)
    return {"쉬운_음성": len(easy), "같은_업종_음성": len(extra),
            "출처": dict(Counter(row["pair_source"] for row in extra))}


def named_only(constraints: list) -> list:
    from src.model import risk_model as rm

    return [c for c in constraints if c.kind in ("단조", "결합(축)")
            and not c.label.startswith(rm.NAMELESS_PREFIX)]


def dummy_nameless(design) -> dict:
    import numpy as np

    return {block: (np.zeros(len(design.names[block])), -5.0)
            for block in design.ids if block.startswith("noname:")}


def fixed_from(design, model: dict, blocks: tuple[str, ...]) -> dict:
    """그 모델의 블록 값을 설계의 항 순서로(이름 없는 블록은 'noname:' 키)."""
    import numpy as np
    from src.model import risk_model as rm

    out = {}
    for block in blocks:
        if block.startswith(rm.NAMELESS_PREFIX):
            entry = model[rm.NAMELESS_KEY][block[len(rm.NAMELESS_PREFIX):]]
        else:
            entry = model["patterns"][block]
        names = design.names[block]
        if list(entry["features"]) != list(names):
            raise ValueError(f"{block} 의 항이 설계와 다릅니다")
        out[block] = (np.asarray([float(entry["coefficients"][n]) for n in names]),
                      float(entry["intercept"]))
    return out


def stage_named(rows: list[dict]) -> dict:
    """R0 ① — 이름 있는 4벌을 함께(단조 + 이름 있는 축 결합), OOF 5겹 × 3반복."""
    import numpy as np
    from scipy.special import expit

    from scripts import train_risk_model as tr
    from scripts import train_risk_model_v14 as t4

    a = t4.arrays(rows)
    keys, choice = t4.choose_nameless_keys(rows, a, tr.MIN_PATTERN_MINORITY)
    design = t4.Design(rows, structure="v1.4", nameless_keys=keys)
    constraints = named_only(t4.build_constraints(design, FLOORS, {}))
    dummy = dummy_nameless(design)
    oof = np.zeros(a["y"].size)
    hits = np.zeros(a["y"].size)
    success, slack = [], []
    for repeat in range(t4.REPEATS):
        for train, test in tr.folds_for(a["y"], a["groups"], folds=t4.FOLDS, seed=SEED + repeat):
            fit = t4.fit_joint(design, a["y"], a["fit_weight"], train, constraints, fixed=dummy)
            success.append(fit.success)
            slack.append(fit.min_slack)
            for block in design.named_keys:
                index = test[design.own[test] == block]
                if index.size:
                    oof[index] += expit(design.logit(fit.blocks, block, index))
                    hits[index] += 1
    named_rows = np.isin(design.own, list(design.named_keys))
    oof = np.where(hits > 0, oof / np.maximum(hits, 1), np.nan)
    final = t4.fit_joint(design, a["y"], a["fit_weight"], np.arange(len(rows)), constraints,
                         fixed=dummy)
    return {"arrays": a, "design": design, "constraints": constraints, "final": final,
            "oof": oof, "named_rows": named_rows, "nameless_choice": choice,
            "optimizer": {"solver": final.solver, "success": bool(final.success),
                          "kkt_residual": _r(final.kkt_residual, 9),
                          "min_slack": _r(final.min_slack, 9), "cv_겹": len(success),
                          "cv_수렴_실패": int(len(success) - sum(success)),
                          "cv_최소_여유": _r(min(slack), 9) if slack else None},
            "제약": dict(Counter(c.kind for c in constraints))}


def named_bootstrap(stage: dict, rounds: int) -> dict:
    """R0 ① 계수 부트스트랩 — 심결 묶음 복원추출(쉬운 음성 고정), 보고용 CI."""
    import numpy as np

    from scripts import train_risk_model_v14 as t4

    a, design = stage["arrays"], stage["design"]
    rng = np.random.default_rng(SEED)
    by_group: dict[str, list[int]] = {}
    for index in np.flatnonzero(~a["easy"]):
        by_group.setdefault(a["groups"][index], []).append(index)
    keys = list(by_group)
    easy_index = np.flatnonzero(a["easy"])
    dummy = dummy_nameless(design)
    samples = {block: [] for block in design.named_keys}
    failures = 0
    for _ in range(rounds):
        chosen = rng.choice(len(keys), len(keys), replace=True)
        index = np.concatenate([np.asarray(by_group[keys[i]]) for i in chosen] + [easy_index])
        fit = t4.fit_joint(design, a["y"], a["fit_weight"], index, stage["constraints"],
                           fixed=dummy)
        failures += int(not fit.success)
        for block in design.named_keys:
            samples[block].append(np.append(fit.blocks[block][0], fit.blocks[block][1]))
    out = {"rounds": rounds, "수렴_실패": failures, "블록": {}}
    for block in design.named_keys:
        matrix = np.asarray(samples[block])
        names = list(design.names[block]) + ["intercept"]
        out["블록"][block] = {name: {"평균": _r(matrix[:, i].mean()),
                                    "ci95": [_r(np.percentile(matrix[:, i], 2.5)),
                                             _r(np.percentile(matrix[:, i], 97.5))]}
                             for i, name in enumerate(names)}
    return out


def stage_nameless(rows: list[dict], named_model: dict) -> dict:
    """R0 ② — 이름 없는 2벌(train_risk_model_v14_nameless 의 제약), 이름 있는 4벌은 ①의 반올림
    값으로 고정."""
    from scripts import train_risk_model as tr
    from scripts import train_risk_model_v14 as t4
    from scripts import train_risk_model_v14_nameless as t2

    a = t4.arrays(rows)
    keys, choice = t4.choose_nameless_keys(rows, a, tr.MIN_PATTERN_MINORITY)
    design = t4.Design(rows, structure="v1.4", nameless_keys=keys)
    fixed = t2.fixed_named(design, named_model)
    constraints = t2.build_constraints(design, FLOORS)
    cv = t2.cv_nameless(design, a, constraints, fixed, folds=t4.FOLDS, repeats=t4.REPEATS,
                        seed=SEED)
    final = t2.fit(design, a, __import__("numpy").arange(len(rows)), constraints, fixed)
    return {"arrays": a, "design": design, "constraints": constraints, "cv": cv,
            "final": final, "nameless_choice": choice,
            "optimizer": {"solver": final.solver, "success": bool(final.success),
                          "kkt_residual": _r(final.kkt_residual, 9),
                          "min_slack": _r(final.min_slack, 9),
                          "cv_수렴_실패": cv["수렴_실패"], "cv_최소_여유": cv["최소_여유"]},
            "제약": dict(Counter(c.kind for c in constraints))}


def stage_product(model: dict) -> dict:
    """R0 ③ — 이름 없는 이미지+업종에 곱하기 항 L(goods_product.py 의 구조·제약·반올림)."""
    import numpy as np

    from scripts import goods_product as gp
    from scripts import train_risk_model as tr
    from scripts import train_risk_model_v14 as t4

    dataset = t4.load_dataset(FEATURES, GOODS_EASY)
    rows = dataset.rows
    a = t4.arrays(rows)
    keys, choice = t4.choose_nameless_keys(rows, a, tr.MIN_PATTERN_MINORITY)
    if tuple(keys) != tuple(t4.NAMELESS_KEYS):
        raise ValueError(f"이름 없는 집합 구성이 다릅니다: {choice}")
    products = gp.product_names("L")
    design = t4.Design(rows, structure="v1.4", nameless_keys=keys)
    design, figure = gp.extend_design(design, rows, products)
    fixed = fixed_from(design, model, (*design.named_keys, gp.X))
    constraints = gp.constraints_for(design, products)
    cv = gp.cv_block(design, a, constraints, fixed, products, figure, folds=t4.FOLDS,
                     repeats=t4.REPEATS, seed=SEED)
    final = gp.fit_block(design, a, np.arange(len(rows)), constraints, fixed, products)
    entry = gp.round_block(design.names[gp.XG], *final.blocks[gp.XG])
    out, repair = gp.repair_intercept(gp.with_block(model, entry))
    counts = t4.block_counts(design, a["y"], a["fit_weight"], a["easy"])[gp.XG]
    return {"model": out, "repair": repair, "cv": cv, "arrays": a, "design": design,
            "counts": counts, "제약": dict(Counter(c.kind for c in constraints)),
            "데이터": dataset.summary.get("쉬운_음성"),
            "optimizer": {"solver": final.solver, "success": bool(final.success),
                          "kkt_residual": _r(final.kkt_residual, 9),
                          "min_slack": _r(final.min_slack, 9),
                          "cv_수렴_실패": cv["수렴_실패"], "cv_최소_여유": cv["최소_여유"]}}


def with_named(base: dict, named: dict, *, version: str, plan: str) -> dict:
    """base 의 이름 있는 4벌을 named 로(최상위 기준 패턴 사본 포함)."""
    import copy

    out = copy.deepcopy(base)
    for key, entry in named.items():
        block = out["patterns"][key]
        block["features"] = list(entry["features"])
        block["coefficients"] = dict(entry["coefficients"])
        block["intercept"] = float(entry["intercept"])
    reference = out["patterns"][out["reference_pattern"]]
    out["features"] = list(reference["features"])
    out["coefficients"] = dict(reference["coefficients"])
    out["intercept"] = float(reference["intercept"])
    out["version"] = version
    out.setdefault("meta", {})["retrain_dec"] = {"plan": plan, "derived_from": base["version"]}
    return out


def nameless_rounded(design, blocks: dict, model: dict) -> dict:
    """R0 ② 반올림 — t2.rounded_nameless + 결합 위반은 하위(이름 없는) 절편을 내림(t2.build_model
    과 같은 방식)."""
    import copy

    from src.model import risk_model as rm

    from scripts import train_risk_model as tr
    from scripts import train_risk_model_v14_nameless as t2

    out = copy.deepcopy(model)
    nameless = t2.rounded_nameless(design, blocks)
    for key, entry in nameless.items():
        old = out[rm.NAMELESS_KEY][key]
        old.update({k: entry[k] for k in ("features", "coefficients", "intercept")})
    steps = 0
    for _ in range(10_000):
        violations = rm._nameless_coupling_violations(out, tr.COUPLING_TOLERANCE)  # noqa: SLF001
        if not violations:
            break
        key = violations[0].split(" → ")[0][len(rm.NAMELESS_PREFIX):]
        out[rm.NAMELESS_KEY][key]["intercept"] = round(
            out[rm.NAMELESS_KEY][key]["intercept"] - 1e-4, 4)
        steps += 1
    return out, steps


def oof_auc(prob, y, weights, mask) -> dict:
    import numpy as np

    from scripts import train_risk_model_v14 as t4

    keep = mask & ~np.isnan(prob)
    return {"행": int(keep.sum()), "AUC": _r(t4.weighted_auc(prob[keep], y[keep],
                                                             np.ones(int(keep.sum())))),
            "AUC(사건 가중)": _r(t4.weighted_auc(prob[keep], y[keep], weights[keep]))}


def train_r0() -> tuple[dict, dict]:
    import numpy as np
    from src.model import risk_model as rm

    from scripts import train_risk_model_v14 as t4

    base = service_model()
    report: dict = {"쉬운_음성_합본": write_goods_easy()}
    dataset = t4.load_dataset(FEATURES, EASY)
    rows = dataset.rows
    report["데이터"] = dataset.summary
    # ① 이름 있는 4벌
    stage = stage_named(rows)
    design, a = stage["design"], stage["arrays"]
    for key in design.named_keys:
        if list(design.names[key]) != list(base["patterns"][key]["features"]):
            raise ValueError(f"{key} 의 항이 v1.4.12 와 다릅니다")
    named, _nameless = t4.rounded_model_blocks(design, stage["final"].blocks, FLOORS, {})
    model = with_named(base, named, version=NEW_VERSION, plan="R0")
    named_mask = stage["named_rows"]
    start = t4.grade_thresholds_weighted(stage["oof"][named_mask], a["y"][named_mask],
                                         a["eval_weight"][named_mask])
    rounds = np.asarray([row.get("회차") or "" for row in rows])
    report["①_이름_있는_4벌"] = {
        "최적화": stage["optimizer"], "제약": stage["제약"],
        "학습_행": {k: v for k, v in t4.block_counts(design, a["y"], a["fit_weight"],
                                                    a["easy"]).items()
                   if not k.startswith("noname")},
        "OOF_AUC": {
            "심결": oof_auc(stage["oof"], a["y"], a["eval_weight"], named_mask & a["trial"]),
            "심결+cross+db": oof_auc(stage["oof"], a["y"], a["eval_weight"], named_mask),
            **{f"{r}차": oof_auc(stage["oof"], a["y"], a["eval_weight"],
                                named_mask & a["trial"] & (rounds == r)) for r in ("1", "2", "3")}},
        "시작_기준(OOF)": start, "계수": named}
    report["①_부트스트랩"] = named_bootstrap(stage, R0_BOOTSTRAP)
    # ② 이름 없는 2벌
    second = stage_nameless(rows, model)
    model, steps = nameless_rounded(second["design"], second["final"].blocks, model)
    report["②_이름_없는_2벌"] = {"최적화": second["optimizer"], "제약": second["제약"],
                            "반올림_절편_내림": steps,
                            "계수": {k: {kk: model[rm.NAMELESS_KEY][k][kk] for kk in (
                                "features", "coefficients", "intercept")}
                                for k in model[rm.NAMELESS_KEY]}}
    # ③ 이름 없는 이미지+업종 L
    third = stage_product(model)
    model = third["model"]
    report["③_곱하기_항_L"] = {"최적화": third["optimizer"], "제약": third["제약"],
                           "반올림_보정": third["repair"], "데이터": third["데이터"],
                           "학습_행": third["counts"],
                           "계수": {k: model[rm.NAMELESS_KEY]["x2_whole+x4"][k] for k in (
                               "features", "coefficients", "intercept")}}
    if not third["repair"]["고침"]:
        report["멈춤"] = "③ 반올림 뒤 결합 위반을 절편으로 고치지 못함"
    model["grade_thresholds"] = dict(start["thresholds"])
    model["meta"]["retrain_dec"].update({"start_thresholds": start["thresholds"],
                                         "thresholds_final": False})
    rm.validate_model(model)
    report["검증"] = {
        "단조": {key: rm.monotone_violations(block["coefficients"])
               for key, block in [*model["patterns"].items(),
                                  *model[rm.NAMELESS_KEY].items()]},
        "결합": rm.coupling_violations(model)}
    return model, report


def train_r3() -> tuple[dict, dict]:
    """R3 — 이름 있는 4벌의 관념 계수만(x3_diagnosis.fit_x3), 나머지는 v1.4.12."""
    import copy

    import numpy as np
    from src.model import risk_model as rm

    from scripts import train_risk_model as tr
    from scripts import train_risk_model_v14 as t4
    from scripts import x3_diagnosis as xd

    base = service_model()
    rows = t4.load_dataset(FEATURES, EASY).rows
    a = t4.arrays(rows)
    keys, _ = t4.choose_nameless_keys(rows, a, tr.MIN_PATTERN_MINORITY)
    design = t4.Design(rows, structure="v1.4", nameless_keys=keys)
    fixed = fixed_from(design, base, tuple(design.named_keys))
    prior = base.get("prior") or {}
    mu = float(prior["mu"]["x3_d"])
    sigma = float(prior.get("sigma") or 1.0)
    boot = t4.Bootstrap(a["groups"], R3_BOOTSTRAP, SEED)
    report: dict = {"사전분포": {"mu": mu, "sigma": sigma}, "세트": {}}
    model = copy.deepcopy(base)
    for key in design.named_keys:
        names = design.names[key]
        mask = design.mask[key]
        coef, intercept = fixed[key]
        column = names.index("x3_d")
        if coef[column] != 0.0:
            raise ValueError(f"{key} 의 지금 관념 계수가 0 이 아닙니다")
        offset = design.X[key][mask] @ coef + intercept
        x = design.X[key][mask][:, column]
        y, w = a["y"][mask], a["fit_weight"][mask]
        beta = xd.fit_x3(offset, x, y, w, mu=mu, sigma=sigma)
        draws = np.asarray([xd.fit_x3(offset, x, y, w * counts[mask], mu=mu, sigma=sigma)
                            for counts in boot.draws])
        model["patterns"][key]["coefficients"]["x3_d"] = round(beta, 4) + 0.0
        meaning = x > 0
        report["세트"][key] = {
            "행": int(mask.sum()), "분쟁_쌍": int((mask & a["trial"]).sum()),
            "관념_값_있는_행": int(meaning.sum()), "다시_맞춘_값": _r(beta),
            "ci95": [_r(np.percentile(draws, 2.5)), _r(np.percentile(draws, 97.5))],
            "0에_붙는_비율": _r(float(np.mean(draws < xd.ZERO)))}
    reference = model["patterns"][model["reference_pattern"]]
    model["coefficients"] = dict(reference["coefficients"])
    # 세트마다 관념 계수가 달라 생긴 이름 있는 결합 위반은 상위 집합 절편을 올려 고친다
    # (t4.rounded_model_blocks 와 같은 방식)
    steps = {}
    for key in design.named_keys:
        if key == rm.PATTERN_BASE_KEY:
            continue
        count = 0
        for _ in range(10_000):
            slack = tr.coupling_slack(model["patterns"], design.axes, FLOORS, key)
            if slack >= -tr.COUPLING_TOLERANCE:
                break
            model["patterns"][key]["intercept"] = round(
                model["patterns"][key]["intercept"] + max(1e-4, -slack), 4)
            count += 1
        steps[key] = count
    model["intercept"] = float(model["patterns"][model["reference_pattern"]]["intercept"])
    model["version"] = NEW_VERSION
    model.setdefault("meta", {})["retrain_dec"] = {"plan": "R3", "derived_from": base["version"],
                                                   "start_thresholds": base["grade_thresholds"],
                                                   "thresholds_final": False}
    report["결합_보정_절편_올림"] = steps
    rm.validate_model(model)
    report["결합_위반"] = rm.coupling_violations(model)
    return model, report


def command_train(args) -> int:
    import time

    frozen = check_frozen()
    if frozen is None:
        return EXIT_REFUSED
    started = time.perf_counter()
    results: dict = {"시각": _now(), "설정_sha256": frozen["설정_sha256"],
                     "바뀐_스크립트": frozen["바뀐_스크립트"]}
    plans = args.plans.split(",")
    if "R0" in plans:
        model, report = train_r0()
        _write(WORK / "R0_coef.json", model)
        results["R0"] = report
        print(f"  R0 {time.perf_counter() - started:.0f}초", flush=True)
    if "R3" in plans:
        model, report = train_r3()
        _write(WORK / "R3_coef.json", model)
        results["R3"] = report
        print(f"  R3 {time.perf_counter() - started:.0f}초", flush=True)
    results["걸린_시간_s"] = round(time.perf_counter() - started, 1)
    path = ARCHIVE / f"train_{'_'.join(plans)}.json"
    _write(path, results)
    _write(WORK / path.name, results)
    print(f"→ {path}")
    return 0


# ---- 등급 기준 --------------------------------------------------------------------------------

CAPTURE = ARCHIVE / "capture_v1412.json.gz"
NAMED_SETS = (("이름만", "base", False), ("이름+업종", "x4", False),
              ("이름+이미지", "x2_whole", True), ("이름+이미지+업종", "x2_whole+x4", True))


def command_capture(args) -> int:
    """지금 엔진(v1.4.12)으로 대조군 검색의 후보 입력을 남긴다 — ① 지어낸 이름 대조군 기준용 100 ×
    네 방식(named_goods_product.run_control + Capture — 엔진 score_record 의 첫 판단 입력) ② 이름
    없는 대조군(표본 A 저유사 이미지 46 × (이미지만 1 + 업종 세트 10) — nameless_shared_threshold
    의 control_queries·run_control 풀). 후보 입력은 모델과 상관없다(같은 규칙·결합 규칙·철자 판)."""
    import gzip
    import time

    from scripts import named_goods_product as ngp
    from scripts import nameless_shared_threshold as ns

    frozen = check_frozen()
    if frozen is None:
        return EXIT_REFUSED
    started = time.perf_counter()
    context = ns._context(SERVICE_MODEL)  # noqa: SLF001
    ms = context["ms"]
    if ms.state.model.get("version") != "risk_model_v1.4.12":
        print("거절: 엔진 모델이 v1.4.12 가 아님", file=sys.stderr)
        return EXIT_REFUSED
    context["aliases"] = context.get("aliases") or context["nst"].load_aliases(
        context["nst"].DEFAULT_ALIASES)
    control = json.loads(CONTROL.read_text(encoding="utf-8"))
    capture = ngp.Capture(ms)
    try:
        named_rows = ngp.run_control(context, ngp.control_items(control, "기준용", None),
                                     {"지금": ms.state.model}, capture)
    finally:
        capture.close()
    print(f"  이름 대조군 기준용 {len(named_rows)} ({time.perf_counter() - started:.0f}초)",
          flush=True)
    queries = ns.control_queries(control["대조군"], None, ns.REPEAT)
    ns.run_control(context, queries, {"지금": ms.state.model})
    print(f"  이름 없는 대조군 {len(queries)} ({time.perf_counter() - started:.0f}초)", flush=True)
    CAPTURE.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(CAPTURE, "wt", encoding="utf-8") as handle:
        json.dump({"시각": _now(), "모델": ms.state.model["version"],
                   "이름_대조군_기준용": named_rows, "이름_없는_대조군": queries}, handle,
                  ensure_ascii=False)
    print(f"→ {CAPTURE} ({time.perf_counter() - started:.0f}초)")
    return 0


def load_capture() -> dict:
    import gzip

    with gzip.open(CAPTURE, "rt", encoding="utf-8") as handle:
        return json.load(handle)


def named_maxima(rows: list[dict], model: dict, mode: str, key: str, with_image: bool
                 ) -> list[float]:
    """§7-6-1 '하한'의 M_q — 이미지 방식은 무관한 후보(인용상표·같은 출원인 뺌), 이름 방식은 모든
    후보 중 그 집합으로 채점되는 후보의 위험도 최댓값."""
    from src.model import risk_model as rm

    out = []
    for row in rows:
        entry = row["방식"][mode]
        ids = entry["무관"] if with_image else list(entry["특징"])
        values = []
        for appno in ids:
            features = entry["특징"].get(appno)
            if features is None:
                continue
            result = rm.risk_score(features, model)
            if result.pattern == key:
                values.append(float(result.prob))
        if values:
            out.append(max(values))
    return out


def named_thresholds(model: dict, capture: dict, start: dict) -> dict:
    from scripts import named_search_thresholds as first

    per_set, detail = {}, {}
    for mode, key, with_image in NAMED_SETS:
        values = named_maxima(capture["이름_대조군_기준용"], model, mode, key, with_image)
        fitted, k, n = first.fit_cut(values, first.TARGETS["검토 권장"])
        per_set[key] = fitted
        detail[key] = {"방식": mode, "fit_cut": fitted, "k": k, "n": n,
                       "시작값_이상_비율": first.rate_at_least(values, float(start["검토 권장"]))}
    review = round(max([float(start["검토 권장"])] + [v for v in per_set.values() if v]), 4)
    thresholds = {"주의": float(start["주의"]), "검토 권장": review, "위험": float(start["위험"])}
    return {"기준": thresholds, "시작값": start, "집합별": detail,
            "순서": first.ordered(thresholds)}


def nameless_image_only(plan: str, model_path: Path) -> dict:
    """§7-4-4 — nameless_search_thresholds.py --model … --dry-run(하위 프로세스). 같은 모델 파일
    (sha256 같음)로 이미 돈 결과가 있으면 다시 돌리지 않고 읽는다."""
    import subprocess

    out_dir = ARCHIVE / plan / "nameless_search"
    out_dir.mkdir(parents=True, exist_ok=True)
    results_path = out_dir / "nameless_search_ab_results.json"
    sidecar = out_dir / "model.sha256"
    model_sha = file_sha256(model_path)
    reused = (results_path.exists() and sidecar.exists()
              and sidecar.read_text(encoding="utf-8").strip() == model_sha)
    code = 0
    if not reused:
        command = [sys.executable, str(ML_ROOT / "scripts" / "nameless_search_thresholds.py"),
                   "--model", str(model_path), "--dry-run", "--skip-trial-oof",
                   "--out-dir", str(out_dir)]
        sidecar.write_text(model_sha + "\n", encoding="utf-8")
        with (out_dir / "run.log").open("w", encoding="utf-8") as log:
            code = subprocess.run(command, cwd=REPO_ROOT, stdout=log, stderr=subprocess.STDOUT,
                                  check=False).returncode
    results = json.loads(results_path.read_text(encoding="utf-8"))
    return {"종료_코드": code, "다시_씀": reused, "모델_sha256": model_sha,
            "채택(A)": results.get("채택(A)"), "오름차순": results.get("오름차순"),
            "이전_하한": results.get("이전_하한"), "A−B": results.get("A−B"),
            "질의": results.get("질의"), "규칙_sha256": results.get("규칙_sha256"),
            "계산·평가_등급_불일치": results.get("계산·평가_등급_불일치")}


def command_thresholds(args) -> int:
    import copy

    from src.model import risk_model as rm

    from scripts import goods_product as gp
    from scripts import nameless_shared_threshold as ns

    frozen = check_frozen()
    if frozen is None:
        return EXIT_REFUSED
    plan = args.plan
    coef = json.loads((WORK / f"{plan}_coef.json").read_text(encoding="utf-8"))
    start = coef["meta"]["retrain_dec"]["start_thresholds"]
    capture = load_capture()
    report: dict = {"시각": _now(), "안": plan, "바뀐_스크립트": frozen["바뀐_스크립트"]}
    named = named_thresholds(coef, capture, start)
    report["이름_있는_공통"] = named
    if not named["순서"]:
        report["멈춤"] = "이름 있는 기준 순서가 맞지 않음"
        _write(ARCHIVE / plan / "thresholds.json", report)
        print(json.dumps(report, ensure_ascii=False, indent=1))
        return EXIT_STOP
    model = copy.deepcopy(coef)
    model["grade_thresholds"] = dict(named["기준"])
    named_path = WORK / f"{plan}_named.json"
    _write(named_path, model)
    image_only = nameless_image_only(plan, named_path)
    report["이름_없는_이미지만(§7-4-4)"] = image_only
    if image_only["종료_코드"] != 0 or not image_only["오름차순"]:
        report["멈춤"] = "이름 없는 이미지만 기준 — 순서 실패 또는 오류"
        _write(ARCHIVE / plan / "thresholds.json", report)
        print(json.dumps(report, ensure_ascii=False, indent=1))
        return EXIT_STOP
    model[rm.NAMELESS_KEY]["x2_whole"]["grade_thresholds"] = dict(
        image_only["채택(A)"]["x2_whole"])
    found = ns.query_maxima(capture["이름_없는_대조군"], model)
    goods = gp.start_thresholds(found["값"][gp.XG]["기준용"],
                                model[rm.NAMELESS_KEY]["x2_whole"]["grade_thresholds"])
    report["이름_없는_이미지+업종(§7-12)"] = goods
    if not ns.ordered(goods["기준"]):
        report["멈춤"] = "이름 없는 이미지+업종 기준 순서가 맞지 않음"
        _write(ARCHIVE / plan / "thresholds.json", report)
        return EXIT_STOP
    model[rm.NAMELESS_KEY]["x2_whole+x4"]["grade_thresholds"] = dict(goods["기준"])
    model["meta"]["retrain_dec"].update({
        "thresholds_final": True, "rule_sha256": frozen["설정_sha256"],
        "named_thresholds": named, "nameless_image_only": image_only,
        "nameless_image_goods": goods})
    rm.validate_model(model)
    report["결합_위반"] = rm.coupling_violations(model)
    _write(WORK / f"{plan}.json", model)
    _write(ARCHIVE / plan / "thresholds.json", report)
    print(json.dumps({"안": plan, "이름_있는": named["기준"],
                      "이름_없는_이미지만": model[rm.NAMELESS_KEY]["x2_whole"]["grade_thresholds"],
                      "이름_없는_이미지+업종": goods["기준"]}, ensure_ascii=False))
    return 0


# ---- R1·R2 — 4-b 변형을 R0 위에 ---------------------------------------------------------------

FOURB = ARCHIVE / "fourb"


def command_fourb(args) -> int:
    """named_goods_product.py 의 freeze·run 을 이 프로세스에서 — 기준 JSON = R0, 학습 특징·쉬운
    음성 = 재학습 입력, 새 음성의 이름 축 = 결합 규칙 2·LaBSE, 시나리오 검산 저장값 = 직전에 R0
    엔진으로 잰 시나리오(업종 상한 보고의 대조군 풀은 이번 capture 의 이름 없는 대조군)."""
    import gzip

    from scripts import logo_floor_image_only as lo
    from scripts import named_goods_product as ngp
    from scripts import nameless_shared_threshold as ns
    from scripts import pairs_features as pf
    from scripts import train_risk_model as tr

    frozen = check_frozen()
    if frozen is None:
        return EXIT_REFUSED
    base_path = WORK / "R0.json"
    if not base_path.exists():
        print("거절: 먼저 R0 의 thresholds", file=sys.stderr)
        return EXIT_REFUSED
    variants = tuple(args.variants.split(","))
    out_dir = FOURB if variants == ("L", "S") else FOURB / "_".join(variants)
    # 한 변형이 그 스크립트의 멈춤 조건(반올림 뒤 결합 위반)에 걸리면 run 전체가 멈춘다 — 고정한
    # 규칙(다른 안은 계속)대로 남은 변형만 같은 절차로 따로(설정 해시는 그 폴더의 고정본)
    ngp.VARIANTS = variants
    tr.DEFAULT_FEATURES, tr.DEFAULT_EASY = FEATURES, EASY
    pf.WEAK_RUN_VERSION, pf.X3_SCORER = 2, "labse"
    ngp.BASE_MODEL_PATH = base_path
    ngp.BASE_VERSION = ngp.NEW_VERSION = NEW_VERSION
    out_dir.mkdir(parents=True, exist_ok=True)
    saved = out_dir / "R0_saved_searches.json.gz"
    if not saved.exists():
        context = ns._context(base_path)  # noqa: SLF001
        lo.memo_ocr(context["ms"])
        runs = lo.scenarios(context, {"지금": context["ms"].state.model})
        with gzip.open(saved, "wt", encoding="utf-8") as handle:
            json.dump({"시나리오": {"L": runs["지금"]},
                       "대조군": load_capture()["이름_없는_대조군"], "표본A_이미지+업종": []},
                      handle, ensure_ascii=False)
    ngp.SAVED_V145 = saved
    options = argparse.Namespace(out_dir=out_dir, force=bool(args.force), smoke=False)
    if not ngp._paths(out_dir)["rule"].exists():  # noqa: SLF001
        code = ngp.command_freeze(options)
        if code:
            return code
    return ngp.command_run(options)


def plan_model_path(plan: str) -> Path:
    if plan == "v1412":
        return SERVICE_MODEL
    if plan in ("R1", "R2"):
        return WORK / f"{plan}.json"
    return WORK / f"{plan}.json"


def command_promote(args) -> int:
    """4-b 후보(L·S)를 R1·R2 로 — 판 이름·출처만 적는다(계수·기준은 그 실행 그대로)."""
    from src.model import risk_model as rm

    frozen = check_frozen()
    if frozen is None:
        return EXIT_REFUSED
    results = {}
    for plan, variant in (("R1", "L"), ("R2", "S")):
        folder = next((f for f in (FOURB, FOURB / variant)
                       if (f / f"named_goods_product_candidate_{variant}.json").exists()), None)
        if folder is None:
            print(f"{plan}: 후보 없음(4-b 실행이 이 변형 전에 멈춤)")
            continue
        results = json.loads((folder / "named_goods_product_results.json").read_text(
            encoding="utf-8"))
        path = folder / f"named_goods_product_candidate_{variant}.json"
        model = json.loads(path.read_text(encoding="utf-8"))
        model["version"] = NEW_VERSION
        model.setdefault("meta", {})["retrain_dec"] = {
            **json.loads((WORK / "R0.json").read_text(encoding="utf-8"))["meta"]["retrain_dec"],
            "plan": plan, "fourb_variant": variant,
            "fourb_passed": results.get("판정", {}).get("통과", {}).get(variant),
            "fourb_folder": str(folder)}
        rm.validate_model(model)
        _write(WORK / f"{plan}.json", model)
        print(plan, json.dumps(results.get("판정"), ensure_ascii=False))
    return 0


# ---- 채택 조건 ①–④ — v1.4.10–12 와 같은 도구(하위 프로세스) -----------------------------------

EVAL = ARCHIVE / "eval"


def _spawn(command: list[str], model: Path, log: Path) -> int:
    import os
    import subprocess

    env = {**os.environ, "MARKLENS_RISK_MODEL": str(model)}
    env.pop("MARKLENS_FAKE_ML", None)
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("w", encoding="utf-8") as handle:
        return subprocess.run(command, cwd=REPO_ROOT, env=env, stdout=handle,
                              stderr=subprocess.STDOUT, check=False).returncode


def command_evaluate(args) -> int:
    """안(또는 v1412)마다: model_leftovers_check pairs(①②) · x3_labse_check capture
    scenarios·control·bundles(③④·확인 검색) · model_leftovers_check expect(비앤비)."""
    frozen = check_frozen()
    if frozen is None:
        return EXIT_REFUSED
    plan = args.plan
    model = plan_model_path(plan)
    python = sys.executable
    scripts = ML_ROOT / "scripts"
    codes = {}
    if "pairs" in args.parts:
        codes["pairs"] = _spawn([python, str(scripts / "model_leftovers_check.py"), "pairs",
                                 "--features", str(WORK), "--label", plan, "--out", str(EVAL)],
                                model, EVAL / f"{plan}_pairs.log")
    if "capture" in args.parts:
        codes["capture"] = _spawn([python, str(scripts / "x3_labse_check.py"), "capture",
                                   "--label", plan, "--parts", "scenarios,control,bundles",
                                   "--out", str(EVAL)], model, EVAL / f"{plan}_capture.log")
    if "expect" in args.parts:
        codes["expect"] = _spawn([python, str(scripts / "model_leftovers_check.py"), "expect",
                                  "--label", plan, "--out", str(EVAL)], model,
                                 EVAL / f"{plan}_expect.log")
    print(json.dumps({"안": plan, "모델": str(model), "종료_코드": codes}, ensure_ascii=False))
    return 0 if all(code == 0 for code in codes.values()) else EXIT_STOP


# ---- ⑤ 3차 확인용(한 번) ·판정 ---------------------------------------------------------------

HOLDOUT_RESULT = ARCHIVE / "holdout.json"
REVIEW_OR_ABOVE = ("검토 권장", "위험")


def round3_ids() -> set[str]:
    return {row["심판번호"] for row in read_csv(LABELS) if (row.get("round") or "") == "3"}


def holdout_scores(model: dict, rows: list[dict]) -> dict:
    import numpy as np
    from src.model import risk_model as rm

    from scripts import train_risk_model_v14 as t4

    prob = np.asarray([rm.risk_score(t4.service_features(row), model).prob for row in rows])
    y = np.asarray([1.0 if row["최종라벨"] == "유사" else 0.0 for row in rows])
    w = np.asarray([row["_w"] for row in rows])
    return {"행": len(rows), "유사": int(y.sum()),
            "AUC": _r(t4.weighted_auc(prob, y, np.ones(len(rows)))),
            "AUC(사건 가중)": _r(t4.weighted_auc(prob, y, w)),
            "행별": [{"열쇠": "·".join(row_key(row)), "라벨": row["최종라벨"],
                    "p": _r(p), "패턴": rm.risk_score(t4.service_features(row), model).pattern}
                   for row, p in zip(rows, prob)]}


def command_holdout(args) -> int:
    """⑤ — 3차 확인용을 한 번만 연다(결과가 있으면 거절). 평가할 안은 ①–④ 를 잰 것 전부."""
    from scripts import train_risk_model_v14 as t4

    frozen = check_frozen()
    if frozen is None:
        return EXIT_REFUSED
    if HOLDOUT_RESULT.exists():
        print(f"거절: {HOLDOUT_RESULT} 가 있습니다(확인용은 한 번만)", file=sys.stderr)
        return EXIT_REFUSED
    dataset = t4.load_dataset(HOLDOUT, None)
    payload = {"시각": _now(), "설정_sha256": frozen["설정_sha256"],
               "바뀐_스크립트": frozen["바뀐_스크립트"],
               "뺀_행(이름도 이미지도 없음)": len(dataset.excluded), "안": {}}
    for plan in ("v1412", *PLANS):
        path = plan_model_path(plan)
        if not path.exists():
            continue
        model = json.loads(path.read_text(encoding="utf-8"))
        payload["안"][plan] = holdout_scores(model, dataset.rows)
    _write(HOLDOUT_RESULT, payload)
    _write(WORK / "holdout.json", payload)
    print(json.dumps({plan: {k: v for k, v in item.items() if k != "행별"}
                      for plan, item in payload["안"].items()}, ensure_ascii=False))
    return 0


def _load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def conditions(plan: str) -> dict:
    """공통 ①–④(⑤ 는 holdout 결과가 있을 때) — EVAL 의 산출물에서."""
    from src.model import risk_model as rm

    third = round3_ids()
    out: dict = {}
    pairs = _load_json(EVAL / f"{plan}_pairs.json")
    if pairs:
        cited = pairs["인용상표"]
        high = sum(row["등급"] in REVIEW_OR_ABOVE for row in cited)
        rate = high / len(cited) if cited else None
        out["①"] = {"쌍": len(cited), "검토_권장_이상": high, "비율": _r(rate),
                    "기준": _r(BASELINE["인용상표_검토_권장_이상"] - 0.01),
                    "통과": len(cited) == 266 and rate is not None
                    and rate >= BASELINE["인용상표_검토_권장_이상"] - 0.01 - 1e-9}

        def precision(rows):
            risk = [row for row in rows if row["등급"] == "위험"]
            similar = sum(row["유사"] for row in risk)
            weight = sum(row["가중"] for row in risk)
            return {"위험": len(risk), "유사": similar,
                    "정밀도": _r(similar / len(risk)) if risk else None,
                    "정밀도(사건 가중)": _r(sum(r["가중"] * r["유사"] for r in risk) / weight)
                    if weight else None}

        disputes = pairs["분쟁_쌍"]
        base = precision([row for row in disputes if row["심판번호"] not in third])
        out["②"] = {**base, "기준": _r(BASELINE["위험_정밀도"] - 0.01),
                    "통과": base["정밀도"] is not None
                    and base["정밀도"] >= BASELINE["위험_정밀도"] - 0.01 - 1e-9,
                    "3차_학습용_포함(보고만)": precision(disputes)}
    control = _load_json(EVAL / f"{plan}_control.json")
    if control:
        table, ok = {}, True
        for mode, limit in BASELINE["대조군"].items():
            grades = [row["방식"][mode]["전체"] for row in control["행"]]
            count = sum(g in REVIEW_OR_ABOVE for g in grades)
            allowed = round(limit * len(grades))
            table[mode] = {"질의": len(grades), "검토_권장_이상": count,
                           "비율": _r(count / len(grades)), "기준_수": allowed,
                           "통과": count <= allowed}
            ok = ok and count <= allowed
        out["③"] = {"방식": table, "통과": ok}
    scenarios = _load_json(EVAL / f"{plan}_scenarios32.json")
    expect = _load_json(EVAL / f"expect_{plan}.json")
    if scenarios and expect:
        demo = {"크린토피야": "F2", "스타벅수": "F1", "파리바게트": "F3", "블루커피": "S1"}
        table, ok = {}, True
        for name, key in demo.items():
            found = [data for title, data in scenarios.items()
                     if title.startswith(f"{key} ") and title.endswith("top_k 5")]
            grade = found[0]["overall"]["grade"] if found else None
            floor = BASELINE["시연"][name]
            passed = grade is not None and rm.GRADES.index(grade) >= rm.GRADES.index(floor)
            table[name] = {"등급": grade, "v1.4.12": floor, "통과": passed}
            ok = ok and passed
        airbnb = expect["기대"]["② 비앤비 + 숙박"]["전체_등급"]
        out["④"] = {"시연": table, "비앤비+숙박": airbnb,
                    "통과": ok and airbnb == "위험"}
    holdout = _load_json(HOLDOUT_RESULT)
    if holdout and plan in holdout["안"] and "v1412" in holdout["안"]:
        mine, base = holdout["안"][plan]["AUC"], holdout["안"]["v1412"]["AUC"]
        out["⑤"] = {"AUC": mine, "v1.4.12": base,
                    "AUC(사건 가중)": holdout["안"][plan]["AUC(사건 가중)"],
                    "행": holdout["안"][plan]["행"],
                    "통과": mine is not None and base is not None and mine >= base - 0.05 - 1e-9}
    return out


def command_judge(args) -> int:
    frozen = check_frozen()
    if frozen is None:
        return EXIT_REFUSED
    fourb_by = {variant: (_load_json(FOURB / variant / "named_goods_product_results.json")
                          or _load_json(FOURB / "named_goods_product_results.json") or {})
                for variant in ("L", "S")}
    table, passed = {}, {}
    for plan in ("v1412", *PLANS):
        result = conditions(plan)
        if not result:
            continue
        stop = (_load_json(ARCHIVE / plan / "thresholds.json") or {}).get("멈춤")
        keys = ("①", "②", "③", "④", "⑤")
        common = all(result.get(k, {}).get("통과") for k in keys)
        entry = {**result, "기준_멈춤": stop, "공통_통과": common and not stop}
        if plan in ("R1", "R2"):
            variant = {"R1": "L", "R2": "S"}[plan]
            fourb = fourb_by[variant]
            entry["4-b_통과"] = bool(((fourb.get("판정") or {}).get("통과") or {}).get(variant))
            entry["4-b_멈춤"] = fourb.get("멈춤")
            block = fourb.get("변형", {}).get(variant, {})
            entry["4-b_조건"] = {k: (block.get(k) or {}).get("통과")
                               for k in (f"채택_{i}" for i in range(1, 8))}
            passed[plan] = entry["공통_통과"] and entry["4-b_통과"]
        elif plan != "v1412":
            passed[plan] = entry["공통_통과"]
        table[plan] = entry
    for plan in PLANS:
        if plan not in table:
            variant = {"R1": "L", "R2": "S"}.get(plan)
            table[plan] = {"평가_없음": True, "공통_통과": False,
                           "4-b_멈춤": fourb_by[variant].get("멈춤") if variant else None,
                           "기준_멈춤": (_load_json(ARCHIVE / plan / "thresholds.json") or {})
                           .get("멈춤")}
            passed[plan] = False
    cited = {plan: (table.get(plan, {}).get("①") or {}).get("비율") or 0.0 for plan in PLANS}
    if passed.get("R1") and passed.get("R2"):
        chosen = "R1" if cited["R1"] >= cited["R2"] else "R2"
    elif passed.get("R1") or passed.get("R2"):
        chosen = "R1" if passed.get("R1") else "R2"
    elif passed.get("R0"):
        chosen = "R0"
    elif passed.get("R3"):
        chosen = "R3"
    else:
        chosen = None
    payload = {"시각": _now(), "설정_sha256": frozen["설정_sha256"],
               "바뀐_스크립트": frozen["바뀐_스크립트"], "안": table, "통과": passed,
               "고른_안": chosen, "확인용_열림": HOLDOUT_RESULT.exists()}
    _write(ARCHIVE / "judge.json", payload)
    _write(WORK / "judge.json", payload)
    print(json.dumps({"통과": passed, "고른_안": chosen,
                      "조건": {p: {k: (v.get("통과") if isinstance(v, dict) else v)
                                 for k, v in e.items() if k in ("①", "②", "③", "④", "⑤",
                                                                "4-b_통과", "기준_멈춤")}
                             for p, e in table.items()}}, ensure_ascii=False, indent=1))
    return 0


# ---- 3절 보고만 --------------------------------------------------------------------------------

def figure_recall(model: dict, rows: list[dict]) -> dict:
    """C 재현율 — 1·2차 도형계 유사 쌍(판단축에 외관, 두 이미지 — 사진 규칙 전 값)의 이미지만
    판단(이름 없는 이미지만 집합·도형계·도형 규칙 포함 최종 등급)이 검토 권장 이상인 비율."""
    import math

    from src.model import risk_model as rm

    from scripts import named_search_thresholds as first
    from scripts import nameless_shared_threshold as ns

    picked = []
    for row in rows:
        value = row.get("x2_whole_raw")
        if (row.get("pair_source") != "trial" or row.get("회차") not in ("1", "2")
                or row.get("최종라벨") != "유사"
                or (row.get("상표유형") or "") not in ("도형", "결합-도형요부")
                or "외관" not in (row.get("판단축") or "")
                or value is None or (isinstance(value, float) and math.isnan(value))):
            continue
        grade = first.nameless_final_grade(ns.nameless_features(float(value), None), model)
        picked.append((row, grade))
    high = [row for row, grade in picked if rm.GRADES.index(grade) >= rm.GRADES.index("검토 권장")]
    return {"쌍": len(picked), "사건": len({row["심판번호"] for row, _ in picked}),
            "검토_권장_이상": len(high), "비율": _r(len(high) / len(picked)) if picked else None,
            "등급": dict(Counter(grade for _, grade in picked)),
            "사진_낀_쌍": sum(1 for row, _ in picked
                          if str(row.get("사진A")) == "1" or str(row.get("사진B")) == "1")}


def command_extras(args) -> int:
    """3절(보고만) — 관념 계수·관념 단독 기준의 3차 정밀도·번역어·음역 행, C 재현율, τ·이름 없는
    위험 하한·업종 (b), 넣는 안이 있으면 확인 검색 1,408 과 시나리오 32."""
    import numpy as np
    from src.model import risk_model as rm

    from scripts import train_risk_model_v14 as t4

    frozen = check_frozen()
    if frozen is None:
        return EXIT_REFUSED
    opened = HOLDOUT_RESULT.exists()
    train_rows = t4.load_dataset(FEATURES, EASY).rows
    holdout_rows = t4.load_dataset(HOLDOUT, None).rows if opened else []
    splits = round3_splits()
    payload: dict = {"시각": _now(), "확인용_포함": opened}
    r0 = _load_json(WORK / "train_R0.json") or {}
    r3 = _load_json(WORK / "train_R3.json") or {}
    payload["관념_계수"] = {
        "R0": {key: {"값": block["coefficients"]["x3_d"],
                     "ci95": r0.get("R0", {}).get("①_부트스트랩", {}).get("블록", {})
                     .get(key, {}).get("x3_d", {}).get("ci95")}
               for key, block in (r0.get("R0", {}).get("①_이름_있는_4벌", {})
                                  .get("계수", {})).items()},
        "R3": r3.get("R3", {}).get("세트")}
    tau = float(service_model()["standalone_thresholds"]["x3_d"])
    third = [row for row in train_rows + holdout_rows if row_key(row) in splits]

    def meaning_both(row) -> bool:
        return str(row.get("has_meaning_a")) in ("1", "1.0") and \
            str(row.get("has_meaning_b")) in ("1", "1.0")

    over = [row for row in third if meaning_both(row) and not np.isnan(row["x3_d"])
            and row["x3_d"] >= tau]
    payload["관념_단독_0.8665(3차)"] = {
        "3차_행": len(third), "양쪽에_뜻": sum(1 for r in third if meaning_both(r)),
        "기준_이상(지지)": len(over), "그_가운데_유사": sum(r["최종라벨"] == "유사" for r in over),
        "정밀도": _r(sum(r["최종라벨"] == "유사" for r in over) / len(over)) if over else None,
        "행": [{"열쇠": "·".join(row_key(r)), "이름": f"{r['이름A']} ↔ {r['이름B']}",
               "라벨": r["최종라벨"], "x3_d": _r(r["x3_d"])} for r in over]}
    subtype_rows = []
    by_key = {row_key(row): row for row in train_rows + holdout_rows}
    for key, info in splits.items():
        if info["관념_하위유형"] in ("번역어", "음역"):
            row = by_key.get(key)
            subtype_rows.append({"열쇠": "·".join(key), "하위유형": info["관념_하위유형"],
                                 "나누기": info["나누기"],
                                 "이름": f"{row['이름A']} ↔ {row['이름B']}" if row else None,
                                 "라벨": row["최종라벨"] if row else None,
                                 "x3_d": _r(row["x3_d"]) if row and not np.isnan(row["x3_d"])
                                 else None,
                                 "양쪽에_뜻": meaning_both(row) if row else None,
                                 "열지_않음": row is None})
    payload["번역어·음역"] = subtype_rows
    judge = _load_json(ARCHIVE / "judge.json") or {}
    chosen = judge.get("고른_안")
    models = {"v1412": service_model()}
    if chosen:
        models[chosen] = json.loads(plan_model_path(chosen).read_text(encoding="utf-8"))
    payload["C_재현율"] = {plan: figure_recall(model, train_rows)
                        for plan, model in models.items()}
    figure_rows = [row for row in train_rows if row["pair_source"] == "trial"
                   and (row.get("상표유형") or "") in ("도형", "결합-도형요부")
                   and not np.isnan(row["x2_whole"])]
    table = []
    for cut in (0.7, 0.8, 0.85, 0.9, 0.95):
        above = [row for row in figure_rows if row["x2_whole"] >= cut]
        table.append({"τ": cut, "지지": len(above),
                      "유사": sum(row["최종라벨"] == "유사" for row in above),
                      "정밀도": _r(sum(row["최종라벨"] == "유사" for row in above) / len(above))
                      if above else None})
    payload["도형_규칙_τ(새 데이터, 사진 규칙 뒤)"] = {
        "지금": service_model()["figure_rule"]["threshold"], "도형계_쌍": len(figure_rows),
        "표": table}
    payload["이름_없는_위험_하한"] = {
        "지금": service_model()[rm.NAMELESS_KEY]["x2_whole"]["grade_thresholds"]["위험"],
        **{plan: (_load_json(ARCHIVE / plan / "thresholds.json") or {})
           .get("이름_없는_이미지만(§7-4-4)", {}).get("채택(A)") for plan in ("R0", "R3")}}
    floor = FLOORS["x4"]
    trial = [row for row in train_rows if row["pair_source"] == "trial"
             and not np.isnan(row["x4"])]
    bands = {"x4 = 0": [r for r in trial if r["x4"] == 0.0],
             "0 < x4 < 0.0252": [r for r in trial if 0.0 < r["x4"] < floor],
             "x4 ≥ 0.0252": [r for r in trial if r["x4"] >= floor]}
    payload["업종_제약_(b)"] = {
        name: {"행": len(rows), "유사": sum(r["최종라벨"] == "유사" for r in rows),
               "유사_비율": _r(sum(r["최종라벨"] == "유사" for r in rows) / len(rows))
               if rows else None} for name, rows in bands.items()}
    if chosen:
        from scripts import x3_labse_check as xl

        compared = xl.compare_payload(EVAL, "v1412", chosen)
        payload["확인_검색·시나리오(v1.4.12 → 고른 안)"] = compared
    _write(ARCHIVE / "extras.json", payload)
    _write(WORK / "extras.json", payload)
    short = {k: v for k, v in payload.items()
             if k != "확인_검색·시나리오(v1.4.12 → 고른 안)"}
    print(json.dumps(short, ensure_ascii=False, indent=1)[:6000])
    return 0


# ---- 2차 시도 — R0 계수 그대로, 등급 기준만 집합마다 v1.4.12 비율로 ------------------------------

ATTEMPT2 = ARCHIVE / "attempt2"
RULE2_PATH = WORK / "rule2.json"
PLAN2 = "R0b"
# v1.4.12 의 검토 권장(이름 있는 공통·이름 없는 둘)
V1412_REVIEW = {"named": 0.5059, "nameless": 0.491}
R0_KEEP = {"named": {"주의": 0.0747, "위험": 0.5747}, "nameless": {"주의": 0.2959, "위험": 0.5693}}
NAMELESS_SETS = (("이미지만", "noname:x2_whole", "x2_whole"),
                 ("이미지+업종", "noname:x2_whole+x4", "x2_whole+x4"))
RULE2 = {
    "목적": ("1차에서 등급 기준 방법(집합마다 대조군 10% 까지)과 조건 ③(지금 비율에서 오르지 "
             "않음)의 "
             "목표가 어긋나 R0 가 ③ 에서 떨어졌다 — 기준 방법만 고쳐 R0 를 다시 판정한다(사람 "
             "결정, "
             "2026-12-01)."),
    "계수": ("R0 의 1차 계수 그대로(retrain_dec/R0_coef.json·R0.json 의 계수 — 다시 학습하지 "
             "않음). "
             "⑤ 3차 확인용 AUC 는 1차 값(R0 0.8455·v1.4.12 0.7955) 그대로 — 확인용은 다시 열지 "
             "않는다."),
    "이름_있는_기준": (
        "네 집합(base 이름만·x4 이름+업종·x2_whole 이름+이미지·x2_whole+x4 이름+이미지+업종)마다, "
        "지어낸 이름 대조군 기준용 100(named_search_thresholds_control.json 의 기준용 반)의 그 "
        "집합 "
        "방식에서 질의마다 M_q = 무관한 후보(이미지 방식은 인용상표·같은 출원인을 뺀 후보, 이름 "
        "방식은 모든 후보 — 1차와 같은 거르기) 가운데 그 집합으로 채점되는 후보의 위험도 최댓값. "
        "위험도·집합은 엔진이 그 검색에서 그 후보의 첫 판단에 쓴 입력(score_record 의 _judge 입력 "
        "— "
        "named_goods_product.Capture)을 rm.risk_score 로 매긴 것(= 엔진이 내는 점수)이고, 같은 "
        "검색의 "
        "엔진 응답에서 첫 판단이 최종인 후보의 p 와 1e-6 안에서 같아야 한다(어긋나면 멈춤). "
        "v1.4.12 "
        "의 그 집합 비율 r = (v1.4.12 엔진 검색의 그 집합 M_q 가 0.5059 이상인 질의)/(M_q 가 있는 "
        "질의). R0 의 그 집합 검토 권장 = R0 엔진 검색의 그 집합 M_q 에서 기준 이상 비율이 r 을 "
        "넘지 "
        "않는 가장 작은 넷째 자리 값(named_search_thresholds.fit_cut(M_q, r) — k = ⌊r·n⌋)."),
    "이름_없는_기준": (
        "같은 원칙 — 이름 없는 대조군 기준용(nameless_shared_threshold.control_queries 의 기준용 "
        "반: "
        "표본 A 저유사 이미지 46 × (이미지만 1 + 업종 세트 10, seed 0) — 1차 §7-12 기준과 같은 "
        "질의)의 이미지만 검색에서 noname:x2_whole, 이미지+업종 검색에서 noname:x2_whole+x4 마다 "
        "검색마다 M_q(무관한 후보 — 인용상표·같은 출원인 뺌 — 중 그 집합으로 채점되는 후보의 엔진 "
        "위험도 최댓값, 같은 Capture·같은 대조), v1.4.12 비율(그 집합 검토 권장 0.491 이상), R0 "
        "검토 "
        "권장 = 그 비율을 넘지 않는 가장 작은 값."),
    "주의·위험": (
        "1차 방법 그대로 — 이름 있는 주의 0.0747·위험 0.5747(R0 OOF·v1.3 규칙), 이름 없는 주의 "
        "0.2959·위험 0.5693(1차 §7-4-4 — 이미지+업종도 같음). 집합마다 주의 < 검토 권장 < 위험 이 "
        "아니면 그 안은 통과하지 못한 것으로 둔다."),
    "JSON": (
        "patterns[네 집합].grade_thresholds 와 nameless_patterns[두 집합].grade_thresholds, 최상위 "
        "grade_thresholds = base 의 것(자기 하한이 없는 입력의 기본·계약 meta.thresholds.grade). "
        "판 이름 risk_model_v1.5. 엔진이 이름 있는 집합별 기준을 읽는지는 고정 전에 확인했다"
        "(rm.grade_thresholds_for·multi_search.rank_position·계약 meta.thresholds.named — 읽음)."),
    "확인용": ("기준을 정할 때 지어낸 이름 대조군 확인용 100·이름 없는 대조군 확인용 46 은 쓰지 "
               "않는다."),
    "채택_조건": (
        "1차 공통 ①–④ 그대로(같은 도구·같은 표본 — ③ 은 대조군 200 = 기준용 100 + 확인용 100 이라 "
        "기준을 정한 기준용 100 과 겹치고, 그 이미지는 이름 없는 대조군 기준용 46 과 같다), ⑤ 는 "
        "1차 "
        "값. 모두 넘으면 v1.5 로 넣고 1차 4절(적용), 못 하면 v1.4.12 그대로."),
    "보고": ("집합별 기준(1차 공통 0.5134 와 나란히)·조건 표·바뀐 인용상표 비율·C 재현율(1차 정의)·"
             "넣으면 확인 검색 1,408 과 시나리오 32 의 변화"),
}


def rule2_sha256() -> str:
    return hashlib.sha256(json.dumps({"RULE2": RULE2, "V1412_REVIEW": V1412_REVIEW,
                                      "R0_KEEP": R0_KEEP, "NEW_VERSION": NEW_VERSION},
                                     ensure_ascii=False, sort_keys=True).encode("utf-8")
                          ).hexdigest()


def frozen2_inputs() -> dict[str, Path]:
    scripts = ML_ROOT / "scripts"
    return {"R0_coef": WORK / "R0_coef.json", "R0(1차)": WORK / "R0.json",
            "v1.4.12": SERVICE_MODEL, "대조군": CONTROL, "1차_holdout": WORK / "holdout.json",
            "1차_고정": RULE_PATH, "엔진:risk_model": ML_ROOT / "src" / "model" / "risk_model.py",
            "엔진:multi_search": REPO_ROOT / "backend" / "src" / "core" / "multi_search.py",
            **{f"스크립트:{name}": scripts / f"{name}.py" for name in (
                "named_goods_product", "nameless_shared_threshold", "named_search_thresholds",
                "retrain_dec")}}


def command_freeze2(args) -> int:
    if RULE2_PATH.exists() and not args.force:
        print(f"거절: {RULE2_PATH} 가 있습니다", file=sys.stderr)
        return EXIT_REFUSED
    payload = {"시각": _now(), "설정_sha256": rule2_sha256(), "RULE2": RULE2,
               "V1412_REVIEW": V1412_REVIEW, "R0_KEEP": R0_KEEP, "NEW_VERSION": NEW_VERSION,
               "입력_sha256": {name: file_sha256(path) for name, path in frozen2_inputs().items()}}
    _write(RULE2_PATH, payload)
    _write(ATTEMPT2 / "rule2.json", payload)
    print(json.dumps({"설정_sha256": payload["설정_sha256"], "파일": str(RULE2_PATH)},
                     ensure_ascii=False))
    return 0


def check_frozen2() -> dict | None:
    if not RULE2_PATH.exists():
        print("거절: 먼저 freeze2", file=sys.stderr)
        return None
    frozen = json.loads(RULE2_PATH.read_text(encoding="utf-8"))
    if frozen["설정_sha256"] != rule2_sha256():
        print("거절: 2차 설정이 고정본과 다릅니다", file=sys.stderr)
        return None
    now = {name: file_sha256(path) for name, path in frozen2_inputs().items()}
    differ = [name for name, value in frozen["입력_sha256"].items() if now.get(name) != value]
    data = [name for name in differ if not name.startswith(("스크립트:", "엔진:"))]
    if data:
        print(f"거절: 입력이 고정본과 다릅니다 — {data}", file=sys.stderr)
        return None
    return {**frozen, "바뀐_스크립트": differ}


def command_capture2(args) -> int:
    """그 모델(v1412 또는 R0)의 엔진으로 두 대조군의 기준용만 — 후보마다 첫 판단 입력(Capture)과
    엔진 응답(등급·p·집합)."""
    import gzip
    import time

    from scripts import named_goods_product as ngp
    from scripts import nameless_shared_threshold as ns

    frozen = check_frozen2()
    if frozen is None:
        return EXIT_REFUSED
    path = SERVICE_MODEL if args.label == "v1412" else WORK / "R0.json"
    started = time.perf_counter()
    context = ns._context(path)  # noqa: SLF001
    ms = context["ms"]
    context["aliases"] = context.get("aliases") or context["nst"].load_aliases(
        context["nst"].DEFAULT_ALIASES)
    model = ms.state.model
    control = json.loads(CONTROL.read_text(encoding="utf-8"))
    capture = ngp.Capture(ms)
    try:
        named_rows = ngp.run_control(context, ngp.control_items(control, "기준용", None),
                                     {"지금": model}, capture)
        print(f"  이름 대조군 기준용 {len(named_rows)} ({time.perf_counter() - started:.0f}초)",
              flush=True)
        from scripts import named_search_thresholds as first

        a_by_key = {query.key: query for query in context["A"]}
        nameless_rows = []
        for item in ns.control_queries(control["대조군"], None, ns.REPEAT):
            if item["반"] != "기준용":
                continue
            source = a_by_key[item["키"]]
            cited, owners = first.a_relations(context, source)
            unrelated = first.unrelated_filter(context, owners, cited)
            image = context["service"](source.path.read_bytes())
            runs = [("이미지만", None, None)] + [
                ("이미지+업종", preset["id"], sorted(preset["유사군"])) for preset in item["업종"]]
            for mode, preset_id, codes in runs:
                entry = ngp.search(context, {"지금": model}, capture, image=image,
                                   goods_codes=codes)
                entry["무관"] = sorted(c for c in entry["지금"]["후보"] if unrelated(c))
                nameless_rows.append({"키": item["키"], "방식": mode, "업종_id": preset_id,
                                      "검색": entry})
    finally:
        capture.close()
    print(f"  이름 없는 대조군 기준용 {len(nameless_rows)} ({time.perf_counter() - started:.0f}초)",
          flush=True)
    out = ATTEMPT2 / f"capture_{args.label}.json.gz"
    out.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(out, "wt", encoding="utf-8") as handle:
        json.dump({"시각": _now(), "모델": model.get("version"), "모델_파일": str(path),
                   "이름_대조군_기준용": named_rows, "이름_없는_대조군_기준용": nameless_rows},
                  handle, ensure_ascii=False)
    print(f"→ {out} ({time.perf_counter() - started:.0f}초)")
    return 0


def _load_capture2(label: str) -> dict:
    import gzip

    with gzip.open(ATTEMPT2 / f"capture_{label}.json.gz", "rt", encoding="utf-8") as handle:
        return json.load(handle)


def engine_maxima(entries: list[tuple[dict, list[str]]], model: dict, key: str
                  ) -> tuple[list[float], dict]:
    """[(검색 항목, 쓸 후보 id)] → 그 집합 M_q 와 엔진 대조(첫 판단이 최종인 후보의 p)."""
    from src.model import risk_model as rm

    out, checked, mismatch, floored = [], 0, [], 0
    for entry, ids in entries:
        values = []
        for appno in ids:
            features = entry["특징"].get(appno)
            if features is None:
                continue
            result = rm.risk_score(features, model)
            if result.pattern != key:
                continue
            values.append(float(result.prob))
            engine = entry["지금"]["후보"].get(appno)
            if engine is None:
                continue
            if engine[2] == result.pattern:
                checked += 1
                if abs(float(engine[1]) - float(result.prob)) > 1e-6:
                    mismatch.append({"후보": appno, "엔진": engine[1], "계산": result.prob})
            else:
                floored += 1
        if values:
            out.append(max(values))
    return out, {"대조한_후보": checked, "어긋남": len(mismatch), "예": mismatch[:5],
                 "판단이_바뀐_후보(대조 안 함)": floored}


def set_entries(capture: dict, key: str) -> list[tuple[dict, list[str]]]:
    named = {k: (mode, with_image) for mode, k, with_image in NAMED_SETS}
    if key in named:
        mode, with_image = named[key]
        return [(row["방식"][mode], row["방식"][mode]["무관"] if with_image
                 else list(row["방식"][mode]["특징"]))
                for row in capture["이름_대조군_기준용"]]
    label = next(mode for mode, k, _ in NAMELESS_SETS if k == key)
    return [(row["검색"], row["검색"]["무관"]) for row in capture["이름_없는_대조군_기준용"]
            if row["방식"] == label]


def command_thresholds2(args) -> int:
    import copy

    from src.model import risk_model as rm

    from scripts import named_search_thresholds as first

    frozen = check_frozen2()
    if frozen is None:
        return EXIT_REFUSED
    base_cap, r0_cap = _load_capture2("v1412"), _load_capture2("R0")
    v1412, r0 = service_model(), json.loads((WORK / "R0.json").read_text(encoding="utf-8"))
    report: dict = {"시각": _now(), "설정_sha256": frozen["설정_sha256"],
                    "바뀐_스크립트": frozen["바뀐_스크립트"], "집합": {}}
    thresholds, stop = {}, None
    sets = [(key, "named") for _, key, _ in NAMED_SETS] + [(key, "nameless")
                                                           for _, key, _ in NAMELESS_SETS]
    for key, kind in sets:
        values_v, check_v = engine_maxima(set_entries(base_cap, key), v1412, key)
        values_r, check_r = engine_maxima(set_entries(r0_cap, key), r0, key)
        cut = V1412_REVIEW[kind]
        count = sum(1 for value in values_v if value >= cut)
        rate = count / len(values_v) if values_v else 0.0
        fitted, k, n = first.fit_cut(values_r, rate)
        review = round(float(fitted), 4) if fitted is not None else None
        keep = R0_KEEP[kind]
        ordered = review is not None and keep["주의"] < review < keep["위험"]
        thresholds[key] = {"주의": keep["주의"], "검토 권장": review, "위험": keep["위험"]}
        report["집합"][key] = {
            "v1.4.12": {"검토 권장": cut, "질의": len(values_v), "이상": count,
                        "비율": _r(rate), "엔진_대조": check_v},
            "R0": {"질의": len(values_r), "검토 권장": review, "k": k, "n": n,
                   "이상": sum(1 for value in values_r if review is not None and value >= review),
                   "1차_기준": (r0["grade_thresholds"]["검토 권장"] if kind == "named" else
                              r0[rm.NAMELESS_KEY][key.split(":", 1)[1]]["grade_thresholds"]
                              ["검토 권장"]),
                   "1차_기준_이상": sum(1 for value in values_r if value >= (
                       r0["grade_thresholds"]["검토 권장"] if kind == "named" else
                       r0[rm.NAMELESS_KEY][key.split(":", 1)[1]]["grade_thresholds"]["검토 권장"])),
                   "엔진_대조": check_r},
            "순서": ordered}
        if check_v["어긋남"] or check_r["어긋남"]:
            stop = stop or f"{key}: 엔진 점수와 계산이 어긋남"
        if not ordered:
            stop = stop or f"{key}: 기준 순서가 맞지 않음"
    report["기준"] = thresholds
    if stop:
        report["멈춤"] = stop
        _write(ATTEMPT2 / "thresholds2.json", report)
        print(json.dumps(report, ensure_ascii=False, indent=1)[:4000])
        return EXIT_STOP
    model = copy.deepcopy(r0)
    for _, key, _ in NAMED_SETS:
        model["patterns"][key]["grade_thresholds"] = dict(thresholds[key])
    model["grade_thresholds"] = dict(thresholds["base"])
    for _, key, short in NAMELESS_SETS:
        model[rm.NAMELESS_KEY][short]["grade_thresholds"] = dict(thresholds[key])
    model["version"] = NEW_VERSION
    model["meta"]["retrain_dec"].update({
        "plan": PLAN2, "attempt": 2, "rule2_sha256": frozen["설정_sha256"],
        "thresholds_attempt2": report["집합"]})
    rm.validate_model(model)
    report["결합_위반"] = rm.coupling_violations(model)
    _write(WORK / f"{PLAN2}.json", model)
    _write(ATTEMPT2 / "thresholds2.json", report)
    print(json.dumps({"기준": thresholds, "v1.4.12_비율": {
        k: v["v1.4.12"]["비율"] for k, v in report["집합"].items()}}, ensure_ascii=False))
    return 0


def command_judge2(args) -> int:
    frozen = check_frozen2()
    if frozen is None:
        return EXIT_REFUSED
    result = conditions(PLAN2)
    holdout = _load_json(WORK / "holdout.json") or {}
    first_r0, first_base = holdout["안"]["R0"], holdout["안"]["v1412"]
    result["⑤"] = {"AUC": first_r0["AUC"], "v1.4.12": first_base["AUC"],
                   "AUC(사건 가중)": first_r0["AUC(사건 가중)"], "행": first_r0["행"],
                   "1차_값": True,
                   "통과": first_r0["AUC"] >= first_base["AUC"] - 0.05 - 1e-9}
    passed = all(result.get(k, {}).get("통과") for k in ("①", "②", "③", "④", "⑤"))
    stop = (_load_json(ATTEMPT2 / "thresholds2.json") or {}).get("멈춤")
    payload = {"시각": _now(), "설정_sha256": frozen["설정_sha256"],
               "바뀐_스크립트": frozen["바뀐_스크립트"], "안": PLAN2, "조건": result,
               "기준_멈춤": stop, "통과": passed and not stop}
    _write(ATTEMPT2 / "judge2.json", payload)
    _write(WORK / "judge2.json", payload)
    print(json.dumps({"통과": payload["통과"],
                      "조건": {k: v.get("통과") for k, v in result.items()}}, ensure_ascii=False))
    return 0


# ---- 보고용 — v1.4.12 의 3차 전체 AUC(고르지 않음, 서비스 불변) ---------------------------------

AUC3_ROUNDS = 2000
AUC3_SEED = 0


def split_keys() -> dict[tuple[str, str], str]:
    """3차 행 → 나누기의 열쇠(trials_round3.split_key — family, 없으면 심판번호)."""
    from backend.scripts import trials_round3 as r3

    return {(row["심판번호"], row.get("상표B_번호") or ""): r3.split_key(row)
            for row in read_csv(LABELS) if (row.get("round") or "") == "3"}


def cluster_auc(prob, y, groups, *, rounds: int, seed: int) -> dict:
    """가중 없는 AUC 와 사건 단위(열쇠 묶음) 복원추출 퍼센타일 95% 구간 — 한 클래스만 뽑힌
    회차는 빼고 그 수를 적는다."""
    import numpy as np

    from scripts import train_risk_model_v14 as t4

    prob, y, groups = np.asarray(prob), np.asarray(y), np.asarray(groups)
    point = t4.weighted_auc(prob, y, np.ones(len(y)))
    keys = sorted(set(groups.tolist()))
    members = {key: np.flatnonzero(groups == key) for key in keys}
    rng = np.random.default_rng(seed)
    values, skipped = [], 0
    for _ in range(rounds):
        chosen = rng.integers(0, len(keys), len(keys))
        index = np.concatenate([members[keys[i]] for i in chosen])
        if y[index].min() == y[index].max():
            skipped += 1
            continue
        values.append(t4.weighted_auc(prob[index], y[index], np.ones(index.size)))
    values = np.asarray(values)
    return {"AUC": _r(point), "ci95": [_r(np.percentile(values, 2.5)),
                                       _r(np.percentile(values, 97.5))],
            "행": int(len(y)), "유사": int(y.sum()), "사건(열쇠)": len(keys),
            "부트스트랩": {"회차": rounds, "시드": seed, "한_클래스만_뽑혀_뺀_회차": skipped}}


def command_auc3(args) -> int:
    """v1.4.12 는 3차를 학습에 쓰지 않았다 — 3차 107행(학습용 86 + 확인용 21)이 모두 처음 보는
    데이터. holdout 과 같은 채점(rm.risk_score(t4.service_features(행), 모델).prob, 자기 패턴)으로
    AUC 와 사건 단위 부트스트랩 구간. holdout 명령·결과 파일은 건드리지 않는다(보고용)."""
    import numpy as np
    from src.model import risk_model as rm

    from scripts import train_risk_model_v14 as t4

    model = service_model()
    keys = split_keys()
    splits = round3_splits()
    train = t4.load_dataset(FEATURES, None)
    holdout = t4.load_dataset(HOLDOUT, None)
    third = [row for row in train.rows if row_key(row) in keys]
    third_out = [row for row in train.excluded if row_key(row) in keys]
    rows = third + holdout.rows
    excluded = third_out + list(holdout.excluded)

    def block(subset: list[dict]) -> dict:
        prob = [rm.risk_score(t4.service_features(row), model).prob for row in subset]
        y = [1.0 if row["최종라벨"] == "유사" else 0.0 for row in subset]
        groups = [keys[row_key(row)] for row in subset]
        return cluster_auc(prob, y, groups, rounds=AUC3_ROUNDS, seed=AUC3_SEED)

    def kinds(subset: list[dict]) -> dict:
        return dict(Counter(splits[row_key(row)]["수집종류"] for row in subset))

    payload = {
        "시각": _now(), "모델": model["version"],
        "채점": ("rm.risk_score(t4.service_features(행), 모델).prob — holdout 과 같은 식"
               "(자기 패턴)"),
        "3차_전체": {**block(rows), "수집종류": kinds(rows),
                   "뺀_행(이름도 이미지도 없음)": {"수": len(excluded),
                                            "수집종류": kinds(excluded)},
                   "나누기": dict(Counter(splits[row_key(row)]["나누기"] for row in rows))},
        "3차_확인용": {**block(holdout.rows), "수집종류": kinds(holdout.rows),
                    "뺀_행(이름도 이미지도 없음)": len(holdout.excluded)},
        "3차_학습용": {**block(third), "수집종류": kinds(third)},
    }
    _write(ARCHIVE / "auc3_v1412.json", payload)
    _write(WORK / "auc3_v1412.json", payload)
    print(json.dumps(payload, ensure_ascii=False, indent=1))
    return 0 if np.isfinite(payload["3차_전체"]["AUC"] or np.nan) else EXIT_STOP


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("split")
    freeze = sub.add_parser("freeze")
    freeze.add_argument("--force", action="store_true")
    train = sub.add_parser("train")
    train.add_argument("--plans", default="R0,R3")
    sub.add_parser("capture")
    thresholds = sub.add_parser("thresholds")
    thresholds.add_argument("--plan", required=True, choices=("R0", "R3"))
    fourb = sub.add_parser("fourb")
    fourb.add_argument("--force", action="store_true")
    fourb.add_argument("--variants", default="L,S")
    sub.add_parser("promote")
    evaluate = sub.add_parser("evaluate")
    evaluate.add_argument("--plan", required=True, choices=("v1412", *PLANS, PLAN2))
    evaluate.add_argument("--parts", default="pairs,capture,expect")
    sub.add_parser("holdout")
    sub.add_parser("judge")
    sub.add_parser("extras")
    freeze2 = sub.add_parser("freeze2")
    freeze2.add_argument("--force", action="store_true")
    capture2 = sub.add_parser("capture2")
    capture2.add_argument("--label", required=True, choices=("v1412", "R0"))
    sub.add_parser("thresholds2")
    sub.add_parser("judge2")
    sub.add_parser("auc3")
    inputs = sub.add_parser("inputs")
    inputs.add_argument("--variant", action="append",
                        help="이름=폴더 — 까닭을 나누려고 만든 중간 판(차례대로)")
    inputs.add_argument("--whatif", help="다시 만든 식별력 통계로 만든 학습 특징 폴더(보고만)")
    args = parser.parse_args(argv)
    return {"split": command_split, "inputs": command_inputs,
            "freeze": command_freeze, "train": command_train, "capture": command_capture,
            "thresholds": command_thresholds, "fourb": command_fourb, "promote": command_promote,
            "evaluate": command_evaluate, "holdout": command_holdout,
            "judge": command_judge, "extras": command_extras, "freeze2": command_freeze2,
            "capture2": command_capture2, "thresholds2": command_thresholds2,
            "judge2": command_judge2, "auc3": command_auc3}[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
