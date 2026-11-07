import React, { useState } from "react";
import {
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from "react-native";
import * as ImagePicker from "expo-image-picker";
import { uploadVideoWithProgress } from "../api/client";
import { colors } from "../theme/colors";

interface Props {
  onBack: () => void;
  onUploadComplete: (videoId: string) => void;
}

export const UploadScreen: React.FC<Props> = ({
  onBack,
  onUploadComplete,
}) => {
  const [selectedAsset, setSelectedAsset] =
    useState<ImagePicker.ImagePickerAsset | null>(null);
  const [uploading, setUploading] = useState(false);
  const [progress, setProgress] = useState(0);
  const [error, setError] = useState<string | null>(null);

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
        (pct) => setProgress(pct)
      );
      onUploadComplete(res.video_id);
    } catch (err: any) {
      setError(err.message || "Failed to upload video.");
      setUploading(false);
    }
  };

  return (
    <View style={styles.container}>
      <View style={styles.topBar}>
        <TouchableOpacity onPress={onBack} disabled={uploading}>
          <Text style={styles.backText}>← Back</Text>
        </TouchableOpacity>
        <Text style={styles.headerTitle}>Upload Video</Text>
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
            {uploading ? "Uploading..." : "Upload & Process"}
          </Text>
        </TouchableOpacity>
      </View>
    </View>
  );
};

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: colors.background },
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
  body: { padding: 24, flex: 1 },
  dropZone: {
    backgroundColor: colors.surface,
    borderWidth: 2,
    borderStyle: "dashed",
    borderColor: colors.primary,
    borderRadius: 16,
    padding: 36,
    alignItems: "center",
    justifyContent: "center",
  },
  dropZoneTitle: {
    color: colors.textPrimary,
    fontSize: 18,
    fontWeight: "700",
    marginBottom: 8,
  },
  dropZoneSubtitle: {
    color: colors.textSecondary,
    fontSize: 13,
    textAlign: "center",
  },
  progressSection: { marginTop: 28 },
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
    marginTop: 20,
    padding: 14,
    backgroundColor: "rgba(239, 68, 68, 0.16)",
    borderRadius: 10,
  },
  errorText: { color: colors.danger, fontSize: 13 },
  submitBtn: {
    marginTop: 28,
    backgroundColor: colors.primary,
    paddingVertical: 16,
    borderRadius: 12,
    alignItems: "center",
  },
  submitBtnDisabled: { opacity: 0.45 },
  submitBtnText: { color: "#FFF", fontSize: 16, fontWeight: "700" },
});
