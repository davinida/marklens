"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { RotateCcw, Shapes } from "lucide-react";
import GoodsPicker from "@/components/GoodsPicker";
import ImageCropDialog from "@/components/ImageCropDialog";
import NameCheckPanel from "@/components/NameCheckPanel";
import PhoneticMatchesSection, {
  type PhoneticPhase,
} from "@/components/PhoneticMatchesSection";
import SemanticMatchesSection, {
  type SemanticPhase,
} from "@/components/SemanticMatchesSection";
import TurnstileWidget, {
  type TurnstileHandle,
} from "@/components/TurnstileWidget";
import {
  ApiError,
  checkTrademarkName,
  searchPhonetic,
  searchSemantic,
} from "@/lib/api";
import type {
  NameCheckResult,
  PhoneticSearchResponse,
  SemanticSearchResponse,
} from "@/lib/contracts";
import { goodsCodeUnion, type SelectedGood } from "@/lib/goods";
import { DAMAGED_FILE_MESSAGE, decodesFully } from "@/lib/imageFile";
import { josaEuroRo } from "@/lib/josa";
import { cleanInputName } from "@/lib/markName";
import { nameCheckFailureMessage } from "@/lib/resultExtras";
import { useObjectUrl } from "@/lib/useObjectUrl";

const ACCEPTED = ["image/png", "image/jpeg", "image/webp"];
const MAX_BYTES = 10 * 1024 * 1024;
const TOP_K_OPTIONS = [5, 10, 20] as const;

export type MarkTypeOverride = "문자" | "도형" | "결합";

/** 결과 화면의 "유형 고치기"로 돌아왔을 때 입력 화면 위의 띠(UI 평가 P1-2). */
export function retypeBannerText(type: MarkTypeOverride): string {
  return `유형을 ${type}${josaEuroRo(type)} 바꿔 다시 비교해요`;
}
export const RETYPE_UNDO = "되돌리기";

export interface SearchDraft {
  /** API 계약 v2: image·markName·지정상품 중 하나 이상이면 제출 가능(이미지 필수 아님). */
  file?: File | null;
  markName: string;
  topK: number;
  nameCheck?: NameCheckResult | null;
  phonetic?: PhoneticSearchResponse | null;
  semantic?: SemanticSearchResponse | null;
  /** 지정상품 선택(프론트-6). 이름 확인·검색을 거쳐도 유지되고 폼 초기화(다른 로고 비교하기)에서만 비운다. */
  goods?: SelectedGood[] | null;
  /** 결과 화면의 "유형 고치기"로 돌아왔을 때만 채워진다 — 다음 제출 한 번에만 쓰고 지운다. 입력 화면
   *  위에 띠로 보이고 "되돌리기"로 지울 수 있다(UI 평가 P1-2). */
  typeOverride?: MarkTypeOverride | null;
  /**
   * "상표명으로 넣기"(§4-5)로 막 채워진 이름인지 — OCR이 글자를 잘못 읽을 수 있어
   * (예: '블루'를 '불루'로) 사용자가 바로 알아채고 고칠 수 있게 입력칸에 포커스·전체
   * 선택하고 안내 문구를 보여준다. 사용자가 직접 입력칸을 고치는 순간 꺼진다.
   */
  nameFromSuggestion?: boolean;
}

export interface SearchFormValue extends SearchDraft {
  turnstileToken: string;
  /** 선택한 지정상품의 유사군 코드 합집합 — API 계약 v2 `goods_codes` 입력. */
  goodsCodes: string[];
}

type NamePhase =
  | { name: "idle" }
  | { name: "loading" }
  | { name: "result"; data: NameCheckResult }
  | { name: "error"; message: string };

// name-check 뒤에 토큰을 하나씩 받아 보내는 축 검색. 순서대로 소비한다(발음 → 관념).
type AxisKind = "phonetic" | "semantic";

export default function SearchForm({
  onSubmit,
  initialValue,
}: {
  onSubmit: (value: SearchFormValue) => void;
  initialValue?: SearchDraft | null;
}) {
  const [file, setFile] = useState<File | null>(initialValue?.file ?? null);
  const [pendingFile, setPendingFile] = useState<File | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [markName, setMarkName] = useState(initialValue?.markName ?? "");
  const [nameFromSuggestion, setNameFromSuggestion] = useState(
    Boolean(initialValue?.nameFromSuggestion),
  );
  const [topK, setTopK] = useState<number>(initialValue?.topK ?? 5);
  // 다음 제출 한 번에만 쓰는 유형(결과 화면의 "유형 고치기") — 띠의 "되돌리기"로 지울 수 있다
  const [typeOverride, setTypeOverride] = useState<MarkTypeOverride | null>(
    initialValue?.typeOverride ?? null,
  );
  const headingRef = useRef<HTMLHeadingElement>(null);
  // 파일 디코드 검사가 겹치면 마지막 것만 반영한다
  const fileCheckRef = useRef(0);
  const [turnstileToken, setTurnstileToken] = useState<string | null>(null);
  const [namePhase, setNamePhase] = useState<NamePhase>(() =>
    initialValue?.nameCheck
      ? { name: "result", data: initialValue.nameCheck }
      : { name: "idle" },
  );
  const [phoneticPhase, setPhoneticPhase] = useState<PhoneticPhase>(() =>
    initialValue?.phonetic
      ? { name: "result", data: initialValue.phonetic }
      : { name: "idle" },
  );
  const [semanticPhase, setSemanticPhase] = useState<SemanticPhase>(() =>
    initialValue?.semantic
      ? { name: "result", data: initialValue.semantic }
      : { name: "idle" },
  );
  const [selectedGoods, setSelectedGoods] = useState<SelectedGood[]>(
    () => initialValue?.goods ?? [],
  );
  const goodsCodes = useMemo(() => goodsCodeUnion(selectedGoods), [selectedGoods]);
  const inputRef = useRef<HTMLInputElement>(null);
  const nameInputRef = useRef<HTMLInputElement>(null);
  const turnstileRef = useRef<TurnstileHandle>(null);
  const nameAbortRef = useRef<AbortController | null>(null);
  const nameGenerationRef = useRef(0);
  // 이름 확인 요청이 끝날 때까지 잠금 — 연달아 눌러도(같은 틱 안의 두 번째 클릭은 아직 바뀌지 않은
  // 상태를 본다) 요청은 한 번만 간다
  const nameInFlightRef = useRef(false);
  const phoneticAbortRef = useRef<AbortController | null>(null);
  const phoneticGenerationRef = useRef(0);
  const semanticAbortRef = useRef<AbortController | null>(null);
  const semanticGenerationRef = useRef(0);
  // 이름 확인 직후 위젯을 리셋해 새 토큰이 올 때마다 대기 중인 축 검색(발음 → 관념)을 하나씩 보낸다.
  // Turnstile 토큰은 1회용이라 name-check 가 쓴 토큰을 재사용할 수 없고, 두 검색도 토큰을 따로 받는다.
  const pendingAxisRef = useRef<{ name: string; kinds: AxisKind[] } | null>(null);
  const runPhoneticRef = useRef<(name: string, token: string) => Promise<void>>(
    async () => {},
  );
  const runSemanticRef = useRef<(name: string, token: string) => Promise<void>>(
    async () => {},
  );
  const preview = useObjectUrl(file);
  const pendingPreview = useObjectUrl(pendingFile);

  const handleTokenChange = useCallback((token: string | null) => {
    const pending = pendingAxisRef.current;
    if (token && pending && pending.kinds.length > 0) {
      // 이 토큰은 대기 중인 축 검색 하나가 소비한다 — 제출용 토큰은 호출들이 끝난 뒤 다시 발급받는다.
      const [kind, ...rest] = pending.kinds;
      pendingAxisRef.current = rest.length > 0 ? { name: pending.name, kinds: rest } : null;
      setTurnstileToken(null);
      if (kind === "phonetic") {
        void runPhoneticRef.current(pending.name, token);
      } else {
        void runSemanticRef.current(pending.name, token);
      }
      // 아직 보낼 축이 남았으면 바로 새 토큰을 받아 두 요청이 겹쳐 돌게 한다.
      if (rest.length > 0) turnstileRef.current?.reset();
      return;
    }
    setTurnstileToken(token);
  }, []);

  useEffect(
    () => () => {
      nameGenerationRef.current += 1;
      nameAbortRef.current?.abort();
      phoneticGenerationRef.current += 1;
      phoneticAbortRef.current?.abort();
      semanticGenerationRef.current += 1;
      semanticAbortRef.current?.abort();
      pendingAxisRef.current = null;
    },
    [],
  );

  // "상표명으로 넣기"로 막 돌아왔으면 이름칸에 포커스·전체 선택 — OCR 오독('블루'→'불루' 등)을
  // 사용자가 바로 알아채고 고칠 수 있게. 한 번만 — 사용자가 고치기 시작하면 onChange 가 끈다.
  useEffect(() => {
    if (nameFromSuggestion) nameInputRef.current?.select();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- 마운트 시 1회만
  }, []);

  const takeFile = async (next: File | undefined) => {
    if (!next) return;
    const check = ++fileCheckRef.current;
    setFileError(null);
    if (!ACCEPTED.includes(next.type)) {
      setFileError("PNG, JPG, WEBP 파일만 올릴 수 있어요.");
      return;
    }
    if (next.size > MAX_BYTES) {
      setFileError("파일이 너무 커요. 10MB 이하로 올려주세요.");
      return;
    }
    if (next.size === 0) {
      setFileError("빈 파일은 올릴 수 없어요.");
      return;
    }
    // 반쯤 잘린 파일은 브라우저가 위쪽만 그려 자르기 창이 정상처럼 진행된다 — 원본을 먼저 끝까지
    // 디코드해 보고 실패면 멈춘다(견고성 점검 R-P2-10)
    const decoded = await decodesFully(next);
    if (check !== fileCheckRef.current) return;
    if (!decoded) {
      setFileError(DAMAGED_FILE_MESSAGE);
      return;
    }
    setPendingFile(next);
  };

  const runPhoneticSearch = async (name: string, token: string) => {
    phoneticAbortRef.current?.abort();
    const controller = new AbortController();
    phoneticAbortRef.current = controller;
    const generation = ++phoneticGenerationRef.current;
    setPhoneticPhase({ name: "loading" });

    try {
      const data = await searchPhonetic(name, token, controller.signal);
      if (generation === phoneticGenerationRef.current) {
        setPhoneticPhase({ name: "result", data });
      }
    } catch (error) {
      if (controller.signal.aborted || generation !== phoneticGenerationRef.current) return;
      setPhoneticPhase({
        name: "error",
        message:
          error instanceof ApiError
            ? error.message
            : "발음 유사도를 계산하지 못했어요. 다시 시도해 주세요.",
      });
    } finally {
      // 발음 검색이 쓴 토큰 대신 제출용 토큰을 다시 받는다.
      turnstileRef.current?.reset();
    }
  };
  const runSemanticSearch = async (name: string, token: string) => {
    semanticAbortRef.current?.abort();
    const controller = new AbortController();
    semanticAbortRef.current = controller;
    const generation = ++semanticGenerationRef.current;
    setSemanticPhase({ name: "loading" });

    try {
      const data = await searchSemantic(name, token, controller.signal);
      if (generation === semanticGenerationRef.current) {
        setSemanticPhase({ name: "result", data });
      }
    } catch (error) {
      if (controller.signal.aborted || generation !== semanticGenerationRef.current) return;
      setSemanticPhase({
        name: "error",
        message:
          error instanceof ApiError
            ? error.message
            : "뜻 유사도를 계산하지 못했어요. 다시 시도해 주세요.",
      });
    } finally {
      // 관념 검색이 쓴 토큰 대신 제출용 토큰을 다시 받는다.
      turnstileRef.current?.reset();
    }
  };
  // 최신 클로저를 ref 에 보관 — handleTokenChange 는 위젯 재렌더를 피하려고 identity 를 고정한다.
  useEffect(() => {
    runPhoneticRef.current = runPhoneticSearch;
    runSemanticRef.current = runSemanticSearch;
  });

  const runNameCheck = async () => {
    // 검색 버튼과 같은 정리(서식 문자 제거 → NFC → 앞뒤 공백) — 보이지 않는 글자만이면 이름이 없는 것
    const name = cleanInputName(markName);
    if (!name) {
      setNamePhase({ name: "error", message: "확인할 상표 이름을 입력해 주세요." });
      return;
    }
    if (!turnstileToken) {
      setNamePhase({ name: "error", message: "자동 요청 확인이 끝날 때까지 기다려 주세요." });
      return;
    }

    if (nameInFlightRef.current) return;
    nameInFlightRef.current = true;

    nameAbortRef.current?.abort();
    const controller = new AbortController();
    nameAbortRef.current = controller;
    const generation = ++nameGenerationRef.current;
    const token = turnstileToken;
    setNamePhase({ name: "loading" });
    setTurnstileToken(null);
    // 발음(호칭)·관념(의미) 유사도 검색은 name-check 와 병렬로 보낸다. 토큰이 1회용이라 name-check 를
    // 띄운 직후 위젯을 리셋해 새 토큰을 받고(handleTokenChange), 토큰이 올 때마다 하나씩 호출한다.
    pendingAxisRef.current = { name, kinds: ["phonetic", "semantic"] };
    setPhoneticPhase({ name: "loading" });
    setSemanticPhase({ name: "loading" });

    const nameCheckPromise = checkTrademarkName(name, token, controller.signal);
    turnstileRef.current?.reset();
    try {
      const data = await nameCheckPromise;
      if (generation === nameGenerationRef.current) {
        setNamePhase({ name: "result", data });
      }
    } catch (error) {
      if (controller.signal.aborted || generation !== nameGenerationRef.current) return;
      setNamePhase({ name: "error", message: nameCheckFailureMessage(error) });
    } finally {
      nameInFlightRef.current = false;
      turnstileRef.current?.reset();
    }
  };

  // 백엔드와 같은 정리(서식 문자 제거 → NFC → 앞뒤 공백) — 보이지 않는 글자만이면 이름이 없는 것(견고성 점검 U3)
  const trimmedName = cleanInputName(markName);
  const hasAnyInput = Boolean(file || trimmedName || goodsCodes.length > 0);

  const submit = () => {
    if (!hasAnyInput || !turnstileToken) return;
    const token = turnstileToken;
    setTurnstileToken(null);
    turnstileRef.current?.reset();
    onSubmit({
      file: file ?? null,
      markName: trimmedName,
      topK,
      nameCheck: namePhase.name === "result" ? namePhase.data : null,
      phonetic: phoneticPhase.name === "result" ? phoneticPhase.data : null,
      semantic: semanticPhase.name === "result" ? semanticPhase.data : null,
      goods: selectedGoods,
      goodsCodes,
      typeOverride,
      turnstileToken: token,
    });
  };

  return (
    <form
      className="flex flex-col gap-3"
      onSubmit={(event) => {
        event.preventDefault();
        submit();
      }}
    >
      <section className="rise px-1 pt-2">
        <h1
          ref={headingRef}
          data-phase-heading
          tabIndex={-1}
          className="text-[26px] font-extrabold leading-snug tracking-normal outline-none"
        >
          어떤 로고를
          <br />
          등록하고 싶으세요?
        </h1>
        <p className="mt-2 text-[14px] text-sub">
          로고 영역을 선택하면 등록상표와 얼마나 닮았는지 확인해요
        </p>
      </section>

      {typeOverride && (
        <div
          data-testid="retype-banner"
          className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-lg border border-blue-dark/30 bg-blue-bg px-4 py-3"
        >
          <Shapes aria-hidden size={16} className="shrink-0 text-blue-dark" />
          <p className="min-w-0 flex-1 text-[13px] font-semibold text-ink">
            {retypeBannerText(typeOverride)}
          </p>
          <button
            type="button"
            data-testid="retype-undo"
            onClick={() => {
              setTypeOverride(null);
              // 누른 버튼이 사라지므로 포커스를 입력 화면의 제목으로 옮긴다
              headingRef.current?.focus();
            }}
            className="press inline-flex items-center gap-1 rounded-md border border-line bg-card px-3 py-1.5 text-[12.5px] font-bold text-blue-dark"
          >
            <RotateCcw aria-hidden size={13} />
            {RETYPE_UNDO}
          </button>
        </div>
      )}

      {/* 넓은 화면(1400px 이상 — 발표 화면 1920×1080)에서는 두 칸: 왼쪽 로고·이름, 오른쪽 업종·개수·확인·
          제출 — 제출 버튼이 첫 화면 안에 들게(UI 평가 P1-6). 좁은 화면은 지금처럼 한 줄로 쌓인다. */}
      <div className="flex flex-col gap-3 min-[1400px]:grid min-[1400px]:grid-cols-2 min-[1400px]:items-start min-[1400px]:gap-5">
        <div className="flex min-w-0 flex-col gap-3">
          <section aria-labelledby="upload-title" className="rise rise-1 rounded-lg bg-card p-5">
            <h2 id="upload-title" className="sr-only">로고 이미지</h2>
            {preview && file ? (
              <div className="flex items-center gap-4">
                {/* eslint-disable-next-line @next/next/no-img-element -- local blob preview */}
                <img
                  src={preview}
                  alt="선택한 로고 미리보기"
                  className="h-20 w-20 rounded-md border border-line bg-white object-contain"
                />
                <div className="min-w-0 flex-1">
                  <p className="truncate text-[15px] font-bold">{file.name}</p>
                  <p className="mt-0.5 text-[12px] text-sub tnum">
                    {(file.size / 1024).toFixed(0)}KB · 편집 완료
                  </p>
                </div>
                <button
                  type="button"
                  data-logo-picker
                  onClick={() => inputRef.current?.click()}
                  className="press shrink-0 rounded-md bg-low-bg px-4 py-2 text-[13px] font-semibold text-sub"
                >
                  변경
                </button>
              </div>
            ) : (
              <button
                type="button"
                data-logo-picker
                onClick={() => inputRef.current?.click()}
                onDragOver={(event) => {
                  event.preventDefault();
                  setDragging(true);
                }}
                onDragLeave={() => setDragging(false)}
                onDrop={(event) => {
                  event.preventDefault();
                  setDragging(false);
                  void takeFile(event.dataTransfer.files?.[0]);
                }}
                aria-describedby="upload-help"
                className={`press w-full rounded-md border-2 border-dashed p-8 text-center transition-colors ${
                  dragging ? "border-blue-dark bg-blue-bg" : "border-line bg-bg hover:border-faint"
                }`}
              >
                <span className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-full bg-blue-bg text-[22px] font-bold text-blue-dark" aria-hidden>
                  +
                </span>
                <span className="block text-[15px] font-bold">로고 이미지 선택 (선택)</span>
                <span id="upload-help" className="mt-1 block text-[12px] text-sub">
                  로고 없이 상표 이름·업종만으로도 검색할 수 있어요 · PNG · JPG · WEBP · 10MB 이하
                </span>
              </button>
            )}
            <input
              ref={inputRef}
              type="file"
              accept={ACCEPTED.join(",")}
              aria-label="로고 이미지 파일 선택"
              className="sr-only"
              tabIndex={-1}
              onChange={(event) => {
                void takeFile(event.target.files?.[0] ?? undefined);
                event.currentTarget.value = "";
              }}
            />
            {fileError && (
              <p role="alert" className="mt-3 rounded-md bg-caution-bg px-4 py-2.5 text-[13px] font-semibold text-caution-deep">
                {fileError}
              </p>
            )}
          </section>

          <section aria-labelledby="name-title" className="rise rise-2 rounded-lg bg-card p-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <label id="name-title" htmlFor="mark-text" className="text-[13px] font-semibold text-sub">
                상표 이름
              </label>
              <span className="rounded-full bg-blue-bg px-2.5 py-0.5 text-[11px] font-bold text-blue-dark">
                KIPRIS 이름 확인
              </span>
            </div>
            <div className="mt-2 flex items-end gap-2">
              {/* Safari 연락처 자동완성 아이콘 방지: autoComplete=off, id 에 'name' 을 쓰지 않는다 */}
              <input
                ref={nameInputRef}
                id="mark-text"
                type="text"
                autoComplete="off"
                value={markName}
                maxLength={100}
                aria-describedby={nameFromSuggestion ? "name-help name-suggestion-help" : "name-help"}
                onChange={(event) => {
                  nameGenerationRef.current += 1;
                  nameAbortRef.current?.abort();
                  phoneticGenerationRef.current += 1;
                  phoneticAbortRef.current?.abort();
                  semanticGenerationRef.current += 1;
                  semanticAbortRef.current?.abort();
                  pendingAxisRef.current = null;
                  setMarkName(event.target.value);
                  setNameFromSuggestion(false);
                  setNamePhase({ name: "idle" });
                  setPhoneticPhase({ name: "idle" });
                  setSemanticPhase({ name: "idle" });
                }}
                placeholder="예: 몬테로사 MONTEROSA"
                className={`min-w-0 flex-1 border-b-2 pb-2 text-[17px] font-bold outline-none placeholder:font-medium placeholder:text-placeholder focus:border-blue-dark ${
                  nameFromSuggestion ? "border-review" : "border-line"
                }`}
              />
              <button
                type="button"
                onClick={runNameCheck}
                disabled={!trimmedName || !turnstileToken || namePhase.name === "loading"}
                aria-busy={namePhase.name === "loading"}
                className="press shrink-0 rounded-md bg-low-bg px-4 py-2 text-[13px] font-bold text-sub disabled:text-disabled-text"
              >
                {namePhase.name === "loading" ? "확인 중" : "이름 확인"}
              </button>
            </div>
            <p id="name-help" className="mt-2 text-[11px] leading-relaxed text-sub">
              로고 유사도와 별도로 동일·유사 상표 이름의 검색 범위를 확인해요.
            </p>
            {nameFromSuggestion && (
              <p
                id="name-suggestion-help"
                role="status"
                className="mt-1.5 text-[11px] font-semibold text-review-deep"
              >
                로고에서 읽은 글자예요 — 틀린 부분이 있으면 고쳐 주세요.
              </p>
            )}
            {namePhase.name === "result" && (
              <div className="mt-4 border-t border-line pt-4">
                <NameCheckPanel result={namePhase.data} live />
              </div>
            )}
            {namePhase.name === "loading" && (
              <p role="status" aria-live="polite" className="sr-only">
                상표 이름을 확인하고 있어요.
              </p>
            )}
            {namePhase.name === "error" && (
              <p role="alert" className="mt-3 text-[12px] font-semibold text-caution-deep">
                {namePhase.message}
              </p>
            )}
            {phoneticPhase.name !== "idle" && (
              <div className="mt-4 border-t border-line pt-4">
                <PhoneticMatchesSection phase={phoneticPhase} live />
              </div>
            )}
            {semanticPhase.name !== "idle" && (
              <div className="mt-4 border-t border-line pt-4">
                <SemanticMatchesSection phase={semanticPhase} live />
              </div>
            )}
          </section>
        </div>
        <div className="flex min-w-0 flex-col gap-3">

          {/* .rise 의 transform 이 카드마다 stacking context 를 만들어 드롭다운(z-20)이 뒤 카드에 가려진다.
              이 카드만 z-index 를 올려 드롭다운이 다음 카드 위에 그려지게 한다(헤더 z-10 보다는 아래). */}
          <section
            aria-labelledby="goods-title"
            className="rise rise-3 relative z-[1] rounded-lg bg-card p-5"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 id="goods-title" className="text-[13px] font-semibold text-sub">
                업종(지정상품)
              </h2>
              <span className="rounded-full bg-blue-bg px-2.5 py-0.5 text-[11px] font-bold text-blue-dark tnum">
                선택 {selectedGoods.length}개
              </span>
            </div>
            <p id="goods-help" className="mt-1 text-[11px] leading-relaxed text-sub">
              상표를 쓸 업종을 고르세요. 여러 개 가능
            </p>
            <GoodsPicker value={selectedGoods} onChange={setSelectedGoods} describedBy="goods-help" />
          </section>

          <section aria-labelledby="count-title" className="rise rise-3 rounded-lg bg-card p-5">
            <h2 id="count-title" className="text-[13px] font-semibold text-sub">
              비슷한 상표를 몇 개까지 볼까요?
            </h2>
            <div role="group" aria-label="검색 결과 개수" className="mt-3 grid grid-cols-3 gap-2 rounded-md bg-bg p-1.5">
              {TOP_K_OPTIONS.map((value) => (
                <button
                  key={value}
                  type="button"
                  aria-pressed={topK === value}
                  onClick={() => setTopK(value)}
                  className={`press rounded-md py-2 text-[14px] font-bold tnum ${
                    topK === value ? "bg-card text-blue-dark shadow-sm" : "text-sub"
                  }`}
                >
                  {value}개
                </button>
              ))}
            </div>
          </section>

          <section aria-labelledby="verification-title" className="rise rise-3 rounded-lg bg-card p-5">
            <h2 id="verification-title" className="mb-3 text-[13px] font-semibold text-sub">
              자동 요청 확인
            </h2>
            <TurnstileWidget ref={turnstileRef} onTokenChange={handleTokenChange} />
          </section>

          <div className="rise rise-3 mt-1">
            <button
              type="submit"
              disabled={!hasAnyInput || !turnstileToken || namePhase.name === "loading"}
              className="press w-full rounded-md bg-blue-dark py-4 text-[16px] font-bold text-white hover:bg-blue-deep disabled:bg-disabled disabled:text-disabled-text"
            >
              비슷한 상표 찾아보기
            </button>
            <p className="mt-3 text-center text-[11px] leading-relaxed text-sub">
              결과는 법적 판단이 아닌 참고 정보이며, 올린 로고는 검색 요청에만 사용돼요.
            </p>
          </div>
        </div>
      </div>

      {pendingFile && pendingPreview && (
        <ImageCropDialog
          file={pendingFile}
          sourceUrl={pendingPreview}
          onApply={(cropped) => {
            setFile(cropped);
            setPendingFile(null);
            setFileError(null);
          }}
          onCancel={() => setPendingFile(null)}
        />
      )}
    </form>
  );
}
