"""정답 데이터 특징 생성 — 라벨된 심결례 쌍마다 4축 점수와 결측 플래그를 계산해 학습 데이터
(`pairs_features.csv`)를 만든다. 학습(가중치 적합)은 하지 않는다. KIPRIS 호출 0.

실행 (프로젝트 루트에서. X3 는 실제 모델 — MARKLENS_FAKE_ML 없이. MiniLM 은 HuggingFace 캐시에서
읽는다):
    ml/venv/bin/python ml/scripts/pairs_features.py [--labels ml/data/trials/labels.csv]
        [--image-pairs ml/data/trials/image_pairs_v1.csv] [--out ml/data/trials/pairs_features.csv]

대상: labels.csv 에서 유사여부_확정이 유사·비유사인 행(backend/scripts/trials_enrich.py
      target_rows 와 같은 규칙 — 2026-10-11 부터 pass b 일치를 요구하지 않는다).
이름: A = 상표A_명칭. B = 상대표장_명칭_kipris > llm(label --name-b) > 본문 > ocr(`이름B_출처`).
      LLM 이 "도형만" 이라고 적은 행(메모 도형, llm 빈 값)은 본문·OCR 로 내려가지 않고 이름 없음
      (출처 "도형"). 이름이 없으면 이름 기반 축(x1·x2_text·x3)은 결측(빈 칸).
식별력 v0(ml/src/axes/distinctiveness.py, 다빈-3): 쌍의 유사군(goods_codes_this ∪ prior, 없으면
      전역)으로 두 이름의 약한 토큰(점수 < θ)을 모아 extra_generic 으로 넘긴 x1_d·x2_text_d·x3_d 와
      has_distinctive_part_a/b·weak_a/b(요부 없는 이름은 토큰을 넘기지 않고 전체 대비 — 2000후2453).
쉬운 음성(--easy-negatives, seed 0): 다른 심결 사건끼리 교차 쌍 350 + DB 1,100 무작위 쌍 350 을
      비유사로 가정해 pairs_features_easy.csv 에 쓴다(x1·x2_text ≥ 0.8 은 우연 유사로 제외·수 보고,
      pair_source = cross | db). 2026-10-25(통합 모델 v1.3)부터 이미지 축 x2_whole 도 채운다 —
      cross 는 심결 추출 이미지(이름 A 쪽 사건의 이 사건 표장 `이미지A`, 이름 B 쪽 사건에서 그
      이름을 가진 상대 표장의 `이미지B`, x2_cache_v0 임베딩), db 는 서비스 FAISS 색인
      벡터(reconstruct). 코사인, 음수는 0. `--fill-easy-images` 는 기존 pairs_features_easy.csv 에
      x2_whole·has_image 만 채운다(재생성 없음 — 표본·이름 축은 그대로).
축:   x1       phonetic_similarity(X1 호칭) — 발음 후보 없으면 함수가 0.0 을 돌려준다(게이트 꺼짐)
      x2_text  orthographic_similarity(X2 문자 외관, 철자 v1) — 글자 토큰 없으면 0.0
      x2_text_v2·x2_text_d_v2  같은 쌍의 철자 v2(요부 토큰 덮개 점수 — x2_ortho 모듈 설명,
               2026-11-20). x2_text·x2_text_d 는 v1 그대로(통합 모델 v1.3·v1.4 의 입력)
      x2_fig   image_pairs_v1.csv 의 도형 크롭 CLIP 코사인(양쪽 크롭이 있을 때, x2_cache_v0 임베딩)
      x2_whole image_pairs_v1.csv 의 전체 이미지 CLIP 코사인(이미지 쌍이 있을 때) — 보조 열
      x3       semantic_similarity(X3 관념, 실제 모델) — has_meaning 이 한쪽이라도 False 면 0.0
      x3_raw   게이트를 끈 X3(정규화 텍스트 임베딩 코사인의 c₀ 재보정) — 게이트 효과 분석용
      x4       labels.csv 의 x4_goods(유사군 자카드, trials_enrich goods 단계) — 양쪽 유사군이
               없으면 결측
플래그: has_names(양쪽 이름), has_pron_a/b, has_meaning_a/b, has_spelling_a/b, has_goods, has_image,
      has_fig (1/0).
사진: 사진A·사진B — 쌍의 두 이미지가 실물·장면 사진인지(src.photo_mark, CLIP 임베딩 방향 판정;
      1/0, 이미지 쌍이 없으면 빈 칸). 통합 모델 v1.4 학습은 사진이 낀 쌍의 이미지 축을 "관측 없음"
      으로 둔다(값은 지우지 않는다 — 판정과 값은 따로).
쌍키: 표장 쌍 키(trials_collect.pair_key 와 같은 규칙: 번호 > 정규화 명칭) — 같은 쌍 키가 여러
      사건에 걸치면 교차검증·부트스트랩에서 한 묶음으로 다룬다. 보강: 2등급 보강(sheet
      --augment-queue)으로 큐에 든 사건이면 1(민감도 분석용).
쉬운 음성 다시 계산(--refresh-easy): 쌍 목록(키·이름)은 그대로 두고 이름 축·요부 플래그·상품 축을
      현재 코드·현재 데이터로 다시 계산한다(이미지 축 x2_whole·has_image 는 기존 값 유지). db 쌍의
      색인은 수집 출처 "기존 수집" 레코드(표본을 뽑던 때의 1,100건) 기준이다.
메타: 심판번호, 종류, 상대번호, 최종라벨(유사여부_확정), 표장라벨(x2_benchmark.mark_label —
      상품만으로 결론 난 비유사는 ""), 판단축(판단축_확정, 비면 llm_b_판단축),
      상표유형(확정 > 추정), 이름A, 이름B, 이름B_출처, 메모, 회차(라벨링 회차 — curation_queue.csv
      의 round, 보강 열이 찬 항목(sheet --augment-queue)은 큐의 마지막 회차: 1차 수집분이라도 2차
      라벨링에서 넣었다. 큐가 없으면 labels.csv 의 round. 쉬운 음성은 빈 값).
보고: 축별 결측 수, 이름B 출처 분포, 종류·유형 분포(stdout JSON + pairs_features_report.json).
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

import numpy as np

ML_ROOT = Path(__file__).resolve().parent.parent
if str(ML_ROOT) not in sys.path:
    sys.path.insert(0, str(ML_ROOT))

# x2_benchmark 가 torch → faiss 순서로 import 한다(ml/src/search.py 주석). 그 뒤에 축 함수.
from scripts.x2_benchmark import mark_label  # noqa: E402
from src import photo_mark, rules  # noqa: E402
from src.axes import x3_pieces  # noqa: E402
from src.axes import x3_semantic as x3  # noqa: E402
from src.axes.distinctiveness import (  # noqa: E402
    Distinctiveness,
    load_distinctiveness,
    query_goods,
)
from src.axes.pair_axes import compare_rules, x1_variants  # noqa: E402
from src.axes.x1_phonetic import has_pronunciation, phonetic_similarity  # noqa: E402
from src.axes.x2_ortho import has_spelling, orthographic_similarity  # noqa: E402
from src.axes.x4_goods import goods_similarity, has_goods  # noqa: E402

DEFAULT_BASE = ML_ROOT / "data" / "trials"
DEFAULT_LABELS = DEFAULT_BASE / "labels.csv"
DEFAULT_IMAGE_PAIRS = DEFAULT_BASE / "image_pairs_v1.csv"
DEFAULT_OUT = DEFAULT_BASE / "pairs_features.csv"
# 식별력 결합 규칙의 약한 토큰열 버전(distinctiveness.WEAK_RUN_VERSIONS). 학습 특징은 지금 계수가
# 학습된 규칙(1 = v0.2–v0.3 부분열)으로 둔다 — 다시 만들어도 같은 파일. 2(v0.4)는
# --weak-run-version 2.
WEAK_RUN_VERSION = 1
# 관념 점수 방식(2026-12-01 12월 재학습): minilm = 라이브러리 기본(v1.4.7 까지의 학습 특징 — 다시
# 만들어도 같은 파일), labse = 서비스 v1.4.8 부터의 조각 비교(x3_pieces). --x3-scorer labse.
X3_SCORER = x3.SCORER_MINILM
DEFAULT_METADATA = ML_ROOT / "data" / "kipris_metadata.json"
DEFAULT_X2_CACHE = DEFAULT_BASE / "x2_cache_v0.npz"  # 심결 추출 이미지 CLIP 임베딩(sha256 키)
DEFAULT_INDEX = ML_ROOT / "data" / "index" / "kipris.faiss"  # 서비스 색인 — DB 이미지 임베딩
DEFAULT_INDEX_META = ML_ROOT / "data" / "index" / "kipris_metadata.json"
EASY_CROSS = 350
EASY_DB = 350
EASY_MAX_SCORE = 0.8  # x1·x2_text 가 이 이상이면 우연 유사 — 쉬운 음성에서 제외

POSITIVE = ("유사", "비유사")
NAME_B_SOURCES = (("kipris", "상대표장_명칭_kipris"), ("llm", "상대표장_명칭_llm"),
                  ("본문", "상대표장_명칭_본문"), ("ocr", "상대표장_명칭_ocr"))
FIGURE_MEMO = "도형"  # label --name-b "" --memo 도형 이 메모에 남기는 표시
META_COLUMNS = [
    "심판번호", "종류", "상대번호", "최종라벨", "표장라벨", "판단축", "판단축_출처", "상표유형",
    "상표유형_출처", "이름A", "이름B", "이름B_출처", "메모", "pair_source", "회차", "쌍키", "보강",
]
DEFAULT_QUEUE_NAME = "curation_queue.csv"  # labels.csv 옆 — 라벨링 회차(회차 열)
FIRST_AUGMENT_ROUND = 2  # 2등급 보강(sheet --augment-queue)을 처음 한 라벨링 회차
AXIS_COLUMNS = [
    "x1", "x2_text", "x2_fig", "x2_whole", "x3", "x3_raw", "x4", "x1_d", "x2_text_d", "x3_d",
    "x2_text_v2", "x2_text_d_v2",  # 철자 v2(2026-11-20, x2_ortho 모듈 설명) — 앞의 둘은 v1
]
FLAG_COLUMNS = [
    "has_names", "has_pron_a", "has_pron_b", "has_meaning_a", "has_meaning_b", "has_spelling_a",
    "has_spelling_b", "has_goods", "has_image", "has_fig", "has_distinctive_part_a",
    "has_distinctive_part_b", "weak_a", "weak_b", "사진A", "사진B",
]
PHOTO_COLUMNS = ("사진A", "사진B")
EASY_DB_SOURCE = "기존 수집"  # 쉬운 음성 db 쌍의 색인 기준(표본을 뽑던 때의 DB 1,100건)
PAIR_KEY_SEPARATOR = "||"
COLUMNS = META_COLUMNS + AXIS_COLUMNS + FLAG_COLUMNS


def read_csv(path: Path) -> list[dict]:
    with Path(path).open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def target_rows(rows: list[dict]) -> list[dict]:
    """유사여부_확정이 유사·비유사인 행(labels.csv 순서). 2026-10-11 부터 pass b 일치를 요구하지
    않는다 — A≠B 16행이 사람 검증·규칙으로 전부 처리돼 유사여부_확정(사람 라벨 우선)이 최종이다.
    새 불일치는 `review --bundle` 의 ab_disagree 로 드러난다. trials_enrich.target_rows·
    trials_extract_images.target_trials 도 같은 기준이다."""
    return [r for r in rows if r.get("유사여부_확정") in POSITIVE]


def label_rounds(queue_rows: list[dict]) -> dict[str, str]:
    """심판번호 → 라벨링 회차. 큐(curation_queue.csv)의 round 를 쓰되, 보강 열이 찬 항목(sheet
    --augment-queue 로 넣은 2등급)은 max(그 행의 round, 2) — 보강은 2차 라벨링부터라 1차 수집분은
    2차 라벨링 행이고(2026-11-12 2차 라벨링: 1차 수집분 11건), 2·3차 수집분은 그 회차에서
    라벨링했다."""
    out: dict[str, str] = {}
    for row in queue_rows:
        number = row.get("심판번호", "")
        if not number:
            continue
        own = (row.get("round") or "").strip()
        if (row.get("보강") or "").strip() and own.isdigit():
            # 2026-12-01: 큐의 마지막 회차가 아니라 max(그 행의 회차, 2) — 보강은 2차 라벨링부터라
            # 1차 수집분은 2차, 2·3차 수집분은 그 회차에 라벨링했다(3차 큐가 더해진 뒤 2차 보강
            # 행이 3 으로 보이던 것을 고침)
            own = str(max(int(own), FIRST_AUGMENT_ROUND))
        out[number] = own
    return out


def augmented_cases(queue_rows: list[dict]) -> set[str]:
    """2등급 보강(sheet --augment-queue)으로 큐에 든 심판번호 — 보강 열이 찬 항목."""
    return {row.get("심판번호", "") for row in queue_rows
            if row.get("심판번호") and (row.get("보강") or "").strip()}


def _normalize_mark_name(name: str) -> str:
    """trials_collect.normalize_mark_name 과 같은 식(NFKC·소문자, 글자·숫자만)."""
    import re
    import unicodedata

    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", name or "").casefold())


def pair_key(row: dict) -> str:
    """표장 쌍 키 — backend/scripts/trials_collect.pair_key 와 같은 규칙(번호가 있으면 번호, 없으면
    정규화한 명칭; 상대 표장 명칭은 판정자가 적은 `상대표장_명칭_llm` 만). 한쪽이라도 없으면 ""."""
    number_a = (row.get("상표A_번호") or "").strip()
    a = f"번호:{number_a}" if number_a else _normalize_mark_name(row.get("상표A_명칭", ""))
    number_b = (row.get("상표B_번호") or "").strip()
    b = f"번호:{number_b}" if number_b else _normalize_mark_name(row.get("상대표장_명칭_llm", ""))
    return f"{a}{PAIR_KEY_SEPARATOR}{b}" if a and b else ""


def photo_flag(is_photo) -> str:
    """사진 판정 → CSV 값("1"/"0", 판정 불가는 빈 칸)."""
    return "" if is_photo is None else str(int(bool(is_photo)))


def photo_lookup(paths: list[str], embeddings) -> dict[str, bool]:
    """이미지 식별자 목록 → {식별자: 사진 여부}. embeddings(목록) → {식별자: 벡터}; 임베딩이 없는
    식별자는 결과에 없다(판정 불가)."""
    wanted = sorted({path for path in paths if path})
    if not wanted or embeddings is None:
        return {}
    return {path: photo_mark.is_photo(vector) for path, vector in embeddings(wanted).items()}


def _memo_says_figure(row: dict) -> bool:
    return FIGURE_MEMO in [part.strip() for part in (row.get("메모") or "").split("·")]


def name_b(row: dict) -> tuple[str, str]:
    """상대 표장 이름과 출처: kipris > llm > 본문 > ocr. LLM 이 도형만이라고 적은 행은 ("", "도형").
    없으면 ("", "")."""
    for source, column in NAME_B_SOURCES:
        value = (row.get(column) or "").strip()
        if value:
            return value, source
        if source == "llm" and _memo_says_figure(row):
            return "", "도형"
    return "", ""


def judging_axes(row: dict) -> tuple[str, str]:
    """판단축: 판단축_확정(pass a) 우선, 비면 llm_b_판단축."""
    for source, column in (("확정", "판단축_확정"), ("llm_b", "llm_b_판단축")):
        value = (row.get(column) or "").strip()
        if value:
            return value, source
    return "", ""


def mark_type(row: dict) -> tuple[str, str]:
    """상표유형: LLM 확정 > 정규식 추정(값 체계가 다르다 — 확정은 결합-문자요부/결합-도형요부,
    추정은 결합)."""
    for source, column in (("확정", "상표유형_확정"), ("추정", "상표유형_추정")):
        value = (row.get(column) or "").strip()
        if value:
            return value, source
    return "", ""


def image_index(
    image_rows: list[dict],
) -> tuple[dict[tuple[str, str], dict], dict[str, list[dict]]]:
    by_key: dict[tuple[str, str], dict] = {}
    by_case: dict[str, list[dict]] = {}
    for row in image_rows:
        by_key.setdefault((row.get("심판번호", ""), row.get("상대번호", "") or ""), row)
        by_case.setdefault(row.get("심판번호", ""), []).append(row)
    return by_key, by_case


def find_image_row(row: dict, by_key: dict, by_case: dict) -> dict | None:
    """(심판번호, 상대번호)로 찾고, 없으면 그 사건의 이미지 쌍이 하나뿐일 때 그것."""
    key = (row["심판번호"], row.get("상표B_번호", "") or "")
    if key in by_key:
        return by_key[key]
    rows = by_case.get(row["심판번호"], [])
    return rows[0] if len(rows) == 1 else None


def _float(value) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def x3_similarity(name_a: str, name_b_: str, model: Distinctiveness | None = None, *,
                  extra_generic: frozenset[str] = frozenset()) -> float:
    """게이트 적용 관념 점수 — X3_SCORER 가 labse 면 서비스(pair_axes.compute_pair_axes 의
    x3_scorer="labse")와 같은 조각 비교 x3_pieces.score(후보 쪽 조각은 그 식별력 모델로), 아니면
    라이브러리 기본 semantic_similarity(MiniLM). 두 방식 모두 한쪽이라도 뜻이 없으면 0.0."""
    if X3_SCORER != x3.SCORER_LABSE:
        return x3.semantic_similarity(name_a, name_b_, extra_generic=extra_generic)
    if not (x3.has_meaning(name_a) and x3.has_meaning(name_b_)):
        return 0.0
    model = model or load_distinctiveness(engine=True)
    # (v1.4.13 x3_same_weak_cap) 서비스 compute_pair_axes 와 같게 상한을 넘긴다 — 2026-12-02
    # 전에는 넘기지 않아 labse 학습 특징이 서비스와 22행 달랐다(통합 모델 설계 §7-25)
    value = x3_pieces.score(name_a, name_b_, frozenset(extra_generic),
                            x3_pieces.pieces_for(name_b_, model),
                            same_weak_cap=rules.enabled("x3_same_weak_cap"))
    return 0.0 if value is None else value


def x3_scores(name_a: str, name_b_: str,
              model: Distinctiveness | None = None) -> tuple[float, float | None]:
    """(게이트 적용 X3, 게이트 없는 X3). 게이트 없는 값은 정규화 텍스트가 한쪽이라도 비면 None.
    게이트 없는 값은 분석용이라 관념 점수 방식과 상관없이 MiniLM 코사인이다."""
    gated = x3_similarity(name_a, name_b_, model)
    text_a, text_b = x3.embedding_text(name_a), x3.embedding_text(name_b_)
    if not text_a or not text_b:
        return gated, None
    if text_a == text_b:
        return gated, 1.0
    if text_b < text_a:  # semantic_similarity 와 같은 순서(대칭)
        text_a, text_b = text_b, text_a
    cosine = float(np.dot(x3.embed_text(text_a), x3.embed_text(text_b)))
    return gated, x3.recalibrate(cosine, x3.current_baseline())


def _fmt(value: float | None) -> str:
    return "" if value is None else f"{value:.4f}"


def _codes(value: str | None) -> frozenset[str]:
    return frozenset(c.strip() for c in (value or "").split(";") if c.strip())


def name_axes(name_a: str, name_b_: str, goods: frozenset[str], model: Distinctiveness,
              query: frozenset[str] | None = None) -> dict:
    """쌍의 업종(goods = A ∪ B)으로 판정하되, query(A — 서비스의 질의 자리: 출원상표·쉬운 음성의
    A — 의 유사군)를 주면 v1.4.13 general_retail_specific 의 "질의에 그 업종의 판매업 유사군이 따로
    있는가"를 그것만으로 본다 — 서비스 compute_pair_axes 의 query_goods 와 같게(2026-12-02). 주지
    않으면 예전처럼 goods 로(이 함수를 직접 부르는 옛 확인 스크립트)."""
    if query is None:
        return _name_axes(name_a, name_b_, goods, model)
    with query_goods(query):
        return _name_axes(name_a, name_b_, goods, model)


def _name_axes(name_a: str, name_b_: str, goods: frozenset[str], model: Distinctiveness) -> dict:
    """이름 축 5종 + 식별력 적용판 3종 + 요부 플래그. 이름이 하나라도 비면 빈 칸.

    서비스(ml/src/axes/pair_axes.py::compute_pair_axes, 계약 v2 E-2)와 같은 식이어야 한다 — 고시
    단일
    명칭 접미 분리(E-3, 블루커피 → 블루 커피)를 양쪽 이름에 먼저 적용한 뒤 X1·X2 철자·X3·요부 판정이
    같은
    토큰을 받는다(회귀 테스트 ml/tests/test_pair_axes.py).
    """
    # (v1.4.14 latin_confusables·syllable_join) 서비스 compare_name 의 규칙 부분 — 꺼져
    # 있으면 그대로
    name_a = model.split_goods_suffix(compare_rules(name_a or ""))
    name_b_ = model.split_goods_suffix(compare_rules(name_b_ or ""))
    # 유명 표기의 조각이 쌍의 공통 약한 낱말이면 이 쌍만 조각으로(v1.4.11 famous_piece_generic —
    # 서비스 compute_pair_axes 와 같게, 되돌리기 MARKLENS_RULES=v1.4.10)
    name_a, name_b_ = model.pair_names(name_a, name_b_, goods or None)
    out = {"x1": "", "x2_text": "", "x3": "", "x3_raw": "", "x1_d": "", "x2_text_d": "", "x3_d": "",
           "x2_text_v2": "", "x2_text_d_v2": "",
           "has_distinctive_part_a": int(model.has_distinctive_part(name_a, goods or None)),
           "has_distinctive_part_b": int(model.has_distinctive_part(name_b_, goods or None)),
           "weak_a": ";".join(sorted(model.weak_tokens(name_a, goods or None))),
           "weak_b": ";".join(sorted(model.weak_tokens(name_b_, goods or None)))}
    if not (name_a and name_b_):
        return out
    gated, raw = x3_scores(name_a, name_b_, model)
    generic = model.pair_generic(name_a, name_b_, goods or None, weak_run_version=WEAK_RUN_VERSION)
    short_near = rules.enabled("short_spelling")
    out.update({
        # X1 변형(v1.4.14 x1_* — 서비스 pair_axes 와 같게, 꺼져 있으면 빈 집합)
        "x1": _fmt(phonetic_similarity(name_a, name_b_, variants=x1_variants())),
        # 짧은 낱말 규칙(v1.4.10 — 서비스 pair_axes 와 같게, 되돌리기 MARKLENS_RULES=v1.4.9)
        "x2_text": _fmt(orthographic_similarity(name_a, name_b_, short_near=short_near)),
        "x3": _fmt(gated), "x3_raw": _fmt(raw),
        "x1_d": _fmt(phonetic_similarity(name_a, name_b_, extra_generic=generic,
                                         variants=x1_variants())),
        "x2_text_d": _fmt(orthographic_similarity(name_a, name_b_, extra_generic=generic,
                                                  short_near=short_near)),
        "x2_text_v2": _fmt(orthographic_similarity(name_a, name_b_, version=2)),
        "x2_text_d_v2": _fmt(orthographic_similarity(name_a, name_b_, extra_generic=generic,
                                                     version=2)),
        "x3_d": _fmt(x3_similarity(name_a, name_b_, model, extra_generic=generic)),
    })
    return out


def build_row(row: dict, image_row: dict | None, model: Distinctiveness,
              rounds: dict[str, str] | None = None, *, photos: dict[str, bool] | None = None,
              augmented: set[str] | None = None) -> dict:
    name_a = (row.get("상표A_명칭") or "").strip()
    name_b_, source_b = name_b(row)
    axes, axes_source = judging_axes(row)
    kind, kind_source = mark_type(row)
    label = row.get("유사여부_확정", "")
    memo = row.get("메모", "") or ""
    mark = mark_label({"라벨": label, "메모": memo, "판단축": axes})
    has_names = bool(name_a and name_b_)
    goods_ok = has_goods(row.get("goods_codes_this", "").split(";")) and has_goods(
        row.get("goods_codes_prior", "").split(";")
    )
    x4 = _float(row.get("x4_goods")) if goods_ok else None
    x2_whole = _float(image_row.get("x2_whole")) if image_row else None
    x2_fig = _float(image_row.get("x2_fig")) if image_row else None
    goods_this = _codes(row.get("goods_codes_this"))
    goods = goods_this | _codes(row.get("goods_codes_prior"))
    out = {
        "심판번호": row["심판번호"], "종류": row.get("종류", ""),
        "상대번호": row.get("상표B_번호", "") or "", "최종라벨": label, "표장라벨": mark,
        "판단축": axes, "판단축_출처": axes_source, "상표유형": kind, "상표유형_출처": kind_source,
        "이름A": name_a, "이름B": name_b_, "이름B_출처": source_b, "메모": memo,
        "pair_source": "trial",
        "회차": (rounds or {}).get(row["심판번호"]) or row.get("round", "") or "",
        "쌍키": pair_key(row), "보강": "1" if row["심판번호"] in (augmented or ()) else "",
        "사진A": photo_flag((photos or {}).get((image_row or {}).get("이미지A") or ""))
        if x2_whole is not None else "",
        "사진B": photo_flag((photos or {}).get((image_row or {}).get("이미지B") or ""))
        if x2_whole is not None else "",
        "x2_fig": _fmt(x2_fig), "x2_whole": _fmt(x2_whole), "x4": _fmt(x4),
        "has_names": int(has_names),
        "has_pron_a": int(has_pronunciation(name_a)), "has_pron_b": int(has_pronunciation(name_b_)),
        "has_meaning_a": int(x3.has_meaning(name_a)), "has_meaning_b": int(x3.has_meaning(name_b_)),
        "has_spelling_a": int(has_spelling(name_a)), "has_spelling_b": int(has_spelling(name_b_)),
        "has_goods": int(goods_ok), "has_image": int(x2_whole is not None),
        "has_fig": int(x2_fig is not None),
    }
    out.update(name_axes(name_a, name_b_, goods, model, goods_this))
    return {column: out.get(column, "") for column in COLUMNS}


def build_features(label_rows: list[dict], image_rows: list[dict], *,
                   model: Distinctiveness | None = None,
                   rounds: dict[str, str] | None = None, photo_embeddings=None,
                   augmented: set[str] | None = None) -> list[dict]:
    """photo_embeddings(상대 경로 목록) → {경로: CLIP 벡터} 가 있으면 사진A·사진B 를 채운다."""
    model = model or load_distinctiveness(engine=True)  # 엔진의 채점과 같게(v1.4.10·v1.4.11)
    by_key, by_case = image_index(image_rows)
    targets = target_rows(label_rows)
    matched = [find_image_row(row, by_key, by_case) for row in targets]
    photos = photo_lookup(
        [image_row.get(key) or "" for image_row in matched if image_row
         for key in ("이미지A", "이미지B")], photo_embeddings)
    return [build_row(row, image_row, model, rounds, photos=photos, augmented=augmented)
            for row, image_row in zip(targets, matched)]


# ---- 쉬운 음성 -------------------------------------------------------------------------------

def _easy_row(source: str, key: str, name_a: str, name_b_: str, goods_a: frozenset[str],
              goods_b: frozenset[str], model: Distinctiveness) -> dict:
    out = {column: "" for column in COLUMNS}
    goods = goods_a | goods_b
    has_goods_ = bool(goods_a) and bool(goods_b)
    out.update({
        "심판번호": key, "최종라벨": "비유사", "표장라벨": "비유사", "이름A": name_a,
        "이름B": name_b_,
        "이름B_출처": source, "pair_source": source, "x2_fig": "", "x2_whole": "",
        "x4": _fmt(goods_similarity(goods_a, goods_b)) if has_goods_ else "",
        "has_names": 1,
        "has_pron_a": int(has_pronunciation(name_a)), "has_pron_b": int(has_pronunciation(name_b_)),
        "has_meaning_a": int(x3.has_meaning(name_a)), "has_meaning_b": int(x3.has_meaning(name_b_)),
        "has_spelling_a": int(has_spelling(name_a)), "has_spelling_b": int(has_spelling(name_b_)),
        "has_goods": int(has_goods_), "has_image": 0, "has_fig": 0,
    })
    out.update(name_axes(name_a, name_b_, goods, model, goods_a))
    return out


def read_db_records(path: Path, source: str | None = EASY_DB_SOURCE) -> list[dict]:
    """DB(kipris_metadata.json) 레코드 중 상표명(한글명 > 영문명)이 있는 것. 쉬운 음성
    `db:{i}|{j}` 의 i·j 는 이 목록의 색인이다(read_db_names 와 같은 순서).

    source: 레코드에 `수집_출처` 가 있으면 그 값이 source 인 것만 — 쉬운 음성 표본은 DB 가 1,100건
    ("기존 수집")일 때 뽑았으므로, 유명 브랜드 283건이 더해진 뒤에도 같은 색인이 같은 레코드를
    가리키게 한다(출처 필드가 없는 옛 메타는 전부). None 이면 거르지 않는다."""
    if not Path(path).exists():
        return []
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    records = data.get("trademarks", data) if isinstance(data, dict) else data
    return [r for r in records if (r.get("상표한글명") or r.get("상표영문명") or "").strip()
            and (source is None or r.get("수집_출처") in (None, "", source))]


def read_db_names(path: Path) -> list[tuple[str, frozenset[str]]]:
    """DB(kipris_metadata.json) 상표명(한글명 > 영문명)과 유사군."""
    return [((r.get("상표한글명") or r.get("상표영문명") or "").strip(),
             frozenset(r.get("유사군") or ())) for r in read_db_records(path)]


def easy_negatives(features: list[dict], label_rows: list[dict],
                   db_names: list[tuple[str, frozenset[str]]], *, model: Distinctiveness,
                   seed: int = 0, n_cross: int = EASY_CROSS, n_db: int = EASY_DB,
                   max_score: float = EASY_MAX_SCORE) -> tuple[list[dict], dict]:
    """쉬운 음성: 다른 사건끼리 교차 쌍(이름A_i, 이름B_j) n_cross + DB 무작위 쌍 n_db.
    x1·x2_text 가 max_score 이상이면 우연 유사로 제외(수 보고). 결정적(seed)."""
    import random

    goods_by_key = {(r["심판번호"], r.get("상표B_번호", "") or ""):
                    (_codes(r.get("goods_codes_this")), _codes(r.get("goods_codes_prior")))
                    for r in label_rows}
    sides_a = [(f["심판번호"], f["이름A"], goods_by_key.get((f["심판번호"], f["상대번호"]),
                                                      (frozenset(), frozenset()))[0])
               for f in features if f["이름A"]]
    sides_b = [(f["심판번호"], f["이름B"], goods_by_key.get((f["심판번호"], f["상대번호"]),
                                                      (frozenset(), frozenset()))[1])
               for f in features if f["이름B"]]
    rng = random.Random(seed)
    rows: list[dict] = []
    excluded = {"cross": 0, "db": 0}
    seen: set[tuple[str, str]] = set()
    attempts = 0
    while sides_a and sides_b and len(rows) < n_cross and attempts < n_cross * 50:
        attempts += 1
        case_a, name_a, goods_a = rng.choice(sides_a)
        case_b, name_b_, goods_b = rng.choice(sides_b)
        if case_a == case_b or (name_a, name_b_) in seen:
            continue
        seen.add((name_a, name_b_))
        row = _easy_row("cross", f"cross:{case_a}|{case_b}", name_a, name_b_, goods_a, goods_b,
                        model)
        if float(row["x1"]) >= max_score or float(row["x2_text"]) >= max_score:
            excluded["cross"] += 1
            continue
        rows.append(row)
    n_cross_done = len(rows)
    attempts = 0
    while len(db_names) >= 2 and len(rows) - n_cross_done < n_db and attempts < n_db * 50:
        attempts += 1
        i, j = rng.sample(range(len(db_names)), 2)
        name_a, goods_a = db_names[i]
        name_b_, goods_b = db_names[j]
        if (name_a, name_b_) in seen or name_a.casefold() == name_b_.casefold():
            continue
        seen.add((name_a, name_b_))
        row = _easy_row("db", f"db:{i}|{j}", name_a, name_b_, goods_a, goods_b, model)
        if float(row["x1"]) >= max_score or float(row["x2_text"]) >= max_score:
            excluded["db"] += 1
            continue
        rows.append(row)
    report = {"seed": seed, "cross": n_cross_done, "db": len(rows) - n_cross_done,
              "우연_유사_제외": excluded, "제외_기준": f"x1 또는 x2_text ≥ {max_score}",
              "db_이름": len(db_names)}
    return rows, report


# ---- 쉬운 음성 이미지 축(통합 모델 v1.3) -------------------------------------------------------

EASY_IMAGE_REASONS = (
    "A 이미지 없음", "B 이미지 없음", "B 모호(상대번호 순 첫 이미지)", "DB 이미지 없음",
    "임베딩 없음",
)


def easy_image_sides(easy_rows: list[dict], features: list[dict], image_rows: list[dict],
                     db_records: list[dict]) -> tuple[list[tuple[str, str] | None], dict[str, int]]:
    """쉬운 음성 행마다 (이미지 A, 이미지 B) 식별자. cross 는 심결 추출 이미지의 상대 경로 —
    이름 A 쪽 사건의 이 사건 표장 `이미지A`, 이름 B 쪽 사건에서 그 이름을 가진 상대 표장의
    `이미지B`(같은 이름의 상대 표장이 둘 이상이면 상대번호 순 첫 이미지). db 는 DB 이미지
    파일명(`db:{i}|{j}` 의 색인은 read_db_records 순서). 못 찾으면 None 과 사유 집계."""
    by_key, by_case = image_index(image_rows)
    image_a = {case: (rows[0].get("이미지A") or "") for case, rows in by_case.items()}
    trial_by_case: dict[str, list[dict]] = {}
    for feature in features:
        trial_by_case.setdefault(feature["심판번호"], []).append(feature)
    sides: list[tuple[str, str] | None] = []
    reasons = {reason: 0 for reason in EASY_IMAGE_REASONS}
    for row in easy_rows:
        source, _, pair = row["심판번호"].partition(":")
        if source == "cross":
            case_a, _, case_b = pair.partition("|")
            image_a_path = image_a.get(case_a, "")
            numbers = sorted({(f.get("상대번호") or "") for f in trial_by_case.get(case_b, [])
                              if f.get("이름B") == row["이름B"]})
            images_b: list[str] = []
            for number in numbers:
                image_row = by_key.get((case_b, number))
                path = (image_row or {}).get("이미지B") or ""
                if path and path not in images_b:
                    images_b.append(path)
            if not image_a_path:
                reasons["A 이미지 없음"] += 1
                sides.append(None)
            elif not images_b:
                reasons["B 이미지 없음"] += 1
                sides.append(None)
            else:
                if len(images_b) > 1:
                    reasons["B 모호(상대번호 순 첫 이미지)"] += 1
                sides.append((image_a_path, images_b[0]))
        elif source == "db":
            i, _, j = pair.partition("|")
            try:
                file_a = db_records[int(i)].get("이미지파일") or ""
                file_b = db_records[int(j)].get("이미지파일") or ""
            except (IndexError, ValueError):
                file_a = file_b = ""
            if file_a and file_b:
                sides.append((file_a, file_b))
            else:
                reasons["DB 이미지 없음"] += 1
                sides.append(None)
        else:
            sides.append(None)
    return sides, reasons


def easy_image_scores(easy_rows: list[dict], features: list[dict], image_rows: list[dict],
                      db_records: list[dict], *, trial_embeddings, db_embeddings) -> dict:
    """쉬운 음성 행에 x2_whole(전체 이미지 CLIP 코사인, 음수는 0)·has_image 를 제자리에서 채운다.
    trial_embeddings(상대 경로 목록) → {경로: 벡터}, db_embeddings(파일명 목록) → {파일명: 벡터}.
    채운 수·사유·평균을 담은 보고 사전을 돌려준다."""
    sides, reasons = easy_image_sides(easy_rows, features, image_rows, db_records)
    wanted: dict[str, set[str]] = {"cross": set(), "db": set()}
    for row, side in zip(easy_rows, sides):
        if side and row["pair_source"] in wanted:
            wanted[row["pair_source"]].update(side)
    vectors = {
        "cross": trial_embeddings(sorted(wanted["cross"])) if wanted["cross"] else {},
        "db": db_embeddings(sorted(wanted["db"])) if wanted["db"] else {},
    }
    filled: dict[str, list[float]] = {"cross": [], "db": []}
    for row, side in zip(easy_rows, sides):
        if side is None or row["pair_source"] not in vectors:
            continue
        table = vectors[row["pair_source"]]
        if side[0] not in table or side[1] not in table:
            reasons["임베딩 없음"] += 1
            continue
        score = max(0.0, float(np.dot(table[side[0]], table[side[1]])))
        row["x2_whole"] = _fmt(score)
        row["has_image"] = 1
        filled[row["pair_source"]].append(score)
    return {
        "cross": len(filled["cross"]), "db": len(filled["db"]), "없음": reasons,
        "x2_whole_평균": {source: (round(float(np.mean(values)), 4) if values else None)
                       for source, values in filled.items()},
    }


def trial_embedding_provider(base: Path = DEFAULT_BASE, cache_path: Path = DEFAULT_X2_CACHE):
    """심결 추출 이미지(상대 경로) → CLIP 임베딩. x2_benchmark 캐시(sha256)에 없는 파일만 encode."""
    from scripts.x2_benchmark import FAILURES_KEY, embed_paths

    def provider(relative_paths: list[str]) -> dict[str, np.ndarray]:
        absolute = [Path(base) / path for path in relative_paths]
        result = embed_paths(absolute, cache_path)
        result.pop(FAILURES_KEY, None)
        return {rel: result[str(path)] for rel, path in zip(relative_paths, absolute)
                if str(path) in result}

    return provider


def db_embedding_provider(index_path: Path = DEFAULT_INDEX, meta_path: Path = DEFAULT_INDEX_META):
    """DB 이미지 파일명 → 서비스 FAISS 색인 벡터(reconstruct) — 서비스가 쓰는 임베딩 그대로."""
    from src.search import load_index  # torch 뒤에 faiss(위 import 순서 주석)

    index = load_index(index_path)
    names = json.loads(Path(meta_path).read_text(encoding="utf-8"))["image_paths"]
    position = {name: i for i, name in enumerate(names)}

    def provider(filenames: list[str]) -> dict[str, np.ndarray]:
        return {name: np.asarray(index.reconstruct(position[name]), dtype=np.float32)
                for name in filenames if name in position}

    return provider


def default_easy_image_providers(*, base: Path = DEFAULT_BASE, cache_path: Path = DEFAULT_X2_CACHE,
                                 index_path: Path = DEFAULT_INDEX,
                                 meta_path: Path = DEFAULT_INDEX_META) -> tuple | None:
    """(trial_embeddings, db_embeddings) — 색인·메타가 없으면 None(이미지 축 없이 진행)."""
    if not (Path(index_path).exists() and Path(meta_path).exists()):
        return None
    return trial_embedding_provider(base, cache_path), db_embedding_provider(index_path, meta_path)


def fill_easy_images(easy_path: Path, features_path: Path, image_pairs_path: Path,
                     metadata_path: Path, *, providers) -> dict:
    """기존 pairs_features_easy.csv 에 x2_whole·has_image 만 채워 다시 쓴다(표본·이름 축 불변)."""
    easy_rows = read_csv(easy_path)
    features = read_csv(features_path)
    image_rows = read_csv(image_pairs_path) if Path(image_pairs_path).exists() else []
    trial_embeddings, db_embeddings = providers
    report = easy_image_scores(easy_rows, features, image_rows, read_db_records(metadata_path),
                               trial_embeddings=trial_embeddings, db_embeddings=db_embeddings)
    write_csv(easy_path, easy_rows)
    report["출력"] = str(easy_path)
    return report


# ---- 쉬운 음성 다시 계산(통합 모델 v1.4) -------------------------------------------------------

REFRESH_KEEP = ("x2_whole", "has_image", "회차")  # 다시 계산하지 않고 기존 값을 두는 열


def easy_goods_sides(features: list[dict], label_rows: list[dict]) -> tuple[dict, dict]:
    """cross 쌍의 유사군 출처: (사건, 이름A) → 이 사건 표장 유사군, (사건, 이름B) → 상대 표장 유사군
    후보 목록(상대번호 순 — 같은 이름의 상대 표장이 여럿일 수 있다). easy_negatives 와 같은 출처
    (labels.csv 의 goods_codes_this·goods_codes_prior)."""
    goods_by_key = {(r["심판번호"], r.get("상표B_번호", "") or ""):
                    (_codes(r.get("goods_codes_this")), _codes(r.get("goods_codes_prior")))
                    for r in label_rows}
    side_a: dict[tuple[str, str], frozenset[str]] = {}
    side_b: dict[tuple[str, str], list[frozenset[str]]] = {}
    for feature in sorted(features, key=lambda f: (f["심판번호"], f.get("상대번호") or "")):
        this, prior = goods_by_key.get((feature["심판번호"], feature.get("상대번호") or ""),
                                       (frozenset(), frozenset()))
        if feature["이름A"]:
            side_a.setdefault((feature["심판번호"], feature["이름A"]), this)
        if feature["이름B"]:
            side_b.setdefault((feature["심판번호"], feature["이름B"]), []).append(prior)
    return side_a, side_b


def _db_name(record: dict) -> str:
    return (record.get("상표한글명") or record.get("상표영문명") or "").strip()


def easy_pair_goods(easy_rows: list[dict], features: list[dict], label_rows: list[dict],
                    db_records: list[dict]) -> list[tuple[frozenset[str] | None,
                                                          frozenset[str] | None]]:
    """쉬운 음성 쌍마다 (이름 A 쪽 유사군, 이름 B 쪽 유사군) — 출처를 못 찾으면 (None, None) 쪽이
    있다. cross 는 사건·이름의 유사군(같은 이름의 상대 표장이 여럿이면 기존 x4 를 그대로 내는 후보,
    없으면 상대번호 순 첫 후보), db 는 색인의 레코드(이름이 같을 때만)."""
    side_a, side_b = easy_goods_sides(features, label_rows)
    out: list[tuple[frozenset[str] | None, frozenset[str] | None]] = []
    for old in easy_rows:
        source, _, pair = old["심판번호"].partition(":")
        name_a, name_b_ = old["이름A"], old["이름B"]
        goods_a: frozenset[str] | None = None
        goods_b: frozenset[str] | None = None
        if source == "cross":
            case_a, _, case_b = pair.partition("|")
            goods_a = side_a.get((case_a, name_a))
            candidates = side_b.get((case_b, name_b_))
            if goods_a is not None and candidates:
                goods_b = candidates[0]
                for candidate in candidates:
                    both = bool(goods_a) and bool(candidate)
                    value = _fmt(goods_similarity(goods_a, candidate)) if both else ""
                    if value == (old.get("x4") or ""):
                        goods_b = candidate
                        break
        elif source == "db":
            i, _, j = pair.partition("|")
            try:
                record_a, record_b = db_records[int(i)], db_records[int(j)]
            except (IndexError, ValueError):
                record_a = record_b = None
            if record_a and record_b and _db_name(record_a) == name_a and (
                _db_name(record_b) == name_b_
            ):
                goods_a = frozenset(record_a.get("유사군") or ())
                goods_b = frozenset(record_b.get("유사군") or ())
        out.append((goods_a, goods_b))
    return out


def refresh_easy_rows(easy_rows: list[dict], features: list[dict], label_rows: list[dict],
                      db_records: list[dict], *, model: Distinctiveness,
                      max_score: float = EASY_MAX_SCORE) -> tuple[list[dict], dict]:
    """쉬운 음성 쌍 목록(키·이름·pair_source)은 그대로 두고 이름 축·요부 플래그·상품 축을 현재
    코드·현재 데이터로 다시 계산한다. 이미지 축(REFRESH_KEEP)은 기존 값. 유사군 출처를 찾지 못한
    쌍(그 사건·이름의 행이 지금 특징 파일에 없거나 db 색인의 이름이 다름)은 유사군 없이 이름 축만
    다시 계산하고 x4 는 기존 값을 둔다(보고의 "출처_못_찾음"). 같은 이름의 상대 표장이 여럿이면
    기존 x4 를 그대로 내는 후보를, 없으면 상대번호 순 첫 후보를 쓴다.

    보고: 열별 바뀐 칸 수(전체·출처별), 우연 유사 기준(x1·x2_text ≥ max_score)에 새로 걸린 쌍."""
    out: list[dict] = []
    unresolved = {"cross": 0, "db": 0}
    for old, (goods_a, goods_b) in zip(easy_rows,
                                       easy_pair_goods(easy_rows, features, label_rows,
                                                       db_records)):
        source = old["심판번호"].partition(":")[0]
        name_a, name_b_ = old["이름A"], old["이름B"]
        resolved = goods_a is not None and goods_b is not None
        row = _easy_row(source, old["심판번호"], name_a, name_b_, goods_a or frozenset(),
                        goods_b or frozenset(), model)
        if not resolved:
            unresolved[source] = unresolved.get(source, 0) + 1
            row["x4"], row["has_goods"] = old.get("x4", ""), old.get("has_goods", 0)
        for column in REFRESH_KEEP:
            row[column] = old.get(column, "")
        for column in PHOTO_COLUMNS:
            row[column] = old.get(column, "")
        out.append(row)
    compared = [column for column in COLUMNS if column in easy_rows[0]] if easy_rows else []
    changed: dict[str, dict[str, int]] = {}
    for column in compared:
        counts = {"cross": 0, "db": 0}
        for old, new in zip(easy_rows, out):
            if str(old.get(column, "")) != str(new.get(column, "")):
                counts[new["pair_source"]] = counts.get(new["pair_source"], 0) + 1
        if any(counts.values()):
            changed[column] = {**counts, "합계": sum(counts.values())}
    coincidental = [row["심판번호"] for row in out
                    if row["x1"] != "" and (float(row["x1"]) >= max_score
                                            or float(row["x2_text"]) >= max_score)]
    report = {
        "쌍": len(out), "출처_못_찾음": unresolved,
        "바뀐_칸": changed, "바뀐_칸_합계": sum(item["합계"] for item in changed.values()),
        "바뀐_행": sum(1 for old, new in zip(easy_rows, out)
                    if any(str(old.get(c, "")) != str(new.get(c, "")) for c in compared)),
        "유지한_열": list(REFRESH_KEEP),
        "상품_축_있음": {source: sum(1 for row in out if row["pair_source"] == source
                               and row["x4"] != "") for source in ("cross", "db")},
        "우연_유사_기준_초과": {"기준": f"x1 또는 x2_text ≥ {max_score}", "쌍": coincidental},
    }
    return out, report


def easy_photo_flags(easy_rows: list[dict], features: list[dict], image_rows: list[dict],
                     db_records: list[dict], *, trial_embeddings, db_embeddings) -> dict:
    """쉬운 음성 행에 사진A·사진B 를 제자리에서 채운다(이미지 축이 있는 행만 — easy_image_scores
    와 같은 이미지 식별자). 같은 식별자로 x2_whole 을 다시 계산해 기존 값과 같은지도 센다(다르면 그
    쌍의 이미지 식별이 표본을 채울 때와 달라졌다는 뜻)."""
    sides, _reasons = easy_image_sides(easy_rows, features, image_rows, db_records)
    wanted: dict[str, set[str]] = {"cross": set(), "db": set()}
    for row, side in zip(easy_rows, sides):
        if side and row["pair_source"] in wanted and row.get("x2_whole", "") != "":
            wanted[row["pair_source"]].update(side)
    vectors = {
        "cross": trial_embeddings(sorted(wanted["cross"])) if wanted["cross"] else {},
        "db": db_embeddings(sorted(wanted["db"])) if wanted["db"] else {},
    }
    filled = mismatch = photo_pairs = 0
    for row, side in zip(easy_rows, sides):
        row["사진A"] = row["사진B"] = ""
        if row.get("x2_whole", "") == "" or side is None:
            continue
        table = vectors.get(row["pair_source"], {})
        if side[0] not in table or side[1] not in table:
            continue
        score = max(0.0, float(np.dot(table[side[0]], table[side[1]])))
        if abs(score - float(row["x2_whole"])) > 5e-4:
            mismatch += 1
            continue
        flags = [photo_mark.is_photo(table[side[0]]), photo_mark.is_photo(table[side[1]])]
        row["사진A"], row["사진B"] = photo_flag(flags[0]), photo_flag(flags[1])
        filled += 1
        photo_pairs += int(any(flags))
    return {"판정한_쌍": filled, "사진_낀_쌍": photo_pairs, "이미지_식별_불일치": mismatch,
            "이미지_축_있음": sum(1 for row in easy_rows if row.get("x2_whole", "") != "")}


def refresh_easy(easy_path: Path, features_path: Path, labels_path: Path,
                 image_pairs_path: Path, metadata_path: Path, *,
                 model: Distinctiveness | None = None, providers=None) -> dict:
    """pairs_features_easy.csv 를 제자리에서 다시 계산한다(쌍 목록·이미지 축 유지)."""
    model = model or load_distinctiveness(engine=True)  # 엔진의 채점과 같게(v1.4.10·v1.4.11)
    easy_rows = read_csv(easy_path)
    features = read_csv(features_path)
    label_rows = read_csv(labels_path)
    db_records = read_db_records(metadata_path)
    rows, report = refresh_easy_rows(easy_rows, features, label_rows, db_records, model=model)
    if providers is not None:
        image_rows = read_csv(image_pairs_path) if Path(image_pairs_path).exists() else []
        trial_embeddings, db_embeddings = providers
        report["사진"] = easy_photo_flags(rows, features, image_rows, db_records,
                                        trial_embeddings=trial_embeddings,
                                        db_embeddings=db_embeddings)
    write_csv(easy_path, rows)
    report["db_레코드(기존 수집, 이름 있음)"] = len(db_records)
    report["x3_모델"] = (f"{x3.SCORER_LABSE}(x3_pieces)" if X3_SCORER == x3.SCORER_LABSE
                        else x3.embedder_name())
    report["식별력_결합_규칙"] = WEAK_RUN_VERSION
    report["출력"] = str(easy_path)
    return report


def _count(rows: list[dict], key: str) -> dict:
    counts: dict[str, int] = {}
    for row in rows:
        value = row.get(key, "") or "(없음)"
        counts[value] = counts.get(value, 0) + 1
    return dict(sorted(counts.items(), key=lambda item: (-item[1], item[0])))


def summarize(features: list[dict]) -> dict:
    n = len(features)
    return {
        "대상_행": n,
        "최종라벨": _count(features, "최종라벨"), "표장라벨": _count(features, "표장라벨"),
        "축별_결측": {
            axis: sum(1 for f in features if f[axis] == "") for axis in AXIS_COLUMNS
        },
        "게이트_꺼짐": {
            "x1(has_pron 한쪽 False)": sum(
                1 for f in features if f["has_names"] and not (f["has_pron_a"] and f["has_pron_b"])
            ),
            "x2_text(has_spelling 한쪽 False)": sum(
                1 for f in features
                if f["has_names"] and not (f["has_spelling_a"] and f["has_spelling_b"])
            ),
            "x3(has_meaning 한쪽 False)": sum(
                1 for f in features
                if f["has_names"] and not (f["has_meaning_a"] and f["has_meaning_b"])
            ),
        },
        "이름B_출처": _count(features, "이름B_출처"),
        "이름A_없음": sum(1 for f in features if not f["이름A"]),
        "요부_없음": {
            "A": sum(1 for f in features if f["이름A"] and not f["has_distinctive_part_a"]),
            "B": sum(1 for f in features if f["이름B"] and not f["has_distinctive_part_b"]),
        },
        "식별력_적용으로_바뀐_쌍": {
            axis: sum(1 for f in features if f[axis] and f[axis] != f[f"{axis}_d"])
            for axis in ("x1", "x2_text", "x3")
        },
        "회차": _count(features, "회차"),
        "사진": {
            "판정한_쌍": sum(1 for f in features
                         if f.get("사진A", "") != "" and f.get("사진B", "") != ""),
            "한쪽만_판정한_쌍": sum(1 for f in features
                             if (f.get("사진A", "") != "") != (f.get("사진B", "") != "")),
            "사진_낀_쌍": sum(1 for f in features if "1" in (f.get("사진A"), f.get("사진B"))),
            "사진A": sum(1 for f in features if f.get("사진A") == "1"),
            "사진B": sum(1 for f in features if f.get("사진B") == "1"),
        },
        "쌍키_있음": sum(1 for f in features if f.get("쌍키")),
        "보강": sum(1 for f in features if f.get("보강")),
        "종류": _count(features, "종류"), "상표유형": _count(features, "상표유형"),
        "상표유형_출처": _count(features, "상표유형_출처"),
        "판단축_출처": _count(features, "판단축_출처"),
    }


def write_csv(path: Path, features: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(features)


def run(labels_path: Path, image_pairs_path: Path, out_path: Path, *,
        model: Distinctiveness | None = None, easy: bool = False,
        metadata_path: Path = DEFAULT_METADATA, seed: int = 0, easy_images=None) -> dict:
    """easy_images = (trial_embeddings, db_embeddings) 가 있으면 사진A·사진B(심결 추출 이미지의 사진
    판정)와 쉬운 음성 이미지 축을 채운다. 없으면 사진 열은 빈 칸."""
    model = model or load_distinctiveness(engine=True)  # 엔진의 채점과 같게(v1.4.10·v1.4.11)
    label_rows = read_csv(labels_path)
    image_rows = read_csv(image_pairs_path) if Path(image_pairs_path).exists() else []
    queue_path = Path(labels_path).with_name(DEFAULT_QUEUE_NAME)
    queue_rows = read_csv(queue_path) if queue_path.exists() else []
    rounds = label_rounds(queue_rows) if queue_rows else {}
    features = build_features(label_rows, image_rows, model=model, rounds=rounds,
                              photo_embeddings=easy_images[0] if easy_images else None,
                              augmented=augmented_cases(queue_rows))
    write_csv(out_path, features)
    report = summarize(features)
    report["식별력"] = {"theta": model.theta, "theta_a": model.theta_a, "theta_n": model.theta_n,
                      "통계_토큰": len(model.stats)}
    if easy:
        easy_rows, easy_report = easy_negatives(
            features, label_rows, read_db_names(metadata_path), model=model, seed=seed
        )
        if easy_images is not None:  # (trial_embeddings, db_embeddings) — 이미지 축 x2_whole
            trial_embeddings, db_embeddings = easy_images
            easy_report["이미지"] = easy_image_scores(
                easy_rows, features, image_rows, read_db_records(metadata_path),
                trial_embeddings=trial_embeddings, db_embeddings=db_embeddings,
            )
        easy_path = out_path.with_name(out_path.stem + "_easy.csv")
        write_csv(easy_path, easy_rows)
        report["쉬운_음성"] = {**easy_report, "출력": str(easy_path)}
    report["x3_모델"] = (f"{x3.SCORER_LABSE}(x3_pieces)" if X3_SCORER == x3.SCORER_LABSE
                        else x3.embedder_name())
    report["식별력_결합_규칙"] = WEAK_RUN_VERSION
    report["출력"] = str(out_path)
    report_path = out_path.with_name(out_path.stem + "_report.json")
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--labels", type=Path, default=DEFAULT_LABELS)
    parser.add_argument("--image-pairs", type=Path, default=DEFAULT_IMAGE_PAIRS)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--easy-negatives", action="store_true",
                        help="쉬운 음성(교차 350 + DB 350) → pairs_features_easy.csv")
    parser.add_argument("--fill-easy-images", action="store_true",
                        help="기존 pairs_features_easy.csv 에 x2_whole·has_image 만 채운다"
                             "(재생성 없음)")
    parser.add_argument("--refresh-easy", action="store_true",
                        help="기존 pairs_features_easy.csv 의 쌍 목록·이미지 축은 두고 이름 축·"
                             "요부·상품 축을 현재 코드·데이터로 다시 계산(사진A·사진B 도 채움)")
    parser.add_argument("--metadata", type=Path, default=DEFAULT_METADATA)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--weak-run-version", type=int, choices=(1, 2), default=WEAK_RUN_VERSION,
                        help="식별력 결합 규칙의 약한 토큰열 버전(1 = 지금 계수의 학습 특징, "
                             "2 = v0.4)")
    parser.add_argument("--x3-scorer", choices=(x3.SCORER_MINILM, x3.SCORER_LABSE),
                        default=X3_SCORER,
                        help="관념 점수 방식(minilm = 라이브러리 기본·지금 학습 특징, "
                             "labse = 서비스 v1.4.8 부터의 조각 비교)")
    args = parser.parse_args(argv)
    globals()["WEAK_RUN_VERSION"] = args.weak_run_version
    globals()["X3_SCORER"] = args.x3_scorer
    providers = default_easy_image_providers(base=args.image_pairs.parent)
    if args.refresh_easy:
        report = refresh_easy(args.out.with_name(args.out.stem + "_easy.csv"), args.out,
                              args.labels, args.image_pairs, args.metadata, providers=providers)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    if args.fill_easy_images:
        if providers is None:
            parser.error("서비스 색인(ml/data/index)이 없어 DB 이미지 임베딩을 읽을 수 없습니다")
        report = fill_easy_images(args.out.with_name(args.out.stem + "_easy.csv"), args.out,
                                  args.image_pairs, args.metadata, providers=providers)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    report = run(args.labels, args.image_pairs, args.out, easy=args.easy_negatives,
                 metadata_path=args.metadata, seed=args.seed, easy_images=providers)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
