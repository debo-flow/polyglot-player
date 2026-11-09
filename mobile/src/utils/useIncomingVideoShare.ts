import { useEffect, useState } from "react";
import * as Linking from "expo-linking";
import { useShareIntent } from "expo-share-intent";
import { SharedMediaPayload } from "../types/video";

/**
 * Captures videos or direct video URLs shared into the app from the OS Gallery,
 * File Manager, or Browser Share Sheet (Android SEND intent & iOS Share Extension).
 */
export function useIncomingVideoShare() {
  const { hasShareIntent, shareIntent, resetShareIntent } = useShareIntent({
    debug: false,
    resetOnBackground: false,
  });

  const [incomingShare, setIncomingShare] =
    useState<SharedMediaPayload | null>(null);

  // 1. Handle native Share Extension / Android SEND intent payloads via expo-share-intent
  useEffect(() => {
    if (!hasShareIntent || !shareIntent) return;

    if (shareIntent.files && shareIntent.files.length > 0) {
      const file = shareIntent.files[0];
      setIncomingShare({
        kind: "file",
        fileUri: file.path,
        fileName:
          file.fileName || file.path.split("/").pop() || "shared_video.mp4",
        mimeType: file.mimeType || "video/mp4",
      });
      return;
    }

    const sharedUrl = shareIntent.webUrl || shareIntent.text;
    if (sharedUrl && /^https?:\/\//i.test(sharedUrl.trim())) {
      setIncomingShare({
        kind: "url",
        url: sharedUrl.trim(),
      });
    }
  }, [hasShareIntent, shareIntent]);

  // 2. Handle direct file://, content://, or polyglot://?url=... deep links via expo-linking
  useEffect(() => {
    const handleDeepLinkUrl = (rawUrl: string | null) => {
      if (!rawUrl) return;

      if (rawUrl.startsWith("file://") || rawUrl.startsWith("content://")) {
        const name = rawUrl.split("/").pop() || "shared_video.mp4";
        setIncomingShare({
          kind: "file",
          fileUri: rawUrl,
          fileName: name,
          mimeType: "video/mp4",
        });
        return;
      }

      const parsed = Linking.parse(rawUrl);
      const queryUrl = parsed.queryParams?.url;
      if (typeof queryUrl === "string" && /^https?:\/\//i.test(queryUrl)) {
        setIncomingShare({
          kind: "url",
          url: queryUrl.trim(),
        });
      }
    };

    Linking.getInitialURL().then(handleDeepLinkUrl).catch(() => {});
    const sub = Linking.addEventListener("url", (event) =>
      handleDeepLinkUrl(event.url)
    );
    return () => sub.remove();
  }, []);

  const clearIncomingShare = () => {
    setIncomingShare(null);
    resetShareIntent();
  };

  return {
    incomingShare,
    clearIncomingShare,
  };
}
