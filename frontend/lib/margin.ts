/**
 * 자른 로고의 균일한 여백 — 둘레에 한 가지 색만 있는 띠가 넓으면 결과 화면에 "여백을 잘라 다시 해 보세요"
 * 안내를 띄운다(v1.4.14 의 화면 안내, 한계 정리 M-19 ③·견고성 점검 R-P2-7: 같은 로고에 흰 여백 30% 를
 * 더하면 위험 0.634 → 검토 권장 0.551). 화면에서만 계산하고 요청·응답·판정은 그대로다 — 색인의 전처리는
 * 바꾸지 않는다.
 *
 * 규칙(측정 전에 고정, 통합 모델 설계 §7-24): 네 모서리 화소가 기준색(왼쪽 위)과 MARGIN_TOLERANCE 안이면
 * 바탕이 균일한 것으로 보고, 가장자리에서 안쪽으로 한 줄씩 — 그 줄의 화소 MARGIN_ROW_SHARE 이상이 기준색과
 * MARGIN_TOLERANCE 안이면 여백 줄 — 세어 남는 안쪽 상자를 구한다. 여백 비율 = 1 − 안쪽 넓이 / 전체 넓이가
 * MARGIN_NOTICE_FRACTION 이상이면 안내. 이미지 전체가 한 색이면(안쪽 상자 없음) 여백 문제가 아니라 안내하지
 * 않는다. 크기는 긴 변 MARGIN_SAMPLE_MAX 로 줄인 사본에서 잰다.
 *
 * 기준값(2026-12-02 사람 결정, 결과를 본 뒤): 등록상표 이미지 1,469장의 여백 비율 90분위(0.856) — 여백이
 * 등록 이미지의 보통 범위(중앙값 0.487·90분위 0.856)보다 유난히 넓을 때만 띄운다. 처음 기준 0.5 는 등록 로고를
 * 그대로 올리면 48.8% 에 떠 너무 잦았고(그때는 색인의 같은 그림도 여백이 비슷해 자르라는 조언이 맞지 않음), 목표
 * 사례(흰 여백 30% 로고 0.720)를 지키려던 0.70 도 그 사례가 보통 범위 안이라 거뒀다.
 */

export const MARGIN_NOTICE_FRACTION = 0.856;
export const MARGIN_TOLERANCE = 24;
export const MARGIN_ROW_SHARE = 0.99;
export const MARGIN_SAMPLE_MAX = 256;

export const MARGIN_NOTICE_TEXT =
  "로고 둘레의 빈 여백이 넓어요. 여백을 잘라 다시 해 보세요 — 여백이 넓으면 같은 로고도 등급이 달라질 수 있어요.";

function near(data: ArrayLike<number>, offset: number, reference: readonly number[]): boolean {
  for (let channel = 0; channel < 4; channel += 1) {
    if (Math.abs(data[offset + channel] - reference[channel]) > MARGIN_TOLERANCE) return false;
  }
  return true;
}

/** RGBA 화소 배열(가로·세로)의 균일한 여백 비율 0–1. 바탕이 균일하지 않으면 0. */
export function uniformMarginFraction(
  data: ArrayLike<number>,
  width: number,
  height: number,
): number {
  if (width < 1 || height < 1 || data.length < width * height * 4) return 0;
  const reference = [data[0], data[1], data[2], data[3]];
  const corners = [0, width - 1, (height - 1) * width, height * width - 1];
  if (!corners.every((index) => near(data, index * 4, reference))) return 0;

  const rowIsMargin = (y: number, left: number, right: number) => {
    let hits = 0;
    for (let x = left; x <= right; x += 1) if (near(data, (y * width + x) * 4, reference)) hits += 1;
    return hits >= MARGIN_ROW_SHARE * (right - left + 1);
  };
  const columnIsMargin = (x: number, top: number, bottom: number) => {
    let hits = 0;
    for (let y = top; y <= bottom; y += 1) if (near(data, (y * width + x) * 4, reference)) hits += 1;
    return hits >= MARGIN_ROW_SHARE * (bottom - top + 1);
  };

  let top = 0;
  let bottom = height - 1;
  let left = 0;
  let right = width - 1;
  while (top <= bottom && rowIsMargin(top, 0, width - 1)) top += 1;
  if (top > bottom) return 0; // 한 색뿐인 이미지 — 여백 문제가 아니다
  while (bottom > top && rowIsMargin(bottom, 0, width - 1)) bottom -= 1;
  while (left <= right && columnIsMargin(left, top, bottom)) left += 1;
  while (right > left && columnIsMargin(right, top, bottom)) right -= 1;
  const inner = Math.max(0, right - left + 1) * Math.max(0, bottom - top + 1);
  return 1 - inner / (width * height);
}

export function hasLargeMargin(fraction: number | null | undefined): boolean {
  return typeof fraction === "number" && fraction >= MARGIN_NOTICE_FRACTION;
}

// 자른 파일마다 잰 값 — 파일 객체를 열쇠로(파일이 없어지면 함께 사라진다)
const measured = new WeakMap<File, number>();

export function rememberMargin(file: File, fraction: number): void {
  measured.set(file, fraction);
}

export function marginOf(file: File | null | undefined): number | null {
  return file ? (measured.get(file) ?? null) : null;
}

/** 캔버스(자른 결과)의 여백 비율 — 긴 변 MARGIN_SAMPLE_MAX 로 줄인 사본에서. 잴 수 없으면 null. */
export function measureCanvasMargin(canvas: HTMLCanvasElement): number | null {
  try {
    const scale = Math.min(1, MARGIN_SAMPLE_MAX / Math.max(canvas.width, canvas.height));
    const sample = document.createElement("canvas");
    sample.width = Math.max(1, Math.round(canvas.width * scale));
    sample.height = Math.max(1, Math.round(canvas.height * scale));
    const context = sample.getContext("2d");
    if (!context) return null;
    context.drawImage(canvas, 0, 0, sample.width, sample.height);
    const { data } = context.getImageData(0, 0, sample.width, sample.height);
    return uniformMarginFraction(data, sample.width, sample.height);
  } catch {
    return null; // 잴 수 없으면 안내하지 않는다(검색은 그대로)
  }
}
