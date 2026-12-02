"""정답 데이터 4차 수집(2026-12, 한계 정리 M-30) — 수집 종류를 고르지 않은 무작위 분쟁 표본.

최종 서비스 모델(v1.4.16)의 판별력을 한 번 재는 보고용 표본이다. 3차 도구(trials_round3)의
"공통" 틀(목록 종류·심결문 있음·출원번호 앞자리·제외·청구인당 심결월 1·family 당 1)을 그대로
쓰고, 종류(A·B·C·E)와 뜻 문구 규칙 없이 틀에 남은 사건을 고정 시드로 섞은 순서대로 받는다.
4차는 학습·기준값 고르기·어떤 채택 결정에도 쓰지 않는다.

    plan          후보 풀·섞은 순서·받을 사건(호출 0) → round4_plan.json · round4_queue.csv
    run           계획표대로 원문 받기(실호출 — 심판사항) — 규칙 파일·큐가 계획표와 다르면
                  멈춤(종료 4), 카운터의 달이 계획표의 달이 아니면 멈춤(종료 5), 상한에 닿으면
                  멈춤(종료 3)
    grades        extract·sheet 뒤 4차 사건의 자동 등급·라벨 대상(호출 0) → round4_grades.json
    batches       4차 큐를 12건 묶음 판정 배치로(pass a — trials/batch_<k>.md, pass b —
                  trials/judgments/batch_<k>_b.md; 호출 0)
    readj-plan    세 번째 판정 대상(A≠B·확신도 low·추정과 다름·2등급에서 살아남음) — --write 면 작업
                  디렉터리 trials/readjudication4/(빈 작업 시트 + readj_batch_<k>.md)
    readj-apply   세 번째 판정을 labels.csv 에 넣을 JSON — --write 면
                  judgments/round4_readjudication_*

규칙은 trials_round4_rules.json(저장소 — 데이터 없음)에 고정한다. 계획표·받은 원문·라벨은
ml/data/trials/ 에만 둔다.

키: 심판사항 API 는 trials_collect 와 같이 KIPRIS_TRIAL_ACCESS_KEY(없으면 KIPRIS_ACCESS_KEY) —
팀원 키는 쓰지 않는다. 키 값은 출력·저장하지 않는다. 하루 예산은 명령 앞 환경 변수로만 올린다
(KIPRIS_TRIAL_DAILY_BUDGET).

실행(프로젝트 루트에서):
    ml/venv/bin/python -m backend.scripts.trials_round4 plan
    KIPRIS_TRIAL_DAILY_BUDGET=400 ml/venv/bin/python -m backend.scripts.trials_round4 run \
        --max-calls 400
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import shutil
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

PROJECT_ROOT = Path(__file__).resolve().parents[2]
for _root in (PROJECT_ROOT, PROJECT_ROOT / "ml"):
    if str(_root) not in sys.path:
        sys.path.insert(0, str(_root))

from backend.scripts import trials_collect as tc  # noqa: E402
from backend.scripts import trials_round3 as r3  # noqa: E402

RULES_PATH = Path(__file__).with_name("trials_round4_rules.json")
RULES_VERSION = "round4_rules_v1"
ROUND = "4"
KST = timezone(timedelta(hours=9))
SEED_TEXT = "marklens-round4-random-v1"
CALLS_PER_TRIAL = r3.CALLS_PER_TRIAL  # 심결문 경로 조회 1 + PDF 받기 1
BATCH = 12
EXIT_STOP = r3.EXIT_STOP
EXIT_RULES = r3.EXIT_RULES
EXIT_TOO_EARLY = r3.EXIT_TOO_EARLY

PLAN_NAME = "round4_plan.json"
QUEUE_NAME = "round4_queue.csv"  # trials_collect.load_rounds 가 이 파일의 사건을 4차로 본다
STATE_NAME = "round4_run_state.json"
GRADES_NAME = "round4_grades.json"
QUEUE_COLUMNS = ["심판번호", "종류", "심결월", "상표명칭", "순위"]
READJ_DIR = "readjudication4"
READJ_COLUMNS = ["심판번호", "상표B_번호", "종류", "사유", "A_판정", "A_제외사유", "A_확신도",
                 "B_판정", "B_제외사유", "B_확신도", "유사여부_추정", "보강"]
RESULT_COLUMNS = ["심판번호", "상표B_번호", "사유", "A_판정", "B_판정", "C_판정", "C_제외사유",
                  "C_확신도", "최종", "최종_제외사유", "구분", "C_메모"]
POSITIVE = ("유사", "비유사")


def load_rules(path: Path = RULES_PATH) -> dict:
    rules = json.loads(path.read_text(encoding="utf-8"))
    if rules.get("version") != RULES_VERSION:
        raise ValueError(f"규칙 판이 {rules.get('version')} 입니다 — {RULES_VERSION} 이어야 합니다")
    return rules


def seed_value(text: str = SEED_TEXT) -> int:
    return int(hashlib.sha256(text.encode("utf-8")).hexdigest()[:16], 16)


def _now() -> str:
    return datetime.now(KST).isoformat(timespec="seconds")


def _write_json(path: Path, payload) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


# ====================================================================
# plan — 후보 풀·섞은 순서(호출 0)
# ====================================================================

def received_with_labels(base: Path) -> r3.Received:
    """3차의 받아 둔 것에, '기존 정답 쌍'을 1·2·3차 라벨의 유사·비유사 행까지 넓힌 것 — 학습
    특징의 사건(pairs_features.csv)에 labels.csv 의 유사·비유사 행을 더한다(사건·이 사건 표장을
    뺄 때 쓴다)."""
    return extend_pairs(r3.Received.load(base))


def extend_pairs(received: r3.Received) -> r3.Received:
    labelled = [row for row in received.labels
                if (row.get("유사여부_확정") or "").strip() in POSITIVE]
    received.pairs = list(received.pairs) + labelled
    return received


def shuffled_pool(pool: list[dict], seed: int) -> list[dict]:
    ordered = sorted(pool, key=lambda row: row["심판번호"])
    random.Random(seed).shuffle(ordered)
    return ordered


def build_plan(base: Path, rules: dict, rules_path: Path) -> tuple[dict, list[dict]]:
    received = received_with_labels(base)
    pool, excluded = r3.pool_rows(received, rules, {})
    ordered = shuffled_pool(pool, seed_value())
    budget = rules["예산"]["심판사항"]
    cases = min(int(budget["사건"]), int(budget["상한"]) // CALLS_PER_TRIAL, len(ordered))
    chosen = ordered[:cases]
    queue = [{"심판번호": row["심판번호"], "종류": row["종류"], "심결월": row["심결월"],
              "상표명칭": row.get("상표명칭", ""), "순위": i + 1} for i, row in enumerate(chosen)]
    plan = {
        "규칙_version": rules["version"], "규칙_sha256": r3.file_sha(rules_path),
        "도구_sha256": r3.file_sha(Path(__file__)), "만든_시각": _now(), "달": rules["예산"]["월"],
        "시드": {"글": SEED_TEXT, "정수": seed_value()},
        "후보_풀": len(pool), "목록_제외": excluded,
        "기존_정답_쌍_사건": len(received.pair_cases),
        "받을_사건": len(queue), "호출": {"심판사항": len(queue) * CALLS_PER_TRIAL},
        "상한": {"심판사항": int(budget["상한"]), "상표": int(rules["예산"]["상표"]["상한"])},
        "받을_사건_목록_종류": dict(Counter(row["종류"] for row in chosen).most_common()),
        "후보_풀_목록_종류": dict(Counter(row["종류"] for row in pool).most_common()),
        "받을_사건_심결연도": dict(sorted(Counter(row["심결월"][:4] for row in chosen).items())),
        "받을_사건_이름_빔": sum(1 for row in chosen if not (row.get("상표명칭") or "").strip()),
    }
    return plan, queue


def run_plan(args: argparse.Namespace) -> int:
    base = Path(args.base)
    rules_path = Path(args.rules)
    rules = load_rules(rules_path)
    plan_path = base / PLAN_NAME
    if plan_path.exists() and not args.force:
        print(f"계획표가 이미 있습니다({plan_path}) — 다시 만들려면 --force"
              "(받기를 시작했으면 보고할 것)")
        return EXIT_RULES
    plan, queue = build_plan(base, rules, rules_path)
    tc._write_csv(base / QUEUE_NAME, QUEUE_COLUMNS, queue)
    plan["큐_sha256"] = r3.file_sha(base / QUEUE_NAME)
    _write_json(plan_path, plan)
    print(json.dumps({k: v for k, v in plan.items() if k != "목록_제외"}, ensure_ascii=False,
                     indent=1))
    print(f"→ {plan_path} · {base / QUEUE_NAME}")
    return 0


# ====================================================================
# run — 원문 받기(실호출)
# ====================================================================

def load_state(path: Path, plan_sha: str) -> dict:
    if path.exists():
        state = json.loads(path.read_text(encoding="utf-8"))
        if state.get("계획_sha256") != plan_sha:
            raise r3.Stop("실행 기록이 지금 계획표의 것이 아닙니다", EXIT_RULES)
        return state
    return {"계획_sha256": plan_sha, "호출": 0, "기록": []}


def check_month(counter_month: str, plan_month: str) -> None:
    if counter_month != plan_month:
        raise r3.Stop(f"호출 카운터의 달이 {counter_month} 입니다(UTC 기준) — 계획표의 달 "
                      f"{plan_month} 이 아니면 부르지 않습니다", EXIT_TOO_EARLY)


def run_run(args: argparse.Namespace, *,
            session_factory: Callable[[int], tc.Session] | None = None) -> int:
    base = Path(args.base)
    plan_path = base / PLAN_NAME
    if not plan_path.exists():
        print("계획표가 없습니다 — 먼저 plan")
        return EXIT_RULES
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    if plan.get("규칙_sha256") != r3.file_sha(Path(args.rules)):
        print("규칙 파일이 계획표를 만들 때와 다릅니다 — 고쳤으면 plan 부터 다시(보고할 것)")
        return EXIT_RULES
    if plan.get("큐_sha256") != r3.file_sha(base / QUEUE_NAME):
        print("받기 큐가 계획표를 만들 때와 다릅니다")
        return EXIT_RULES
    from backend.src.core import kipris_client as kc

    state_path = base / STATE_NAME
    try:
        check_month(kc.RateLimiter._month_key(), plan["달"])  # noqa: SLF001 — 카운터의 달(UTC)
        state = load_state(state_path, r3.file_sha(plan_path))
    except r3.Stop as exc:
        print(f"[멈춤] {exc}")
        return exc.code
    left = max(0, int(plan["상한"]["심판사항"]) - int(state["호출"]))
    cap = min(int(args.max_calls), left)
    if cap < CALLS_PER_TRIAL:
        print(f"[멈춤] 남은 몫 {left}회 — 상한")
        return EXIT_STOP
    factory = session_factory or (lambda limit: tc.Session(max_calls=limit))
    session = factory(cap)
    fetch_args = argparse.Namespace(queue=str(base / QUEUE_NAME), limit=0, retry_failed=False,
                                    skip_no_doc=False, kind_priority="", prefer_doc=False,
                                    trial=None, kind_cap="", kinds_config=tc.KINDS_CONFIG_PATH)
    code = 0
    try:
        code = tc.run_fetch(fetch_args, session)
    except kc.CallBudgetExceeded as exc:
        print(f"[멈춤] 카운터 예산 — {exc}")
        code = EXIT_STOP
    finally:
        state["호출"] += session.counted
        state["기록"].append({"시각": _now(), "카운터": "심판사항", "호출": session.counted,
                            "API": session.api_calls, "다운로드": session.downloads})
        _write_json(state_path, state)
        print(f"- 누적 호출(계획표 기준): {state['호출']} / 상한 {plan['상한']['심판사항']} → "
              f"{state_path}")
    return code


# ====================================================================
# grades — 자동 등급·라벨 대상(호출 0)
# ====================================================================

def round_rows(rows: list[dict]) -> list[dict]:
    return [row for row in rows if tc.row_round(row) == ROUND]


def run_grades(args: argparse.Namespace) -> int:
    base = Path(args.base)
    paths_ = tc.TrialPaths(base)
    queue = tc._read_csv(base / QUEUE_NAME)
    numbers = [row["심판번호"] for row in queue]
    log = {row["심판번호"]: row for row in tc._read_csv(paths_.fetch_log)}
    pdf = {n for n in numbers if (paths_.pdf_dir / f"{n}.pdf").exists()}
    texts = {n for n in numbers if (paths_.text_dir / f"{n}.txt").exists()}
    rows = round_rows(tc._read_csv(paths_.labels_csv))
    by_case: dict[str, list[dict]] = {}
    for row in rows:
        by_case.setdefault(row["심판번호"], []).append(row)
    curation = [row for row in tc._read_csv(paths_.curation_queue) if tc.row_round(row) == ROUND]
    curated = {row["심판번호"] for row in curation}
    case_grade = {n: min(row["자동등급"] for row in case_rows)
                  for n, case_rows in by_case.items()}
    out_of_queue = [row for row in rows if row["심판번호"] not in curated]
    payload = {
        "시각": _now(), "큐": len(numbers), "PDF": len(pdf), "텍스트": len(texts),
        "받기_실패": {n: log[n].get("결과", "") for n in numbers if n not in pdf and n in log},
        "받지_않음": [n for n in numbers if n not in pdf and n not in log],
        "라벨_시트": {"행": len(rows), "사건": len(by_case),
                    "행_자동등급": dict(sorted(Counter(r["자동등급"] for r in rows).items())),
                    "사건_가장_높은_등급": dict(sorted(Counter(case_grade.values()).items()))},
        "목록_종류(사건)": dict(Counter(by_case[n][0]["종류"] for n in by_case).most_common()),
        "라벨_대상(큐레이션 큐)": {
            "사건": len(curated), "행": sum(len(by_case.get(n, [])) for n in curated),
            "보강(2등급)": sum(1 for row in curation if (row.get(tc.AUGMENT_COLUMN) or "").strip()),
            "목록_종류": dict(Counter(row["종류"] for row in curation).most_common())},
        "라벨에서_뺀_행": {
            "행": len(out_of_queue),
            "자동등급": dict(sorted(Counter(r["자동등급"] for r in out_of_queue).items())),
            "등급사유(3등급)": dict(Counter((r.get("등급사유") or "").strip() or "(빈칸)"
                                       for r in out_of_queue if r["자동등급"] == "3")
                                .most_common()),
            "등급사유(2등급)": dict(Counter((r.get("등급사유") or "").strip() or "(빈칸)"
                                       for r in out_of_queue if r["자동등급"] == "2")
                                .most_common())},
    }
    _write_json(base / GRADES_NAME, payload)
    print(json.dumps(payload, ensure_ascii=False, indent=1))
    print(f"→ {base / GRADES_NAME}")
    return 0


# ====================================================================
# batches — 판정 배치(호출 0)
# ====================================================================

def curation_round4(paths_: tc.TrialPaths) -> list[dict]:
    return [row for row in tc._read_csv(paths_.curation_queue) if tc.row_round(row) == ROUND]


def run_batches(args: argparse.Namespace) -> int:
    base = Path(args.base)
    paths_ = tc.TrialPaths(base)
    queue = curation_round4(paths_)
    labels = tc._read_csv(paths_.labels_csv)
    first: dict[str, dict] = {}
    for row in labels:
        first.setdefault(row["심판번호"], row)
    items = [first[row["심판번호"]] for row in queue if row["심판번호"] in first]
    if not items:
        print("4차 큐가 비었습니다 — sheet 먼저")
        return EXIT_RULES
    start = tc.next_batch_index(base)
    judgments = base / "judgments"
    judgments.mkdir(exist_ok=True)
    made = []
    for k, offset in enumerate(range(0, len(items), BATCH)):
        chunk = items[offset:offset + BATCH]
        index = start + k
        a_path, b_path = base / f"batch_{index}.md", judgments / f"batch_{index}_b.md"
        if a_path.exists() or b_path.exists():
            raise FileExistsError(f"{a_path} 나 {b_path} 가 이미 있습니다")
        a_path.write_text(tc.render_batch(chunk, paths_, labels, index=index, pass_="a"),
                          encoding="utf-8")
        b_path.write_text(tc.render_batch(chunk, paths_, labels, index=index, pass_="b"),
                          encoding="utf-8")
        rows = sum(1 for r in labels if r["심판번호"] in {c["심판번호"] for c in chunk})
        made.append({"배치": index, "건": len(chunk), "행": rows,
                     "심판번호": [c["심판번호"] for c in chunk]})
    _write_json(base / "round4_batches.json", made)
    for item in made:
        print(f"batch_{item['배치']}: {item['건']}건·{item['행']}행")
    print(f"→ {base / 'round4_batches.json'}")
    return 0


# ====================================================================
# 세 번째 판정(호출 0)
# ====================================================================

def flagged_rows(rows: list[dict], queue: dict[str, dict]) -> list[tuple[dict, list[str]]]:
    """3차와 같은 대상(관념 하위유형 A≠B 는 4차에 없음)."""
    out = []
    for row in rows:
        number = row["심판번호"]
        if number not in queue:
            continue
        reasons = []
        a, b = row["유사여부_확정"], row["llm_b_유사여부"]
        if tc._passes_disagree(row):  # noqa: SLF001
            reasons.append("A≠B")
        if row["확신도"] == "low" or row["llm_b_확신도"] == "low":
            reasons.append("확신도 low")
        estimate = (row.get("유사여부_추정") or "").strip()
        if estimate and ((a and a != estimate) or (b and b != estimate)):
            reasons.append("추정과 다름")
        if (queue[number].get(tc.AUGMENT_COLUMN) or "") and (a in POSITIVE or b in POSITIVE):
            reasons.append("2등급에서 살아남")
        if reasons:
            out.append((row, reasons))
    return out


KEEP = ("심판번호", "종류", "상표A_명칭", "상표B_번호", "상대표장_번호_후보", tc.ROUND_COLUMN)


def run_readj_plan(args: argparse.Namespace) -> int:
    base = Path(args.base)
    paths_ = tc.TrialPaths(base)
    rows = tc._read_csv(paths_.labels_csv)
    queue = {row["심판번호"]: row for row in curation_round4(paths_)}
    flagged = flagged_rows(rows, queue)
    trials = list(dict.fromkeys(row["심판번호"] for row, _ in flagged))
    print(f"재판정 대상 {len(flagged)}행 / {len(trials)}건")
    print("사유(겹침 포함):", dict(Counter(r for _, reasons in flagged for r in reasons)))
    if not args.write:
        return 0
    judgments = base / "judgments"
    snapshot = judgments / "labels_before_round4_readjudication.csv"
    if snapshot.exists():
        print(f"{snapshot} 가 이미 있습니다 — 다시 만들지 않습니다")
        return EXIT_RULES
    shutil.copy2(paths_.labels_csv, snapshot)
    tc._write_csv(judgments / "round4_readjudication_rows.csv", READJ_COLUMNS, [{
        "심판번호": row["심판번호"], "상표B_번호": row["상표B_번호"], "종류": row["종류"],
        "사유": ";".join(reasons), "A_판정": row["유사여부_확정"], "A_제외사유": row["제외사유"],
        "A_확신도": row["확신도"], "B_판정": row["llm_b_유사여부"],
        "B_제외사유": row["llm_b_제외사유"], "B_확신도": row["llm_b_확신도"],
        "유사여부_추정": row.get("유사여부_추정", ""),
        "보강": queue[row["심판번호"]].get(tc.AUGMENT_COLUMN, ""),
    } for row, reasons in flagged])
    work = base / READJ_DIR
    work.mkdir(exist_ok=True)
    fieldnames = list(rows[0].keys())
    wanted = set(trials)
    sheet = [{c: (r[c] if c in KEEP else "") for c in fieldnames}
             for r in rows if r["심판번호"] in wanted]
    tc._write_csv(work / "labels.csv", fieldnames, sheet)
    first: dict[str, dict] = {}
    for r in rows:
        first.setdefault(r["심판번호"], r)
    for k, start in enumerate(range(0, len(trials), BATCH), start=1):
        chunk = trials[start:start + BATCH]
        text = tc.render_batch([first[n] for n in chunk], paths_, sheet, index=k, pass_="a")
        (work / f"readj_batch_{k}.md").write_text(text, encoding="utf-8")
        print(f"readj_batch_{k}.md: {len(chunk)}건·"
              f"{sum(1 for r in sheet if r['심판번호'] in chunk)}행")
    (work / "order.txt").write_text("\n".join(trials) + "\n", encoding="utf-8")
    return 0


def _tag(verdict: str, reason: str) -> str:
    return f"제외({reason})" if verdict == "제외" else (verdict or "-")


def run_readj_apply(args: argparse.Namespace) -> int:
    """3차 readj_apply 와 같은 규칙: 대상 행은 세 번째 판정이 확정값(메모 끝 '재판정'),
    유사·비유사인데 확신도 low 면 제외(기타). 대상이 아닌 형제 행은 기록된 판정과 다를 때만
    반영."""
    base = Path(args.base)
    judgments = base / "judgments"
    before = {(r["심판번호"], r["상표B_번호"]): r
              for r in tc._read_csv(judgments / "labels_before_round4_readjudication.csv")}
    flagged = {(r["심판번호"], r["상표B_번호"]): r["사유"]
               for r in tc._read_csv(judgments / "round4_readjudication_rows.csv")}
    sheet = tc._read_csv(base / READJ_DIR / "labels.csv")
    missing = [(r["심판번호"], r["상표B_번호"]) for r in sheet
               if (r["심판번호"], r["상표B_번호"]) in flagged and not r["유사여부_확정"]]
    if missing:
        print(f"세 번째 판정이 없는 대상 행 {len(missing)}:", missing[:8])
        return EXIT_RULES
    entries, result = [], []
    kinds: Counter = Counter()
    for c in sheet:
        key = (c["심판번호"], c["상표B_번호"])
        if not c["유사여부_확정"]:
            continue
        old = before[key]
        a = _tag(old["유사여부_확정"], old["제외사유"])
        b = _tag(old["llm_b_유사여부"], old["llm_b_제외사유"])
        verdict, reason, confidence = c["유사여부_확정"], c["제외사유"], c["확신도"]
        memo_parts = [c["메모"].strip()] if c["메모"].strip() else []
        if verdict in POSITIVE and confidence == "low":  # 의심되면 제외
            memo_parts.append(f"애매: 재판정 확신 없음(세 번째 판정 {verdict}·low)")
            verdict, reason, confidence = "제외", "기타", "low"
        final = _tag(verdict, reason)
        if key in flagged:
            if a == b:
                kind = "A=B 유지" if final == a else "A=B 를 바꿈"
            elif final == a:
                kind = "A≠B → A 쪽"
            elif final == b:
                kind = "A≠B → B 쪽"
            else:
                kind = "A≠B → 둘 다 아님"
            memo_parts.append("재판정")
        else:
            if final == a:
                continue
            kind = "형제 행: 기록과 다름"
            memo_parts.append("재판정")
        kinds[kind] += 1
        entry = {"trial": key[0], "verdict": verdict, "evidence": c["근거문장"],
                 "confidence": confidence, "memo": " · ".join(memo_parts)}
        if key[1]:
            entry["b"] = key[1]
        if c["판단축_확정"] and verdict != "제외":
            entry["axis"] = c["판단축_확정"].replace("|", ",")
        if c["상표유형_확정"]:
            entry["type"] = c["상표유형_확정"]
        if verdict == "제외":
            entry["reason"] = reason
        if c.get("상대표장_명칭_llm") and not key[1] and verdict in POSITIVE:
            entry["name_b"] = c["상대표장_명칭_llm"]
        entries.append(entry)
        result.append({"심판번호": key[0], "상표B_번호": key[1], "사유": flagged.get(key, "형제"),
                       "A_판정": a, "B_판정": b, "C_판정": c["유사여부_확정"],
                       "C_제외사유": c["제외사유"], "C_확신도": c["확신도"], "최종": verdict,
                       "최종_제외사유": reason if verdict == "제외" else "", "구분": kind,
                       "C_메모": c["메모"]})
    print("구분:", dict(kinds))
    if args.write:
        _write_json(judgments / "round4_readjudication_final.json", entries)
        tc._write_csv(judgments / "round4_readjudication_result.csv", RESULT_COLUMNS, result)
        print(f"→ {judgments / 'round4_readjudication_final.json'} ({len(entries)}항목)")
    return 0


# ====================================================================
# CLI
# ====================================================================

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--base", default=str(tc.DEFAULT_PATHS.base))
    parser.add_argument("--rules", default=str(RULES_PATH))
    sub = parser.add_subparsers(dest="command", required=True)
    p_plan = sub.add_parser("plan")
    p_plan.add_argument("--force", action="store_true")
    p_run = sub.add_parser("run", help="실호출(심판사항) — 계획표의 상한 안에서")
    p_run.add_argument("--max-calls", type=int, required=True, help="이번 실행 상한")
    sub.add_parser("grades")
    sub.add_parser("batches")
    p_rp = sub.add_parser("readj-plan")
    p_rp.add_argument("--write", action="store_true")
    p_ra = sub.add_parser("readj-apply")
    p_ra.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)
    runners = {"plan": run_plan, "run": run_run, "grades": run_grades, "batches": run_batches,
               "readj-plan": run_readj_plan, "readj-apply": run_readj_apply}
    return runners[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
