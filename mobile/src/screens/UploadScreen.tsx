import React, { useEffect, useState } from "react";
import {
  ActivityIndicator,
  ScrollView,
  StyleSheet,
  Switch,
  Text,
  TouchableOpacity,
  View,
} from "react-native";
import * as ImagePicker from "expo-image-picker";
import { setAudioModeAsync, useAudioPlayer } from "expo-audio";
import {
  fetchVoicePreview,
  fetchVoicesCatalog,
  uploadVideoWithProgress,
} from "../api/client";
import { colors } from "../theme/colors";
import {
  LANGUAGE_LABELS,
  LanguageCode,
  VoiceOption,
} from "../types/video";

interface Props {
  onBack: () => void;
  onUploadComplete: (videoId: string) => void;
}

const LANGUAGES: LanguageCode[] = ["hi", "bn", "en"];

export const UploadScreen: React.FC<Props> = ({
  onBack,
  onUploadComplete,
}) => {
  const [selectedAsset, setSelectedAsset] =
    useState<ImagePicker.ImagePickerAsset | null>(null);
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
  const [uploading, setUploading] = useState(false);
  const [progress, setProgress] = useState(0);
  const [error, setError] = useState<string | null>(null);

  const previewPlayer = useAudioPlayer(null);

  useEffect(() => {
    // Ensure voice previews play even if iOS silent switch is active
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
      setSelectedAsset(result.assets[0]);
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

  const handleStartUpload = async () => {
    if (!selectedAsset) return;
    setUploading(true);
    setProgress(0);
    setError(null);

    try {
      const fileName =
        selectedAsset.fileName ||
        selectedAsset.uri.split("/").pop() ||
        "video.mp4";
      const mimeType = selectedAsset.mimeType || "video/mp4";

      const res = await uploadVideoWithProgress(
        selectedAsset.uri,
        fileName,
        mimeType,
        {
          preserveBackground,
          preferredVoices,
        },
        (pct) => setProgress(pct)
      );
      onUploadComplete(res.video_id);
    } catch (err: any) {
      setError(err.message || "Failed to upload video.");
      setUploading(false);
    }
  };

  return (
    <ScrollView style={styles.container} contentContainerStyle={styles.scroll}>
      <View style={styles.topBar}>
        <TouchableOpacity onPress={onBack} disabled={uploading}>
          <Text style={styles.backText}>← Back</Text>
        </TouchableOpacity>
        <Text style={styles.headerTitle}>Upload & Dub Settings</Text>
        <View style={{ width: 50 }} />
      </View>

      <View style={styles.body}>
        <TouchableOpacity
          style={styles.dropZone}
          onPress={pickVideoFromGallery}
          disabled={uploading}
        >
          <Text style={styles.dropZoneTitle}>
            {selectedAsset ? "Selected Video Ready" : "Tap to Pick a Video"}
          </Text>
          <Text style={styles.dropZoneSubtitle}>
            {selectedAsset
              ? `${selectedAsset.fileName || "Gallery Video"} (${
                  selectedAsset.duration
                    ? (selectedAsset.duration / 1000).toFixed(1) + "s"
                    : "MP4/MOV"
                })`
              : "Supports MP4, MOV, M4V, WEBM up to 200MB"}
          </Text>
        </TouchableOpacity>

        <View style={styles.optionCard}>
          <View style={styles.optionRow}>
            <View style={{ flex: 1, paddingRight: 12 }}>
              <Text style={styles.optionTitle}>
                Preserve Background Music & SFX
              </Text>
              <Text style={styles.optionSubtitle}>
                Splits vocals with Demucs (htdemucs 2-stem) and ducks background
                audio by 6 dB while the dub speaks. Slower compute.
              </Text>
            </View>
            <Switch
              value={preserveBackground}
              onValueChange={setPreserveBackground}
              disabled={uploading}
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

        {uploading && (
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

        {error && (
          <View style={styles.errorBox}>
            <Text style={styles.errorText}>{error}</Text>
          </View>
        )}

        <TouchableOpacity
          style={[
            styles.submitBtn,
            (!selectedAsset || uploading) && styles.submitBtnDisabled,
          ]}
          disabled={!selectedAsset || uploading}
          onPress={handleStartUpload}
        >
          <Text style={styles.submitBtnText}>
            {uploading ? "Uploading..." : "Upload & Process Video"}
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
  errorText: { color: colors.danger, fontSize: 13 },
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
