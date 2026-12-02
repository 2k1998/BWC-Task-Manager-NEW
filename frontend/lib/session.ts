/**
 * Keeps the user signed in by renewing the short-lived access token with the
 * refresh token before it expires, and implements the "Remember me" choice
 * from the login page.
 *
 * - Remember me ON:  the backend issues a long-lived refresh token that is
 *   renewed on every use, so the user stays signed in until they log out.
 * - Remember me OFF: the session lasts while the browser is open and ends
 *   when the browser is closed.
 *
 * This module registers its own request interceptor on the shared apiClient
 * (apiClient.ts itself is untouched). Axios runs request interceptors in
 * reverse registration order, so this one runs first and the existing one
 * then attaches the fresh token from localStorage.
 */
import axios from 'axios';
import apiClient from './apiClient';
import { getPublicApiBaseUrl } from './apiBase';
import { getAccessToken, getRefreshToken, logout } from './auth';

const SESSION_ONLY_KEY = 'session_only';
const REMEMBERED_EMAIL_KEY = 'remembered_email';
const SESSION_COOKIE = 'bwc_browser_session';
// Renew this long before the access token actually expires.
const REFRESH_MARGIN_MS = 2 * 60 * 1000;

const isBrowser = () => typeof window !== 'undefined';

function safeGet(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function safeSet(key: string, value: string | null): void {
  try {
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, value);
  } catch {
    /* storage unavailable — ignore */
  }
}

function hasSessionCookie(): boolean {
  return document.cookie.split('; ').some((c) => c.startsWith(`${SESSION_COOKIE}=`));
}

/** Called by the login page right before the tokens are stored. */
export function applyRememberMeChoice(rememberMe: boolean, email: string): void {
  if (!isBrowser()) return;
  safeSet(REMEMBERED_EMAIL_KEY, rememberMe ? email : null);
  safeSet(SESSION_ONLY_KEY, rememberMe ? null : '1');
  // Cookie without an expiry: the browser deletes it when it is closed.
  document.cookie = `${SESSION_COOKIE}=1; path=/; SameSite=Lax`;
}

/** Email saved by "Remember me", used to pre-fill the login form. */
export function getRememberedEmail(): string {
  return (isBrowser() && safeGet(REMEMBERED_EMAIL_KEY)) || '';
}

function tokenExpiresAt(token: string): number | null {
  try {
    const part = token.split('.')[1];
    const json = atob(part.replace(/-/g, '+').replace(/_/g, '/'));
    const exp = JSON.parse(json)?.exp;
    return typeof exp === 'number' ? exp * 1000 : null;
  } catch {
    return null;
  }
}

function needsRefresh(token: string): boolean {
  const exp = tokenExpiresAt(token);
  return exp !== null && exp - Date.now() < REFRESH_MARGIN_MS;
}

async function refreshTokens(): Promise<string | null> {
  const refreshToken = getRefreshToken();
  if (!refreshToken) return null;
  try {
    // Plain axios, not apiClient: avoids recursion and the global 401 handler.
    const { data } = await axios.post(`${getPublicApiBaseUrl()}/auth/refresh`, {
      refresh_token: refreshToken,
    });
    localStorage.setItem('access_token', data.access_token);
    localStorage.setItem('refresh_token', data.refresh_token);
    return data.access_token;
  } catch {
    // Refresh tokens are single-use: another open tab may have just rotated
    // it. Give that tab a moment to store the new pair, then use it.
    await new Promise((r) => setTimeout(r, 1000));
    if (getRefreshToken() !== refreshToken) return getAccessToken();
    return null;
  }
}

let inflight: Promise<string | null> | null = null;

/** Returns a valid access token, renewing it first if it is about to expire. */
export function ensureFreshAccessToken(): Promise<string | null> {
  const token = getAccessToken();
  if (!token || !needsRefresh(token)) return Promise.resolve(token);
  if (!inflight) {
    inflight = refreshTokens().finally(() => {
      inflight = null;
    });
  }
  return inflight;
}

if (isBrowser()) {
  // "Remember me" was not ticked and the browser has been closed since the
  // login: end the session before anything else runs.
  if (safeGet(SESSION_ONLY_KEY) === '1' && !hasSessionCookie()) {
    logout();
    safeSet(SESSION_ONLY_KEY, null);
  }

  apiClient.interceptors.request.use(async (config) => {
    const url = config.url || '';
    if (!url.includes('/auth/login') && !url.includes('/auth/refresh')) {
      await ensureFreshAccessToken();
    }
    return config;
  });
}
