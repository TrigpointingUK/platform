/** Avatars are cached by Cloudflare. Staging shares production's. */
const AVATAR_BASE = "https://avatars.trigpointing.uk";

/** Where a member's avatar is served from, if they have one. */
export function avatarUrl(userId: number): string {
  return `${AVATAR_BASE}/U${userId.toString().padStart(5, "0")}.jpg`;
}
