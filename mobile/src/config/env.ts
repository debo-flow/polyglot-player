import Constants from "expo-constants";

export type AppEnvironment = "development" | "staging" | "production";

const ENV_API_FALLBACKS: Record<AppEnvironment, string> = {
  development: "http://192.168.1.100:8000",
  staging: "https://staging-api.polyglotplayer.app",
  production: "https://api.polyglotplayer.app",
};

const rawEnv = (process.env.EXPO_PUBLIC_ENV ||
  Constants.expoConfig?.extra?.appEnv ||
  "development") as AppEnvironment;

export const APP_ENV: AppEnvironment = ENV_API_FALLBACKS[rawEnv]
  ? rawEnv
  : "development";

export const API_BASE_URL: string = (
  process.env.EXPO_PUBLIC_API_URL ||
  Constants.expoConfig?.extra?.apiUrl ||
  ENV_API_FALLBACKS[APP_ENV]
).replace(/\/$/, "");

export const SENTRY_DSN: string =
  process.env.EXPO_PUBLIC_SENTRY_DSN ||
  Constants.expoConfig?.extra?.sentryDsn ||
  "";
