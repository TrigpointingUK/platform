import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { MAX_PHOTO_DIMENSION, shrinkPhoto } from "../shrinkPhoto";

let size = { width: 0, height: 0 };

const original = new File(["x".repeat(1000)], "pillar.jpg", { type: "image/jpeg" });

describe("shrinkPhoto", () => {
  const drawImage = vi.fn();
  const close = vi.fn();
  const decode = vi.fn();
  let output: Blob | null;

  beforeEach(() => {
    drawImage.mockReset();
    close.mockReset();
    decode.mockReset().mockImplementation(async () => ({ ...size, close }));
    output = new Blob(["small"], { type: "image/jpeg" });
    vi.stubGlobal("createImageBitmap", decode);
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({
      drawImage,
    } as unknown as CanvasRenderingContext2D);
    vi.spyOn(HTMLCanvasElement.prototype, "toBlob").mockImplementation((done) => done(output));
    vi.spyOn(console, "warn").mockImplementation(() => {});
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it.each([
    [MAX_PHOTO_DIMENSION, 3000],
    [3000, MAX_PHOTO_DIMENSION],
    [800, 600],
  ])("leaves a %i x %i photo untouched", async (width, height) => {
    size = { width, height };
    expect(await shrinkPhoto(original)).toBe(original);
    expect(drawImage).not.toHaveBeenCalled();
  });

  it.each([
    [8000, 6000, 4000, 3000],
    [6000, 8000, 3000, 4000],
    [4001, 3000, 4000, 2999],
  ])("shrinks %i x %i to %i x %i", async (width, height, toWidth, toHeight) => {
    size = { width, height };
    const result = await shrinkPhoto(original);
    expect(drawImage).toHaveBeenCalledWith(expect.anything(), 0, 0, toWidth, toHeight);
    expect(result).not.toBe(original);
    expect(result.name).toBe("pillar.jpg");
    expect(result.type).toBe("image/jpeg");
    expect(result.size).toBe(5);
    expect(decode).toHaveBeenCalledWith(original, { imageOrientation: "from-image" });
    expect(close).toHaveBeenCalled();
  });

  it("sends the original if the browser can't read, draw or save it", async () => {
    size = { width: 8000, height: 6000 };
    output = null;
    expect(await shrinkPhoto(original)).toBe(original);

    output = new Blob(["x".repeat(2000)]); // no smaller than the original
    expect(await shrinkPhoto(original)).toBe(original);

    decode.mockRejectedValue(new Error("unreadable"));
    expect(await shrinkPhoto(original)).toBe(original);
  });
});
