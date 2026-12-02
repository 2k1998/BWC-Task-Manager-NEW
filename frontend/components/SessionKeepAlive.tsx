'use client';

import { useEffect } from 'react';
// Importing the module registers the token-refresh interceptor before any
// provider makes its first API call.
import { ensureFreshAccessToken } from '@/lib/session';

const CHECK_INTERVAL_MS = 60 * 1000;

/**
 * Renews the access token in the background, even when the page is idle, so
 * that websocket reconnects and the next click always have a valid token.
 */
export default function SessionKeepAlive() {
  useEffect(() => {
    const check = () => {
      ensureFreshAccessToken();
    };
    const onVisible = () => {
      if (document.visibilityState === 'visible') check();
    };
    const id = setInterval(check, CHECK_INTERVAL_MS);
    document.addEventListener('visibilitychange', onVisible);
    window.addEventListener('focus', check);
    return () => {
      clearInterval(id);
      document.removeEventListener('visibilitychange', onVisible);
      window.removeEventListener('focus', check);
    };
  }, []);

  return null;
}
