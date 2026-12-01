import "server-only";

import { jsonError } from "@/lib/server/backend";

// 중계 POST 의 출처 확인(견고성 점검 R-P2-3) — 1회용 Turnstile 토큰과 함께 이중으로 다른 사이트의 브라우저
// 요청을 막는다. 두 헤더가 모두 없는 요청(브라우저가 아닌 클라이언트 — curl·서버 간 호출)은 막지 않는다.
//   · Sec-Fetch-Site 가 cross-site → 403
//   · Origin 이 있고, 요청의 Host 와 다른 출처이며, 설정의 사이트 주소(MARKLENS_TURNSTILE_EXPECTED_HOSTNAMES —
//     Turnstile 이 확인하는 사이트의 호스트 이름)도 아니면 → 403("null" 같은 불투명한 출처 포함)

export const CROSS_SITE_DETAIL = "다른 사이트에서 보낸 요청은 받을 수 없어요.";

function configuredHostnames(): string[] {
  return (process.env.MARKLENS_TURNSTILE_EXPECTED_HOSTNAMES ?? "")
    .split(",")
    .map((host) => host.trim().toLowerCase())
    .filter(Boolean);
}

/** 이 요청이 다른 사이트의 브라우저에서 왔는가. */
export function isCrossSiteRequest(headers: Headers): boolean {
  const fetchSite = headers.get("sec-fetch-site")?.trim().toLowerCase();
  if (fetchSite === "cross-site") return true;
  const origin = headers.get("origin")?.trim();
  if (!origin) return false;
  let url: URL;
  try {
    url = new URL(origin);
  } catch {
    return true; // "null"·잘못된 값 — 출처를 밝히지 않은 브라우저 요청
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") return true;
  const host = headers.get("host")?.trim().toLowerCase();
  if (host && url.host.toLowerCase() === host) return false;
  return !configuredHostnames().includes(url.hostname.toLowerCase());
}

/** 다른 사이트의 브라우저 요청이면 403 응답, 아니면 null. */
export function crossSiteRejection(request: Request, requestId: string): Response | null {
  return isCrossSiteRequest(request.headers) ? jsonError(403, CROSS_SITE_DETAIL, requestId) : null;
}
