import { describe, expect, it } from "vitest";
import {
  MARGIN_NOTICE_FRACTION,
  hasLargeMargin,
  marginOf,
  rememberMargin,
  uniformMarginFraction,
} from "@/lib/margin";

/** 가로·세로 size 의 흰 바탕에 안쪽 상자(x0–x1, y0–y1)만 검게 칠한 RGBA 배열. */
function boxImage(size: number, x0: number, x1: number, y0: number, y1: number) {
  const data = new Uint8ClampedArray(size * size * 4).fill(255);
  for (let y = y0; y <= y1; y += 1) {
    for (let x = x0; x <= x1; x += 1) {
      const offset = (y * size + x) * 4;
      data[offset] = 0;
      data[offset + 1] = 0;
      data[offset + 2] = 0;
    }
  }
  return data;
}

describe("uniformMarginFraction (한계 정리 M-19 ③)", () => {
  it("measures the uniform border around a box", () => {
    // 100×100 에 가운데 50×50 상자 — 여백 1 − 2500/10000 = 0.75
    expect(uniformMarginFraction(boxImage(100, 25, 74, 25, 74), 100, 100)).toBeCloseTo(0.75, 5);
    // 여백 없는 그림에 둘레 30% 씩 흰 여백만 더한 꼴(1.6배 캔버스) — 여백 1 − 1/2.56 ≈ 0.61 → 기준(DB
    // 90분위 0.856) 아래라 안내 없음. 견고성 점검의 흰 여백 30% 로고(0.720 — Chromium 측정)도 안내 없음
    const padded = uniformMarginFraction(boxImage(160, 30, 129, 30, 129), 160, 160);
    expect(padded).toBeCloseTo(1 - 1 / 2.56, 2);
    expect(hasLargeMargin(padded)).toBe(false);
    expect(hasLargeMargin(uniformMarginFraction(boxImage(100, 25, 74, 25, 74), 100, 100))).toBe(false);
    // 가운데 30×30 상자(여백 0.91)는 안내
    expect(hasLargeMargin(uniformMarginFraction(boxImage(100, 35, 64, 35, 64), 100, 100))).toBe(true);
    expect(MARGIN_NOTICE_FRACTION).toBe(0.856);
    expect(hasLargeMargin(0.72)).toBe(false);
    expect(hasLargeMargin(0.86)).toBe(true);
  });

  it("does not flag a tight crop, a non-uniform background or a blank image", () => {
    expect(uniformMarginFraction(boxImage(100, 2, 97, 2, 97), 100, 100)).toBeLessThan(
      MARGIN_NOTICE_FRACTION,
    );
    const corner = boxImage(100, 25, 74, 25, 74);
    corner.set([0, 0, 0, 255], (99 * 100 + 99) * 4); // 오른쪽 아래 모서리만 다른 색
    expect(uniformMarginFraction(corner, 100, 100)).toBe(0);
    expect(uniformMarginFraction(new Uint8ClampedArray(10 * 10 * 4).fill(255), 10, 10)).toBe(0);
    expect(hasLargeMargin(null)).toBe(false);
  });

  it("remembers the value per file", () => {
    const file = new File([new Uint8Array([1])], "logo-crop.webp", { type: "image/webp" });
    expect(marginOf(file)).toBeNull();
    rememberMargin(file, 0.6);
    expect(marginOf(file)).toBe(0.6);
    expect(marginOf(null)).toBeNull();
  });
});
