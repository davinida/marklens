import type { Metadata } from "next";
// 한글 부분 글꼴(UI 평가 P2-5) — unicode-range 로 나눈 조각 가운데 화면에 나온 글자가 든 것만 내려받는다
import "./fonts/pretendard/pretendard-subset.css";
import "./globals.css";

export const metadata: Metadata = {
  title: "MarkLens — 상표 시각 유사도 비교",
  description:
    "로고 이미지를 올리면 등록상표와의 시각적 유사도를 비교해 드려요. 법적 판단이 아닌 참고 정보예요.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="ko" className="h-full antialiased">
      <body className="min-h-full flex flex-col">{children}</body>
    </html>
  );
}
