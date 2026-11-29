"""다빈-1 정답 데이터 3차 수집(2026-12) — 고르는 규칙·받아 둔 데이터 후보·호출 계획표·실행.

정답 쌍 네 종류를 모은다(통합 모델 설계 §6-1): A 같은 업종인데 비유사로 본 분쟁 · B 닮은 이름이
다른 업종에 함께 등록된 사례(규칙 라벨, 약함) · C 도형 위주 분쟁 · E 뜻이 쟁점인 분쟁(하위 유형
번역어·동의어·도형과 문자). D(유명 브랜드 표장 다시 받기)는 예산만 떼어 둔다.

    inventory   0절 — 호출 카운터·목록·받은 사건·기존 정답 쌍(호출 0) → round3_inventory.json
    scan        1·2절 — 받아 둔 원문 가운데 정답 쌍으로 쓰지 않은 사건에 고르는 규칙, DB 안의 B 쌍,
                받은 사건의 라벨로 잰 종류별 수율(호출 0) → round3_scan.json
    plan        3절 — 호출 계획표(dry-run, 호출 0) → round3_plan.json · round3_queue.csv(A·C·E 원문
                받기 순서 — trials_collect 의 회차 3) · round3_b_queue.csv(B 이름 검색 순서)
    run         계획표대로 호출(실호출) — 2026-12-01 00:00 KST 전이면 멈춤(종료 5), 카운터의 달이
                계획표의 달이 아니면 멈춤(카운터는 UTC 기준 — 09:00 KST 에 바뀜), 종류별·수집 전체
                상한에 닿으면 멈춤(종료 3), 규칙 파일이 계획표와 다르면 멈춤(종료 4)
    split       4절 — 사건 단위 학습용/확인용(호출 0)

규칙은 trials_round3_rules.json(저장소 — 데이터 없음)에 고정한다. 계획표·후보·받은 원문·라벨은
ml/data/trials/ 에만 둔다(저장소에 올리지 않는다).

키: 심판사항 API 는 trials_collect 와 같이 KIPRIS_TRIAL_ACCESS_KEY(없으면 KIPRIS_ACCESS_KEY), 상표
API(B)는 KIPRIS_ACCESS_KEY — 팀원 키는 허락받은 경우에만 --key-env(환경 변수 이름)와 --counter(그
키의 카운터)로 쓴다. 키 값은 출력·저장하지 않는다. 하루 예산은 명령 앞 환경 변수로만 올린다
(KIPRIS_TRIAL_DAILY_BUDGET·KIPRIS_DAILY_BUDGET).

실행(프로젝트 루트에서):
    ml/venv/bin/python -m backend.scripts.trials_round3 inventory
    ml/venv/bin/python -m backend.scripts.trials_round3 scan
    ml/venv/bin/python -m backend.scripts.trials_round3 plan
    KIPRIS_TRIAL_DAILY_BUDGET=400 ml/venv/bin/python -m backend.scripts.trials_round3 \
        run --type C --max-calls 160
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterable

PROJECT_ROOT = Path(__file__).resolve().parents[2]
for _root in (PROJECT_ROOT, PROJECT_ROOT / "ml"):
    if str(_root) not in sys.path:
        sys.path.insert(0, str(_root))

from backend.scripts import trials_collect as tc  # noqa: E402
from backend.scripts import trials_round2 as r2  # noqa: E402

RULES_PATH = Path(__file__).with_name("trials_round3_rules.json")
RULES_VERSION = "round3_rules_v1"
ROUND = 3
KST = timezone(timedelta(hours=9))
TYPES = ("A", "C", "E")  # 원문(심결)으로 고르는 종류 — 이 순서로 처음 고른 종류에 호출을 센다
ALL_TYPES = ("A", "B", "C", "E")
TYPE_NAMES = {"A": "같은 업종·비유사", "B": "다른 업종 공존 등록", "C": "도형 위주",
              "E": "뜻이 쟁점"}
SUBTYPES = ("번역어", "동의어", "도형과 문자", "그 밖")
CALLS_PER_TRIAL = 2  # 심결문 경로 조회 1 + PDF 받기 1
EXIT_STOP = 3  # 상한·카운터 예산
EXIT_RULES = 4  # 규칙 파일·계획표가 맞지 않음
EXIT_TOO_EARLY = 5  # 시작 시각 전·카운터 달 다름
FAMOUS_SOURCE_PREFIX = "유명 브랜드"
NEGATED_AFTER = re.compile(
    r"(하지|하다고보기어렵|하다고할수없|하지아니|하지않|성이없|한지|하는지|여부)")
B_POSITIVE = ("동일", "유사", "일치", "같")
NEGATIVE_WORDS = ("상이", "다르", "달라", "차이", "구별", "비유사")
SPLIT_SALT = "marklens-round3-split-v1:"

PLAN_NAME = "round3_plan.json"
QUEUE_NAME = "round3_queue.csv"
B_QUEUE_NAME = "round3_b_queue.csv"
B_PAIRS_NAME = "round3_b_pairs.csv"
STATE_NAME = "round3_run_state.json"
QUEUE_COLUMNS = ["심판번호", "종류", "심결월", "상표명칭", "수집종류", "계획_종류", "순위",
                 "도형추정", "has_meaning", "선정사유"]
B_QUEUE_COLUMNS = ["순위", "출원번호", "상표명", "출원인", "류", "유사군", "검색어", "요부_점수"]
B_PAIR_COLUMNS = ["기준_출원번호", "기준_상표명", "기준_출원인", "기준_류", "후보_출원번호",
                  "후보_등록번호", "후보_상표명", "후보_출원인", "후보_류", "이름", "호칭", "철자",
                  "유사군_겹침", "라벨", "라벨출처", "라벨_강도", "나누기", "출처", "일시"]
B_LABEL = "공존 등록(비유사로 봄)"
B_LABEL_SOURCE = "rule-coexist"


# ====================================================================
# 규칙 파일
# ====================================================================

def load_rules(path: Path = RULES_PATH) -> dict:
    rules = json.loads(Path(path).read_text(encoding="utf-8"))
    if rules.get("version") != RULES_VERSION:
        raise ValueError(f"규칙 파일 version 은 {RULES_VERSION} 이어야 합니다: {path}")
    return rules


def file_sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


@dataclass(frozen=True)
class TextRules:
    """규칙 파일의 원문 문구 규칙(공백을 지운 판단 절에 쓴다)."""

    boilerplate: re.Pattern
    claim: re.Pattern
    goods_similar: re.Pattern
    goods_continue: re.Pattern
    goods_negative: re.Pattern
    goods_skipped: re.Pattern
    figure_phrase: re.Pattern
    appearance: re.Pattern
    concept: re.Pattern
    axis_list: re.Pattern
    meaning: re.Pattern
    other_axis: re.Pattern
    translation: re.Pattern
    not_verdict: re.Pattern
    no_concept: re.Pattern

    @classmethod
    def from_rules(cls, rules: dict) -> "TextRules":
        a = rules["종류"]["A"]["원문_규칙"]
        c = rules["종류"]["C"]["원문_규칙"]
        e = rules["종류"]["E"]["원문_규칙"]
        return cls(
            boilerplate=re.compile(rules["공통"]["기준_문장"]),
            claim=re.compile(rules["공통"]["주장_사실_문장"]),
            goods_similar=re.compile(a["상품_동일유사"]),
            goods_continue=re.compile(a["상품_긍정_이음"]),
            goods_negative=re.compile(a["상품_부정"]),
            goods_skipped=re.compile(a["상품_생략"]),
            figure_phrase=re.compile(c["도형_문구"]),
            appearance=re.compile(c["외관_문구"]),
            concept=re.compile(e["관념_판단"]),
            axis_list=re.compile(e["축_나열"]),
            meaning=re.compile(e["뜻_문구"]),
            other_axis=re.compile(e["다른_축_판단"]),
            translation=re.compile(e["하위_유형"]["번역_문구"]),
            not_verdict=re.compile(e["판단_아님"]),
            no_concept=re.compile(e["관념_없음_문장"]),
        )


# ====================================================================
# 원문 규칙 — A·C·E (순수 함수)
# ====================================================================

def compact(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def sentences(compacted: str) -> list[str]:
    """공백을 지운 글을 문장으로 — '다.'·'음.'·'함.' 뒤, 그리고 '. ' 가 없으니 마침표 뒤."""
    return [s for s in re.split(r"(?<=[다음함임])\.|。", compacted) if s]


def polarity(word: str, after: str) -> str:
    """판단 낱말 → '+'(같다·닮았다) / '-'(다르다). '유사하지'·'동일하다고 보기 어렵' 은 '-'."""
    if word in NEGATIVE_WORDS:
        return "-"
    if NEGATED_AFTER.match(after):
        return "-"
    return "+"


def _verdicts(pattern: re.Pattern, sentence: str, not_verdict: re.Pattern | None = None
              ) -> list[tuple[int, str, str]]:
    """(위치, 축 이름, 극성) — 판단 낱말은 마지막 무리. 뒤가 '여부·한지·판단하기 어렵' 이면 판단이
    아니라 뺀다."""
    out = []
    for match in pattern.finditer(sentence):
        word = match.group(match.lastindex)
        after = sentence[match.end():][:12]
        if not_verdict is not None and not_verdict.match(after):
            continue
        out.append((match.start(), match.group(1), polarity(word, after)))
    return out


@dataclass
class CaseVerdict:
    """한 사건의 A·C·E 판정과 근거."""

    gate: str  # "통과" | 제외 사유
    grade: str
    mark: str  # 유사 | 비유사 | "" — 비유사면 A2 후보(유사군 겹침은 라벨·보강 뒤)
    types: list[str] = field(default_factory=list)
    subtype: str = ""
    evidence: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {"게이트": self.gate, "자동등급": self.grade, "표장": self.mark,
                "종류": "|".join(self.types), "E_하위": self.subtype, "근거": self.evidence}


FAME_REASON_RE = re.compile(r"저명|주지|부정한\s*목적|인지도")


def grade_gate(analysis: dict, kind: str) -> tuple[str, str]:
    """(자동등급, 게이트). 기존 자동 등급 그대로 — 1등급 통과, 2등급은 사유가 인지도가 아닐 때만
    통과, 3등급 제외."""
    grade, reason = tc.classify(analysis, kind=kind)
    if grade == "3":
        return grade, f"3등급: {reason}"
    if grade == "2" and FAME_REASON_RE.search(reason):
        return grade, f"2등급(인지도): {reason}"
    return grade, "통과"


def mark_verdict(analysis: dict, kind: str, trial_desc: str) -> str:
    verdict = analysis.get("표장유사_소결") or ""
    if verdict:
        return verdict
    guess, basis = tc.estimate_similarity(kind, analysis, trial_desc)
    if guess and "상품 비유사" not in basis:
        return guess
    return ""


def _script(name: str) -> str:
    letters = [ch for ch in unicodedata.normalize("NFKC", name or "") if ch.isalpha()]
    hangul = sum(1 for ch in letters if "가" <= ch <= "힣")
    latin = sum(1 for ch in letters if ch.isascii())
    if hangul and not latin:
        return "한글"
    if latin and not hangul:
        return "로마자"
    return "섞임" if letters else ""


def classify_case(text: str, analysis: dict, row: dict, rules: TextRules, kinds: dict, *,
                  counterpart_name: str = "") -> CaseVerdict:
    """원문 + 그 추출 결과(prefilter 행) + 목록 행 → A·C·E 판정. 규칙은 trials_round3_rules.json."""
    trial_desc = row.get("종류", "")
    kind = tc.kind_for_trial_desc(trial_desc, kinds)
    grade, gate = grade_gate(analysis, kind)
    mark = mark_verdict(analysis, kind, trial_desc)
    verdict = CaseVerdict(gate=gate, grade=grade, mark=mark)
    if gate != "통과":
        return verdict
    judgment = compact(tc.judgment_text(text))
    usable = [s for s in sentences(judgment) if not rules.boilerplate.search(s)]
    stated = [s for s in usable if not rules.claim.search(s)]  # 주장·사실·앞선 판단을 옮긴 문장 뺌
    title = row.get("상표명칭", "")

    # A — 표장 비유사 + 심결이 지정상품을 동일·유사로 봄
    if mark == "비유사":
        for sentence in stated:
            if rules.goods_skipped.search(sentence):
                continue
            for match in rules.goods_similar.finditer(sentence):
                after = sentence[match.end():][:24]
                if not rules.goods_continue.match(after) or rules.goods_negative.match(after):
                    continue
                verdict.types.append("A")
                verdict.evidence["A"] = sentence[max(0, match.start() - 30): match.end() + 30]
                break
            if "A" in verdict.types:
                break

    # C — 도형 신호 + 외관 판단 + 표장 판단
    figure_sentence = next((s for s in usable if rules.figure_phrase.search(s)), "")
    figure = (not title.strip()) or analysis.get("상표유형_추정") == "도형" or bool(figure_sentence)
    axes = analysis.get("결정축_추정") or ""
    appearance_sentence = next((s for s in usable if rules.appearance.search(s)), "")
    if mark and figure and ("외관" in axes or appearance_sentence):
        verdict.types.append("C")
        why = []
        if not title.strip():
            why.append("목록 상표명칭 비어 있음")
        if analysis.get("상표유형_추정") == "도형":
            why.append("상표유형 추정 도형")
        if figure_sentence:
            why.append(figure_sentence[:80])
        verdict.evidence["C"] = (" · ".join(why) + " / "
                                 + (appearance_sentence[:80] or "결정축 외관"))

    # E — 관념이 결과를 가름: 관념 판단이 같은 쪽 다른 축과 함께 나오지 않고, 반대쪽 축이 있음(대조)
    # 또는 문서 전체에서 다른 축이 반대쪽이거나 없음(관념만), 또는 뜻 문구
    concept_hits: list[tuple[str, str, str]] = []  # (근거, 문장, 관념 극성)
    other_polarities: set[str] = set()
    for sentence in stated:
        others = _verdicts(rules.other_axis, sentence, rules.not_verdict)
        other_polarities |= {p for _, _, p in others}
    for sentence in stated:
        if rules.no_concept.search(sentence):
            continue  # '조어라 관념이 없다'·'대비할 수 없다' — 관념이 가른 것이 아님
        concepts = _verdicts(rules.concept, sentence, rules.not_verdict)
        others = _verdicts(rules.other_axis, sentence, rules.not_verdict)
        for position, _, sign in concepts:
            listed = rules.axis_list.search(sentence[max(0, position - 8): position])
            if listed or any(p == sign for _, _, p in others):
                continue  # 호칭·외관과 같은 쪽 — 관념이 가르지 않음
            if any(p != sign for _, _, p in others):
                concept_hits.append(("대조", sentence, sign))
            elif not other_polarities or other_polarities - {sign}:
                concept_hits.append(("관념만", sentence, sign))
        meaning = rules.meaning.search(sentence)
        if (meaning and re.search(r"표장|상표|서비스표|관념|호칭", sentence)
                and not re.search(r"상품류|유사군|니스|지정상품", sentence)
                and re.search(r"유사|동일|상이|다르|같", sentence)):
            sign = concepts[0][2] if concepts else "+"
            concept_hits.append(("뜻 문구", sentence, sign))
    decisive = [hit for hit in concept_hits if hit[0] in ("대조", "뜻 문구")]
    alone = [hit for hit in concept_hits if hit[0] == "관념만"]
    if decisive or alone:
        how, sentence, sign = (decisive or alone)[0]
        verdict.types.append("E")
        figure_here = bool(re.search(r"도형|형상|모양|그림", sentence)) or figure
        scripts = {_script(title), _script(counterpart_name)} - {"", "섞임"}
        if figure_here:
            verdict.subtype = "도형과 문자"
        elif rules.translation.search(sentence) or scripts == {"한글", "로마자"}:
            verdict.subtype = "번역어"
        elif sign == "+":
            verdict.subtype = "동의어"
        else:
            verdict.subtype = "그 밖"
        verdict.evidence["E"] = f"{how}: {sentence[:120]}"
    return verdict


# ====================================================================
# 데이터 읽기
# ====================================================================

TRIALS_DIR = tc.DEFAULT_PATHS.base


def _read_csv(path: Path) -> list[dict]:
    if not Path(path).exists():
        return []
    with Path(path).open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _write_csv(path: Path, columns: list[str], rows: Iterable[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
    tmp.replace(path)


def _write_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(path)


def _now() -> str:
    return datetime.now(KST).isoformat(timespec="seconds")


@dataclass
class Received:
    """받아 둔 것 — 목록·원문·추출·라벨·기존 정답 쌍."""

    base: Path
    list_rows: dict[str, dict]
    texts: set[str]
    prefilter: dict[str, dict]
    labels: list[dict]
    pairs: list[dict]

    @classmethod
    def load(cls, base: Path = TRIALS_DIR) -> "Received":
        list_rows = {row["심판번호"]: row for row in _read_csv(base / "list_all.csv")}
        texts = {path.stem for path in (base / "text").glob("*.txt")}
        prefilter = {row["심판번호"]: row for row in _read_csv(base / "prefilter.csv")}
        return cls(base, list_rows, texts, prefilter, _read_csv(base / "labels.csv"),
                   _read_csv(base / "pairs_features.csv"))

    @property
    def pair_cases(self) -> set[str]:
        return {row["심판번호"] for row in self.pairs}

    @property
    def fetched(self) -> set[str]:
        """원문을 받았거나 받으려다 기록이 남은 사건(pdf·fetch_log)."""
        pdfs = {path.stem for path in (self.base / "pdf").glob("*.pdf")}
        logged = {row["심판번호"] for row in _read_csv(self.base / "fetch_log.csv")}
        return pdfs | logged | self.texts

    def labels_by_case(self) -> dict[str, list[dict]]:
        out: dict[str, list[dict]] = defaultdict(list)
        for row in self.labels:
            out[row["심판번호"]].append(row)
        return out

    def pair_marks(self) -> set[str]:
        """기존 정답 쌍의 이 사건 표장 번호(출원·등록 — 숫자만)."""
        by_case = self.labels_by_case()
        marks: set[str] = set()
        for case in self.pair_cases:
            row = self.list_rows.get(case, {})
            for key in ("출원번호", "등록번호"):
                digits = re.sub(r"\D", "", row.get(key, ""))
                if digits:
                    marks.add(digits)
            for label in by_case.get(case, []):
                digits = re.sub(r"\D", "", label.get("상표A_번호", ""))
                if digits:
                    marks.add(digits)
        return marks

    def text(self, case: str) -> str:
        return (self.base / "text" / f"{case}.txt").read_text(encoding="utf-8")


def counterpart_name(rows: list[dict]) -> str:
    for row in rows:
        for column in ("상대표장_명칭_kipris", "상대표장_명칭_llm", "상대표장_명칭_ocr",
                       "상대표장_명칭_본문"):
            if (row.get(column) or "").strip():
                return row[column].strip()
    return ""


# ====================================================================
# 0절 — inventory
# ====================================================================

def counter_summary(path: Path) -> dict:
    if not path.exists():
        return {"경로": str(path), "있음": False}
    data = json.loads(path.read_text(encoding="utf-8"))
    months = {k: v for k, v in data.items() if re.fullmatch(r"\d{4}-\d{2}", k)}
    days = {k: v for k, v in data.items() if re.fullmatch(r"\d{4}-\d{2}-\d{2}", k)}
    return {"경로": str(path), "있음": True, "월별": months,
            "최근_일별": dict(sorted(days.items())[-3:]), "2026-12": int(data.get("2026-12", 0))}


def inventory(received: Received) -> dict:
    from backend.src.core import kipris_client as kc

    data_dir = received.base.parent
    counters = {"심판사항(quota.json)": counter_summary(received.base / "quota.json"),
                "상표 공용 키(kipris_call_count.json)":
                    counter_summary(data_dir / "kipris_call_count.json")}
    for path in sorted((data_dir / "kipris_counters").glob("*/kipris_call_count.json")):
        counters[f"상표 팀원 키 {path.parent.name}"] = counter_summary(path)
    rows = list(received.list_rows.values())
    by_case = received.labels_by_case()
    unused = sorted(received.texts - received.pair_cases)

    def reason(case: str) -> str:
        labels = by_case.get(case, [])
        if not labels:
            return "labels 없음"
        verdicts = {row.get("유사여부_확정", "") for row in labels}
        if verdicts & {"유사", "비유사"}:
            return "유사·비유사 라벨이 있는데 특징 없음"
        if "제외" in verdicts:
            return "라벨 제외"
        return f"라벨 미정·{min(row.get('자동등급', '') for row in labels)}등급"

    return {
        "시각": _now(),
        "카운터": counters,
        "카운터_규칙": {
            "세는_단위": ("카운터 파일 하나 = 키 하나(심판사항은 quota.json, 상표 공용 키는 "
                       "kipris_call_count.json, 팀원 키는 kipris_counters/<이름>/). "
                       "월 'YYYY-MM'·일 'YYYY-MM-DD' 키"),
            "달_바뀜": ("UTC 기준(kipris_client.RateLimiter._month_key — "
                     "datetime.now(timezone.utc)) → 2026-12 키는 2026-12-01 09:00 KST 에 생긴다"),
            "월_상한": {"심판사항": tc.TRIAL_MONTHLY_BUDGET, "상표": kc.MONTHLY_CALL_BUDGET},
            "하루_예산": {"심판사항": tc.TRIAL_DAILY_BUDGET, "상표": kc.DAILY_CALL_BUDGET},
            "설정": ("심판사항 KIPRIS_TRIAL_MONTHLY_BUDGET·KIPRIS_TRIAL_DAILY_BUDGET"
                    "(trials_collect), 상표 KIPRIS_MONTHLY_BUDGET·KIPRIS_DAILY_BUDGET"
                    "(kipris_client) — 환경 변수"),
            "PDF_다운로드": "심판사항 카운터에 한 회로 셈(KIPRIS_TRIAL_COUNT_DOWNLOADS=1, 기본)",
        },
        "목록": {
            "건수": len(rows), "칸": list(rows[0].keys()) if rows else [],
            "종류": dict(Counter(r["종류"] for r in rows).most_common()),
            "심결문유무": dict(Counter(r["심결문유무"] for r in rows)),
            "심결월": ([min(r["심결월"] for r in rows), max(r["심결월"] for r in rows)]
                     if rows else []),
            "상표명칭_비어_있음": sum(1 for r in rows if not r["상표명칭"].strip()),
        },
        "받은_원문": len(received.texts),
        "정답_쌍": {"쌍": len(received.pairs), "사건": len(received.pair_cases),
                  "회차": dict(Counter(r.get("round") or "1" for r in received.labels
                                     if r["심판번호"] in received.pair_cases
                                     and r.get("유사여부_확정") in ("유사", "비유사")))},
        "정답_쌍으로_안_쓴_사건": {"건수": len(unused),
                             "까닭": dict(Counter(reason(c) for c in unused).most_common()),
                             "종류": dict(Counter(received.list_rows.get(c, {}).get("종류", "?")
                                                for c in unused).most_common())},
    }


# ====================================================================
# 1·2절 — scan (호출 0)
# ====================================================================

def scan_fetched(received: Received, rules: TextRules, kinds: dict, cases: Iterable[str]
                 ) -> dict[str, CaseVerdict]:
    by_case = received.labels_by_case()
    out: dict[str, CaseVerdict] = {}
    for case in sorted(cases):
        analysis = received.prefilter.get(case)
        row = received.list_rows.get(case)
        if analysis is None or row is None or case not in received.texts:
            continue
        out[case] = classify_case(received.text(case), analysis, row, rules, kinds,
                                  counterpart_name=counterpart_name(by_case.get(case, [])))
    return out


def list_strata(row: dict, has_meaning: Callable[[str], bool]) -> dict[str, str]:
    """목록만으로 가르는 묶음 — 계획표의 우선순위와 수율 묶음."""
    title = (row.get("상표명칭") or "").strip()
    script = _script(title)
    meaning = bool(title) and has_meaning(title)
    return {
        "C": "이름 없음" if not title else "이름 있음",
        "E": ("뜻 있는 영문" if meaning and script == "로마자" else
              "뜻 있는 한글·섞임" if meaning else "이름 없음" if not title else "뜻 없음"),
        "A": row.get("종류", ""),
    }


A2_FLOOR = 0.0252  # 결합 하한(coupling.floors.x4) — 규칙 파일 A.원문_규칙.A2


def is_a2(pair: dict) -> bool:
    """정답 쌍 행이 A2 인가 — 최종 비유사·판단축이 상품뿐이 아님·유사군 겹침 ≥ 결합 하한."""
    if pair.get("최종라벨") != "비유사" or (pair.get("판단축") or "") == "상품":
        return False
    try:
        return float(pair.get("x4") or "nan") >= A2_FLOOR
    except ValueError:
        return False


def pair_types(pair: dict, verdict: CaseVerdict) -> set[str]:
    """정답 쌍 행 하나가 쓰이는 종류 — 원문 규칙(그 사건) + A 는 그 쌍이 비유사일 때(A1) 또는 A2."""
    out = {t for t in ("C", "E") if t in verdict.types}
    if ("A" in verdict.types and pair.get("최종라벨") == "비유사") or is_a2(pair):
        out.add("A")
    return out


def yield_table(received: Received, verdicts: dict[str, CaseVerdict],
                has_meaning: Callable[[str], bool]) -> dict:
    """받은 사건(라벨이 끝난 1·2차 — 3등급·쌍이 안 나온 사건 포함)의 종류별 수율 — 원문 하나당 그
    종류로 쓸 수 있는 정답 쌍(정답 쌍 행 pairs_features 가운데 pair_types 에 그 종류가 든 것).
    묶음은 목록만으로 가른 것(계획표가 같은 묶음으로 우선순위를 둔다)."""
    pairs_by_case: dict[str, list[dict]] = defaultdict(list)
    for pair in received.pairs:
        pairs_by_case[pair["심판번호"]].append(pair)
    table: dict[str, dict[str, list[int]]] = {t: defaultdict(lambda: [0, 0]) for t in TYPES}
    for case, verdict in verdicts.items():
        strata = list_strata(received.list_rows[case], has_meaning)
        for kind in TYPES:
            usable = [p for p in pairs_by_case.get(case, []) if kind in pair_types(p, verdict)]
            cell = table[kind][strata[kind]]
            cell[0] += 1
            cell[1] += len(usable)
    out = {}
    for kind, cells in table.items():
        total_cases = sum(c[0] for c in cells.values())
        total_pairs = sum(c[1] for c in cells.values())
        per_case = round(total_pairs / total_cases, 4) if total_cases else 0
        out[kind] = {"전체": {"사건": total_cases, "쌍": total_pairs, "쌍_per_원문": per_case},
                     "묶음": {k: {"사건": v[0], "쌍": v[1],
                                "쌍_per_원문": round(v[1] / v[0], 4) if v[0] else 0}
                            for k, v in sorted(cells.items())}}
    return out


def lookups_per_pair(received: Received, db_numbers: set[str]) -> float:
    """정답 쌍 하나당 상대 표장 서지 조회 수 — 상대 표장 번호가 있고 DB·이미 조회한 표에 없는
    서로 다른 번호 수 ÷ 쌍(받은 사건 전체)."""
    rows = [r for r in received.labels if r.get("유사여부_확정") in ("유사", "비유사")]
    numbers = {re.sub(r"\D", "", r.get("상대표장_번호_정규화", "")) for r in rows}
    numbers = {n for n in numbers if n and n not in db_numbers}
    return round(len(numbers) / len(rows), 4) if rows else 0.0


# ---- B: DB 안의 공존 쌍(호출 0) ----

COMPANY_FORMS = re.compile(r"\(주\)|㈜|주식회사|유한회사|코퍼레이션|컴퍼니"
                           r"|\b(?:inc|ltd|co|corp|llc|gmbh)\b")


def applicant_keys(field_value: str, aliases: dict[str, str]) -> set[str]:
    """출원인 칸(| 로 여럿) → 정규화 열쇠(회사 형태·공백·문장부호를 뺀 소문자, 별칭 표)."""
    keys = set()
    for part in str(field_value or "").split("|"):
        text = COMPANY_FORMS.sub("", unicodedata.normalize("NFKC", part).casefold())
        key = re.sub(r"[\s().,·&'\-]", "", text)
        if key:
            keys.add(aliases.get(key, key))
    return keys


def load_aliases() -> dict[str, str]:
    path = PROJECT_ROOT / "shared" / "applicant_aliases.json"
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    out: dict[str, str] = {}
    for group in data.get("groups", data if isinstance(data, list) else []):
        names = group.get("names", group) if isinstance(group, dict) else group
        keys = sorted(applicant_keys("|".join(names), {}))
        for key in keys:
            out[key] = keys[0] if keys else key
    return out


def jaccard(a: Iterable[str], b: Iterable[str]) -> float:
    a, b = set(a), set(b)
    return len(a & b) / len(a | b) if a and b else 0.0


@dataclass(frozen=True)
class NameJudge:
    """B 의 이름 같음·닮음(규칙 파일 고르기.이름) — 이름 전체끼리(낱말 하나만 맞는 분리관찰은
    쓰지 않는다)."""

    key: Callable[[str], str]
    sound: Callable[[str, str], float]
    spelling: Callable[[str, str], float]
    script: Callable[[str], str]

    @classmethod
    def load(cls) -> "NameJudge":
        from src import famous_check as fc  # 읽기만 — 통째 소리·철자(잠긴 판정 모듈의 함수)

        return cls(fc.text_key, fc.whole_sound, fc.whole_spelling, fc.script_label)

    def normalize(self, name: str) -> str:
        return self.key(name)

    def judge(self, a: str, b: str) -> tuple[str, float, float] | None:
        ka, kb = self.key(a), self.key(b)
        if not ka or not kb:
            return None
        if ka == kb:
            return "같음", 1.0, 1.0
        sound = self.sound(ka, kb)
        spell = self.spelling(ka, kb) if self.script(ka) == self.script(kb) else 0.0
        if sound >= 0.9 and spell >= 0.75:
            return "닮음", round(sound, 4), round(spell, 4)
        return None


def db_records() -> list[dict]:
    path = PROJECT_ROOT / "ml" / "data" / "kipris_metadata.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    records = data.get("trademarks", data) if isinstance(data, dict) else data
    return list(records.values()) if isinstance(records, dict) else list(records)


def record_name(record: dict) -> str:
    name = record.get("상표한글명") or record.get("상표명") or record.get("상표영문명") or ""
    return name.strip()


def b_base_records(records: list[dict], distinct, judge: NameJudge) -> list[dict]:
    """B 의 기준 표장 — 이름·호칭·요부 있음, 유명 브랜드 수집 아님, 이름에 유명 예외 낱말 없음,
    같은 정규화 이름은 한 번."""
    from src.axes.distinctiveness import read_famous_tokens
    from src.axes.pair_axes import clean_name
    from src.axes.x1_phonetic import has_pronunciation, normalize_name

    famous, _ = read_famous_tokens()
    seen: set[str] = set()
    out = []
    for record in records:
        name = record_name(record)
        if not name or str(record.get("수집_출처", "")).startswith(FAMOUS_SOURCE_PREFIX):
            continue
        key = judge.normalize(name)
        if not key or key in seen or not has_pronunciation(name):
            continue
        if set(normalize_name(clean_name(name))) & famous:
            continue
        judged = distinct.judge_name(distinct.split_goods_suffix(name), None)
        strong = [j for j in judged if not j.is_weak]
        if not strong:
            continue
        seen.add(key)
        out.append({**record, "_이름": name, "_요부_점수": round(
            sum(j.score for j in strong) / len(strong), 4), "_정규화": key})
    return out


def b_offline_pairs(records: list[dict], bases: list[dict], judge: NameJudge,
                    aliases: dict[str, str]) -> list[dict]:
    """DB 안의 B 쌍: 기준 표장과 다른 출원인·이름 같음/닮음·유사군 겹침 0·류 겹침 없음."""
    index: dict[str, list[dict]] = defaultdict(list)
    for record in records:
        name = record_name(record)
        key = judge.normalize(name)
        if key:
            index[key[:2]].append(record)
    out = []
    for base in bases:
        base_applicants = applicant_keys(base.get("출원인", ""), aliases)
        base_classes = {str(c) for c in base.get("류") or []}
        for other in index.get(base["_정규화"][:2], []):
            if other is base or str(other.get("출원번호")) == str(base.get("출원번호")):
                continue
            if applicant_keys(other.get("출원인", ""), aliases) & base_applicants:
                continue
            if base_classes & {str(c) for c in other.get("류") or []}:
                continue
            if jaccard(base.get("유사군") or [], other.get("유사군") or []) > 0:
                continue
            name_verdict = judge.judge(base["_이름"], record_name(other))
            if not name_verdict:
                continue
            out.append({"기준_출원번호": base.get("출원번호"), "기준_상표명": base["_이름"],
                        "후보_출원번호": other.get("출원번호"), "후보_상표명": record_name(other),
                        "이름": name_verdict[0], "호칭": name_verdict[1], "철자": name_verdict[2]})
    return out


def b_search_yield(judge: NameJudge, aliases: dict[str, str]) -> dict:
    """B 이름 검색 하나가 줄 후보 수를 받아 둔 검색 응답(유명 상표 후보 찾기 때의 상표명칭 검색 —
    raw_kipris/famous_candidates/*_가_*.xml)으로 어림한다: 등록·검색어 브랜드 주인(응답에서 가장
    많은 출원인)이 아님·그 주인 표장의 류와 겹치지 않음·이름 같음/닮음(이름 전체)인 항목 수. 유명
    브랜드 이름이라 일반 DB 이름과 다를 수 있다(보고에 적는다)."""
    from backend.src.core import kipris_client as kc

    folder = PROJECT_ROOT / "ml" / "data" / "raw_kipris" / "famous_candidates"
    per_search = []
    for path in sorted(folder.glob("*_가_*.xml")):
        word = path.name.split("_가_", 1)[1].rsplit("_p1_", 1)[0]
        xml_text = path.read_text(encoding="utf-8", errors="replace")
        try:
            items = [kc.normalize_advanced_item(item) for item in kc.parse_items(xml_text)]
        except Exception:  # noqa: BLE001 — 오류 응답은 건너뛴다
            continue
        owners = Counter(key for item in items
                         for key in applicant_keys(item.get("ApplicantName", ""), aliases))
        owner = {owners.most_common(1)[0][0]} if owners else set()
        owner_classes = {c for item in items
                         if applicant_keys(item.get("ApplicantName", ""), aliases) & owner
                         for c in item.get("GoodClassificationCode") or []}
        count = 0
        for item in items:
            applicant = item.get("ApplicantName", "")
            if "등록" not in str(item.get("ApplicationStatus", "")):
                continue
            if applicant_keys(applicant, aliases) & owner:
                continue
            if set(item.get("GoodClassificationCode") or []) & owner_classes:
                continue
            if judge.judge(word, item.get("Title", "")):
                count += 1
        per_search.append(count)
    if not per_search:
        return {"검색": 0}
    capped = [min(n, 3) for n in per_search]
    return {"검색": len(per_search), "후보_평균": round(sum(per_search) / len(per_search), 2),
            "상한3_평균": round(sum(capped) / len(capped), 2),
            "후보_0인_검색": sum(1 for n in per_search if n == 0),
            "주의": "유명 브랜드 이름의 검색 응답으로 어림 — 일반 DB 이름은 다를 수 있음"}


def b_confirm_rate(records: list[dict]) -> dict:
    """류가 겹치지 않는 두 DB 표장의 유사군 겹침이 0 일 비율 — 서지 확인이 B 를 통과시킬 비율."""
    sample = [r for r in records if r.get("류") and r.get("유사군")]
    disjoint = zero = 0
    for i, a in enumerate(sample):
        for b in sample[i + 1: i + 40]:
            if set(map(str, a["류"])) & set(map(str, b["류"])):
                continue
            disjoint += 1
            zero += jaccard(a["유사군"], b["유사군"]) == 0
    return {"류_안_겹치는_쌍": disjoint, "유사군_겹침_0": zero,
            "비율": round(zero / disjoint, 4) if disjoint else 0.0}


def run_scan(args: argparse.Namespace) -> int:
    rules_raw = load_rules(Path(args.rules))
    rules = TextRules.from_rules(rules_raw)
    kinds = tc.load_kinds()
    received = Received.load(Path(args.base))
    has_meaning = r2._load_has_meaning()
    unused = received.texts - received.pair_cases
    verdicts_unused = scan_fetched(received, rules, kinds, unused)
    verdicts_all = scan_fetched(received, rules, kinds, received.texts)
    counts = Counter(t for v in verdicts_unused.values() for t in v.types)
    gates = Counter(v.gate.split(":")[0] for v in verdicts_unused.values())
    examples: dict[str, list[dict]] = {}
    for kind in TYPES:
        hits = [(case, v) for case, v in verdicts_unused.items() if kind in v.types]
        examples[kind] = [{"심판번호": case, "종류": received.list_rows[case]["종류"],
                           "상표명칭": received.list_rows[case]["상표명칭"], "표장": v.mark,
                           "E_하위": v.subtype if kind == "E" else "", "근거": v.evidence[kind]}
                          for case, v in hits[:10]]
    examples["A2 후보"] = [{"심판번호": case, "종류": received.list_rows[case]["종류"],
                          "상표명칭": received.list_rows[case]["상표명칭"], "표장": v.mark,
                          "근거": "표장 비유사 추정 — 유사군 겹침은 라벨·보강 뒤"}
                         for case, v in verdicts_unused.items()
                         if v.gate == "통과" and v.mark == "비유사" and "A" not in v.types][:10]
    subtypes = Counter(v.subtype for v in verdicts_unused.values() if "E" in v.types)
    labelled = {case: v for case, v in verdicts_all.items() if case in received.pair_cases}
    # 수율의 분모 = 받은 원문 전부(라벨이 끝난 1·2차 — 3등급으로 빠졌거나 쌍이 안 나온 사건 포함)
    judge = NameJudge.load()
    aliases = load_aliases()
    from src.axes.distinctiveness import load_distinctiveness

    records = db_records()
    bases = b_base_records(records, load_distinctiveness(), judge)
    b_pairs = b_offline_pairs(records, bases, judge, aliases)
    payload = {
        "시각": _now(), "규칙_sha256": file_sha(Path(args.rules)),
        "대상": {"정답_쌍으로_안_쓴_받은_사건": len(unused), "판정한_사건": len(verdicts_unused),
               "기존_정답_쌍과_겹친_사건": len(unused & received.pair_cases)},
        "게이트": dict(gates.most_common()),
        "종류별_후보": {k: counts.get(k, 0) for k in TYPES}
                    | {"A2_후보(표장 비유사 추정)": sum(1 for v in verdicts_unused.values()
                                                 if v.gate == "통과" and v.mark == "비유사")},
        "여러_종류": sum(1 for v in verdicts_unused.values() if len(v.types) > 1),
        "E_하위": dict(subtypes.most_common()),
        "예": examples,
        "후보_목록": {case: v.to_dict() for case, v in verdicts_unused.items() if v.types},
        "수율": yield_table(received, verdicts_all, has_meaning),
        "규칙_적중(정답_쌍_사건)": {k: sum(1 for v in labelled.values() if k in v.types)
                             for k in TYPES} | {"사건": len(labelled)},
        "정답_쌍_종류": {k: sum(1 for p in received.pairs
                            if k in pair_types(p, verdicts_all[p["심판번호"]])) for k in TYPES}
                      | {"A1": sum(1 for p in received.pairs
                                  if "A" in verdicts_all[p["심판번호"]].types
                                  and p.get("최종라벨") == "비유사"),
                         "A2": sum(1 for p in received.pairs if is_a2(p)),
                         "x4_있는_비유사": sum(1 for p in received.pairs
                                          if p.get("최종라벨") == "비유사" and p.get("x4"))},
        "서지_조회_per_쌍": lookups_per_pair(received, {str(r.get("출원번호")) for r in records}),
        "쌍_per_원문(전체)": round(len(received.pairs) / len(received.texts), 4)
        if received.texts else 0.0,
        "B": {"기준_표장": len(bases), "DB_안의_공존_쌍": len(b_pairs), "예": b_pairs[:10],
              "검색_어림": b_search_yield(judge, aliases),
              "서지_확인_어림": b_confirm_rate(records)},
    }
    out = Path(args.base) / "round3_scan.json"
    _write_json(out, payload)
    keys = ("대상", "게이트", "종류별_후보", "여러_종류", "E_하위", "규칙_적중(정답_쌍_사건)",
            "정답_쌍_종류", "서지_조회_per_쌍")
    print(json.dumps({k: payload[k] for k in keys}, ensure_ascii=False, indent=1))
    print(json.dumps(payload["수율"], ensure_ascii=False, indent=1))
    print(json.dumps({k: v for k, v in payload["B"].items() if k != "예"}, ensure_ascii=False))
    print(f"→ {out}")
    return 0


# ====================================================================
# 3절 — plan (호출 0)
# ====================================================================

def pool_rows(received: Received, rules: dict, kinds: dict) -> tuple[list[dict], dict]:
    """목록에서 거를 수 있는 것 — 종류·심결문 Y·출원번호 앞자리·받지 않음·기존 정답 쌍의 표장·받은
    사건의 목록 family·청구인당 심결월 1건·목록 family 당 1건."""
    common = rules["공통"]
    fetched = received.fetched
    pair_marks = received.pair_marks()
    families_taken = {r2.list_family_key(received.list_rows[c]) for c in fetched
                      if c in received.list_rows}
    claimants: set[tuple[str, str]] = set()
    families: set[str] = set()
    out = []
    excluded = Counter()
    rows = sorted(received.list_rows.values(), key=lambda r: (r["심결월"], r["심판번호"]),
                  reverse=True)
    for row in rows:
        number = row["심판번호"]
        if row["종류"] not in common["목록_종류"]:
            excluded["종류"] += 1
            continue
        if (row.get("심결문유무") or "").upper() != common["심결문유무"]:
            excluded["심결문 없음"] += 1
            continue
        prefixes = tuple(common["출원번호_앞자리"])
        if not re.sub(r"\D", "", row.get("출원번호", "")).startswith(prefixes):
            excluded["출원번호 앞자리"] += 1
            continue
        if number in fetched or number in received.pair_cases:
            excluded["받은 사건"] += 1
            continue
        marks = {re.sub(r"\D", "", row.get(k, "")) for k in ("출원번호", "등록번호")} - {""}
        if marks & pair_marks:
            excluded["기존 정답 쌍의 표장"] += 1
            continue
        family = r2.list_family_key(row)
        if family in families_taken:
            excluded["받은 사건과 같은 family"] += 1
            continue
        if family in families:
            excluded["family 중복"] += 1
            continue
        claimant = (r2.claimant_key(row), row["심결월"])
        figure_only = not (row.get("상표명칭") or "").strip()  # 규칙 파일 청구인당_심결월_예외
        if claimant[0] and claimant in claimants and not figure_only:
            excluded["청구인 같은 달"] += 1
            continue
        families.add(family)
        if claimant[0]:
            claimants.add(claimant)
        out.append(row)
    return out, dict(excluded.most_common())


def rate_of(yields: dict, kind: str, stratum: str) -> float:
    cell = yields[kind]["묶음"].get(stratum)
    if cell and cell["사건"] >= 20:
        return cell["쌍_per_원문"]
    return yields[kind]["전체"]["쌍_per_원문"]


def order_pool(pool: list[dict], kind: str, yields: dict,
               has_meaning: Callable[[str], bool]) -> list[tuple[float, dict]]:
    """종류마다 우선순위(규칙 파일) — 목록 묶음의 수율 높은 것 먼저 → 최근 심결월 → 심판번호."""
    scored = []
    for row in pool:
        strata = list_strata(row, has_meaning)
        rate = rate_of(yields, kind, strata[kind])
        if kind == "C":
            first = 0 if strata["C"] == "이름 없음" else 1
        elif kind == "E":
            first = {"뜻 있는 영문": 0, "뜻 있는 한글·섞임": 1, "이름 없음": 2}.get(strata["E"], 3)
        else:
            first = 0
        scored.append(((first, -rate, -int(row["심결월"]), row["심판번호"]), rate, row))
    scored.sort(key=lambda item: item[0])
    return [(rate, row) for _, rate, row in scored]


PLAN_ORDER = ("C", "E", "A")  # 후보 풀이 좁은 종류부터 고른다(규칙 파일 여러_종류)


def build_plan(pool: list[dict], allocation: dict[str, int], yields: dict,
               lookups_per_case: float, has_meaning: Callable[[str], bool], b_estimate: dict, *,
               b_base_count: int) -> dict:
    """종류별 원문 목록·호출·예상 정답 쌍. 원문 하나 = 2회(경로 조회 + PDF) + 서지 조회 몫
    lookups_per_case. 한 사건은 처음 고른 종류(C → E → A)에만 세고, 예상 정답 쌍은 고른 원문
    모두에서 종류마다 센다."""
    taken: set[str] = set()
    plan: dict[str, dict] = {}
    per_case = CALLS_PER_TRIAL + lookups_per_case
    for kind in PLAN_ORDER:
        ordered = [(rate, row) for rate, row in order_pool(pool, kind, yields, has_meaning)
                   if row["심판번호"] not in taken]
        budget = allocation.get(kind, 0)
        n = min(int(budget // per_case), len(ordered))
        chosen = ordered[:n]
        taken |= {row["심판번호"] for _, row in chosen}
        lookup_calls = int(round(n * lookups_per_case))
        expected = {t: round(sum(rate_of(yields, t, list_strata(row, has_meaning)[t])
                                 for _, row in chosen), 1) for t in TYPES}
        plan[kind] = {
            "배분": budget, "원문": n, "후보_풀": len(ordered),
            "호출": {"심결문_경로_조회": n, "PDF_받기": n, "상대_표장_서지_조회": lookup_calls,
                   "이미지_받기": 0, "합": n * CALLS_PER_TRIAL + lookup_calls},
            "카운터별": {"심판사항": n * CALLS_PER_TRIAL, "상표": lookup_calls},
            "예상_정답_쌍": expected[kind],
            "이_원문에서_나올_종류별_쌍": expected,
            "사건": [{"심판번호": row["심판번호"], "순위": i + 1, "수율": rate}
                   for i, (rate, row) in enumerate(chosen)],
        }
    b_budget = allocation.get("B", 0)
    per_search = min(b_estimate.get("상한3_평균", 0.0), 3.0)
    confirm = b_estimate.get("서지_확인_비율", 1.0)
    searches = min(int(b_budget // (1 + per_search)), b_base_count)
    biblio = int(round(searches * per_search))
    plan["B"] = {
        "배분": b_budget, "이름_검색": searches,
        "호출": {"B_이름_검색": searches, "B_서지_조회": biblio, "합": searches + biblio},
        "카운터별": {"상표": searches + biblio},
        "예상_정답_쌍": round(searches * per_search * confirm, 1),
        "어림": {"검색당_후보(상한 3)": per_search, "서지_확인_비율": confirm},
    }
    return plan


def plan_totals(plan: dict) -> dict:
    trial = sum(plan[k]["카운터별"].get("심판사항", 0) for k in ALL_TYPES)
    mark = sum(plan[k]["카운터별"].get("상표", 0) for k in ALL_TYPES)
    by_type = {t: round(sum(plan[k]["이_원문에서_나올_종류별_쌍"][t] for k in TYPES), 1)
               for t in TYPES} | {"B": plan["B"]["예상_정답_쌍"]}
    return {"수집_호출": trial + mark, "심판사항": trial, "상표": mark,
            "종류별_예상_정답_쌍(모든 원문)": by_type,
            "예상_정답_쌍_합(종류 겹침 포함)": round(sum(by_type.values()), 1)}


def allocation_grid(total: int, fixed_b: int, step: int = 50, floor: int = 50
                    ) -> list[dict[str, int]]:
    """B 를 고정하고 A·C·E 를 50 단위(종류마다 50 이상)로 나눈 배분들."""
    rest = total - fixed_b
    values = range(floor, rest - floor * 2 + 1, step)
    return [{"A": a, "C": c, "E": rest - a - c, "B": fixed_b} for a in values for c in values
            if rest - a - c >= floor and (rest - a - c) % step == 0]


def alternative_allocations(pool, total, fixed_b, yields, lookups_per_case, has_meaning,
                            b_estimate, b_base_count) -> dict[str, dict]:
    """다른 배분안(B 는 기본 몫 그대로 — 약한 라벨이라 합에 섞지 않는다) — ① A·C·E 예상 정답 쌍
    합이 가장 많은 배분 ② A·C·E 가운데 가장 적은 종류의 예상 쌍이 가장 큰 배분. 정하는 것은 사람."""
    scored = []
    for alloc in allocation_grid(total, fixed_b):
        totals = plan_totals(build_plan(pool, alloc, yields, lookups_per_case, has_meaning,
                                        b_estimate, b_base_count=b_base_count))
        by_type = {t: totals["종류별_예상_정답_쌍(모든 원문)"][t] for t in TYPES}
        scored.append((alloc, totals, sum(by_type.values()), min(by_type.values())))
    best_sum = max(scored, key=lambda s: (s[2], s[3]))
    best_min = max(scored, key=lambda s: (s[3], s[2]))
    return {"① A·C·E 정답 쌍 합 최대": {"배분": best_sum[0], **best_sum[1]},
            "② A·C·E 가운데 가장 적은 종류를 가장 많이": {"배분": best_min[0], **best_min[1]}}


def run_plan(args: argparse.Namespace) -> int:
    rules_path = Path(args.rules)
    rules = load_rules(rules_path)
    received = Received.load(Path(args.base))
    scan_path = Path(args.base) / "round3_scan.json"
    if not scan_path.exists():
        print("round3_scan.json 이 없습니다 — 먼저 scan")
        return EXIT_RULES
    scan = json.loads(scan_path.read_text(encoding="utf-8"))
    if scan.get("규칙_sha256") != file_sha(rules_path):
        print("scan 이 지금 규칙 파일로 만든 것이 아닙니다 — scan 을 다시")
        return EXIT_RULES
    kinds = tc.load_kinds()
    has_meaning = r2._load_has_meaning()
    pool, excluded = pool_rows(received, rules, kinds)
    yields = scan["수율"]
    lookups = scan["서지_조회_per_쌍"]
    b_estimate = {**scan["B"]["검색_어림"], "서지_확인_비율": scan["B"]["서지_확인_어림"]["비율"]}
    budget = rules["예산"]
    allocation = dict(budget["수집_기본_배분"])
    base_count = scan["B"]["기준_표장"]
    lookups_per_case = round(scan["쌍_per_원문(전체)"] * lookups, 4)
    plan = build_plan(pool, allocation, yields, lookups_per_case, has_meaning, b_estimate,
                      b_base_count=base_count)
    alternatives = alternative_allocations(pool, budget["수집"], allocation["B"], yields,
                                           lookups_per_case, has_meaning, b_estimate, base_count)
    b_heavy = build_plan(pool, {"A": 50, "C": 50, "E": 50, "B": budget["수집"] - 150}, yields,
                         lookups_per_case, has_meaning, b_estimate, b_base_count=base_count)
    alternatives["참고 — B 를 늘리면(A·C·E 50씩)"] = {
        "배분": {"A": 50, "C": 50, "E": 50, "B": budget["수집"] - 150}, **plan_totals(b_heavy),
        "주의": "B 는 규칙 라벨(약함)이라 A·C·E 와 같은 무게로 세지 않는다"}
    # 두 카운터를 따로 보면(코드는 심판사항·상표 카운터를 각각 월 950 으로 센다) — 심판사항 950 을
    # 모두 A·C·E 원문에(서지 조회·B 는 상표 카운터), 기본 배분의 비율로
    ace = sum(allocation[t] for t in TYPES)
    per_case = CALLS_PER_TRIAL + lookups_per_case
    trial_only = {t: int(budget["상한"] * allocation[t] / ace * per_case / CALLS_PER_TRIAL)
                  for t in TYPES} | {"B": allocation["B"]}
    alt = build_plan(pool, trial_only, yields, lookups_per_case, has_meaning, b_estimate,
                     b_base_count=base_count)
    alternatives["③ 두 카운터를 따로(심판사항 950 을 A·C·E 원문에)"] = {
        "배분": trial_only, **plan_totals(alt),
        "주의": ("서버 한도가 상품(API)별로 따로인지 확인 안 됨 — 사람이 마이페이지로 확인한 "
                "뒤에만. 상표 카운터는 시연 150·유명 50·서지 조회·B 를 함께 진다")}
    queue = []
    order = 0
    for kind in PLAN_ORDER:
        for item in plan[kind]["사건"]:
            order += 1
            row = received.list_rows[item["심판번호"]]
            strata = list_strata(row, has_meaning)
            queue.append({"심판번호": row["심판번호"], "종류": row["종류"], "심결월": row["심결월"],
                          "상표명칭": row["상표명칭"], "계획_종류": kind, "순위": order,
                          "수집종류": kind, "도형추정": "Y" if strata["C"] == "이름 없음" else "",
                          "has_meaning": "Y" if strata["E"].startswith("뜻 있는") else "",
                          "선정사유": f"3차 {kind}({TYPE_NAMES[kind]}) · 목록 묶음 "
                                     f"{strata[kind]} · 수율 {item['수율']}"})
    from src.axes.distinctiveness import load_distinctiveness

    judge = NameJudge.load()
    bases = b_base_records(db_records(), load_distinctiveness(), judge)
    bases.sort(key=lambda r: (-r["_요부_점수"], -len(r["_정규화"]), str(r.get("출원번호"))))
    b_queue = [{"순위": i + 1, "출원번호": r.get("출원번호"), "상표명": r["_이름"],
                "출원인": r.get("출원인", ""), "류": "|".join(map(str, r.get("류") or [])),
                "유사군": "|".join(r.get("유사군") or []), "검색어": r["_이름"],
                "요부_점수": r["_요부_점수"]}
               for i, r in enumerate(bases[:plan["B"]["이름_검색"]])]
    totals = plan_totals(plan)
    payload = {
        "시각": _now(), "규칙_sha256": file_sha(rules_path), "scan_시각": scan["시각"],
        "달": budget["월"], "시작_시각": rules["시작_시각"],
        "예산": {k: budget[k] for k in ("월_한도", "상한", "시연_예비", "유명_상표_마무리_예비",
                                       "수집", "여유")},
        "배분": allocation,
        "상한": {"수집_전체": budget["수집"], **{k: allocation[k] for k in ALL_TYPES}},
        "후보_풀": {"목록에서_거른_뒤": len(pool), "뺀_것": excluded},
        "수율": {k: yields[k]["전체"] for k in TYPES}, "서지_조회_per_쌍": lookups,
        "서지_조회_per_원문": lookups_per_case,
        "종류별": {k: {kk: vv for kk, vv in plan[k].items() if kk != "사건"} for k in ALL_TYPES},
        "합": totals,
        "다른_배분안": alternatives,
        "카운터": budget["카운터"],
        "호출_비용": rules["호출_비용"],
        "파일": {"A·C·E 원문 받기 순서": QUEUE_NAME, "B 이름 검색 순서": B_QUEUE_NAME},
    }
    base = Path(args.base)
    _write_json(base / PLAN_NAME, payload)
    _write_csv(base / QUEUE_NAME, QUEUE_COLUMNS, queue)
    _write_csv(base / B_QUEUE_NAME, B_QUEUE_COLUMNS, b_queue)
    print(json.dumps({k: payload[k] for k in ("예산", "배분", "후보_풀", "수율", "서지_조회_per_쌍",
                                              "종류별", "합", "다른_배분안")},
                     ensure_ascii=False, indent=1))
    print(f"→ {base / PLAN_NAME} · {base / QUEUE_NAME}({len(queue)}) · "
          f"{base / B_QUEUE_NAME}({len(b_queue)}) — [dry-run] 호출 0")
    return 0


# ====================================================================
# 4절 — 나누기
# ====================================================================

def split_of(key: str) -> str:
    """사건 단위 — sha256(소금 + 열쇠)의 앞 8자리 정수 % 5 == 0 이면 확인용(약 20%)."""
    digest = hashlib.sha256((SPLIT_SALT + str(key).strip()).encode("utf-8")).hexdigest()
    return "확인용" if int(digest[:8], 16) % 5 == 0 else "학습용"


def split_key(row: dict) -> str:
    """A·C·E 는 family(없으면 심판번호), B 는 기준 DB 표장의 출원번호."""
    if row.get("기준_출원번호"):
        return f"B:{row['기준_출원번호']}"
    return f"F:{row['family']}" if (row.get("family") or "").strip() else f"T:{row['심판번호']}"


def run_split(args: argparse.Namespace) -> int:
    base = Path(args.base)
    rows = [r for r in _read_csv(base / "labels.csv") if (r.get("round") or "") == str(ROUND)]
    b_rows = _read_csv(base / B_PAIRS_NAME)
    counts = Counter(split_of(split_key(r)) for r in rows + b_rows)
    print(f"3차 행 {len(rows)} · B 쌍 {len(b_rows)} → {dict(counts)} "
          "(규칙: sha256('marklens-round3-split-v1:' + 열쇠)[:8] % 5 == 0 → 확인용)")
    return 0


# ====================================================================
# run — 실호출 (계획표대로)
# ====================================================================

class Stop(RuntimeError):
    def __init__(self, message: str, code: int = EXIT_STOP):
        super().__init__(message)
        self.code = code


def check_start(now: datetime, start: str, counter_month: str, plan_month: str) -> None:
    """시작 시각(KST) 전이면, 카운터의 달(UTC)이 계획표의 달이 아니면 Stop(5)."""
    begin = datetime.fromisoformat(start)
    if now < begin:
        stamp = now.astimezone(KST).isoformat(timespec="seconds")
        raise Stop(f"아직 {begin.isoformat()} 전입니다(지금 {stamp}) — 12월 한도가 열린 뒤에 "
                   "실행합니다", EXIT_TOO_EARLY)
    if counter_month != plan_month:
        raise Stop(f"호출 카운터의 달이 {counter_month} 입니다(카운터는 UTC 기준 — {plan_month} 은 "
                   "2026-12-01 09:00 KST 부터). 지금 부르면 12월 호출이 지난달 카운터에 쌓입니다",
                   EXIT_TOO_EARLY)


def load_state(path: Path, plan_sha: str) -> dict:
    if path.exists():
        state = json.loads(path.read_text(encoding="utf-8"))
        if state.get("계획_sha256") != plan_sha:
            raise Stop("실행 기록이 지금 계획표의 것이 아닙니다 — 계획표를 다시 만들었으면 기록을 "
                       "옮겨 두고 시작", EXIT_RULES)
        return state
    return {"계획_sha256": plan_sha, "호출": {k: 0 for k in ALL_TYPES}, "기록": []}


def remaining(state: dict, plan: dict, kind: str) -> int:
    spent_total = sum(state["호출"].values())
    return max(0, min(plan["상한"][kind] - state["호출"][kind],
                      plan["상한"]["수집_전체"] - spent_total))


def fetch_type(kind: str, plan: dict, state: dict, base: Path, max_calls: int,
               session_factory: Callable[[int], tc.Session]) -> int:
    """A·C·E — 그 종류의 원문 받기(trials_collect fetch 를 그 종류 순서 큐로). 상대 표장 서지
    조회는 라벨 뒤 trials_enrich lookup 으로(계획표의 종류별 서지 몫 안에서)."""
    queue_rows = [r for r in _read_csv(base / QUEUE_NAME) if r.get("계획_종류") == kind]
    reserve = plan["종류별"][kind]["호출"]["상대_표장_서지_조회"]
    cap = min(max_calls, max(0, remaining(state, plan, kind) - reserve))
    if cap < CALLS_PER_TRIAL:
        raise Stop(f"{kind}: 남은 원문 받기 몫 {cap}회(서지 조회 몫 {reserve} 를 남김) — 상한")
    part = base / f"round3_fetch_{kind}.csv"
    _write_csv(part, QUEUE_COLUMNS, queue_rows)
    session = session_factory(cap)
    args = argparse.Namespace(queue=str(part), limit=0, retry_failed=False, skip_no_doc=False,
                              kind_priority="", prefer_doc=False, trial=None, kind_cap="",
                              kinds_config=tc.KINDS_CONFIG_PATH)
    try:
        code = tc.run_fetch(args, session)
    finally:
        state["호출"][kind] += session.counted
        state["기록"].append({"시각": _now(), "종류": kind, "카운터": "심판사항",
                            "호출": session.counted, "API": session.api_calls,
                            "다운로드": session.downloads})
    return code


def _b_pick(items: list[dict], base: dict, judge: NameJudge, aliases: dict[str, str],
            limit: int) -> list[dict]:
    base_applicants = applicant_keys(base.get("출원인", ""), aliases)
    base_classes = {c for c in str(base.get("류", "")).split("|") if c}
    picked = []
    for item in items:
        status = str(item.get("ApplicationStatus", ""))
        applicant = str(item.get("ApplicantName", ""))
        classes = {str(int(c)) for code in item.get("GoodClassificationCode") or []
                   for c in re.findall(r"\d+", str(code))}
        if "등록" not in status or applicant_keys(applicant, aliases) & base_applicants:
            continue
        if not classes or classes & base_classes:
            continue
        verdict = judge.judge(base["상표명"], str(item.get("Title", "")))
        if verdict:
            picked.append((verdict, item))
    picked.sort(key=lambda p: (p[0][0] != "같음", -p[0][1], -p[0][2],
                               str(p[1].get("RegistrationDate", ""))))
    return [{**item, "_이름": verdict} for verdict, item in picked[:limit]]


def b_run(plan: dict, state: dict, base_dir: Path, max_calls: int, args) -> int:
    """B — 기준 표장마다 이름 검색 1회 → 고르기(호출 0) → 고른 후보마다 서지 1회 → 유사군 겹침 0
    이면 B 쌍(규칙 라벨)."""
    from backend.scripts import collect_pipeline as cp
    from backend.src.core import kipris_client as kc

    if args.key_env or args.counter:
        info = cp.use_key_and_counter(key_env=args.key_env, counter=args.counter)
    else:
        info = {"키": "KIPRIS_ACCESS_KEY(.env)", "카운터": str(kc.limiter.counter_path),
                "이번_달": kc.limiter.used_this_month(), "오늘": kc.limiter.used_today()}
    print(f"- 상표 API: {info}")
    judge, aliases = NameJudge.load(), load_aliases()
    done = {row["기준_출원번호"] for row in _read_csv(base_dir / B_PAIRS_NAME)}
    searched = set(state.setdefault("B_검색함", []))
    raw_dir = base_dir / "round3_raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    spent = 0
    streak = 0
    pairs_out: list[dict] = []

    def charge(call: Callable[[], str], what: str) -> str | None:
        nonlocal spent, streak
        if spent >= max_calls or remaining(state, plan, "B") <= 0:
            raise Stop("B: 상한")
        spent += 1
        state["호출"]["B"] += 1
        try:
            text = call()
        except kc.CallBudgetExceeded as exc:
            spent -= 1
            state["호출"]["B"] -= 1
            raise Stop(f"B: 카운터 예산 — {exc}") from None
        except kc.KiprisError as exc:
            streak += 1
            state["기록"].append({"시각": _now(), "종류": "B", "오류": type(exc).__name__,
                                "무엇": what})
            if streak >= tc.MAX_CONSECUTIVE_ERRORS:
                raise Stop(f"B: 오류 연속 {streak}회") from None
            return None
        streak = 0
        return text

    try:
        for row in _read_csv(base_dir / B_QUEUE_NAME):
            appno = row["출원번호"]
            if appno in searched or appno in done:
                continue
            flags = {"registration", *kc.ADVANCED_MARK_TYPE_FLAGS, *kc.ADVANCED_COMPOSITION_FLAGS}
            params = {"trademarkName": row["검색어"], **kc.build_advanced_flags(flags),
                      "pageNo": "1", "numOfRows": str(kc.ADVANCED_MAX_ROWS)}
            xml_text = charge(lambda: kc._get(kc.ADVANCED_SEARCH_URL, params,  # noqa: SLF001
                                              auth_param="ServiceKey"), f"검색 {appno}")
            searched.add(appno)
            state["B_검색함"] = sorted(searched)
            if xml_text is None:
                continue
            (raw_dir / f"b_search_{appno}.xml").write_text(xml_text, encoding="utf-8")
            try:
                items = [kc.normalize_advanced_item(i) for i in kc.parse_items(xml_text)]
            except kc.KiprisError:
                items = []
            for item in _b_pick(items, row, judge, aliases, 3):
                number = str(item.get("ApplicationNumber", ""))
                if not number:
                    continue
                detail_xml = charge(lambda n=number: kc.bibliography_detail_raw(n),
                                    f"서지 {number}")
                if detail_xml is None:
                    continue
                (raw_dir / f"b_biblio_{number}.xml").write_text(detail_xml, encoding="utf-8")
                detail = kc.parse_bibliography_detail(detail_xml)
                overlap = jaccard(str(row["유사군"]).split("|"),
                                  detail.get("similarity_codes") or [])
                if overlap > 0 or "등록" not in str(detail.get("register_status") or "등록"):
                    continue
                verdict = item["_이름"]
                pair = {"기준_출원번호": appno, "기준_상표명": row["상표명"],
                        "기준_출원인": row["출원인"], "기준_류": row["류"],
                        "후보_출원번호": number,
                        "후보_등록번호": detail.get("registration_number") or "",
                        "후보_상표명": item.get("Title", ""),
                        "후보_출원인": item.get("ApplicantName", ""),
                        "후보_류": "|".join(map(str, detail.get("nice_classes") or [])),
                        "이름": verdict[0], "호칭": verdict[1], "철자": verdict[2],
                        "유사군_겹침": overlap, "라벨": B_LABEL, "라벨출처": B_LABEL_SOURCE,
                        "라벨_강도": "약함", "출처": "3차 B 이름 검색", "일시": _now()}
                pair["나누기"] = split_of(split_key(pair))
                pairs_out.append(pair)
    finally:
        existing = _read_csv(base_dir / B_PAIRS_NAME)
        if pairs_out or not (base_dir / B_PAIRS_NAME).exists():
            _write_csv(base_dir / B_PAIRS_NAME, B_PAIR_COLUMNS, existing + pairs_out)
        state["기록"].append({"시각": _now(), "종류": "B", "카운터": "상표", "호출": spent,
                            "B_쌍": len(pairs_out)})
    print(f"- B: 호출 {spent}회 · 새 B 쌍 {len(pairs_out)}")
    return 0


def run_run(args: argparse.Namespace, *, now: datetime | None = None,
            session_factory: Callable[[int], tc.Session] | None = None) -> int:
    base = Path(args.base)
    plan_path = base / PLAN_NAME
    if not plan_path.exists():
        print("계획표가 없습니다 — 먼저 plan")
        return EXIT_RULES
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    if plan.get("규칙_sha256") != file_sha(Path(args.rules)):
        print("규칙 파일이 계획표를 만들 때와 다릅니다 — 규칙을 고쳤으면 scan·plan 부터 "
              "다시(보고할 것)")
        return EXIT_RULES
    from backend.src.core import kipris_client as kc

    now = now or datetime.now(KST)
    kinds = ALL_TYPES if args.type == "all" else (args.type,)
    month = kc.RateLimiter._month_key()  # noqa: SLF001 — 카운터가 쓰는 달(UTC)
    state_path = base / STATE_NAME
    try:
        check_start(now, plan["시작_시각"], month, plan["달"])
        state = load_state(state_path, file_sha(plan_path))
    except Stop as exc:
        print(f"[멈춤] {exc}")
        return exc.code
    factory = session_factory or (lambda cap: tc.Session(max_calls=cap))
    code = 0
    try:
        for kind in kinds:
            left = remaining(state, plan, kind)
            print(f"## {kind}({TYPE_NAMES[kind]}) — 남은 몫 {left}회 · "
                  f"이번 상한 {args.max_calls}회")
            if kind == "B":
                code = b_run(plan, state, base, min(args.max_calls, left), args) or code
            else:
                code = fetch_type(kind, plan, state, base, args.max_calls, factory) or code
    except Stop as exc:
        print(f"[멈춤] {exc}")
        code = exc.code
    except kc.CallBudgetExceeded as exc:
        print(f"[멈춤] 카운터 예산 — {exc}")
        code = EXIT_STOP
    finally:
        _write_json(state_path, state)
        print(f"- 누적 호출(계획표 기준): {state['호출']} / 상한 {plan['상한']} → {state_path}")
    return code


# ====================================================================
# CLI
# ====================================================================

def run_inventory(args: argparse.Namespace) -> int:
    payload = inventory(Received.load(Path(args.base)))
    out = Path(args.base) / "round3_inventory.json"
    _write_json(out, payload)
    print(json.dumps(payload, ensure_ascii=False, indent=1))
    print(f"→ {out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--base", default=str(TRIALS_DIR))
    parser.add_argument("--rules", default=str(RULES_PATH))
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("inventory")
    sub.add_parser("scan")
    sub.add_parser("plan")
    sub.add_parser("split")
    p_run = sub.add_parser("run", help="실호출 — 2026-12-01 00:00 KST 전이면 멈춘다")
    p_run.add_argument("--type", choices=("A", "B", "C", "E", "all"), required=True)
    p_run.add_argument("--max-calls", type=int, required=True,
                       help="이번 실행 상한(계획표 몫 안에서)")
    p_run.add_argument("--key-env",
                       help="B: 상표 API 키를 담은 환경 변수 이름(팀원 키는 허락받은 경우만)")
    p_run.add_argument("--counter", type=Path, help="B: 그 키의 카운터 파일")
    args = parser.parse_args(argv)
    runners = {"inventory": run_inventory, "scan": run_scan, "plan": run_plan,
               "split": run_split, "run": run_run}
    return runners[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
