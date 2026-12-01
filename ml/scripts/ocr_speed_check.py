"""OCR 시간(한계 정리 S-1) — 크기별 시간, 입력을 줄였을 때 결과가 같은지. KIPRIS 0, 실제 OCR.

    ml/venv/bin/python ml/scripts/ocr_speed_check.py sizes                  # 크기별 OCR 시간
    ml/venv/bin/python ml/scripts/ocr_speed_check.py scale --max-side 480   # 긴 변 상한을 바꿔

이미지 묶음(서비스 업로드 경로 validation.validate_and_decode 로 디코딩 — 거절되면 PIL 그대로):
  대조군_이미지  지어낸 이름 대조군의 이미지 질의 92장(named_search_thresholds_control.json)
  계약_3_도형    계약 v2 §3-2 도형상표 예시(DB 4020240111417)
  심결_이미지    정답 데이터 원문에서 뽑은 표장 이미지 전부(trials/images — 1·2·3차, *_fig 제외)
sizes  OCR(backend ocr._detect_sync — 서비스와 같은 리더·배율)을 이미지마다 한 번씩, 시간·원본
       크기·OCR 입력 크기·판정(글자·text_ratio·fig_ratio·유형·요부·박스 수)을 적는다. 크기 구간별
       중앙값·95분위.
scale  ocr.OCR_MAX_SIDE 를 바꿔 같은 이미지를 다시 — 판정이 sizes 결과와 모두 같은지(글자·면적·
       유형)와 시간. 다르면 그 설정은 넣지 않는다(종료 코드 3).
결과: ~/marklens-archive/measure-dec-20261201/ocr_{sizes,scale_<N>}.json
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ML_ROOT = Path(__file__).resolve().parent.parent
PROJECT_ROOT = ML_ROOT.parent
for _root in (ML_ROOT, PROJECT_ROOT):
    if str(_root) not in sys.path:
        sys.path.insert(0, str(_root))

TRIALS = ML_ROOT / "data" / "trials"
ARCHIVE = Path.home() / "marklens-archive" / "measure-dec-20261201"
FIGURE_EXAMPLE = ML_ROOT / "data" / "images" / "4020240111417.png"
SIZE_BANDS = ((0, 160), (160, 320), (320, 640), (640, 1280), (1280, 10 ** 9))
EXIT_MISMATCH = 3


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _write(name: str, payload: dict) -> None:
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    (ARCHIVE / name).write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n",
                                encoding="utf-8")


def image_sets() -> dict[str, list[tuple[str, Path]]]:
    control = json.loads((TRIALS / "named_search_thresholds_control.json")
                         .read_text(encoding="utf-8"))["대조군"]["이미지"]
    keys = [*control["기준용"], *control["확인용"]]
    trial = sorted(path for path in (TRIALS / "images").glob("*/*.png")
                   if not path.stem.endswith("_fig"))
    return {
        "대조군_이미지": [(key, TRIALS / "images" / key.split(":")[1]
                      / f"{key.split(':')[2]}.png") for key in keys],
        "계약_3_도형": [("4020240111417", FIGURE_EXAMPLE)],
        "심결_이미지": [(f"{p.parent.name}/{p.stem}", p) for p in trial],
    }


def decode(path: Path):
    import io

    from fastapi import HTTPException
    from PIL import Image

    from backend.src.core import validation

    raw = path.read_bytes()
    try:
        return validation.validate_and_decode(raw)
    except HTTPException:
        with Image.open(io.BytesIO(raw)) as source:
            source.load()
            return source.copy()


def run_all(max_side: int | None = None) -> dict[str, list[dict]]:
    from backend.src.core import ocr

    if max_side is not None:
        ocr.OCR_MAX_SIDE = max_side
    ocr._get_reader().readtext(__import__("numpy").full((160, 160, 3), 255, "uint8"))  # 데우기
    out: dict[str, list[dict]] = {}
    for label, items in image_sets().items():
        rows = []
        for key, path in items:
            image = decode(path)
            width, height = image.size
            scale = ocr._ocr_scale(width, height)
            started = time.perf_counter()
            found = ocr._detect_sync(image)
            elapsed = (time.perf_counter() - started) * 1000
            rows.append({"키": key, "폭": width, "높이": height,
                         "OCR_긴_변": round(max(width, height) * scale),
                         "ms": round(elapsed, 1), "글자": found.text,
                         "text_ratio": found.text_ratio, "fig_ratio": found.fig_ratio,
                         "유형": found.kind, "요부": found.dominant, "박스": found.boxes})
        out[label] = rows
        print(label, len(rows), flush=True)
    return out


def summary(rows: list[dict]) -> dict:
    def stats(values: list[float]) -> dict:
        if not values:
            return {"수": 0}
        ordered = sorted(values)
        return {"수": len(ordered), "중앙값_ms": round(statistics.median(ordered), 1),
                "p95_ms": round(ordered[int(0.95 * (len(ordered) - 1))], 1),
                "최대_ms": round(ordered[-1], 1)}

    by_size = {}
    for low, high in SIZE_BANDS:
        label = f"원본 긴 변 {low}–{high if high < 10 ** 9 else '∞'}"
        by_size[label] = stats([r["ms"] for r in rows
                                if low <= max(r["폭"], r["높이"]) < high])
    by_boxes = {}
    for low, high in ((0, 1), (1, 3), (3, 6), (6, 10 ** 9)):
        by_boxes[f"박스 {low}–{high if high < 10 ** 9 else '∞'}"] = stats(
            [r["ms"] for r in rows if low <= r["박스"] < high])
    return {"전체": stats([r["ms"] for r in rows]), "원본_크기별": by_size,
            "글자_박스_수별": by_boxes}


def command_sizes(args) -> int:
    from backend.src.core import ocr

    rows = run_all()
    payload = {"시각": _now(), "OCR_MAX_SIDE": ocr.OCR_MAX_SIDE,
               "묶음": {label: summary(items) for label, items in rows.items()},
               "모두": summary([r for items in rows.values() for r in items]), "이미지별": rows}
    _write("ocr_sizes.json", payload)
    print(json.dumps({k: v for k, v in payload.items() if k != "이미지별"}, ensure_ascii=False,
                     indent=1))
    return 0


def command_scale(args) -> int:
    base = json.loads((ARCHIVE / "ocr_sizes.json").read_text(encoding="utf-8"))["이미지별"]
    rows = run_all(args.max_side)
    fields = ("글자", "text_ratio", "fig_ratio", "유형", "요부")
    payload: dict = {"시각": _now(), "OCR_MAX_SIDE": args.max_side, "묶음": {}}
    total = 0
    for label, items in rows.items():
        before = {r["키"]: r for r in base[label]}
        diff = [{"키": r["키"], **{f: [before[r["키"]][f], r[f]] for f in fields
                                  if before[r["키"]][f] != r[f]}}
                for r in items if any(before[r["키"]][f] != r[f] for f in fields)]
        type_diff = sum(1 for r in items if before[r["키"]]["유형"] != r["유형"])
        payload["묶음"][label] = {"이미지": len(items), "판정_다름": len(diff),
                                "유형_다름": type_diff, "다른_예": diff[:8],
                                "시간_전": summary(base[label])["전체"],
                                "시간_후": summary(items)["전체"]}
        total += len(diff)
    _write(f"ocr_scale_{args.max_side}.json", payload)
    print(json.dumps(payload, ensure_ascii=False, indent=1))
    return 0 if total == 0 else EXIT_MISMATCH


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("sizes")
    scale = sub.add_parser("scale")
    scale.add_argument("--max-side", type=int, required=True)
    args = parser.parse_args(argv)
    return {"sizes": command_sizes, "scale": command_scale}[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
