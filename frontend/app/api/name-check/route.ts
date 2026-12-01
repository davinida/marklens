import { z } from "zod";
import {
  backendHeaders,
  backendSignal,
  getBackendConfig,
  jsonError,
  safeResponseHeaders,
  upstreamFailure,
} from "@/lib/server/backend";
import {
  turnstileErrorResponse,
  verifyTurnstile,
} from "@/lib/server/turnstile";
import { getRequestId } from "@/lib/server/request-id";
import { crossSiteRejection } from "@/lib/server/origin";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const BodySchema = z.object({
  name: z.string().trim().min(1).max(100),
  turnstileToken: z.string().min(1).max(2048),
});

async function callBackend(
  name: string,
  request: Request,
  requestId: string,
): Promise<Response> {
  // 백엔드의 deprecated GET 경로가 제거되어(질의가 URL/프록시 로그에 남는 문제)
  // 본문 기반 POST 계약만 사용한다 — GET 폴백도 함께 제거됨.
  const config = getBackendConfig();
  const headers = backendHeaders(config, requestId, {
    "content-type": "application/json",
  });
  return fetch(`${config.baseUrl}/name-check`, {
    method: "POST",
    headers,
    body: JSON.stringify({ name }),
    cache: "no-store",
    redirect: "error",
    signal: backendSignal(request.signal),
  });
}

export async function POST(request: Request): Promise<Response> {
  const requestId = getRequestId(request.headers);
  // 다른 사이트의 브라우저 요청은 Turnstile 확인 전에 막는다(견고성 점검 R-P2-3)
  const crossSite = crossSiteRejection(request, requestId);
  if (crossSite) return crossSite;
  let input: z.infer<typeof BodySchema>;
  try {
    input = BodySchema.parse(await request.json());
  } catch {
    return jsonError(422, "상표 이름을 1자에서 100자 사이로 입력해 주세요.", requestId);
  }

  try {
    await verifyTurnstile(input.turnstileToken, request.headers);
  } catch (error) {
    return turnstileErrorResponse(error, requestId) ?? upstreamFailure(error, requestId);
  }

  try {
    const upstream = await callBackend(input.name, request, requestId);
    return new Response(upstream.body, {
      status: upstream.status,
      headers: safeResponseHeaders(upstream, requestId),
    });
  } catch (error) {
    return upstreamFailure(error, requestId);
  }
}
