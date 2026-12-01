import type { Metadata } from "next";
// 한글 부분 글꼴(UI 평가 P2-5) — unicode-range 로 나눈 조각 가운데 화면에 나온 글자가 든 것만 내려받는다
import "./fonts/pretendard/pretendard-subset.css";
import "./globals.css";

// 콘텐츠 보안 정책의 nonce 는 요청마다 다르다 — Next 가 인라인 스크립트에 nonce 를 붙이려면 페이지를 요청마다
// 그려야 한다(proxy.ts·lib/csp.ts, 견고성 점검 R-P2-5)
export const dynamic = "force-dynamic";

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
