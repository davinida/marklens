"""계수·기준 항목 여섯의 시험(통합 모델 설계 §7-25) — 한계 정리 M-1·M-9·M-10·M-15·M-16·D-10 을
서비스 v1.4.14 를 기준으로 하나씩 재고, 결과를 보기 전에 고정한 조건을 맞춘 것만 넣는다. 12월
재학습(§7-22·§7-22-1)과 같은 틀 — 입력·안·조건·고르기를 먼저 파일로 고정하고 해시를 적는다.

    inputs        1절 — 학습 특징을 v1.4.14 규칙·LaBSE 관념·결합 규칙 2·3차 원문 이미지로 다시
                  만들어(pairs_features.py) 학습용·3차 확인용으로 나누고(§7-22 와 같은 나누기),
                  바뀐 행·서비스 판정과 같은지를 보고
    x3-sample     M-10 의 새 무관한 사전어(빈도표, 고정 전에 — 점수는 계산하지 않음)
    freeze        2절 — 조건·안·고르기를 파일로 적고 해시(있으면 거절)
    capture       v1.4.14 엔진으로 두 대조군 기준용의 후보 입력(등급 기준을 맞출 원자료)
    m9·m15·m16    그 안의 계수 JSON(기준까지)
    x3-score·x3-sheet·x3-threshold  M-10 — 점수 → 가린 판정표 → 1% 문턱(새 기준이면 JSON)
    d10           식별력 통계를 DB 1,469건으로 다시 만든 트리 + 그 통계의 학습 특징
    evaluate      안마다 ①–④ 의 원자료(v1.4.10–14 와 같은 도구 — 하위 프로세스)
    holdout       ⑤(참고) — 3차 확인용 AUC
    judge         안마다 조건 표·고르기(둘 이상 통과면 combo 를 먼저)
    combo         통과한 안을 함께 켠 것의 계수 JSON·환경

KIPRIS 호출 0. 학습 특징·고정 파일·안의 JSON 은 ml/data/trials/coef_dec/(데이터 저장소), 측정
원자료는 ~/marklens-archive/coef-dec/.
"""

from __future__ import annotations

import argparse
import copy
import gzip
import hashlib
import json
import math
import os
import random
import shutil
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

ML_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = ML_ROOT.parent
for _root in (ML_ROOT, REPO_ROOT):
    if str(_root) not in sys.path:
        sys.path.insert(0, str(_root))

from scripts import retrain_dec as rd  # noqa: E402

TRIALS = ML_ROOT / "data" / "trials"
WORK = TRIALS / "coef_dec"
ARCHIVE = Path.home() / "marklens-archive" / "coef-dec"
EVAL = ARCHIVE / "eval"
FEATURES_ALL = WORK / "pairs_features_all.csv"
FEATURES = WORK / "pairs_features.csv"  # 학습 = 1·2차 + 3차 학습용
EASY = WORK / "pairs_features_easy.csv"
HOLDOUT = WORK / "pairs_features_holdout3.csv"  # 3차 확인용 — 학습·기준에 쓰지 않음
EXTRA = WORK / "pairs_features_round3_extra.csv"
D10_WORK = WORK / "d10"  # D-10 의 학습 특징(같은 나누기)
D10_TREE = ARCHIVE / "d10_tree"  # D-10 — 지금 작업 트리 사본 + 다시 만든 식별력 통계
IMAGE_PAIRS = TRIALS / "round3_images" / "image_pairs_v1_all.csv"  # 1·2·3차 이미지 쌍
EASY_SOURCE = rd.WORK / "pairs_features_easy.csv"  # 쉬운 음성 700 의 쌍 목록(12월 재학습 입력)
SERVICE_MODEL = REPO_ROOT / "shared" / "model" / "risk_model_v1.4.14.json"
CONTROL = TRIALS / "named_search_thresholds_control.json"
RULE_PATH = WORK / "rule.json"
CAPTURE = ARCHIVE / "capture_v1414.json.gz"
M10_WORDS = WORK / "m10_words.json"
M10_SCORES = ARCHIVE / "m10_scores.json"
M10_SHEET = ARCHIVE / "m10_sheet.json"  # 가린 판정표(점수 없음)
M10_LABELS = ARCHIVE / "m10_labels.json"  # 판정(사람 대신 이 세션 — 점수를 보지 않고)
X3_BUNDLES = Path.home() / "marklens-archive" / "x3-scorer-20261129" / "bundles.json"
NEW_VERSION = "risk_model_v1.4.15"
PLANS = ("M9", "M10", "M15", "M16", "M1", "D10")
EXIT_STOP = 3
EXIT_REFUSED = 4
REVIEW_OR_ABOVE = ("검토 권장", "위험")
NAMED_SETS = rd.NAMED_SETS  # (방식, 집합, 이미지 방식)
DEMO = {"크린토피야": "F2", "스타벅수": "F1", "파리바게트": "F3", "블루커피": "S1"}
CONTROL_MODES = ("이름만", "이름+업종", "이름+이미지", "이름+이미지+업종")
M10_PER_LANGUAGE = 600
M10_SEED = 1
M10_MIN = 1000
M10_TOP_SHARE = 0.25
M10_RATE = 0.01
M10_BOOTSTRAP = 1000
M9_BOOTSTRAP = 1000
SEED = 0
TRIAL_ITEM = "descriptive_cap"

RULE = {
    "목적": (
        "한계 정리의 계수·기준 항목 여섯(M-1·M-9·M-10·M-15·M-16·D-10)을 서비스 v1.4.14 를 기준으로 "
        "하나씩 시험하고, 아래 조건을 맞춘 것만 넣는다. 맞춘 안이 없으면 v1.4.14 그대로."),
    "입력": (
        "학습 특징 ml/data/trials/coef_dec/pairs_features.csv = 1·2차 597행 + 3차 학습용(유사·"
        "비유사) — pairs_features.py --weak-run-version 2 --x3-scorer labse(엔진 규칙 v1.4.14·"
        "유명 예외 낱말 registry·엔진 식별력 모델·M-5② 는 질의 자리 유사군만)에 1·2·3차 이미지 쌍"
        "(round3_images/image_pairs_v1_all.csv — 3차 원문 이미지)을 넣어 만든 것. 쉬운 음성 700 은 "
        "12월 재학습 입력의 쌍 목록을 같은 설정으로 --refresh-easy. 나누기는 §7-22 와 같다"
        "(trials_round3.split_of — 3차 확인용 21행은 pairs_features_holdout3.csv 에 따로, 학습·"
        "등급 기준·중간 확인에 쓰지 않음). 대조군은 named_search_thresholds_control.json 그대로. "
        "pairs_features.py 의 LaBSE 관념 점수가 v1.4.13 x3_same_weak_cap 을 넘기지 않던 것을 "
        "서비스처럼 넘기게 고친 뒤 만들었다(고치기 전 22행이 서비스와 달랐음 — 고친 뒤 이름 "
        "있는 1,289행 모두 같음, inputs.json)."),
    "기준": (
        "지금 서비스 v1.4.14(shared/model/risk_model_v1.4.14.json·엔진 규칙 v1.4.14·저장소의 "
        "식별력 통계)를 아래 조건의 같은 도구로 다시 잰 값(evaluate --plan base, holdout). 안의 "
        "측정 전에 먼저 잰다."),
    "조건": {
        "①": ("인용상표 266쌍(표본 A) 검토 권장 이상 비율 ≥ 기준 − 1%p — model_leftovers_check.py "
              "pairs --features <그 안의 학습 특징>(M-1 은 cpairs 의 C'' 열). 266쌍이 아니면 "
              "멈춤."),
        "②": ("'위험' 정밀도(같은 출력의 분쟁 쌍 중 1·2차 행 — labels.csv round 3 심판번호를 뺀 "
              "491, 등급 위험 중 유사 비율, 가중 없음) ≥ 기준 − 0.01. 3차 학습용을 더한 값은 "
              "보고만."),
        "③": ("지어낸 이름 대조군 200(기준용 + 확인용) × 네 방식(이름만·이름+업종·이름+이미지·"
              "이름+이미지+업종)의 전체 등급 검토 권장 이상 수가 방식마다 기준 수보다 많지 않음 — "
              "x3_labse_check.py capture --parts scenarios,control,bundles."),
        "④": ("시연 넷(크린토피야·스타벅수·파리바게트·블루커피 — 같은 capture 의 시나리오 top_k 5 "
              "전체 등급)이 기준 등급보다 내려가지 않음, 비앤비 + 숙박 = 위험"
              "(model_leftovers_check.py expect ②)."),
        "⑤": ("참고 조건 — 3차 확인용 AUC(rm.risk_score(t4.service_features(행), 모델).prob, 자기 "
              "패턴, 가중 없음; 이름도 이미지도 없는 행은 빼고 수를 적음) ≥ 기준 − 0.05. 3차 확인용"
              "은 12월(§7-22)에 한 번 연 표본이라 넣을지는 ①–④ 로 정하고 ⑤ 는 통과·미달을 적기만 "
              "한다."),
    },
    "안": {
        "M9": (
            "관념 계수를 이름 있는 네 집합 공통 하나로(§7-22 남은 결정 5). 나머지 계수는 v1.4.14 "
            "그대로(offset = 그 집합의 v1.4.14 로짓), x3_diagnosis.fit_x3 로 β 하나 — 네 집합의 "
            "학습 행(Design.mask — 그 집합의 축이 관측된 이름 있는 행, R3 과 같은 행)을 이어 붙인 "
            "합, 사전분포 μ = v1.4.14 의 prior.mu.x3_d·σ = prior.sigma, β ≥ 0. 사건 묶음 "
            "부트스트랩 "
            "1,000(시드 0)은 보고만. 같은 β 를 네 집합에 더하므로 축 결합은 그대로(어기면 멈춤). "
            "등급 기준: 공통 검토 권장 = max(0.5059, 네 집합마다 fit_cut(그 안의 M_q, r)의 최댓값) "
            "— r = v1.4.14 의 그 집합 비율(지어낸 이름 대조군 기준용 100 의 그 집합 방식에서 M_q ≥ "
            "0.5059 인 질의 / M_q 가 있는 질의), M_q = 무관한 후보(이미지 방식은 인용상표·같은 "
            "출원인 "
            "뺌, 이름 방식은 모든 후보) 가운데 그 집합으로 채점되는 후보의 위험도 최댓값, 후보 "
            "입력은 "
            "v1.4.14 엔진 검색이 첫 판단에 쓴 것(capture). 주의 0.0902·위험 0.5902 그대로, 순서가 "
            "안 맞으면 멈춤. 이름 없는 계수·기준은 그대로."),
        "M10": (
            "관념 단독 기준(0.8665)을 더 큰 무관한 질의 묶음으로 다시 잰다 — 관념 점수 방식 3차 "
            "비교(§11)의 무관한 사전어와 같은 방법: 빈도표(wordfreq)에서 random.Random(1) 로 한글 "
            "600·영어 600(한글 2–4음절·영어 4–10자, zipf 3.5–5.0, 사전어 판정 통과, 한글은 끝 "
            "음절이 "
            "조사·어미 꼴 아님; DB 이름의 낱말·약한 낱말·지난 비교의 무관한 사전어 600 은 뺌). 질의"
            "마다 지금 서비스 관념 점수(semantic_search.labse_scores — 업종 없음)의 DB 이름 최고 "
            "점수. 뜻이 없다고 판정되는 질의는 뺌. 최고 점수 위쪽 25% 질의의 (질의, 최고 점수 DB "
            "이름) 짝을 점수 없이 섞은 판정표로 가린 판정(닿음 = 번역어·동의어·같은 대상, 조금 = "
            "같은 갈래·연상, 무관 — §11-3 기준)을 하고 닿음 질의를 뺀다. 남은 질의가 1,000 개 "
            "미만이면 멈춤. 1% 문턱 = 큰 순 ⌊0.01·n⌋+1 번째 값, 새 기준 = 그보다 큰 가장 작은 넷째 "
            "자리 수(0.8665 를 정한 방식). 부트스트랩 1,000(시드 0) 구간·2% 문턱은 보고만. 새 "
            "기준이 "
            "0.8665 와 같으면 바꿀 것이 없어 조건을 재지 않는다. 다르면 standalone_thresholds.x3_d "
            "만 바꾼 JSON 으로 조건을 잰다(후보 풀 하한 0.7552 는 그대로)."),
        "M15": (
            "이름+이미지+업종 질의의 상표명 없는 로고 후보 — 그 후보가 받는 이름 없는 이미지+업종 "
            "판단(noname:x2_whole+x4)의 검토 권장·위험 기준을 §7-6-2 와 같은 방법으로: 지어낸 이름 "
            "대조군 기준용 100 의 이름+이미지+업종 검색에서 질의마다 M_q = 무관한 "
            "후보(인용상표·같은 "
            "출원인 뺌) 가운데 noname:x2_whole+x4 로 채점되는 후보의 위험도 최댓값, fit_cut(검토 "
            "권장 10%·위험 2%), 지금 값(0.491·0.5724)보다 높을 때만 올림(주의 0.3677 그대로). "
            "엔진에 "
            "이 집합의 기준 자리는 하나라 이름 없는 이미지+업종 질의에도 같은 기준이 쓰인다 — 그 "
            "변화(이름 없는 대조군 기준용)는 보고만. 맞춘 값이 지금 값 이하면 바꿀 것이 없어 "
            "조건을 "
            "재지 않는다."),
        "M16": (
            "이름 있는 판단의 검토 권장 기준을 집합마다 — §7-6-1(1차 시도) 방법을 지금 데이터로: "
            "v1.4.14 엔진 검색의 지어낸 이름 대조군 기준용 100 에서 집합마다 M_q(M9 과 같은 정의), "
            "검토 권장 = fit_cut(M_q, 10%)(공통 0.5059 를 그 값으로 바꿈 — 내려갈 수 있다), 위험 = "
            "max(0.5902, fit_cut(M_q, 2%)), 주의 0.0902 그대로. patterns[집합].grade_thresholds 에 "
            "적고 최상위 grade_thresholds = base 의 것. 집합마다 주의 < 검토 권장 < 위험 이 아니면 "
            "멈춤. 입력을 더 넣어 등급이 내려가는 경우(§7-6-1 의 ③)는 보고만."),
        "M1": (
            "설명적 이름의 헛경고 — C'(§7-19)의 다른 좁히기 C''(src.descriptive_cap, 시험 항목 "
            "descriptive_cap — MARKLENS_RULES_ITEMS 로 v1.4.14 의 열아홉에 더해 켬). 질의 이름에 "
            "요부가 없고 그 쌍에서도 질의 쪽에 요부가 없으면 이름 있는 판단의 등급을 주의까지로 "
            "(업종 규칙 뒤, 이미지 판단과 견주기 전 — C' 와 같은 자리). 거의 같은 후보는 그대로: "
            "① 이름 전체·문자 종류별 부분(한글과 영문을 함께 쓴 이름의 한글 부분·영문 부분)의 모든 "
            "짝 가운데 통째 소리나 같은 문자끼리의 통째 철자가 0.8 이상 ② 후보의 붙여 쓴 꼴이 "
            "질의의 붙여 쓴 꼴을 품거나 후보의 통째 읽기가 질의의 통째 읽기를 품음(질의가 짧음 — "
            "한글 2음절 이하·영문과 숫자 3자 이하 — 이면 품음으로 보지 않음). 통째 소리·철자·읽기·"
            "길이 구간은 잠긴 유명 상표 모듈의 함수를 읽기만. 인용상표·분쟁 쌍은 cpairs 로(엔진과 "
            "같은 순서), 검색은 엔진으로. 계수·기준은 그대로."),
        "D10": (
            "식별력 통계를 DB 1,469건으로 다시 만든다 — 지금 작업 트리 사본(ml/data 링크)에서 "
            "distinctiveness_build.py(기본 인자 — 메타데이터 1,469·θ 그대로)로 token_stats.json·"
            "weak_tokens.json·report.md 를 다시 쓰고, 그 통계에 기대는 famous_tokens.json 은 "
            "famous_tokens_build.py check 가 다르면 build 로 다시. 잠긴 파일 조건: 그 트리에서 "
            "famous_registry.py check 가 저장된 등록부와 같아야 한다(다르면 잠긴 등록부를 고쳐야 "
            "하므로 넣을 수 없음 — 측정은 하고 보고). 그 트리에서 학습 특징을 입력과 같은 설정으로 "
            "다시 만들고(같은 나누기) 바뀐 행을 보고, 조건은 그 트리의 엔진·도구로. 계수·기준은 "
            "그대로."),
    },
    "함께_켜기": (
        "①–④ 를 넘은 안이 둘 이상이면 모두 함께 켠 것을 같은 도구로 잰다. 각 안을 따로 만든 "
        "그대로 합친다(계수·기준·규칙·통계 — 다시 맞추지 않음). 단 M9·M16 이 함께면 M16 방법을 M9 "
        "계수에 다시 적용한다(집합별 기준이 공통 기준을 대신함). D10 이 들면 D10 트리에서 잰다."),
    "고르기": (
        "안마다 ①–④ 를 모두 넘으면 통과(⑤ 는 참고, D10 은 잠긴 파일 조건도). 통과가 하나면 그 안, "
        "둘 이상이면 함께 켠 것이 ①–④ 를 넘을 때 함께, 못 넘으면 통과한 안 가운데 ① 비율이 높은 "
        "것(같으면 ② 가 높은 것, 그래도 같으면 이 표의 안 순서 M9·M10·M15·M16·M1·D10 의 앞) 하나. "
        "넣는 안이 계수·기준을 바꾸면 risk_model_v1.4.15(되돌리기 MARKLENS_RISK_MODEL="
        "shared/model/risk_model_v1.4.14.json), M1 이면 엔진 규칙 v1.4.15 의 항목, D10 이면 식별력 "
        "통계 산출물과 그 판 표시."),
    "멈춤": (
        "안의 학습이 수렴하지 않거나 등급 기준 순서가 맞지 않거나 축 결합을 어기면 그 안은 "
        "통과하지 "
        "못한 것으로 둔다(다른 안은 계속). 266쌍이 아니면 그 측정은 멈춤."),
    "보고만": (
        "설명적 이름 200 의 검토 권장 이상(name_words_check dump — 이름만·이름+업종), 확인 검색"
        "(3차 기준용 묶음 + 대조군)·시나리오 32 의 바뀐 것, 3차 학습용을 더한 '위험' 정밀도, M9 의 "
        "β 구간, M10 의 구간·2% 문턱, M15 의 이름 없는 대조군 변화, M16 의 '입력을 더 넣어 "
        "내려가는' "
        "격자, D10 의 통계·학습 특징 변화."),
}


# ---- 공통 --------------------------------------------------------------------------------------

def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _r(value, digits: int = 4):
    return None if value is None else round(float(value), digits)


def _write(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def _load(path: Path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def rule_sha256() -> str:
    text = json.dumps({"RULE": RULE, "NEW_VERSION": NEW_VERSION, "PLANS": PLANS},
                      ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def frozen_inputs() -> dict[str, Path]:
    scripts = ML_ROOT / "scripts"
    return {
        "학습_특징": FEATURES, "쉬운_음성": EASY, "3차_확인용(해시만)": HOLDOUT,
        "labels": rd.LABELS, "대조군": CONTROL, "v1.4.14": SERVICE_MODEL,
        "M10_사전어": M10_WORDS,
        **{f"스크립트:{name}": scripts / f"{name}.py" for name in (
            "pairs_features", "train_risk_model_v14", "x3_diagnosis", "x3_labse_check",
            "model_leftovers_check", "name_words_check", "named_search_thresholds",
            "named_goods_product", "nameless_shared_threshold", "distinctiveness_build",
            "famous_tokens_build", "retrain_dec", "coef_dec")},
        "엔진:risk_model": ML_ROOT / "src" / "model" / "risk_model.py",
        "엔진:multi_search": REPO_ROOT / "backend" / "src" / "core" / "multi_search.py",
        "엔진:descriptive_cap": ML_ROOT / "src" / "descriptive_cap.py",
        "엔진:rules": ML_ROOT / "src" / "rules.py",
    }


def command_freeze(args) -> int:
    if RULE_PATH.exists() and not args.force:
        print(f"거절: {RULE_PATH} 가 있습니다", file=sys.stderr)
        return EXIT_REFUSED
    missing = [name for name, path in frozen_inputs().items() if not path.exists()]
    if missing:
        print(f"거절: 입력이 없습니다 — {missing}", file=sys.stderr)
        return EXIT_REFUSED
    payload = {"시각": _now(), "설정_sha256": rule_sha256(), "RULE": RULE,
               "NEW_VERSION": NEW_VERSION, "PLANS": PLANS,
               "입력_sha256": {name: rd.file_sha256(path)
                             for name, path in frozen_inputs().items()}}
    _write(RULE_PATH, payload)
    _write(ARCHIVE / "rule.json", payload)
    print(json.dumps({"설정_sha256": payload["설정_sha256"], "파일": str(RULE_PATH)},
                     ensure_ascii=False))
    return 0


def check_frozen() -> dict | None:
    """고정본과 설정·데이터 입력이 같은가(스크립트·엔진이 바뀌었으면 적어 두기만)."""
    if not RULE_PATH.exists():
        print("거절: 먼저 freeze", file=sys.stderr)
        return None
    frozen = json.loads(RULE_PATH.read_text(encoding="utf-8"))
    if frozen["설정_sha256"] != rule_sha256():
        print("거절: 설정이 고정본과 다릅니다", file=sys.stderr)
        return None
    # 스크립트·엔진 파일은 없어도 된다(넣지 않은 시험 구현을 되돌린 뒤 — M-1 의 descriptive_cap)
    now = {name: (rd.file_sha256(path) if path.exists() else "(없음)")
           for name, path in frozen_inputs().items()}
    differ = [name for name, value in frozen["입력_sha256"].items() if now.get(name) != value]
    data = [name for name in differ if not name.startswith(("스크립트:", "엔진:"))]
    if data:
        print(f"거절: 입력이 고정본과 다릅니다 — {data}", file=sys.stderr)
        return None
    return {**frozen, "바뀐_스크립트": differ}


# ---- 1절 입력 ------------------------------------------------------------------------------------

def split_folder(folder: Path) -> dict:
    """pairs_features.csv(1·2·3차 전부)를 학습용·3차 확인용으로 — §7-22 와 같은 나누기."""
    source = folder / "pairs_features.csv"
    rows = rd.read_csv(source)
    fields = list(rows[0])
    splits = rd.round3_splits()
    train, holdout, extra = [], [], []
    for row in rows:
        info = splits.get(rd.row_key(row))
        if info is None:
            train.append(row)
            continue
        extra.append({"심판번호": row["심판번호"], "상대번호": row["상대번호"], **info})
        (holdout if info["나누기"] == "확인용" else train).append(row)
    source.rename(folder / "pairs_features_all.csv")
    rd.write_csv(folder / "pairs_features.csv", train, fields)
    rd.write_csv(folder / "pairs_features_holdout3.csv", holdout, fields)
    rd.write_csv(folder / "pairs_features_round3_extra.csv", extra,
                 ["심판번호", "상대번호", "나누기", "수집종류", "관념_하위유형"])
    return {"전체": len(rows), "학습": len(train), "3차_확인용": len(holdout),
            "3차_행": len(extra)}


def build_features(folder: Path, root: Path, easy_source: Path) -> dict:
    """그 트리(root)의 pairs_features.py 로 학습 특징·쉬운 음성을 만들고 나눈다(하위 프로세스 —
    그 트리의 코드·식별력 자료로)."""
    folder.mkdir(parents=True, exist_ok=True)
    for name in ("pairs_features.csv", "pairs_features_all.csv",
                 "pairs_features_holdout3.csv"):
        (folder / name).unlink(missing_ok=True)
    shutil.copyfile(easy_source, folder / "pairs_features_easy.csv")
    code = f"""
import sys
sys.path[:0] = [{str(root / 'ml')!r}, {str(root)!r}]
from scripts import pairs_features as pf
from scripts import trial_images_check as tc
common = ["--image-pairs", {str(IMAGE_PAIRS)!r}, "--out", {str(folder / 'pairs_features.csv')!r},
          "--weak-run-version", "2", "--x3-scorer", "labse"]
with tc.linked_base():
    code = pf.main(common)
    if code == 0:
        code = pf.main(["--refresh-easy", *common])
raise SystemExit(code)
"""
    env = {k: v for k, v in os.environ.items()
           if k not in ("MARKLENS_FAKE_ML", "MARKLENS_RULES", "MARKLENS_RULES_ITEMS")}
    log = folder / "build.log"
    with log.open("w", encoding="utf-8") as handle:
        result = subprocess.run([sys.executable, "-c", code], cwd=root, env=env, stdout=handle,
                                stderr=subprocess.STDOUT, check=False)
    if result.returncode:
        raise RuntimeError(f"학습 특징 만들기 실패({result.returncode}) — {log}")
    return split_folder(folder)


def service_check(rows: list[dict], easy_rows: list[dict]) -> dict:
    """학습 특징의 이름 축이 서비스 채점(compute_pair_axes — 질의 = 출원상표·쉬운 음성 A 의
    유사군, 후보 = 상대 표장의 유사군; 엔진 규칙 v1.4.14·LaBSE·결합 규칙 2·엔진 식별력 모델)과
    같은가."""
    from src import rules
    from src.axes import distinctiveness as dx
    from src.axes.pair_axes import compute_pair_axes

    from backend.src.core import config as service_config
    from scripts import pairs_features as pf

    distinct = dx.load_distinctiveness(engine=True)
    labels = {(r["심판번호"], r.get("상표B_번호") or ""): r for r in rd.read_csv(rd.LABELS)}
    label_rows = pf.read_csv(pf.DEFAULT_LABELS)
    db_records = pf.read_db_records(pf.DEFAULT_METADATA)
    easy_pairs = pf.easy_pair_goods(easy_rows, rows, label_rows, db_records)
    easy_goods = {rd.row_key(row): pair for row, pair in zip(easy_rows, easy_pairs)}
    diffs, checked = [], 0
    for row in rows + easy_rows:
        if not (row.get("이름A") and row.get("이름B")):
            continue
        if row.get("pair_source") == "trial":
            label = labels.get(rd.row_key(row), {})
            goods_a = pf._codes(label.get("goods_codes_this"))  # noqa: SLF001
            goods_b = pf._codes(label.get("goods_codes_prior"))  # noqa: SLF001
        else:
            goods_a, goods_b = easy_goods.get(rd.row_key(row), (None, None))
        axes = compute_pair_axes(row["이름A"], row["이름B"], model=distinct,
                                 goods_a=sorted(goods_a or ()) or None,
                                 goods_b=sorted(goods_b or ()) or None, weak_run_version=2,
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
            diffs.append({"열쇠": "·".join(rd.row_key(row)), "다름": bad})
    return {"견준_행": checked, "다른_행": len(diffs), "목록": diffs[:20],
            "엔진_규칙": rules.rules_mode(), "관념": service_config.X3_SCORER}


def command_inputs(args) -> int:
    started = time.perf_counter()
    counts = build_features(WORK, REPO_ROOT, EASY_SOURCE)
    print(f"  학습 특징 {counts} ({time.perf_counter() - started:.0f}초)", flush=True)
    full = rd.keyed(rd.read_csv(FEATURES_ALL))
    easy = rd.keyed(rd.read_csv(EASY))
    december = rd.keyed(rd.read_csv(rd.FEATURES_ALL))  # 12월 재학습 입력(v1.4.12, 3차 이미지 없음)
    images = rd.keyed(rd.read_csv(TRIALS / "round3_images" / "pairs_features_all.csv"))
    stored = rd.keyed(rd.read_csv(rd.STORED))
    old = {key for key in stored}
    payload: dict = {"시각": _now(), "나누기": counts}
    payload["12월 입력(v1.4.12) → 지금"] = {
        "분쟁_쌍(1·2차)": rd.changed({k: v for k, v in december.items() if k in old},
                                 {k: v for k, v in full.items() if k in old}),
        "3차": rd.changed({k: v for k, v in december.items() if k not in old},
                         {k: v for k, v in full.items() if k not in old}),
        "쉬운_음성": rd.changed(rd.keyed(rd.read_csv(EASY_SOURCE)), easy)}
    payload["3차 이미지 넣은 v1.4.12(perf/measure-dec) → 지금"] = {
        "분쟁_쌍(1·2차)": rd.changed({k: v for k, v in images.items() if k in old},
                                 {k: v for k, v in full.items() if k in old}),
        "3차": rd.changed({k: v for k, v in images.items() if k not in old},
                         {k: v for k, v in full.items() if k not in old})}
    splits = rd.round3_splits()
    third = [row for key, row in full.items() if key in splits]
    payload["3차"] = {
        "행": len(third),
        "나누기·라벨": dict(Counter(f"{splits[rd.row_key(r)]['나누기']}·{r['최종라벨']}"
                                for r in third)),
        "이름_축_있음": sum(1 for r in third if r.get("x1_d")),
        "이미지_있음": sum(1 for r in third if r.get("x2_whole")),
        "x4_있음": sum(1 for r in third if r.get("x4"))}
    payload["서비스와_같은가"] = service_check(list(full.values()), list(easy.values()))
    payload["걸린_시간_s"] = round(time.perf_counter() - started, 1)
    _write(ARCHIVE / "inputs.json", payload)
    _write(WORK / "inputs.json", payload)
    short = {"나누기": counts,
             "12월 → 지금": {k: v["바뀐_행"]
                          for k, v in payload["12월 입력(v1.4.12) → 지금"].items()},
             "3차 이미지 v1.4.12 → 지금": {
                 k: v["바뀐_행"] for k, v in
                 payload["3차 이미지 넣은 v1.4.12(perf/measure-dec) → 지금"].items()},
             "3차": payload["3차"],
             "서비스와_같은가": {k: v for k, v in payload["서비스와_같은가"].items()
                          if k != "목록"}}
    print(json.dumps(short, ensure_ascii=False, indent=1))
    return 0


# ---- M-10 사전어 ---------------------------------------------------------------------------------

def m10_banned() -> tuple[set[str], dict]:
    from scripts import x3_scorer_compare as xs

    records = xs.load_records()
    weak = {item["token"] for item in
            json.loads(xs.WEAK_TOKENS.read_text(encoding="utf-8"))["tokens"]}
    bundles = json.loads(X3_BUNDLES.read_text(encoding="utf-8"))
    used = ({item["질의"] for item in bundles["진단"]["다_무관한_사전어"]}
            | {item["질의"] for item in bundles["무관한_사전어_추가"]})
    tokens = xs.db_tokens(records)
    return tokens | weak | used, {"DB_낱말": len(tokens), "약한_낱말": len(weak),
                                  "지난_무관한_사전어": len(used)}


def command_x3_sample(args) -> int:
    from scripts import x3_scorer_compare as xs

    if M10_WORDS.exists() and not args.force:
        print(f"거절: {M10_WORDS} 가 있습니다", file=sys.stderr)
        return EXIT_REFUSED
    banned, counts = m10_banned()
    rng = random.Random(M10_SEED)
    words, pools = [], {}
    for language in ("ko", "en"):
        pool = xs.extra_pool(language, banned)
        pools[language] = len(pool)
        for word in rng.sample(pool, min(M10_PER_LANGUAGE, len(pool))):
            words.append({"질의": word, "언어": language})
    payload = {"시각": _now(), "방법": RULE["안"]["M10"], "뺀_것": counts, "후보_수": pools,
               "시드": M10_SEED, "질의": words}
    _write(M10_WORDS, payload)
    print(json.dumps({"질의": len(words), "후보_수": pools, "뺀_것": counts},
                     ensure_ascii=False))
    return 0


def command_x3_score(args) -> int:
    """질의마다 지금 서비스 관념 점수의 DB 이름 최고 점수(업종 없음) — 점수 파일은 판정이 끝날
    때까지 열지 않는다(판정표는 x3-sheet)."""
    from src.axes import x3_semantic as x3

    from backend.src.core import engine  # noqa: I001 — torch 를 faiss 보다 먼저
    from backend.src.core import semantic_search as ss

    if check_frozen() is None:
        return EXIT_REFUSED
    started = time.perf_counter()
    engine.load_all()  # 관념 캐시는 엔진이 준비된 뒤에만(semantic_search.load_all)
    ss.load_all()
    entries = list(ss.state.entries)
    distinct = ss._distinct()  # noqa: SLF001
    words = json.loads(M10_WORDS.read_text(encoding="utf-8"))["질의"]
    rows = []
    for item in words:
        word = item["질의"]
        split = distinct.split_goods_suffix(ss.compare_name(word))
        if not x3.has_meaning(split):
            rows.append({**item, "뜻": False})
            continue
        scores = ss.labse_scores(word, entries, None)
        best, index = -1.0, None
        for i, value in enumerate(scores):
            if value is not None and value > best:
                best, index = float(value), i
        rows.append({**item, "뜻": True, "최고": _r(best, 6),
                     "DB_이름": entries[index].name if index is not None else None,
                     "출원번호": entries[index].application_number if index is not None else None})
    payload = {"시각": _now(), "DB_이름": len(entries), "질의": rows,
               "걸린_시간_s": round(time.perf_counter() - started, 1)}
    _write(M10_SCORES, payload)
    print(json.dumps({"질의": len(rows), "뜻_없음": sum(1 for r in rows if not r["뜻"]),
                      "걸린_시간_s": payload["걸린_시간_s"]}, ensure_ascii=False))
    return 0


def m10_top(rows: list[dict]) -> list[dict]:
    scored = sorted((r for r in rows if r["뜻"]), key=lambda r: -r["최고"])
    count = math.floor(M10_TOP_SHARE * len(scored))
    cut = scored[count - 1]["최고"] if count else 1.0
    return [r for r in scored if r["최고"] >= cut]


def command_x3_sheet(args) -> int:
    """위쪽 25% 질의의 (질의, DB 이름) 짝 — 점수·순위 없이 시드 0 으로 섞은 판정표."""
    if check_frozen() is None:
        return EXIT_REFUSED
    rows = json.loads(M10_SCORES.read_text(encoding="utf-8"))["질의"]
    top = m10_top(rows)
    pairs = [{"질의": r["질의"], "이름": r["DB_이름"]} for r in top]
    random.Random(SEED).shuffle(pairs)
    sheet = [{"번호": i + 1, **pair} for i, pair in enumerate(pairs)]
    _write(M10_SHEET, {"시각": _now(), "기준": RULE["안"]["M10"], "짝": sheet})
    print(json.dumps({"짝": len(sheet), "파일": str(M10_SHEET)}, ensure_ascii=False))
    return 0


def command_x3_threshold(args) -> int:
    import numpy as np

    if check_frozen() is None:
        return EXIT_REFUSED
    rows = json.loads(M10_SCORES.read_text(encoding="utf-8"))["질의"]
    sheet = json.loads(M10_SHEET.read_text(encoding="utf-8"))["짝"]
    labels = json.loads(M10_LABELS.read_text(encoding="utf-8"))
    if len(labels) != len(sheet):
        print(f"거절: 판정 {len(labels)} ≠ 판정표 {len(sheet)}", file=sys.stderr)
        return EXIT_REFUSED
    touched = {item["질의"] for item in sheet if labels[str(item["번호"])]["표시"] == "닿음"}
    kept = [r for r in rows if r["뜻"] and r["질의"] not in touched]
    payload: dict = {"시각": _now(), "질의": len(rows),
                     "뜻_없음": sum(1 for r in rows if not r["뜻"]),
                     "판정표": len(sheet),
                     "판정": dict(Counter(labels[str(i["번호"])]["표시"] for i in sheet)),
                     "닿음_뺌": sorted(touched), "남은_질의": len(kept)}
    if len(kept) < M10_MIN:
        payload["멈춤"] = f"남은 질의 {len(kept)} < {M10_MIN}"
        _write(ARCHIVE / "M10" / "threshold.json", payload)
        print(json.dumps(payload, ensure_ascii=False))
        return EXIT_STOP
    values = np.sort(np.asarray([r["최고"] for r in kept]))[::-1]

    def cut(vals, rate):
        k = int(math.floor(rate * vals.size + 1e-9))
        return float(vals[min(k, vals.size - 1)]), k

    one, k = cut(values, M10_RATE)
    two, _ = cut(values, 0.02)
    new = round(math.floor(one * 10000 + 1e-9) / 10000 + 0.0001, 4)
    rng = np.random.default_rng(SEED)
    draws = [cut(np.sort(rng.choice(values, values.size, replace=True))[::-1], M10_RATE)[0]
             for _ in range(M10_BOOTSTRAP)]
    current = float(json.loads(SERVICE_MODEL.read_text(encoding="utf-8"))
                    ["standalone_thresholds"]["x3_d"])
    over = [r for r in kept if r["최고"] >= new]
    payload.update({
        "1%_문턱": _r(one, 6), "k": k, "새_기준": new, "지금_기준": current,
        "1%_구간(부트스트랩)": [_r(np.percentile(draws, 2.5), 4),
                            _r(np.percentile(draws, 97.5), 4)],
        "2%_문턱": _r(two, 6),
        "새_기준_이상_질의": [{"질의": r["질의"], "DB_이름": r["DB_이름"], "최고": r["최고"]}
                         for r in over],
        "지금_기준_이상_질의": sum(1 for r in kept if r["최고"] >= current),
        "바뀜": new != current})
    if new != current:
        model = json.loads(SERVICE_MODEL.read_text(encoding="utf-8"))
        model["standalone_thresholds"]["x3_d"] = new
        model["version"] = NEW_VERSION
        model.setdefault("meta", {})["coef_dec"] = {"plan": "M10", "derived_from":
                                                    "risk_model_v1.4.14", "x3_standalone": new}
        _write(WORK / "M10.json", model)
    _write(ARCHIVE / "M10" / "threshold.json", payload)
    _write(WORK / "m10_threshold.json", payload)
    print(json.dumps({k: v for k, v in payload.items()
                      if k not in ("닿음_뺌", "새_기준_이상_질의")}, ensure_ascii=False))
    return 0


# ---- 대조군 원자료(등급 기준) --------------------------------------------------------------------

def command_capture(args) -> int:
    """v1.4.14 엔진으로 지어낸 이름 대조군 기준용 100 × 네 방식, 이름 없는 대조군 기준용(표본 A
    저유사 이미지 46 × (이미지만 1 + 업종 세트 10)) — 후보마다 첫 판단 입력과 엔진 응답
    (retrain_dec capture2 와 같은 방법)."""
    from scripts import named_goods_product as ngp
    from scripts import named_search_thresholds as first
    from scripts import nameless_shared_threshold as ns

    if check_frozen() is None:
        return EXIT_REFUSED
    started = time.perf_counter()
    context = ns._context(SERVICE_MODEL)  # noqa: SLF001
    ms = context["ms"]
    if ms.state.model.get("version") != "risk_model_v1.4.14":
        print("거절: 엔진 모델이 v1.4.14 가 아님", file=sys.stderr)
        return EXIT_REFUSED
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
    CAPTURE.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(CAPTURE, "wt", encoding="utf-8") as handle:
        json.dump({"시각": _now(), "모델": model.get("version"),
                   "이름_대조군_기준용": named_rows, "이름_없는_대조군_기준용": nameless_rows},
                  handle, ensure_ascii=False)
    print(f"→ {CAPTURE} ({time.perf_counter() - started:.0f}초)")
    return 0


def load_capture() -> dict:
    with gzip.open(CAPTURE, "rt", encoding="utf-8") as handle:
        return json.load(handle)


def named_entries(capture: dict, mode: str, with_image: bool) -> list[tuple[dict, list[str]]]:
    return [(row["방식"][mode], row["방식"][mode]["무관"] if with_image
             else list(row["방식"][mode]["특징"])) for row in capture["이름_대조군_기준용"]]


def maxima(entries, model: dict, key: str) -> tuple[list[float], dict]:
    return rd.engine_maxima(entries, model, key)


def service_model() -> dict:
    from src.model import risk_model as rm

    return rm.validate_model(json.loads(SERVICE_MODEL.read_text(encoding="utf-8")))


def with_meta(model: dict, plan: str, frozen: dict, **extra) -> dict:
    out = copy.deepcopy(model)
    out["version"] = NEW_VERSION
    out.setdefault("meta", {})["coef_dec"] = {"plan": plan, "derived_from": "risk_model_v1.4.14",
                                              "rule_sha256": frozen["설정_sha256"], **extra}
    return out


# ---- M-9 -----------------------------------------------------------------------------------------

def train_m9(features: Path = FEATURES, easy: Path = EASY) -> tuple[dict, dict]:
    import numpy as np
    from src.model import risk_model as rm

    from scripts import train_risk_model as tr
    from scripts import train_risk_model_v14 as t4
    from scripts import x3_diagnosis as xd

    base = service_model()
    rows = t4.load_dataset(features, easy).rows
    a = t4.arrays(rows)
    keys, _ = t4.choose_nameless_keys(rows, a, tr.MIN_PATTERN_MINORITY)
    design = t4.Design(rows, structure="v1.4", nameless_keys=keys)
    fixed = rd.fixed_from(design, base, tuple(design.named_keys))
    prior = base.get("prior") or {}
    mu = float(prior["mu"]["x3_d"])
    sigma = float(prior.get("sigma") or 1.0)
    offsets, xs, ys, ws, index = [], [], [], [], []
    blocks = {}
    for key in design.named_keys:
        names = design.names[key]
        mask = design.mask[key]
        coef, intercept = fixed[key]
        column = names.index("x3_d")
        if coef[column] != 0.0:
            raise ValueError(f"{key} 의 지금 관념 계수가 0 이 아닙니다")
        offsets.append(design.X[key][mask] @ coef + intercept)
        xs.append(design.X[key][mask][:, column])
        ys.append(a["y"][mask])
        ws.append(a["fit_weight"][mask])
        index.append(np.flatnonzero(mask))
        blocks[key] = {"행": int(mask.sum()), "분쟁_쌍": int((mask & a["trial"]).sum()),
                       "관념_값_있는_행": int((design.X[key][mask][:, column] > 0).sum())}
    offset, x, y, w = map(np.concatenate, (offsets, xs, ys, ws))
    rows_index = np.concatenate(index)
    beta = xd.fit_x3(offset, x, y, w, mu=mu, sigma=sigma)
    boot = t4.Bootstrap(a["groups"], M9_BOOTSTRAP, SEED)
    draws = np.asarray([xd.fit_x3(offset, x, y, w * counts[rows_index], mu=mu, sigma=sigma)
                        for counts in boot.draws])
    model = copy.deepcopy(base)
    value = round(beta, 4) + 0.0
    for key in design.named_keys:
        model["patterns"][key]["coefficients"]["x3_d"] = value
    reference = model["patterns"][model["reference_pattern"]]
    model["coefficients"] = dict(reference["coefficients"])
    report = {"사전분포": {"mu": mu, "sigma": sigma}, "집합": blocks,
              "합친_행": int(offset.size), "β": _r(beta, 6), "β_넷째_자리": value,
              "ci95": [_r(np.percentile(draws, 2.5)), _r(np.percentile(draws, 97.5))],
              "0에_붙는_비율": _r(float(np.mean(draws < xd.ZERO)))}
    rm.validate_model(model)
    report["결합_위반"] = rm.coupling_violations(model)
    report["단조_위반"] = {key: rm.monotone_violations(block["coefficients"])
                       for key, block in model["patterns"].items()}
    return model, report


def m9_thresholds(model: dict, capture: dict, *, v1414: dict) -> dict:
    from scripts import named_search_thresholds as first

    keep = v1414["grade_thresholds"]
    current = float(keep["검토 권장"])
    detail, fits = {}, []
    for mode, key, with_image in NAMED_SETS:
        entries = named_entries(capture, mode, with_image)
        values_v, check = maxima(entries, v1414, key)
        values_m, _ = maxima(entries, model, key)
        rate = (sum(1 for v in values_v if v >= current) / len(values_v)) if values_v else 0.0
        fitted, k, n = first.fit_cut(values_m, rate)
        fits.append(fitted if fitted is not None else 0.0)
        detail[key] = {"방식": mode, "v1.4.14_비율": _r(rate), "v1.4.14_이상": sum(
            1 for v in values_v if v >= current), "질의": len(values_v), "맞춘_값": fitted,
            "k": k, "n": n, "엔진_대조(v1.4.14)": check}
    review = round(max([current] + fits), 4)
    thresholds = {"주의": float(keep["주의"]), "검토 권장": review, "위험": float(keep["위험"])}
    return {"기준": thresholds, "집합": detail, "순서": first.ordered(thresholds)}


def command_m9(args) -> int:
    frozen = check_frozen()
    if frozen is None:
        return EXIT_REFUSED
    model, report = train_m9()
    if report["결합_위반"] or any(report["단조_위반"].values()):
        report["멈춤"] = "축 결합 또는 단조를 어김"
    thresholds = m9_thresholds(model, load_capture(), v1414=service_model())
    report["등급_기준"] = thresholds
    if not thresholds["순서"]:
        report["멈춤"] = report.get("멈춤") or "등급 기준 순서가 맞지 않음"
    model["grade_thresholds"] = thresholds["기준"]
    model = with_meta(model, "M9", frozen, x3_common=report["β_넷째_자리"],
                      x3_ci95=report["ci95"], review_threshold=thresholds["기준"]["검토 권장"])
    _write(ARCHIVE / "M9" / "train.json", report)
    _write(WORK / "M9_report.json", report)
    if "멈춤" not in report:
        _write(WORK / "M9.json", model)
    print(json.dumps({k: v for k, v in report.items() if k != "등급_기준"} | {
        "기준": thresholds["기준"]}, ensure_ascii=False))
    return 0 if "멈춤" not in report else EXIT_STOP


# ---- M-16 ----------------------------------------------------------------------------------------

def m16_thresholds(model: dict, capture: dict) -> dict:
    from scripts import named_search_thresholds as first

    keep = service_model()["grade_thresholds"]
    out, ordered = {}, True
    for mode, key, with_image in NAMED_SETS:
        values, check = maxima(named_entries(capture, mode, with_image), model, key)
        review, k, n = first.fit_cut(values, first.TARGETS["검토 권장"])
        risk, k2, _ = first.fit_cut(values, first.TARGETS["위험"])
        cuts = {"주의": float(keep["주의"]), "검토 권장": review,
                "위험": round(max(float(keep["위험"]), float(risk or 0.0)), 4)}
        good = review is not None and first.ordered(cuts)
        ordered = ordered and good
        out[key] = {"방식": mode, "기준": cuts, "k": k, "n": n, "위험_맞춘_값": risk,
                    "위험_k": k2, "순서": good, "엔진_대조": check}
    return {"집합": out, "순서": ordered}


def command_m16(args) -> int:
    frozen = check_frozen()
    if frozen is None:
        return EXIT_REFUSED
    base = service_model()
    found = m16_thresholds(base, load_capture())
    report = {"시각": _now(), **found}
    if not found["순서"]:
        report["멈춤"] = "집합의 기준 순서가 맞지 않음"
    model = copy.deepcopy(base)
    for _, key, _ in NAMED_SETS:
        model["patterns"][key]["grade_thresholds"] = dict(found["집합"][key]["기준"])
    model["grade_thresholds"] = dict(found["집합"]["base"]["기준"])
    model = with_meta(model, "M16", frozen, named_thresholds={
        key: found["집합"][key]["기준"] for _, key, _ in NAMED_SETS})
    report["입력을_더해_내려감(보고만)"] = monotone_grid(model)
    _write(ARCHIVE / "M16" / "thresholds.json", report)
    _write(WORK / "M16_report.json", report)
    if "멈춤" not in report:
        _write(WORK / "M16.json", model)
    print(json.dumps({k: {kk: vv["기준"] for kk, vv in v.items()} if k == "집합" else v
                      for k, v in report.items()}, ensure_ascii=False))
    return 0 if "멈춤" not in report else EXIT_STOP


def monotone_grid(model: dict) -> dict:
    """§7-6-1 의 ③(보고만) — 문자계 격자(이름 축 0–1 의 0.1 간격, 요부 있음·없음)에서 업종(겹침
    0·0.5·1)이나 이미지(0–1)를 더해 이름 있는 최종 등급이 내려가는 조합 수."""
    from src.model import risk_model as rm

    from scripts import named_goods_product as ngp

    steps = [round(i / 10, 1) for i in range(11)]
    down, total = Counter(), Counter()
    for s in steps:
        for distinct in (True, False):
            base = {"x1_d": s, "x2_text_d": s, "x3_d": None, "has_meaning_both": False,
                    "has_distinctive_part_a": distinct, "has_distinctive_part_b": distinct,
                    "x4": None, "x2_whole": None, "mark_type": "문자"}
            grade = ngp.engine_grade(base, model)
            for x4 in (0.0, 0.5, 1.0):
                total["업종"] += 1
                if rm.GRADES.index(ngp.engine_grade({**base, "x4": x4}, model)) < \
                        rm.GRADES.index(grade):
                    down["업종"] += 1
            for img in steps:
                total["이미지"] += 1
                other = {**base, "x2_whole": img, "mark_type": "결합-문자요부"}
                if rm.GRADES.index(ngp.engine_grade(other, model)) < rm.GRADES.index(grade):
                    down["이미지"] += 1
    return {"내려감": dict(down), "조합": dict(total)}


# ---- M-15 ----------------------------------------------------------------------------------------

NAMELESS_GOODS = "noname:x2_whole+x4"


def command_m15(args) -> int:
    from src.model import risk_model as rm

    from scripts import named_search_thresholds as first

    frozen = check_frozen()
    if frozen is None:
        return EXIT_REFUSED
    base = service_model()
    capture = load_capture()
    current = dict(base[rm.NAMELESS_KEY]["x2_whole+x4"]["grade_thresholds"])
    values, check = maxima(named_entries(capture, "이름+이미지+업종", True), base,
                           NAMELESS_GOODS)
    review, k, n = first.fit_cut(values, first.TARGETS["검토 권장"])
    risk, k2, _ = first.fit_cut(values, first.TARGETS["위험"])
    new = {"주의": float(current["주의"]),
           "검토 권장": round(max(float(current["검토 권장"]), float(review or 0.0)), 4),
           "위험": round(max(float(current["위험"]), float(risk or 0.0)), 4)}
    report = {"시각": _now(), "지금": current, "맞춘_값": {"검토 권장": review, "위험": risk},
              "k": [k, k2], "n": n, "질의(M_q 있음)": len(values),
              "지금_기준_이상(검토 권장)": sum(1 for v in values if v >= current["검토 권장"]),
              "엔진_대조": check, "새_기준": new, "바뀜": new != current,
              "순서": first.ordered(new)}
    nameless_values, _ = maxima(
        [(row["검색"], row["검색"]["무관"]) for row in capture["이름_없는_대조군_기준용"]
         if row["방식"] == "이미지+업종"], base, NAMELESS_GOODS)
    report["이름_없는_대조군_기준용(보고만)"] = {
        "질의": len(nameless_values),
        "지금_기준_이상": sum(1 for v in nameless_values if v >= current["검토 권장"]),
        "새_기준_이상": sum(1 for v in nameless_values if v >= new["검토 권장"])}
    if not report["순서"]:
        report["멈춤"] = "기준 순서가 맞지 않음"
    if new != current and "멈춤" not in report:
        model = copy.deepcopy(base)
        model[rm.NAMELESS_KEY]["x2_whole+x4"]["grade_thresholds"] = new
        _write(WORK / "M15.json", with_meta(model, "M15", frozen, nameless_goods_thresholds=new))
    _write(ARCHIVE / "M15" / "thresholds.json", report)
    _write(WORK / "M15_report.json", report)
    print(json.dumps({k: v for k, v in report.items() if k != "엔진_대조"}, ensure_ascii=False))
    return 0 if "멈춤" not in report else EXIT_STOP


# ---- D-10 ----------------------------------------------------------------------------------------

TREE_PARTS = ("ml/src", "ml/scripts", "backend", "shared", "scripts/check_backend_image.py",
              "pyproject.toml")


def make_tree(tree: Path) -> None:
    """지금 작업 트리의 코드·shared 사본 + ml/data 링크(ml/data·__pycache__ 는 복사하지 않음)."""
    if tree.exists():
        shutil.rmtree(tree)
    tree.mkdir(parents=True)
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache")
    for part in TREE_PARTS:
        source = REPO_ROOT / part
        target = tree / part
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            shutil.copytree(source, target, ignore=ignore, symlinks=True)
        else:
            shutil.copy2(source, target)
    (tree / "ml" / "data").symlink_to(ML_ROOT / "data")


def _run(command: list[str], cwd: Path, log: Path, env: dict | None = None) -> int:
    log.parent.mkdir(parents=True, exist_ok=True)
    base = {k: v for k, v in os.environ.items() if k != "MARKLENS_FAKE_ML"}
    with log.open("w", encoding="utf-8") as handle:
        return subprocess.run(command, cwd=cwd, env={**base, **(env or {})}, stdout=handle,
                              stderr=subprocess.STDOUT, check=False).returncode


def command_d10(args) -> int:
    if check_frozen() is None:
        return EXIT_REFUSED
    started = time.perf_counter()
    out = ARCHIVE / "D10"
    make_tree(D10_TREE)
    stats_dir = D10_TREE / "shared" / "distinctiveness"
    before = {name: rd.file_sha256(stats_dir / name)
              for name in ("token_stats.json", "weak_tokens.json", "report.md",
                           "famous_tokens.json")}
    old_weak = json.loads((stats_dir / "weak_tokens.json").read_text(encoding="utf-8"))
    old_stats = json.loads((stats_dir / "token_stats.json").read_text(encoding="utf-8"))
    py = sys.executable
    codes = {"build": _run([py, "ml/scripts/distinctiveness_build.py"], D10_TREE,
                           out / "build.log")}
    codes["famous_tokens_check"] = _run([py, "ml/scripts/famous_tokens_build.py", "check"],
                                        D10_TREE, out / "famous_tokens_check.log")
    if codes["famous_tokens_check"] == 1:
        codes["famous_tokens_build"] = _run([py, "ml/scripts/famous_tokens_build.py", "build"],
                                            D10_TREE, out / "famous_tokens_build.log")
    codes["famous_registry_check"] = _run([py, "ml/scripts/famous_registry.py", "check"],
                                          D10_TREE, out / "famous_registry_check.log")
    after = {name: rd.file_sha256(stats_dir / name) for name in before}
    new_weak = json.loads((stats_dir / "weak_tokens.json").read_text(encoding="utf-8"))
    new_stats = json.loads((stats_dir / "token_stats.json").read_text(encoding="utf-8"))
    old_tokens, new_tokens = old_stats["tokens"], new_stats["tokens"]
    weak_old = {item["token"] for item in old_weak["tokens"]}
    weak_new = {item["token"] for item in new_weak["tokens"]}
    report: dict = {
        "시각": _now(), "종료_코드": codes,
        "바뀐_파일": [name for name in before if before[name] != after[name]],
        "통계_meta": {"전": old_stats.get("meta"), "후": new_stats.get("meta")},
        "token_stats": {"전": len(old_tokens), "후": len(new_tokens),
                        "수가_다른_토큰": sum(1 for t in set(old_tokens) | set(new_tokens)
                                         if old_tokens.get(t) != new_tokens.get(t))},
        "약한_토큰": {"전": len(weak_old), "후": len(weak_new),
                   "더해진": sorted(weak_new - weak_old)[:60],
                   "빠진": sorted(weak_old - weak_new)[:60]},
        "잠긴_파일_조건(등록부 다시 만들기 = 저장본)": codes["famous_registry_check"] == 0}
    if codes["build"]:
        report["멈춤"] = "통계 다시 만들기 실패"
    else:
        report["학습_특징"] = build_features(D10_WORK, D10_TREE, EASY_SOURCE)
        report["학습_특징_바뀐_행"] = {
            "분쟁_쌍(1·2·3차)": rd.changed(rd.keyed(rd.read_csv(FEATURES_ALL)),
                                       rd.keyed(rd.read_csv(D10_WORK / "pairs_features_all.csv"))),
            "쉬운_음성": rd.changed(rd.keyed(rd.read_csv(EASY)),
                                rd.keyed(rd.read_csv(D10_WORK / "pairs_features_easy.csv")))}
        for name in ("token_stats.json", "weak_tokens.json", "report.md", "famous_tokens.json"):
            shutil.copyfile(stats_dir / name, out / name)
    report["걸린_시간_s"] = round(time.perf_counter() - started, 1)
    _write(out / "d10.json", report)
    _write(WORK / "d10_report.json", {k: v for k, v in report.items()})
    print(json.dumps({k: (v if k not in ("학습_특징_바뀐_행",) else
                          {kk: vv["바뀐_행"] for kk, vv in v.items()})
                      for k, v in report.items() if k != "통계_meta"}, ensure_ascii=False,
                     indent=1)[:5000])
    return 0 if "멈춤" not in report else EXIT_STOP


# ---- 함께 켜기 -----------------------------------------------------------------------------------

COMBO = "COMBO"


def combo_plans() -> list[str]:
    return list((_load(ARCHIVE / "combo_plans.json") or {}).get("안") or [])


def command_combo(args) -> int:
    """통과한 안을 함께 켠 계수 JSON — 각 안을 만든 그대로 합친다(M9·M16 이 함께면 M16 방법을 M9
    계수에)."""
    from src.model import risk_model as rm

    frozen = check_frozen()
    if frozen is None:
        return EXIT_REFUSED
    plans = [p for p in PLANS if p in args.plans.split(",")]
    if len(plans) < 2:
        print("거절: 함께 켤 안이 둘 미만", file=sys.stderr)
        return EXIT_REFUSED
    model = copy.deepcopy(service_model())
    notes = {}
    if "M9" in plans:
        m9 = json.loads((WORK / "M9.json").read_text(encoding="utf-8"))
        for key in m9["patterns"]:
            model["patterns"][key]["coefficients"] = dict(m9["patterns"][key]["coefficients"])
        model["coefficients"] = dict(m9["coefficients"])
        model["grade_thresholds"] = dict(m9["grade_thresholds"])
    if "M16" in plans:
        found = m16_thresholds(model, load_capture())
        notes["M16_다시_맞춤"] = {k: v["기준"] for k, v in found["집합"].items()}
        if not found["순서"]:
            print("멈춤: 함께 켠 M16 기준 순서가 맞지 않음", file=sys.stderr)
            return EXIT_STOP
        for _, key, _ in NAMED_SETS:
            model["patterns"][key]["grade_thresholds"] = dict(found["집합"][key]["기준"])
        model["grade_thresholds"] = dict(found["집합"]["base"]["기준"])
    if "M15" in plans:
        m15 = json.loads((WORK / "M15.json").read_text(encoding="utf-8"))
        model[rm.NAMELESS_KEY]["x2_whole+x4"]["grade_thresholds"] = dict(
            m15[rm.NAMELESS_KEY]["x2_whole+x4"]["grade_thresholds"])
    if "M10" in plans:
        m10 = json.loads((WORK / "M10.json").read_text(encoding="utf-8"))
        model["standalone_thresholds"]["x3_d"] = m10["standalone_thresholds"]["x3_d"]
    rm.validate_model(model)
    model = with_meta(model, COMBO, frozen, plans=plans, **notes)
    _write(WORK / f"{COMBO}.json", model)
    _write(ARCHIVE / "combo_plans.json", {"시각": _now(), "안": plans, **notes})
    print(json.dumps({"안": plans, **notes}, ensure_ascii=False))
    return 0


# ---- 평가(①–④ 원자료) --------------------------------------------------------------------------

def plan_setup(plan: str) -> dict:
    """(모델 파일, 트리, 학습 특징 폴더, 추가 환경) — 측정 하위 프로세스가 쓸 것."""
    from src import rules

    items = ",".join((*rules.ITEMS, TRIAL_ITEM))
    if plan == "base":
        return {"model": SERVICE_MODEL, "tree": REPO_ROOT, "features": WORK, "env": {}}
    if plan in ("M9", "M10", "M15", "M16"):
        return {"model": WORK / f"{plan}.json", "tree": REPO_ROOT, "features": WORK, "env": {}}
    if plan == "M1":
        return {"model": SERVICE_MODEL, "tree": REPO_ROOT, "features": WORK,
                "env": {"MARKLENS_RULES_ITEMS": items}, "cpairs": True}
    if plan == "D10":
        return {"model": D10_TREE / "shared" / "model" / "risk_model_v1.4.14.json",
                "tree": D10_TREE, "features": D10_WORK, "env": {}}
    if plan == COMBO:
        plans = combo_plans()
        tree = D10_TREE if "D10" in plans else REPO_ROOT
        return {"model": WORK / f"{COMBO}.json", "tree": tree,
                "features": D10_WORK if "D10" in plans else WORK,
                "env": {"MARKLENS_RULES_ITEMS": items} if "M1" in plans else {},
                "cpairs": "M1" in plans}
    raise ValueError(plan)


def cpairs_to_pairs(plan: str) -> None:
    """cpairs 의 C'' 열을 pairs 와 같은 꼴(인용상표·분쟁 쌍의 등급)로."""
    data = json.loads((EVAL / f"{plan}_cpairs.json").read_text(encoding="utf-8"))
    cited = [{**{k: row.get(k) for k in ("심판번호", "쌍키", "라벨", "이름A", "이름B")},
              "등급": row["C''"], "K": row["K"]} for row in data["인용상표"]]
    disputes = [{**{k: row.get(k) for k in ("심판번호", "쌍키", "유사", "가중", "기준용")},
                 "등급": row["C''"], "K": row["K"]} for row in data["분쟁_쌍"]]
    _write(EVAL / f"{plan}_pairs.json", {"meta": {"출처": f"{plan}_cpairs.json 의 C'' 열",
                                                  "모델": data.get("모델")},
                                         "인용상표": cited, "분쟁_쌍": disputes})


def command_evaluate(args) -> int:
    if check_frozen() is None:
        return EXIT_REFUSED
    plan = args.plan
    setup = plan_setup(plan)
    tree, py = setup["tree"], sys.executable
    scripts = tree / "ml" / "scripts"
    env = {"MARKLENS_RISK_MODEL": str(setup["model"]), **setup["env"]}
    codes = {}
    parts = args.parts.split(",")
    if "pairs" in parts:
        if setup.get("cpairs"):
            codes["cpairs"] = _run([py, str(scripts / "model_leftovers_check.py"), "cpairs",
                                    "--root", str(tree), "--features", str(setup["features"]),
                                    "--label", plan, "--out", str(EVAL)], tree,
                                   EVAL / f"{plan}_cpairs.log", env)
            if codes["cpairs"] == 0:
                cpairs_to_pairs(plan)
        else:
            codes["pairs"] = _run([py, str(scripts / "model_leftovers_check.py"), "pairs",
                                   "--root", str(tree), "--features", str(setup["features"]),
                                   "--label", plan, "--out", str(EVAL)], tree,
                                  EVAL / f"{plan}_pairs.log", env)
    if "capture" in parts:
        codes["capture"] = _run([py, str(scripts / "x3_labse_check.py"), "capture", "--label",
                                 plan, "--parts", "scenarios,control,bundles", "--out",
                                 str(EVAL)], tree, EVAL / f"{plan}_capture.log", env)
    if "expect" in parts:
        codes["expect"] = _run([py, str(scripts / "model_leftovers_check.py"), "expect",
                                "--label", plan, "--root", str(tree), "--out", str(EVAL)], tree,
                               EVAL / f"{plan}_expect.log", env)
    if "dump" in parts:
        codes["dump"] = _run([py, str(scripts / "name_words_check.py"), "dump", "--root",
                              str(tree), "--out", str(EVAL / f"nw_dump_{plan}.json.gz")], tree,
                             EVAL / f"{plan}_dump.log", env)
    print(json.dumps({"안": plan, "모델": str(setup["model"]), "종료_코드": codes},
                     ensure_ascii=False))
    return 0 if all(code == 0 for code in codes.values()) else EXIT_STOP


# ---- ⑤ 참고 -------------------------------------------------------------------------------------

HOLDOUT_RESULT = ARCHIVE / "holdout.json"


def command_holdout(args) -> int:
    """⑤(참고) — 3차 확인용 AUC. M1·M10·M15·M16 은 위험도(prob)를 바꾸지 않아 기준과 같다(그래도
    같은 식으로 잰다)."""
    from scripts import train_risk_model_v14 as t4

    frozen = check_frozen()
    if frozen is None:
        return EXIT_REFUSED
    keys = rd.split_keys()
    payload: dict = {"시각": _now(), "설정_sha256": frozen["설정_sha256"],
                     "주의": "12월(§7-22)에 한 번 연 표본 — 참고 조건", "안": {}}
    for plan in ("base", *PLANS, COMBO):
        try:
            setup = plan_setup(plan)
        except ValueError:
            continue
        if not Path(setup["model"]).exists():
            continue
        if plan == COMBO and not combo_plans():
            continue
        holdout = Path(setup["features"]) / "pairs_features_holdout3.csv"
        if not holdout.exists():
            continue
        dataset = t4.load_dataset(holdout, None)
        model = json.loads(Path(setup["model"]).read_text(encoding="utf-8"))
        scores = rd.holdout_scores(model, dataset.rows)
        prob = [row["p"] for row in scores["행별"]]
        y = [1.0 if row["최종라벨"] == "유사" else 0.0 for row in dataset.rows]
        groups = [keys.get(rd.row_key(row), row["심판번호"]) for row in dataset.rows]
        payload["안"][plan] = {**{k: v for k, v in scores.items() if k != "행별"},
                              "구간": rd.cluster_auc(prob, y, groups, rounds=2000, seed=SEED),
                              "뺀_행": len(dataset.excluded), "행별": scores["행별"]}
    _write(HOLDOUT_RESULT, payload)
    _write(WORK / "holdout.json", payload)
    print(json.dumps({p: {k: v for k, v in e.items() if k not in ("행별",)}
                      for p, e in payload["안"].items()}, ensure_ascii=False)[:3000])
    return 0


# ---- 판정 ----------------------------------------------------------------------------------------

def descriptive_rates(plan: str) -> dict | None:
    path = EVAL / f"nw_dump_{plan}.json.gz"
    if not path.exists():
        return None
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        data = json.load(handle)
    groups, high = Counter(), Counter()
    for key, response in data["응답"].items():
        parts = key.split(" | ")
        if parts[0] != "설명적 이름":
            continue
        mode = parts[1].split(" · ")[-1]
        groups[mode] += 1
        high[mode] += (response.get("overall") or {}).get("grade") in REVIEW_OR_ABOVE
    return {mode: {"질의": groups[mode], "검토_권장_이상": high[mode],
                   "비율": _r(high[mode] / groups[mode]) if groups[mode] else None}
            for mode in groups}


def measured(plan: str) -> dict:
    """그 안의 원자료에서 ①–⑤ 값(통과 여부 없이)."""
    third = rd.round3_ids()
    out: dict = {}
    pairs = _load(EVAL / f"{plan}_pairs.json")
    if pairs:
        cited = pairs["인용상표"]
        high = sum(row["등급"] in REVIEW_OR_ABOVE for row in cited)
        out["①"] = {"쌍": len(cited), "검토_권장_이상": high,
                    "비율": _r(high / len(cited)) if cited else None}

        def precision(rows):
            risk = [row for row in rows if row["등급"] == "위험"]
            similar = sum(row["유사"] for row in risk)
            return {"위험": len(risk), "유사": similar,
                    "정밀도": _r(similar / len(risk)) if risk else None}

        disputes = pairs["분쟁_쌍"]
        out["②"] = {**precision([r for r in disputes if r["심판번호"] not in third]),
                    "3차_학습용_포함(보고만)": precision(disputes)}
    control = _load(EVAL / f"{plan}_control.json")
    if control:
        out["③"] = {mode: sum(row["방식"][mode]["전체"] in REVIEW_OR_ABOVE
                              for row in control["행"]) for mode in CONTROL_MODES}
        out["③_질의"] = {mode: len(control["행"]) for mode in CONTROL_MODES}
    scenarios = _load(EVAL / f"{plan}_scenarios32.json")
    expect = _load(EVAL / f"expect_{plan}.json")
    if scenarios:
        demo = {}
        for name, key in DEMO.items():
            found = [data for title, data in scenarios.items()
                     if title.startswith(f"{key} ") and title.endswith("top_k 5")]
            demo[name] = found[0]["overall"]["grade"] if found else None
        out["④_시연"] = demo
    if expect:
        out["④_비앤비"] = expect["기대"]["② 비앤비 + 숙박"]["전체_등급"]
    holdout = _load(HOLDOUT_RESULT)
    if holdout and plan in holdout["안"]:
        out["⑤"] = {"AUC": holdout["안"][plan]["AUC"], "행": holdout["안"][plan]["행"],
                    "구간": holdout["안"][plan]["구간"]["ci95"]}
    out["설명적_이름(보고만)"] = descriptive_rates(plan)
    return out


def verdict(plan: str, base: dict) -> dict:
    from src.model import risk_model as rm

    mine = measured(plan)
    table: dict = {"값": mine}
    one = mine.get("①")
    table["①"] = bool(one and one["쌍"] == 266 and one["비율"] is not None
                      and one["비율"] >= base["①"]["비율"] - 0.01 - 1e-9)
    two = mine.get("②")
    table["②"] = bool(two and two["정밀도"] is not None
                      and two["정밀도"] >= base["②"]["정밀도"] - 0.01 - 1e-9)
    three = mine.get("③")
    table["③"] = bool(three and all(three[m] <= base["③"][m] for m in CONTROL_MODES))
    demo = mine.get("④_시연") or {}
    table["④"] = bool(demo and all(
        demo.get(name) is not None
        and rm.GRADES.index(demo[name]) >= rm.GRADES.index(base["④_시연"][name])
        for name in DEMO) and mine.get("④_비앤비") == "위험")
    five = mine.get("⑤")
    table["⑤(참고)"] = (None if not five or "⑤" not in base else
                       bool(five["AUC"] is not None
                            and five["AUC"] >= base["⑤"]["AUC"] - 0.05 - 1e-9))
    table["①–④"] = all(table[k] for k in ("①", "②", "③", "④"))
    return table


SUBSTANCE = ("patterns", "nameless_patterns", "grade_thresholds", "standalone_thresholds",
             "coefficients", "intercept", "figure_rule", "coupling")


def same_as_service(plan: str) -> bool:
    """그 안의 계수 JSON 이 판 이름·설명 말고 v1.4.14 와 같은가(맞춘 값이 지금 값과 같아 바꿀 것이
    없는 경우 — 예: 관념 계수를 맞췄더니 0)."""
    path = WORK / f"{plan}.json"
    if plan not in ("M9", "M10", "M15", "M16") or not path.exists():
        return False
    model = json.loads(path.read_text(encoding="utf-8"))
    base = json.loads(SERVICE_MODEL.read_text(encoding="utf-8"))
    return all(model.get(key) == base.get(key) for key in SUBSTANCE)


def command_judge(args) -> int:
    frozen = check_frozen()
    if frozen is None:
        return EXIT_REFUSED
    base = measured("base")
    for key in ("①", "②", "③", "④_시연"):
        if key not in base:
            print(f"거절: 기준의 {key} 가 없습니다(evaluate --plan base)", file=sys.stderr)
            return EXIT_REFUSED
    table: dict = {"base": {"값": base}}
    passed: dict = {}
    notes = {
        "M10": _load(WORK / "m10_threshold.json"), "M15": _load(WORK / "M15_report.json"),
        "M9": _load(WORK / "M9_report.json"), "M16": _load(WORK / "M16_report.json"),
        "D10": _load(WORK / "d10_report.json")}
    for plan in PLANS:
        note = notes.get(plan) or {}
        if note.get("멈춤"):
            table[plan] = {"멈춤": note["멈춤"]}
            passed[plan] = False
            continue
        if (plan in ("M10", "M15") and note and note.get("바뀜") is False) or \
                same_as_service(plan):
            table[plan] = {"바꿀_것_없음": True,
                           "같은_도구로_잰_값": measured(plan) if same_as_service(plan) else None}
            passed[plan] = False
            continue
        if not (EVAL / f"{plan}_pairs.json").exists():
            table[plan] = {"평가_없음": True}
            passed[plan] = False
            continue
        entry = verdict(plan, base)
        if plan == "D10":
            entry["잠긴_파일_조건"] = bool(note.get("잠긴_파일_조건(등록부 다시 만들기 = 저장본)"))
            passed[plan] = entry["①–④"] and entry["잠긴_파일_조건"]
        else:
            passed[plan] = entry["①–④"]
        table[plan] = entry
    winners = [p for p in PLANS if passed.get(p)]
    chosen: list[str] = []
    combo = None
    if len(winners) == 1:
        chosen = winners
    elif len(winners) > 1:
        if combo_plans() == winners and (EVAL / f"{COMBO}_pairs.json").exists():
            combo = verdict(COMBO, base)
            table[COMBO] = {**combo, "안": winners}
            if combo["①–④"]:
                chosen = winners
        if not chosen and (combo is not None):
            ranked = sorted(winners, key=lambda p: (
                -(table[p]["값"]["①"]["비율"] or 0.0), -(table[p]["값"]["②"]["정밀도"] or 0.0),
                PLANS.index(p)))
            chosen = ranked[:1]
    payload = {"시각": _now(), "설정_sha256": frozen["설정_sha256"],
               "바뀐_스크립트": frozen["바뀐_스크립트"], "안": table, "통과": passed,
               "함께_켤_안": winners if len(winners) > 1 else [],
               "함께_켠_것_잼": combo is not None, "고른_안": chosen}
    _write(ARCHIVE / "judge.json", payload)
    _write(WORK / "judge.json", payload)
    short = {p: ({k: v for k, v in e.items() if k != "값"} if isinstance(e, dict) else e)
             for p, e in table.items()}
    print(json.dumps({"통과": passed, "고른_안": chosen, "조건": short}, ensure_ascii=False,
                     indent=1)[:6000])
    if len(winners) > 1 and combo is None:
        print(f"→ 둘 이상 통과: combo --plans {','.join(winners)} 뒤 evaluate --plan {COMBO}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("inputs")
    sample = sub.add_parser("x3-sample")
    sample.add_argument("--force", action="store_true")
    freeze = sub.add_parser("freeze")
    freeze.add_argument("--force", action="store_true")
    sub.add_parser("capture")
    for name in ("m9", "m15", "m16", "x3-score", "x3-sheet", "x3-threshold", "d10", "holdout",
                 "judge"):
        sub.add_parser(name)
    combo = sub.add_parser("combo")
    combo.add_argument("--plans", required=True)
    evaluate = sub.add_parser("evaluate")
    evaluate.add_argument("--plan", required=True, choices=("base", *PLANS, COMBO))
    evaluate.add_argument("--parts", default="pairs,capture,expect,dump")
    args = parser.parse_args(argv)
    return {"inputs": command_inputs, "x3-sample": command_x3_sample, "freeze": command_freeze,
            "capture": command_capture, "m9": command_m9, "m15": command_m15,
            "m16": command_m16, "x3-score": command_x3_score, "x3-sheet": command_x3_sheet,
            "x3-threshold": command_x3_threshold, "d10": command_d10,
            "holdout": command_holdout, "judge": command_judge, "combo": command_combo,
            "evaluate": command_evaluate}[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
