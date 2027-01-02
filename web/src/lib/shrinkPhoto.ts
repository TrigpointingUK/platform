/**
 * Longest side the API keeps, in pixels: MAX_IMAGE_DIMENSION in
 * api/core/config.py, which a test there checks against this.
 */
export const MAX_PHOTO_DIMENSION = 4000;

/** As near to the original as the API's own copies, which use 95 too. */
const JPEG_QUALITY = 0.95;

/**
 * Shrink a photo the API would shrink anyway, so there is less to upload.
 *
 * Photos already within the limit are returned untouched. So is any photo the
 * browser can't shrink, which the API then handles as before.
 */
export async function shrinkPhoto(file: File): Promise<File> {
  let image: ImageBitmap | undefined;
  try {
    // Not an <img> with a blob: URL, which the site's security policy blocks.
    // "from-image" applies the photo's EXIF rotation.
    image = await createImageBitmap(file, { imageOrientation: "from-image" });
    const longest = Math.max(image.width, image.height);
    if (longest <= MAX_PHOTO_DIMENSION) return file;

    const scale = MAX_PHOTO_DIMENSION / longest;
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(image.width * scale));
    canvas.height = Math.max(1, Math.round(image.height * scale));
    const ctx = canvas.getContext("2d");
    if (!ctx) return file;
    ctx.imageSmoothingQuality = "high";
    ctx.drawImage(image, 0, 0, canvas.width, canvas.height);

    const blob = await new Promise<Blob | null>((resolve) =>
      canvas.toBlob(resolve, "image/jpeg", JPEG_QUALITY)
    );
    // Frees the pixels now rather than at the next garbage collection
    canvas.width = 0;
    if (!blob || blob.size >= file.size) return file;
    return new File([blob], file.name, { type: "image/jpeg" });
  } catch (error) {
    console.warn("Uploading the photo at its original size:", error);
    return file;
  } finally {
    image?.close(); // frees the decoded pixels straight away
  }
}
