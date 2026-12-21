/**
 * Optional Sentry initialization for the React frontend.
 * No-ops cleanly when VITE_SENTRY_DSN is not configured or package is absent.
 */
let sentryModule = null;

export async function initClientSentry() {
  const dsn = (import.meta.env.VITE_SENTRY_DSN ?? "").trim();
  if (!dsn) return false;

  try {
    const Sentry = await import("@sentry/react");
    const rawRate = Number(import.meta.env.VITE_SENTRY_TRACES_SAMPLE_RATE ?? "0.1");
    const tracesSampleRate = Number.isFinite(rawRate)
      ? Math.max(0, Math.min(1, rawRate))
      : 0.1;

    Sentry.init({
      dsn,
      environment: import.meta.env.VITE_SENTRY_ENVIRONMENT || import.meta.env.MODE,
      tracesSampleRate,
      sendDefaultPii: false,
    });
    sentryModule = Sentry;
    return true;
  } catch {
    return false;
  }
}

export function captureClientException(error, context = {}) {
  if (!sentryModule) return;
  sentryModule.captureException(error, { extra: context });
}
