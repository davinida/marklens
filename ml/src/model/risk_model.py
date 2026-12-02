"""통합 모델 런타임(v1 → v1.1 → v1.2 → v1.3 → v1.4) — 4축 점수(X1 호칭·X2 외관·X3 관념·X4 상품)를
출처
혼동 위험도 p(0~1)·등급·기여도·도형 주의 표시로 합치는 순수 함수. 설계는
docs/MarkLens_통합모델_설계.md §3·§4-3·§7·§7-1·§7-2·§7-3.

계수는 JSON(`shared/model/risk_model_v1.json`, 학습 스크립트 `ml/scripts/train_risk_model.py` 가
쓴다)에서 읽는다 — 입력 정의·계수·절편·등급 임계값·단독 임계값·학습 메타. 픽클 없음, numpy 없음.
서비스 연결은 backend/src/core/multi_search.py(2026-10-24).

    risk_score({"x1_d": 0.95, "x2_text_d": 0.8, "x2_whole": 0.6, "x3_d": None, "x4": 1.0,
                "has_meaning_both": False, "has_distinctive_part_a": True,
                "has_distinctive_part_b": True, "mark_type": "문자"})
    → RiskResult(prob, grade, contributions, figure_caveat, pattern)   # 기여도 합 = 로짓

입력 규약(§4-3): 축 점수가 None 이면 결측. X3 는 `has_meaning_both` 가 False 면 게이트 꺼짐 =
결측. 상표 유형은 문자·도형·결합-문자요부·결합-도형요부, 그 밖(미상·결합)은 문자. 교호작용
x1_d×문자계(문자·결합-문자요부)·x2_whole×도형계(도형·결합-도형요부). v1.1 계수 JSON(§7-1)은 유형
주효과·miss_x1·miss_x2text 를 쓰지 않고(유형은 교호작용으로만), `monotone` 이 있으면 적재 때 단조
제약(유사도 축 본체 ≥ 0, 본체 + 교호작용 ≥ 0)을 검증한다. 단독 임계값 `standalone_thresholds`
(정밀도 ≥ 0.7 지점)는 축 하나가 τ 이상이면 등급 하한을 "검토 권장"으로. v1.2(§7-2): 요부 플래그는
`any_no_distinctive`(한쪽이라도 요부 없음) 하나와 교호작용 x1_d×any_no_distinctive(2000후2453 —
요부 없는 쌍은 호칭을 덜 믿음), 도형계(도형·결합-도형요부) 입력에는 `figure_caveat` True(검증
데이터 부족 — 참고용)와 `figure_rule`(x2_whole ≥ 0.9 면 등급 하한 검토 권장, 미검증 제품 규칙)을
적용한다.

v1.3(§7-3) — 결측 패턴별 계수 집합: ≤ v1.2.1 은 결측 축을 "값 0 + 결측 지시변수(miss_*) 1" 로
넣었는데, 지시변수 계수(+0.50·+0.31·+0.28)가 실제 축 기여보다 커서 입력을 더 주면 위험도가
내려갔다. v1.3 JSON 은 `pattern_axes`(결측 패턴을 가르는 축, 기본 x2_whole·x4)의 관측 조합마다
계수 집합 `patterns[키]`(features·coefficients·intercept)를 두고, `risk_score` 가 입력에 따라 하나를
고른다(관측된 축만 입력에 있고 지시변수는 없다; X3 게이트 결측은 값 0). 키는 pattern_axes 순서로
관측된 축 이름을 "+" 로 이은 것, 하나도 없으면 "base". 최상위 features·coefficients·intercept 는
`reference_pattern`(모든 축 관측)의 것을 그대로 두어(기준 절편) 옛 코드도 읽을 수 있고, 기여도의
`miss_pattern` = 패턴 절편 − 기준 절편(결측 때문에 생긴 로짓 보정; 엔진은 missing_adjustment 로
묶는다). `coupling`(결합 제약)이 있으면 적재 때 "축 하나를 하한값(`floors`, 현실 분포 비유사 쌍
평균)으로 더 관측해도 로짓이 내려가지 않음"을 설계 항 상자의 모든 꼭짓점에서 검증한다 — 입력을
더 주면 p 가 내려가지 않는다는 보장(`coupling_violations`).

v1.4(§7-4) — 이름 없는 입력의 계수 집합: v1.3 은 이름(호칭·철자) 축이 없는 입력도 이름 있는
패턴에 이름 항 0 을 넣어 계산했다. v1.4 JSON 은 `nameless_patterns`(키는 `patterns` 와 같은 패턴 키,
이미지가 관측된 것만 — 이미지만 `x2_whole` / 이미지+상품 `x2_whole+x4`)를 더 두고, x1_d·x2_text_d
가 둘 다 결측인 입력에 그 패턴 키가 있으면 그 집합을 쓴다(`RiskResult.pattern` 은 "noname:" + 키;
입력 항은 이미지·상품 항뿐). 이름도 이미지도 없는 입력(상품만 등)은 종전대로 `patterns` 의 집합에
이름 항 0. 결합 제약은 이름 쪽으로도 넓혀 적재 때 검증한다 — 이름 없는 패턴 안에서 축 하나를 더
관측하는 것(하한 이상이면 로짓 비감소)과 이름을 더 관측하는 것. 이름 쪽 제약은 JSON 이 가진 키로
정해진다: `coupling.same_name`(2차 시도 — 이름 없는 입력에 후보와 **같은 이름**(호칭·철자 1.0)을
더했을 때의 이름 있는 패턴 로짓 ≥ 이름 없는 패턴 로짓; 더한 뒤의 유형은 서비스 규칙대로 문자계
`type_with_name`, 요부 유무 양쪽, 이미지·상품 값의 모든 꼭짓점) 또는 `coupling.name_floors`(1차
시도 — 이름을 쉬운 음성 평균 이상으로 더 관측하면 비감소; 채택되지 않은 형식이고 그 학습 스크립트의
재현용으로만 남긴다). `nameless_patterns` 가 없는 JSON(≤ v1.3)의 계산은 달라지지 않는다.

서비스 기본 모델(2026-12-02, §7-26): DEFAULT_MODEL_PATH = `shared/model/risk_model_v1.4.16.json`
(MODEL_VERSION risk_model_v1.4.16) — v1.4.15 에서 판 이름과 설명(meta.rules)만 다르다: 엔진 규칙의
판 v1.4.16(src.rules — v1.4.14 의 항목 + 설명적 이름의 이름 닮음 상한 C''' descriptive_cap).
되돌리기 MARKLENS_RULES=v1.4.14 는 v1.4.15(RULES_MODEL_PATHS).
v1.4.15(`risk_model_v1.4.15.json`, V1415_MODEL_PATH — §7-25)는 v1.4.14 에서 판 이름·관념 단독 기준
(standalone_thresholds.x3_d 0.8665 → 0.831 — 새 무관한 사전어 1,113 의 1% 문턱)·그 설명
(standalone_reason.x3_d·meta.x3_standalone)만 다르다. 엔진 규칙은 v1.4.14 그대로(MARKLENS_RULES 를
비우거나 v1.4.14 면 이 판). 되돌리기 MARKLENS_RISK_MODEL=shared/model/risk_model_v1.4.14.json.
v1.4.14(`risk_model_v1.4.14.json`, V1414_MODEL_PATH — §7-24)는 v1.4.13 에서 판 이름과 설명
(meta.rules)만 다르다: 엔진 규칙의
판 v1.4.14(src.rules — v1.4.13 의 항목 + 닮은 글자·음절마다 띄운 이름·X1 가운데 포함·X1 어순이 바뀐
결합·회사 형태를 뗀 이름을 후보 풀과 유명 상표 확인에도). 되돌리기 MARKLENS_RULES=v1.4.13(v1.4.13 —
§7-23: v1.4.12 의 항목 + 붙여 쓴 회사 형태·종합 판매업·같은 약한 낱말의 관념 상한·기능어 les). 그 밖
MARKLENS_RULES=v1.4.12 는 v1.4.12, v1.4.11 은 v1.4.11, v1.4.10 은 v1.4.10, v1.4.9 는 v1.4.9.
v1.4.11(`risk_model_v1.4.11.json`, V1411_MODEL_PATH — §7-20)은 v1.4.10 에서 판 이름과 설명만 다르다:
엔진 규칙의 판 v1.4.11(src.rules — v1.4.10 의 항목 + 식별력 판정의 정리 다섯)인 판이다.
되돌리기 MARKLENS_RULES=v1.4.10 은 v1.4.10, v1.4.9 는 v1.4.9(resolve_model_path).
v1.4.10(`risk_model_v1.4.10.json`, V1410_MODEL_PATH — §7-18)은 v1.4.9 에서 판 이름과 설명
(meta.rules)만 다르다: 엔진 규칙의 판
v1.4.10(src.rules — 짧은 낱말 철자·영문명 관념 캐시·유명 표기 접미어 분리)인 판이다. 되돌리기
MARKLENS_RULES=v1.4.9 는 v1.4.9(resolve_model_path).
v1.4.9(`risk_model_v1.4.9.json`, V149_MODEL_PATH — §7-17)는 v1.4.8 에서 판 이름과 설명
(meta.famous_tokens)만 다르다: 식별력
판정의 유명 브랜드 예외 낱말이 유명 상표 등록부의 표기로 다시 만든 목록(src.axes.distinctiveness 의
famous_tokens.json·겹침 규칙)인 판이다. 되돌리기 MARKLENS_FAMOUS_TOKENS=legacy 는 v1.4.8, 관념 점수
되돌리기 MARKLENS_X3_SCORER=minilm 까지 함께 켜면 v1.4.7(resolve_model_path).
v1.4.8(`risk_model_v1.4.8.json`, V148_MODEL_PATH — 2026-11-29 §7-16)은 v1.4.7 에서 관념 단독 규칙
기준값(standalone_thresholds.x3_d
0.7707 → 0.8665)만 바꾼 것: 관념 점수가 LaBSE + DB 이름 조각 비교(src.axes.x3_pieces — 서비스 설정
MARKLENS_X3_SCORER=labse)로 바뀌어 그 척도의 기준값이다. 계수(관념 계수 0 포함)·등급 기준·다른 규칙
그대로. 되돌리기(MARKLENS_X3_SCORER=minilm)는 MARKLENS_RISK_MODEL 을 주지 않으면 v1.4.7 을 쓴다
(resolve_model_path).
v1.4.7(`risk_model_v1.4.7.json`, V147_MODEL_PATH — 2026-11-26 서비스 기본, §7-14-13)은
v1.4.6 에 유명 상표 확인 표시(`famous_check` — enabled·확정
파일의 version 과 sha256)만 더한 것: 계수·기준·다른 규칙은 그대로이고, 엔진이 질의마다 유명 상표
확인(src.famous_runtime — 판정 규칙은 확정된 src.famous_check)을 따로 해 전체 등급의 바닥과 응답의
선택 필드를 더한다. 표시가 없는 JSON(≤ v1.4.6)은 예전 동작 그대로다.
v1.4.6(`risk_model_v1.4.6.json`, V146_MODEL_PATH — 2026-11-24 서비스 기본, §7-13)은
v1.4.5 에 업종 상한(`goods_cap.enabled`)만 켠 것: 업종이
다르면(겹침 < 결합 하한) 엔진이 업종 집합의 등급을 업종 없는 짝 판단의 등급 이하로 내린다(계수·
기준·다른 규칙 그대로; `ml/scripts/goods_cap.py apply`, 4-b 곱하기 항은 채택하지 않음).
v1.4.5(`risk_model_v1.4.5.json`, V145_MODEL_PATH — 2026-11-24 PR #112 의 기본, §7-12)는
v1.4.3 에서 이름 없는 이미지+업종 집합만 바꾼 것: 로고
유사도 × 업종 겹침의 곱하기 항(변형 L)을 넣어 다시 학습해 업종의 효과가 로고가 닮은 만큼만 생기고,
그 집합의 `goods_rule` "no_raise_without_overlap"(업종이 안 겹치면 이미지만 판단 이하 — 적재 때
검사)과 이미지만 판단과 같은 기준을 둔다(채택 조건 ③ 미달 — 사람 결정으로 채택,
`ml/scripts/goods_product.py apply`). v1.4.3(`risk_model_v1.4.3.json`, V143_MODEL_PATH —
2026-11-23 서비스 기본, v1.4.2 에 `weak_run` 규칙 2 만 더한 것: 엔진이 이름 축을 계산할 때 식별력
결합 규칙의 약한 토큰열을 두 이름 모두에서 붙어 있는 구간만 묶는다, 견고성 점검 R-P0-2, §7-10)·
v1.4.2
(`risk_model_v1.4.2.json`, V142_MODEL_PATH — 2026-11-23 서비스 기본, v1.4.1 에 `logo_floor` 표시만
더한 것: 엔진이 이름 있는 이미지 질의를 이미지만 판단과 견준다, 견고성 점검 R-P0-1, §7-9)·
v1.4.1(`risk_model_v1.4.1.json`, V141_MODEL_PATH —
2026-11-23 서비스 기본, v1.4 에서 이름 있는 판단의 검토 권장 하한만 0.1805 → 0.5059, §7-6-2)·
v1.4(V14_MODEL_PATH)·v1.3(`risk_model_v1.json`, V13_MODEL_PATH) 파일은 남는다 — 학습·하한
스크립트는 그 파일을 쓴다(기본 경로를 덮어쓰지 않게). 2026-11-20–22 의 기본 모델은 v1.4 였다.

이름 없는 입력의 등급 하한(§7-4-3): 이름 없는 계수 집합은 `grade_thresholds` 를 따로 둘 수 있고,
그 집합이 쓰인 입력의 등급은 그 하한으로 매긴다(`grade_thresholds_for`; 없으면 최상위 하한). 하한이
null 인 등급은 위험도 p 로는 닿지 않는다 — 단독 규칙(도형 규칙 τ)으로만 닿는다. 이름 있는 입력과
v1.3 이하 JSON 의 등급 판정은 달라지지 않는다.

축 계산 버전(§7-5, 2026-11-20): JSON 의 `axis_versions`(예: {"x2_text": 2})는 그 계수가 학습된 축
정의의 버전이다 — 없으면 모두 1(v1.3·v1.4). 입력의 `x2_text_version`(pair_axes.model_features 가
싣는다; 없으면 1)이 모델의 철자 버전과 다르고 x2_text_d 가 관측된 입력이면 `risk_score` 가
ValueError 를 낸다 — 다른 정의로 계산한 철자 점수에 계수를 곱하지 않게.
"""

from __future__ import annotations

import functools
import json
import math
import os
import re
from collections.abc import Iterable
from pathlib import Path
from typing import NamedTuple

__all__ = [
    "risk_score", "RiskResult", "design_values", "design_vector", "load_model", "validate_model",
    "grade_for", "axis_contributions", "mark_type_level", "monotone_violations",
    "coupling_violations", "coupling_vertices", "select_pattern", "pattern_key", "pattern_keys",
    "block_logit", "GRADES", "TYPE_LEVELS", "AXIS_INPUTS", "FIGURE_FAMILY", "PATTERN_BASE_KEY",
    "DEFAULT_MODEL_PATH", "V13_MODEL_PATH", "V14_MODEL_PATH", "V141_MODEL_PATH",
    "V142_MODEL_PATH", "V143_MODEL_PATH", "V145_MODEL_PATH", "V146_MODEL_PATH", "V147_MODEL_PATH",
    "V148_MODEL_PATH", "V149_MODEL_PATH", "V1410_MODEL_PATH", "V1411_MODEL_PATH",
    "V1412_MODEL_PATH", "V1413_MODEL_PATH", "V1414_MODEL_PATH", "V1415_MODEL_PATH",
    "V1416_MODEL_PATH",
    "ENV_MODEL_PATH",
    "ENV_X3_SCORER",
    "ENV_FAMOUS_TOKENS", "ENV_RULES", "SETTING_MODEL_PATHS", "RULES_MODEL_PATHS", "model_path_for",
    "famous_tokens_of", "rules_of", "x3_scorer_of",
    "FAMOUS_CHECK_KEY", "famous_check_enabled", "famous_check_config",
    "NAMELESS_KEY",
    "NAMELESS_PREFIX", "NAME_AXES", "is_nameless_pattern", "nameless_grade_thresholds",
    "SEARCH_THRESHOLDS_METHOD", "OverwriteRefused", "search_calibrated", "check_nameless_overwrite",
    "NAME_FLOOR_AXES", "NAME_DERIVED_TERMS", "name_missing", "nameless_vertices",
    "name_coupling_vertices", "SAME_NAME_KEY", "type_with_name", "same_name_input",
    "grade_thresholds_for", "AXIS_VERSIONS_KEY", "SPELLING_AXIS", "SPELLING_VERSION_INPUT",
    "SUPPORTED_SPELLING_VERSIONS", "spelling_version", "LOGO_FLOOR_KEY", "logo_floor_enabled",
    "WEAK_RUN_KEY", "SUPPORTED_WEAK_RUN_VERSIONS", "weak_run_version",
    "PRODUCT_TERMS", "HINGE_TERM", "is_product_term", "hinge_term_name", "term_value", "term_axis",
    "GOODS_RULE_KEY", "GOODS_RULE_NO_RAISE", "NAME_PRODUCT_BASES", "NAME_PRODUCT_TERMS",
    "PAIR_TERM", "pair_term_name", "GOODS_CAP_KEY", "goods_cap_enabled", "named_grade_thresholds",
    "goods_pair_key",
]

REPO_ROOT = Path(__file__).resolve().parents[3]
V13_MODEL_PATH = REPO_ROOT / "shared" / "model" / "risk_model_v1.json"  # v1.3(이름 있는 계수)
V14_MODEL_PATH = REPO_ROOT / "shared" / "model" / "risk_model_v1.4.json"  # v1.4.1 의 원본
V141_MODEL_PATH = REPO_ROOT / "shared" / "model" / "risk_model_v1.4.1.json"  # v1.4.2 의 원본
V142_MODEL_PATH = REPO_ROOT / "shared" / "model" / "risk_model_v1.4.2.json"  # v1.4.3 의 원본
V143_MODEL_PATH = REPO_ROOT / "shared" / "model" / "risk_model_v1.4.3.json"  # v1.4.5 의 원본
V145_MODEL_PATH = REPO_ROOT / "shared" / "model" / "risk_model_v1.4.5.json"  # v1.4.6 의 원본
V146_MODEL_PATH = REPO_ROOT / "shared" / "model" / "risk_model_v1.4.6.json"  # v1.4.7 의 원본
# 유명 상표 확인 표시(§7-14-13) — 관념 점수 되돌리기(MARKLENS_X3_SCORER=minilm)의 모델
V147_MODEL_PATH = REPO_ROOT / "shared" / "model" / "risk_model_v1.4.7.json"
# 관념 단독 규칙 기준값만 LaBSE 조각 비교의 척도로(§7-16)
V148_MODEL_PATH = REPO_ROOT / "shared" / "model" / "risk_model_v1.4.8.json"
# 판 이름과 설명만 v1.4.8 과 다름 — 유명 예외 낱말을 등록부 기준으로 만든 판(§7-17)
V149_MODEL_PATH = REPO_ROOT / "shared" / "model" / "risk_model_v1.4.9.json"
# 판 이름과 설명만 v1.4.9 와 다름 — 엔진 규칙의 판 v1.4.10(src.rules, §7-18)
V1410_MODEL_PATH = REPO_ROOT / "shared" / "model" / "risk_model_v1.4.10.json"
# 판 이름과 설명만 v1.4.10 과 다름 — 엔진 규칙의 판 v1.4.11(src.rules, §7-20)
V1411_MODEL_PATH = REPO_ROOT / "shared" / "model" / "risk_model_v1.4.11.json"
# 판 이름과 설명만 v1.4.11 과 다름 — 엔진 규칙의 판 v1.4.12(src.rules, §7-21)
V1412_MODEL_PATH = REPO_ROOT / "shared" / "model" / "risk_model_v1.4.12.json"
# 판 이름과 설명만 v1.4.12 와 다름 — 엔진 규칙의 판 v1.4.13(src.rules, §7-23)
V1413_MODEL_PATH = REPO_ROOT / "shared" / "model" / "risk_model_v1.4.13.json"
# 판 이름과 설명만 v1.4.13 과 다름 — 엔진 규칙의 판 v1.4.14(src.rules, §7-24)
V1414_MODEL_PATH = REPO_ROOT / "shared" / "model" / "risk_model_v1.4.14.json"
# 판 이름·관념 단독 기준(0.8665 → 0.831)·그 설명만 v1.4.14 와 다름 — 엔진 규칙은 v1.4.14(§7-25)
V1415_MODEL_PATH = REPO_ROOT / "shared" / "model" / "risk_model_v1.4.15.json"
# 판 이름과 설명만 v1.4.15 와 다름 — 엔진 규칙의 판 v1.4.16(src.rules, §7-26)
V1416_MODEL_PATH = REPO_ROOT / "shared" / "model" / "risk_model_v1.4.16.json"
DEFAULT_MODEL_PATH = V1416_MODEL_PATH  # 서비스 기본 모델(2026-12-02 부터 v1.4.16)
ENV_MODEL_PATH = "MARKLENS_RISK_MODEL"
# 되돌리기 설정(backend 설정과 같은 환경 변수) — 경로를 따로 주지 않으면 설정 조합의 모델을 쓴다
ENV_X3_SCORER = "MARKLENS_X3_SCORER"  # labse(기본)·minilm
ENV_FAMOUS_TOKENS = "MARKLENS_FAMOUS_TOKENS"  # registry(기본)·legacy
ENV_RULES = "MARKLENS_RULES"  # v1.4.16(기본)·v1.4.14·v1.4.13·…·v1.4.9 — src.rules
# (관념 점수 방식, 유명 예외 낱말) → 계수 JSON. minilm 만 켠 조합(registry)은 v1.4.7 — 엔진이 기동
# 로그에 경고한다(유명 예외 낱말은 새 목록인데 계수 파일은 그 전 판). (labse, registry) 는 엔진
# 규칙의 판(MARKLENS_RULES)에 따라 v1.4.16·v1.4.15(규칙 v1.4.14)·v1.4.13·v1.4.12·v1.4.11·v1.4.10·
# v1.4.9(RULES_MODEL_PATHS — v1.4.14 JSON 은 MARKLENS_RISK_MODEL 로만)
SETTING_MODEL_PATHS = {("labse", "registry"): V1416_MODEL_PATH,
                       ("labse", "legacy"): V148_MODEL_PATH,
                       ("minilm", "legacy"): V147_MODEL_PATH,
                       ("minilm", "registry"): V147_MODEL_PATH}
RULES_MODEL_PATHS = {"v1.4.16": V1416_MODEL_PATH, "v1.4.14": V1415_MODEL_PATH,
                     "v1.4.13": V1413_MODEL_PATH,
                     "v1.4.12": V1412_MODEL_PATH,
                     "v1.4.11": V1411_MODEL_PATH,
                     "v1.4.10": V1410_MODEL_PATH, "v1.4.9": V149_MODEL_PATH}
MODEL_VERSION = "risk_model_v1.4.16"  # 서비스 기본 모델의 버전
SUPPORTED_VERSIONS = ("risk_model_v1", "risk_model_v1.1", "risk_model_v1.2", "risk_model_v1.2.1",
                      "risk_model_v1.3", "risk_model_v1.4", "risk_model_v1.4.1",
                      "risk_model_v1.4.2", "risk_model_v1.4.3", "risk_model_v1.4.5",
                      "risk_model_v1.4.6", "risk_model_v1.4.7", "risk_model_v1.4.8",
                      "risk_model_v1.4.9", "risk_model_v1.4.10", "risk_model_v1.4.11",
                      "risk_model_v1.4.12", "risk_model_v1.4.13", "risk_model_v1.4.14",
                      "risk_model_v1.4.15", "risk_model_v1.4.16", "risk_model_v1.5")
# 관념 단독 규칙 기준값이 LaBSE 조각 비교(labse)의 척도인 계수 JSON — 그 밖은 v1.4.7 까지의
# MiniLM(minilm) 척도(x3_scorer_of)
LABSE_SCALE_VERSIONS = ("risk_model_v1.4.8", "risk_model_v1.4.9", "risk_model_v1.4.10",
                        "risk_model_v1.4.11", "risk_model_v1.4.12", "risk_model_v1.4.13",
                        "risk_model_v1.4.14", "risk_model_v1.4.15", "risk_model_v1.4.16")
# 유명 예외 낱말이 등록부 기준 목록(registry)인 판 — 그 밖은 옛 목록(legacy)
REGISTRY_TOKEN_VERSIONS = ("risk_model_v1.4.9", "risk_model_v1.4.10", "risk_model_v1.4.11",
                           "risk_model_v1.4.12", "risk_model_v1.4.13", "risk_model_v1.4.14",
                           "risk_model_v1.4.15", "risk_model_v1.4.16")
# 계수 JSON 의 판 → 그 판이 맞춰진 엔진 규칙의 판(src.rules) — 그 밖은 v1.4.9 까지의 규칙(rules_of)
RULES_OF_VERSION = {"risk_model_v1.4.10": "v1.4.10", "risk_model_v1.4.11": "v1.4.11",
                    "risk_model_v1.4.12": "v1.4.12", "risk_model_v1.4.13": "v1.4.13",
                    "risk_model_v1.4.14": "v1.4.14", "risk_model_v1.4.15": "v1.4.14",
                    "risk_model_v1.4.16": "v1.4.16"}
AXIS_VERSIONS_KEY = "axis_versions"  # 계수가 학습된 축 정의의 버전(없으면 모두 1)
LOGO_FLOOR_KEY = "logo_floor"  # 이름 있는 이미지 질의에 이미지만 판단 비교를 켜는 표시(v1.4.2)
# 서비스가 이름 축을 계산할 때 쓰는 식별력 결합 규칙의 약한 토큰열 버전(없으면 1 — v1.4.3 부터 2).
# 계수가 학습된 규칙이 아니라 서비스 규칙이다(v1.4.3 은 계수를 다시 학습하지 않음 — 설계 §7-10).
WEAK_RUN_KEY = "weak_run"
# = ml/src/axes/distinctiveness.WEAK_RUN_VERSIONS(테스트로 고정)
SUPPORTED_WEAK_RUN_VERSIONS = (1, 2)
SPELLING_AXIS = "x2_text"
SPELLING_VERSION_INPUT = "x2_text_version"  # 입력이 x2_text_d 를 계산한 철자 버전(없으면 1)
SUPPORTED_SPELLING_VERSIONS = (1, 2)  # = ml/src/axes/x2_ortho.SPELLING_VERSIONS(테스트로 고정)
INTERACTION_OF = {"x1_d": "x1_d×문자계", "x2_whole": "x2_whole×도형계"}
MONOTONE_AXES = ("x1_d", "x2_text_d", "x2_whole", "x3_d", "x4")
X1_EXTRA_INTERACTIONS = ("x1_d×any_no_distinctive",)  # x1 효과에 더해지는 교호작용(요부 없음)

AXIS_INPUTS = (
    ("x1_d", "miss_x1"), ("x2_text_d", "miss_x2text"), ("x2_whole", "miss_x2img"),
    ("x3_d", "miss_x3"), ("x4", "miss_x4"),
)
MISS_OF = dict(AXIS_INPUTS)
PATTERN_BASE_KEY = "base"  # v1.3: 패턴 축이 하나도 관측되지 않은 입력의 계수 집합
PATTERNABLE_AXES = ("x2_whole", "x4")  # 결측 패턴을 가를 수 있는 축(x3 는 게이트 결측 → 값 0)
# v1.4: 이름 없는 입력의 계수 집합
NAMELESS_KEY = "nameless_patterns"
NAMELESS_PREFIX = "noname:"  # RiskResult.pattern 표기 — "noname:x2_whole" 등
NAME_AXES = ("x1_d", "x2_text_d")  # 둘 다 결측이면 이름 없는 입력
NAME_FLOOR_AXES = ("x1_d", "x2_text_d", "x3_d")  # coupling.name_floors 의 키
SAME_NAME_KEY = "same_name"  # coupling.same_name — "같은 이름을 더하면 내려가지 않음"의 기준점
NAME_DERIVED_TERMS = frozenset({  # 이름에서 나오는 설계 항 — 이름 없는 계수 집합에 둘 수 없다
    "x1_d", "x2_text_d", "x3_d", "miss_x1", "miss_x2text", "miss_x3", "has_meaning_both",
    "x3_d×has_meaning_both", "x1_d×문자계", "x1_d×any_no_distinctive", "x1_d×no_distinctive",
    "any_no_distinctive", "has_distinctive_part_a", "has_distinctive_part_b",
})
TYPE_LEVELS = ("문자", "도형", "결합-문자요부", "결합-도형요부")
TEXT_FAMILY = ("문자", "결합-문자요부")
FIGURE_FAMILY = ("도형", "결합-도형요부")
GRADES = ("안전", "주의", "검토 권장", "위험")
GRADE_THRESHOLD_KEYS = ("주의", "검토 권장", "위험")  # 등급 i 의 하한 p (안전은 0)
REVIEW_GRADE = "검토 권장"
# 이름 없는 이미지+업종 집합의 곱하기 항(2026-11-24, 설계 §7-12) — 업종 겹침의 효과가 로고가
# 닮은 만큼만 생기게 한다. 선형 곱: 이미지 항(x2_whole·x2_whole×도형계) × x4. 꺾인 곱:
# max(0, x2_whole − c) × x4(그리고 × 도형계) — c 는 유형 묶음(문자계·도형계)별 값이고 항 이름에
# 적는다("hinge(x2_whole;<문자계>;<도형계>)×x4").
PRODUCT_TERMS = ("x2_whole×x4", "x2_whole×도형계×x4")
HINGE_TERM = re.compile(r"^hinge\(x2_whole;(?P<text>[01](?:\.\d{1,6})?);"
                        r"(?P<figure>[01](?:\.\d{1,6})?)\)×(?P<rest>x4|도형계×x4)$")
# 이름 없는 집합의 업종 규칙: "no_raise_without_overlap" 이면 결합 제약(업종을 하한만큼 더하면
# 이미지만 이상) 대신 "업종 겹침이 0 이면 이미지만 판단 이하"를 적재 때 검사한다 — 업종이 겹칠 때
# 이미지만 등급 아래로 내려가지 않는 것은 엔진의 업종 하한(goods_floor)이 맡는다.
GOODS_RULE_KEY = "goods_rule"
GOODS_RULE_NO_RAISE = "no_raise_without_overlap"
# 이름 있는 업종 두 벌(x4 ↔ 짝 base, x2_whole+x4 ↔ 짝 x2_whole)의 곱하기 항(2026-11-24,
# 설계 §7-13) — 4-a(이름 없는 이미지+업종)와 같은 원칙. 선형 곱(변형 L): 표장 항(이름 축·이미지
# 항, 모델이 쓰는 꼴) × x4 — 이미지 항의 곱은 PRODUCT_TERMS. 짝 위험도 곱(변형 S): 업종 없는 짝
# 집합의 위험도(0–1) × x4 — 항 이름 "pair(<짝 키>)×x4", 값은 그 짝 계수 집합으로 계산한다(모델이
# 있어야 함). 같은 집합에 goods_rule 이 있으면 이름 있는 쪽도 결합 하한 대신 "겹침 0 이면 짝
# 이하"를 적재 때 검사하고, 엔진이 이름 있는 업종 하한(겹치면 짝 등급 이상)을 쓴다.
NAME_PRODUCT_BASES = ("x1_d", "x2_text_d", "x3_d", "x1_d×문자계", "x1_d×any_no_distinctive")
NAME_PRODUCT_TERMS = tuple(f"{name}×x4" for name in NAME_PRODUCT_BASES)
PAIR_TERM = re.compile(r"^pair\((?P<key>[a-z0-9_]+(?:\+[a-z0-9_]+)*)\)×x4$")
# 업종 상한(2026-11-24, 설계 §7-13·§6): 켜면 엔진이 업종이 다를 때(겹침 < 결합 하한) 업종
# 집합의 최종 등급을 업종 없는 짝 판단의 등급 이하로 둔다 — 이름 없는·이름 있는 판단 모두. 키가
# 없으면 꺼짐.
GOODS_CAP_KEY = "goods_cap"
# 유명 상표 확인(2026-11-26, 설계 §7-14-13): 켜면 엔진이 질의마다 유명 상표 확인을 따로 해 전체
# 등급의 바닥과 응답의 선택 필드를 더한다(후보 목록·후보 등급·위험도는 그대로). enabled 가 true 면
# version(확정 파일의 형식 버전)과 confirmed_sha256(확정 파일 shared/famous_check_confirmed.json 의
# sha256 — 기동 때 대조)이 있어야 한다. 키가 없으면 꺼짐.
FAMOUS_CHECK_KEY = "famous_check"
_SHA256 = re.compile(r"^[0-9a-f]{64}$")

# 기여도를 "근거 축"으로 묶을 때의 항 → 축
TERM_AXIS = {
    "x1_d": "X1", "miss_x1": "X1", "x1_d×문자계": "X1",
    "x2_text_d": "X2", "miss_x2text": "X2", "x2_whole": "X2", "miss_x2img": "X2",
    "x2_whole×도형계": "X2",
    "x3_d": "X3", "miss_x3": "X3", "has_meaning_both": "X3", "x3_d×has_meaning_both": "X3",
    "x4": "X4", "miss_x4": "X4",
    "has_distinctive_part_a": "요부", "has_distinctive_part_b": "요부",
    "any_no_distinctive": "요부",
    "type_도형": "유형", "type_결합-문자요부": "유형", "type_결합-도형요부": "유형",
    "x1_d×no_distinctive": "X1", "x1_d×any_no_distinctive": "X1",
    "miss_pattern": "결측",  # v1.3 패턴 절편 − 기준 절편
}


class RiskResult(NamedTuple):
    """risk_score 결과: 위험도 p, 등급, 항별 기여도(합 = 로짓), 도형 주의 표시(v1.2), 쓴 결측
    패턴 키(v1.3; 패턴 없는 JSON 이면 "")."""

    prob: float
    grade: str
    contributions: dict[str, float]
    figure_caveat: bool
    pattern: str = ""


def mark_type_level(value: object) -> str:
    """상표 유형 지시변수 수준: 네 유형 외(미상·결합·빈값)는 문자."""
    text = str(value or "").strip()
    return text if text in TYPE_LEVELS else "문자"


def _present(value: object) -> bool:
    if value is None or value == "":
        return False
    try:
        number = float(value)
    except (TypeError, ValueError):
        return False
    return not math.isnan(number)


def _flag(features: dict, key: str, default: bool) -> float:
    value = features.get(key)
    if value is None or value == "":
        return 1.0 if default else 0.0
    return 1.0 if value in (True, 1, "1", "True", "true") or (
        isinstance(value, (int, float)) and float(value) != 0.0
    ) else 0.0


def _meaning_both(features: dict) -> bool:
    if "has_meaning_both" in features and features["has_meaning_both"] not in (None, ""):
        return _flag(features, "has_meaning_both", True) == 1.0
    if "has_meaning_a" in features or "has_meaning_b" in features:
        return _flag(features, "has_meaning_a", False) == 1.0 and (
            _flag(features, "has_meaning_b", False) == 1.0
        )
    return True  # 게이트 정보가 없으면 x3_d 가 있을 때 그대로 쓴다


def spelling_version(model: dict) -> int:
    """그 모델의 계수가 학습된 철자(X2 문자 외관) 정의 버전 — `axis_versions.x2_text`, 없으면 1."""
    return int((model.get(AXIS_VERSIONS_KEY) or {}).get(SPELLING_AXIS, 1))


def _check_spelling_version(features: dict, values: dict[str, float], model: dict) -> None:
    """x2_text_d 가 관측된 입력의 철자 버전이 모델과 다르면 ValueError."""
    if values["miss_x2text"] != 0.0:
        return
    given = features.get(SPELLING_VERSION_INPUT)
    given = 1 if given in (None, "") else int(given)
    required = spelling_version(model)
    if given != required:
        raise ValueError(f"risk_model: 입력의 철자 버전 v{given} 이 모델({model.get('version')})이 "
                         f"요구하는 v{required} 와 다릅니다 — pair_axes.compute_pair_axes("
                         f"spelling_version={required}) 로 계산하세요")


def design_values(features: dict) -> dict[str, float]:
    """입력 사전 → 모든 설계 항의 값(계수 JSON 의 features 가 이 중 일부를 고른다)."""
    values: dict[str, float] = {}
    meaning_both = _meaning_both(features)
    for axis, miss in AXIS_INPUTS:
        raw = features.get(axis)
        present = _present(raw) and not (axis == "x3_d" and not meaning_both)
        values[axis] = float(raw) if present else 0.0
        values[miss] = 0.0 if present else 1.0
    values["has_meaning_both"] = 1.0 - values["miss_x3"]
    values["has_distinctive_part_a"] = _flag(features, "has_distinctive_part_a", True)
    values["has_distinctive_part_b"] = _flag(features, "has_distinctive_part_b", True)
    level = mark_type_level(features.get("mark_type", features.get("상표유형")))
    for name in TYPE_LEVELS[1:]:
        values[f"type_{name}"] = 1.0 if level == name else 0.0
    values["x1_d×문자계"] = values["x1_d"] if level in TEXT_FAMILY else 0.0
    values["x2_whole×도형계"] = values["x2_whole"] if level in FIGURE_FAMILY else 0.0
    values["x3_d×has_meaning_both"] = values["x3_d"] * values["has_meaning_both"]
    no_distinctive = 1.0 - values["has_distinctive_part_a"] * values["has_distinctive_part_b"]
    values["any_no_distinctive"] = no_distinctive
    values["x1_d×any_no_distinctive"] = values["x1_d"] * no_distinctive
    values["x1_d×no_distinctive"] = values["x1_d×any_no_distinctive"]  # v1.1 보조 항 이름
    values["x2_whole×x4"] = values["x2_whole"] * values["x4"]  # 선형 곱(§7-12)
    values["x2_whole×도형계×x4"] = values["x2_whole×도형계"] * values["x4"]
    for name in NAME_PRODUCT_BASES:  # 이름 있는 업종 집합의 선형 곱(§7-13)
        values[f"{name}×x4"] = values[name] * values["x4"]
    return values


def hinge_term_name(c_text: float, c_figure: float, *, figure: bool = False) -> str:
    """꺾인 곱 항 이름 — max(0, x2_whole − c) × x4(figure 면 × 도형계도), c 는 유형 묶음별."""
    return (f"hinge(x2_whole;{c_text:g};{c_figure:g})×" + ("도형계×x4" if figure else "x4"))


def pair_term_name(key: str) -> str:
    """짝 위험도 곱 항 이름 — 업종 없는 짝 집합 `key` 의 위험도 × x4(변형 S, §7-13)."""
    return f"pair({key})×x4"


def is_product_term(name: str) -> bool:
    return (name in PRODUCT_TERMS or name in NAME_PRODUCT_TERMS
            or HINGE_TERM.match(name) is not None or PAIR_TERM.match(name) is not None)


def _special_term(name: str) -> bool:
    """design_values 에 없고 이름으로 계산하는 항(꺾인 곱·짝 위험도 곱)."""
    return HINGE_TERM.match(name) is not None or PAIR_TERM.match(name) is not None


def term_value(name: str, values: dict[str, float], model: dict | None = None) -> float:
    """설계 항 하나의 값 — design_values 에 있으면 그 값, 꺾인 곱 항이면 이름의 c 로, 짝 위험도 곱
    항이면 그 짝 계수 집합(model.patterns)의 위험도 × x4 로 계산. 모르는 항은 ValueError."""
    if name in values:
        return values[name]
    pair = PAIR_TERM.match(name)
    if pair is not None:
        if values["x4"] == 0.0:
            return 0.0
        block = ((model or {}).get("patterns") or {}).get(pair["key"])
        if block is None:
            raise ValueError(f"짝 위험도 항 {name} 은 그 짝 계수 집합이 있는 모델이 있어야 합니다")
        logit = block_logit(block, values, model)
        return values["x4"] / (1.0 + math.exp(-logit)) if logit > -700 else 0.0
    match = HINGE_TERM.match(name)
    if match is None:
        raise ValueError(f"모르는 설계 항: {[name]}")
    figure = values["type_도형"] + values["type_결합-도형요부"] > 0.0
    cut = float(match["figure"] if figure else match["text"])
    value = max(0.0, values["x2_whole"] - cut) * values["x4"]
    if match["rest"] != "x4" and not figure:
        value = 0.0
    return value


def term_axis(name: str) -> str | None:
    """항 → 기여도 축(X1·X2·X3·X4·요부·…). 곱하기 항은 업종 겹침이 더한 몫이라 X4."""
    axis = TERM_AXIS.get(name)
    if axis is None and is_product_term(name):
        return "X4"
    return axis


def design_vector(features: dict, names: list[str] | tuple[str, ...],
                  model: dict | None = None) -> list[float]:
    """계수 JSON 의 features 순서대로 값 목록. 모르는 항 이름이면 ValueError. 짝 위험도 곱 항이
    있으면 model(그 짝 계수 집합)이 있어야 한다."""
    values = design_values(features)
    unknown = [name for name in names if name not in values and not _special_term(name)]
    if unknown:
        raise ValueError(f"모르는 설계 항: {unknown}")
    return [term_value(name, values, model) for name in names]


# ---- v1.3 결측 패턴 ---------------------------------------------------------------------------

def pattern_key(present: Iterable[str], axes: Iterable[str]) -> str:
    """패턴 키 — pattern_axes 순서로 관측된 축 이름을 "+" 로 이은 것, 하나도 없으면 "base"."""
    chosen = set(present)
    return "+".join(axis for axis in axes if axis in chosen) or PATTERN_BASE_KEY


def pattern_keys(axes: Iterable[str]) -> list[str]:
    """pattern_axes 의 모든 관측 조합 키(base 부터, 축 수가 적은 것부터)."""
    axes = list(axes)
    keys = []
    for mask in range(2 ** len(axes)):
        keys.append(pattern_key([axis for i, axis in enumerate(axes) if mask >> i & 1], axes))
    return sorted(dict.fromkeys(keys), key=lambda key: (0 if key == PATTERN_BASE_KEY else
                                                       key.count("+") + 1, key))


def pattern_present(key: str) -> list[str]:
    """패턴 키 → 관측된 패턴 축 목록."""
    return [] if key == PATTERN_BASE_KEY else key.split("+")


def name_missing(values: dict[str, float]) -> bool:
    """이름 없는 입력인가 — 이름 축(x1_d·x2_text_d)이 둘 다 결측."""
    return all(values[MISS_OF[axis]] == 1.0 for axis in NAME_AXES)


def select_pattern(model: dict, values: dict[str, float]) -> tuple[str, dict]:
    """v1.3: 관측된(miss_* = 0) 패턴 축의 조합으로 `patterns[키]` 를 고른다. 패턴이 없는(≤ v1.2.1)
    JSON 이면 ("", model) — 최상위 계수 집합 그대로. v1.4: 이름 없는 입력이고
    `nameless_patterns` 에 그 키가 있으면 ("noname:" + 키, 그 집합)."""
    patterns = model.get("patterns")
    if not patterns:
        return "", model
    axes = model.get("pattern_axes") or ()
    key = pattern_key([axis for axis in axes if values[MISS_OF[axis]] == 0.0], axes)
    nameless = model.get(NAMELESS_KEY)
    if nameless and key in nameless and name_missing(values):
        return NAMELESS_PREFIX + key, nameless[key]
    return key, patterns[key]


def block_logit(block: dict, values: dict[str, float], model: dict | None = None) -> float:
    """계수 집합(features·coefficients·intercept) 하나의 로짓(짝 위험도 곱 항은 model 로)."""
    coefficients = block["coefficients"]
    return float(block["intercept"]) + sum(
        float(coefficients[name]) * term_value(name, values, model) for name in block["features"]
    )


def goods_pair_key(key: str, axes: Iterable[str]) -> str | None:
    """업종 집합의 짝 — 업종(x4)을 뺀 패턴 키(x4 → base, x2_whole+x4 → x2_whole). 업종이 없으면
    None."""
    present = pattern_present(key)
    if "x4" not in present:
        return None
    return pattern_key([axis for axis in present if axis != "x4"], axes)


def coupling_vertices(sub_features: Iterable[str]) -> list[dict]:
    """패턴 결합 제약(축 하나를 더 관측해도 로짓이 내려가지 않음)을 검사할 입력 꼭짓점 목록.
    설계 항은 축 점수·플래그·유형의 다중선형 함수라 상자 꼭짓점에서 극값을 가진다 — 축 점수 0·1,
    요부 없음 유무, 문자계·도형계. 하위 패턴 입력(sub_features)에 있는 패턴 축은 0·1(그 축의
    결측 지시변수도 있으면 결측 상태도), 없는 축은 결측."""
    sub = set(sub_features)
    states = {}
    for axis in PATTERNABLE_AXES:
        if axis in sub:
            states[axis] = [0.0, 1.0] + ([None] if MISS_OF[axis] in sub else [])
        else:
            states[axis] = [None]
    meaning_states = [True, False] if "miss_x3" in sub else [True]
    out = []
    for x1 in (0.0, 1.0):
        for x2_text in (0.0, 1.0):
            for x3 in (0.0, 1.0):
                for meaning in meaning_states:
                    for distinctive in (True, False):
                        for level in ("문자", "도형"):
                            for x2_whole in states["x2_whole"]:
                                for x4 in states["x4"]:
                                    out.append({
                                        "x1_d": x1, "x2_text_d": x2_text, "x3_d": x3,
                                        "has_meaning_both": meaning,
                                        "has_distinctive_part_a": True,
                                        "has_distinctive_part_b": distinctive,
                                        "mark_type": level, "x2_whole": x2_whole, "x4": x4,
                                    })
    return out


def nameless_vertices(sub_features: Iterable[str]) -> list[dict]:
    """이름 없는 패턴끼리의 결합 제약(축 하나를 더 관측)을 검사할 꼭짓점 — 유형(문자계·도형계) ×
    하위 패턴 입력에 있는 패턴 축 0·1, 없는 축은 결측. 이름 축은 모두 결측."""
    sub = set(sub_features)
    states = {axis: ([0.0, 1.0] if axis in sub else [None]) for axis in PATTERNABLE_AXES}
    return [{"x1_d": None, "x2_text_d": None, "x3_d": None, "mark_type": level,
             "x2_whole": x2_whole, "x4": x4}
            for level in ("문자", "도형")
            for x2_whole in states["x2_whole"] for x4 in states["x4"]]


def name_coupling_vertices(sub_features: Iterable[str]) -> list[dict]:
    """이름을 더 관측하는 결합 제약(이름 없는 패턴 → 같은 키의 이름 있는 패턴)의 꼭짓점 —
    nameless_vertices 에 요부 없음 유무를 더한 것(요부 플래그는 이름을 관측해야 생긴다)."""
    return [{**vertex, "has_distinctive_part_a": True, "has_distinctive_part_b": distinctive}
            for vertex in nameless_vertices(sub_features) for distinctive in (True, False)]


def type_with_name(level: object) -> str:
    """이름 없는 입력에 이름이 생긴 뒤의 유형 — 서비스 규칙(API 계약 v2 §2-4 5항): 이름이 있으면
    항상 문자계. 도형계로 판정됐던 입력(도형 영역이 뚜렷함)은 결합-문자요부, 그 밖은 그대로(문자·
    결합-문자요부)."""
    level = mark_type_level(level)
    return "결합-문자요부" if level in FIGURE_FAMILY else level


def same_name_input(features: dict, same_name: dict | None = None, *,
                    distinctive: bool = True) -> dict:
    """이름 없는 입력에 후보와 같은 이름을 더한 입력: 호칭·철자 = `same_name` 의 값(기본 1.0),
    관념은 게이트가 꺼진 것으로(값 0 — 계수가 음이 아니므로 가장 낮은 경우), 유형은 type_with_name,
    요부 플래그는 distinctive(False = 요부 없는 이름)."""
    values = same_name or {}
    return {**features,
            **{axis: float(values.get(axis, 1.0)) for axis in NAME_AXES},
            "x3_d": None, "has_meaning_both": False,
            "mark_type": type_with_name(features.get("mark_type", features.get("상표유형"))),
            "has_distinctive_part_a": True, "has_distinctive_part_b": bool(distinctive)}


def _where(vertex: dict) -> str:
    return ", ".join(f"{k}={v}" for k, v in vertex.items()
                     if k in ("x1_d", "x2_text_d", "x3_d", "mark_type", "x2_whole", "x4")
                     and v is not None)


def _nameless_coupling_violations(model: dict, tolerance: float) -> list[str]:
    """v1.4: 이름 없는 패턴의 결합 제약 위반 — (a) 이름 없는 패턴 안에서 축 하나를 하한값으로 더
    관측 (b) `coupling.name_floors` 가 있으면 이름을 그 값으로 더 관측(같은 키의 이름 있는 패턴,
    관념 게이트는 켜진 상태로 값 = 하한 — 1차 시도 형식) (c) `coupling.same_name` 이 있으면 같은
    이름을 더한 입력(same_name_input — 유형은 문자계로, 요부 유무 양쪽)."""
    nameless = model.get(NAMELESS_KEY) or {}
    if not nameless:
        return []
    patterns = model.get("patterns") or {}
    coupling = model.get("coupling") or {}
    floors = coupling.get("floors") or {}
    name_floors = coupling.get("name_floors")
    axes = list(model.get("pattern_axes") or ())
    out = []
    for key, upper in nameless.items():
        present = pattern_present(key)
        for axis in present:
            lower_key = pattern_key([a for a in present if a != axis], axes)
            if axis not in floors or lower_key not in nameless:
                continue
            lower = nameless[lower_key]
            floor = float(floors[axis])
            if axis == "x4" and upper.get(GOODS_RULE_KEY) == GOODS_RULE_NO_RAISE:
                for vertex in nameless_vertices(lower["features"]):  # 업종 겹침 0 → 이미지만 이하
                    low = block_logit(lower, design_values(vertex), model)
                    high = block_logit(upper, design_values({**vertex, axis: 0.0}), model)
                    if high > low + tolerance:
                        out.append(f"{NAMELESS_PREFIX}{key} ({axis} = 0) > "
                                   f"{NAMELESS_PREFIX}{lower_key} {round(high - low, 6)} @ "
                                   f"{_where(vertex)}")
                continue
            for vertex in nameless_vertices(lower["features"]):
                low = block_logit(lower, design_values(vertex), model)
                high = block_logit(upper, design_values({**vertex, axis: floor}), model)
                if high < low - tolerance:
                    out.append(f"{NAMELESS_PREFIX}{lower_key} → {NAMELESS_PREFIX}{key} "
                               f"({axis} = {floor}) {round(high - low, 6)} @ {_where(vertex)}")
    if name_floors is not None:
        named = {axis: float(name_floors.get(axis, 0.0)) for axis in NAME_FLOOR_AXES}
        for key, lower in nameless.items():
            upper = patterns[key]
            for vertex in name_coupling_vertices(lower["features"]):
                low = block_logit(lower, design_values(vertex), model)
                high = block_logit(upper, design_values({**vertex, **named,
                                                         "has_meaning_both": True}), model)
                if high < low - tolerance:
                    out.append(f"{NAMELESS_PREFIX}{key} → {key} (이름 = {named}) "
                               f"{round(high - low, 6)} @ {_where(vertex)}, "
                               f"요부없음={not vertex['has_distinctive_part_b']}")
    same_name = coupling.get(SAME_NAME_KEY)
    if same_name is not None:
        for key, lower in nameless.items():
            upper = patterns[key]
            for vertex in nameless_vertices(lower["features"]):
                low = block_logit(lower, design_values(vertex), model)
                for distinctive in (True, False):
                    high = block_logit(upper, design_values(
                        same_name_input(vertex, same_name, distinctive=distinctive)), model)
                    if high < low - tolerance:
                        out.append(f"{NAMELESS_PREFIX}{key} → {key} (같은 이름) "
                                   f"{round(high - low, 6)} @ {_where(vertex)}, "
                                   f"요부없음={not distinctive}")
    return out


def coupling_violations(model: dict, tolerance: float = 1e-9) -> list[str]:
    """결합 제약을 어기는 (하위 패턴 → 상위 패턴, 축, 꼭짓점) 설명 목록. 상위 패턴은 하위 패턴에
    축 하나를 더 관측한 것, 그 축 값은 `coupling.floors[축]`(현실 분포 비유사 쌍 평균). 로짓 차가
    −tolerance 보다 작으면 위반. v1.4 JSON 이면 이름 없는 패턴의 제약(_nameless_coupling_violations)
    도 함께."""
    patterns = model.get("patterns") or {}
    floors = (model.get("coupling") or {}).get("floors") or {}
    axes = list(model.get("pattern_axes") or ())
    out = _nameless_coupling_violations(model, tolerance)
    for key, upper in patterns.items():
        present = pattern_present(key)
        for axis in present:
            if axis not in floors:
                continue
            lower_key = pattern_key([a for a in present if a != axis], axes)
            lower = patterns[lower_key]
            floor = float(floors[axis])
            if axis == "x4" and upper.get(GOODS_RULE_KEY) == GOODS_RULE_NO_RAISE:
                for vertex in coupling_vertices(lower["features"]):  # 겹침 0 → 짝 이하(§7-13)
                    low = block_logit(lower, design_values(vertex), model)
                    high = block_logit(upper, design_values({**vertex, axis: 0.0}), model)
                    if high > low + tolerance:
                        out.append(f"{key} ({axis} = 0) > {lower_key} {round(high - low, 6)} @ "
                                   f"{_where(vertex)}, 요부없음="
                                   f"{not vertex['has_distinctive_part_b']}")
                continue
            for vertex in coupling_vertices(lower["features"]):
                low = block_logit(lower, design_values(vertex), model)
                high = block_logit(upper, design_values({**vertex, axis: floor}), model)
                if high < low - tolerance:
                    where = ", ".join(
                        f"{k}={v}" for k, v in vertex.items()
                        if k in ("x1_d", "x2_text_d", "x3_d", "mark_type", "x2_whole", "x4")
                        and v is not None
                    ) + f", 요부없음={not vertex['has_distinctive_part_b']}"
                    out.append(f"{lower_key} → {key} ({axis} = {floor}) {round(high - low, 6)} "
                               f"@ {where}")
    return out


# ---- 계수 JSON 검증 -----------------------------------------------------------------------------

def _validate_block(block: dict, label: str, known: dict) -> None:
    """계수 집합 하나(features·coefficients·intercept)를 검증한다."""
    if not isinstance(block, dict):
        raise ValueError(f"{label}: 계수 집합은 JSON 객체여야 합니다")
    names = block.get("features")
    if not isinstance(names, list) or not names or len(set(names)) != len(names):
        raise ValueError(f"{label}: features 는 비어 있지 않은 고유 이름 목록이어야 합니다")
    unknown = [name for name in names if name not in known and not _special_term(name)]
    if unknown:
        raise ValueError(f"{label}: 모르는 설계 항 {unknown}")
    coefficients = block.get("coefficients")
    if not isinstance(coefficients, dict) or set(coefficients) != set(names):
        raise ValueError(f"{label}: coefficients 의 키가 features 와 같아야 합니다")
    for name, value in coefficients.items():
        if not isinstance(value, (int, float)) or math.isnan(float(value)):
            raise ValueError(f"{label}: 계수 {name} 가 숫자가 아닙니다")
    if not isinstance(block.get("intercept"), (int, float)):
        raise ValueError(f"{label}: intercept 는 숫자여야 합니다")


def _validate_patterns(data: dict, known: dict) -> None:
    axes = data.get("pattern_axes")
    if not isinstance(axes, list) or len(set(axes)) != len(axes) or any(
        axis not in PATTERNABLE_AXES for axis in axes
    ):
        raise ValueError(f"risk_model: pattern_axes 는 {PATTERNABLE_AXES} 의 부분 목록이어야 "
                         "합니다")
    patterns = data["patterns"]
    expected = pattern_keys(axes)
    if not isinstance(patterns, dict) or sorted(patterns) != sorted(expected):
        raise ValueError(f"risk_model: patterns 키는 {expected} 여야 합니다")
    for key, block in patterns.items():
        _validate_block(block, f"risk_model.patterns[{key}]", known)
        _validate_named_goods(block, key, axes)
        present = pattern_present(key)
        for axis in axes:
            if axis not in present and axis in block["features"]:
                raise ValueError(f"risk_model.patterns[{key}]: 관측되지 않은 축 {axis} 가 입력에 "
                                 "있음")
            if axis in present and MISS_OF[axis] in block["features"]:
                raise ValueError(f"risk_model.patterns[{key}]: 패턴 축 {axis} 의 결측 지시변수가 "
                                 "있음")
        if data.get("monotone"):
            for violation in monotone_violations(block["coefficients"]):
                raise ValueError(f"risk_model.patterns[{key}]: 단조 제약 위반 — {violation}")
    reference = data.get("reference_pattern")
    if reference not in patterns:
        raise ValueError("risk_model: reference_pattern 은 patterns 의 키여야 합니다")
    block = patterns[reference]
    if (data["features"] != block["features"] or data["coefficients"] != block["coefficients"]
            or data["intercept"] != block["intercept"]):
        raise ValueError("risk_model: 최상위 features·coefficients·intercept 는 "
                         "reference_pattern 의 계수 집합과 같아야 합니다")
    coupling = data.get("coupling")
    if coupling is not None:
        floors = coupling.get("floors") if isinstance(coupling, dict) else None
        if not isinstance(floors, dict) or any(
            axis not in axes or not isinstance(value, (int, float))
            or not 0.0 <= float(value) <= 1.0 for axis, value in floors.items()
        ):
            raise ValueError("risk_model: coupling.floors 는 {패턴 축: 0~1} 이어야 합니다")
        name_floors = coupling.get("name_floors") if isinstance(coupling, dict) else None
        if name_floors is not None and (not isinstance(name_floors, dict) or any(
            axis not in NAME_FLOOR_AXES or not isinstance(value, (int, float))
            or not 0.0 <= float(value) <= 1.0 for axis, value in name_floors.items()
        )):
            raise ValueError(f"risk_model: coupling.name_floors 는 {NAME_FLOOR_AXES} 의 값(0~1) "
                             "사전이어야 합니다")
        same_name = coupling.get(SAME_NAME_KEY) if isinstance(coupling, dict) else None
        if same_name is not None and (not isinstance(same_name, dict) or any(
            not isinstance(same_name.get(axis, 1.0), (int, float))
            or not 0.0 <= float(same_name.get(axis, 1.0)) <= 1.0 for axis in NAME_AXES
        )):
            raise ValueError(f"risk_model: coupling.{SAME_NAME_KEY} 는 {NAME_AXES} 의 값(0~1)을 "
                             "가진 사전이어야 합니다")
    nameless = data.get(NAMELESS_KEY)
    if nameless is not None:
        _validate_nameless(data, nameless, known)
    if coupling is not None:
        for violation in coupling_violations(data):
            raise ValueError(f"risk_model: 결합 제약 위반 — {violation}")


def _validate_thresholds(thresholds: object, label: str, *, allow_null: bool) -> None:
    if not isinstance(thresholds, dict) or set(thresholds) != set(GRADE_THRESHOLD_KEYS):
        raise ValueError(f"{label}: grade_thresholds 키는 {GRADE_THRESHOLD_KEYS} 여야 합니다")
    cuts = [thresholds[grade] for grade in GRADE_THRESHOLD_KEYS
            if not (allow_null and thresholds[grade] is None)]
    if any(not isinstance(cut, (int, float)) or not 0.0 < float(cut) <= 1.0
           for cut in cuts) or any(a > b for a, b in zip(cuts, cuts[1:])):
        raise ValueError(f"{label}: grade_thresholds 는 (0, 1] 안의 값이고 오름차순이어야 합니다")


def _validate_named_goods(block: dict, key: str, axes: list[str]) -> None:
    """이름 있는 계수 집합의 곱하기 항·업종 규칙·자기 하한(§7-13). 곱하기 항은 업종이 관측되는
    집합에만, 이미지 곱은 이미지도 관측될 때만, 이름 곱은 그 이름 항이 있을 때만, 짝 위험도 곱은 그
    집합의 짝(업종을 뺀 키)일 때만. 꺾인 곱은 이름 없는 집합에만."""
    label = f"risk_model.patterns[{key}]"
    present = pattern_present(key)
    products = [name for name in block["features"] if is_product_term(name)]
    if (products or GOODS_RULE_KEY in block) and "x4" not in present:
        raise ValueError(f"{label}: 곱하기 항·업종 규칙은 업종이 관측되는 집합에만 둔다"
                         f"({products})")
    for name in products:
        pair = PAIR_TERM.match(name)
        if HINGE_TERM.match(name):
            raise ValueError(f"{label}: 꺾인 곱 {name} 은 이름 없는 집합에만 둔다")
        if pair is not None and pair["key"] != goods_pair_key(key, axes):
            raise ValueError(f"{label}: 짝 위험도 항 {name} 의 짝은 {goods_pair_key(key, axes)} "
                             "여야 한다")
        if name in PRODUCT_TERMS and "x2_whole" not in present:
            raise ValueError(f"{label}: 이미지 곱 {name} 은 이미지가 관측되는 집합에만 둔다")
        if name in NAME_PRODUCT_TERMS and name[:-len("×x4")] not in block["features"]:
            raise ValueError(f"{label}: 이름 곱 {name} 의 바탕 항이 없다")
    rule = block.get(GOODS_RULE_KEY)
    if rule is not None and rule != GOODS_RULE_NO_RAISE:
        raise ValueError(f"{label}: {GOODS_RULE_KEY} 는 '{GOODS_RULE_NO_RAISE}' 만 쓴다")
    if block.get("grade_thresholds") is not None:
        _validate_thresholds(block["grade_thresholds"], label, allow_null=False)


def _validate_nameless(data: dict, nameless: object, known: dict) -> None:
    """v1.4 `nameless_patterns` 검증: 키는 패턴 키의 부분집합, 입력 항은 이름에서 나오는 항이 없고
    키의 패턴 축과 맞아야 한다(단조 제약도 집합마다)."""
    axes = data["pattern_axes"]
    valid_keys = pattern_keys(axes)
    if not isinstance(nameless, dict) or not nameless or any(k not in valid_keys for k in nameless):
        raise ValueError(f"risk_model: {NAMELESS_KEY} 의 키는 {valid_keys} 의 부분집합이어야 "
                         "합니다")
    for key, block in nameless.items():
        label = f"risk_model.{NAMELESS_KEY}[{key}]"
        _validate_block(block, label, known)
        derived = sorted((NAME_DERIVED_TERMS | set(NAME_PRODUCT_TERMS)) & set(block["features"]))
        derived += [name for name in block["features"] if PAIR_TERM.match(name)]
        if derived:
            raise ValueError(f"{label}: 이름에서 나오는 항 {derived} 는 둘 수 없습니다")
        present = pattern_present(key)
        for axis in axes:
            if (axis in present) != (axis in block["features"]):
                raise ValueError(f"{label}: 입력의 패턴 축이 키와 다릅니다({axis})")
            if MISS_OF[axis] in block["features"]:
                raise ValueError(f"{label}: 결측 지시변수 {MISS_OF[axis]} 는 둘 수 없습니다")
        if data.get("monotone"):
            for violation in monotone_violations(block["coefficients"]):
                raise ValueError(f"{label}: 단조 제약 위반 — {violation}")
        products = [name for name in block["features"] if is_product_term(name)]
        if products and not {"x2_whole", "x4"} <= set(present):
            raise ValueError(f"{label}: 곱하기 항 {products} 는 이미지·업종이 함께 관측되는 "
                             "집합에만 둔다")
        rule = block.get(GOODS_RULE_KEY)
        if rule is not None and (rule != GOODS_RULE_NO_RAISE or "x4" not in present
                                 or pattern_key([a for a in present if a != "x4"], axes)
                                 not in nameless):
            raise ValueError(f"{label}: {GOODS_RULE_KEY} 는 '{GOODS_RULE_NO_RAISE}' 이고 업종을 뺀 "
                             "이름 없는 집합이 있어야 한다")
        thresholds = block.get("grade_thresholds")
        if thresholds is not None:
            _validate_thresholds(thresholds, label, allow_null=True)


def validate_model(data: dict) -> dict:
    """계수 JSON 검증 — 어긋나면 ValueError. 검증된 사전을 돌려준다."""
    if not isinstance(data, dict):
        raise ValueError("risk_model: JSON 객체가 아닙니다")
    if data.get("version") not in SUPPORTED_VERSIONS:
        raise ValueError(f"risk_model: version 은 {SUPPORTED_VERSIONS} 중 하나여야 합니다")
    known = design_values({})
    _validate_block(data, "risk_model", known)
    if GOODS_RULE_KEY in data or (data.get("patterns") is None and any(
            is_product_term(name) for name in data["features"])):
        raise ValueError("risk_model: 곱하기 항·업종 규칙은 업종이 관측되는 계수 집합에만 둔다")
    coefficients = data["coefficients"]
    thresholds = data.get("grade_thresholds")
    if not isinstance(thresholds, dict) or set(thresholds) != set(GRADE_THRESHOLD_KEYS):
        raise ValueError(f"risk_model: grade_thresholds 키는 {GRADE_THRESHOLD_KEYS} 여야 합니다")
    cuts = [float(thresholds[key]) for key in GRADE_THRESHOLD_KEYS]
    if not all(0.0 < cut <= 1.0 for cut in cuts) or any(a > b for a, b in zip(cuts, cuts[1:])):
        raise ValueError("risk_model: grade_thresholds 는 (0, 1] 안에서 오름차순이어야 합니다")
    versions = data.get(AXIS_VERSIONS_KEY)
    if versions is not None and (
        not isinstance(versions, dict) or set(versions) - {SPELLING_AXIS}
        or versions.get(SPELLING_AXIS, 1) not in SUPPORTED_SPELLING_VERSIONS
    ):
        raise ValueError(f"risk_model: {AXIS_VERSIONS_KEY} 는 {{'{SPELLING_AXIS}': "
                         f"{SUPPORTED_SPELLING_VERSIONS} 중 하나}} 여야 합니다")
    standalone = data.get("standalone_thresholds", {})
    if not isinstance(standalone, dict):
        raise ValueError("risk_model: standalone_thresholds 는 객체여야 합니다")
    axes = {axis for axis, _ in AXIS_INPUTS}
    for axis, tau in standalone.items():
        if axis not in axes:
            raise ValueError(f"risk_model: 단독 임계값의 축 {axis!r} 를 모릅니다")
        if tau is not None and not (isinstance(tau, (int, float)) and 0.0 <= float(tau) <= 1.0):
            raise ValueError(f"risk_model: 단독 임계값 {axis} 는 null 또는 0~1")
    if data.get("monotone"):
        for violation in monotone_violations(coefficients):
            raise ValueError(f"risk_model: 단조 제약 위반 — {violation}")
    rule = data.get("figure_rule")
    if rule is not None:
        if not isinstance(rule, dict) or not isinstance(rule.get("caveat"), str):
            raise ValueError("risk_model: figure_rule 은 caveat 문구를 가진 객체여야 합니다")
        threshold = rule.get("threshold")
        if threshold is not None and not (isinstance(threshold, (int, float))
                                          and 0.0 <= float(threshold) <= 1.0):
            raise ValueError("risk_model: figure_rule.threshold 는 null 또는 0~1")
    logo_floor = data.get(LOGO_FLOOR_KEY)
    if logo_floor is not None and not (isinstance(logo_floor, dict)
                                       and isinstance(logo_floor.get("enabled"), bool)):
        raise ValueError(f"risk_model: {LOGO_FLOOR_KEY} 는 enabled(true/false)를 가진 객체여야 "
                         "합니다")
    goods_cap = data.get(GOODS_CAP_KEY)
    if goods_cap is not None and not (isinstance(goods_cap, dict)
                                      and isinstance(goods_cap.get("enabled"), bool)):
        raise ValueError(f"risk_model: {GOODS_CAP_KEY} 는 enabled(true/false)를 가진 객체여야 "
                         "합니다")
    famous = data.get(FAMOUS_CHECK_KEY)
    if famous is not None:
        if not (isinstance(famous, dict) and isinstance(famous.get("enabled"), bool)):
            raise ValueError(f"risk_model: {FAMOUS_CHECK_KEY} 는 enabled(true/false)를 가진 "
                             "객체여야 합니다")
        if famous["enabled"] and not (
                isinstance(famous.get("version"), str) and famous["version"]
                and isinstance(famous.get("confirmed_sha256"), str)
                and _SHA256.match(famous["confirmed_sha256"])):
            raise ValueError(f"risk_model: {FAMOUS_CHECK_KEY} 를 켜려면 version 과 "
                             "confirmed_sha256(64자리 16진수)이 있어야 합니다")
    weak_run = data.get(WEAK_RUN_KEY)
    if weak_run is not None and not (
            isinstance(weak_run, dict) and isinstance(weak_run.get("version"), int)
            and not isinstance(weak_run.get("version"), bool)
            and weak_run["version"] in SUPPORTED_WEAK_RUN_VERSIONS):
        raise ValueError(f"risk_model: {WEAK_RUN_KEY} 는 version"
                         f"({SUPPORTED_WEAK_RUN_VERSIONS} 중 하나)을 가진 객체여야 합니다")
    if data.get("patterns") is not None:
        _validate_patterns(data, known)
    return data


def weak_run_version(model: dict) -> int:
    """그 모델로 서비스할 때 이름 축에 쓰는 결합 규칙의 약한 토큰열 버전 — `weak_run.version`,
    없으면 1(v0.2–v0.3 부분열). 2 는 두 이름 모두에서 붙어 있는 구간만(식별력 v0.4, 견고성 점검
    R-P0-2)."""
    return int((model.get(WEAK_RUN_KEY) or {}).get("version", 1))


def famous_check_enabled(model: dict) -> bool:
    """계수 JSON 이 유명 상표 확인(엔진이 질의마다 따로 하는 확인 — 설계 §7-14-13)을 켰는가. 키가
    없는 JSON(≤ v1.4.6)은 꺼짐 — 예전 동작 그대로."""
    return bool((model.get(FAMOUS_CHECK_KEY) or {}).get("enabled"))


def famous_check_config(model: dict) -> dict | None:
    """유명 상표 확인 표시(version·confirmed_sha256) — 꺼져 있으면 None."""
    return dict(model[FAMOUS_CHECK_KEY]) if famous_check_enabled(model) else None


def goods_cap_enabled(model: dict) -> bool:
    """계수 JSON 이 업종 상한(업종이 다르면 업종 집합의 최종 등급 ≤ 업종 없는 짝 판단의 등급, §7-13)
    을 켰는가. 키가 없는 JSON(≤ v1.4.5)은 꺼짐 — 예전 동작 그대로."""
    return bool((model.get(GOODS_CAP_KEY) or {}).get("enabled"))


def logo_floor_enabled(model: dict) -> bool:
    """계수 JSON 이 이름 있는 이미지 질의의 "이미지만" 판단 비교(엔진 logo_floor — 견고성 점검
    R-P0-1, 설계 §7-9)를 켰는가. 키가 없는 JSON(≤ v1.4.1)은 꺼짐 — 예전 동작 그대로."""
    return bool((model.get(LOGO_FLOOR_KEY) or {}).get("enabled"))


def monotone_violations(coefficients: dict, tolerance: float = 1e-9) -> list[str]:
    """단조 제약을 어기는 항 설명 목록 — 유사도 축 본체 ≥ 0, 본체 + 교호작용 ≥ 0. x1 은 문자계·요부
    없음 교호작용의 모든 조합(v1.2: 본체, +문자계, +요부없음, +둘 다)에서 ≥ 0. 입력에 없는 축은
    건너뛴다."""
    out = []
    for axis in MONOTONE_AXES:
        if axis not in coefficients:
            continue
        base = float(coefficients.get(axis, 0.0))
        if base < -tolerance:
            out.append(f"{axis} {base}")
        interaction = INTERACTION_OF.get(axis)
        combos = [[]]
        if interaction in coefficients:
            combos = combos + [combo + [interaction] for combo in combos]
        for name in (X1_EXTRA_INTERACTIONS if axis == "x1_d" else ()):
            if name in coefficients:
                combos = combos + [combo + [name] for combo in combos]
        for combo in combos:
            if not combo:
                continue
            total = base + sum(float(coefficients[name]) for name in combo)
            if total < -tolerance:
                out.append(f"{axis} + {' + '.join(combo)} {round(total, 4)}")
    for name, value in coefficients.items():  # 곱하기 항(§7-12) — 계수 ≥ 0
        if is_product_term(name) and float(value) < -tolerance:
            out.append(f"{name} {value}")
    return out


def resolve_model_path(path: str | os.PathLike[str] | None = None, *,
                       x3_scorer: str | None = None, famous_tokens: str | None = None,
                       rules: str | None = None) -> Path:
    """계수 JSON 경로: 인자 > MARKLENS_RISK_MODEL > 되돌리기 설정 조합의 모델(SETTING_MODEL_PATHS —
    x3_scorer 없으면 MARKLENS_X3_SCORER, famous_tokens 없으면 MARKLENS_FAMOUS_TOKENS, rules 없으면
    MARKLENS_RULES; 기본 labse·registry·v1.4.12 = v1.4.12, rules v1.4.11 = v1.4.11, v1.4.10 =
    v1.4.10, v1.4.9 = v1.4.9, legacy = v1.4.8, minilm 이면 v1.4.7)."""
    if path:
        return Path(path)
    env = os.environ.get(ENV_MODEL_PATH, "").strip()
    if env:
        return Path(env)
    return model_path_for(x3_scorer, famous_tokens, rules)


def model_path_for(x3_scorer: str | None = None, famous_tokens: str | None = None,
                   rules: str | None = None) -> Path:
    """되돌리기 설정 조합 → 계수 JSON(SETTING_MODEL_PATHS·RULES_MODEL_PATHS). 비우면 환경 변수,
    그것도 없으면 기본."""
    from .. import rules as rules_module

    scorer = (x3_scorer or os.environ.get(ENV_X3_SCORER, "")).strip().lower() or "labse"
    tokens = (famous_tokens or os.environ.get(ENV_FAMOUS_TOKENS, "")).strip().lower() or "registry"
    if (scorer, tokens) == ("labse", "registry"):
        return RULES_MODEL_PATHS[rules_module.rules_mode(rules)]
    return SETTING_MODEL_PATHS.get((scorer, tokens), DEFAULT_MODEL_PATH)


def rules_of(model: dict) -> str:
    """그 계수 JSON 이 맞춰진 엔진 규칙의 판(v1.4.14·v1.4.13·v1.4.12·v1.4.11·v1.4.10·v1.4.9) —
    엔진이 설정과 맞는지 본다."""
    return RULES_OF_VERSION.get(model.get("version"), "v1.4.9")


def famous_tokens_of(model: dict) -> str:
    """그 계수 JSON 이 맞춰진 유명 예외 낱말의 판(registry·legacy) — 엔진이 설정과 맞는지 본다."""
    return "registry" if model.get("version") in REGISTRY_TOKEN_VERSIONS else "legacy"


def x3_scorer_of(model: dict) -> str:
    """그 계수 JSON 의 관념 단독 규칙 기준값이 맞춰진 관념 점수 방식(labse·minilm) — 엔진이 설정과
    맞는지 확인한다(어긋나면 기동 로그에 경고)."""
    return "labse" if model.get("version") in LABSE_SCALE_VERSIONS else "minilm"


@functools.lru_cache(maxsize=4)
def _load_cached(path_text: str) -> dict:
    return validate_model(json.loads(Path(path_text).read_text(encoding="utf-8")))


def load_model(path: str | os.PathLike[str] | None = None) -> dict:
    """계수 JSON 적재(경로: resolve_model_path — 인자 > MARKLENS_RISK_MODEL > 되돌리기 설정 조합의
    모델 > DEFAULT_MODEL_PATH = shared/model/risk_model_v1.4.9.json). 프로세스 캐시 — 파일을 바꾸면
    서버를 다시 띄운다."""
    return _load_cached(str(resolve_model_path(path)))


def grade_for(prob: float, thresholds: dict) -> str:
    """p 를 4단계로: 하한 이상이면 그 등급(위험 하한 이상 → 위험). 하한이 null 인 등급은 p 로는 닿지
    않는다(이름 없는 입력의 계수 집합에서만 — 그 등급은 단독 규칙으로만 닿는다)."""
    grade = GRADES[0]
    for key in GRADE_THRESHOLD_KEYS:
        cut = thresholds[key]
        if cut is not None and prob >= float(cut):
            grade = key
    return grade


# nameless_search_thresholds.py 가 쓴 이름 없는 하한의 meta method 접두
SEARCH_THRESHOLDS_METHOD = "실제 검색 기준"


class OverwriteRefused(RuntimeError):
    """이름 없는 입력의 실제 검색 기준 하한을 다른 방식으로 덮어쓰려 했다(--force 로만 허용)."""


def search_calibrated(model: dict) -> bool:
    """계수 JSON 의 이름 없는 하한이 실제 검색 기준(§7-4-4)으로 쓰였는가
    (meta.nameless.grade_thresholds.method)."""
    meta = ((model.get("meta") or {}).get("nameless") or {}).get("grade_thresholds") or {}
    return str(meta.get("method") or "").startswith(SEARCH_THRESHOLDS_METHOD)


def check_nameless_overwrite(path: str | os.PathLike[str], *, force: bool = False) -> None:
    """이름 없는 하한을 옛 방식으로 쓰는 스크립트(학습·쉬운 음성 기준 하한)가 쓰기 전에 부른다 —
    대상 JSON 의 meta 에 실제 검색 기준 하한이 있으면 force 없이는 OverwriteRefused. 검색 기준
    스크립트(nameless_search_thresholds.py)는 부르지 않는다."""
    target = Path(path)
    if force or not target.exists():
        return
    try:
        existing = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if isinstance(existing, dict) and search_calibrated(existing):
        raise OverwriteRefused(
            f"{target} 의 이름 없는 하한은 실제 검색 기준(nameless_search_thresholds.py)으로 "
            "쓰였다 — 덮어쓰려면 --force(그 뒤 nameless_search_thresholds.py 를 다시 돌린다)")


def is_nameless_pattern(pattern: str | None) -> bool:
    """RiskResult.pattern 이 이름 없는 계수 집합("noname:…")인가."""
    return bool(pattern) and str(pattern).startswith(NAMELESS_PREFIX)


def nameless_grade_thresholds(model: dict) -> dict[str, dict]:
    """이름 없는 계수 집합의 등급 하한 — {"noname:x2_whole": {"주의": p, "검토 권장": p, "위험": p
    또는 None}, …}. 자기 하한이 없는 집합은 최상위 하한을 쓰므로 그 값을 싣는다."""
    out = {}
    for key, block in (model.get(NAMELESS_KEY) or {}).items():
        thresholds = block.get("grade_thresholds") or model["grade_thresholds"]
        out[NAMELESS_PREFIX + key] = {
            grade: None if thresholds[grade] is None else float(thresholds[grade])
            for grade in GRADE_THRESHOLD_KEYS}
    return out


def grade_thresholds_for(model: dict, pattern: str = "") -> dict:
    """그 계수 집합이 쓰인 입력의 등급 하한. `pattern` 은 RiskResult.pattern("x4"·"noname:x2_whole"
    등). 이름 없는 집합에 자기 `grade_thresholds` 가 있으면 그것, 아니면 최상위 하한."""
    if pattern.startswith(NAMELESS_PREFIX):
        block = (model.get(NAMELESS_KEY) or {}).get(pattern[len(NAMELESS_PREFIX):]) or {}
        if block.get("grade_thresholds"):
            return block["grade_thresholds"]
    elif pattern:
        block = (model.get("patterns") or {}).get(pattern) or {}
        if block.get("grade_thresholds"):  # 이름 있는 업종 집합의 자기 하한(§7-13)
            return block["grade_thresholds"]
    return model["grade_thresholds"]


def named_grade_thresholds(model: dict) -> dict[str, dict]:
    """이름 있는 계수 집합 중 자기 `grade_thresholds` 가 있는 것의 하한 — {"x4": {…}, …}. 없으면
    빈 사전(그 집합들은 최상위 하한을 쓴다)."""
    return {key: {grade: float(block["grade_thresholds"][grade]) for grade in GRADE_THRESHOLD_KEYS}
            for key, block in (model.get("patterns") or {}).items()
            if block.get("grade_thresholds")}


def risk_score(features: dict, model: dict | None = None) -> RiskResult:
    """RiskResult(위험도 p, 등급, 기여도, figure_caveat, pattern). 기여도는 항별 계수×값 +
    "intercept"(기준 절편; 합이 로짓). v1.3 패턴 JSON 이면 입력의 결측 패턴에 맞는 계수 집합을 쓰고
    "miss_pattern" = 패턴 절편 − 기준 절편을 기여도에 둔다(결측 때문에 생긴 로짓 보정 — 엔진의
    missing_adjustment).

    단독 임계값(97후3050 후단): 어느 한 축의 점수가 그 축의 τ 이상이면 등급을 최소 "검토 권장"으로
    올린다(자동 "위험"은 아니다). τ 가 null 인 축은 비활성. 도형 규칙(v1.2, `figure_rule`): 입력
    유형이 도형계면 figure_caveat True(화면 문구는 JSON `caveat`), x2_whole 이 있고 threshold
    이상이면 등급 하한 "검토 권장" — 도형계 쌍이 적어 데이터로 검증하지 못한 제품 규칙(`validated`
    false).
    """
    model = model or load_model()
    values = design_values(features)
    _check_spelling_version(features, values, model)
    key, block = select_pattern(model, values)
    coefficients = block["coefficients"]
    contributions: dict[str, float] = {"intercept": float(model["intercept"])}
    if key:
        contributions["miss_pattern"] = float(block["intercept"]) - float(model["intercept"])
    logit = sum(contributions.values())
    for name in block["features"]:
        term = float(coefficients[name]) * term_value(name, values, model)
        contributions[name] = term
        logit += term
    prob = 1.0 / (1.0 + math.exp(-logit)) if logit > -700 else 0.0
    grade = grade_for(prob, grade_thresholds_for(model, key))
    for axis, tau in (model.get("standalone_thresholds") or {}).items():
        if tau is None:
            continue
        miss = MISS_OF[axis]
        if values[miss] == 0.0 and values[axis] >= float(tau):
            if GRADES.index(grade) < GRADES.index(REVIEW_GRADE):
                grade = REVIEW_GRADE
    figure_caveat = False
    rule = model.get("figure_rule")
    if rule:
        level = mark_type_level(features.get("mark_type", features.get("상표유형")))
        if level in FIGURE_FAMILY:
            figure_caveat = True
            threshold = rule.get("threshold")
            if threshold is not None and values["miss_x2img"] == 0.0 and (
                values["x2_whole"] >= float(threshold)
            ) and GRADES.index(grade) < GRADES.index(REVIEW_GRADE):
                grade = REVIEW_GRADE
    return RiskResult(prob, grade, contributions, figure_caveat, key)


def axis_contributions(contributions: dict[str, float]) -> dict[str, float]:
    """항별 기여도를 축(X1·X2·X3·X4·유형·요부·결측)별로 묶는다 — 결과 화면 "근거 축" 표시용. 절편은
    뺀다."""
    out: dict[str, float] = {}
    for name, value in contributions.items():
        if name == "intercept":
            continue
        axis = term_axis(name) or "기타"
        out[axis] = out.get(axis, 0.0) + value
    return out
