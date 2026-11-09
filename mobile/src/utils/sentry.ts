import * as Sentry from "@sentry/react-native";
import { APP_ENV, SENTRY_DSN } from "../config/env";

export function initMobileSentry() {
  if (!SENTRY_DSN) {
    return;
  }
  Sentry.init({
    dsn: SENTRY_DSN,
    environment: APP_ENV,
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
