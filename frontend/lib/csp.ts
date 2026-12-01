// 콘텐츠 보안 정책(CSP) — 요청마다 만든 nonce 로 인라인 스크립트를 허용한다(견고성 점검 R-P2-5 — 그 전에는
// script-src 'unsafe-inline'). proxy.ts 가 요청마다 nonce 를 만들어 이 정책을 응답·요청 헤더에 싣고, Next 는
// 요청 헤더의 정책에서 nonce 를 읽어 자기 인라인 스크립트에 붙인다(그래서 페이지는 요청마다 그린다 — layout.tsx).
// Turnstile 스크립트(next/script)는 출처(https://challenges.cloudflare.com)로 허용한다.

/** 요청마다 새 nonce(무작위 UUID 의 base64). */
export function createNonce(): string {
  return btoa(crypto.randomUUID());
}

export function contentSecurityPolicy(nonce: string, development: boolean): string {
  const scriptSources = [
    "'self'",
    `'nonce-${nonce}'`,
    ...(development ? ["'unsafe-eval'"] : []),
    "https://challenges.cloudflare.com",
  ].join(" ");
  return [
    "default-src 'self'",
    "base-uri 'none'",
    "object-src 'none'",
    "frame-ancestors 'none'",
    "form-action 'self'",
    `script-src ${scriptSources}`,
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' blob: data:",
    "font-src 'self' data:",
    "connect-src 'self' https://challenges.cloudflare.com",
    "frame-src https://challenges.cloudflare.com",
    "worker-src 'self' blob:",
    "manifest-src 'self'",
    ...(development ? [] : ["upgrade-insecure-requests"]),
  ].join("; ");
}
