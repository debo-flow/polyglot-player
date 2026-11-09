import * as Sentry from "@sentry/react-native";

const SENTRY_DSN = process.env.EXPO_PUBLIC_SENTRY_DSN || "";

export function initMobileSentry() {
  if (!SENTRY_DSN) {
    return;
  }
  Sentry.init({
    dsn: SENTRY_DSN,
    tracesSampleRate: 0.2,
    enableNative: true,
  });
}

export function captureMobileError(
  error: unknown,
  context?: Record<string, unknown>
) {
  if (!SENTRY_DSN) {
    return;
  }
  Sentry.captureException(error, { extra: context });
}
