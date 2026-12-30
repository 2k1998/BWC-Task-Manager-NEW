import { getAccessToken } from '@/lib/auth';
import { getPublicApiBaseUrl } from '@/lib/apiBase';

const PROFILE_PHOTO_PATH = /^\/profile\/[0-9a-fA-F-]{36}\/photo(?:\?.*)?$/;

export function isApiProfilePhotoUrl(photoUrl: string | null | undefined): photoUrl is string {
  if (!photoUrl) return false;
  if (photoUrl.startsWith('blob:')) return true;
  return PROFILE_PHOTO_PATH.test(photoUrl);
}

/**
 * Load a profile photo through the authenticated API.
 * Uses fetch rather than apiClient so a missing photo does not trigger the
 * global 404 toast. Arbitrary remote URLs are rejected.
 */
export async function loadProfilePhotoObjectUrl(photoUrl: string): Promise<string | null> {
  if (photoUrl.startsWith('blob:')) return photoUrl;
  if (!PROFILE_PHOTO_PATH.test(photoUrl)) return null;

  const token = getAccessToken();
  if (!token) return null;

  const response = await fetch(`${getPublicApiBaseUrl()}${photoUrl}`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!response.ok) return null;
  const blob = await response.blob();
  if (!blob.type.startsWith('image/')) return null;
  return URL.createObjectURL(blob);
}
