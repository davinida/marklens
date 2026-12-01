// 검색 중 화면의 문구 — 입력 종류(로고·이름·업종)에 맞춘다(UI 평가 P2-3). 화면은 components/LoadingView.tsx.

/** 검색 중 화면의 문구를 고르는 입력의 종류 — 로고가 있으면 로고, 없으면 이름, 둘 다 없으면 업종. */
export type LoadingKind = "image" | "name" | "goods";

// 입력 종류별 문구(UI 평가 P2-3 — 그 전에는 이름만 넣어도 "로고를 분석하고 있어요")
export const LOADING_TEXT: Record<LoadingKind, { title: string; messages: string[] }> = {
  image: {
    title: "로고를 분석하고 있어요",
    messages: [
      "로고의 형태를 읽고 있어요",
      "등록상표와 비교하고 있어요",
      "유사도와 시각 후보 상태를 계산하고 있어요",
    ],
  },
  name: {
    title: "상표 이름을 비교하고 있어요",
    messages: [
      "발음·철자·뜻이 닮은 등록상표를 찾고 있어요",
      "등록상표와 비교하고 있어요",
      "등급을 계산하고 있어요",
    ],
  },
  goods: {
    title: "고른 업종의 상표를 찾고 있어요",
    messages: [
      "업종이 겹치는 등록상표를 찾고 있어요",
      "등록상표와 비교하고 있어요",
      "등급을 계산하고 있어요",
    ],
  },
};

/** 입력 → 문구 종류. */
export function loadingKind(input: {
  hasImage: boolean;
  hasName: boolean;
}): LoadingKind {
  if (input.hasImage) return "image";
  return input.hasName ? "name" : "goods";
}
