import { NextResponse, type NextRequest } from "next/server";
import { contentSecurityPolicy, createNonce } from "@/lib/csp";

// 요청마다 도는 앞단(Next 16 proxy).
//  ① 콘텐츠 보안 정책 — 요청마다 nonce 를 만들어 요청 헤더(Next 가 읽어 자기 인라인 스크립트에 붙임)와 응답
//     헤더에 같은 정책을 싣는다(견고성 점검 R-P2-5).
//  ② 이미지 중계 경로의 잘못된 퍼센트 인코딩(%C0%AE 등) — Next 의 경로 해석이 라우트 처리기보다 먼저 실패해
//     500 이 나므로, 여기서 먼저 400 으로 돌려보낸다(견고성 점검 R-P2-1).

const IMAGE_PREFIX = "/api/images/";
export const BAD_IMAGE_PATH_DETAIL = "이미지 경로가 올바르지 않아요.";

/** 경로의 퍼센트 인코딩이 UTF-8 로 풀리지 않는가. */
export function hasMalformedEncoding(pathname: string): boolean {
  try {
    for (const segment of pathname.split("/")) decodeURIComponent(segment);
    return false;
  } catch {
    return true;
  }
}

export function proxy(request: NextRequest) {
  const nonce = createNonce();
  const policy = contentSecurityPolicy(nonce, process.env.NODE_ENV !== "production");

  // request.nextUrl 은 경로를 풀어 쓰므로 원래 주소의 경로(인코딩 그대로)를 본다
  const rawPath = new URL(request.url).pathname;
  if (rawPath.startsWith(IMAGE_PREFIX) && hasMalformedEncoding(rawPath)) {
    const response = NextResponse.json({ detail: BAD_IMAGE_PATH_DETAIL }, { status: 400 });
    response.headers.set("cache-control", "no-store");
    response.headers.set("Content-Security-Policy", policy);
    const requestId = request.headers.get("x-request-id");
    response.headers.set(
      "X-Request-ID",
      requestId && /^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$/.test(requestId)
        ? requestId
        : crypto.randomUUID(),
    );
    return response;
  }

  const requestHeaders = new Headers(request.headers);
  requestHeaders.set("x-nonce", nonce);
  requestHeaders.set("Content-Security-Policy", policy);
  const response = NextResponse.next({ request: { headers: requestHeaders } });
  response.headers.set("Content-Security-Policy", policy);
  return response;
}

export const config = {
  // 정적 조각(_next/static·글꼴)·이미지 최적화·파비콘은 정책이 필요 없다
  matcher: ["/((?!_next/static|_next/image|favicon.ico).*)"],
};
