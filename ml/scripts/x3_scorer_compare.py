"""관념(뜻) 점수를 내는 방식을 같은 잣대로 견준다 — 재고 견줘서 보고만 한다.

진단(ml/scripts/x3_diagnosis.py, docs/MarkLens_관념축_진단.md)에서 지금 방식은 번역어를 넣어도
원래 상표를 뜻으로는 찾지 못했고 무관한 낱말끼리 높게 나오는 경우가 있었다. 번역어·동의어는 높게,
무관한 낱말은 낮게 주는 방식을 고른다. 서비스 코드·모델 파일·등급 기준은 바꾸지 않는다 — 견줄
방식은 이 스크립트 안에서만 구현한다.

    bundles   묶음 만들기(진단 묶음을 반씩 + 무관한 사전어 500 + 낱말 쌍) → 저장소 밖 bundles.json
    freeze    설정(묶음 목록·나누는 방법·방식·지표·고르는 규칙·부트스트랩)을 결과 전에 고정
    run       기준용에서만 방식마다 (가)–(사)를 잰다 → ml/data/trials/x3_scorer_results.json
    report    표 → ml/data/trials/x3_scorer_report.md

방식
    M0  지금 방식 그대로 — 쌍의 약한 낱말을 뺀 부분(요부)으로 점수, "뜻이 있다"는 판정은 이름
        전체로.
    M1  M0 에서 결함 둘만 고침 — 약한 낱말을 빼고 남은 것에 뜻을 잴 낱말(사전어)이 없으면 이름
        전체로 견주고, 판정과 점수가 같은 글자를 본다.
    M2·M3·M4  M1 에서 임베딩 모델만 바꿈 — LaBSE, multilingual-e5-base,
        paraphrase-multilingual-mpnet-base-v2. 기준선은 지금과 같은 절차(DB 의 뜻 있는 이름에서
        무작위 200쌍·seed 0 의 코사인 평균)로 모델마다 다시 잰다.

확인용은 열지 않고 계산도 하지 않는다. 묶음 목록·측정 결과는 저장소 밖 폴더(--archive, 기본
~/marklens-archive/x3-scorer-20261129/)와 ml/data/trials/ 에만 둔다. KIPRIS 호출 0.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np

ML_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = ML_ROOT.parent
for _root in (ML_ROOT, REPO_ROOT):
    if str(_root) not in sys.path:
        sys.path.insert(0, str(_root))

from src.axes import x3_semantic as x3  # noqa: E402
from src.axes.x1_phonetic import normalize_name  # noqa: E402

TRIALS = ML_ROOT / "data" / "trials"
STEM = "x3_scorer"
ARCHIVE = Path.home() / "marklens-archive" / "x3-scorer-20261129"
METADATA = ML_ROOT / "data" / "kipris_metadata.json"
LABELS = TRIALS / "labels.csv"
WEAK_TOKENS = REPO_ROOT / "shared" / "distinctiveness" / "weak_tokens.json"
EXIT_STOP = 3
EXIT_REFUSED = 4

SEED = 0
BOOTSTRAP = 1000
HALVES = ("기준용", "확인용")
BASE = HALVES[0]
MINILM = x3.DEFAULT_MODEL
EMBEDDERS = {
    "MiniLM": MINILM,
    "LaBSE": "sentence-transformers/LaBSE",
    "e5-base": "intfloat/multilingual-e5-base",
    "mpnet": "sentence-transformers/paraphrase-multilingual-mpnet-base-v2",
}
# 방식 → (임베딩 모델, 결함 둘을 고쳤는가)
METHODS = {"M0": ("MiniLM", False), "M1": ("MiniLM", True), "M2": ("LaBSE", True),
           "M3": ("e5-base", True), "M4": ("mpnet", True)}
METHOD_TEXT = {"M0": "지금 방식(MiniLM)", "M1": "결함 둘만 고침(MiniLM)", "M2": "LaBSE",
               "M3": "multilingual-e5-base", "M4": "paraphrase-multilingual-mpnet-base-v2"}
BASELINE_PAIRS = 200
EXTRA_PER_LANGUAGE = 250
EXTRA_ZIPF = (3.5, 5.0)
# 빈도표의 한글 항목에는 활용형·조사가 붙은 꼴이 섞여 있다 — 마지막 음절이 이런 것은 뺀다
KO_ENDINGS = frozenset(
    "다고며면서게지요니까는은을를에의로와과도만한할된될던여워웠었았겠히럼려라죠네든듯운울"
    "인일임음함됨해했하되돼않없있같싶것수때뿐채척데줄적째씩들께랑이가")
PAIRS_PER_GROUP = {"번역_흔한": 100, "번역_덜_흔한": 100, "동의어_한글": 50, "동의어_영문": 50}
FALSE_RATES = (0.05, 0.01)  # (다) 무관한 질의가 넘는 비율
MAIN_RATE = 0.05
CLOSE_MARGIN = 0.05  # 1위와의 차이가 이 안이면 가벼운 쪽
SLOW_MS = 50.0  # 이름 하나를 계산하는 시간이 이것을 넘으면 후보에서 뺌
MIN_GAIN = 0.20  # 고른 방식이 M0 보다 이만큼 높지 않으면 "모델을 바꾸는 것으로는 안 된다"
WEAK_RUN_SERVICE = 2  # 서비스 엔진이 쓰는 약한 낱말 결합 규칙(계수 JSON weak_run.version)
WEAK_RUN_FEATURES = 1  # 학습 특징(pairs_features.py)이 쓰는 규칙 — 분쟁 쌍의 저장값 검산용
LIST_SIZE = 20
COST_SINGLE = 50  # 이름 하나를 계산하는 시간 — 이만큼 재서 중앙값

SETTINGS = {
    "목적": ("관념(뜻) 점수를 내는 방식을 같은 잣대로 "
        "견줘 하나를 고른다. 재고 견줘서 보고만 한다 — "
           "서비스 코드·모델 파일·등급 기준은 바꾸지 않는다."),
    "나누는_방법": ("질의 글자(UTF-8)의 sha256 첫 바이트가 짝수면 기준용, 홀수면 확인용. 낱말 쌍은 "
        "첫 낱말의 글자로. 확인용은 이번에 열지 않고 계산도 하지 않는다."),
    "묶음_진단": ("진단 세션의 묶음(번역어 108·동의어 54·무관한 사전어 100·흔한 낱말만 같음 50·"
        "지어낸 이름 50 — ~/marklens-archive/x3-diagnosis-20261129/bundles.json)을 위 방법으로 "
        "나눈다. 진단에서 이 묶음 전체의 합계(지금 방식의 결과)를 이미 봤다."),
    "묶음_무관한_사전어": ("빈도표(wordfreq — 관념 축이 "
        "쓰는 표)에서 random.Random(0) 으로 한글 250·"
        f"영어 250. 한글: 한글 2–4음절, zipf {EXTRA_ZIPF[0]}–{EXTRA_ZIPF[1]}, 관념 축의 사전어 "
        "판정을 통과, 마지막 음절이 조사·어미 꼴(KO_ENDINGS)이 아닌 것. 영어: 소문자 알파벳 "
        f"4–10자, zipf {EXTRA_ZIPF[0]}–{EXTRA_ZIPF[1]}, 사전어 판정 통과. DB 이름의 낱말과 글자가 "
        "같은 것, 식별력 사전(weak_tokens.json)의 약한 낱말, 진단 묶음의 무관한 사전어는 뺀다. "
        "후보를 글자 순으로 늘어놓고 뽑는다."),
    "묶음_낱말_쌍": ("DB 와 무관한 일반 낱말(원본 목록은 이 세션에서 손으로 적음 — 저장소 밖 "
        "wordpairs_source.json). 번역 쌍 200(흔한 명사 "
        "100·덜 흔한 명사 100 — 한글·영어), 동의어 쌍 "
        "100(한글 50·영어 50). 어느 쪽이든 DB 이름의 낱말과 글자가 같은 쌍을 빼고 앞에서부터 그 "
        "수만큼. 무작위 쌍 300 = 같은 갈래 안에서 random.Random(0) 으로 짝을 섞은 것(자기 짝이 "
        "아닌 것과 — 번역 200·동의어 100)."),
    "DB_이름": ("상표한글명을 서비스와 같이 다듬은 것(clean_name → 접미어 분리) 가운데 뜻이 있다고 "
        "판정되는 고유한 이름 전부."),
    "방식": {
        "M0": ("지금 방식 그대로 — 서비스의 쌍별 계산(compute_pair_axes 의 관념 부분): 제외 낱말 = "
               "pair_generic(질의, 이름, 업종 없음, 결합 규칙 2), 판정 = 양쪽 이름 전체에 사전어가 "
               "있는가, 점수 = 제외 낱말을 뺀 글자끼리(남은 것에 사전어가 없으면 0, 글자가 같으면 "
               "1, 아니면 MiniLM 코사인을 기준선 0.3313 으로 "
               "다시 맞춘 값). 판정이 꺼지면 점수 없음."),
        "M1": ("M0 에서 결함 둘만 — 제외 낱말을 뺀 뒤 어느 한쪽이라도 사전어가 남지 않으면 양쪽 "
               "모두 이름 전체로 견준다. 판정은 실제로 견주는 글자에 사전어가 있는가(점수와 같은 "
               "글자). 임베딩·기준선은 M0 과 같다."),
        "M2": "M1 에서 임베딩만 sentence-transformers/LaBSE.",
        "M3": "M1 에서 임베딩만 intfloat/multilingual-e5-base(양쪽에 'query: ' 접두어).",
        "M4": "M1 에서 임베딩만 sentence-transformers/paraphrase-multilingual-mpnet-base-v2.",
        "기준선": (f"M2–M4 는 지금과 같은 절차(x3_benchmark.baseline_pairs — DB 의 뜻 있는 이름의 "
                 f"정규화 글자에서 무작위 {BASELINE_PAIRS}쌍·seed 0 의 코사인 평균)로 지금 DB 에서 "
                 "다시 잰다. M0·M1 은 서비스의 값 0.3313 그대로(다시 잰 값은 참고로 적는다)."),
        "판정": ("'뜻이 있는 이름인지' 규칙(관념 축의 사전어 판정)은 M1–M4 에서 같다. 판정에서 "
               "빠지는 질의 수는 따로 보고한다."),
    },
    "재는_것": {
        "가": ("찾기 — 기준용 번역어·동의어 질의마다 DB 이름 전부를 뜻 점수로 줄 세웠을 때 원래 "
              "상표의 순위(같은 점수는 가운데 순위, 점수 "
              "없음은 맨 뒤). 1위 비율·앞 5 비율·중앙 순위. "
              "소리가 다른 순수 번역어(진단 묶음의 '전체·다름')는 따로."),
        "나": ("가르기 — 맞는 짝의 점수(번역어·동의어 질의와 원래 상표, 점수 없음은 0) 대 무관한 "
              "질의(진단 묶음의 무관한 사전어 + 새로 뽑은 사전어, 기준용)가 DB 에서 얻는 최고 "
              "점수(뜻이 없다고 판정되면 0)의 AUC 와 95% 구간."),
        "다": ("운영점 — 무관한 질의의 5%만 넘는 문턱(그 최고 점수를 큰 순으로 늘어놓았을 때 "
              "⌊0.05·n⌋ 번째 다음 값 — 그보다 큰 질의가 5% 이하)을 정하고 맞는 짝이 그 문턱을 "
              "넘는 비율. 1% 문턱에서도."),
        "라": ("낱말 쌍 — 기준용 번역 쌍·동의어 쌍 대 무작위 쌍의 AUC(그 방식의 점수, 점수 없는 "
              "쌍은 빼고 수를 적는다). 덜 흔한 낱말은 따로. 참고로 판정·약한 낱말 처리 없이 낱말 "
              "그대로의 임베딩 점수로도."),
        "마": ("실제 분쟁 쌍 — 진단의 기준용 가운데 양쪽에 뜻이 있는 쌍(150). 제외 낱말은 학습 "
              "특징과 같이(쌍의 유사군, 결합 규칙 1), "
              "유사·비유사는 표장라벨(없으면 최종라벨), 사건 "
              "가중 AUC 와 묶음 부트스트랩 구간. 이름이 같은데 0점(또는 점수 없음)인 쌍의 수."),
        "바": "흔한 낱말만 같은 질의·지어낸 이름 질의(기준용)가 (다)의 5% 문턱을 넘는 비율.",
        "사": ("비용 — 모델 파일 크기(HuggingFace 캐시), 메모리(모델을 올리고 DB 이름을 계산한 "
              "뒤의 RSS 증가 — 따로 띄운 프로세스), DB 이름 전부를 미리 계산하는 시간, 이름 하나를 "
              f"계산하는 시간({COST_SINGLE}번의 중앙값)."),
    },
    "부트스트랩": {"횟수": BOOTSTRAP, "씨앗": SEED,
               "단위": "(나)(라) 질의·쌍 복원추출, (마) 묶음(사건) 복원추출"},
    "고르는_규칙": {
        "주_지표": "(다)의 5% 문턱 통과 비율. 가장 높은 방식을 고른다.",
        "가까우면": (f"1위와의 차이가 {int(CLOSE_MARGIN * 100)}%p 안인 방식이 있으면 (사)가 가벼운 "
                  "쪽 — 이름 하나를 계산하는 시간이 짧은 쪽(같으면 파일이 작은 쪽)."),
        "느리면": f"이름 하나를 계산하는 시간이 {SLOW_MS:.0f}ms 를 넘는 방식은 후보에서 뺀다.",
        "분쟁_쌍": "(마)는 표본이 작아 고르는 기준으로 쓰지 않고 보고만 한다.",
        "결론": (f"고른 방식의 주 지표가 M0 보다 {int(MIN_GAIN * 100)}%p 이상 높지 않으면 '모델을 "
               "바꾸는 것으로는 안 된다'로 결론짓고, DB 이름마다 번역어·동의어 목록을 두는 대응표 "
               "방식을 다음 후보로 적는다(이번에 만들지 않는다)."),
    },
}


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _round(value, digits: int = 4):
    if value is None:
        return None
    value = float(value)
    return None if np.isnan(value) else round(value, digits)


def file_sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def settings_sha256(bundles_sha: str) -> str:
    payload = {"설정": SETTINGS, "묶음_sha256": bundles_sha}
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()


def half(text: str) -> str:
    """기준용·확인용 — 글자의 sha256 첫 바이트가 짝수면 기준용."""
    return HALVES[hashlib.sha256(text.encode("utf-8")).digest()[0] % 2]


def share(count: int, total: int) -> float | None:
    return round(count / total, 4) if total else None


# ---- 묶음 --------------------------------------------------------------------------------------

def db_tokens(records: list[dict]) -> set[str]:
    out: set[str] = set()
    for record in records:
        out.update(normalize_name(str(record.get("상표한글명") or "")))
    return out


def extra_pool(language: str, banned: set[str]) -> list[str]:
    """빈도표에서 무관한 사전어 후보 — 글자 순."""
    low, high = EXTRA_ZIPF
    pattern = re.compile(r"[가-힣]{2,4}" if language == "ko" else r"[a-z]{4,10}")
    table = x3._frequency_table(language)  # noqa: SLF001 — 관념 축이 쓰는 빈도표
    out = []
    for token in table:
        if not pattern.fullmatch(token) or token in banned:
            continue
        if language == "ko" and token[-1] in KO_ENDINGS:
            continue
        if low <= x3.token_zipf(token) <= high and x3._is_word(token):  # noqa: SLF001
            out.append(token)
    return sorted(out)


def sample_extra(pools: dict[str, list[str]], count: int = EXTRA_PER_LANGUAGE,
                 seed: int = SEED) -> list[dict]:
    rng = random.Random(seed)
    out = []
    for language in ("ko", "en"):
        pool = pools[language]
        for word in rng.sample(pool, min(count, len(pool))):
            out.append({"질의": word, "언어": language, "반": half(word)})
    return out


def pick_pairs(source: dict, banned: set[str]) -> tuple[dict[str, list[list[str]]], list[str]]:
    """원본 목록에서 DB 이름의 낱말과 겹치지 않는 쌍을 앞에서부터 정해진 수만큼."""
    out: dict[str, list[list[str]]] = {}
    problems = []
    for group, count in PAIRS_PER_GROUP.items():
        seen: set[str] = set()
        kept = []
        for first, second in source.get(group, []):
            words = set(normalize_name(first)) | set(normalize_name(second))
            if words & banned or first in seen:
                continue
            seen.add(first)
            kept.append([first, second])
            if len(kept) == count:
                break
        if len(kept) < count:
            problems.append(f"{group}: {count}쌍이 필요한데 {len(kept)}쌍")
        out[group] = kept
    return out, problems


def shuffled_pairs(pairs: list[list[str]], rng: random.Random) -> list[list[str]]:
    """자기 짝이 아닌 것과 섞은 쌍 — 첫 낱말은 그대로 두고 둘째 낱말만 돌려 맞춘다."""
    n = len(pairs)
    if n < 2:
        return []
    order = list(range(n))
    while True:
        rng.shuffle(order)
        if all(index != target for index, target in enumerate(order)):
            break
    return [[pairs[index][0], pairs[target][1]] for index, target in enumerate(order)]


def build_bundles(diagnosis: dict, records: list[dict], weak: set[str], source: dict
                  ) -> tuple[dict, list[str]]:
    tokens = db_tokens(records)
    out: dict = {"진단": {}, "무관한_사전어_추가": [], "낱말_쌍": {}}
    for name, items in diagnosis.items():
        out["진단"][name] = [{**item, "반": half(item["질의"])} for item in items]
    used = {item["질의"] for item in diagnosis.get("다_무관한_사전어", [])}
    banned = tokens | weak | used
    out["무관한_사전어_추가"] = sample_extra({"ko": extra_pool("ko", banned),
                                         "en": extra_pool("en", banned)})
    picked, problems = pick_pairs(source, tokens)
    rng = random.Random(SEED)
    for group, pairs in picked.items():
        kind = "번역" if group.startswith("번역") else "동의어"
        rows = [{"낱말": pair, "갈래": group, "종류": kind, "반": half(pair[0])} for pair in pairs]
        rows += [{"낱말": pair, "갈래": group, "종류": "무작위", "반": half(pair[0])}
                 for pair in shuffled_pairs(pairs, rng)]
        out["낱말_쌍"][group] = rows
    return out, problems


def bundle_counts(bundles: dict) -> dict:
    def by_half(items):
        return {name: sum(1 for item in items if item["반"] == name) for name in HALVES}

    counts = {f"진단·{name}": by_half(items) for name, items in bundles["진단"].items()}
    counts["무관한_사전어_추가"] = by_half(bundles["무관한_사전어_추가"])
    for group, rows in bundles["낱말_쌍"].items():
        for kind in ("번역", "동의어", "무작위"):
            picked = [row for row in rows if row["종류"] == kind]
            if picked:
                counts[f"낱말_쌍·{group}·{kind}"] = by_half(picked)
    return counts


# ---- 점수: 방식 --------------------------------------------------------------------------------

def has_word(tokens) -> bool:
    return any(x3._is_word(token) for token in tokens)  # noqa: SLF001 — 관념 축의 사전어 판정


def text_of(tokens) -> str:
    return " ".join(x3._expand_token(token) for token in tokens)  # noqa: SLF001


class Pair:
    """한 쌍에서 방식과 상관없이 정해지는 것 — 견줄 글자와 판정."""

    __slots__ = ("gate_full", "word_left", "reduced", "full")

    def __init__(self, name_a: str, name_b: str, generic: frozenset[str]):
        full_a, full_b = normalize_name(name_a), normalize_name(name_b)
        left_a = normalize_name(name_a, extra_generic=generic)
        left_b = normalize_name(name_b, extra_generic=generic)
        self.gate_full = has_word(full_a) and has_word(full_b)  # 이름 전체로 본 판정(M0)
        self.word_left = has_word(left_a) and has_word(left_b)  # 약한 낱말을 뺀 뒤에도 사전어가
        self.reduced = (text_of(left_a), text_of(left_b))
        self.full = (text_of(full_a), text_of(full_b))

    def texts(self, fixed: bool) -> tuple[str, str] | None:
        """그 방식이 임베딩으로 견주는 글자 — 없으면(점수 없음·0점) None."""
        if not self.gate_full:
            return None
        if self.word_left:
            return self.reduced
        return self.full if fixed else None


class Space:
    """임베딩 모델 하나 — 글자 → 단위 벡터(캐시), 기준선으로 다시 맞춘 점수."""

    def __init__(self, embedder, baseline: float):
        self.embedder = embedder
        self.baseline = float(baseline)
        self.cache: dict[str, np.ndarray] = {}

    def prepare(self, texts) -> None:
        missing = sorted({text for text in texts if text not in self.cache})
        if missing:
            for text, vector in zip(missing, self.embedder.embed_many(missing)):
                self.cache[text] = vector

    def similarity(self, text_a: str, text_b: str) -> float:
        if text_a == text_b:
            return 1.0
        if text_b < text_a:  # 서비스와 같은 순서(대칭)
            text_a, text_b = text_b, text_a
        cosine = float(np.dot(self.cache[text_a], self.cache[text_b]))
        return x3.recalibrate(cosine, self.baseline)


def score(pair: Pair, space: Space, fixed: bool) -> float | None:
    """그 방식의 뜻 점수 — 판정이 꺼지면 None. M0(fixed False)은 남은 것에 사전어가 없으면 0."""
    if not pair.gate_full:
        return None
    texts = pair.texts(fixed)
    if texts is None:
        return 0.0
    return space.similarity(*texts)


class Namer:
    """서비스와 같이 이름을 다듬고(clean_name → 접미어 분리) 쌍의 제외 낱말을 구한다."""

    def __init__(self, distinct):
        from src.axes import pair_axes as pa

        self.distinct = distinct
        self.clean = pa.clean_name
        self._names: dict[str, str] = {}

    def name(self, raw: str) -> str:
        if raw not in self._names:
            self._names[raw] = self.distinct.split_goods_suffix(self.clean(raw))
        return self._names[raw]

    def pair(self, name_a: str, name_b: str, goods=None, *,
             weak_run: int = WEAK_RUN_SERVICE) -> Pair:
        generic = self.distinct.pair_generic(name_a, name_b, goods, weak_run_version=weak_run)
        return Pair(name_a, name_b, generic)


def db_names(records: list[dict], namer: Namer) -> list[str]:
    """뜻이 있다고 판정되는 고유한 DB 이름(다듬은 것) — 글자 순."""
    names = {namer.name(str(record.get("상표한글명") or "")) for record in records
             if str(record.get("상표한글명") or "").strip()}
    return sorted(name for name in names if name and x3.has_meaning(name))


def measure_baseline(embedder, records: list[dict]) -> float:
    """기준선 c₀ — 지금과 같은 절차(x3_benchmark)로 지금 DB 에서."""
    from scripts import x3_benchmark as xb

    names = [record["상표한글명"] for record in records
             if isinstance(record.get("상표한글명"), str) and record["상표한글명"].strip()]
    cosines = xb.cosine_table(embedder, xb.baseline_pairs(names, BASELINE_PAIRS, SEED))
    return round(float(np.mean(cosines)), 4)


# ---- 지표 --------------------------------------------------------------------------------------

def mid_rank(scores: list[float | None], index: int) -> float:
    """index 번째의 순위(1부터) — 같은 점수는 가운데 순위, 점수 없음은 맨 뒤로."""
    values = np.asarray([-1.0 if value is None else value for value in scores])
    own = values[index]
    greater = int((values > own).sum())
    ties = int((values == own).sum()) - 1
    return 1.0 + greater + ties / 2.0


def auc(positive, negative) -> float | None:
    """Mann–Whitney AUC(동점 0.5)."""
    pos, neg = np.asarray(positive, dtype=float), np.asarray(negative, dtype=float)
    if pos.size == 0 or neg.size == 0:
        return None
    order = np.sort(neg)
    below = np.searchsorted(order, pos, side="left")
    equal = np.searchsorted(order, pos, side="right") - below
    return float((below + 0.5 * equal).sum() / (pos.size * neg.size))


def auc_interval(positive, negative, *, rounds: int = BOOTSTRAP, seed: int = SEED) -> dict:
    pos, neg = np.asarray(positive, dtype=float), np.asarray(negative, dtype=float)
    point = auc(pos, neg)
    if point is None:
        return {"AUC": None, "ci95": [None, None], "맞는": int(pos.size), "무관한": int(neg.size)}
    rng = np.random.default_rng(seed)
    draws = [auc(pos[rng.integers(0, pos.size, pos.size)], neg[rng.integers(0, neg.size, neg.size)])
             for _ in range(rounds)]
    return {"AUC": _round(point), "ci95": [_round(np.percentile(draws, 2.5)),
                                           _round(np.percentile(draws, 97.5))],
            "맞는": int(pos.size), "무관한": int(neg.size)}


def threshold(negative, rate: float) -> float:
    """무관한 질의의 rate 만 넘는 문턱 — 큰 순으로 ⌊rate·n⌋ 번째 다음 값."""
    values = np.sort(np.asarray(negative, dtype=float))[::-1]
    allowed = int(np.floor(rate * values.size))
    return float(values[min(allowed, values.size - 1)])


def pass_rate(values, cut: float) -> float | None:
    values = np.asarray(values, dtype=float)
    return _round(float((values > cut).mean())) if values.size else None


def operating_point(positive, negative, rate: float) -> dict:
    cut = threshold(negative, rate)
    return {"문턱": _round(cut), "무관한_질의가_넘는_비율": pass_rate(negative, cut),
            "맞는_짝이_넘는_비율": pass_rate(positive, cut)}


def choose(main: dict[str, float], single_ms: dict[str, float], size_mb: dict[str, float]) -> dict:
    """고르는 규칙(SETTINGS) — 주 지표가 가장 높은 방식, 5%p 안이면 가벼운 쪽, 50ms 넘으면 제외."""
    slow = sorted(name for name in main if single_ms[name] > SLOW_MS)
    eligible = [name for name in main if name not in slow]
    if not eligible:
        return {"고른_방식": None, "느려서_뺌": slow, "결론": "후보가 없다(모두 느림)"}
    best = max(main[name] for name in eligible)
    close = [name for name in eligible if best - main[name] <= CLOSE_MARGIN + 1e-12]
    chosen = min(close, key=lambda name: (single_ms[name], size_mb[name], name))
    gain = main[chosen] - main["M0"]
    enough = gain >= MIN_GAIN - 1e-12
    return {"고른_방식": chosen, "주_지표": _round(main[chosen]), "가장_높은_값": _round(best),
            "5%p_안의_방식": sorted(close), "느려서_뺌": slow, "M0_주_지표": _round(main["M0"]),
            "M0_보다": _round(gain), "20%p_이상": bool(enough),
            "결론": ("고른 방식을 다음 후보로" if enough else
                   "모델을 바꾸는 것으로는 안 된다 — 다음 후보는 DB 이름마다 번역어·동의어 목록을 "
                   "두는 대응표")}


# ---- 재기 --------------------------------------------------------------------------------------

def query_scores(namer: Namer, queries: list[str], names: list[str]) -> dict[str, list[Pair]]:
    """질의마다 DB 이름 전부와의 쌍(방식과 상관없는 부분)."""
    out = {}
    for query in queries:
        cleaned = namer.name(query)
        out[query] = [namer.pair(cleaned, name) for name in names]
    return out


def needed_texts(pairs, fixed: bool) -> set[str]:
    out: set[str] = set()
    for pair in pairs:
        texts = pair.texts(fixed)
        if texts and texts[0] != texts[1]:
            out.update(texts)
    return out


def found_table(items: list[dict], pairs: dict, names: list[str], namer: Namer, space: Space,
                fixed: bool) -> tuple[dict, list[dict]]:
    """(가) 원래 상표의 순위와 맞는 짝의 점수."""
    rows = []
    for item in items:
        target = namer.name(item["원래_이름"])
        if target not in names:
            rows.append({"질의": item["질의"], "원래": item["원래_이름"], "순위": float(len(names)),
                         "점수": None, "갈래": item.get("갈래", ""), "DB_밖": True})
            continue
        scores = [score(pair, space, fixed) for pair in pairs[item["질의"]]]
        index = names.index(target)
        best = int(np.argmax([-1.0 if value is None else value for value in scores]))
        rows.append({"질의": item["질의"], "원래": item["원래_이름"],
                     "순위": mid_rank(scores, index), "점수": scores[index],
                     "갈래": item.get("갈래", ""), "가장_높은_이름": names[best],
                     "가장_높은_점수": scores[best]})

    def summary(picked: list[dict]) -> dict:
        ranks = [row["순위"] for row in picked]
        return {"질의": len(picked), "1위": share(sum(rank == 1.0 for rank in ranks), len(ranks)),
                "앞_5": share(sum(rank <= 5.0 for rank in ranks), len(ranks)),
                "중앙_순위": _round(float(np.median(ranks)), 1) if ranks else None,
                "점수_없음": sum(row["점수"] is None for row in picked),
                "점수_중앙": _round(float(np.median([row["점수"] or 0.0 for row in picked])))
                if picked else None}

    pure = [row for row in rows if row["갈래"] == "전체·다름"]
    return {"전체": summary(rows), "순수_번역어(소리 다름)": summary(pure)}, rows


def best_scores(queries: list[str], pairs: dict, names: list[str], space: Space, fixed: bool
                ) -> list[dict]:
    """무관한(또는 대조) 질의가 DB 에서 얻는 최고 점수 — 뜻이 없다고 판정되면 0."""
    rows = []
    for query in queries:
        scores = [score(pair, space, fixed) for pair in pairs[query]]
        values = [0.0 if value is None else value for value in scores]
        best = int(np.argmax(values)) if values else 0
        rows.append({"질의": query, "최고": float(values[best]) if values else 0.0,
                     "이름": names[best] if values else None,
                     "뜻_없음": all(value is None for value in scores)})
    return rows


def word_pair_rows(rows: list[dict], namer: Namer) -> list[dict]:
    out = []
    for row in rows:
        first, second = (namer.name(word) for word in row["낱말"])
        out.append({**row, "쌍": namer.pair(first, second),
                    "그대로": (text_of(normalize_name(first)), text_of(normalize_name(second)))})
    return out


def word_pair_metrics(rows: list[dict], space: Space, fixed: bool) -> dict:
    """(라) 번역 쌍·동의어 쌍 대 무작위 쌍 — 그 방식의 점수와, 참고로 낱말 그대로의 임베딩 점수."""
    out: dict = {}

    def block(positive_rows, negative_rows) -> dict:
        def split(picked):
            values = [score(row["쌍"], space, fixed) for row in picked]
            return [v for v in values if v is not None], sum(v is None for v in values)

        pos, pos_none = split(positive_rows)
        neg, neg_none = split(negative_rows)
        plain_pos = [space.similarity(*row["그대로"]) for row in positive_rows]
        plain_neg = [space.similarity(*row["그대로"]) for row in negative_rows]
        return {**auc_interval(pos, neg), "점수_없음": {"맞는": pos_none, "무관한": neg_none},
                "점수_0": {"맞는": sum(v == 0.0 for v in pos),
                         "무관한": sum(v == 0.0 for v in neg)},
                "참고_낱말_그대로": auc_interval(plain_pos, plain_neg)}

    groups = {"번역(전체)": ("번역_흔한", "번역_덜_흔한"), "번역(흔한 명사)": ("번역_흔한",),
              "번역(덜 흔한 명사)": ("번역_덜_흔한",), "동의어": ("동의어_한글", "동의어_영문")}
    for label, names in groups.items():
        picked = [row for row in rows if row["갈래"] in names]
        out[label] = block([row for row in picked if row["종류"] != "무작위"],
                           [row for row in picked if row["종류"] == "무작위"])
    return out


def dispute_pairs(namer: Namer) -> tuple[list[dict], dict]:
    """(마) 진단의 기준용 분쟁 쌍 가운데 양쪽에 뜻이 있는 쌍 — 학습 특징과 같은 제외 낱말로."""
    import csv

    from scripts import x3_diagnosis as xd

    data = xd.load_rows()
    base = xd.baseline_mask(data["y"], data["groups"])
    with LABELS.open(encoding="utf-8", newline="") as handle:
        goods_by_key = {(row["심판번호"], row.get("상표B_번호", "") or ""): frozenset(
            code.strip() for field in ("goods_codes_this", "goods_codes_prior")
            for code in (row.get(field) or "").split(";") if code.strip())
            for row in csv.DictReader(handle)}
    out = []
    for index, row in enumerate(data["rows"]):
        values = data["values"][index]
        if not base[index] or data["easy"][index] or values["miss_x3"] != 0.0:
            continue
        name_a = namer.distinct.split_goods_suffix(row.get("이름A") or "")
        name_b = namer.distinct.split_goods_suffix(row.get("이름B") or "")
        goods = goods_by_key.get((row["심판번호"], row.get("상대번호") or ""), frozenset())
        out.append({"쌍": namer.pair(name_a, name_b, goods or None, weak_run=WEAK_RUN_FEATURES),
                    "유사": 1.0 if xd.pair_label(row) == "유사" else 0.0,
                    "가중": float(row["_w"]), "묶음": row["_group"],
                    "같은_이름": xd.normalized_key(name_a) == xd.normalized_key(name_b),
                    "저장값": float(values["x3_d"])})
    return out, {"기준용_분쟁_쌍": int((base & ~data["easy"]).sum())}


def dispute_metrics(rows: list[dict], space: Space, fixed: bool, rounds: int) -> dict:
    from scripts import train_risk_model_v14 as t4

    scores = np.asarray([score(row["쌍"], space, fixed) or 0.0 for row in rows])
    y = np.asarray([row["유사"] for row in rows])
    weight = np.asarray([row["가중"] for row in rows])
    mask = np.ones(len(rows), dtype=bool)
    boot = t4.Bootstrap(np.asarray([row["묶음"] for row in rows]), rounds, SEED)
    _, tie = np.unique(scores, return_inverse=True)
    pos, neg = (y == 1).astype(float), (y == 0).astype(float)
    interval = t4._ci(boot.values(  # noqa: SLF001
        lambda w: t4._tie_auc(tie, w * pos, w * neg), mask, weight))  # noqa: SLF001
    same = [row["같은_이름"] for row in rows]
    return {"쌍": len(rows), "유사": int(pos.sum()), "비유사": int(neg.sum()),
            "AUC": _round(t4.weighted_auc(scores, y, weight)), "ci95": interval,
            "0점": int((scores == 0.0).sum()),
            "이름이_같은_쌍": int(sum(same)),
            "이름이_같은데_0점": int(sum(1 for flag, value in zip(same, scores)
                                    if flag and value == 0.0))}


def cache_size_mb(model_name: str) -> float | None:
    from scripts import x3_benchmark as xb

    return xb.cache_size_mb(model_name)


def measure_cost(model_name: str, texts: list[str]) -> dict:
    """모델 하나의 비용 — 이 프로세스에서(따로 띄워 부른다)."""
    from scripts import x3_benchmark as xb

    before = xb.rss_mb()
    began = time.perf_counter()
    embedder = x3.SentenceTransformerEmbedder(model_name)
    load_s = time.perf_counter() - began
    embedder.embed_many(texts[:8])  # 처음 한 번은 준비에 든다
    began = time.perf_counter()
    embedder.embed_many(texts)
    all_s = time.perf_counter() - began
    singles = []
    for text in texts[:COST_SINGLE]:
        began = time.perf_counter()
        embedder.embed_many([text + " "])  # 캐시가 없는 계산 — 글자를 조금 바꿔 다시
        singles.append((time.perf_counter() - began) * 1000.0)
    return {"모델": model_name, "차원": embedder.dim, "파일_MB": cache_size_mb(model_name),
            "메모리_증가_MB": round(xb.rss_mb() - before, 1),
            "모델_올리는_시간_s": round(load_s, 2),
            "DB_이름_전부_s": round(all_s, 2), "DB_이름_수": len(texts),
            "이름_하나_ms": round(float(np.median(singles)), 2),
            "이름_하나_ms_p95": round(float(np.percentile(singles, 95)), 2)}


def cost_in_subprocess(model_name: str, texts_path: Path) -> dict:
    command = [sys.executable, str(Path(__file__)), "cost", "--model", model_name,
               "--texts", str(texts_path)]
    done = subprocess.run(command, capture_output=True, text=True, check=False)
    lines = [line for line in done.stdout.splitlines() if line.startswith("{")]
    if done.returncode != 0 or not lines:
        return {"모델": model_name, "오류": (done.stderr or done.stdout)[-300:]}
    return json.loads(lines[-1])


# ---- 명령 --------------------------------------------------------------------------------------

def _paths(archive: Path) -> dict[str, Path]:
    return {"diagnosis": archive / "diagnosis_bundles.json",
            "source": archive / "wordpairs_source.json", "bundles": archive / "bundles.json",
            "config": TRIALS / f"{STEM}_config.json", "results": TRIALS / f"{STEM}_results.json",
            "report": TRIALS / f"{STEM}_report.md", "lists": archive / "lists.json",
            "rows": archive / "rows.json", "texts": archive / "db_texts.json"}


def _write(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def _inputs() -> dict[str, Path]:
    from scripts import train_risk_model as tr

    return {"메타데이터": METADATA, "약한_낱말": WEAK_TOKENS, "특징": tr.DEFAULT_FEATURES,
            "쉬운_음성": tr.DEFAULT_EASY, "라벨": LABELS}


def load_records() -> list[dict]:
    data = json.loads(METADATA.read_text(encoding="utf-8"))
    return data.get("trademarks", data) if isinstance(data, dict) else data


def command_bundles(args) -> int:
    paths = _paths(args.archive)
    weak = {item["token"] for item in
            json.loads(WEAK_TOKENS.read_text(encoding="utf-8"))["tokens"]}
    bundles, problems = build_bundles(
        json.loads(paths["diagnosis"].read_text(encoding="utf-8")), load_records(), weak,
        json.loads(paths["source"].read_text(encoding="utf-8")))
    print(json.dumps(bundle_counts(bundles), ensure_ascii=False, indent=1))
    for problem in problems:
        print("문제:", problem)
    if problems:
        return EXIT_STOP
    _write(paths["bundles"], bundles)
    print("묶음 sha256", file_sha256(paths["bundles"]))
    return 0


def command_freeze(args) -> int:
    paths = _paths(args.archive)
    if paths["config"].exists() and not args.force:
        print(f"거절: {paths['config']} 가 있습니다(--force — 결과를 본 뒤라면 보고할 것)",
              file=sys.stderr)
        return EXIT_REFUSED
    bundles_sha = file_sha256(paths["bundles"])
    bundles = json.loads(paths["bundles"].read_text(encoding="utf-8"))
    config = {"설정_sha256": settings_sha256(bundles_sha), "고정한_때": _now(),
              "묶음_sha256": bundles_sha, "설정": SETTINGS, "묶음_수": bundle_counts(bundles),
              "스크립트_sha256": file_sha256(Path(__file__)),
              "입력_sha256": {name: file_sha256(path) for name, path in _inputs().items()}}
    _write(paths["config"], config)
    print("설정 sha256", config["설정_sha256"])
    return 0


def _frozen(paths: dict) -> dict | None:
    if not paths["config"].exists():
        print("거절: 먼저 freeze", file=sys.stderr)
        return None
    config = json.loads(paths["config"].read_text(encoding="utf-8"))
    if config["설정_sha256"] != settings_sha256(file_sha256(paths["bundles"])):
        print("거절: 설정이나 묶음 목록이 고정본과 다릅니다(freeze --force 는 결과를 본 뒤의 변경 "
              "— 보고할 것)", file=sys.stderr)
        return None
    changed = [name for name, path in _inputs().items()
               if file_sha256(path) != config["입력_sha256"].get(name)]
    if changed:
        print(f"거절: 고정한 뒤 입력이 바뀌었습니다: {changed}", file=sys.stderr)
        return None
    return config


def base_only(items: list[dict]) -> list[dict]:
    return [item for item in items if item["반"] == BASE]


def command_run(args) -> int:  # noqa: C901 — 단계가 많을 뿐 순서대로
    from src.axes import distinctiveness as dx

    paths = _paths(args.archive)
    config = _frozen(paths)
    if config is None:
        return EXIT_REFUSED
    out_path = args.out or paths["results"]
    if out_path.exists() and not args.force:
        print(f"거절: {out_path} 가 있습니다(--force)", file=sys.stderr)
        return EXIT_REFUSED
    started = time.perf_counter()
    limit = args.limit
    bundles = json.loads(paths["bundles"].read_text(encoding="utf-8"))
    records = load_records()
    namer = Namer(dx.load_distinctiveness())
    names = db_names(records, namer)
    diagnosis = {name: base_only(items)[:limit] for name, items in bundles["진단"].items()}
    found_items = []
    for name in ("가_번역어", "나_동의어"):
        for item in diagnosis[name]:
            kind = f"{item.get('범위', '')}·{item.get('소리', '')}" if name == "가_번역어" else ""
            found_items.append({**item, "묶음": name, "갈래": kind})
    unrelated = [item["질의"] for item in diagnosis["다_무관한_사전어"]] + [
        item["질의"] for item in base_only(bundles["무관한_사전어_추가"])[:limit]]
    weak_only = [item["질의"] for item in diagnosis["라_흔한_낱말만"]]
    made = [item["질의"] for item in diagnosis["마_지어낸_이름"]]
    queries = [item["질의"] for item in found_items] + unrelated + weak_only + made
    pairs = query_scores(namer, queries, names)
    print(f"  쌍 준비: 질의 {len(queries)} × DB 이름 {len(names)} "
          f"({time.perf_counter() - started:.0f}초)", flush=True)
    word_rows = word_pair_rows(
        [row for rows in bundles["낱말_쌍"].values() for row in base_only(rows)[:limit]], namer)
    disputes, dispute_info = dispute_pairs(namer)
    _write(paths["texts"], [text_of(normalize_name(name)) for name in names])

    def no_meaning(texts: list[str]) -> int:
        return sum(not x3.has_meaning(namer.name(text)) for text in texts)

    all_pairs = [pair for found in pairs.values() for pair in found] + [
        row["쌍"] for row in word_rows] + [row["쌍"] for row in disputes]
    results = {"설정_sha256": config["설정_sha256"],
               "스크립트_sha256(고정 때)": config["스크립트_sha256"],
               "스크립트_sha256(잴 때)": file_sha256(Path(__file__)), "시작": _now(),
               "스모크": bool(limit), "DB_이름": len(names),
               "질의_수(기준용)": {"번역어·동의어": len(found_items),
                              "무관한_사전어": len(unrelated),
                              "흔한_낱말만": len(weak_only), "지어낸_이름": len(made),
                              "낱말_쌍": len(word_rows), "분쟁_쌍": len(disputes)},
               "판정에서_빠지는_질의(뜻 없음)": {
                   "번역어·동의어": no_meaning([item["질의"] for item in found_items]),
                   "무관한_사전어": no_meaning(unrelated), "흔한_낱말만": no_meaning(weak_only),
                   "지어낸_이름": no_meaning(made)},
               **dispute_info, "기준선": {}, "방식": {}, "비용": {}}

    spaces: dict[str, Space] = {}
    for label, model_name in EMBEDDERS.items():
        began = time.perf_counter()
        embedder = x3.SentenceTransformerEmbedder(model_name)
        measured = measure_baseline(embedder, records)
        used = x3.BASELINES[MINILM] if label == "MiniLM" else measured
        results["기준선"][label] = {"모델": model_name, "쓴_값": used,
                                 "지금_DB_에서_다시_잰_값": measured}
        spaces[label] = Space(embedder, used)
        texts = needed_texts(all_pairs, True) | needed_texts(all_pairs, False)
        for row in word_rows:
            texts.update(row["그대로"])
        spaces[label].prepare(texts)
        print(f"  {label} 임베딩 {len(spaces[label].cache)}개 "
              f"({time.perf_counter() - began:.0f}초)", flush=True)

    lists: dict = {}
    saved_rows: dict = {}
    for method, (space_name, fixed) in METHODS.items():
        space = spaces[space_name]
        table, found_rows = found_table(found_items, pairs, names, namer, space, fixed)
        positive = [row["점수"] or 0.0 for row in found_rows]
        negative_rows = best_scores(unrelated, pairs, names, space, fixed)
        negative = [row["최고"] for row in negative_rows]
        points = {f"{int(rate * 100)}%": operating_point(positive, negative, rate)
                  for rate in FALSE_RATES}
        cut = threshold(negative, MAIN_RATE)
        pure = [row["점수"] or 0.0 for row in found_rows if row["갈래"] == "전체·다름"]
        weak_rows = best_scores(weak_only, pairs, names, space, fixed)
        made_rows = best_scores(made, pairs, names, space, fixed)
        results["방식"][method] = {
            "설명": METHOD_TEXT[method], "임베딩": space_name,
            "가_찾기": table,
            "나_가르기": auc_interval(positive, negative, rounds=args.bootstrap),
            "다_운영점": points,
            "다_순수_번역어가_5%_문턱을_넘는_비율": pass_rate(pure, cut),
            "라_낱말_쌍": word_pair_metrics(word_rows, space, fixed),
            "마_분쟁_쌍": dispute_metrics(disputes, space, fixed, args.bootstrap),
            "바_5%_문턱을_넘는_비율": {
                "흔한_낱말만": pass_rate([row["최고"] for row in weak_rows], cut),
                "지어낸_이름": pass_rate([row["최고"] for row in made_rows], cut)},
        }
        missed = sorted((row for row in found_rows if (row["점수"] or 0.0) <= cut),
                        key=lambda row: row["점수"] or 0.0)
        high = sorted(negative_rows, key=lambda row: -row["최고"])
        lists[method] = {"문턱_5%": _round(cut),
                         "못_찾는_번역어·동의어": [
                             {key: row.get(key) for key in ("질의", "원래", "점수", "순위", "갈래",
                                                           "가장_높은_이름", "가장_높은_점수")}
                             for row in missed[:LIST_SIZE]],
                         "못_찾는_수": len(missed),
                         "무관한데_높은_쌍": high[:LIST_SIZE]}
        saved_rows[method] = {"찾기": found_rows, "무관한": negative_rows, "흔한_낱말만": weak_rows,
                              "지어낸_이름": made_rows}
        print(f"  {method} 끝", flush=True)

    stored = np.asarray([row["저장값"] for row in disputes])
    again = np.asarray([score(row["쌍"], spaces["MiniLM"], False) or 0.0 for row in disputes])
    gap = _round(float(np.abs(stored - again).max()), 6) if len(disputes) else None
    results["검산"] = {"분쟁_쌍_M0_대_저장된_x3_d_최대_차": gap,
                     "M1_판정이_M0_과_같음(만든 방식이 그렇다)": True}

    if not args.skip_cost:
        texts = json.loads(paths["texts"].read_text(encoding="utf-8"))
        for label, model_name in EMBEDDERS.items():
            results["비용"][label] = cost_in_subprocess(model_name, paths["texts"])
            print(f"  비용 {label}: {results['비용'][label]}", flush=True)
        main = {m: results["방식"][m]["다_운영점"]["5%"]["맞는_짝이_넘는_비율"] for m in METHODS}
        single = {m: results["비용"][METHODS[m][0]].get("이름_하나_ms", float("inf"))
                  for m in METHODS}
        size = {m: results["비용"][METHODS[m][0]].get("파일_MB") or float("inf") for m in METHODS}
        results["고르기"] = choose(main, single, size)
        del texts
    results.update(걸린_시간_s=round(time.perf_counter() - started, 1), 끝=_now())
    _write(out_path, results)
    if not limit:
        _write(paths["lists"], lists)
        _write(paths["rows"], saved_rows)
    print(json.dumps(results.get("고르기"), ensure_ascii=False))
    return 0


def command_cost(args) -> int:
    texts = json.loads(Path(args.texts).read_text(encoding="utf-8"))
    print(json.dumps(measure_cost(args.model, texts), ensure_ascii=False))
    return 0


def _auc_cell(item: dict | None) -> str:
    if not item or item.get("AUC") is None:
        return "—"
    return f"{item['AUC']:.3f} ({item['ci95'][0]:.3f}–{item['ci95'][1]:.3f})"


def report_text(results: dict) -> str:
    lines = ["# 관념 점수 방식 비교 — 결과 표", "",
             f"설정 sha256 `{results['설정_sha256']}` · DB 이름 {results['DB_이름']}", "",
             "```json", json.dumps({key: results[key] for key in (
                 "질의_수(기준용)", "판정에서_빠지는_질의(뜻 없음)", "기준선", "검산")},
                 ensure_ascii=False, indent=1), "```", "",
             "| 방식 | 1위 | 앞 5 | 중앙 순위 | 순수 번역어 "
             "앞 5 | 가르기 AUC | 5% 문턱 통과 | 1% 문턱 통과 "
             "| 흔한 낱말만 | 지어낸 이름 | 분쟁 쌍 AUC |",
             "|---|---:|---:|---:|---:|---|---:|---:|---:|---:|---|"]
    for method, item in results["방식"].items():
        found, pure = item["가_찾기"]["전체"], item["가_찾기"]["순수_번역어(소리 다름)"]
        lines.append(
            f"| {method} {item['설명']} | {found['1위']} "
            f"| {found['앞_5']} | {found['중앙_순위']} | "
            f"{pure['앞_5']} | {_auc_cell(item['나_가르기'])} | "
            f"{item['다_운영점']['5%']['맞는_짝이_넘는_비율']} | "
            f"{item['다_운영점']['1%']['맞는_짝이_넘는_비율']} | "
            f"{item['바_5%_문턱을_넘는_비율']['흔한_낱말만']} | "
            f"{item['바_5%_문턱을_넘는_비율']['지어낸_이름']} | {_auc_cell(item['마_분쟁_쌍'])} |")
    lines += ["", "## 낱말 쌍", "", "| 방식 | 번역(전체) | 번역(흔한) | 번역(덜 흔한) | 동의어 |",
              "|---|---|---|---|---|"]
    for method, item in results["방식"].items():
        cells = [_auc_cell(item["라_낱말_쌍"][key]) for key in (
            "번역(전체)", "번역(흔한 명사)", "번역(덜 흔한 명사)", "동의어")]
        lines.append(f"| {method} | " + " | ".join(cells) + " |")
    lines += ["", "## 비용·고르기", "", "```json",
              json.dumps({"비용": results.get("비용"), "고르기": results.get("고르기")},
                         ensure_ascii=False, indent=1), "```", ""]
    return "\n".join(lines) + "\n"


def command_report(args) -> int:
    paths = _paths(args.archive)
    results = json.loads(paths["results"].read_text(encoding="utf-8"))
    paths["report"].write_text(report_text(results), encoding="utf-8")
    print(paths["report"])
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--archive", type=Path, default=ARCHIVE,
                        help="저장소 밖 폴더(묶음 목록·측정 결과의 목록)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("bundles")
    freeze = sub.add_parser("freeze")
    freeze.add_argument("--force", action="store_true")
    run = sub.add_parser("run")
    run.add_argument("--limit", type=int, default=None, help="스모크 — 묶음마다 앞 몇 개")
    run.add_argument("--out", type=Path, default=None)
    run.add_argument("--bootstrap", type=int, default=BOOTSTRAP)
    run.add_argument("--skip-cost", action="store_true")
    run.add_argument("--force", action="store_true")
    cost = sub.add_parser("cost")
    cost.add_argument("--model", required=True)
    cost.add_argument("--texts", required=True)
    sub.add_parser("report")
    args = parser.parse_args(argv)
    return {"bundles": command_bundles, "freeze": command_freeze, "run": command_run,
            "cost": command_cost, "report": command_report}[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
