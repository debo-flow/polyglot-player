import React, { useState } from "react";
import { SafeAreaView, StyleSheet } from "react-native";
import { StatusBar } from "expo-status-bar";
import { LibraryScreen } from "./src/screens/LibraryScreen";
import { UploadScreen } from "./src/screens/UploadScreen";
import { StatusScreen } from "./src/screens/StatusScreen";
import { PlayerScreen } from "./src/screens/PlayerScreen";
import { colors } from "./src/theme/colors";
import { VideoDetail } from "./src/types/video";

type ScreenState =
  | { name: "library" }
  | { name: "upload" }
  | { name: "status"; videoId: string }
  | { name: "player"; video: VideoDetail };

export default function App() {
  const [screen, setScreen] = useState<ScreenState>({ name: "library" });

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
          onBack={() => setScreen({ name: "library" })}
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
});
