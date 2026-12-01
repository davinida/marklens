import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

afterEach(() => {
  cleanup();
  vi.unstubAllEnvs();
});

// jsdom 31 부터 URL.createObjectURL 이 있지만 jsdom 자신의 Blob 만 받는다 — 시험에서는 그 전처럼 늘
// 가짜 주소를 쓴다(jsdom 27 에는 이 함수가 없어 아래 가짜가 늘 쓰였다).
URL.createObjectURL = vi.fn(() => "blob:marklens-preview");
URL.revokeObjectURL = vi.fn();

if (typeof HTMLDialogElement !== "undefined") {
  HTMLDialogElement.prototype.showModal ??= function showModal() {
    this.setAttribute("open", "");
  };
  HTMLDialogElement.prototype.close ??= function close() {
    this.removeAttribute("open");
  };
}
