"""통합 모델 v1.4.10(엔진 규칙의 판 — ml/src/rules.py) 확인 — 미리 적은 기대와 보고용 자료.

    expect   --root <트리> --label <이름> — 그 트리의 엔진으로 기대(호출 0):
             ① "둥근 별빛"(이름만)의 전체 등급과 "당근" 후보 ② "비앤비" + 숙박의 전체 등급·배너
             ③ "Ember Coffee"(이름만·카페)의 전체 등급과 PAIK'S COFFEE 후보의 관념 값
             ④ "텍사스 BBQ" + 식당(한식) — 전체 등급·배너·그 등급을 정한 후보(화면 5절의 조건)
             ⑤ 유명 표기 일곱의 낱말 판정(상품 접미어 분리) ⑥ 영문명만 있는 표장의 관념 캐시
             ⑦ "노을 미용실" ↔ "농심 새우짱"의 관념 값과 관념 단독 규칙(8절)
             → <out>/expect_<label>.json
    pairs    --features <폴더> --label <이름> — 인용상표 266쌍·분쟁 쌍의 등급을 그 폴더의 학습 특징
             (pairs_features.py 로 지금 규칙에서 다시 만든 것)으로 — x3_labse_check.capture_pairs 와
             같은 식이지만 그 함수는 저장된 학습 특징(ml/data/trials)을 읽어 철자·식별력 쪽 변경
             (1절·4절)이 보이지 않는다 → <out>/<label>_pairs.json(capture 의 것을 바꿔 씀, 원래 것은
             <label>_pairs_stored.json 으로 옮김)
    cpairs   --features <폴더> --label <이름> [--root <트리>] — 인용상표·분쟁 쌍에 설명적 이름의
             이름 닮음 상한(C' — 아래 cprime_*, 넣지 않음)을 엔진과 같은 순서로(이름 있는 판단 →
             상한 → 이미지만 판단과 견줌) 기준값 0.9·0.8 마다. 질의 = 이 사건 표장(이름 A, 그
             지정상품의 유사군), 상한이 없으면 capture_pairs 의 등급과 같아야 한다(다르면 멈춤)
             → <out>/<label>_cpairs.json
    gaps     plan|db|run — 7절 빈틈을 채웠을 때의 영향(보고만, 목록 파일은 고치지 않음): --case
             transliteration(1호·3호 영문 낱말의 한글 음역을 같은 업종에) · common(보통 낱말인 유명
             낱말을 식별력 설계 §11 표의 업종에). plan = 더할 항목과 틀렸거나 애매한 음역 표시,
             db = DB 이름의 낱말 판정 변화. gaps-run --case <경우> --script <스크립트> -- <인자> =
             메모리의 1호·3호 목록을 고친 채 그 스크립트를 돌림(capture·dump·pairs_features·cpairs)
    words    7절 — 유명 예외 낱말 가운데 보통 낱말과 1호·3호 목록(호출 0)
             → <out>/famous_common_words.json
    plain    --features <폴더> --pairs-label <이름> — 6절: 요부가 없는 이름의 비교(K 지금 그대로 ·
             C 요부가 없는 질의에서 이름으로 닮은 후보 — 설명적 낱말끼리만 닮은 것 — 의 등급을
             주의까지)를 지금 트리의 엔진으로(설명적 이름 200 × 2 · 지어낸 이름 대조군 200 × 4) +
             인용상표·분쟁 쌍(<이름>_pairs.json 의 등급과 그 학습 특징의 이름 A)(호출 0)
             → <out>/plain_names_kc.json

그 밖의 견주기는 기존 스크립트를 쓴다: 응답·대조군·인용상표·'위험' 정밀도·시연 넷·3차 기준용 묶음은
x3_labse_check.py capture·compare, 학습 특징·설명적 이름 안내는 famous_tokens_check.py features·
notices. 항목마다 따로 잴 때는 앞에 MARKLENS_RULES_ITEMS=<항목>(측정 전용 — ml/src/rules.py).

이 파일은 모듈 머리에서 src·backend 를 부르지 않는다(--root 트리의 것을 불러야 한다 — CLAUDE.md §5).
KIPRIS 호출 0. 결과는 저장소 밖(--out, 기본 ~/marklens-archive/model-leftovers-20261129/).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

ML_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = ML_ROOT.parent
ARCHIVE = Path.home() / "marklens-archive" / "model-leftovers-20261129"
DANGGEUN = "4020190015572"  # 글자 상표 "당근"(유명 브랜드 대표 표장)
AIRBNB = "4020180037257"  # 에어비앤비
PAIKS = ("4020170164252", "4020210064985")  # PAIK'S COFFEE
NONGSHIM = "4019850021656"  # 농심 농심 새우짱
NOTATIONS = ("컴포즈커피", "이디야커피", "동대문엽기떡볶이", "엽기떡볶이", "코카콜라",
             "투썸플레이스", "메가커피")
GRADES = ("안전", "주의", "검토 권장", "위험")


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _write(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def load_tree(root: Path):
    """root 트리의 엔진(ms)과 모듈들 — 이 프로세스에서 한 번만."""
    root = root.resolve()
    sys.path[:0] = [str(root / "ml"), str(root)]
    from backend.src.core import engine  # noqa: I001  (engine 이 torch 를 faiss 보다 먼저 올린다)
    from backend.src.core import config, multi_search as ms, semantic_search
    from src.axes import goods_map as gm

    for module in (engine, ms, semantic_search, gm):
        if not Path(module.__file__).resolve().is_relative_to(root):
            raise RuntimeError(
                f"{module.__name__} 이 {root} 밖에서 들어왔습니다: {module.__file__}")
    engine.load_all()
    if ms.state.model is None:
        raise RuntimeError(f"통합 모델이 준비되지 않았습니다: {ms.state.error}")
    return {"engine": engine, "config": config, "ms": ms, "semantic": semantic_search, "gm": gm}


def preset_codes(gm, preset_id: str) -> list[str]:
    presets = gm.load_business_presets(gm.load_goods_map())
    preset = presets.get(preset_id)
    return sorted({code for good in preset.goods for code in good.similarity_codes})


def search(ms, **inputs) -> dict:
    data = ms.multi_search(**inputs, top_k=5).to_dict()
    data["meta"].pop("elapsed_ms", None)
    return data


def summary(data: dict, *, watch: tuple[str, ...] = ()) -> dict:
    """전체 등급·배너·앞 5(이름·등급·규칙·축)와 지켜볼 후보."""
    famous = data.get("famous") or {}
    candidates = data.get("candidates") or []

    def row(candidate: dict) -> dict:
        risk = candidate.get("risk") or {}
        axes = candidate.get("axes") or {}
        return {"출원번호": candidate.get("id"), "이름": candidate.get("title"),
                "등급": risk.get("grade"), "위험도": risk.get("prob"),
                "규칙": risk.get("rule_triggers"), "famous_brand": candidate.get("famous_brand"),
                "축": {k: axes.get(k) for k in ("x1", "x2_text", "x3", "x4", "x2_img")}}

    deciding = next((c for c in candidates
                     if (c.get("risk") or {}).get("grade") == data["overall"]["grade"]), None)
    return {
        "전체_등급": data["overall"]["grade"], "유명_바닥": data["overall"].get("famous_floor"),
        "배너": [{k: m.get(k) for k in ("brand", "level", "basis", "notation", "floor")}
               for m in famous.get("matches", [])],
        "그_등급을_정한_후보": row(deciding) if deciding else None,
        "앞_5": [row(c) for c in candidates],
        "지켜볼_후보": [row(c) for c in candidates if c.get("id") in watch],
    }


def pool_row(ms, query: dict, appno: str) -> dict | None:
    """앞 5 밖이어도 — 풀 전체에서 그 후보의 등급·규칙·축(search_pool)."""
    pool = ms.search_pool(**query)
    for candidate in pool.candidates:
        if candidate.id == appno:
            return {"등급": candidate.grade, "위험도": round(candidate.prob, 4),
                    "규칙": list(candidate.rule_triggers),
                    "축": {k: candidate.axes.get(k) for k in ("x1", "x2_text", "x3", "x4")}}
    return None


def command_expect(args) -> int:
    tree = load_tree(Path(args.root))
    ms, config, semantic, gm = tree["ms"], tree["config"], tree["semantic"], tree["gm"]
    from src.axes.pair_axes import compute_pair_axes
    from src.model import risk_model as rm

    distinct = ms.state.distinct
    cafe, lodging = preset_codes(gm, "cafe"), preset_codes(gm, "lodging")
    korean, hair = preset_codes(gm, "korean_restaurant"), preset_codes(gm, "hair_salon")
    out: dict = {"시각": _now(), "트리": str(Path(args.root).resolve()),
                 "모델": ms.state.model.get("version"),
                 "규칙": getattr(config, "RULES", "(설정 없음 — v1.4.9 코드)")}
    rows = {}
    q1 = {"name": "둥근 별빛"}
    rows["① 둥근 별빛(이름만)"] = {**summary(search(ms, **q1), watch=(DANGGEUN,)),
                               "당근_후보(풀)": pool_row(ms, q1, DANGGEUN)}
    q2 = {"name": "비앤비", "goods_codes": lodging}
    rows["② 비앤비 + 숙박"] = {**summary(search(ms, **q2), watch=(AIRBNB,)),
                          "에어비앤비_후보(풀)": pool_row(ms, q2, AIRBNB)}
    for label, query in (("③ Ember Coffee(이름만)", {"name": "Ember Coffee"}),
                         ("③ Ember Coffee + 카페", {"name": "Ember Coffee", "goods_codes": cafe})):
        rows[label] = {**summary(search(ms, **query), watch=PAIKS),
                       "PAIKS_후보(풀)": [pool_row(ms, query, a) for a in PAIKS]}
    rows["④ 텍사스 BBQ + 식당(한식)"] = summary(search(ms, name="텍사스 BBQ", goods_codes=korean))
    rows["⑤ 유명 표기 일곱"] = {
        name: {"분리": distinct.split_goods_suffix(name),
               "낱말": [[j.token, round(j.score, 4), list(j.reasons[:1])]
                      for j in distinct.judge_name(name)]} for name in NOTATIONS}
    semantic.search("고래", 5, 0.0)  # 관념 캐시를 지금 설정으로 만든다
    entries = semantic.state.entries
    metadata = json.loads((REPO_ROOT / "ml" / "data" / "kipris_metadata.json").read_text(
        encoding="utf-8"))
    records = metadata.get("trademarks", metadata) if isinstance(metadata, dict) else metadata
    records = list(records.values()) if isinstance(records, dict) else list(records)
    english_only = {str(r.get("출원번호")): str(r.get("상표영문명") or "").strip() for r in records
                    if not str(r.get("상표한글명") or "").strip()
                    and str(r.get("상표영문명") or "").strip()}
    in_cache = [e for e in entries if e.application_number in english_only]
    probes = []
    for entry in in_cache[:3]:
        found = semantic.search(entry.name, 5, 0.0)
        probes.append({"질의": entry.name, "뜻_유사_목록에_자기": any(
            m.entry.application_number == entry.application_number for m in found.matches)})
    rows["⑥ 영문명만 있는 표장"] = {"영문명만": len(english_only), "관념_캐시": len(entries),
                              "캐시에_든_영문명만": len(in_cache),
                              "예": [e.name for e in in_cache[:10]], "자기_이름_검색": probes}
    nongshim = next(r for r in records if str(r.get("출원번호")) == NONGSHIM)
    scorer = getattr(config, "X3_SCORER", "minilm")
    model = ms.state.model
    tau = (model.get("standalone_thresholds") or {}).get("x3_d")
    seventh = {}
    for label, goods in (("업종 없음", None), ("미용실", hair)):
        axes = compute_pair_axes("노을 미용실", nongshim.get("상표한글명"), model=distinct,
                                 goods_a=goods, goods_b=nongshim.get("유사군"), x3_scorer=scorer)
        seventh[label] = {"x3": axes.x3, "단독_기준": tau,
                          "단독_규칙": bool(axes.x3 is not None and tau is not None
                                       and axes.x3 >= tau),
                          "등급": rm.risk_score(axes.model_features(x2_img=None, mark_type="문자"),
                                              model).grade}
    rows["⑦ 노을 미용실 ↔ 농심 새우짱"] = seventh
    out["기대"] = rows
    path = Path(args.out) / f"expect_{args.label}.json"
    _write(path, out)
    print(json.dumps(out, ensure_ascii=False, indent=1)[:6000])
    print(f"→ {path}")
    return 0


# 7절 — 유명 예외 낱말 가운데 보통 낱말. 사전어인지는 관념 축의 게이트(x3_semantic._is_word)로
# 먼저 거르고, 그 가운데 브랜드 말고 다른 뜻이 있는 것(보통 낱말·지명·사람이나 신의 이름)을 손으로
# 나눈다. 업종과 까닭은 이 세션의 판단(사람 확인이 필요) — 상표법 33조 1항 1호(보통명칭)·3호(성질·
# 원재료·품질·수량 표시)·4호(현저한 지리적 명칭) 기준.
COMMON_WORDS: dict[str, tuple[str, str, str]] = {
    # 낱말: (구분, 뜻, 보통명칭·기술적 표장이 될 업종과 까닭)
    "apple": ("보통 낱말", "사과",
        "과일(31류 — 업종 세트 없음) 보통명칭 · cafe·bakery·health_food·cosmetics 원재료 "
        "표시(3호)"),
    "애플": ("보통 낱말", "사과(apple 의 음역)",
        "과일(31류 — 업종 세트 없음) 보통명칭 · cafe·bakery·health_food·cosmetics 원재료 "
        "표시(3호)"),
    "당근": ("보통 낱말", "채소 당근",
        "채소(31류 — 업종 세트 없음) 보통명칭 · cafe·bakery·health_food·korean_restaurant 원재료 "
        "표시(3호)"),
    "olive": ("보통 낱말", "올리브",
        "과일·올리브유(29·31류 — 업종 세트 없음) 보통명칭 · chicken(올리브유로 "
        "튀김)·pizza·cosmetics·korean_restaurant 원재료 표시(3호)"),
    "cola": ("보통 낱말", "콜라",
        "탄산음료(32류) 보통명칭 · cafe·pizza·chicken·convenience 의 판매 상품(1호·35류 소매)"),
    "coca": ("보통 낱말", "코카(식물)",
        "음료 원재료 표시(3호)로 볼 여지는 작음 — 애매"),
    "카카오": ("보통 낱말", "카카오(콩)",
        "초콜릿·코코아(30류) 원재료 보통명칭 · cafe·bakery·health_food·convenience 원재료 "
        "표시(3호)"),
    "bbq": ("보통 낱말", "바비큐(구운 고기 요리)",
        "chicken·korean_restaurant·pub·pizza 의 요리·조리 방법(1호 요리 이름·3호 조리 방법)"),
    "자라": ("보통 낱말", "자라(동물)·'자라다'",
        "korean_restaurant(자라 요리 원재료 — 3호)·pet(자라 판매 — 보통명칭)"),
    "메가": ("보통 낱말", "거대한·백만(접두어)",
        "cafe·pizza·convenience·fitness 의 크기·규모 표시(3호 품질·수량)"),
    "현대": ("보통 낱말", "현대(modern)",
        "interior·clothing·realty·academy 의 성질 표시(3호 — '현대식')"),
    "hyundai": ("보통 낱말", "현대(로마자)",
        "현대와 같음(로마자 표기라 약함)"),
    "eleven": ("보통 낱말", "11",
        "convenience 의 영업 시간·수량 표시(3호 — 세븐일레븐은 7시–11시에서 온 이름)"),
    "toss": ("보통 낱말", "던지기·넘기기",
        "fitness(배구 토스)·korean_restaurant(버무린 샐러드) 성질 표시 — 애매"),
    "토스": ("보통 낱말", "toss 의 음역·토스트의 준말 아님",
        "toss 와 같음 — 애매"),
    "compose": ("보통 낱말", "구성하다·작곡하다",
        "creator(작곡·편집 서비스) 용도 표시 — 애매"),
    "les": ("기능어", "프랑스어 관사",
        "업종과 무관하게 약한 낱말(관사) — 보통명칭·기술적 표장 아님"),
    "기아": ("보통 낱말", "기아(굶주림)",
        "뜻이 상품과 무관 — 보통명칭·기술적 표장이 될 업종 없음"),
    "amazon": ("지명", "아마존(강·밀림)",
        "어느 업종이나 현저한 지리적 명칭(4호) · cafe 원두 산지 표시(3호)"),
    "아마존": ("지명", "아마존(강·밀림)",
        "amazon 과 같음"),
    "삼성": ("한자어·지명", "삼성(三星)·삼성동",
        "현저한 지리적 명칭은 아님 — 보통명칭·기술적 표장이 될 업종 없음"),
    "samsung": ("한자어·지명", "삼성(로마자)",
        "삼성과 같음"),
    "hermes": ("사람·신 이름", "헤르메스(그리스 신)",
        "보통명칭·기술적 표장 아님"),
    "nike": ("사람·신 이름", "니케(그리스 신)",
        "보통명칭·기술적 표장 아님"),
    "mcdonald": ("사람·신 이름", "맥도널드(성)",
        "흔한 성(5호)은 한국 성 목록 기준이라 해당 없음"),
    "vuitton": ("사람·신 이름", "비통(성)",
        "보통명칭·기술적 표장 아님"),
    "zara": ("사람·신 이름", "자라(여자 이름)",
        "로마자 표기 — 한글 '자라'(동물)와 뜻이 다름"),
    "toyota": ("사람·신 이름", "도요타(일본 지명·성)",
        "현저한 지리적 명칭 아님"),
}
COUNTERPARTS = {"apple": "애플", "애플": "apple", "amazon": "아마존", "아마존": "amazon",
                "hyundai": "현대", "현대": "hyundai", "samsung": "삼성", "삼성": "samsung",
                "toss": "토스", "토스": "toss", "olive": "올리브", "cola": "콜라", "coca": "코카",
                "카카오": "cacao", "bbq": "비비큐", "당근": "carrot", "자라": "zara",
                "메가": "mega", "eleven": "일레븐", "compose": "컴포즈", "les": "레", "기아": "kia"}
ENGLISH = re.compile(r"[a-z][a-z' .&-]*")


def command_words(args) -> int:
    sys.path[:0] = [str(ML_ROOT), str(REPO_ROOT)]
    from src.axes import distinctiveness as dx
    from src.axes import goods_map as gm
    from src.axes import x3_semantic as x3

    goods_map = gm.load_goods_map()
    presets = gm.load_business_presets(goods_map)
    distinct = dx.load_distinctiveness(with_goods=True)
    terms = dx.read_descriptive_terms()
    names = distinct.goods_names

    def lists_of(token: str) -> dict:
        items = names.get(token) or ()
        term = terms.get(token)
        return {"1호_고시_명칭": sorted({c for c, _ in items}) or None,
                "3호_목록": None if term is None else {
                    "종류": term.kind, "절대": term.absolute,
                    "류": None if term.classes is None else sorted(term.classes)}}

    famous = sorted(distinct.famous)
    words = [t for t in famous if x3._is_word(t)]
    rows = []
    for token in words:
        kind, meaning, why = COMMON_WORDS.get(token, ("브랜드만", "", ""))
        weak_in = []
        for preset in presets.presets:
            codes = sorted({c for good in preset.goods for c in good.similarity_codes})
            judged = distinct.judge(token, codes, famous_exception=False)
            hits = [r for r in judged.reasons if r.startswith(dx.FAMOUS_DESCRIPTIVE_REASONS)]
            if hits:
                weak_in.append({"세트": preset.id, "사유": hits})
        counterpart = COUNTERPARTS.get(token)
        rows.append({
            "낱말": token, "구분": kind, "뜻": meaning, "업종과_까닭(판단)": why,
            "브랜드": sorted({e["브랜드"] for e in (distinct_tokens(token) or [])}),
            "zipf": round(dx.intrinsic_score(token)[1], 2), **lists_of(token),
            "유명_예외_없이_1호·3호인_업종_세트": weak_in,
            "짝": None if counterpart is None else {"낱말": counterpart, **lists_of(counterpart)},
        })
    english, gaps, covered = transliteration_gaps(names, terms)
    out = {"시각": _now(), "유명_예외_낱말": len(famous), "사전어": len(words),
           "보통_낱말(브랜드만_아님)": sum(1 for r in rows if r["구분"] != "브랜드만"),
           "표": rows,
           "음역_빈틈": {"영문_1호·3호": len(english), "한글_음역도_목록에": len(covered),
                      "한글_음역이_목록에_없음": len(gaps), "목록": gaps,
                      "유명_보통_낱말_가운데": [g for g in gaps if g["낱말"] in COMMON_WORDS]}}
    path = Path(args.out) / "famous_common_words.json"
    _write(path, out)
    for row in rows:
        if row["구분"] != "브랜드만":
            print(row["낱말"], row["구분"], "|", row["업종과_까닭(판단)"][:40], "| 1호",
                  row["1호_고시_명칭"], "3호", row["3호_목록"] and row["3호_목록"]["류"],
                  "| 약한 세트", [w["세트"] for w in row["유명_예외_없이_1호·3호인_업종_세트"]],
                  "| 짝", row["짝"])
    print("음역 빈틈", out["음역_빈틈"]["영문_1호·3호"], len(covered), len(gaps))
    print(f"→ {path}")
    return 0


def transliteration_gaps(names, terms) -> tuple[list[str], list[dict], list[dict]]:
    """영문 1호·3호 낱말 가운데 한글 음역이 1호·3호 목록에 없는 것 — X1 의 읽기와 글자 그대로
    같거나(목록에_있는_읽기), 목록의 한글 낱말과 X1 호칭 유사도 ≥ 0.9(비슷한_한글 — X1 의 규칙
    읽기가 실제 표기와 조금 다른 경우: bakery 바커이 ↔ 베이커리)면 있는 것으로 본다.
    (영문 낱말, 빈틈, 있는 것)."""
    from src.axes.x1_phonetic import phonetic_similarity, pronunciation_candidates

    def choseong(text: str) -> int | None:
        code = ord(text[0]) - 0xAC00 if text else -1
        return code // 588 if 0 <= code < 11172 else None

    hangul = [t for t in set(names) | set(terms) if t and all("가" <= c <= "힣" for c in t)]
    english = sorted({t for t in names if ENGLISH.fullmatch(t)}
                     | {t for t in terms if ENGLISH.fullmatch(t)})
    gaps, covered = [], []
    for token in english:
        readings = [r for r in pronunciation_candidates(token) if r]
        listed = [r for r in readings if r in names or r in terms]
        heads = {choseong(r) for r in readings}
        lengths = {len(r) for r in readings}
        near = [] if listed else sorted(
            k for k in hangul if choseong(k) in heads
            and any(abs(len(k) - n) <= 2 for n in lengths)
            and phonetic_similarity(token, k) >= 0.9)[:3]
        (covered if listed or near else gaps).append(
            {"낱말": token, "읽기": readings[:3], "목록에_있는_읽기": listed,
             "비슷한_한글": near, "목록": "1호" if token in names else "3호"})
    return english, gaps, covered


def distinct_tokens(token: str) -> list[dict] | None:
    data = json.loads((REPO_ROOT / "shared" / "distinctiveness" / "famous_tokens.json").read_text(
        encoding="utf-8"))
    return data["tokens"].get(token)


class KCSearcher:
    """x3_labse_check.capture_control 이 부르는 searcher 자리 — 응답의 전체 등급(K)과, 요부가 없는
    질의에서 이름으로 닮은 후보를 주의까지로 둔 전체 등급(C)."""

    def __init__(self, ms):
        self.ms = ms
        self.last_pool = None
        original = ms.search_pool

        def wrapped(*a, **k):
            self.last_pool = original(*a, **k)
            return self.last_pool

        ms.search_pool = wrapped

    def run(self, top_k: int = 5, **inputs) -> dict:
        data = self.ms.multi_search(top_k=top_k, **inputs).to_dict()
        pool = self.last_pool
        words = pool.name_words
        plain = words is not None and words.generic == "all"
        capped, same_name, grades = 0, 0, []
        for candidate in pool.candidates:
            grade = candidate.grade
            named = (not (candidate.pattern or "").startswith("noname:")
                     and "nameless_floor" not in candidate.rule_triggers)
            if plain and named and GRADES.index(grade) > GRADES.index("주의"):
                grade = "주의"
                capped += 1
                if (candidate.title or "").replace(" ", "").casefold() == (
                        inputs.get("name") or "").replace(" ", "").casefold():
                    same_name += 1
            grades.append(grade)
        kept = data["overall"]["grade"]
        c_grade = max(grades, key=GRADES.index) if grades else None
        if data["overall"].get("famous_floor") and kept is not None:
            c_grade = max((g for g in (c_grade, kept) if g), key=GRADES.index)
        return {"전체": kept, "C": c_grade, "요부_없음": plain, "주의로_둔_후보": capped,
                "그_가운데_이름이_같은_후보": same_name,
                "유명_바닥": data["overall"].get("famous_floor")}


def _at_least_review(grade: str | None) -> bool:
    return grade in ("검토 권장", "위험")


def command_plain(args) -> int:
    sys.path[:0] = [str(ML_ROOT), str(REPO_ROOT)]
    import csv

    from scripts import x3_labse_check as xl

    context = xl.load_context()
    ms = context["ms"]
    searcher = KCSearcher(ms)
    queries = json.loads((REPO_ROOT / "ml" / "data" / "trials" / "name_words_check_queries.json")
                         .read_text(encoding="utf-8"))
    plain_rows = []
    for row in queries:
        if not row["질의"].startswith("설명적 이름"):
            continue
        inputs = {key: row[key] for key in ("name", "goods_codes") if key in row}
        plain_rows.append({"질의": row["질의"], **searcher.run(**inputs)})
    control = xl.capture_control(context, searcher)
    out: dict = {"시각": _now(), "모델": ms.state.model.get("version")}

    def table(runs: list[dict]) -> dict:
        n = len(runs)
        return {"질의": n, "요부_없는_질의": sum(r["요부_없음"] for r in runs),
                "K_검토_권장_이상": round(sum(_at_least_review(r["전체"]) for r in runs) / n, 4),
                "C_검토_권장_이상": round(sum(_at_least_review(r["C"]) for r in runs) / n, 4),
                "C_로_내려간_질의": sum(_at_least_review(r["전체"]) and not _at_least_review(r["C"])
                                   for r in runs),
                "주의로_둔_후보": sum(r["주의로_둔_후보"] for r in runs),
                "그_가운데_이름이_같은_후보": sum(r["그_가운데_이름이_같은_후보"] for r in runs)}

    out["설명적_이름"] = {mode: table([r for r in plain_rows if r["질의"].endswith(mode)])
                       for mode in ("이름만", "이름+업종")}
    out["지어낸_이름_대조군"] = {mode: table([row["방식"][mode] for row in control])
                           for mode, _, _ in xl.MODES}
    # 인용상표·분쟁 쌍 — 이름 A(이 사건 표장)에 요부가 없으면 이름으로 닮은 쌍의 등급을 주의까지
    features = Path(args.features)
    with (features / "pairs_features.csv").open(encoding="utf-8", newline="") as handle:
        by_key = {(r["심판번호"], r.get("쌍키") or ""): r for r in csv.DictReader(handle)}
    goods_by_key = xl.labelled_goods()
    distinct = ms.state.distinct
    pairs = json.loads((Path(args.out) / f"{args.pairs_label}_pairs.json").read_text(
        encoding="utf-8"))

    def plain_a(item: dict) -> bool | None:
        feature = by_key.get((item["심판번호"], item.get("쌍키") or ""))
        if feature is None:
            return None
        name = (feature.get("이름A") or "").strip()
        if not name:
            return None
        goods = goods_by_key.get((item["심판번호"], str(feature.get("상대번호") or "")))
        split = distinct.split_goods_suffix(ms.clean_name(name))
        return not distinct.has_distinctive_part(split, goods or None)

    def c_of(item: dict, plain: bool | None) -> str:
        grade = item["등급"]
        return "주의" if plain and _at_least_review(grade) else grade

    cited = pairs["인용상표"]
    rows = [(item, plain_a(item)) for item in cited]
    plain_cited = [(item, flag) for item, flag in rows if flag]
    out["인용상표"] = {
        "쌍": len(cited), "이름_A_요부_없음": len(plain_cited),
        "그_쌍의_등급_K": dict(Counter(i["등급"] for i, _ in plain_cited)),
        "그_쌍의_등급_C": dict(Counter(c_of(i, f) for i, f in plain_cited)),
        "그_쌍_라벨": dict(Counter(i["라벨"] for i, _ in plain_cited)),
        "검토_권장_이상_K": round(sum(_at_least_review(i["등급"]) for i, _ in rows)
                              / len(rows), 4),
        "검토_권장_이상_C": round(sum(_at_least_review(c_of(i, f)) for i, f in rows)
                              / len(rows), 4),
        "목록": [{"심판번호": i["심판번호"], "이름A": i["이름A"], "이름B": i["이름B"],
                "라벨": i["라벨"], "K": i["등급"], "C": c_of(i, f)} for i, f in plain_cited]}
    disputes = pairs["분쟁_쌍"]
    flagged = [(item, plain_a(item)) for item in disputes]
    k_rows = [dict(item) for item, _ in flagged]
    c_rows = [{**item, "등급": c_of(item, flag)} for item, flag in flagged]
    plain_disputes = [(i, f) for i, f in flagged if f]
    out["분쟁_쌍"] = {
        "쌍": len(disputes), "이름_A_요부_없음": len(plain_disputes),
        "그_가운데_유사": sum(i["유사"] for i, _ in plain_disputes),
        "검토_권장_이상에서_주의로": sum(_at_least_review(i["등급"]) for i, _ in plain_disputes),
        "주의로_내려간_유사": sum(i["유사"] for i, _ in plain_disputes
                            if _at_least_review(i["등급"])),
        "위험_정밀도_K": xl.risk_precision(k_rows, False),
        "위험_정밀도_C": xl.risk_precision(c_rows, False)}
    path = Path(args.out) / "plain_names_kc.json"
    _write(path, out)
    print(json.dumps({k: v for k, v in out.items() if k != "인용상표"}, ensure_ascii=False,
                     indent=1)[:4000])
    print(json.dumps({k: v for k, v in out["인용상표"].items() if k != "목록"}, ensure_ascii=False))
    print(f"→ {path}")
    return 0


CAP_LIMITS = (0.9, 0.8)
CAP_GRADE = "주의"


# C'(설명적 이름의 이름 닮음 상한 — 통합 모델 설계 §7-19, 시험했지만 넣지 않음): 질의 이름에
# 요부가 없고(질의 업종으로 본 낱말 판정이 모두 약함) 그 쌍에서도 질의 쪽에 요부가 없으면, 이름 있는
# 판단의 등급을 주의까지로 — 이름 전체끼리의 호칭(통째 소리)·철자(같은 문자끼리 통째 철자)가
# 기준값 이상이면 그대로. 통째 소리·철자는 유명 상표 확인의 함수를 읽기만 한다. 엔진 쪽 구현(시험한
# 것)은 저장소 밖 패치로 보관(설계 §7-19).
def cprime_similarity(name_a: str, name_b: str) -> float:
    from src import famous_check as fc

    key_a, key_b = fc.text_key(name_a), fc.text_key(name_b)
    if not key_a or not key_b:
        return 0.0
    spelling = (fc.whole_spelling(key_a, key_b)
                if fc.script_label(key_a) == fc.script_label(key_b) else 0.0)
    return max(fc.whole_sound(key_a, key_b), spelling)


def cprime_query_plain(distinct, split_name: str | None, goods) -> bool:
    return bool(split_name) and not distinct.has_distinctive_part(split_name, goods or None)


def cprime_capped(grade: str, *, pair_plain: bool, similarity: float | None, limit: float) -> bool:
    if not pair_plain or similarity is None or similarity >= limit:
        return False
    return GRADES.index(grade) > GRADES.index(CAP_GRADE)


# C''(통합 모델 설계 §7-25 — 시험했지만 넣지 않음, 한계 정리 M-1): C' 와 같은 상한이되 '이름이 거의
# 같음'을 ① 이름 전체·문자 종류별 부분(한글과 영문을 함께 쓴 이름의 한글 부분·영문 부분)의 모든 짝
# 가운데 통째 소리나 같은 문자끼리의 통째 철자가 기준값(0.8) 이상이거나 ② 후보의 붙여 쓴 꼴·통째
# 읽기가 질의의 것을 품음(질의가 짧으면 아님)으로 본다. 엔진 쪽 구현(시험한 것 — 시험 항목
# descriptive_cap)은 저장소 밖 패치로 보관(~/marklens-archive/coef-dec/M1/).
CPP_LIMIT = 0.8


def cpp_parts(key: str) -> tuple[str, ...]:
    """붙여 쓴 꼴의 문자 종류별 부분 — 한글과 영문이 함께 있을 때만 (한글 부분, 영문 부분)."""
    from src import famous_check as fc

    by_script: dict[str, str] = {}
    for piece in fc.split_pieces(key):
        kind = fc._char_class(piece[0])  # noqa: SLF001 — 판정 모듈의 문자 종류(읽기만)
        if kind in ("H", "L"):
            by_script[kind] = by_script.get(kind, "") + piece
    return (by_script["H"], by_script["L"]) if len(by_script) == 2 else ()


def cpp_similarity(name_a: str, name_b: str) -> float:
    """이름 전체와 문자 종류별 부분의 모든 짝 가운데 가장 큰 통째 값(①)."""
    from src import famous_check as fc

    key_a, key_b = fc.text_key(name_a), fc.text_key(name_b)
    if not key_a or not key_b:
        return 0.0
    return max(cprime_similarity(a, b) for a in (key_a, *cpp_parts(key_a))
               for b in (key_b, *cpp_parts(key_b)))


def cpp_contains(query: str, candidate: str) -> bool:
    """후보가 질의 이름을 품는가(②) — 붙여 쓴 꼴이나 통째 읽기로. 짧은 질의는 아님."""
    from src import famous_check as fc

    key_q, key_c = fc.text_key(query), fc.text_key(candidate)
    if not key_q or not key_c or fc.length_class(key_q) == fc.LENGTH_SHORT:
        return False
    if key_q in key_c:
        return True
    readings_c = fc.whole_readings(key_c)
    return any(reading in other for reading in fc.whole_readings(key_q) for other in readings_c)


def cpp_near_same(query: str, candidate: str, limit: float = CPP_LIMIT) -> bool:
    return cpp_similarity(query, candidate) >= limit or cpp_contains(query, candidate)


# C'''(통합 모델 설계 §7-26, 한계 정리 M-1): C'' + ③ — 질의 이름에서 조각이 아닌 낱말
# (x3_pieces.is_piece_token 이 빼는 영어 기능어·숫자·영문 한 글자, 낱말은 X1 정규화의 회사
# 형태·부가어를 빼기 전 낱말)을 뺀 꼴로 ② 품음을 다시 본다. 엔진 쪽(시험 항목 descriptive_cap —
# src.descriptive_cap)과 같은 식을 스크립트 안에도 둔다(넣지 않으면 엔진 쪽을 되돌리므로).
def cppp_piece_form(query: str) -> str:
    from src.axes import x1_phonetic as x1
    from src.axes import x3_pieces

    tokens = x1._normalize_tokens(str(query or ""), frozenset())[0]  # noqa: SLF001
    kept = [token for token in tokens if x3_pieces.is_piece_token(token)]
    if not kept or len(kept) == len(tokens):
        return ""
    return " ".join(kept)


def cppp_near_same(query: str, candidate: str, limit: float = CPP_LIMIT) -> bool:
    if cpp_near_same(query, candidate, limit):
        return True
    stripped = cppp_piece_form(query)
    return bool(stripped) and cpp_contains(stripped, candidate)


def command_cpairs(args) -> int:
    root = Path(args.root).resolve()
    sys.path[:0] = [str(root / "ml"), str(root)]
    import csv

    from src.model import risk_model as rm

    from scripts import named_goods_product as ngp
    from scripts import train_risk_model as tr
    from scripts import train_risk_model_v14 as t4
    from scripts import x3_diagnosis as xd
    from scripts import x3_labse_check as xl
    from scripts import x3_scorer_compare as xs

    features_dir = Path(args.features)
    tr.DEFAULT_FEATURES = features_dir / "pairs_features.csv"
    tr.DEFAULT_EASY = features_dir / "pairs_features_easy.csv"
    context = xl.load_context()
    ms = context["ms"]
    model, distinct = ms.state.model, ms.state.distinct
    goods_by_key = xl.labelled_goods()
    with xs.LABELS.open(encoding="utf-8", newline="") as handle:
        this_goods = {(row["심판번호"], row.get("상표B_번호", "") or ""): frozenset(
            code.strip() for code in (row.get("goods_codes_this") or "").split(";")
            if code.strip()) for row in csv.DictReader(handle)}

    def renamed(row) -> dict:
        features = t4.service_features(row, image_column=t4.RAW_IMAGE)
        features["mark_type"] = "결합-문자요부" if features["x2_whole"] is not None else "문자"
        name_a, name_b = (row.get("이름A") or "").strip(), (row.get("이름B") or "").strip()
        goods = goods_by_key.get((str(row["심판번호"]), str(row.get("상대번호") or "")))
        x3, both = xl.service_x3(ms, name_a, name_b, goods or None, 1)
        return {**features, "x3_d": x3 if both else features.get("x3_d")}

    def parts(features) -> tuple[str, str | None]:
        """엔진과 같은 순서 — 이름 있는 판단(업종 규칙 뒤)의 등급과, 이미지만 판단의 등급."""
        result = rm.risk_score(features, model)
        grade, pattern = result.grade, result.pattern
        if pattern in ngp.SETS and features.get("x4") is not None:
            pair = rm.risk_score({**features, "x4": None}, model)
            grade, _ = ngp.goods_rules(grade, features, model, pattern, pair.grade)
        image = None
        if rm.logo_floor_enabled(model) and features.get("x2_whole") is not None:
            image = rm.risk_score(ngp.ns.nameless_features(float(features["x2_whole"]), None),
                                  model).grade
        return grade, image

    def judged(row) -> dict:
        features = renamed(row)
        named, image = parts(features)
        final = max(named, image, key=rm.GRADES.index) if image else named
        assert final == ngp.engine_grade(features, model), "엔진 식과 다름"
        name_a, name_b = (row.get("이름A") or "").strip(), (row.get("이름B") or "").strip()
        goods_a = this_goods.get((str(row["심판번호"]), str(row.get("상대번호") or "")))
        query_plain = cprime_query_plain(distinct, distinct.split_goods_suffix(
            ms.clean_name(name_a)), goods_a or None)
        pair_plain = features.get("has_distinctive_part_a") is False
        whole = cprime_similarity(name_a, name_b) if query_plain and pair_plain else None
        out = {"이름A": name_a, "이름B": name_b, "K": final, "질의_요부_없음": query_plain,
               "쌍_질의_요부_없음": pair_plain, "통째": None if whole is None else round(whole, 4)}
        for limit in CAP_LIMITS:
            capped = query_plain and cprime_capped(named, pair_plain=pair_plain,
                                                   similarity=whole, limit=limit)
            grade = CAP_GRADE if capped else named
            out[f"C'{limit}"] = max(grade, image, key=rm.GRADES.index) if image else grade
        # C''(통합 모델 설계 §7-25 — 넣지 않음): 이름 전체·문자 종류별 부분의 통째 값이 기준값
        # 이상이거나 후보가 질의를 품으면 거의 같음(위 cpp_*)
        near = (cpp_near_same(name_a, name_b) if query_plain and pair_plain else None)
        out["거의_같음(C'')"] = near
        capped = (query_plain and pair_plain and near is False
                  and GRADES.index(named) > GRADES.index(CAP_GRADE))
        grade = CAP_GRADE if capped else named
        out["C''"] = max(grade, image, key=rm.GRADES.index) if image else grade
        # C'''(§7-26): C'' + 조각이 아닌 낱말을 뺀 질의로 품음(위 cppp_*)
        near3 = (cppp_near_same(name_a, name_b) if query_plain and pair_plain else None)
        out["거의_같음(C''')"] = near3
        capped3 = (query_plain and pair_plain and near3 is False
                   and GRADES.index(named) > GRADES.index(CAP_GRADE))
        grade3 = CAP_GRADE if capped3 else named
        out["C'''"] = max(grade3, image, key=rm.GRADES.index) if image else grade3
        return out

    case_ids = {query.key.split(":")[1] for query in context["A"]}
    rows = t4.load_dataset(tr.DEFAULT_FEATURES, tr.DEFAULT_EASY).rows
    cited = [{"심판번호": str(row.get("심판번호")), "쌍키": row.get("쌍키"),
              "라벨": row.get("최종라벨"), **judged(row)}
             for row in rows if row.get("pair_source") == "trial"
             and str(row.get("심판번호")) in case_ids and tr.has_name(row)]
    data = xd.load_rows()
    base = xd.baseline_mask(data["y"], data["groups"])
    disputes = [{"심판번호": str(row["심판번호"]), "쌍키": row.get("쌍키"),
                 "유사": int(data["y"][i]), "가중": float(data["weight"][i]),
                 "기준용": bool(base[i]), **judged(row)}
                for i, row in enumerate(data["rows"]) if not data["easy"][i] and data["named"][i]]

    def summary(variant: str) -> dict:
        review = sum(r[variant] in ("검토 권장", "위험") for r in cited)
        down = [{k: r[k] for k in ("심판번호", "이름A", "이름B", "라벨", "통째")}
                | {"등급": [r["K"], r[variant]]} for r in cited
                if rm.GRADES.index(r[variant]) < rm.GRADES.index(r["K"])]
        precision = xl.risk_precision([{**r, "등급": r[variant]} for r in disputes], False)
        moved = [r for r in disputes if r[variant] != r["K"]]
        return {"인용상표_검토_권장_이상": [review, len(cited), round(review / len(cited), 4)],
                "인용상표_내려간_쌍": down, "위험_정밀도": precision,
                "분쟁_쌍_바뀐_쌍": len(moved),
                "분쟁_쌍_검토_권장_이상에서_주의로_유사": sum(
                    r["유사"] for r in moved
                    if r["K"] in ("검토 권장", "위험") and r[variant] not in ("검토 권장", "위험"))}

    out = {"시각": _now(), "모델": model.get("version"), "학습_특징": str(features_dir),
           "인용상표": cited, "분쟁_쌍": disputes,
           "요약": {variant: summary(variant) for variant in
                  ("K", *(f"C'{limit}" for limit in CAP_LIMITS), "C''", "C'''")}}
    path = Path(args.out) / f"{args.label}_cpairs.json"
    _write(path, out)
    print(json.dumps({k: {kk: vv for kk, vv in v.items() if kk != "인용상표_내려간_쌍"}
                      for k, v in out["요약"].items()}, ensure_ascii=False, indent=1))
    print(f"→ {path}")
    return 0


def command_pairs(args) -> int:
    root = Path(args.root).resolve()
    sys.path[:0] = [str(root / "ml"), str(root)]
    from scripts import train_risk_model as tr
    from scripts import x3_labse_check as xl

    for module in (tr, xl):
        if not Path(module.__file__).resolve().is_relative_to(root):
            raise RuntimeError(f"{module.__name__} 이 {root} 밖에서 들어왔습니다")
    features = Path(args.features)
    # capture_pairs·x3_diagnosis.load_rows 가 부를 때 이 이름을 읽는다
    tr.DEFAULT_FEATURES = features / "pairs_features.csv"
    tr.DEFAULT_EASY = features / "pairs_features_easy.csv"
    context = xl.load_context()
    ms = context["ms"]
    from backend.src.core import config as service_config

    meta = {"라벨": args.label, "시각": _now(), "모델": ms.state.model.get("version"),
            "관념_방식": getattr(service_config, "X3_SCORER", "(설정 없음)"),
            "관념_하한": service_config.X3_MIN_SCORE,
            "단독_규칙_x3": (ms.state.model.get("standalone_thresholds") or {}).get("x3_d"),
            "학습_특징": str(features)}
    result = xl.capture_pairs(context)
    out = Path(args.out)
    path = out / f"{args.label}_pairs.json"
    stored = out / f"{args.label}_pairs_stored.json"
    if path.exists() and not stored.exists():
        path.rename(stored)
    _write(path, {"meta": meta, **result})
    cited = result["인용상표"]
    high = sum(row["등급"] in ("검토 권장", "위험") for row in cited)
    print(f"인용상표 {len(cited)} 검토 권장 이상 {high} · 분쟁 쌍 {len(result['분쟁_쌍'])}")
    print(f"→ {path}")
    return 0


# 4절(보고만) — 7절 빈틈을 채운 가정. 업종 세트는 식별력 설계 §11 표의 업종(판단), 류는 그 세트의
# 지정상품 류 + 표에 적은 류. 이미 3호 목록에 있는 낱말(apple·bbq)은 류를 합친다.
COMMON_GAPS: dict[str, tuple[tuple[str, ...], tuple[int, ...], str, bool]] = {
    # 낱말: (업종 세트, 더 넣을 류, 3호 종류, 절대)
    "apple": (("cafe", "bakery", "health_food", "cosmetics"), (31,), "원재료", False),
    "애플": (("cafe", "bakery", "health_food", "cosmetics"), (31,), "원재료", False),
    "당근": (("cafe", "bakery", "health_food", "korean_restaurant"), (31,), "원재료", False),
    "olive": (("chicken", "pizza", "cosmetics", "korean_restaurant"), (29, 31), "원재료", False),
    "cola": (("cafe", "pizza", "chicken", "convenience"), (32,), "보통명칭", False),
    "카카오": (("cafe", "bakery", "health_food", "convenience"), (30,), "원재료", False),
    "bbq": (("chicken", "korean_restaurant", "pub", "pizza"), (), "용도", False),
    "자라": (("korean_restaurant", "pet"), (), "원재료", False),
    "메가": (("cafe", "pizza", "convenience", "fitness"), (), "수량", False),
    "현대": (("interior", "clothing", "realty", "academy"), (), "성질", False),
    "hyundai": (("interior", "clothing", "realty", "academy"), (), "성질", False),
    "eleven": (("convenience",), (), "수량", False),
    "toss": (("fitness", "korean_restaurant"), (), "성질", False),
    "토스": (("fitness", "korean_restaurant"), (), "성질", False),
    "compose": (("creator",), (), "용도", False),
    "amazon": ((), (), "지명", True),  # 현저한 지리적 명칭(4호 — 업종 불문)을 절대어로
    "아마존": ((), (), "지명", True),
}
GAP_CASES = ("transliteration", "common")
# 자동 음역(X1 의 규칙 읽기) 가운데 사전에는 있지만 틀렸거나 애매한 것 — 이 세션의 판단(사람 확인
# 필요).
# 사전에 없는 음역·읽기가 여럿인 것은 자동으로 표시한다(gap_plan).
MANUAL_TRANSLITERATION_FLAGS = {
    "baby": "표준 표기는 베이비 — 바비는 다른 말(인형 이름)",
    "berry": "표준 표기는 베리 — 버리는 다른 말('버리다')",
    "cherry": "표준 표기는 체리 — 처리는 다른 말(處理)",
    "real": "흔한 표기는 리얼 — 릴은 다른 말(낚시 릴)",
    "soap": "흔한 표기는 솝·비누 — 소프는 드묾",
    "sport": "흔한 표기는 스포츠 — 스포트는 드묾",
    "pharma": "흔한 표기는 파마(=perm 과 겹침)·팜 — 다른 말과 겹침",
    "bean": "빈 — 다른 말('비다'·貧)과 겹침",
    "beer": "비어 — 다른 말('비다')과 겹침",
    "meal": "밀 — 다른 말(곡물 밀)과 겹침",
    "lock": "록 — 다른 말(rock 음악)과 겹침",
    "pork": "포크 — 다른 말(fork·folk)과 겹침",
    "foot": "풋 — 다른 말(접두어 '풋-')과 겹침",
    "heal": "힐 — 다른 말(heel)과 겹침",
    "ball": "볼 — 다른 말(뺨 '볼')과 겹침",
    "body": "흔한 표기는 바디 — 보디는 표준 외래어 표기지만 덜 씀(애매)",
}


def gap_plan(case: str) -> dict:
    """그 경우에 더할 3호 항목과 1호 명칭 — {"3호": {낱말: {...}}, "1호": {음역: 영문 낱말}}."""
    from src.axes import distinctiveness as dx
    from src.axes import goods_map as gm
    from src.axes import x3_semantic as x3
    from src.axes.x1_phonetic import pronunciation_candidates
    terms = dx.read_descriptive_terms()
    names = dx.load_distinctiveness(with_goods=True).goods_names
    out: dict = {"경우": case, "3호": {}, "1호": {}, "음역_표시": []}
    if case == "transliteration":
        # 지난 세션 7절과 같은 빈틈(228 — 음역이 목록에 글자 그대로도, 호칭 ≥ 0.9 로도 없음)
        _, gaps, _ = transliteration_gaps(names, terms)
        for gap in gaps:
            token = gap["낱말"]
            readings = list(dict.fromkeys(r for r in pronunciation_candidates(token) if r))
            for reading in readings:
                flags = []
                if x3.token_zipf(reading) == 0.0:  # MeCab 없이 빈도표에서 통째로 찾음
                    flags.append("한국어 사전(wordfreq)에 없음 — 틀렸거나 드문 표기")
                if len(readings) > 1:
                    flags.append("읽기 여럿 — 애매")
                if token in MANUAL_TRANSLITERATION_FLAGS:
                    flags.append("사람 확인(이 세션 판단): " + MANUAL_TRANSLITERATION_FLAGS[token])
                out["음역_표시"].append({"낱말": token, "음역": reading, "표시": flags})
                if token in terms:
                    term = terms[token]
                    out["3호"][reading] = {"kind": term.kind, "absolute": term.absolute,
                                          "classes": None if term.classes is None
                                          else sorted(term.classes), "원래": token}
                if token in names:
                    out["1호"][reading] = token
    elif case == "common":
        table = gm.load_goods_map()
        presets = gm.load_business_presets(table)
        for word, (preset_ids, extra, kind, absolute) in COMMON_GAPS.items():
            classes = set(extra)
            for preset_id in preset_ids:
                classes |= {good.nice_class for good in presets.get(preset_id).goods}
            old = terms.get(word)
            if old is not None and old.classes is not None:
                classes |= set(old.classes)
            out["3호"][word] = {"kind": old.kind if old else kind, "absolute": absolute,
                               "classes": None if absolute else sorted(classes),
                               "원래": "있음(류 합침)" if old else "새로"}
    else:
        raise ValueError(f"모르는 경우: {case}")
    return out


def apply_gaps(case: str) -> dict:
    """메모리의 3호 목록(DESCRIPTIVE_TERMS)과 1호 명칭 색인(goods_index)을 그 경우대로 고친다 —
    파일은 그대로. 식별력 모델을 만들기(적재) 전에 불러야 1호가 반영된다."""
    from src.axes import distinctiveness as dx

    plan = gap_plan(case)
    for word, item in plan["3호"].items():
        dx.DESCRIPTIVE_TERMS[word] = dx.DescriptiveTerm(
            item["kind"], bool(item["absolute"]),
            None if item["classes"] is None else frozenset(item["classes"]),
            f"4절 가정 — {item['원래']}", True)
    if plan["1호"]:
        original = dx.goods_index

        def patched(goods_map):
            names, classes = original(goods_map)
            names = dict(names)
            for reading, token in plan["1호"].items():
                names.setdefault(reading, names[token])
            return names, classes

        dx.goods_index = patched
    dx._load_cached.cache_clear()  # noqa: SLF001 — 고친 목록으로 다시 적재
    return plan


def command_gaps(args) -> int:
    sys.path[:0] = [str(ML_ROOT), str(REPO_ROOT)]
    if args.action == "plan":
        out = {case: gap_plan(case) for case in GAP_CASES}
        flags = out["transliteration"]["음역_표시"]
        out["요약"] = {
            "음역_3호_더함": len(out["transliteration"]["3호"]),
            "음역_1호_더함": len(out["transliteration"]["1호"]),
            "음역_낱말": len({f["낱말"] for f in flags}),
            "사전에_없는_음역": sum(any("사전" in t for t in f["표시"]) for f in flags),
            "읽기_여럿": sum(any("여럿" in t for t in f["표시"]) for f in flags),
            "사람_확인_표시": sum(any("사람 확인" in t for t in f["표시"]) for f in flags),
            "표시_없는_음역": sum(not f["표시"] for f in flags),
            "보통_낱말_더함": len(out["common"]["3호"])}
        path = Path(args.out) / "gaps_plan.json"
        _write(path, out)
        print(json.dumps(out["요약"], ensure_ascii=False))
        print(f"→ {path}")
        return 0
    if args.action == "db":
        from src.axes import distinctiveness as dx
        from src.axes.pair_axes import clean_name

        metadata = json.loads((REPO_ROOT / "ml" / "data" / "kipris_metadata.json").read_text(
            encoding="utf-8"))
        records = metadata.get("trademarks", metadata)
        records = list(records.values()) if isinstance(records, dict) else list(records)

        def judged(distinct) -> dict:
            out = {}
            for record in records:
                name = str(record.get("상표한글명") or record.get("상표영문명") or "").strip()
                if not name:
                    continue
                goods = [c for c in (record.get("유사군") or []) if c]
                split = distinct.split_goods_suffix(clean_name(name))
                out[str(record.get("출원번호"))] = (
                    name, [(j.token, j.score < distinct.theta) for j in distinct.judge_name(
                        split, goods)], distinct.has_distinctive_part(split, goods))
            return out

        base = judged(dx.load_distinctiveness(famous_no_split=True))
        apply_gaps(args.case)
        after = judged(dx.load_distinctiveness(famous_no_split=True))
        changed = [(k, base[k][0]) for k in base if base[k][1] != after[k][1]]
        part = [(k, base[k][0], base[k][2], after[k][2]) for k in base if base[k][2] != after[k][2]]
        out = {"경우": args.case, "DB_이름": len(base), "판정이_바뀐_이름": len(changed),
               "요부_유무가_바뀐_이름": len(part), "예": changed[:30], "요부_예": part[:30]}
        path = Path(args.out) / f"gaps_db_{args.case}.json"
        _write(path, out)
        print(json.dumps({k: v for k, v in out.items() if not k.endswith("예")},
                         ensure_ascii=False))
        print(f"→ {path}")
        return 0
    raise ValueError(args.action)


def command_gaps_run(args) -> int:
    """메모리의 1호·3호 목록을 그 경우대로 고친 채 다른 스크립트를 그대로 돌린다(파일은 그대로)."""
    import runpy

    sys.path[:0] = [str(ML_ROOT), str(REPO_ROOT)]
    apply_gaps(args.case)
    script = Path(args.script).resolve()
    rest = list(args.rest)
    if rest[:1] == ["--"]:
        rest = rest[1:]
    sys.argv = [str(script), *rest]
    runpy.run_path(str(script), run_name="__main__")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = parser.add_subparsers(dest="command", required=True)
    expect = sub.add_parser("expect")
    expect.add_argument("--root", default=str(REPO_ROOT))
    expect.add_argument("--label", required=True)
    expect.add_argument("--out", default=str(ARCHIVE))
    words = sub.add_parser("words")
    words.add_argument("--out", default=str(ARCHIVE))
    plain = sub.add_parser("plain")
    plain.add_argument("--features", required=True)
    plain.add_argument("--pairs-label", required=True)
    plain.add_argument("--out", default=str(ARCHIVE))
    gaps = sub.add_parser("gaps")
    gaps.add_argument("action", choices=("plan", "db"))
    gaps.add_argument("--case", choices=GAP_CASES)
    gaps.add_argument("--out", default=str(ARCHIVE))
    gaps_run = sub.add_parser("gaps-run")  # 고친 목록으로 다른 스크립트를 — 인자는 -- 뒤에
    gaps_run.add_argument("--case", required=True, choices=GAP_CASES)
    gaps_run.add_argument("--script", required=True)
    gaps_run.add_argument("rest", nargs=argparse.REMAINDER)
    cpairs = sub.add_parser("cpairs")
    cpairs.add_argument("--features", required=True)
    cpairs.add_argument("--label", required=True)
    cpairs.add_argument("--root", default=str(REPO_ROOT))
    cpairs.add_argument("--out", default=str(ARCHIVE))
    pairs = sub.add_parser("pairs")
    pairs.add_argument("--features", required=True)
    pairs.add_argument("--root", default=str(REPO_ROOT))
    pairs.add_argument("--label", required=True)
    pairs.add_argument("--out", default=str(ARCHIVE))
    args = parser.parse_args(argv)
    return {"expect": command_expect, "words": command_words, "pairs": command_pairs,
            "plain": command_plain, "cpairs": command_cpairs,
            "gaps": command_gaps, "gaps-run": command_gaps_run}[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
