// 올린 로고 파일을 자르기 창에 넘기기 전에 원본을 끝까지 디코드해 본다(견고성 점검 R-P2-10).
// 반쯤 잘린 PNG·JPG·WEBP 는 <img> 가 위쪽만 그려 자르기 창이 정상처럼 진행되고, 서버는 자른 결과(WEBP)만
// 받아 알아채지 못한다. createImageBitmap 은 이런 파일을 거절한다(Chromium 실측 — img.decode() 는 통과).

export const DAMAGED_FILE_MESSAGE = "파일이 손상됐어요. 다른 파일을 골라 주세요.";

/**
 * 파일을 끝까지 디코드할 수 있으면 true. createImageBitmap 이 없는 환경(시험의 jsdom·아주 오래된
 * 브라우저)에서는 검사하지 않고 true — 그 뒤 자르기 창의 <img> 오류 처리가 그대로 남는다.
 */
export async function decodesFully(file: Blob): Promise<boolean> {
  if (typeof createImageBitmap !== "function") return true;
  try {
    const bitmap = await createImageBitmap(file);
    bitmap.close();
    return true;
  } catch {
    return false;
  }
}
