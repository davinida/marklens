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
import { cleanInputName } from "@/lib/markName";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const ALLOWED_TYPES = new Set(["image/png", "image/jpeg", "image/webp"]);
const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;
const MAX_MULTIPART_BYTES = MAX_UPLOAD_BYTES + 1024 * 1024;
const GOODS_CODE = /^[GS][0-9]{4,6}$/;
const MARK_TYPES = new Set(["문자", "도형", "결합"]);
// 필드 이름 대신 화면의 말(계약 v2 §4-11) — 조사까지 붙인 주어. 백엔드(search.py FIELD_SUBJECTS)와 같은 문장
const FIELD_SUBJECTS = { name: "상표 이름은", type_override: "유형은" } as const;
// 백엔드(backend/src/core/validation.py)와 같은 문장·같은 상한(계약 v2 §5-8 G-4·G-6·G-9, 2026-12-01)
const UNREADABLE_REQUEST_DETAIL = "보낸 내용을 읽을 수 없어요. 다시 시도해 주세요.";
const FIELD_LIMIT_DETAIL = "보낸 항목이 너무 많아요. 한 번에 1,000개까지 보낼 수 있어요.";
const UNREADABLE_NAME_DETAIL = "상표 이름의 글자를 읽을 수 없어요. 다시 입력해 주세요.";
const FORM_FIELD_LIMIT = 1000; // 글자 필드·파일 각각 — 백엔드(Starlette 기본)와 같은 수
// 읽지 못한 글자 자리에 들어가는 대체 문자(U+FFFD) — 브라우저·Node 는 잘못된 UTF-8 을 이 글자로 바꿔 읽는다
const REPLACEMENT_CHARACTER = String.fromCharCode(0xfffd);

export async function POST(request: Request): Promise<Response> {
  const requestId = getRequestId(request.headers);
  // 다른 사이트의 브라우저 요청은 Turnstile 확인 전에 막는다(견고성 점검 R-P2-3)
  const crossSite = crossSiteRejection(request, requestId);
  if (crossSite) return crossSite;
  const contentLength = Number(request.headers.get("content-length") || "0");
  if (Number.isFinite(contentLength) && contentLength > MAX_MULTIPART_BYTES) {
    return jsonError(413, "파일이 너무 커요. 10MB 이하로 올려주세요.", requestId);
  }

  const topKValues = new URL(request.url).searchParams.getAll("top_k");
  const rawTopK = topKValues[0] ?? "5";
  const topK = Number(rawTopK);
  if (topKValues.length > 1 || !/^[0-9]+$/.test(rawTopK) || !Number.isInteger(topK) || topK < 1 || topK > 20) {
    return jsonError(422, "결과 개수는 1개에서 20개 사이여야 해요.", requestId);
  }

  try {
    await verifyTurnstile(request.headers.get("x-turnstile-token"), request.headers);
  } catch (error) {
    return turnstileErrorResponse(error, requestId) ?? upstreamFailure(error, requestId);
  }

  let form: FormData;
  try {
    form = await request.formData();
  } catch {
    return jsonError(400, UNREADABLE_REQUEST_DETAIL, requestId);
  }
  let textFields = 0;
  let files = 0;
  for (const value of form.values()) {
    if (typeof value === "string") textFields += 1;
    else files += 1;
  }
  if (textFields > FORM_FIELD_LIMIT || files > FORM_FIELD_LIMIT) {
    return jsonError(400, FIELD_LIMIT_DETAIL, requestId);
  }

  if (form.getAll("image").length > 1) {
    return jsonError(422, "로고는 한 번만 보낼 수 있어요.", requestId);
  }
  const image = form.get("image");
  if (image !== null) {
    if (!(image instanceof File)) {
      return jsonError(415, "PNG, JPG, WEBP 이미지만 올릴 수 있어요.", requestId);
    }
    if (image.size === 0) {
      return jsonError(400, "분석할 이미지 파일을 선택해 주세요.", requestId);
    }
    if (image.size > MAX_UPLOAD_BYTES) {
      return jsonError(413, "파일이 너무 커요. 10MB 이하로 올려주세요.", requestId);
    }
    if (!ALLOWED_TYPES.has(image.type)) {
      return jsonError(415, "PNG, JPG, WEBP 이미지만 올릴 수 있어요.", requestId);
    }
  }

  for (const field of ["name", "type_override"] as const) {
    if (form.getAll(field).length > 1) {
      return jsonError(422, `${FIELD_SUBJECTS[field]} 한 번만 보낼 수 있어요.`, requestId);
    }
    if (form.get(field) instanceof File) {
      return jsonError(422, `${FIELD_SUBJECTS[field]} 글자로 보내 주세요.`, requestId);
    }
  }

  // 읽지 못한 글자(대체 문자 U+FFFD)가 든 이름은 400 — 백엔드와 같은 문장(G-4)
  const rawName = (form.get("name") as string | null) ?? "";
  if (rawName.includes(REPLACEMENT_CHARACTER)) {
    return jsonError(400, UNREADABLE_NAME_DETAIL, requestId);
  }
  // 백엔드와 같은 정리(서식·제어 문자 정리 → NFC → 앞뒤 공백) 뒤에 길이를 센다 — 견고성 점검 B14·G-1
  const name = cleanInputName(rawName);
  if (Array.from(name).length > 100) {
    return jsonError(422, "상표 이름은 100자 이하로 입력해 주세요.", requestId);
  }

  const rawGoods = form.getAll("goods_codes");
  if (rawGoods.some((value) => typeof value !== "string")) {
    return jsonError(422, "유사군 코드는 글자로 보내 주세요.", requestId);
  }
  const goodsCodes = [...new Set(
    (rawGoods as string[])
      .flatMap((value) => value.split(","))
      .map((value) => value.trim().toUpperCase())
      .filter(Boolean),
  )];
  if (goodsCodes.length > 60 || goodsCodes.some((code) => !GOODS_CODE.test(code))) {
    return jsonError(422, "유사군 코드는 G 또는 S와 숫자 4~6자리로, 최대 60개까지 입력해 주세요.", requestId);
  }

  const typeOverride = form.get("type_override") as string | null;
  if (typeOverride !== null && !MARK_TYPES.has(typeOverride)) {
    return jsonError(422, "유형은 문자·도형·결합 중 하나로 골라 주세요.", requestId);
  }
  if (image === null && !name && goodsCodes.length === 0) {
    return jsonError(400, "로고·상표 이름·업종 중 하나는 넣어 주세요.", requestId);
  }

  // Rebuild the body so verification tokens and unvalidated fields never cross the BFF.
  const upstreamForm = new FormData();
  if (image instanceof File) upstreamForm.append("image", image, image.name);
  if (name) upstreamForm.append("name", name);
  for (const code of goodsCodes) upstreamForm.append("goods_codes", code);
  if (typeOverride !== null) upstreamForm.append("type_override", typeOverride);

  try {
    const config = getBackendConfig();
    const upstream = await fetch(`${config.baseUrl}/search/v2?top_k=${topK}`, {
      method: "POST",
      headers: backendHeaders(config, requestId),
      body: upstreamForm,
      cache: "no-store",
      redirect: "error",
      signal: backendSignal(request.signal),
    });
    return new Response(upstream.body, {
      status: upstream.status,
      headers: safeResponseHeaders(upstream, requestId),
    });
  } catch (error) {
    return upstreamFailure(error, requestId);
  }
}
