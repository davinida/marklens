import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import ImageCropDialog from "@/components/ImageCropDialog";
import { cropImageFile } from "@/lib/crop";

vi.mock("@/lib/crop", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/crop")>()),
  cropImageFile: vi.fn(),
}));

/** 원본 이미지의 표시 크기를 정한다 — jsdom 은 배치를 하지 않아 width·height 가 늘 0 이다. */
function setDisplaySize(image: HTMLElement, width: number, height: number) {
  Object.defineProperty(image, "width", { configurable: true, value: width });
  Object.defineProperty(image, "height", { configurable: true, value: height });
}

function renderLoadedDialog() {
  vi.mocked(cropImageFile).mockResolvedValue(
    new File(["crop"], "logo-crop.webp", { type: "image/webp" }),
  );
  render(
    <ImageCropDialog
      file={new File(["image"], "logo.png", { type: "image/png" })}
      sourceUrl="blob:logo-preview"
      onApply={vi.fn()}
      onCancel={vi.fn()}
    />,
  );
  const image = screen.getByRole("img", { name: "자를 원본 이미지" });
  setDisplaySize(image, 300, 200);
  fireEvent.load(image);
  return image;
}

describe("ImageCropDialog", () => {
  it("keeps the crop controls in a viewport-bounded scroll area", async () => {
    const onCancel = vi.fn();
    const user = userEvent.setup();
    render(
      <ImageCropDialog
        file={new File(["image"], "logo.png", { type: "image/png" })}
        sourceUrl="blob:logo-preview"
        onApply={vi.fn()}
        onCancel={onCancel}
      />,
    );

    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveClass(
      "max-h-[calc(100dvh-1rem)]",
      "overflow-y-auto",
      "overscroll-contain",
    );
    const workspace = Array.from(dialog.querySelectorAll("div")).find((node) =>
      node.classList.contains("max-h-[52dvh]"),
    );
    expect(workspace).toHaveClass(
      "min-h-[min(18rem,40dvh)]",
      "overflow-auto",
    );

    await user.click(screen.getByRole("button", { name: "취소" }));
    expect(onCancel).toHaveBeenCalledOnce();
  });

  it("crops the initial selection in display pixels when the size has not changed", async () => {
    const user = userEvent.setup();
    const image = renderLoadedDialog();

    await user.click(screen.getByRole("button", { name: "선택 영역 사용" }));

    expect(cropImageFile).toHaveBeenCalledOnce();
    const [croppedImage, selection, sourceName] = vi.mocked(cropImageFile).mock.calls[0];
    expect(croppedImage).toBe(image);
    expect(selection).toEqual({ unit: "px", x: 15, y: 10, width: 270, height: 180 });
    expect(sourceName).toBe("logo.png");
  });

  it("measures the selection at the display size when the button is pressed", async () => {
    // 창 크기를 바꾸거나 폰을 돌려 표시 크기가 달라진 뒤에도 화면의 틀(5%·90%)과 같은 영역을 자른다 —
    // 배율(lib/crop.ts)이 누를 때의 표시 크기로 계산되므로 선택도 그 크기 기준이어야 한다.
    const user = userEvent.setup();
    const image = renderLoadedDialog();
    setDisplaySize(image, 150, 100);

    await user.click(screen.getByRole("button", { name: "선택 영역 사용" }));

    expect(cropImageFile).toHaveBeenCalledOnce();
    const [, selection] = vi.mocked(cropImageFile).mock.calls[0];
    expect(selection).toEqual({ unit: "px", x: 7.5, y: 5, width: 135, height: 90 });
  });
});
