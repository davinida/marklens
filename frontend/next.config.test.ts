// @vitest-environment node

import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import nextConfig from "@/next.config";
import { contentSecurityPolicy } from "@/lib/csp";

const MIB = 1024 * 1024;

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

describe("proxy request body limit", () => {
  it("lets upload bodies through the proxy up to the search route and gateway limit", () => {
    // proxy.ts 의 matcher 가 /api/* 도 포함해, Next 는 이 상한까지만 본문을 복제하고 나머지는 잘라 라우트에 넘긴다
    const limit = nextConfig.experimental?.proxyClientMaxBodySize;
    expect(typeof limit).toBe("number");
    expect(limit).toBeGreaterThanOrEqual(11 * MIB);

    // gateway — /api/search/v2 블록의 client_max_body_size(메가바이트 단위)
    const nginx = readFileSync(new URL("../deploy/nginx.conf", import.meta.url), "utf8");
    const searchBlock = nginx.match(/location = \/api\/search\/v2 \{([^}]*)\}/)?.[1] ?? "";
    const gatewayMegabytes = searchBlock.match(/client_max_body_size (\d+)m;/)?.[1];
    expect(gatewayMegabytes).toBeDefined();
    expect(Number(gatewayMegabytes) * MIB).toBe(limit);

    // 이미지 중계 라우트 — 이미지 상한에 multipart 머리 몫 1MiB 를 더한 MAX_MULTIPART_BYTES
    const route = readFileSync(new URL("./app/api/search/v2/route.ts", import.meta.url), "utf8");
    const uploadMegabytes = route.match(/const MAX_UPLOAD_BYTES = (\d+) \* 1024 \* 1024;/)?.[1];
    expect(uploadMegabytes).toBe("10");
    expect(route).toMatch(/const MAX_MULTIPART_BYTES = MAX_UPLOAD_BYTES \+ 1024 \* 1024;/);
    expect(Number(uploadMegabytes) * MIB + MIB).toBe(limit);
  });
});
