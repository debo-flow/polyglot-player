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
} from "@expo-google-fonts/noto-sans-devanagari";
import { LibraryScreen } from "./src/screens/LibraryScreen";
import { UploadScreen } from "./src/screens/UploadScreen";
import { StatusScreen } from "./src/screens/StatusScreen";
import { PlayerScreen } from "./src/screens/PlayerScreen";
import { colors } from "./src/theme/colors";
import { VideoDetail } from "./src/types/video";
import { useIncomingVideoShare } from "./src/utils/useIncomingVideoShare";

type ScreenState =
  | { name: "library" }
  | { name: "upload" }
  | { name: "status"; videoId: string }
  | { name: "player"; video: VideoDetail };

export default function App() {
  const [screen, setScreen] = useState<ScreenState>({ name: "library" });
  const { incomingShare, clearIncomingShare } = useIncomingVideoShare();

  const [fontsLoaded] = useFonts({
    NotoSansDevanagari_400Regular,
    NotoSansDevanagari_600SemiBold,
    NotoSansBengali_400Regular,
    NotoSansBengali_600SemiBold,
  });

  // When a user shares a video file or URL into the app from Gallery/Files/Browser,
  // navigate straight to the UploadScreen with the shared payload pre-populated.
  useEffect(() => {
    if (incomingShare) {
      setScreen({ name: "upload" });
    }
  }, [incomingShare]);

  if (!fontsLoaded) {
    return (
      <View style={styles.loadingContainer}>
        <ActivityIndicator size="large" color={colors.primary} />
      </View>
    );
  }

  return (
    <SafeAreaView style={styles.safeArea}>
      <StatusBar style="light" />
      {screen.name === "library" && (
        <LibraryScreen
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
