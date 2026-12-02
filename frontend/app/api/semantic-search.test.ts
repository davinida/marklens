// @vitest-environment node

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { POST as semanticSearch } from "@/app/api/semantic-search/route";

describe("same-origin /api/semantic-search", () => {
  beforeEach(() => {
    vi.stubEnv("MARKLENS_BACKEND_URL", "https://backend.example");
    vi.stubEnv("MARKLENS_BACKEND_API_KEY", "private-key");
    vi.stubEnv("MARKLENS_TURNSTILE_DEV_BYPASS", "1");
    vi.stubGlobal("fetch", vi.fn());
  });

  afterEach(() => vi.unstubAllEnvs());

  it("verifies the token, attaches the API key and forwards only the body contract", async () => {
    vi.mocked(fetch).mockResolvedValue(
      Response.json({ query: { name: "왕", has_meaning: true }, matches: [] }),
    );

    const response = await semanticSearch(
      new Request("http://localhost/api/semantic-search", {
        method: "POST",
        headers: { "content-type": "application/json", "x-request-id": "edge-semantic-1" },
        body: JSON.stringify({ name: "왕", turnstileToken: "dev-bypass", top_k: 3 }),
      }),
    );

    expect(response.status).toBe(200);
    expect(response.headers.get("x-request-id")).toBe("edge-semantic-1");
    expect(fetch).toHaveBeenCalledTimes(1);
    const [url, options] = vi.mocked(fetch).mock.calls[0];
    expect(url).toBe("https://backend.example/semantic-search");
    expect(new Headers(options?.headers).get("x-api-key")).toBe("private-key");
    expect(JSON.parse(String(options?.body))).toEqual({ name: "왕", top_k: 3 });
  });

  it("rejects top_k above the backend cap before contacting the backend", async () => {
    const response = await semanticSearch(
      new Request("http://localhost/api/semantic-search", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ name: "왕", turnstileToken: "dev-bypass", top_k: 6 }),
      }),
    );

    expect(response.status).toBe(422);
    expect(fetch).not.toHaveBeenCalled();
  });

  it("rejects a request without a verification token before contacting the backend", async () => {
    const response = await semanticSearch(
      new Request("http://localhost/api/semantic-search", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ name: "왕" }),
      }),
    );

    expect(response.status).toBe(422);
    expect(fetch).not.toHaveBeenCalled();
  });

  it.each([
    [{ name: "", turnstileToken: "dev-bypass" }, "상표 이름을 1자에서 100자 사이로 입력해 주세요."],
    [{ name: "왕", turnstileToken: "dev-bypass", top_k: 6 }, "결과 개수는 1개에서 5개 사이여야 해요."],
    [{ name: "왕", turnstileToken: "dev-bypass", top_k: 0 }, "결과 개수는 1개에서 5개 사이여야 해요."],
    [{ name: "왕" }, "자동 요청 확인을 완료해 주세요."],
  ])("names the wrong field in the 422 sentence (%o)", async (body, detail) => {
    const response = await semanticSearch(
      new Request("http://localhost/api/semantic-search", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify(body),
      }),
    );

    expect(response.status).toBe(422);
    expect((await response.json()).detail).toBe(detail);
    expect(fetch).not.toHaveBeenCalled();
  });
});
