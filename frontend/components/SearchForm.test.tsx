import { forwardRef, useEffect, useImperativeHandle } from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import SearchForm from "@/components/SearchForm";

vi.mock("@/components/TurnstileWidget", () => ({
  default: forwardRef<
    { reset: () => void },
    { onTokenChange: (token: string | null) => void }
  >(function MockTurnstile({ onTokenChange }, ref) {
    useImperativeHandle(ref, () => ({
      reset: () => onTokenChange("test-token"),
    }));
    useEffect(() => onTokenChange("test-token"), [onTokenChange]);
    return <div>자동 요청 확인 완료</div>;
  }),
}));

const COFFEE = { name: "커피", nice_class: 30, similarity_codes: ["G0502"], matched_alias: null };

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

describe("SearchForm goods picker", () => {
  it("keeps the selected goods after a name check and restores them from a draft", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL) => {
        const url = String(input);
        if (url.startsWith("/api/goods/search")) {
          return Promise.resolve(
            jsonResponse({ query: "커피", matches: [COFFEE], total: 1, offset: 0 }),
          );
        }
        if (url === "/api/name-check") {
          return Promise.resolve(
            jsonResponse({
              available: true,
              normalized_name: "MARKLENS",
              similar_count: 0,
              exact_count: 0,
              exact_title_count: 0,
              candidates: [],
              candidates_returned: 0,
              candidates_truncated: false,
              status_counts: {},
              message: "같은 이름을 찾지 못했어요.",
              complete: true,
              scanned_count: 0,
              total_found: 0,
              source: "KIPRIS test fixture",
            }),
          );
        }
        return Promise.resolve(jsonResponse({ detail: "not mocked" }, 503));
      }),
    );
    const user = userEvent.setup();
    render(<SearchForm onSubmit={vi.fn()} />);

    await user.type(screen.getByRole("combobox", { name: "업종 검색" }), "커피");
    await user.click(await screen.findByRole("option", { name: /^커피 제30류/ }));
    expect(screen.getByRole("button", { name: "커피 제거" })).toBeVisible();
    expect(screen.getByText("선택 1개")).toBeVisible();

    await user.type(screen.getByRole("textbox", { name: "상표 이름" }), "MarkLens");
    const checkButton = screen.getByRole("button", { name: "이름 확인" });
    await waitFor(() => expect(checkButton).toBeEnabled());
    await user.click(checkButton);
    expect(await screen.findByText("같은 이름을 찾지 못했어요.")).toBeVisible();
    // 이름 확인(발음·관념 검색 포함)을 거쳐도 지정상품 선택은 그대로
    expect(screen.getByRole("button", { name: "커피 제거" })).toBeVisible();

    // 결과 화면에서 "수정"으로 돌아오면 draft 에서 복원된다
    render(
      <SearchForm
        onSubmit={vi.fn()}
        initialValue={{
          file: new File(["logo"], "logo.png", { type: "image/png" }),
          markName: "",
          topK: 5,
          goods: [{ name: "커피전문점업", nice_class: 43, similarity_codes: ["S120602"] }],
        }}
      />,
    );
    expect(screen.getByRole("button", { name: "커피전문점업 제거" })).toBeVisible();
  });
});

describe("SearchForm OCR 제안 이름 (nameFromSuggestion)", () => {
  it("힌트를 보여주고 이름칸을 전체 선택한다", async () => {
    render(
      <SearchForm
        onSubmit={vi.fn()}
        initialValue={{
          file: null,
          markName: "불루커피",
          topK: 5,
          nameFromSuggestion: true,
        }}
      />,
    );

    expect(
      screen.getByText("로고에서 읽은 글자예요 — 틀린 부분이 있으면 고쳐 주세요."),
    ).toBeVisible();
    const input = screen.getByRole("textbox", { name: "상표 이름" }) as HTMLInputElement;
    await waitFor(() => expect(input.selectionEnd).toBe(input.value.length));
    expect(input.selectionStart).toBe(0);
  });

  it("사용자가 고치기 시작하면 힌트가 사라진다", async () => {
    const user = userEvent.setup();
    render(
      <SearchForm
        onSubmit={vi.fn()}
        initialValue={{
          file: null,
          markName: "불루커피",
          topK: 5,
          nameFromSuggestion: true,
        }}
      />,
    );

    const input = screen.getByRole("textbox", { name: "상표 이름" });
    await user.clear(input);
    await user.type(input, "블루커피");

    expect(
      screen.queryByText("로고에서 읽은 글자예요 — 틀린 부분이 있으면 고쳐 주세요."),
    ).not.toBeInTheDocument();
  });
});

describe("SearchForm search button", () => {
  it("보이지 않는 글자만인 상표명이면 검색 버튼을 끈다(견고성 점검 U3 — 백엔드와 같은 정리)", async () => {
    const invisible = String.fromCodePoint(0x200b, 0xfeff, 0x2060, 0x00ad);
    render(
      <SearchForm
        onSubmit={vi.fn()}
        initialValue={{ file: null, markName: `블${invisible}`, topK: 5 }}
      />,
    );
    const search = screen.getByRole("button", { name: "비슷한 상표 찾아보기" });
    await waitFor(() => expect(search).toBeEnabled()); // 자동 요청 확인 토큰이 왔고 이름은 '블'
    fireEvent.change(screen.getByRole("textbox", { name: "상표 이름" }), {
      target: { value: invisible },
    });
    expect(search).toBeDisabled();
  });
});

describe("SearchForm name check", () => {
  beforeEach(() => vi.stubGlobal("fetch", vi.fn()));

  it("'이름 확인' 버튼은 검색 버튼과 같은 정리로 켜고 끈다 — 공백만·보이지 않는 글자만이면 꺼짐", async () => {
    const invisible = String.fromCodePoint(0x200b, 0xfeff, 0x2060, 0x00ad);
    render(<SearchForm onSubmit={vi.fn()} initialValue={{ file: null, markName: "블", topK: 5 }} />);
    const check = screen.getByRole("button", { name: "이름 확인" });
    const input = screen.getByRole("textbox", { name: "상표 이름" });
    await waitFor(() => expect(check).toBeEnabled()); // 자동 요청 확인 토큰이 왔고 이름은 '블'

    fireEvent.change(input, { target: { value: "   " } });
    expect(check).toBeDisabled();
    fireEvent.change(input, { target: { value: invisible } });
    expect(check).toBeDisabled();
    fireEvent.change(input, { target: { value: ` ${invisible} ` } });
    expect(check).toBeDisabled();
    fireEvent.change(input, { target: { value: `블${invisible}루 커피` } });
    expect(check).toBeEnabled();
  });

  it("보이지 않는 글자가 섞인 이름은 정리한 이름으로 확인을 요청한다", async () => {
    vi.mocked(fetch).mockResolvedValue(jsonResponse({ detail: "잠시 뒤 다시" }, 503));
    const invisible = String.fromCodePoint(0x200b);
    const user = userEvent.setup();
    render(
      <SearchForm
        onSubmit={vi.fn()}
        initialValue={{ file: null, markName: ` 블${invisible}루 `, topK: 5 }}
      />,
    );
    const check = screen.getByRole("button", { name: "이름 확인" });
    await waitFor(() => expect(check).toBeEnabled());
    await user.click(check);
    await waitFor(() => expect(fetch).toHaveBeenCalled());
    expect(vi.mocked(fetch).mock.calls[0][1]).toEqual(
      expect.objectContaining({
        body: JSON.stringify({ name: "블루", turnstileToken: "test-token" }),
      }),
    );
  });

  it("특허청 조회 서비스의 응답을 받지 못하면(502) 할 수 있는 일을 알려 주는 문구를 보인다", async () => {
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ detail: "KIPRIS 상표 이름 확인 서비스 응답을 확인하지 못했어요." }, 502),
    );
    const user = userEvent.setup();
    render(
      <SearchForm onSubmit={vi.fn()} initialValue={{ file: null, markName: "블루커피", topK: 5 }} />,
    );
    const check = screen.getByRole("button", { name: "이름 확인" });
    await waitFor(() => expect(check).toBeEnabled());
    await user.click(check);
    expect(
      await screen.findByText(
        "특허청 조회 서비스에서 응답을 받지 못했어요. 잠시 뒤 다시 눌러 주세요. 검색은 그대로 쓸 수 있어요.",
      ),
    ).toBeVisible();
    expect(screen.queryByText(/KIPRIS 상표 이름 확인 서비스 응답/)).not.toBeInTheDocument();
  });

  it("요청 한도(429)는 서버가 준 문장 그대로 보인다", async () => {
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse(
        { detail: "상표 이름 확인 횟수를 다 써서 지금은 확인할 수 없지만, 검색은 그대로 쓸 수 있어요." },
        429,
      ),
    );
    const user = userEvent.setup();
    render(
      <SearchForm onSubmit={vi.fn()} initialValue={{ file: null, markName: "블루커피", topK: 5 }} />,
    );
    const check = screen.getByRole("button", { name: "이름 확인" });
    await waitFor(() => expect(check).toBeEnabled());
    await user.click(check);
    expect(
      await screen.findByText("상표 이름 확인 횟수를 다 써서 지금은 확인할 수 없지만, 검색은 그대로 쓸 수 있어요."),
    ).toBeVisible();
  });

  it("KIPRIS 서버의 한도 소진(429)은 그 문장을 보이고, 우리 쪽 예산 초과 문장과 다르다", async () => {
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse(
        {
          detail:
            "KIPRIS 이번 달 조회 한도를 다 써서 지금은 이름을 확인할 수 없어요. 매달 1일에 초기화돼요.",
        },
        429,
      ),
    );
    const user = userEvent.setup();
    render(
      <SearchForm onSubmit={vi.fn()} initialValue={{ file: null, markName: "블루커피", topK: 5 }} />,
    );
    const check = screen.getByRole("button", { name: "이름 확인" });
    await waitFor(() => expect(check).toBeEnabled());
    await user.click(check);
    expect(
      await screen.findByText(
        "KIPRIS 이번 달 조회 한도를 다 써서 지금은 이름을 확인할 수 없어요. 매달 1일에 초기화돼요.",
      ),
    ).toBeVisible();
    expect(screen.queryByText(/확인 횟수를 다 써서/)).not.toBeInTheDocument();
  });

  it("이름 확인은 요청이 끝날 때까지 잠기고(확인 중), 연달아 눌러도 요청은 한 번만 간다", async () => {
    let resolve: (response: Response) => void = () => {};
    vi.mocked(fetch).mockImplementation((input: RequestInfo | URL) =>
      String(input) === "/api/name-check"
        ? new Promise<Response>((done) => {
            resolve = done;
          })
        : Promise.resolve(jsonResponse({ detail: "not mocked" }, 503)),
    );
    render(
      <SearchForm onSubmit={vi.fn()} initialValue={{ file: null, markName: "블루커피", topK: 5 }} />,
    );
    const check = screen.getByRole("button", { name: "이름 확인" });
    await waitFor(() => expect(check).toBeEnabled());
    // 같은 틱 안에서 세 번 — 두 번째·세 번째 클릭은 아직 바뀌지 않은 화면을 본다
    fireEvent.click(check);
    fireEvent.click(check);
    fireEvent.click(check);
    const busy = await screen.findByRole("button", { name: "확인 중" });
    expect(busy).toBeDisabled();
    expect(busy).toHaveAttribute("aria-busy", "true");
    const nameCalls = () =>
      vi.mocked(fetch).mock.calls.filter(([input]) => String(input) === "/api/name-check").length;
    expect(nameCalls()).toBe(1);
    resolve(jsonResponse({ detail: "KIPRIS 상표 이름 확인 서비스 응답을 확인하지 못했어요." }, 502));
    expect(await screen.findByRole("button", { name: "이름 확인" })).toBeEnabled();
    expect(nameCalls()).toBe(1);
  });

  it("posts the name and presents partial coverage", async () => {
    vi.mocked(fetch).mockResolvedValue(
      new Response(
        JSON.stringify({
          available: false,
          normalized_name: "MARKLENS",
          similar_count: 2,
          exact_count: 1,
          exact_title_count: 2,
          candidates: [
            {
              application_number: "4020260012345",
              registration_number: "4012345670000",
              title: "MARKLENS",
              status: "등록",
              applicant: "테스트 출원인",
              right_holder: "테스트 권리자",
              nice_classes: ["43"],
              vienna_codes: ["27.05.01"],
              similarity_codes: ["S1201"],
              exact_title_match: true,
              is_registered: true,
              local_image_url: "/images/marklens.png",
            },
          ],
          candidates_returned: 1,
          candidates_truncated: false,
          status_counts: { "등록": 2, "소멸": 1 },
          message: "동일하거나 유사한 이름이 있어요.",
          complete: false,
          scanned_count: 25,
          total_found: 100,
          source: "KIPRIS test fixture",
        }),
        { status: 200, headers: { "content-type": "application/json" } },
      ),
    );
    const user = userEvent.setup();
    render(<SearchForm onSubmit={vi.fn()} />);

    const nameInput = screen.getByRole("textbox", { name: "상표 이름" });
    // Safari 연락처 자동완성 아이콘 방지: autocomplete=off, id 에 'name' 없음
    expect(nameInput).toHaveAttribute("autocomplete", "off");
    expect(nameInput.id).not.toMatch(/name/i);
    await user.type(nameInput, "MarkLens");
    const checkButton = screen.getByRole("button", { name: "이름 확인" });
    await waitFor(() => expect(checkButton).toBeEnabled());
    await user.click(checkButton);

    expect(await screen.findByText("동일하거나 유사한 이름이 있어요.")).toBeVisible();
    expect(
      screen.getByText("동일 상표 이름의 등록상표를 최소 1건 확인했어요"),
    ).toBeVisible();
    // 요약 한 줄은 바로 보이고, 건수 표·확인 범위·후보는 "자세히 보기" 뒤(UI 평가 P2-4)
    expect(screen.getByText("동일 상표 이름 등록")).toBeVisible();
    expect(screen.getByText("동일 상표 이름 전체")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "자세히 보기" }));
    expect(screen.getByText("25/100건 확인")).toBeVisible();
    expect(screen.getByRole("progressbar", { name: "상표 이름 검색 범위" })).toHaveAttribute(
      "aria-valuenow",
      "25",
    );

    await user.click(screen.getByRole("button", { name: /MARKLENS/ }));
    expect(screen.getByText("4020260012345")).toBeVisible();
    expect(screen.getByText("테스트 권리자")).toBeVisible();

    expect(fetch).toHaveBeenCalledWith(
      "/api/name-check",
      expect.objectContaining({
        method: "POST",
        credentials: "same-origin",
        body: JSON.stringify({ name: "MarkLens", turnstileToken: "test-token" }),
      }),
    );
  });
});
