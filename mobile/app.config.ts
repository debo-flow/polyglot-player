import { ConfigContext, ExpoConfig } from "expo/config";

type AppEnv = "development" | "staging" | "production";

const ENV_DEFAULTS: Record<
  AppEnv,
  {
    name: string;
    bundleId: string;
    apiUrl: string;
  }
> = {
  development: {
    name: "Polyglot (Dev)",
    bundleId: "com.polyglot.dubplayer.dev",
    apiUrl: "http://192.168.1.100:8000",
  },
  staging: {
    name: "Polyglot (Staging)",
    bundleId: "com.polyglot.dubplayer.staging",
    apiUrl: "https://staging-api.polyglotplayer.app",
  },
  production: {
    name: "Polyglot Dub Player",
    bundleId: "com.polyglot.dubplayer",
    apiUrl: "https://api.polyglotplayer.app",
  },
};

export default ({ config }: ConfigContext): ExpoConfig => {
  const rawEnv = (process.env.EXPO_PUBLIC_ENV || "development") as AppEnv;
  const appEnv: AppEnv = ENV_DEFAULTS[rawEnv] ? rawEnv : "development";
  const envPreset = ENV_DEFAULTS[appEnv];

  const apiUrl = process.env.EXPO_PUBLIC_API_URL || envPreset.apiUrl;

  return {
    ...config,
    name: envPreset.name,
    slug: "polyglot-dub-player",
    scheme: "polyglot",
    version: "1.5.0",
    orientation: "portrait",
    userInterfaceStyle: "dark",
    icon: "./assets/icon.png",
    splash: {
      image: "./assets/splash.png",
      resizeMode: "contain",
      backgroundColor: "#0B0F17",
    },
    ios: {
      supportsTablet: true,
      bundleIdentifier: envPreset.bundleId,
      infoPlist: {
        NSPhotoLibraryUsageDescription:
          "Polyglot Dub Player needs access to your video library so you can select videos to transcribe, caption, and dub.",
        UIBackgroundModes: ["audio"],
      },
    },
    android: {
      package: envPreset.bundleId,
      adaptiveIcon: {
        foregroundImage: "./assets/adaptive-icon.png",
        backgroundColor: "#0B0F17",
      },
      permissions: ["READ_MEDIA_VIDEO", "INTERNET"],
      intentFilters: [
        {
          action: "SEND",
          category: ["DEFAULT"],
          data: [{ mimeType: "video/*" }, { mimeType: "text/plain" }],
        },
      ],
    },
    extra: {
      appEnv,
      apiUrl,
      sentryDsn: process.env.EXPO_PUBLIC_SENTRY_DSN || "",
      eas: {
        projectId: "00000000-0000-0000-0000-000000000000",
      },
    },
    plugins: [
      "expo-video",
      [
        "expo-audio",
        {
          enableBackgroundPlayback: true,
          enableBackgroundRecording: false,
        },
      ],
      [
        "expo-image-picker",
        {
          photosPermission:
            "Allow access to your media library to select videos for captioning and dubbing.",
        },
      ],
      [
        "expo-share-intent",
        {
          iosActivationRules: {
            NSExtensionActivationSupportsMovieWithMaxCount: 1,
            NSExtensionActivationSupportsFileWithMaxCount: 1,
            NSExtensionActivationSupportsWebURLWithMaxCount: 1,
            NSExtensionActivationSupportsText: true,
          },
          androidIntentFilters: ["video/*", "text/*"],
        },
      ],
    ],
  };
};
