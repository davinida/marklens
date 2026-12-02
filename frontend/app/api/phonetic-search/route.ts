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

// name-check 라우트와 같은 본문 계약. top_k 는 선택(미지정 시 백엔드 기본값).
const BodySchema = z.object({
  name: z.string().trim().min(1).max(100),
  turnstileToken: z.string().min(1).max(2048),
  top_k: z.number().int().min(1).max(20).optional(),
});

// 본문 검사가 실패하면 틀린 필드에 맞는 문장 하나(상태 422 그대로 — 2026-12-02 동결 정리; 그 전에는
// 어느 필드가 틀려도 이름 문장). top_k 는 통합 검색 중계와 같은 꼴, 토큰은 Turnstile 확인과 같은 문장
const NAME_DETAIL = "상표 이름을 1자에서 100자 사이로 입력해 주세요.";
const TOP_K_DETAIL = "결과 개수는 1개에서 20개 사이여야 해요.";
const TOKEN_DETAIL = "자동 요청 확인을 완료해 주세요.";

function bodyErrorDetail(error: z.ZodError): string {
  const fields = new Set(error.issues.map((issue) => String(issue.path[0] ?? "")));
  if (fields.has("name")) return NAME_DETAIL;
  if (fields.has("top_k")) return TOP_K_DETAIL;
  if (fields.has("turnstileToken")) return TOKEN_DETAIL;
  return NAME_DETAIL;
}

async function callBackend(
  input: { name: string; top_k?: number },
  request: Request,
  requestId: string,
): Promise<Response> {
  const config = getBackendConfig();
  const headers = backendHeaders(config, requestId, {
    "content-type": "application/json",
  });
  return fetch(`${config.baseUrl}/phonetic-search`, {
    method: "POST",
    headers,
    body: JSON.stringify(input),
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
  } catch (error) {
    const detail = error instanceof z.ZodError ? bodyErrorDetail(error) : NAME_DETAIL;
    return jsonError(422, detail, requestId);
  }

  try {
    await verifyTurnstile(input.turnstileToken, request.headers);
  } catch (error) {
    return turnstileErrorResponse(error, requestId) ?? upstreamFailure(error, requestId);
  }

  try {
    const upstream = await callBackend(
      input.top_k === undefined
        ? { name: input.name }
        : { name: input.name, top_k: input.top_k },
      request,
      requestId,
    );
    return new Response(upstream.body, {
      status: upstream.status,
      headers: safeResponseHeaders(upstream, requestId),
    });
  } catch (error) {
    return upstreamFailure(error, requestId);
  }
}
