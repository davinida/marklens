"""운영 배포 템플릿의 요청 한도 정합성 — 저장소 파일만 읽는다(서버·Docker 불필요).

운영 구성은 브라우저 → nginx gateway → Next BFF → FastAPI 라, 백엔드 한도(slowapi, 원격 IP
기준)에는 모든 요청이 BFF 한 곳의 IP 로 보인다.
- 백엔드 한도는 사이트 전체 백스톱이다 — Settings 의 `*_rate_limit` 마다 compose.production.yml
  backend environment 에 운영값이 있어야 한다(빠지면 개발 기본값이 사이트 전체 상한이 된다).
- 사용자별 한도는 gateway(deploy/nginx.conf)의 limit_req 만 건다 — BFF 가 백엔드로 중계하는
  경로마다 limit_req location 이 있고, 쓰는 존이 limit_req_zone 으로 선언돼 있어야 한다.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from backend.src.core import config

REPO_ROOT = Path(__file__).resolve().parents[2]
COMPOSE = REPO_ROOT / "compose.production.yml"
NGINX = REPO_ROOT / "deploy" / "nginx.conf"

# BFF(frontend/app/api/**)가 한도 있는 백엔드 경로로 중계하는 요청 경로. /api/health 는 한도 없는
# /health, /api/turnstile-config 는 백엔드를 부르지 않으므로 뺀다(location / 의 연결 수 제한만).
RELAYED_PATHS = (
    "/api/search/v2",
    "/api/name-check",
    "/api/phonetic-search",
    "/api/semantic-search",
    "/api/goods/",
    "/api/images/",
)

_LOCATION = re.compile(r"^\s*location\s+(?:(?:=|\^~|~\*?)\s+)?(\S+)\s*\{")
_LIMIT_REQ = re.compile(r"^\s*limit_req\s+zone=([\w-]+)")
_LIMIT_REQ_ZONE = re.compile(r"^\s*limit_req_zone\s+\S+\s+zone=([\w-]+):\d+[kKmM]?\s")
# compose 값의 `${VAR:-기본값}` — 기본값을 꺼내 형식을 본다
_INTERPOLATION = re.compile(r"^\$\{[A-Z0-9_]+:-(.+)\}$")


def _rate_limit_envs() -> set[str]:
    """Settings 에서 이름이 `_rate_limit` 로 끝나는 필드의 환경변수 이름."""
    return {
        str(field.validation_alias)
        for name, field in config.Settings.model_fields.items()
        if name.endswith("_rate_limit")
    }


def _compose_backend_env() -> dict[str, str]:
    doc = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    env = doc["services"]["backend"]["environment"]
    assert isinstance(env, dict), "backend environment 는 키: 값 꼴이어야 한다"
    return {str(key): str(value) for key, value in env.items()}


def _nginx_limits() -> tuple[dict[str, set[str]], set[str]]:
    """(limit_req 가 걸린 location 경로 → 그 location 이 쓰는 존, limit_req_zone 으로 선언된 존)."""
    located: dict[str, set[str]] = {}
    declared: set[str] = set()
    depth = 0
    stack: list[tuple[int, str]] = []  # (location 이 열린 깊이, 경로)
    for raw in NGINX.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0]
        if m := _LIMIT_REQ_ZONE.match(line):
            declared.add(m.group(1))
        elif m := _LOCATION.match(line):
            stack.append((depth, m.group(1)))
        elif (m := _LIMIT_REQ.match(line)) and stack:
            located.setdefault(stack[-1][1], set()).add(m.group(1))
        depth += line.count("{") - line.count("}")
        while stack and depth <= stack[-1][0]:
            stack.pop()
    assert depth == 0, "nginx.conf 의 중괄호 짝이 맞지 않는다"
    return located, declared


def test_every_backend_rate_limit_has_a_production_backstop():
    envs = _rate_limit_envs()
    assert "MARKLENS_SEARCH_RATELIMIT" in envs and len(envs) >= 6
    compose_env = _compose_backend_env()
    missing = sorted(envs - compose_env.keys())
    assert not missing, (
        "운영 compose backend environment 에 없는 한도 — BFF 뒤에서는 기본값이 사이트 전체 "
        "상한이 된다: " + ", ".join(missing)
    )
    # 운영값(`${VAR:-기본값}` 이면 기본값)이 Settings 의 한도 형식 검사를 통과해야 한다
    for env in sorted(envs):
        value = compose_env[env]
        m = _INTERPOLATION.match(value)
        config.Settings(**{env: m.group(1) if m else value})


def test_gateway_limits_every_relayed_route():
    located, _ = _nginx_limits()
    for path in RELAYED_PATHS:
        assert (REPO_ROOT / "frontend" / "app" / path.strip("/")).is_dir(), path
    missing = [path for path in RELAYED_PATHS if path not in located]
    assert not missing, (
        "gateway 에 사용자별 limit_req 가 없는 중계 경로(location / 의 연결 수 제한만 받는다): "
        + ", ".join(missing)
    )


def test_gateway_limit_zones_are_declared():
    located, declared = _nginx_limits()
    used = set().union(*located.values())
    assert used, "limit_req 를 쓰는 location 이 없다"
    undeclared = sorted(used - declared)
    assert not undeclared, "limit_req_zone 으로 선언되지 않은 존: " + ", ".join(undeclared)
