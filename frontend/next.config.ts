import type { NextConfig } from "next";

const isDevelopment = process.env.NODE_ENV !== "production";
// 콘텐츠 보안 정책은 요청마다 nonce 를 넣어야 해서 proxy.ts 가 싣는다(정책은 lib/csp.ts — 견고성 점검 R-P2-5).
const securityHeaders = [
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-Frame-Options", value: "DENY" },
  {
    key: "Permissions-Policy",
    value: "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
  },
  {
    key: "Cross-Origin-Opener-Policy",
    value: "same-origin-allow-popups",
  },
  ...(isDevelopment
    ? []
    : [
        {
          key: "Strict-Transport-Security",
          value: "max-age=63072000; includeSubDomains; preload",
        },
      ]),
];

const nextConfig: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  experimental: {
    // proxy.ts 가 /api/* 도 지나므로 Next 가 그 단계에서 본문을 이 크기까지만 복제한다(기본 10MiB, 넘으면 잘림).
    // 이미지 중계 라우트(MAX_MULTIPART_BYTES)·gateway(nginx client_max_body_size 11m)와 같은 11MiB 로 맞춘다.
    proxyClientMaxBodySize: 11 * 1024 * 1024,
  },
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders }];
  },
};

export default nextConfig;
