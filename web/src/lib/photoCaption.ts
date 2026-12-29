/** Longest caption the API accepts (PHOTO_CAPTION_MAX_LENGTH in api/schemas/tphoto.py). */
export const PHOTO_CAPTION_MAX_LENGTH = 80;

/**
 * Length as the API and database count it: an emoji is one character, where
 * `caption.length` would make it two.
 */
export function captionLength(caption: string): number {
  return [...caption].length;
}

export function isCaptionTooLong(caption: string): boolean {
  return captionLength(caption) > PHOTO_CAPTION_MAX_LENGTH;
}
