import React, { useEffect, useRef, useState } from "react";
import {
  ScrollView,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from "react-native";
import { useVideoPlayer, VideoView } from "expo-video";
import { Audio } from "expo-av";
import { fetchVttText } from "../api/client";
import { colors } from "../theme/colors";
import {
  AudioSelection,
  CaptionSelection,
  LANGUAGE_LABELS,
  LanguageCode,
  VideoDetail,
  VttCue,
} from "../types/video";
import { parseVtt } from "../utils/vttParser";

interface Props {
  video: VideoDetail;
  onBack: () => void;
}

const CAPTION_OPTIONS: { key: CaptionSelection; label: string }[] = [
  { key: "off", label: "Off" },
  { key: "hi", label: "Hindi" },
  { key: "bn", label: "Bengali" },
  { key: "en", label: "English" },
];

const AUDIO_OPTIONS: { key: AudioSelection; label: string }[] = [
  { key: "original", label: "Original" },
  { key: "hi", label: "Hindi" },
  { key: "bn", label: "Bengali" },
  { key: "en", label: "English" },
];

export const PlayerScreen: React.FC<Props> = ({ video, onBack }) => {
  const defaultCaption: CaptionSelection =
    video.source_language && video.captions[video.source_language]
      ? video.source_language
      : "off";

  const [captionLang, setCaptionLang] =
    useState<CaptionSelection>(defaultCaption);
  const [audioLang, setAudioLang] = useState<AudioSelection>("original");
  const [cuesByLang, setCuesByLang] = useState<
    Partial<Record<LanguageCode, VttCue[]>>
  >({});
  const [activeCueText, setActiveCueText] = useState<string>("");
  const [currentTime, setCurrentTime] = useState<number>(0);
  const [isPlaying, setIsPlaying] = useState<boolean>(false);

  const dubSoundRef = useRef<Audio.Sound | null>(null);

  const player = useVideoPlayer(video.video_url, (p) => {
    p.loop = false;
  });

  // Load .vtt file whenever a caption language is selected
  useEffect(() => {
    if (captionLang === "off") {
      setActiveCueText("");
      return;
    }
    const vttUrl = video.captions[captionLang];
    if (!vttUrl || cuesByLang[captionLang]) return;

    fetchVttText(vttUrl)
      .then((raw) => {
        const parsed = parseVtt(raw);
        setCuesByLang((prev) => ({ ...prev, [captionLang]: parsed }));
      })
      .catch(() => {
        setActiveCueText("[Captions unavailable for this language]");
      });
  }, [captionLang, video.captions, cuesByLang]);

  // Handle Dub Audio Track loading & original audio muting (Ready for Stage 3)
  useEffect(() => {
    let isCancelled = false;

    const setupDubTrack = async () => {
      if (dubSoundRef.current) {
        await dubSoundRef.current.unloadAsync();
        dubSoundRef.current = null;
      }

      if (audioLang === "original") {
        player.muted = false;
        return;
      }

      const dubUrl = video.dubbed_audio[audioLang];
      if (!dubUrl) {
        player.muted = false;
        return;
      }

      player.muted = true;
      const { sound } = await Audio.Sound.createAsync(
        { uri: dubUrl },
        {
          shouldPlay: player.playing,
          positionMillis: Math.round(player.currentTime * 1000),
        }
      );

      if (isCancelled) {
        await sound.unloadAsync();
        return;
      }
      dubSoundRef.current = sound;
    };

    setupDubTrack();

    return () => {
      isCancelled = true;
      if (dubSoundRef.current) {
        dubSoundRef.current.unloadAsync();
        dubSoundRef.current = null;
      }
    };
  }, [audioLang, video.dubbed_audio, player]);

  // High-frequency sync loop (100ms): updates VTT cues and enforces <200ms dub drift
  useEffect(() => {
    const interval = setInterval(async () => {
      const timeSec = player.currentTime || 0;
      const playingNow = player.playing;
      setCurrentTime(timeSec);
      setIsPlaying(playingNow);

      // 1. Sync active VTT caption cue
      if (captionLang !== "off") {
        const cues = cuesByLang[captionLang] || [];
        const active = cues.find(
          (c) => timeSec >= c.start && timeSec <= c.end
        );
        setActiveCueText(active ? active.text : "");
      } else {
        setActiveCueText("");
      }

      // 2. Sync Dub Audio track if active (drift threshold: 200ms)
      if (audioLang !== "original" && dubSoundRef.current) {
        const status = await dubSoundRef.current.getStatusAsync();
        if (status.isLoaded) {
          if (playingNow && !status.isPlaying) {
            await dubSoundRef.current.playFromPositionAsync(
              Math.round(timeSec * 1000)
            );
          } else if (!playingNow && status.isPlaying) {
            await dubSoundRef.current.pauseAsync();
          } else if (playingNow && status.isPlaying) {
            const driftMs = Math.abs(status.positionMillis - timeSec * 1000);
            if (driftMs > 200) {
              await dubSoundRef.current.setPositionAsync(
                Math.round(timeSec * 1000)
              );
            }
          }
        }
      }
    }, 100);

    return () => clearInterval(interval);
  }, [player, captionLang, cuesByLang, audioLang]);

  const togglePlayPause = () => {
    if (player.playing) {
      player.pause();
    } else {
      player.play();
    }
  };

  const seekBy = async (deltaSeconds: number) => {
    const duration = video.duration_seconds || 60;
    const target = Math.max(
      0,
      Math.min(duration, (player.currentTime || 0) + deltaSeconds)
    );
    player.currentTime = target;
    if (dubSoundRef.current) {
      await dubSoundRef.current.setPositionAsync(Math.round(target * 1000));
    }
  };

  return (
    <ScrollView style={styles.container}>
      <View style={styles.header}>
        <TouchableOpacity onPress={onBack}>
          <Text style={styles.backText}>← Library</Text>
        </TouchableOpacity>
        <Text style={styles.title} numberOfLines={1}>
          {video.title}
        </Text>
        <View style={{ width: 60 }} />
      </View>

      <View style={styles.videoWrapper}>
        <VideoView
          player={player}
          style={styles.videoView}
          nativeControls={false}
          contentFit="contain"
        />

        {activeCueText !== "" && (
          <View style={styles.captionOverlay}>
            <Text style={styles.captionText}>{activeCueText}</Text>
          </View>
        )}
      </View>

      {/* Custom Playback Transport Controls */}
      <View style={styles.transportBar}>
        <TouchableOpacity
          style={styles.seekBtn}
          onPress={() => seekBy(-5)}
        >
          <Text style={styles.seekBtnText}>↺ 5s</Text>
        </TouchableOpacity>

        <TouchableOpacity style={styles.playBtn} onPress={togglePlayPause}>
          <Text style={styles.playBtnText}>
            {isPlaying ? "Pause" : "Play"}
          </Text>
        </TouchableOpacity>

        <TouchableOpacity
          style={styles.seekBtn}
          onPress={() => seekBy(5)}
        >
          <Text style={styles.seekBtnText}>5s ↻</Text>
        </TouchableOpacity>
      </View>

      <Text style={styles.timeReadout}>
        {currentTime.toFixed(1)}s / {(video.duration_seconds || 0).toFixed(1)}s
        {"  •  "}Source:{" "}
        {video.source_language
          ? LANGUAGE_LABELS[video.source_language]
          : "Unknown"}
      </Text>

      {/* Caption Language Selector */}
      <View style={styles.selectorSection}>
        <Text style={styles.sectionTitle}>Captions (.vtt)</Text>
        <View style={styles.pillRow}>
          {CAPTION_OPTIONS.map((opt) => {
            const isAvailable =
              opt.key === "off" || Boolean(video.captions[opt.key]);
            const isSelected = captionLang === opt.key;
            return (
              <TouchableOpacity
                key={opt.key}
                disabled={!isAvailable}
                onPress={() => setCaptionLang(opt.key)}
                style={[
                  styles.pill,
                  isSelected && styles.pillSelected,
                  !isAvailable && styles.pillDisabled,
                ]}
              >
                <Text
                  style={[
                    styles.pillText,
                    isSelected && styles.pillTextSelected,
                  ]}
                >
                  {opt.label}
                </Text>
              </TouchableOpacity>
            );
          })}
        </View>
      </View>

      {/* Audio Dub Track Selector */}
      <View style={styles.selectorSection}>
        <Text style={styles.sectionTitle}>Audio Track</Text>
        <View style={styles.pillRow}>
          {AUDIO_OPTIONS.map((opt) => {
            const isAvailable =
              opt.key === "original" || Boolean(video.dubbed_audio[opt.key]);
            const isSelected = audioLang === opt.key;
            return (
              <TouchableOpacity
                key={opt.key}
                disabled={!isAvailable}
                onPress={() => setAudioLang(opt.key)}
                style={[
                  styles.pill,
                  isSelected && styles.pillSelected,
                  !isAvailable && styles.pillDisabled,
                ]}
              >
                <Text
                  style={[
                    styles.pillText,
                    isSelected && styles.pillTextSelected,
                  ]}
                >
                  {opt.label}
                </Text>
              </TouchableOpacity>
            );
          })}
        </View>
      </View>
    </ScrollView>
  );
};

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: colors.background },
  header: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    padding: 16,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
  },
  backText: { color: colors.primary, fontSize: 15, fontWeight: "600" },
  title: {
    color: colors.textPrimary,
    fontSize: 16,
    fontWeight: "700",
    flex: 1,
    textAlign: "center",
  },
  videoWrapper: {
    width: "100%",
    aspectRatio: 16 / 9,
    backgroundColor: "#000",
    position: "relative",
    justifyContent: "center",
  },
  videoView: { width: "100%", height: "100%" },
  captionOverlay: {
    position: "absolute",
    bottom: 18,
    left: 16,
    right: 16,
    alignItems: "center",
  },
  captionText: {
    backgroundColor: "rgba(0, 0, 0, 0.78)",
    color: "#FFF",
    fontSize: 15,
    fontWeight: "600",
    paddingHorizontal: 14,
    paddingVertical: 6,
    borderRadius: 8,
    textAlign: "center",
  },
  transportBar: {
    flexDirection: "row",
    justifyContent: "center",
    alignItems: "center",
    gap: 20,
    marginTop: 18,
  },
  seekBtn: {
    backgroundColor: colors.surfaceElevated,
    paddingHorizontal: 18,
    paddingVertical: 10,
    borderRadius: 10,
  },
  seekBtnText: { color: colors.textPrimary, fontWeight: "600" },
  playBtn: {
    backgroundColor: colors.primary,
    paddingHorizontal: 32,
    paddingVertical: 12,
    borderRadius: 12,
  },
  playBtnText: { color: "#FFF", fontWeight: "700", fontSize: 16 },
  timeReadout: {
    textAlign: "center",
    color: colors.textSecondary,
    fontSize: 13,
    marginTop: 12,
  },
  selectorSection: {
    marginHorizontal: 18,
    marginTop: 22,
    padding: 16,
    backgroundColor: colors.surface,
    borderRadius: 14,
    borderWidth: 1,
    borderColor: colors.border,
  },
  sectionTitle: {
    color: colors.textPrimary,
    fontSize: 14,
    fontWeight: "700",
    marginBottom: 12,
  },
  pillRow: { flexDirection: "row", flexWrap: "wrap", gap: 10 },
  pill: {
    paddingHorizontal: 14,
    paddingVertical: 8,
    borderRadius: 8,
    backgroundColor: colors.surfaceElevated,
    borderWidth: 1,
    borderColor: colors.border,
  },
  pillSelected: {
    backgroundColor: colors.primary,
    borderColor: colors.primary,
  },
  pillDisabled: { opacity: 0.35 },
  pillText: { color: colors.textSecondary, fontWeight: "600", fontSize: 13 },
  pillTextSelected: { color: "#FFF" },
});
