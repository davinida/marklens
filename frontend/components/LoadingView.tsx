"use client";

import { useEffect, useState } from "react";
import { Store, Type } from "lucide-react";
import { LOADING_TEXT, type LoadingKind } from "@/lib/loading";

export default function LoadingView({
  queryPreview,
  onCancel,
  kind = "image",
}: {
  queryPreview: string | null;
  onCancel: () => void;
  kind?: LoadingKind;
}) {
  const [idx, setIdx] = useState(0);
  const text = LOADING_TEXT[kind];

  useEffect(() => {
    const timer = setInterval(
      () => setIdx((current) => (current + 1) % text.messages.length),
      1800,
    );
    return () => clearInterval(timer);
  }, [text]);

  return (
    <section
      aria-labelledby="loading-title"
      aria-busy="true"
      className="rise flex flex-col items-center gap-6 rounded-lg bg-card px-6 py-16"
    >
      <div className="scan-pulse flex h-24 w-24 items-center justify-center rounded-full border-2 border-blue-dark bg-blue-bg">
        {queryPreview ? (
          // eslint-disable-next-line @next/next/no-img-element -- local blob preview
          <img
            src={queryPreview}
            alt="분석 중인 로고"
            className="h-16 w-16 rounded-full bg-white object-contain"
          />
        ) : kind === "goods" ? (
          <Store aria-hidden size={34} strokeWidth={1.8} className="text-blue-dark" />
        ) : (
          <Type aria-hidden size={34} strokeWidth={1.8} className="text-blue-dark" />
        )}
      </div>
      <div className="text-center">
        <h1
          id="loading-title"
          data-phase-heading
          tabIndex={-1}
          className="text-[18px] font-extrabold outline-none"
        >
          {text.title}
        </h1>
        <p aria-hidden className="mt-2 text-[14px] font-semibold text-sub">
          {text.messages[idx % text.messages.length]}
        </p>
        <p className="mt-1.5 text-[13px] text-sub">보통 몇 초면 끝나요.</p>
      </div>
      <div className="flex gap-1.5" aria-hidden>
        <span className="loading-dot h-2 w-2 rounded-full bg-blue-dark" />
        <span className="loading-dot h-2 w-2 rounded-full bg-blue-dark" />
        <span className="loading-dot h-2 w-2 rounded-full bg-blue-dark" />
      </div>
      <button
        type="button"
        onClick={onCancel}
        className="press rounded-md bg-low-bg px-5 py-2.5 text-[13px] font-bold text-sub"
      >
        취소하고 입력으로 돌아가기
      </button>
      {/* 검색 중이라는 알림은 page.tsx 의 알림 한 줄("검색하고 있어요")이 한 번 낸다(§4-10) — 여기서 또 알리지 않는다 */}
      <span className="sr-only">{text.title}.</span>
    </section>
  );
}
