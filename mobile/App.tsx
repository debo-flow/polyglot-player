import React, { useEffect, useState } from "react";
import { ActivityIndicator, SafeAreaView, StyleSheet, View } from "react-native";
import { StatusBar } from "expo-status-bar";
import { useFonts } from "expo-font";
import {
  NotoSansDevanagari_400Regular,
  NotoSansDevanagari_600SemiBold,
} from "@expo-google-fonts/noto-sans-devanagari";
import {
  NotoSansBengali_400Regular,
  NotoSansBengali_600SemiBold,
} from "@expo-google-fonts/noto-sans-bengali";
import { setApiAuthToken } from "./src/api/client";
import { AuthScreen } from "./src/screens/AuthScreen";
import { LibraryScreen } from "./src/screens/LibraryScreen";
import { UploadScreen } from "./src/screens/UploadScreen";
import { StatusScreen } from "./src/screens/StatusScreen";
import { PlayerScreen } from "./src/screens/PlayerScreen";
import { colors } from "./src/theme/colors";
import { AuthSession, VideoDetail } from "./src/types/video";
import {
  clearAuthSession,
  getSavedAuthSession,
  saveAuthSession,
} from "./src/utils/authStorage";
import { captureMobileError, initMobileSentry } from "./src/utils/sentry";
import { useIncomingVideoShare } from "./src/utils/useIncomingVideoShare";

initMobileSentry();

type ScreenState =
  | { name: "library" }
  | { name: "upload" }
  | { name: "status"; videoId: string }
  | { name: "player"; video: VideoDetail };

export default function App() {
  const [authSession, setAuthSession] = useState<AuthSession | null>(null);
  const [authChecking, setAuthChecking] = useState(true);
  const [screen, setScreen] = useState<ScreenState>({ name: "library" });
  const { incomingShare, clearIncomingShare } = useIncomingVideoShare();

  const [fontsLoaded] = useFonts({
    NotoSansDevanagari_400Regular,
    NotoSansDevanagari_600SemiBold,
    NotoSansBengali_400Regular,
    NotoSansBengali_600SemiBold,
  });

  useEffect(() => {
    getSavedAuthSession()
      .then((saved) => {
        if (saved) {
          setApiAuthToken(saved.access_token);
          setAuthSession(saved);
        }
      })
      .catch((err) => captureMobileError(err, { stage: "restore_auth" }))
      .finally(() => setAuthChecking(false));
  }, []);

  useEffect(() => {
    if (incomingShare && authSession) {
      setScreen({ name: "upload" });
    }
  }, [incomingShare, authSession]);

  if (!fontsLoaded || authChecking) {
    return (
      <View style={styles.loadingContainer}>
        <ActivityIndicator size="large" color={colors.primary} />
      </View>
    );
  }

  const handleAuthenticated = async (session: AuthSession) => {
    setApiAuthToken(session.access_token);
    await saveAuthSession(session);
    setAuthSession(session);
  };

  const handleLogout = async () => {
    setApiAuthToken(null);
    await clearAuthSession();
    setAuthSession(null);
    setScreen({ name: "library" });
  };

  return (
    <SafeAreaView style={styles.safeArea}>
      <StatusBar style="light" />
      {!authSession ? (
        <AuthScreen onAuthenticated={handleAuthenticated} />
      ) : (
        <>
          {screen.name === "library" && (
            <LibraryScreen
              user={authSession.user}
              onLogout={handleLogout}
              onNavigateUpload={() => setScreen({ name: "upload" })}
              onSelectVideo={(video) => {
                if (video.status === "done") {
                  setScreen({ name: "player", video });
                } else {
                  setScreen({ name: "status", videoId: video.video_id });
                }
              }}
            />
          )}

          {screen.name === "upload" && (
            <UploadScreen
              onBack={() => {
                clearIncomingShare();
                setScreen({ name: "library" });
              }}
              sharedPayload={incomingShare}
              onClearSharedPayload={clearIncomingShare}
              onUploadComplete={(videoId) =>
                setScreen({ name: "status", videoId })
              }
            />
          )}

          {screen.name === "status" && (
            <StatusScreen
              videoId={screen.videoId}
              onBackToLibrary={() => setScreen({ name: "library" })}
              onReadyToPlay={(video) => setScreen({ name: "player", video })}
            />
          )}

          {screen.name === "player" && (
            <PlayerScreen
              video={screen.video}
              onBack={() => setScreen({ name: "library" })}
              onRetranslateTriggered={(videoId) =>
                setScreen({ name: "status", videoId })
              }
            />
          )}
        </>
      )}
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safeArea: {
    flex: 1,
    backgroundColor: colors.background,
  },
  loadingContainer: {
    flex: 1,
    backgroundColor: colors.background,
    justifyContent: "center",
    alignItems: "center",
  },
});
