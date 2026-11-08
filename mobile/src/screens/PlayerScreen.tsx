import React, { useCallback, useEffect, useState } from "react";
import {
  ActivityIndicator,
  Modal,
  ScrollView,
  StyleSheet,
  Switch,
  Text,
  TouchableOpacity,
  View,
} from "react-native";
import { useVideoPlayer, VideoView } from "expo-video";
import { setAudioModeAsync, useAudioPlayer } from "expo-audio";
import {
  fetchVoicePreview,
  fetchVoicesCatalog,
  fetchVttText,
  redubVideo,
  retranslateVideo,
} from "../api/client";
import { colors } from "../theme/colors";
import {
  AudioSelection,
  CaptionSelection,
  LANGUAGE_LABELS,
  LanguageCode,
  VideoDetail,
  VoiceOption,
  VttCue,
} from "../types/video";
import {
  getSavedAudioPreference,
  getSavedCaptionPreference,
  saveAudioPreference,
  saveCaptionPreference,
} from "../utils/preferencesStorage";
import { parseVtt } from "../utils/vttParser";

interface Props {
  video: VideoDetail;
  onBack: () => void;
  onRetranslateTriggered?: (videoId: string) => void;
}

const CAPTION_OPTIONS: { key: CaptionSelection; label: string; sub: string }[] =
  [
    { key: "off", label: "Off", sub: "No subtitles" },
    { key: "hi", label: "हिन्दी", sub: "Hindi (Devanagari)" },
    { key: "bn", label: "বাংলা", sub: "Bengali (Bangla)" },
    { key: "en", label: "English", sub: "English" },
  ];

const AUDIO_OPTIONS: { key: AudioSelection; label: string }[] = [
  { key: "original", label: "Original" },
  { key: "hi", label: "हिन्दी" },
  { key: "bn", label: "বাংলা" },
  { key: "en", label: "English" },
];

export const PlayerScreen: React.FC<Props> = ({
  video,
  onBack,
  onRetranslateTriggered,
}) => {
  const [captionLang, setCaptionLang] = useState<CaptionSelection>("off");
  const [audioLang, setAudioLang] = useState<AudioSelection>("original");
  const [cuesByLang, setCuesByLang] = useState<
    Partial<Record<LanguageCode, VttCue[]>>
  >({});
  const [loadingCaptionLang, setLoadingCaptionLang] =
    useState<LanguageCode | null>(null);
  const [captionError, setCaptionError] = useState<string | null>(null);
  const [activeCueText, setActiveCueText] = useState<string>("");
  const [currentTime, setCurrentTime] = useState<number>(0);
  const [isPlaying, setIsPlaying] = useState<boolean>(false);
  const [sheetVisible, setSheetVisible] = useState<boolean>(false);
  const [dubSettingsVisible, setDubSettingsVisible] = useState<boolean>(false);

  const [preserveBg, setPreserveBg] = useState<boolean>(
    video.preserve_background
  );
  const [voicesCatalog, setVoicesCatalog] = useState<
    Partial<Record<LanguageCode, VoiceOption[]>>
  >({});
  const [preferredVoices, setPreferredVoices] = useState<
    Partial<Record<LanguageCode, string>>
  >(video.preferred_voices || {});
  const [previewingVoice, setPreviewingVoice] = useState<string | null>(null);

  const player = useVideoPlayer(video.video_url, (p) => {
    p.loop = false;
  });

  const dubPlayer = useAudioPlayer(null);
  const previewPlayer = useAudioPlayer(null);

  useEffect(() => {
    setAudioModeAsync({
      playsInSilentMode: true,
      shouldPlayInBackground: true,
    }).catch(() => {});

    fetchVoicesCatalog()
      .then(setVoicesCatalog)
      .catch(() => {});
  }, []);

  useEffect(() => {
    let isMounted = true;
    getSavedCaptionPreference().then((savedPref) => {
      if (!isMounted) return;
      if (savedPref === "off") {
        setCaptionLang("off");
      } else if (savedPref && video.captions[savedPref]) {
        setCaptionLang(savedPref);
      } else if (
        video.source_language &&
        video.captions[video.source_language]
      ) {
        setCaptionLang(video.source_language);
      }
    });

    getSavedAudioPreference().then((savedAudio) => {
      if (!isMounted) return;
      if (
        savedAudio &&
        savedAudio !== "original" &&
        video.dubbed_audio[savedAudio]
      ) {
        setAudioLang(savedAudio);
      }
    });

    return () => {
      isMounted = false;
    };
  }, [video.captions, video.dubbed_audio, video.source_language]);

  const loadCaptionTrack = useCallback(
    async (lang: LanguageCode, forceReload = false) => {
      const vttUrl = video.captions[lang];
      if (!vttUrl) {
        setCaptionError(
          `No ${LANGUAGE_LABELS[lang]} caption file is available for this video.`
        );
        setActiveCueText("");
        return;
      }

      if (cuesByLang[lang] && !forceReload) {
        setCaptionError(null);
        return;
      }

      setLoadingCaptionLang(lang);
      setCaptionError(null);

      try {
        const cacheBustUrl = forceReload
          ? `${vttUrl}${vttUrl.includes("?") ? "&" : "?"}t=${Date.now()}`
          : vttUrl;
        const rawVtt = await fetchVttText(cacheBustUrl);
        const parsedCues = parseVtt(rawVtt);
        setCuesByLang((prev) => ({ ...prev, [lang]: parsedCues }));
      } catch {
        setCaptionError(
          `Couldn't load ${LANGUAGE_LABELS[lang]} captions. Video playback continues normally.`
        );
        setActiveCueText("");
      } finally {
        setLoadingCaptionLang(null);
      }
    },
    [video.captions, cuesByLang]
  );

  useEffect(() => {
    if (captionLang === "off") {
      setActiveCueText("");
      setCaptionError(null);
      return;
    }
    loadCaptionTrack(captionLang);
  }, [captionLang, loadCaptionTrack]);

  useEffect(() => {
    if (audioLang === "original") {
      dubPlayer.pause();
      player.muted = false;
      return;
    }

    const dubUrl = video.dubbed_audio[audioLang];
    if (!dubUrl) {
      dubPlayer.pause();
      player.muted = false;
      return;
    }

    player.muted = true;
    dubPlayer.replace({ uri: dubUrl });
    dubPlayer.seekTo(player.currentTime || 0);
    if (player.playing) {
      dubPlayer.play();
    }
  }, [audioLang, video.dubbed_audio, player, dubPlayer]);

  useEffect(() => {
    const interval = setInterval(() => {
      const timeSec = player.currentTime || 0;
      const playingNow = player.playing;
      setCurrentTime(timeSec);
      setIsPlaying(playingNow);

      if (captionLang !== "off") {
        const cues = cuesByLang[captionLang] || [];
        const active = cues.find(
          (c) => timeSec >= c.start && timeSec <= c.end
        );
        setActiveCueText(active ? active.text : "");
      } else {
        setActiveCueText("");
      }

      if (audioLang !== "original" && video.dubbed_audio[audioLang]) {
        if (playingNow && !dubPlayer.playing) {
          dubPlayer.seekTo(timeSec);
          dubPlayer.play();
        } else if (!playingNow && dubPlayer.playing) {
          dubPlayer.pause();
        } else if (playingNow && dubPlayer.playing) {
          const dubTimeSec = dubPlayer.currentTime || 0;
          const driftMs = Math.abs(dubTimeSec - timeSec) * 1000;
          if (driftMs > 200) {
            dubPlayer.seekTo(timeSec);
          }
        }
      }
    }, 80);

    return () => clearInterval(interval);
  }, [player, dubPlayer, captionLang, cuesByLang, audioLang, video.dubbed_audio]);

  const handleSelectCaptionLang = (selection: CaptionSelection) => {
    setCaptionLang(selection);
    saveCaptionPreference(selection);
    setSheetVisible(false);
  };

  const handleSelectAudioLang = (selection: AudioSelection) => {
    setAudioLang(selection);
    saveAudioPreference(selection);
  };

  const togglePlayPause = () => {
    if (player.playing) {
      player.pause();
      dubPlayer.pause();
    } else {
      player.play();
      if (audioLang !== "original") {
        dubPlayer.seekTo(player.currentTime || 0);
        dubPlayer.play();
      }
    }
  };

  const seekBy = (deltaSeconds: number) => {
    const duration = video.duration_seconds || 60;
    const target = Math.max(
      0,
      Math.min(duration, (player.currentTime || 0) + deltaSeconds)
    );
    player.currentTime = target;
    if (audioLang !== "original") {
      dubPlayer.seekTo(target);
    }
  };

  const handlePreviewVoice = async (lang: LanguageCode, voiceId: string) => {
    try {
      setPreviewingVoice(voiceId);
      const res = await fetchVoicePreview(lang, voiceId);
      previewPlayer.replace({ uri: res.preview_url });
      previewPlayer.play();
    } catch (err: any) {
      setCaptionError(err.message || "Voice preview failed.");
    } finally {
      setPreviewingVoice(null);
    }
  };

  const handleApplyRedub = async () => {
    try {
      setDubSettingsVisible(false);
      player.pause();
      dubPlayer.pause();
      await redubVideo(video.video_id, preserveBg, preferredVoices);
      if (onRetranslateTriggered) {
        onRetranslateTriggered(video.video_id);
      }
    } catch (err: any) {
      setCaptionError(err.message || "Could not start re-dubbing.");
    }
  };

  const handleRetranslate = async () => {
    try {
      setSheetVisible(false);
      await retranslateVideo(video.video_id);
      if (onRetranslateTriggered) {
        onRetranslateTriggered(video.video_id);
      }
    } catch (err: any) {
      setCaptionError(err.message || "Could not start re-translation.");
    }
  };

  const getIndicFontFamily = (lang: string): string | undefined => {
    if (lang === "hi") return "NotoSansDevanagari_600SemiBold";
    if (lang === "bn") return "NotoSansBengali_600SemiBold";
    return undefined;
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
        <TouchableOpacity
          style={styles.ccButton}
          onPress={() => setSheetVisible(true)}
        >
          <Text style={styles.ccButtonText}>
            CC: {CAPTION_OPTIONS.find((o) => o.key === captionLang)?.label}
          </Text>
        </TouchableOpacity>
      </View>

      <View style={styles.videoWrapper}>
        <VideoView
          player={player}
          style={styles.videoView}
          nativeControls={false}
          contentFit="contain"
        />

        {activeCueText !== "" && (
          <View pointerEvents="none" style={styles.captionOverlay}>
            <View style={styles.captionBox}>
              <Text
                style={[
                  styles.captionText,
                  { fontFamily: getIndicFontFamily(captionLang) },
                ]}
              >
                {activeCueText}
              </Text>
            </View>
          </View>
        )}
      </View>

      {captionError && (
        <View style={styles.captionErrorBanner}>
          <Text style={styles.captionErrorText}>{captionError}</Text>
          {captionLang !== "off" && (
            <TouchableOpacity
              onPress={() => loadCaptionTrack(captionLang, true)}
            >
              <Text style={styles.captionRetryText}>Retry</Text>
            </TouchableOpacity>
          )}
        </View>
      )}

      <View style={styles.transportBar}>
        <TouchableOpacity style={styles.seekBtn} onPress={() => seekBy(-5)}>
          <Text style={styles.seekBtnText}>↺ 5s</Text>
        </TouchableOpacity>

        <TouchableOpacity style={styles.playBtn} onPress={togglePlayPause}>
          <Text style={styles.playBtnText}>
            {isPlaying ? "Pause" : "Play"}
          </Text>
        </TouchableOpacity>

        <TouchableOpacity style={styles.seekBtn} onPress={() => seekBy(5)}>
          <Text style={styles.seekBtnText}>5s ↻</Text>
        </TouchableOpacity>
      </View>

      <Text style={styles.timeReadout}>
        {currentTime.toFixed(1)}s / {(video.duration_seconds || 0).toFixed(1)}s
        {"  •  "}Speakers: {video.detected_speakers_count || 1}
        {"  •  "}BG Stem: {video.preserve_background ? "Preserved (-6dB)" : "Off"}
      </Text>

      <View style={styles.selectorSection}>
        <View style={styles.sectionHeaderRow}>
          <Text style={styles.sectionTitle}>Captions (.vtt)</Text>
          {loadingCaptionLang && (
            <ActivityIndicator size="small" color={colors.primary} />
          )}
          <TouchableOpacity onPress={() => setSheetVisible(true)}>
            <Text style={styles.moreOptionsLink}>Bottom Sheet ▾</Text>
          </TouchableOpacity>
        </View>

        <View style={styles.segmentedControl}>
          {CAPTION_OPTIONS.map((opt) => {
            const isSelected = captionLang === opt.key;
            const fontFam = getIndicFontFamily(opt.key);
            return (
              <TouchableOpacity
                key={opt.key}
                onPress={() => handleSelectCaptionLang(opt.key)}
                style={[
                  styles.segmentButton,
                  isSelected && styles.segmentButtonSelected,
                ]}
              >
                <Text
                  style={[
                    styles.segmentText,
                    fontFam ? { fontFamily: fontFam } : null,
                    isSelected && styles.segmentTextSelected,
                  ]}
                >
                  {opt.label}
                </Text>
              </TouchableOpacity>
            );
          })}
        </View>
      </View>

      <View style={styles.selectorSection}>
        <View style={styles.sectionHeaderRow}>
          <Text style={styles.sectionTitle}>Audio Track (Synced Dub)</Text>
          <TouchableOpacity onPress={() => setDubSettingsVisible(true)}>
            <Text style={styles.moreOptionsLink}>Voices & BG Mix ⚙</Text>
          </TouchableOpacity>
        </View>

        <View style={styles.segmentedControl}>
          {AUDIO_OPTIONS.map((opt) => {
            const isAvailable =
              opt.key === "original" || Boolean(video.dubbed_audio[opt.key]);
            const isSelected = audioLang === opt.key;
            const fontFam = getIndicFontFamily(opt.key);
            return (
              <TouchableOpacity
                key={opt.key}
                disabled={!isAvailable}
                onPress={() => handleSelectAudioLang(opt.key)}
                style={[
                  styles.segmentButton,
                  isSelected && styles.segmentButtonSelected,
                  !isAvailable && styles.segmentDisabled,
                ]}
              >
                <Text
                  style={[
                    styles.segmentText,
                    fontFam ? { fontFamily: fontFam } : null,
                    isSelected && styles.segmentTextSelected,
                  ]}
                >
                  {opt.label}
                </Text>
              </TouchableOpacity>
            );
          })}
        </View>
      </View>

      <Modal
        visible={sheetVisible}
        transparent
        animationType="slide"
        onRequestClose={() => setSheetVisible(false)}
      >
        <TouchableOpacity
          style={styles.sheetBackdrop}
          activeOpacity={1}
          onPress={() => setSheetVisible(false)}
        >
          <View style={styles.bottomSheet}>
            <View style={styles.sheetHandle} />
            <Text style={styles.sheetTitle}>Select Caption Language</Text>

            {CAPTION_OPTIONS.map((opt) => {
              const isSelected = captionLang === opt.key;
              const isAvailable =
                opt.key === "off" || Boolean(video.captions[opt.key]);
              const fontFam = getIndicFontFamily(opt.key);

              return (
                <TouchableOpacity
                  key={opt.key}
                  style={[
                    styles.sheetRow,
                    isSelected && styles.sheetRowSelected,
                  ]}
                  onPress={() => handleSelectCaptionLang(opt.key)}
                >
                  <View>
                    <Text
                      style={[
                        styles.sheetRowLabel,
                        fontFam ? { fontFamily: fontFam } : null,
                      ]}
                    >
                      {opt.label}
                    </Text>
                    <Text style={styles.sheetRowSub}>
                      {opt.sub}
                      {!isAvailable ? " (Not generated)" : ""}
                    </Text>
                  </View>
                  {isSelected && <Text style={styles.checkIcon}>✓</Text>}
                </TouchableOpacity>
              );
            })}

            <TouchableOpacity
              style={styles.retranslateBtn}
              onPress={handleRetranslate}
            >
              <Text style={styles.retranslateBtnText}>
                ↻ Re-run Translation
              </Text>
            </TouchableOpacity>
          </View>
        </TouchableOpacity>
      </Modal>

      <Modal
        visible={dubSettingsVisible}
        transparent
        animationType="slide"
        onRequestClose={() => setDubSettingsVisible(false)}
      >
        <View style={styles.sheetBackdrop}>
          <View style={[styles.bottomSheet, { maxHeight: "85%" }]}>
            <View style={styles.sheetHandle} />
            <Text style={styles.sheetTitle}>
              Dub Quality, Voices & Background Mix
            </Text>

            <ScrollView>
              <View style={styles.switchRow}>
                <View style={{ flex: 1, paddingRight: 10 }}>
                  <Text style={styles.sheetRowLabel}>
                    Preserve Background Audio (Demucs)
                  </Text>
                  <Text style={styles.sheetRowSub}>
                    Keeps music/SFX via htdemucs 2-stem and ducks by 6 dB during speech.
                  </Text>
                </View>
                <Switch
                  value={preserveBg}
                  onValueChange={setPreserveBg}
                  trackColor={{ false: colors.border, true: colors.primary }}
                />
              </View>

              {(["hi", "bn", "en"] as LanguageCode[]).map((lang) => {
                const voices = voicesCatalog[lang] || [];
                const chosen = preferredVoices[lang];
                return (
                  <View key={lang} style={styles.voiceModalBlock}>
                    <View style={styles.sectionHeaderRow}>
                      <Text style={styles.sheetRowLabel}>
                        {LANGUAGE_LABELS[lang]} Voice
                      </Text>
                      {chosen && (
                        <TouchableOpacity
                          style={styles.previewSmallBtn}
                          onPress={() => handlePreviewVoice(lang, chosen)}
                        >
                          <Text style={styles.previewSmallText}>
                            {previewingVoice === chosen
                              ? "Playing..."
                              : "▶ Preview"}
                          </Text>
                        </TouchableOpacity>
                      )}
                    </View>
                    {voices.map((v) => {
                      const active = chosen === v.voice_id;
                      return (
                        <TouchableOpacity
                          key={v.voice_id}
                          onPress={() =>
                            setPreferredVoices((prev) => ({
                              ...prev,
                              [lang]: v.voice_id,
                            }))
                          }
                          style={[
                            styles.sheetRow,
                            active && styles.sheetRowSelected,
                          ]}
                        >
                          <Text style={styles.sheetRowSub}>{v.label}</Text>
                          {active && <Text style={styles.checkIcon}>✓</Text>}
                        </TouchableOpacity>
                      );
                    })}
                  </View>
                );
              })}
            </ScrollView>

            <View style={{ flexDirection: "row", gap: 12, marginTop: 14 }}>
              <TouchableOpacity
                style={[styles.retranslateBtn, { flex: 1 }]}
                onPress={() => setDubSettingsVisible(false)}
              >
                <Text style={styles.retranslateBtnText}>Cancel</Text>
              </TouchableOpacity>
              <TouchableOpacity
                style={[
                  styles.retranslateBtn,
                  { flex: 1, backgroundColor: colors.primary },
                ]}
                onPress={handleApplyRedub}
              >
                <Text style={[styles.retranslateBtnText, { color: "#FFF" }]}>
                  Apply & Re-Dub
                </Text>
              </TouchableOpacity>
            </View>
          </View>
        </View>
      </Modal>
    </ScrollView>
  );
};

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: colors.background },
  header: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    paddingHorizontal: 16,
    paddingVertical: 14,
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
    marginHorizontal: 8,
  },
  ccButton: {
    backgroundColor: colors.surfaceElevated,
    paddingHorizontal: 10,
    paddingVertical: 6,
    borderRadius: 8,
    borderWidth: 1,
    borderColor: colors.border,
  },
  ccButtonText: { color: colors.textPrimary, fontSize: 12, fontWeight: "600" },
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
    bottom: 14,
    left: 16,
    right: 16,
    alignItems: "center",
    justifyContent: "flex-end",
  },
  captionBox: {
    backgroundColor: "rgba(11, 15, 23, 0.82)",
    paddingHorizontal: 14,
    paddingVertical: 7,
    borderRadius: 8,
    maxWidth: "94%",
  },
  captionText: {
    color: "#FFFFFF",
    fontSize: 16,
    lineHeight: 23,
    fontWeight: "600",
    textAlign: "center",
  },
  captionErrorBanner: {
    marginHorizontal: 18,
    marginTop: 12,
    paddingHorizontal: 14,
    paddingVertical: 10,
    backgroundColor: "rgba(245, 158, 11, 0.16)",
    borderRadius: 10,
    borderWidth: 1,
    borderColor: colors.warning,
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
  },
  captionErrorText: {
    color: colors.warning,
    fontSize: 13,
    flex: 1,
  },
  captionRetryText: {
    color: colors.textPrimary,
    fontWeight: "700",
    fontSize: 13,
    marginLeft: 12,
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
    fontSize: 12,
    marginTop: 12,
  },
  selectorSection: {
    marginHorizontal: 18,
    marginTop: 18,
    padding: 16,
    backgroundColor: colors.surface,
    borderRadius: 14,
    borderWidth: 1,
    borderColor: colors.border,
  },
  sectionHeaderRow: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    marginBottom: 12,
  },
  sectionTitle: {
    color: colors.textPrimary,
    fontSize: 14,
    fontWeight: "700",
  },
  moreOptionsLink: {
    color: colors.primary,
    fontSize: 13,
    fontWeight: "600",
  },
  segmentedControl: {
    flexDirection: "row",
    backgroundColor: colors.background,
    borderRadius: 10,
    padding: 4,
    borderWidth: 1,
    borderColor: colors.border,
  },
  segmentButton: {
    flex: 1,
    paddingVertical: 10,
    borderRadius: 8,
    alignItems: "center",
    justifyContent: "center",
  },
  segmentButtonSelected: {
    backgroundColor: colors.primary,
  },
  segmentDisabled: {
    opacity: 0.35,
  },
  segmentText: {
    color: colors.textSecondary,
    fontSize: 14,
    fontWeight: "600",
  },
  segmentTextSelected: {
    color: "#FFFFFF",
    fontWeight: "700",
  },
  sheetBackdrop: {
    flex: 1,
    backgroundColor: "rgba(0, 0, 0, 0.65)",
    justifyContent: "flex-end",
  },
  bottomSheet: {
    backgroundColor: colors.surface,
    borderTopLeftRadius: 20,
    borderTopRightRadius: 20,
    padding: 20,
    borderTopWidth: 1,
    borderColor: colors.border,
  },
  sheetHandle: {
    width: 42,
    height: 5,
    borderRadius: 3,
    backgroundColor: colors.border,
    alignSelf: "center",
    marginBottom: 16,
  },
  sheetTitle: {
    color: colors.textPrimary,
    fontSize: 17,
    fontWeight: "700",
    marginBottom: 14,
  },
  sheetRow: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    paddingVertical: 12,
    paddingHorizontal: 14,
    borderRadius: 10,
    marginBottom: 8,
    backgroundColor: colors.surfaceElevated,
  },
  sheetRowSelected: {
    borderWidth: 1,
    borderColor: colors.primary,
  },
  sheetRowLabel: {
    color: colors.textPrimary,
    fontSize: 15,
    fontWeight: "600",
  },
  sheetRowSub: {
    color: colors.textSecondary,
    fontSize: 12,
    marginTop: 2,
  },
  checkIcon: {
    color: colors.accent,
    fontSize: 18,
    fontWeight: "700",
  },
  retranslateBtn: {
    marginTop: 10,
    paddingVertical: 12,
    borderRadius: 10,
    borderWidth: 1,
    borderColor: colors.primary,
    alignItems: "center",
  },
  retranslateBtnText: {
    color: colors.primary,
    fontWeight: "700",
    fontSize: 14,
  },
  switchRow: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    paddingVertical: 10,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    marginBottom: 12,
  },
  voiceModalBlock: {
    marginTop: 10,
    marginBottom: 8,
  },
  previewSmallBtn: {
    backgroundColor: colors.accent,
    paddingHorizontal: 10,
    paddingVertical: 5,
    borderRadius: 6,
  },
  previewSmallText: {
    color: "#FFF",
    fontSize: 12,
    fontWeight: "700",
  },
});
