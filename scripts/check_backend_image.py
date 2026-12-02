"""Offline, non-root image smoke: real OCR weights and public canonical assets.

Run inside the built backend image with --network none. This does not start the
API, load a private trademark dataset, or initialize CLIP/sentence transformers.
"""

from __future__ import annotations

import gc
import os
import sys
from pathlib import Path

import easyocr
import numpy as np
import torch
from easyocr.config import detection_models, recognition_models
from easyocr.utils import calculate_md5
from PIL import Image, ImageDraw, ImageFont


def check_shared_assets() -> None:
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / "ml"))
    from src import famous_runtime, name_words, rules
    from src.axes import goods_map, x3_pieces
    from src.axes import x3_semantic as x3
    from src.axes.distinctiveness import load_distinctiveness
    from src.axes.pair_axes import compare_name, x1_variants
    from src.model.risk_model import (
        V147_MODEL_PATH,
        V148_MODEL_PATH,
        V149_MODEL_PATH,
        V1410_MODEL_PATH,
        V1411_MODEL_PATH,
        V1414_MODEL_PATH,
        famous_check_config,
        load_model,
        resolve_model_path,
        risk_score,
    )
    from src.photo_mark import load_direction

    for relative in (
        "model/risk_model_v1.json",
        "model/risk_model_v1.4.json",  # v1.4.1 의 원본(2026-11-20–22 서비스 기본)
        "model/risk_model_v1.4.1.json",  # v1.4.2 의 원본(2026-11-23 서비스 기본)
        "model/risk_model_v1.4.2.json",  # v1.4.3 의 원본(2026-11-23 서비스 기본 — logo_floor)
        "model/risk_model_v1.4.3.json",  # v1.4.5 의 원본(2026-11-23 서비스 기본 — weak_run 2)
        "model/risk_model_v1.4.5.json",  # v1.4.6 의 원본(2026-11-24 — 이미지+업종 곱하기 항)
        "model/risk_model_v1.4.6.json",  # v1.4.7 의 원본(2026-11-24 — 업종 상한 goods_cap)
        "model/risk_model_v1.4.7.json",  # 관념 점수 되돌리기(minilm)의 모델 — 유명 상표 확인 표시
        "model/risk_model_v1.4.8.json",  # 유명 예외 낱말 되돌리기(legacy)의 모델 — 관념 0.8665
        "model/risk_model_v1.4.9.json",  # 엔진 규칙 되돌리기(MARKLENS_RULES=v1.4.9)의 모델
        "model/risk_model_v1.4.10.json",  # 엔진 규칙 되돌리기(MARKLENS_RULES=v1.4.10)의 모델
        "model/risk_model_v1.4.11.json",  # 엔진 규칙 되돌리기(MARKLENS_RULES=v1.4.11)의 모델
        "model/risk_model_v1.4.12.json",  # 엔진 규칙 되돌리기(MARKLENS_RULES=v1.4.12)의 모델
        "model/risk_model_v1.4.13.json",  # 엔진 규칙 되돌리기(MARKLENS_RULES=v1.4.13)의 모델
        "model/risk_model_v1.4.14.json",  # 관념 단독 0.8665 되돌리기(MARKLENS_RISK_MODEL)의 모델
        "model/risk_model_v1.4.15.json",  # 엔진 규칙 되돌리기(MARKLENS_RULES=v1.4.14)의 모델
        "model/risk_model_v1.4.16.json",  # 서비스 기본 모델(2026-12-02 — 엔진 규칙 v1.4.16)
        "model/photo_direction_v1.json",  # 사진 질의 판정
        "distinctiveness/token_stats.json",
        "distinctiveness/descriptive_terms.json",
        "distinctiveness/weak_token_overrides.json",
        "goods_map/goods_map.json.gz",
        "famous_brands.txt",  # 옛 유명 예외 낱말(되돌리기 legacy)
        "distinctiveness/famous_tokens.json",  # 유명 예외 낱말(v1.4.9 — 등록부 기준)
        # 보통 낱말인 유명 낱말의 3호(엔진 규칙 v1.4.11 famous_common_terms)
        "distinctiveness/descriptive_terms_added.json",
    ):
        path = root / "shared" / relative
        assert path.is_file() and path.stat().st_size > 0, f"Missing shared asset: {relative}"
    # 유명 상표 확인이 런타임에 읽는 파일(ml/src/famous_runtime.RUNTIME_FILES) — 이미지에
    # 있어야 한다
    for relative in famous_runtime.RUNTIME_FILES:
        path = root / relative
        assert path.is_file() and path.stat().st_size > 0, (
            f"Missing famous-check file: {relative}")
    model = load_model()
    # 명시 값 — 기본 모델을 바꿀 때 이 검사도 의식적으로 같이 고치게 하는 가드
    assert model["version"] == "risk_model_v1.4.16", model["version"]
    assert model["meta"]["rules"]["rules"] == "v1.4.16"  # 엔진 규칙의 판(src.rules)
    assert model["meta"]["rules"]["items"] == list(rules.ITEMS)
    assert resolve_model_path(rules="v1.4.11") == V1411_MODEL_PATH
    assert resolve_model_path(rules="v1.4.10") == V1410_MODEL_PATH
    assert resolve_model_path(rules="v1.4.9") == V149_MODEL_PATH
    # 관념 점수 v1.4.8(LaBSE + 이름 조각 비교) — 단독 규칙 기준값, 기준선 고정값, 되돌리기 설정의
    # 모델.
    # LaBSE 가중치는 이미지에 없다(첫 실행 때 HuggingFace 캐시로 — 약 1.9GB)
    # v1.4.15(2026-12-02, 통합 모델 설계 §7-25): 관념 단독 기준 0.8665 → 0.831(새 무관한 사전어
    # 1,113 의 1% 문턱) — 되돌리기 v1.4.14 JSON 은 0.8665
    assert model["standalone_thresholds"]["x3_d"] == 0.831
    assert load_model(V1414_MODEL_PATH)["standalone_thresholds"]["x3_d"] == 0.8665
    assert x3.BASELINES[x3_pieces.MODEL] == 0.1753 and x3_pieces.MODEL == x3.LABSE_MODEL
    assert resolve_model_path(x3_scorer="minilm", famous_tokens="legacy") == V147_MODEL_PATH
    assert resolve_model_path(famous_tokens="legacy") == V148_MODEL_PATH
    assert load_model(V147_MODEL_PATH)["standalone_thresholds"]["x3_d"] == 0.7707
    # 유명 상표 확인 — 계수 JSON 의 표시가 켜져 있고 확정 파일의 해시를 가리킨다
    assert model["famous_check"]["enabled"] is True
    assert model["famous_check"]["confirmed_sha256"] == famous_runtime.file_sha256(
        famous_runtime.CONFIRMED_PATH)
    # 업종 상한 — 업종이 다르면 업종 없는 짝 판단의 등급 이하(엔진 규칙, 계수는 v1.4.5 그대로)
    assert model["goods_cap"]["enabled"] is True
    assert model["logo_floor"]["enabled"] is True  # 이름 있는 이미지 질의의 이미지만 판단 비교
    assert model["weak_run"]["version"] == 2  # 약한 토큰열은 두 이름 모두에서 붙어 있는 구간만
    # 이름 없는 이미지+업종 집합 — 로고 유사도 × 업종 겹침 곱하기 항, 업종이 안 겹치면 이미지만 이하
    goods = model["nameless_patterns"]["x2_whole+x4"]
    assert "x2_whole×x4" in goods["features"], goods["features"]
    assert goods["goods_rule"] == "no_raise_without_overlap"
    for x2 in (0.5, 1.0):
        figure = {"x2_whole": x2, "mark_type": "도형"}
        assert risk_score({**figure, "x4": 1.0}, model).pattern == "noname:x2_whole+x4"
        alone = risk_score(figure, model).prob
        assert risk_score({**figure, "x4": 0.0}, model).prob <= alone + 1e-9
    assert 0 <= risk_score({}, model).prob <= 1
    # 이름 없는 이미지 질의는 v1.4(= v1.4.1)의 이름 없는 계수 집합으로 채점된다
    assert risk_score({"x2_whole": 1.0, "mark_type": "도형"}, model).pattern == "noname:x2_whole"
    direction, _ = load_direction()
    assert direction.shape == (512,)
    distinct = load_distinctiveness()
    assert distinct.stats and distinct.goods_names and distinct.famous
    # 유명 예외 낱말 — 등록부 기준 목록(영문·국문 표기가 함께)과 겹침 규칙의 업종
    assert {"starbucks", "스타벅스", "파리바게뜨"} <= distinct.famous and distinct.famous_industries
    famous_reason = ("유명 브랜드",)
    assert distinct.judge("starbucks").reasons == famous_reason
    assert distinct.judge("스타벅스").reasons == famous_reason
    assert distinct.token_score("커피", {"G0301"}) == 0.0
    # 엔진 규칙 v1.4.10 — 엔진의 채점은 유명 예외 낱말을 상품 접미어 분리로 쪼개지 않는다(기본
    # 적재·유명 상표 확인에 넘기는 모델은 예전처럼 나눈다)
    engine_distinct = load_distinctiveness(engine=True)
    assert engine_distinct.split_goods_suffix("투썸플레이스") == "투썸플레이스"
    assert distinct.split_goods_suffix("투썸플레이스") == "투썸플 레이스"
    assert engine_distinct.without_no_split().split_goods_suffix("투썸플레이스") == "투썸플 레이스"
    # 엔진 규칙 v1.4.11·v1.4.12·v1.4.13 — 식별력 항목은 엔진 모델에만(추가 3호 목록·판매업 명칭·
    # 유명 표기 조각·음식 제공 서비스·종합 판매업·붙여 쓴 회사 형태·업종의 판매업·기능어 les;
    # 관념 상한 x3_same_weak_cap 은 식별력 모델 밖)
    assert engine_distinct.engine_items == frozenset(
        rules.ITEMS_V1411 + rules.ITEMS_V1412
        + ("company_form_split", "general_retail_specific", "famous_function_word"))
    assert engine_distinct.split_goods_suffix("마크렌즈주식회사") == "마크렌즈 주식회사"
    assert distinct.split_goods_suffix("마크렌즈주식회사") == "마크렌즈주식회사"
    assert engine_distinct.judge("les").reasons == ("영문 기능어",)
    assert engine_distinct.general_retail == frozenset({"S2090"})
    assert distinct.engine_items == frozenset() and engine_distinct.added_terms
    assert engine_distinct.judge("주식회사").reasons == ("회사 형태",)
    assert engine_distinct.pair_names("떡볶이 독도", "엽기떡볶이")[1] == "엽기 떡볶이"
    # 엔진 규칙 v1.4.14 — 비교용 이름(닮은 글자·음절마다 띄운 이름)·X1 변형(가운데 포함·어순)
    assert compare_name("ST" + chr(0x0410) + "RBUCKS") == "STARBUCKS"
    assert compare_name("블 루 커 피") == "블루커피"
    assert x1_variants() == frozenset({"inner_contain", "swapped_order"})
    # 엔진 규칙 v1.4.16(설계 §7-26) — 설명적 이름의 이름 닮음 상한 C'''(이름이 거의 같은가)
    from src import descriptive_cap

    assert rules.enabled("descriptive_cap")
    assert descriptive_cap.near_same("Pet in garden", "펫가든")
    assert not descriptive_cap.near_same("맛있는 커피", "블루커피")
    # 유명 상표 확인 — 서버 기동과 같은 적재(확정 파일·등록부·대표 로고 구분의 해시 대조, 업종 표)가
    # 이미지 안의 파일만으로 되고, 이름 판정이 돈다(로고는 DB 가 있어야 하므로 여기서는 보지 않는다)
    table = goods_map.load_goods_map()
    runtime = famous_runtime.load_runtime(
        famous_check_config(model), dist=distinct, goods_map=table,
        presets=goods_map.load_business_presets(table))
    assert runtime.brand_count > 0 and runtime.thresholds.weak_mode == "W2"
    strong = famous_runtime.check(runtime, name="스타벅스")
    assert strong.matches[0].brand == "스타벅스" and strong.floor == "위험", strong.matches
    assert famous_runtime.check(runtime, name="블루커피").matches == ()
    cafe = sorted({code for good in goods_map.load_business_presets(table).get("cafe").goods
                   for code in good.similarity_codes})
    assert famous_runtime.check(runtime, name="스타벅수", goods=cafe).classes_basis == (
        "업종 세트(cafe)")
    # 설명적 이름 안내(계약 v2 §2-7) — 낱말별 식별력을 응답 꼴로 옮기는 모듈이 이미지에 있고, 실제
    # 식별력 자산으로 카페 업종의 "맛있는 커피 전문점" 이 모두 설명하는 말로 나온다
    words = name_words.describe(distinct.judge_name("맛있는 커피 전문점", cafe))
    assert words.generic == name_words.GENERIC_ALL, words
    assert [word.category for word in words.words] == ["성질·품질", "상품 이름", "성질·품질"]
    print("Canonical risk/distinctiveness/goods/famous assets loaded", flush=True)


def check_offline_ocr() -> None:
    model_dir = Path(os.environ["EASYOCR_MODULE_PATH"])
    assert model_dir == Path("/models/easyocr"), "Unexpected OCR model directory"
    models = (
        detection_models["craft"],
        recognition_models["gen2"]["korean_g2"],
        recognition_models["gen2"]["english_g2"],
    )
    for model in models:
        path = model_dir / model["filename"]
        assert path.is_file(), f"Missing OCR weight: {path.name}"
        assert path.stat().st_uid == os.getuid(), (
            f"OCR weight not owned by runtime user: {path.name}"
        )
        assert calculate_md5(str(path)) == model["md5sum"], f"Bad OCR checksum: {path.name}"

    # Pillow's packaged font needs no extra system fonts or private image asset.
    image = Image.new("RGB", (720, 180), "white")
    ImageDraw.Draw(image).text(
        (30, 50), "MARKLENS 2026", fill="black", font=ImageFont.load_default(size=48)
    )
    pixels = np.asarray(image)
    torch.set_num_threads(2)
    for languages, recognizer in ((["ko", "en"], "korean_g2"), (["en"], "english_g2")):
        reader = easyocr.Reader(
            languages,
            gpu=False,
            detect_network="craft",
            recog_network=recognizer,
            model_storage_directory=str(model_dir),
            download_enabled=False,
            verbose=False,
        )
        assert reader.device == "cpu"
        result = reader.readtext(pixels, detail=1, workers=0, canvas_size=768)
        assert isinstance(result, list)
        # Recognition content is deliberately not a smoke-test accuracy gate.
        print(f"Offline {recognizer} readtext completed: {len(result)} regions", flush=True)
        del reader
        gc.collect()


def main() -> None:
    assert os.getuid() == 10001, "Image smoke must run as the non-root service user"
    assert not os.environ.get("MARKLENS_FAKE_ML"), "Smoke must use real OCR"
    check_shared_assets()
    check_offline_ocr()
    print("Backend image offline smoke passed", flush=True)


if __name__ == "__main__":
    main()
