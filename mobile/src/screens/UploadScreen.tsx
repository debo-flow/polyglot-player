import React, { useEffect, useState } from "react";
import {
  ActivityIndicator,
  ScrollView,
  StyleSheet,
  Switch,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from "react-native";
import * as ImagePicker from "expo-image-picker";
import { setAudioModeAsync, useAudioPlayer } from "expo-audio";
import {
  fetchVoicePreview,
  fetchVoicesCatalog,
  importVideoByUrl,
  uploadVideoWithProgress,
} from "../api/client";
import { colors } from "../theme/colors";
import {
  LANGUAGE_LABELS,
  LanguageCode,
  SharedMediaPayload,
  VoiceOption,
} from "../types/video";

interface Props {
  onBack: () => void;
  onUploadComplete: (videoId: string) => void;
  sharedPayload?: SharedMediaPayload | null;
  onClearSharedPayload?: () => void;
}

type InputMode = "file" | "url";
const LANGUAGES: LanguageCode[] = ["hi", "bn", "en"];

export const UploadScreen: React.FC<Props> = ({
  onBack,
  onUploadComplete,
  sharedPayload,
  onClearSharedPayload,
}) => {
  const [inputMode, setInputMode] = useState<InputMode>("file");
  const [selectedFile, setSelectedFile] = useState<{
    uri: string;
    fileName: string;
    mimeType: string;
    durationSec?: number;
    fromShare?: boolean;
  } | null>(null);
  const [directUrl, setDirectUrl] = useState<string>("");

  const [preserveBackground, setPreserveBackground] = useState<boolean>(false);
  const [voicesByLang, setVoicesByLang] = useState<
    Partial<Record<LanguageCode, VoiceOption[]>>
  >({});
  const [preferredVoices, setPreferredVoices] = useState<
    Partial<Record<LanguageCode, string>>
  >({});
  const [previewingVoiceId, setPreviewingVoiceId] = useState<string | null>(
    null
  );
  const [submitting, setSubmitting] = useState(false);
  const [progress, setProgress] = useState(0);
  const [error, setError] = useState<string | null>(null);

  const previewPlayer = useAudioPlayer(null);

  useEffect(() => {
    setAudioModeAsync({
      playsInSilentMode: true,
      shouldPlayInBackground: false,
    }).catch(() => {});

    fetchVoicesCatalog()
      .then((catalog) => {
        setVoicesByLang(catalog);
        const defaults: Partial<Record<LanguageCode, string>> = {};
        for (const lang of LANGUAGES) {
          if (catalog[lang] && catalog[lang].length > 0) {
            defaults[lang] = catalog[lang][0].voice_id;
          }
        }
        setPreferredVoices(defaults);
      })
      .catch(() => {});
  }, []);

  // Pre-populate file or URL when opened via Android SEND Intent / iOS Share Extension
  useEffect(() => {
    if (!sharedPayload) return;
    setError(null);
    if (sharedPayload.kind === "file") {
      setInputMode("file");
      setSelectedFile({
        uri: sharedPayload.fileUri,
        fileName: sharedPayload.fileName,
        mimeType: sharedPayload.mimeType,
        fromShare: true,
      });
    } else if (sharedPayload.kind === "url") {
      setInputMode("url");
      setDirectUrl(sharedPayload.url);
    }
  }, [sharedPayload]);

  const pickVideoFromGallery = async () => {
    setError(null);
    const permission = await ImagePicker.requestMediaLibraryPermissionsAsync();
    if (!permission.granted) {
      setError("Media library permission is required to pick a video.");
      return;
    }

    const result = await ImagePicker.launchImageLibraryAsync({
      mediaTypes: ["videos"],
      allowsEditing: false,
      quality: 1,
    });

    if (!result.canceled && result.assets.length > 0) {
      const asset = result.assets[0];
      const durationSec = asset.duration ? asset.duration / 1000 : undefined;

      if (durationSec && durationSec > 30 * 60) {
        setError(
          `Selected video is ${(durationSec / 60).toFixed(
            1
          )} minutes long. Maximum allowed duration is 30 minutes.`
        );
        return;
      }

      setSelectedFile({
        uri: asset.uri,
        fileName:
          asset.fileName || asset.uri.split("/").pop() || "gallery_video.mp4",
        mimeType: asset.mimeType || "video/mp4",
        durationSec,
        fromShare: false,
      });
      if (onClearSharedPayload) onClearSharedPayload();
    }
  };

  const handlePlayPreview = async (lang: LanguageCode, voiceId: string) => {
    try {
      setPreviewingVoiceId(voiceId);
      setError(null);
      const res = await fetchVoicePreview(lang, voiceId);
      previewPlayer.replace({ uri: res.preview_url });
      previewPlayer.play();
    } catch (err: any) {
      setError(err.message || "Could not play voice preview.");
    } finally {
      setPreviewingVoiceId(null);
    }
  };

  const handleStartProcess = async () => {
    setError(null);

    if (inputMode === "file") {
      if (!selectedFile) return;
      setSubmitting(true);
      setProgress(0);

      try {
        const res = await uploadVideoWithProgress(
          selectedFile.uri,
          selectedFile.fileName,
          selectedFile.mimeType,
          {
            preserveBackground,
            preferredVoices,
          },
          (pct) => setProgress(pct)
        );
        if (onClearSharedPayload) onClearSharedPayload();
        onUploadComplete(res.video_id);
      } catch (err: any) {
        setError(err.message || "Failed to upload video.");
        setSubmitting(false);
      }
      return;
    }

    // Direct URL Import mode
    const trimmedUrl = directUrl.trim();
    if (!trimmedUrl) {
      setError("Please enter a direct video URL (.mp4, .mov, .webm, .mkv).");
      return;
    }

    setSubmitting(true);
    try {
      const res = await importVideoByUrl({
        url: trimmedUrl,
        preserveBackground,
        preferredVoices,
      });
      if (onClearSharedPayload) onClearSharedPayload();
      onUploadComplete(res.video_id);
    } catch (err: any) {
      setError(
        err.message ||
          "Could not import video from URL. Check that it is a direct, unencrypted video link."
      );
      setSubmitting(false);
    }
  };

  const isSubmitDisabled =
    submitting ||
    (inputMode === "file" ? !selectedFile : directUrl.trim().length === 0);

  return (
    <ScrollView style={styles.container} contentContainerStyle={styles.scroll}>
      <View style={styles.topBar}>
        <TouchableOpacity onPress={onBack} disabled={submitting}>
          <Text style={styles.backText}>← Back</Text>
        </TouchableOpacity>
        <Text style={styles.headerTitle}>Add Video</Text>
        <View style={{ width: 50 }} />
      </View>

      <View style={styles.body}>
        {/* Mode Switcher: Gallery / Shared File vs Direct URL Import */}
        <View style={styles.modeTabs}>
          <TouchableOpacity
            style={[
              styles.modeTab,
              inputMode === "file" && styles.modeTabActive,
            ]}
            onPress={() => {
              setInputMode("file");
              setError(null);
            }}
            disabled={submitting}
          >
            <Text
              style={[
                styles.modeTabText,
                inputMode === "file" && styles.modeTabTextActive,
              ]}
            >
              Gallery / Shared File
            </Text>
          </TouchableOpacity>

          <TouchableOpacity
            style={[
              styles.modeTab,
              inputMode === "url" && styles.modeTabActive,
            ]}
            onPress={() => {
              setInputMode("url");
              setError(null);
            }}
            disabled={submitting}
          >
            <Text
              style={[
                styles.modeTabText,
                inputMode === "url" && styles.modeTabTextActive,
              ]}
            >
              Direct Video URL
            </Text>
          </TouchableOpacity>
        </View>

        {sharedPayload && (
          <View style={styles.sharedBanner}>
            <Text style={styles.sharedBannerText}>
              Shared into Polyglot Player from external app
            </Text>
          </View>
        )}

        {inputMode === "file" ? (
          <TouchableOpacity
            style={styles.dropZone}
            onPress={pickVideoFromGallery}
            disabled={submitting}
          >
            <Text style={styles.dropZoneTitle}>
              {selectedFile
                ? selectedFile.fromShare
                  ? "Shared Video File Ready"
                  : "Selected Video Ready"
                : "Tap to Pick a Video"}
            </Text>
            <Text style={styles.dropZoneSubtitle}>
              {selectedFile
                ? `${selectedFile.fileName}${
                    selectedFile.durationSec
                      ? ` (${selectedFile.durationSec.toFixed(1)}s)`
                      : ""
                  }`
                : "Supports MP4, MOV, M4V, WEBM, MKV • Max 30 min / 500 MB"}
            </Text>
          </TouchableOpacity>
        ) : (
          <View style={styles.urlCard}>
            <Text style={styles.optionTitle}>Import from Direct Video URL</Text>
            <Text style={styles.optionSubtitle}>
              Paste a direct link to an unencrypted video file (.mp4, .mov,
              .webm, .mkv) up to 30 minutes and 500 MB. Streaming platforms and
              DRM links are rejected.
            </Text>
            <TextInput
              style={styles.urlInput}
              placeholder="https://example.com/videos/sample.mp4"
              placeholderTextColor={colors.textSecondary}
              value={directUrl}
              onChangeText={(txt) => {
                setDirectUrl(txt);
                if (error) setError(null);
              }}
              autoCapitalize="none"
              autoCorrect={false}
              keyboardType="url"
              editable={!submitting}
            />
          </View>
        )}

        <View style={styles.optionCard}>
          <View style={styles.optionRow}>
            <View style={{ flex: 1, paddingRight: 12 }}>
              <Text style={styles.optionTitle}>
                Preserve Background Music & SFX
              </Text>
              <Text style={styles.optionSubtitle}>
                Splits vocals with Demucs (htdemucs 2-stem) and ducks background
                audio by 6 dB while the dub speaks.
              </Text>
            </View>
            <Switch
              value={preserveBackground}
              onValueChange={setPreserveBackground}
              disabled={submitting}
              trackColor={{ false: colors.border, true: colors.primary }}
            />
          </View>
        </View>

        <View style={styles.optionCard}>
          <Text style={styles.optionTitle}>
            Preferred Voices (Chirp / Studio / Neural2)
          </Text>
          <Text style={styles.optionSubtitle}>
            Multi-speaker videos automatically assign distinct gender-matched
            voices per detected speaker.
          </Text>

          {LANGUAGES.map((lang) => {
            const langVoices = voicesByLang[lang] || [];
            const selectedVoiceId = preferredVoices[lang];

            return (
              <View key={lang} style={styles.langVoiceBlock}>
                <View style={styles.langHeaderRow}>
                  <Text style={styles.langLabel}>{LANGUAGE_LABELS[lang]}</Text>
                  {selectedVoiceId && (
                    <TouchableOpacity
                      style={styles.previewBtn}
                      onPress={() => handlePlayPreview(lang, selectedVoiceId)}
                      disabled={previewingVoiceId === selectedVoiceId}
                    >
                      {previewingVoiceId === selectedVoiceId ? (
                        <ActivityIndicator size="small" color="#FFF" />
                      ) : (
                        <Text style={styles.previewBtnText}>▶ Preview Voice</Text>
                      )}
                    </TouchableOpacity>
                  )}
                </View>

                <View style={styles.voiceChipsWrap}>
                  {langVoices.map((v) => {
                    const isSelected = selectedVoiceId === v.voice_id;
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
                          styles.voiceChip,
                          isSelected && styles.voiceChipSelected,
                        ]}
                      >
                        <Text
                          style={[
                            styles.voiceChipText,
                            isSelected && styles.voiceChipTextSelected,
                          ]}
                        >
                          {v.label}
                        </Text>
                      </TouchableOpacity>
                    );
                  })}
                </View>
              </View>
            );
          })}
        </View>

        {submitting && inputMode === "file" && (
          <View style={styles.progressSection}>
            <View style={styles.progressHeader}>
              <Text style={styles.progressLabel}>Uploading to pipeline...</Text>
              <Text style={styles.progressPct}>{progress}%</Text>
            </View>
            <View style={styles.progressTrack}>
              <View style={[styles.progressFill, { width: `${progress}%` }]} />
            </View>
          </View>
        )}

        {submitting && inputMode === "url" && (
          <View style={styles.urlDownloadingBox}>
            <ActivityIndicator size="small" color={colors.primary} />
            <Text style={styles.urlDownloadingText}>
              Validating & downloading direct video on backend (max 500 MB / 30
              min)...
            </Text>
          </View>
        )}

        {error && (
          <View style={styles.errorBox}>
            <Text style={styles.errorText}>{error}</Text>
          </View>
        )}

        <TouchableOpacity
          style={[
            styles.submitBtn,
            isSubmitDisabled && styles.submitBtnDisabled,
          ]}
          disabled={isSubmitDisabled}
          onPress={handleStartProcess}
        >
          <Text style={styles.submitBtnText}>
            {submitting
              ? inputMode === "file"
                ? "Uploading..."
                : "Importing URL..."
              : inputMode === "file"
              ? "Upload & Process Video"
              : "Import URL & Process Video"}
          </Text>
        </TouchableOpacity>
      </View>
    </ScrollView>
  );
};

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: colors.background },
  scroll: { paddingBottom: 40 },
  topBar: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    padding: 18,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
  },
  backText: { color: colors.primary, fontSize: 16, fontWeight: "600" },
  headerTitle: { color: colors.textPrimary, fontSize: 18, fontWeight: "700" },
  body: { padding: 20 },
  modeTabs: {
    flexDirection: "row",
    backgroundColor: colors.surface,
    borderRadius: 12,
    padding: 4,
    marginBottom: 16,
    borderWidth: 1,
    borderColor: colors.border,
  },
  modeTab: {
    flex: 1,
    paddingVertical: 10,
    borderRadius: 9,
    alignItems: "center",
  },
  modeTabActive: {
    backgroundColor: colors.primary,
  },
  modeTabText: {
    color: colors.textSecondary,
    fontWeight: "600",
    fontSize: 14,
  },
  modeTabTextActive: {
    color: "#FFF",
    fontWeight: "700",
  },
  sharedBanner: {
    backgroundColor: colors.primaryMuted,
    borderWidth: 1,
    borderColor: colors.primary,
    borderRadius: 10,
    paddingVertical: 8,
    paddingHorizontal: 12,
    marginBottom: 14,
  },
  sharedBannerText: {
    color: colors.textPrimary,
    fontSize: 12,
    fontWeight: "600",
    textAlign: "center",
  },
  dropZone: {
    backgroundColor: colors.surface,
    borderWidth: 2,
    borderStyle: "dashed",
    borderColor: colors.primary,
    borderRadius: 16,
    padding: 28,
    alignItems: "center",
    justifyContent: "center",
  },
  dropZoneTitle: {
    color: colors.textPrimary,
    fontSize: 17,
    fontWeight: "700",
    marginBottom: 6,
  },
  dropZoneSubtitle: {
    color: colors.textSecondary,
    fontSize: 13,
    textAlign: "center",
  },
  urlCard: {
    padding: 16,
    backgroundColor: colors.surface,
    borderRadius: 14,
    borderWidth: 1,
    borderColor: colors.border,
  },
  urlInput: {
    marginTop: 12,
    backgroundColor: colors.background,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 10,
    paddingHorizontal: 14,
    paddingVertical: 12,
    color: colors.textPrimary,
    fontSize: 14,
  },
  urlDownloadingBox: {
    flexDirection: "row",
    alignItems: "center",
    gap: 10,
    marginTop: 20,
    padding: 14,
    backgroundColor: colors.surface,
    borderRadius: 10,
    borderWidth: 1,
    borderColor: colors.border,
  },
  urlDownloadingText: {
    color: colors.textSecondary,
    fontSize: 13,
    flex: 1,
  },
  optionCard: {
    marginTop: 18,
    padding: 16,
    backgroundColor: colors.surface,
    borderRadius: 14,
    borderWidth: 1,
    borderColor: colors.border,
  },
  optionRow: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
  },
  optionTitle: {
    color: colors.textPrimary,
    fontSize: 15,
    fontWeight: "700",
  },
  optionSubtitle: {
    color: colors.textSecondary,
    fontSize: 12,
    marginTop: 4,
    lineHeight: 17,
  },
  langVoiceBlock: {
    marginTop: 14,
    paddingTop: 12,
    borderTopWidth: 1,
    borderTopColor: colors.border,
  },
  langHeaderRow: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    marginBottom: 8,
  },
  langLabel: {
    color: colors.textPrimary,
    fontSize: 14,
    fontWeight: "700",
  },
  previewBtn: {
    backgroundColor: colors.accent,
    paddingHorizontal: 12,
    paddingVertical: 6,
    borderRadius: 8,
  },
  previewBtnText: {
    color: "#FFF",
    fontSize: 12,
    fontWeight: "700",
  },
  voiceChipsWrap: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 8,
  },
  voiceChip: {
    backgroundColor: colors.surfaceElevated,
    paddingHorizontal: 10,
    paddingVertical: 7,
    borderRadius: 8,
    borderWidth: 1,
    borderColor: colors.border,
  },
  voiceChipSelected: {
    backgroundColor: colors.primary,
    borderColor: colors.primary,
  },
  voiceChipText: {
    color: colors.textSecondary,
    fontSize: 12,
    fontWeight: "600",
  },
  voiceChipTextSelected: {
    color: "#FFF",
  },
  progressSection: { marginTop: 22 },
  progressHeader: {
    flexDirection: "row",
    justifyContent: "space-between",
    marginBottom: 8,
  },
  progressLabel: { color: colors.textSecondary, fontSize: 14 },
  progressPct: { color: colors.textPrimary, fontWeight: "700", fontSize: 14 },
  progressTrack: {
    height: 10,
    backgroundColor: colors.surfaceElevated,
    borderRadius: 6,
    overflow: "hidden",
  },
  progressFill: {
    height: "100%",
    backgroundColor: colors.accent,
  },
  errorBox: {
    marginTop: 18,
    padding: 14,
    backgroundColor: "rgba(239, 68, 68, 0.16)",
    borderRadius: 10,
  },
  errorText: { color: colors.danger, fontSize: 13, lineHeight: 19 },
  submitBtn: {
    marginTop: 24,
    backgroundColor: colors.primary,
    paddingVertical: 16,
    borderRadius: 12,
    alignItems: "center",
  },
  submitBtnDisabled: { opacity: 0.45 },
  submitBtnText: { color: "#FFF", fontSize: 16, fontWeight: "700" },
});
