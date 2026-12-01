// @vitest-environment node

import { describe, expect, it } from "vitest";
import nextConfig from "@/next.config";
import { contentSecurityPolicy } from "@/lib/csp";

describe("content security policy", () => {
  it("limits result images to same-origin and local preview schemes", () => {
    // 정책은 요청마다 nonce 를 넣어 proxy.ts 가 싣는다(lib/csp.ts — 견고성 점검 R-P2-5)
    const csp = contentSecurityPolicy("abc", false);

    expect(csp).toContain("img-src 'self' blob: data:");
    expect(csp).not.toMatch(/img-src[^;]*https:/);
  });

  it("keeps the other security headers in next.config and leaves the policy to the proxy", async () => {
    const rules = await nextConfig.headers?.();
    const keys = rules?.[0]?.headers.map((header) => header.key) ?? [];
    expect(keys).toEqual(
      expect.arrayContaining([
        "Referrer-Policy",
        "X-Content-Type-Options",
        "X-Frame-Options",
        "Permissions-Policy",
        "Cross-Origin-Opener-Policy",
      ]),
    );
    expect(keys).not.toContain("Content-Security-Policy");
  });
});
