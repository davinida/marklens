// 2026-12-01 마지막 화면 정리(feat/ui-final — 한계 정리 U-1·U-3–U-7·U-11·U-14, 계약 v2 §4-12)의 시험.
// 판정(후보·등급·위험도)은 그대로이고 화면만 바뀐다.
import { forwardRef, useEffect, useImperativeHandle } from "react";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import DescriptiveNotice from "@/components/DescriptiveNotice";
import ErrorView from "@/components/ErrorView";
import LoadingView from "@/components/LoadingView";
import { PhotoNotice } from "@/components/ResultExtras";
import ResultViewV2, {
  axisLevel,
  candidateBasisLine,
  contributionSizeWord,
  reasonDetail,
  scaleLabelLefts,
  unscoredAxes,
  typeLabel,
  typeSourceLabel,
} from "@/components/ResultViewV2";
import SearchForm, { retypeBannerText } from "@/components/SearchForm";
import { ApiError } from "@/lib/api";
import type { SearchV2NameWords, SearchV2Response } from "@/lib/contracts";
import { DAMAGED_FILE_MESSAGE } from "@/lib/imageFile";
import { LOADING_TEXT, loadingKind } from "@/lib/loading";
import { logoReadLine, unquote } from "@/lib/resultExtras";
import { SEARCH_V2_FIGURE_FIXTURE, SEARCH_V2_TEXT_FIXTURE } from "@/lib/searchV2Fixtures";
import textFixture from "@/test/fixtures/search-v2-text.json";

vi.mock("@/components/TurnstileWidget", () => ({
  default: forwardRef<
    { reset: () => void },
    { onTokenChange: (token: string | null) => void }
  >(function MockTurnstile({ onTokenChange }, ref) {
    useImperativeHandle(ref, () => ({ reset: () => onTokenChange("test-token") }));
    useEffect(() => onTokenChange("test-token"), [onTokenChange]);
    return <div>자동 요청 확인 완료</div>;
  }),
}));

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("U-1 유형을 고친 뒤 입력 화면 위의 띠", () => {
  it("띠를 보이고 '되돌리기'로 그 유형을 지우면 제출에도 실리지 않는다", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();
    render(
      <SearchForm
        onSubmit={onSubmit}
        initialValue={{ markName: "블루커피", topK: 5, typeOverride: "도형" }}
      />,
    );
    const banner = screen.getByTestId("retype-banner");
    expect(banner).toHaveTextContent("유형을 도형으로 바꿔 다시 비교해요");
    expect(retypeBannerText("문자")).toBe("유형을 문자로 바꿔 다시 비교해요");
    expect(retypeBannerText("결합")).toBe("유형을 결합으로 바꿔 다시 비교해요");

    await user.click(within(banner).getByRole("button", { name: "되돌리기" }));
    expect(screen.queryByTestId("retype-banner")).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1 })).toHaveFocus();
    const submit = screen.getByRole("button", { name: "비슷한 상표 찾아보기" });
    await waitFor(() => expect(submit).toBeEnabled());
    await user.click(submit);
    expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({ typeOverride: null }));
  });

  it("되돌리지 않으면 고친 유형으로 제출한다", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();
    render(
      <SearchForm onSubmit={onSubmit} initialValue={{ markName: "블루커피", topK: 5, typeOverride: "결합" }} />,
    );
    const submit = screen.getByRole("button", { name: "비슷한 상표 찾아보기" });
    await waitFor(() => expect(submit).toBeEnabled());
    await user.click(submit);
    expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({ typeOverride: "결합" }));
  });

  it("유형을 고치지 않았으면 띠가 없다", () => {
    render(<SearchForm onSubmit={vi.fn()} />);
    expect(screen.queryByTestId("retype-banner")).not.toBeInTheDocument();
  });
});

describe("U-14 끝까지 디코드되지 않는 파일", () => {
  function pick(file: File) {
    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    fireEvent.change(input, { target: { files: [file] } });
  }

  it("createImageBitmap 이 거절하면 '파일이 손상됐어요'로 멈추고 자르기 창을 열지 않는다", async () => {
    vi.stubGlobal("createImageBitmap", vi.fn().mockRejectedValue(new DOMException("x", "InvalidStateError")));
    render(<SearchForm onSubmit={vi.fn()} />);
    pick(new File([new Uint8Array([137, 80, 78, 71])], "half.png", { type: "image/png" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(DAMAGED_FILE_MESSAGE);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("끝까지 디코드되면 자르기 창으로 간다", async () => {
    const close = vi.fn();
    vi.stubGlobal("createImageBitmap", vi.fn().mockResolvedValue({ width: 10, height: 10, close }));
    render(<SearchForm onSubmit={vi.fn()} />);
    pick(new File([new Uint8Array([137, 80, 78, 71])], "logo.png", { type: "image/png" }));
    expect(await screen.findByRole("dialog", { hidden: true })).toBeInTheDocument();
    expect(close).toHaveBeenCalled();
    expect(screen.queryByText(DAMAGED_FILE_MESSAGE)).not.toBeInTheDocument();
  });
});

describe("U-3 결과 머리 — 등급·위험도를 크게, 넓은 화면은 두 칸", () => {
  it("등급·위험도 글자는 28px(넓은 화면 32px)이고 머리 카드에는 두 칸 틀이 있다", () => {
    render(<ResultViewV2 result={SEARCH_V2_TEXT_FIXTURE} queryPreview={null} queryHasName onReset={vi.fn()} />);
    expect(screen.getByTestId("overall-grade").className).toMatch(/text-\[28px\].*min-\[1400px\]:text-\[32px\]/);
    expect(screen.getByTestId("overall-prob").className).toMatch(/text-\[28px\]/);
    const grid = screen.getByTestId("overall-card").querySelector(":scope > div");
    expect(grid?.className).toContain("min-[1400px]:grid-cols-");
    // 결과 머리는 등장 움직임이 없다(P3-3)
    expect(screen.getByTestId("overall-card").className).not.toMatch(/\brise\b/);
  });
});

describe("U-4 등급 눈금의 이름·근거 막대의 크기 말", () => {
  it("눈금 아래 등급 이름 네 개, 지금 등급은 굵게", () => {
    render(<ResultViewV2 result={SEARCH_V2_TEXT_FIXTURE} queryPreview={null} queryHasName onReset={vi.fn()} />);
    const labels = screen.getAllByTestId("grade-scale-labels")[0];
    const names = Array.from(labels.children).map((child) => child.textContent);
    expect(names).toEqual(["안전", "주의", "검토 권장", "위험"]);
    const current = labels.querySelector(`[data-grade="${SEARCH_V2_TEXT_FIXTURE.overall.grade}"]`);
    expect(current?.className).toContain("font-extrabold");
  });

  it("좁은 구간의 이름은 이웃과 겹치지 않게 밀고 눈금 안에 둔다", () => {
    const bands = [
      { grade: "안전", start: 0, end: 0.3677 },
      { grade: "주의", start: 0.3677, end: 0.491 },
      { grade: "검토 권장", start: 0.491, end: 0.5724 },
      { grade: "위험", start: 0.5724, end: 1 },
    ];
    const lefts = scaleLabelLefts(bands, 240);
    const widths = [22, 22, 47.3, 22];
    for (let i = 1; i < lefts.length; i += 1) {
      expect(lefts[i]).toBeGreaterThanOrEqual(lefts[i - 1] + widths[i - 1]);
    }
    expect(lefts[0]).toBeGreaterThanOrEqual(0);
    expect(lefts[3] + widths[3]).toBeLessThanOrEqual(240);
  });

  it("막대 옆에 크기 말, 기여가 0 이고 규칙이 쓰지 않은 축은 '점수에 보태지 않음' 한 줄", async () => {
    const user = userEvent.setup();
    const data = textFixture as unknown as SearchV2Response;
    render(<ResultViewV2 result={data} queryPreview={null} queryHasName onReset={vi.fn()} />);
    await user.click(screen.getAllByRole("button", { name: /BLU hands/ })[0]);
    // BLU hands: 호칭(발음) 기여만 있고 나머지는 0. 관념은 단독 규칙(standalone_x3)이 써서 목록에서 빠지고,
    // 요부는 넣지 않는다 — 지정상품은 업종 상한 규칙이 없어 남는다("업종 다름" 표시는 규칙이 아니다)
    expect(screen.getByTestId("contribution-size")).toHaveTextContent("크게");
    expect(screen.getByTestId("contribution-unused")).toHaveTextContent(
      "점수에 보태지 않음 — 외관(철자·로고)·지정상품(업종)",
    );
    expect(screen.getByTestId("contribution-unused")).not.toHaveTextContent(/관념|요부/);
    expect(contributionSizeWord(77)).toBe("크게");
    const zero = { X1: 0, X2: 0, X3: 0, X4: 0, 요부: 0 };
    const risk = (triggers: string[]) =>
      ({ ...data.candidates[0].risk, contributions: zero, rule_triggers: triggers });
    expect(unscoredAxes(risk([]))).toEqual(["X1", "X2", "X3", "X4"]);
    expect(unscoredAxes(risk(["standalone_x1", "standalone_x2_text", "standalone_x3", "goods_cap"]))).toEqual([]);
    expect(unscoredAxes(risk(["figure_x2_img"]))).toEqual(["X1", "X3", "X4"]);
    expect(unscoredAxes(risk(["nameless_floor"]))).toEqual(["X1", "X3", "X4"]);
    expect(unscoredAxes(risk(["logo_floor"]))).toEqual(["X1", "X3", "X4"]);
    expect(unscoredAxes(risk(["goods_floor"]))).toEqual(["X1", "X2", "X3"]); // 업종 하한도 업종 축을 쓴다
    expect(unscoredAxes(risk(["goods_floor_named"]))).toEqual(["X1", "X2", "X3"]);
    expect(contributionSizeWord(30)).toBe("어느 정도");
    expect(contributionSizeWord(8)).toBe("조금");
  });
});

describe("U-5·U-6·U-7 다듬기", () => {
  it("P2-6 유형을 사용자 말로, 뺀 까닭을 사용자 말로", () => {
    expect(typeLabel("결합-문자요부")).toBe("결합(글자가 중심)");
    expect(typeLabel("결합-도형요부")).toBe("결합(그림이 중심)");
    expect(typeLabel("도형")).toBe("도형");
    expect(typeSourceLabel("ocr")).toBe("로고에서 판정");
    expect(typeSourceLabel("user")).toBe("직접 고름");
    expect(typeSourceLabel("fallback")).toBeNull();
    expect(reasonDetail("일반어(zipf 5.2)·다수 등록(A=8, N=9)")).toBe("여러 상표에 흔히 쓰이는 말");
    expect(reasonDetail("3호 기술적 표장:원재료(류 30,35,43)·1호 보통명칭")).toBe(
      "상품을 설명하는 말, 상품 이름",
    );
    expect(reasonDetail("영문 기능어")).toBe("영어의 관사·전치사 같은 말"); // 엔진 규칙 v1.4.13 — les
  });

  it("P2-6 유사군 코드는 접어 두고 업종 겹침만 한 줄로", async () => {
    const user = userEvent.setup();
    const data = textFixture as unknown as SearchV2Response;
    render(<ResultViewV2 result={data} queryPreview={null} queryHasName onReset={vi.fn()} />);
    const card = screen.getAllByRole("button", { name: /내림 BREWING COFFEE/ })[0];
    await user.click(card);
    expect(screen.getByTestId("candidate-goods-overlap")).toHaveTextContent(/^업종 겹침 \d+%$/);
    const summary = screen.getByText("이 상표의 유사군 코드 보기");
    expect(summary.closest("details")).not.toHaveAttribute("open");
  });

  it("P2-8 축 칩은 값에 따라 진하기가 다르다", () => {
    expect(axisLevel(1)).toBe("high");
    expect(axisLevel(0.8)).toBe("high");
    expect(axisLevel(0.62)).toBe("mid");
    expect(axisLevel(0.2)).toBe("low");
    render(<ResultViewV2 result={SEARCH_V2_TEXT_FIXTURE} queryPreview={null} queryHasName onReset={vi.fn()} />);
    const levels = new Set(
      Array.from(document.querySelectorAll("[data-level]")).map((chip) => chip.getAttribute("data-level")),
    );
    expect(levels.size).toBeGreaterThan(1);
  });

  it("P0-1 접힌 카드의 한 줄 근거", () => {
    const axes = { x1: 0.71, x2_text: 0.1, x2_img: null, x3: 0.2, x4: 0.9 };
    expect(candidateBasisLine(axes)).toBe("발음만 비슷해요");
    expect(candidateBasisLine({ ...axes, x3: 0.93 })).toBe("발음·뜻이 비슷해요");
    expect(candidateBasisLine({ x1: null, x2_text: null, x2_img: 0.95, x3: null, x4: null })).toBe(
      "로고가 비슷해요",
    );
    expect(candidateBasisLine({ ...axes, x1: 0.3 })).toBeNull();
    render(<ResultViewV2 result={SEARCH_V2_FIGURE_FIXTURE} queryPreview={null} queryHasName={false} onReset={vi.fn()} />);
    expect(screen.getAllByTestId("candidate-basis")[0]).toHaveTextContent("로고가 비슷해요");
  });

  it("P1-3 로고에서 읽은 글자의 앞뒤 따옴표를 떼어 '…' 와 겹치지 않게", () => {
    expect(unquote("'전문 대패삼경 57")).toBe("전문 대패삼경 57");
    expect(unquote("“블루”")).toBe("블루");
    expect(unquote("''")).toBe("''");
    expect(logoReadLine("'전문 대패삼경 57")).toContain("'전문 대패삼경 57'를 읽었어요.") // 숫자로 끝나면 받침 없음 규칙;
  });

  it("P1-10 사진 안내의 '로고 파일로 다시 하기' 버튼", async () => {
    const user = userEvent.setup();
    const onRetryLogo = vi.fn();
    render(<PhotoNotice text="사진으로 보여요 — 로고 파일을 올리면 외관 비교가 더 정확해요" onRetryLogo={onRetryLogo} />);
    await user.click(screen.getByRole("button", { name: "로고 파일로 다시 하기" }));
    expect(onRetryLogo).toHaveBeenCalledTimes(1);
  });

  it("P2-3 입력 종류별 로딩 문구 — 이름만이면 로고 얘기를 하지 않고 'ML' 글자도 없다", () => {
    expect(loadingKind({ hasImage: true, hasName: true })).toBe("image");
    expect(loadingKind({ hasImage: false, hasName: true })).toBe("name");
    expect(loadingKind({ hasImage: false, hasName: false })).toBe("goods");
    const { unmount } = render(<LoadingView queryPreview={null} onCancel={vi.fn()} kind="name" />);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(LOADING_TEXT.name.title);
    expect(screen.queryByText("ML")).not.toBeInTheDocument();
    expect(screen.queryByText(/로고를 분석/)).not.toBeInTheDocument();
    unmount();
    render(<LoadingView queryPreview={null} onCancel={vi.fn()} kind="goods" />);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("고른 업종의 상표를 찾고 있어요");
  });

  it("P3-1 오류 화면의 상태 코드는 요청 ID 옆 작은 글씨", () => {
    render(
      <ErrorView
        error={new ApiError(429, "요청이 너무 많아요.", "req-1", "30")}
        onEdit={vi.fn()}
        onReset={vi.fn()}
      />,
    );
    expect(screen.getByTestId("error-meta")).toHaveTextContent("요청 ID: req-1 · HTTP 429");
  });
});

describe("U-11 뺀 낱말·'외 N개' 펼치기", () => {
  const nameWords: SearchV2NameWords = {
    generic: "all",
    words: [
      { word: "커피", distinctive: false, category: "상품 이름", reason: "1호 보통명칭" },
      { word: "맛있는", distinctive: false, category: "성질·품질", reason: "3호 기술적 표장:품질" },
    ],
    more: 2,
    more_generic: 2,
    more_words: [
      { word: "서울", distinctive: false, category: "지역 이름", reason: "4호 지명" },
      { word: "best", distinctive: false, category: "성질·품질", reason: "3호 기술적 표장(절대):품질" },
    ],
    dropped: [
      { word: "주식회사", kind: "회사 형태" },
      { word: "the", kind: "영문 기능어" },
      { word: "三星", kind: "한자" },
    ],
  };

  it("판정 전에 뺀 낱말을 '뺀 낱말'로, 싣지 않은 낱말은 펼쳐 본다", async () => {
    const user = userEvent.setup();
    render(
      <DescriptiveNotice
        nameWords={nameWords}
        candidates={[]}
        queryName="주식회사 THE 맛있는 커피 서울 BEST 三星"
        famousBanner="none"
      />,
    );
    const dropped = screen.getByTestId("descriptive-dropped");
    expect(dropped).toHaveTextContent("뺀 낱말 · 비교하기 전에 뺐어요");
    expect(dropped).toHaveTextContent("주식회사 — 회사 형태를 나타내는 말이에요");
    expect(dropped).toHaveTextContent("THE — 영어의 관사·전치사 같은 말이에요"); // 입력한 표기로
    expect(dropped).toHaveTextContent("三星 — 한자는 견주지 않아요");

    const toggle = screen.getByRole("button", { name: "외 2개 더 보기" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText("서울")).not.toBeVisible();
    await user.click(toggle);
    expect(screen.getByRole("button", { name: "외 2개 접기" })).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText("서울")).toBeVisible();
    expect(screen.getByText("BEST")).toBeVisible();
  });

  it("옛 서버(more_words·dropped 없음)는 '외 N개' 글자만", () => {
    const old: SearchV2NameWords = { ...nameWords };
    delete old.more_words;
    delete old.dropped;
    render(<DescriptiveNotice nameWords={old} candidates={[]} queryName="이름" famousBanner="none" />);
    expect(screen.getByTestId("descriptive-more")).toHaveTextContent("외 2개");
    expect(screen.queryByRole("button", { name: /더 보기/ })).not.toBeInTheDocument();
    expect(screen.queryByTestId("descriptive-dropped")).not.toBeInTheDocument();
  });
});
