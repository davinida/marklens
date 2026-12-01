// @vitest-environment node
// 견고성 점검 P2(2026-12-01 fix/robustness-p2) — 중계의 출처 확인(R-P2-3), 이미지 중계의 개인 캐시(R-P2-13),
// 잘못된 퍼센트 인코딩의 400(R-P2-1, proxy.ts), 요청마다 nonce 를 넣은 콘텐츠 보안 정책(R-P2-5).

import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { GET as searchGoods } from "@/app/api/goods/search/route";
import { GET as getImage } from "@/app/api/images/[...path]/route";
import { POST as checkName } from "@/app/api/name-check/route";
import { POST as phonetic } from "@/app/api/phonetic-search/route";
import { POST as searchV2 } from "@/app/api/search/v2/route";
import { POST as semantic } from "@/app/api/semantic-search/route";
import { contentSecurityPolicy } from "@/lib/csp";
import { CROSS_SITE_DETAIL, isCrossSiteRequest } from "@/lib/server/origin";
import { BAD_IMAGE_PATH_DETAIL, config, hasMalformedEncoding, proxy } from "@/proxy";

beforeEach(() => {
  vi.stubEnv("NODE_ENV", "test");
  vi.stubEnv("MARKLENS_BACKEND_URL", "https://backend.example");
  vi.stubEnv("MARKLENS_BACKEND_API_KEY", "private-key");
  vi.stubEnv("MARKLENS_TURNSTILE_DEV_BYPASS", "1");
  vi.stubGlobal("fetch", vi.fn().mockImplementation(async () => Response.json({ ok: true })));
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

function headers(init: Record<string, string>): Headers {
  return new Headers({ host: "marklens.example", ...init });
}

describe("R-P2-3 중계 POST 의 출처 확인", () => {
  it("다른 출처의 Origin·cross-site·불투명한 Origin 은 다른 사이트의 요청", () => {
    expect(isCrossSiteRequest(headers({ origin: "https://evil.example" }))).toBe(true);
    expect(isCrossSiteRequest(headers({ "sec-fetch-site": "cross-site" }))).toBe(true);
    expect(isCrossSiteRequest(headers({ origin: "null" }))).toBe(true);
    expect(isCrossSiteRequest(headers({ origin: "chrome-extension://abc" }))).toBe(true);
    // 같은 사이트의 다른 하위 도메인이라도 Origin 이 다르면 막는다(Sec-Fetch-Site 가 same-site 여도)
    expect(
      isCrossSiteRequest(headers({ origin: "https://other.marklens.example", "sec-fetch-site": "same-site" })),
    ).toBe(true);
  });

  it("같은 출처·설정의 사이트 주소·헤더가 없는 요청은 통과", () => {
    expect(isCrossSiteRequest(headers({ origin: "https://marklens.example" }))).toBe(false);
    expect(isCrossSiteRequest(headers({ "sec-fetch-site": "same-origin" }))).toBe(false);
    expect(isCrossSiteRequest(headers({ "sec-fetch-site": "none" }))).toBe(false);
    expect(isCrossSiteRequest(headers({}))).toBe(false); // 브라우저가 아닌 클라이언트
    expect(isCrossSiteRequest(new Headers({ origin: "http://localhost:3000", host: "localhost:3000" }))).toBe(false);
    vi.stubEnv("MARKLENS_TURNSTILE_EXPECTED_HOSTNAMES", "marklens.example, www.marklens.example");
    // nginx 뒤에서 Host 가 내부 이름이어도 설정의 사이트 주소면 통과
    expect(isCrossSiteRequest(new Headers({ origin: "https://www.marklens.example", host: "next:3000" }))).toBe(false);
    expect(isCrossSiteRequest(new Headers({ origin: "https://evil.example", host: "next:3000" }))).toBe(true);
  });

  it.each([
    ["search/v2", () => {
      const form = new FormData();
      form.append("name", "MarkLens");
      return { call: searchV2, url: "http://marklens.example/api/search/v2", body: form as FormData | undefined, json: false };
    }],
    ["name-check", () => ({ call: checkName, url: "http://marklens.example/api/name-check", body: undefined, json: true })],
    ["phonetic-search", () => ({ call: phonetic, url: "http://marklens.example/api/phonetic-search", body: undefined, json: true })],
    ["semantic-search", () => ({ call: semantic, url: "http://marklens.example/api/semantic-search", body: undefined, json: true })],
  ])("%s — 다른 Origin 은 Turnstile 확인·백엔드 호출 전에 403, 헤더 없는 요청은 그대로", async (_, make) => {
    const route = make();
    const build = (extra: Record<string, string>) =>
      new Request(route.url, {
        method: "POST",
        headers: {
          host: "marklens.example",
          "x-turnstile-token": "dev-bypass",
          ...(route.json ? { "content-type": "application/json" } : {}),
          ...extra,
        },
        body: route.json ? JSON.stringify({ name: "MarkLens", turnstileToken: "dev-bypass" }) : route.body,
      });
    const blocked = await route.call(build({ origin: "https://evil.example" }));
    expect(blocked.status).toBe(403);
    expect(await blocked.json()).toEqual({ detail: CROSS_SITE_DETAIL });
    expect(fetch).not.toHaveBeenCalled();

    const passed = await route.call(build({}));
    expect(passed.status).not.toBe(403);
    expect(fetch).toHaveBeenCalled();
  });
});

describe("R-P2-13 이미지 중계는 개인 캐시만", () => {
  it("성공한 이미지 응답의 Cache-Control 이 private", async () => {
    vi.mocked(fetch).mockResolvedValue(
      new Response(new Uint8Array([137, 80, 78, 71]), { headers: { "content-type": "image/png" } }),
    );
    const response = await getImage(new Request("http://localhost/api/images/4020200011726.png"), {
      params: Promise.resolve({ path: ["4020200011726.png"] }),
    });
    expect(response.status).toBe(200);
    expect(response.headers.get("cache-control")).toBe("private, max-age=3600, stale-while-revalidate=86400");
    expect(response.headers.get("cache-control")).not.toContain("public");
  });
});

describe("R-P2-1 잘못된 퍼센트 인코딩(proxy.ts)", () => {
  it("이미지 중계 경로가 UTF-8 로 풀리지 않으면 400 JSON — 라우트 처리기에 닿기 전에", async () => {
    expect(hasMalformedEncoding("/api/images/%C0%AE%C0%AE/.env")).toBe(true);
    expect(hasMalformedEncoding("/api/images/%E0%A4%A")).toBe(true);
    expect(hasMalformedEncoding("/api/images/%EB%B8%94%EB%A3%A8.png")).toBe(false);
    const response = proxy(
      new NextRequest("http://localhost/api/images/%C0%AE%C0%AE/.env", {
        headers: { "x-request-id": "bad-path-1" },
      }),
    );
    expect(response.status).toBe(400);
    expect(await response.json()).toEqual({ detail: BAD_IMAGE_PATH_DETAIL });
    expect(response.headers.get("x-request-id")).toBe("bad-path-1");
    expect(response.headers.get("cache-control")).toBe("no-store");
  });

  it("정상 경로·다른 경로는 그대로 넘긴다", () => {
    for (const url of ["http://localhost/api/images/a.png", "http://localhost/%C0%AE"]) {
      const response = proxy(new NextRequest(url));
      expect(response.headers.get("x-middleware-next")).toBe("1");
    }
  });
});

describe("R-P2-5 요청마다 nonce 를 넣은 콘텐츠 보안 정책", () => {
  it("응답의 정책에 nonce 가 있고 script-src 에 'unsafe-inline' 이 없다 — 요청마다 다른 nonce", () => {
    const first = proxy(new NextRequest("http://localhost/")).headers.get("content-security-policy")!;
    const second = proxy(new NextRequest("http://localhost/")).headers.get("content-security-policy")!;
    const scriptSrc = (csp: string) => csp.split("; ").find((part) => part.startsWith("script-src"))!;
    expect(scriptSrc(first)).toMatch(/'nonce-[A-Za-z0-9+/=]+'/);
    expect(scriptSrc(first)).not.toContain("'unsafe-inline'");
    expect(scriptSrc(first)).toContain("https://challenges.cloudflare.com"); // Turnstile
    expect(first).not.toBe(second);
    // Next 가 nonce 를 읽도록 요청 헤더에도 같은 정책을 싣는다
    const response = proxy(new NextRequest("http://localhost/"));
    expect(response.headers.get("x-middleware-request-content-security-policy")).toBe(
      response.headers.get("content-security-policy"),
    );
    expect(response.headers.get("x-middleware-request-x-nonce")).toMatch(/^[A-Za-z0-9+/=]+$/);
  });

  it("개발에서만 'unsafe-eval', 운영에만 upgrade-insecure-requests", () => {
    expect(contentSecurityPolicy("n", true)).toContain("'unsafe-eval'");
    expect(contentSecurityPolicy("n", false)).not.toContain("'unsafe-eval'");
    expect(contentSecurityPolicy("n", false)).toContain("upgrade-insecure-requests");
    expect(contentSecurityPolicy("n", true)).not.toContain("upgrade-insecure-requests");
  });

  it("정적 조각·이미지 최적화·파비콘에는 돌지 않는다", () => {
    expect(config.matcher).toEqual(["/((?!_next/static|_next/image|favicon.ico).*)"]);
  });
});

describe("R-P2-6 남은 필드 이름 — 중계의 문장(백엔드와 같은 말)", () => {
  function post(form: FormData): Promise<Response> {
    return searchV2(
      new Request("http://localhost/api/search/v2", {
        method: "POST",
        headers: { "x-turnstile-token": "dev-bypass" },
        body: form,
      }),
    );
  }
  const png = () => new File([new Uint8Array(5)], "logo.png", { type: "image/png" });

  it.each([
    ["로고 두 번", (form: FormData) => { form.append("image", png()); form.append("image", png()); }, "로고는 한 번만 보낼 수 있어요."],
    ["이름 두 번", (form: FormData) => { form.append("name", "a"); form.append("name", "b"); }, "상표 이름은 한 번만 보낼 수 있어요."],
    ["유형 두 번", (form: FormData) => { form.append("name", "a"); form.append("type_override", "도형"); form.append("type_override", "문자"); }, "유형은 한 번만 보낼 수 있어요."],
    ["이름이 파일", (form: FormData) => { form.append("name", new File(["x"], "a.txt")); }, "상표 이름은 글자로 보내 주세요."],
    ["유형이 파일", (form: FormData) => { form.append("name", "a"); form.append("type_override", new File(["x"], "a.txt")); }, "유형은 글자로 보내 주세요."],
    ["유사군 코드가 파일", (form: FormData) => { form.append("goods_codes", new File(["x"], "a.txt")); }, "유사군 코드는 글자로 보내 주세요."],
  ])("%s → 422 사용자 말", async (_, fill, detail) => {
    const form = new FormData();
    fill(form);
    const response = await post(form);
    expect(response.status).toBe(422);
    const body = await response.json();
    expect(body).toEqual({ detail });
    expect(body.detail).not.toMatch(/image|name|type_override|goods_codes/);
    expect(fetch).not.toHaveBeenCalled();
  });
});

describe("계약 공백 G-1·G-4·G-6·G-8·G-9 — 중계가 백엔드와 같은 동작·문장(2026-12-01 2차)", () => {
  const encoder = new TextEncoder();
  const ESC = String.fromCharCode(0x1b);
  const REPLACEMENT = String.fromCharCode(0xfffd);
  const BOUNDARY = "marklens-test-boundary";

  function postBody(body: BodyInit | null, contentType?: string): Promise<Response> {
    const init: Record<string, string> = { "x-turnstile-token": "dev-bypass" };
    if (contentType) init["content-type"] = contentType;
    return searchV2(new Request("http://localhost/api/search/v2", { method: "POST", headers: init, body }));
  }

  function rawMultipart(parts: { name: string; data: Uint8Array; filename?: string; type?: string }[]): Promise<Response> {
    const chunks: Uint8Array[] = [];
    for (const part of parts) {
      let head = `--${BOUNDARY}\r\nContent-Disposition: form-data; name="${part.name}"`;
      if (part.filename !== undefined) head += `; filename="${part.filename}"`;
      head += "\r\n";
      if (part.type !== undefined) head += `Content-Type: ${part.type}\r\n`;
      chunks.push(encoder.encode(head + "\r\n"), part.data, encoder.encode("\r\n"));
    }
    chunks.push(encoder.encode(`--${BOUNDARY}--\r\n`));
    const body = new Uint8Array(chunks.reduce((total, chunk) => total + chunk.length, 0));
    let offset = 0;
    for (const chunk of chunks) {
      body.set(chunk, offset);
      offset += chunk.length;
    }
    return postBody(body, `multipart/form-data; boundary=${BOUNDARY}`);
  }

  function forwardedName(): FormDataEntryValue | null {
    const init = vi.mocked(fetch).mock.calls[0][1] as RequestInit;
    return (init.body as FormData).get("name");
  }

  it.each([
    ["ANSI 색 시퀀스", `${ESC}[31m블루 커피${ESC}[0m`, "블루 커피"],
    ["탭", "블루\t커피", "블루 커피"],
    // multipart 는 줄 바꿈 LF 를 CR LF 로 보낸다(브라우저도 같다) — 둘 다 공백, 공백 합치기는 엔진 clean_name
    ["줄 바꿈", "블루\n커피", "블루  커피"],
    ["NUL·DEL", `블${String.fromCharCode(0)}루 ${String.fromCharCode(0x7f)}커피`, "블루 커피"],
  ])("G-1 이름 속 %s 는 정리해 보낸다", async (_, name, expected) => {
    const form = new FormData();
    form.append("name", name);
    const response = await postBody(form);
    expect(response.status).toBe(200);
    expect(forwardedName()).toBe(expected);
  });

  it.each([
    ["잘못된 UTF-8 만", new Uint8Array([0xff, 0xfe, 0xfd])],
    ["끝이 잘린 UTF-8", new Uint8Array([...encoder.encode("블루"), 0xc3])],
    ["대체 문자만", encoder.encode(REPLACEMENT)],
    ["대체 문자가 든 이름", encoder.encode(`블루${REPLACEMENT}커피`)],
  ])("G-4 %s → 400 — 백엔드와 같은 문장", async (_, data) => {
    const response = await rawMultipart([{ name: "name", data }]);
    expect(response.status).toBe(400);
    expect(await response.json()).toEqual({ detail: "상표 이름의 글자를 읽을 수 없어요. 다시 입력해 주세요." });
    expect(fetch).not.toHaveBeenCalled();
  });

  it("G-4 올바른 UTF-8 (é·이모지)은 그대로", async () => {
    const response = await rawMultipart([{ name: "name", data: encoder.encode("café 😀") }]);
    expect(response.status).toBe(200);
    expect(forwardedName()).toBe("café 😀");
  });

  it.each([
    [1000, 200],
    [1001, 400],
  ])("G-6 글자 필드 %i개 → %i (백엔드와 같은 상한 1,000)", async (count, status) => {
    const form = new FormData();
    for (let index = 0; index < count; index += 1) form.append("goods_codes", "G0101");
    const response = await postBody(form);
    expect(response.status).toBe(status);
    if (status === 400) {
      expect(await response.json()).toEqual({ detail: "보낸 항목이 너무 많아요. 한 번에 1,000개까지 보낼 수 있어요." });
      expect(fetch).not.toHaveBeenCalled();
    }
  });

  it("G-8 이미지 파트에 Content-Type 이 없으면 415 — 백엔드와 같다", async () => {
    const response = await rawMultipart([{ name: "image", data: new Uint8Array([0x89, 0x50, 0x4e, 0x47]), filename: "a.png" }]);
    expect(response.status).toBe(415);
    expect(await response.json()).toEqual({ detail: "PNG, JPG, WEBP 이미지만 올릴 수 있어요." });
  });

  it.each([
    ["JSON", JSON.stringify({ name: "블루커피" }), "application/json"],
    ["글", "name=블루커피", "text/plain"],
    ["Content-Type 없음", "", undefined],
  ])("G-9 폼이 아닌 본문(%s) → 400 — 백엔드와 같은 문장", async (_, body, contentType) => {
    const response = await postBody(body, contentType);
    expect(response.status).toBe(400);
    expect(await response.json()).toEqual({ detail: "보낸 내용을 읽을 수 없어요. 다시 시도해 주세요." });
    expect(fetch).not.toHaveBeenCalled();
  });

  it("업종 검색 중계의 검증 오류도 필드 이름 없이", async () => {
    const response = await searchGoods(new Request("http://localhost/api/goods/search?limit=0"));
    expect(response.status).toBe(422);
    const { detail } = await response.json();
    expect(detail).toBe("상품 검색어(1~50자)나 류 번호(1~45)를 넣어 주세요. 결과 개수는 1~50개, 시작 위치는 0 이상이어야 해요.");
    expect(detail).not.toMatch(/limit|offset|nice_class|\bq\b/);
  });
});
