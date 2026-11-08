import React, { useCallback, useEffect, useState } from "react";
import {
  ActivityIndicator,
  FlatList,
  RefreshControl,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from "react-native";
import { fetchVideosList } from "../api/client";
import { colors } from "../theme/colors";
import { LANGUAGE_LABELS, VideoDetail } from "../types/video";

interface Props {
  onNavigateUpload: () => void;
  onSelectVideo: (video: VideoDetail) => void;
}

export const LibraryScreen: React.FC<Props> = ({
  onNavigateUpload,
  onSelectVideo,
}) => {
  const [videos, setVideos] = useState<VideoDetail[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadVideos = useCallback(async (isRefresh = false) => {
    try {
      if (isRefresh) setRefreshing(true);
      else setLoading(true);
      setError(null);
      const data = await fetchVideosList();
      setVideos(data);
    } catch (err: any) {
      setError(err.message || "Could not load video library.");
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    loadVideos();
  }, [loadVideos]);

  const getBadgeColor = (status: VideoDetail["status"]) => {
    switch (status) {
      case "done":
        return colors.accent;
      case "failed":
        return colors.danger;
      default:
        return colors.warning;
    }
  };

  const getIndicFontFamily = (lang?: string | null): string | undefined => {
    if (lang === "hi") return "NotoSansDevanagari_600SemiBold";
    if (lang === "bn") return "NotoSansBengali_600SemiBold";
    return undefined;
  };

  return (
    <View style={styles.container}>
      <View style={styles.header}>
        <View>
          <Text style={styles.title}>Polyglot Studio</Text>
          <Text style={styles.subtitle}>
            Multi-Speaker AI Dubbing & Captions (हिन्दी • বাংলা • EN)
          </Text>
        </View>
        <TouchableOpacity style={styles.uploadButton} onPress={onNavigateUpload}>
          <Text style={styles.uploadButtonText}>+ Upload</Text>
        </TouchableOpacity>
      </View>

      {error && (
        <View style={styles.errorBanner}>
          <Text style={styles.errorText}>{error}</Text>
          <TouchableOpacity onPress={() => loadVideos()}>
            <Text style={styles.retryLink}>Retry</Text>
          </TouchableOpacity>
        </View>
      )}

      {loading ? (
        <View style={styles.center}>
          <ActivityIndicator size="large" color={colors.primary} />
        </View>
      ) : (
        <FlatList
          data={videos}
          keyExtractor={(item) => item.video_id}
          refreshControl={
            <RefreshControl
              refreshing={refreshing}
              onRefresh={() => loadVideos(true)}
              tintColor={colors.primary}
            />
          }
          contentContainerStyle={
            videos.length === 0 ? styles.emptyContainer : styles.listContent
          }
          ListEmptyComponent={
            <View style={styles.center}>
              <Text style={styles.emptyTitle}>No videos yet</Text>
              <Text style={styles.emptyDesc}>
                Upload a video from your gallery to generate synchronized
                captions, multi-speaker voices, and background-preserved dubs.
              </Text>
              <TouchableOpacity
                style={styles.primaryCta}
                onPress={onNavigateUpload}
              >
                <Text style={styles.primaryCtaText}>Upload Your First Video</Text>
              </TouchableOpacity>
            </View>
          }
          renderItem={({ item }) => {
            const captionLangs = Object.keys(item.captions || {});
            const dubLangs = Object.keys(item.dubbed_audio || {});
            const fontFam = getIndicFontFamily(item.source_language);

            return (
              <TouchableOpacity
                style={styles.card}
                onPress={() => onSelectVideo(item)}
              >
                <View style={styles.cardHeader}>
                  <Text style={styles.cardTitle} numberOfLines={1}>
                    {item.title}
                  </Text>
                  <View
                    style={[
                      styles.statusBadge,
                      { backgroundColor: getBadgeColor(item.status) + "25" },
                    ]}
                  >
                    <Text
                      style={[
                        styles.statusText,
                        { color: getBadgeColor(item.status) },
                      ]}
                    >
                      {item.status.toUpperCase()}
                    </Text>
                  </View>
                </View>

                <Text style={styles.metaText}>
                  Duration:{" "}
                  {item.duration_seconds
                    ? `${item.duration_seconds.toFixed(1)}s`
                    : "—"}{" "}
                  • Source:{" "}
                  <Text style={fontFam ? { fontFamily: fontFam } : undefined}>
                    {item.source_language
                      ? LANGUAGE_LABELS[item.source_language]
                      : "Detecting..."}
                  </Text>{" "}
                  • Speakers: {item.detected_speakers_count || 1}
                </Text>

                <View style={styles.tagRow}>
                  <Text style={styles.tag}>
                    CC:{" "}
                    {captionLangs.length > 0
                      ? captionLangs.join(", ").toUpperCase()
                      : "None"}
                  </Text>
                  <Text style={styles.tag}>
                    Dubs:{" "}
                    {dubLangs.length > 0
                      ? dubLangs.join(", ").toUpperCase()
                      : "Original only"}
                  </Text>
                  {item.preserve_background && (
                    <Text style={[styles.tag, styles.bgStemTag]}>
                      Demucs BG -6dB
                    </Text>
                  )}
                </View>
              </TouchableOpacity>
            );
          }}
        />
      )}
    </View>
  );
};

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: colors.background },
  header: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    paddingHorizontal: 20,
    paddingVertical: 16,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
  },
  title: { fontSize: 22, fontWeight: "700", color: colors.textPrimary },
  subtitle: { fontSize: 12, color: colors.textSecondary, marginTop: 2 },
  uploadButton: {
    backgroundColor: colors.primary,
    paddingHorizontal: 16,
    paddingVertical: 10,
    borderRadius: 10,
  },
  uploadButtonText: { color: "#FFF", fontWeight: "600", fontSize: 14 },
  listContent: { padding: 16 },
  emptyContainer: { flexGrow: 1, justifyContent: "center", padding: 24 },
  center: { flex: 1, justifyContent: "center", alignItems: "center" },
  emptyTitle: { fontSize: 18, fontWeight: "700", color: colors.textPrimary },
  emptyDesc: {
    fontSize: 14,
    color: colors.textSecondary,
    textAlign: "center",
    marginTop: 8,
    marginBottom: 20,
    lineHeight: 20,
  },
  primaryCta: {
    backgroundColor: colors.primary,
    paddingHorizontal: 22,
    paddingVertical: 14,
    borderRadius: 12,
  },
  primaryCtaText: { color: "#FFF", fontWeight: "700", fontSize: 15 },
  card: {
    backgroundColor: colors.surface,
    borderRadius: 14,
    padding: 16,
    marginBottom: 12,
    borderWidth: 1,
    borderColor: colors.border,
  },
  cardHeader: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
  },
  cardTitle: {
    fontSize: 16,
    fontWeight: "600",
    color: colors.textPrimary,
    flex: 1,
    marginRight: 10,
  },
  statusBadge: {
    paddingHorizontal: 10,
    paddingVertical: 4,
    borderRadius: 8,
  },
  statusText: { fontSize: 11, fontWeight: "700" },
  metaText: { fontSize: 13, color: colors.textSecondary, marginTop: 8 },
  tagRow: { flexDirection: "row", flexWrap: "wrap", gap: 8, marginTop: 12 },
  tag: {
    fontSize: 11,
    color: colors.textPrimary,
    backgroundColor: colors.surfaceElevated,
    paddingHorizontal: 10,
    paddingVertical: 4,
    borderRadius: 6,
    overflow: "hidden",
  },
  bgStemTag: {
    backgroundColor: colors.primaryMuted,
    color: colors.primary,
    fontWeight: "700",
  },
  errorBanner: {
    backgroundColor: "rgba(239, 68, 68, 0.15)",
    padding: 12,
    margin: 16,
    borderRadius: 10,
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
  },
  errorText: { color: colors.danger, fontSize: 13, flex: 1 },
  retryLink: { color: colors.textPrimary, fontWeight: "700", marginLeft: 12 },
});
