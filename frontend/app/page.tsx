"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import ErrorView from "@/components/ErrorView";
import LoadingView from "@/components/LoadingView";
import ResultViewV2 from "@/components/ResultViewV2";
import SearchForm, {
  type MarkTypeOverride,
  type SearchDraft,
  type SearchFormValue,
} from "@/components/SearchForm";
import { ANNOUNCE_TEXT, moveFocus, resultAnnouncement, type FocusTarget } from "@/lib/announce";
import { searchV2, type SearchV2Response } from "@/lib/api";
import { loadingKind } from "@/lib/loading";
import { hasLargeMargin, marginOf } from "@/lib/margin";
import { useObjectUrl } from "@/lib/useObjectUrl";

type Phase =
  | { name: "idle" }
  | { name: "loading" }
  | { name: "result"; data: SearchV2Response }
  | { name: "error"; error: unknown };

export default function Home() {
  const [phase, setPhase] = useState<Phase>({ name: "idle" });
  const [draft, setDraft] = useState<SearchDraft | null>(null);
  const requestRef = useRef<AbortController | null>(null);
  const generationRef = useRef(0);
  const previousPhaseRef = useRef(phase.name);
  // 화면이 바뀔 때 포커스를 둘 곳(§4-10) — 입력 화면으로 돌아가는 버튼이 가리키는 칸(이름 칸·로고 고르기).
  // 따로 정하지 않으면 그 화면의 제목이다.
  const focusTargetRef = useRef<FocusTarget>("heading");
  // 화면 낭독기용 알림 한 줄 — 사용자가 검색을 실행했을 때만 채운다(처음 열었을 때는 비어 있다).
  const [announcement, setAnnouncement] = useState("");
  const queryPreview = useObjectUrl(phase.name === "idle" ? null : draft?.file ?? null);

  const cancelCurrentRequest = useCallback(() => {
    generationRef.current += 1;
    requestRef.current?.abort();
    requestRef.current = null;
  }, []);

  useEffect(() => cancelCurrentRequest, [cancelCurrentRequest]);

  useEffect(() => {
    if (previousPhaseRef.current === phase.name) return;
    previousPhaseRef.current = phase.name;
    // 화면이 바뀐 것은 사용자가 검색이나 버튼을 실행했을 때뿐이다 — 처음 그릴 때는 여기까지 오지 않는다.
    const frame = requestAnimationFrame(() => {
      const target = focusTargetRef.current;
      focusTargetRef.current = "heading";
      moveFocus(target);
    });
    return () => cancelAnimationFrame(frame);
  }, [phase.name]);

  const runSearch = useCallback(async (value: SearchFormValue) => {
    requestRef.current?.abort();
    const controller = new AbortController();
    requestRef.current = controller;
    const generation = ++generationRef.current;
    setDraft({
      file: value.file ?? null,
      markName: value.markName,
      topK: value.topK,
      nameCheck: value.nameCheck ?? null,
      phonetic: value.phonetic ?? null,
      semantic: value.semantic ?? null,
      goods: value.goods ?? null,
      // 이번 제출 한 번에만 쓰는 값이라 draft 에는 남기지 않는다("유형 고치기" 재진입과 구분).
      typeOverride: null,
      // 사용자가 직접 제출한 이름이니 "방금 OCR이 채운 값" 힌트는 끈다.
      nameFromSuggestion: false,
    });
    setAnnouncement(ANNOUNCE_TEXT.searching);
    setPhase({ name: "loading" });

    try {
      const data = await searchV2(
        {
          image: value.file ?? null,
          name: value.markName,
          goodsCodes: value.goodsCodes,
          typeOverride: value.typeOverride ?? null,
        },
        value.topK,
        value.turnstileToken,
        controller.signal,
      );
      if (generation === generationRef.current) {
        setAnnouncement(resultAnnouncement(data.overall.grade));
        setPhase({ name: "result", data });
      }
    } catch (error) {
      if (!controller.signal.aborted && generation === generationRef.current) {
        // 오류 문장은 오류 화면의 role="alert" 가 바로 알린다 — 같은 말을 두 번 하지 않게 비운다.
        setAnnouncement("");
        setPhase({ name: "error", error });
      }
    } finally {
      if (generation === generationRef.current) requestRef.current = null;
    }
  }, []);

  const edit = useCallback(() => {
    cancelCurrentRequest();
    setAnnouncement("");
    setPhase({ name: "idle" });
  }, [cancelCurrentRequest]);

  // 설명적 이름 안내의 "다른 이름으로 다시 확인하기" — 입력(이미지·이름·지정상품)을 그대로 둔 채 입력
  // 화면으로 돌아가 이름 칸을 고르게 한다. 자동으로 다시 검색하지 않는다(유형 고치기와 같은 흐름).
  const rename = useCallback(() => {
    cancelCurrentRequest();
    focusTargetRef.current = "name";
    setAnnouncement("");
    setPhase({ name: "idle" });
  }, [cancelCurrentRequest]);

  const reset = useCallback(() => {
    cancelCurrentRequest();
    setDraft(null);
    setAnnouncement("");
    setPhase({ name: "idle" });
  }, [cancelCurrentRequest]);

  // 사진 안내의 "로고 파일로 다시 하기"(UI 평가 P1-10) — 이름·업종은 그대로 두고 올린 사진만 비운 채 입력
  // 화면으로 돌아가 로고 고르기 버튼에 포커스를 둔다. 바로 다시 검색하지 않는다.
  const retryWithLogo = useCallback(() => {
    cancelCurrentRequest();
    focusTargetRef.current = "logo";
    setDraft((current) => (current ? { ...current, file: null, typeOverride: null } : current));
    setAnnouncement("");
    setPhase({ name: "idle" });
  }, [cancelCurrentRequest]);

  // 결과 화면의 "다른 로고 비교하기" — 처음 상태의 입력 화면으로 돌아가 로고 고르기 버튼에 포커스를 둔다.
  const resetToLogo = useCallback(() => {
    focusTargetRef.current = "logo";
    reset();
  }, [reset]);

  // "유형 고치기"·"상표명으로 넣기" — 입력 화면으로 돌아가 다음 제출에서만 쓸 값을 draft 에 채운다.
  // 자동으로 다시 검색하지 않는다(API 계약 v2 §4-5) — 사용자가 확인하고 직접 제출해야 새 Turnstile
  // 토큰을 받아 재요청한다.
  const retypeTo = useCallback(
    (type: "문자" | "도형" | "결합") => {
      cancelCurrentRequest();
      setDraft((current) => (current ? { ...current, typeOverride: type } : current));
      setAnnouncement("");
      setPhase({ name: "idle" });
    },
    [cancelCurrentRequest],
  );
  const useSuggestedName = useCallback(
    (name: string) => {
      cancelCurrentRequest();
      setDraft((current) =>
        current ? { ...current, markName: name, nameFromSuggestion: true } : current,
      );
      focusTargetRef.current = "name";
      setAnnouncement("");
      setPhase({ name: "idle" });
    },
    [cancelCurrentRequest],
  );

  // 로고만 넣은 결과의 "이름 넣고 다시 확인하기"(§4-9) — 입력 화면으로 돌아가 이름 칸에 포커스를 둔다.
  // 로고에서 읽은 글자가 오면 이름 칸에 채운다(틀릴 수 있어 바로 검색하지 않는다). 로고·업종은 draft 에
  // 그대로 있고, 사용자가 고친 유형(응답의 query_type.source 가 user)은 다음 제출에도 쓰게 다시 채운다.
  const addName = useCallback(
    (name: string | null) => {
      cancelCurrentRequest();
      focusTargetRef.current = "name";
      setAnnouncement("");
      const queryType = phase.name === "result" ? phase.data.overall.query_type : null;
      const keptType: MarkTypeOverride | null =
        queryType?.source === "user"
          ? queryType.type.startsWith("결합")
            ? "결합"
            : (queryType.type as MarkTypeOverride)
          : null;
      setDraft((current) =>
        current
          ? {
              ...current,
              ...(name !== null ? { markName: name, nameFromSuggestion: true } : {}),
              typeOverride: keptType,
            }
          : current,
      );
      setPhase({ name: "idle" });
    },
    [cancelCurrentRequest, phase],
  );

  return (
    <div className="flex min-h-dvh flex-col">
      <header className="sticky top-0 z-10 border-b border-line/80 bg-bg/90 backdrop-blur">
        <div className="mx-auto flex h-14 w-full max-w-[1080px] items-center justify-between px-5">
          <button
            type="button"
            onClick={reset}
            className="press rounded-sm px-1 py-2 text-[17px] font-extrabold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-dark"
            aria-label="MarkLens 처음 화면으로"
          >
            Mark<span className="text-blue-dark">Lens</span>
          </button>
          <span className="rounded-full bg-low-bg px-2.5 py-1 text-[11px] font-bold text-sub">
            연구 베타 · 시각 비교
          </span>
        </div>
      </header>

      <main
        className={`mx-auto w-full flex-1 px-4 pb-16 pt-4 transition-[max-width] ${
          phase.name === "result"
            ? "max-w-[1080px]"
            : phase.name === "idle"
              ? "max-w-[560px] min-[1400px]:max-w-[1080px]"
              : "max-w-[560px]"
        }`}
      >
        {/* 화면 낭독기용 알림(§4-10) — 화면에는 보이지 않는다. 화면이 바뀌어도 이 줄은 그대로 남아 있어야 읽힌다. */}
        <p
          role="status"
          aria-live="polite"
          aria-atomic="true"
          data-testid="page-announcement"
          className="sr-only"
        >
          {announcement}
        </p>
        {phase.name === "idle" && (
          <SearchForm onSubmit={runSearch} initialValue={draft} />
        )}
        {phase.name === "loading" && (
          <LoadingView
            queryPreview={queryPreview}
            onCancel={edit}
            kind={loadingKind({
              hasImage: Boolean(draft?.file),
              hasName: Boolean(draft?.markName),
            })}
          />
        )}
        {phase.name === "result" && (
          <ResultViewV2
            result={phase.data}
            queryPreview={queryPreview}
            largeMargin={hasLargeMargin(marginOf(draft?.file))}
            queryHasName={Boolean(draft?.markName)}
            queryName={draft?.markName ?? null}
            onReset={resetToLogo}
            onRename={rename}
            onRetypeTo={retypeTo}
            onUseSuggestedName={useSuggestedName}
            onAddName={addName}
            onRetryLogo={retryWithLogo}
            query={
              draft
                ? {
                    name: draft.markName,
                    logo: queryPreview,
                    goods: (draft.goods ?? []).map((good) => good.name),
                  }
                : null
            }
          />
        )}
        {phase.name === "error" && (
          <ErrorView error={phase.error} onEdit={edit} onReset={reset} />
        )}
      </main>

      <footer className="pb-8 text-center text-[11px] text-sub">
        MarkLens · 선행 시각 후보 비교를 위한 연구 도구
      </footer>
    </div>
  );
}
