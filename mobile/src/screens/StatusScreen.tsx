import React, { useEffect, useState } from "react";
import {
  ActivityIndicator,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from "react-native";
import {
  fetchVideoDetail,
  fetchVideoStatus,
  retryVideoJob,
} from "../api/client";
import { colors } from "../theme/colors";
import { JobStatus, StatusResponse, VideoDetail } from "../types/video";

interface Props {
  videoId: string;
  onBackToLibrary: () => void;
  onReadyToPlay: (video: VideoDetail) => void;
}

const PIPELINE_STEPS: { key: JobStatus; label: string }[] = [
  { key: "queued", label: "Queued in Worker" },
  { key: "transcribing", label: "Whisper Speech-to-Text & Timestamps" },
  { key: "translating", label: "Translating Segments (EN / HI / BN)" },
  { key: "dubbing", label: "Neural TTS & FFmpeg Time-Stretch Dubbing" },
  { key: "done", label: "Ready for Playback" },
];

export const StatusScreen: React.FC<Props> = ({
  videoId,
  onBackToLibrary,
  onReadyToPlay,
}) => {
  const [statusData, setStatusData] = useState<StatusResponse | null>(null);
  const [networkError, setNetworkError] = useState<string | null>(null);

  useEffect(() => {
    let isMounted = true;
    let timer: ReturnType<typeof setInterval>;

    const poll = async () => {
      try {
        const res = await fetchVideoStatus(videoId);
        if (!isMounted) return;
        setStatusData(res);
        setNetworkError(null);

        if (res.status === "done") {
          clearInterval(timer);
          const fullDetail = await fetchVideoDetail(videoId);
          if (isMounted) onReadyToPlay(fullDetail);
        } else if (res.status === "failed") {
          clearInterval(timer);
        }
      } catch (err: any) {
        if (isMounted) {
          setNetworkError(err.message || "Lost connection to server.");
        }
      }
    };

    poll();
    timer = setInterval(poll, 2000);

    return () => {
      isMounted = false;
      clearInterval(timer);
    };
  }, [videoId, onReadyToPlay]);

  const handleManualRetry = async () => {
    try {
      const res = await retryVideoJob(videoId);
      setStatusData(res);
    } catch (err: any) {
      setNetworkError(err.message || "Retry request failed.");
    }
  };

  const currentIdx = PIPELINE_STEPS.findIndex(
    (s) => s.key === statusData?.status
  );

  return (
    <View style={styles.container}>
      <View style={styles.header}>
        <TouchableOpacity onPress={onBackToLibrary}>
          <Text style={styles.backText}>← Library</Text>
        </TouchableOpacity>
        <Text style={styles.headerTitle}>Processing Status</Text>
        <View style={{ width: 60 }} />
      </View>

      <View style={styles.card}>
        <Text style={styles.videoIdLabel}>JOB ID: {videoId}</Text>
        <Text style={styles.messageText}>
          {statusData?.progress_message || "Connecting to pipeline..."}
        </Text>

        <View style={styles.stepList}>
          {PIPELINE_STEPS.map((step, index) => {
            const isPassed = currentIdx > index || statusData?.status === "done";
            const isCurrent = currentIdx === index && statusData?.status !== "done";
            return (
              <View key={step.key} style={styles.stepRow}>
                <View
                  style={[
                    styles.stepDot,
                    isPassed && styles.stepDotDone,
                    isCurrent && styles.stepDotActive,
                  ]}
                />
                <Text
                  style={[
                    styles.stepLabel,
                    (isPassed || isCurrent) && styles.stepLabelActive,
                  ]}
                >
                  {step.label}
                </Text>
                {isCurrent && (
                  <ActivityIndicator
                    size="small"
                    color={colors.primary}
                    style={{ marginLeft: 8 }}
                  />
                )}
              </View>
            );
          })}
        </View>

        {statusData?.status === "failed" && (
          <View style={styles.errorBox}>
            <Text style={styles.errorTitle}>Job Failed</Text>
            <Text style={styles.errorDesc}>
              {statusData.error_message || "An unexpected error occurred."}
            </Text>
            <TouchableOpacity
              style={styles.retryBtn}
              onPress={handleManualRetry}
            >
              <Text style={styles.retryBtnText}>Retry Job Now</Text>
            </TouchableOpacity>
          </View>
        )}

        {networkError && (
          <Text style={styles.netErrText}>{networkError}</Text>
        )}
      </View>
    </View>
  );
};

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: colors.background },
  header: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    padding: 18,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
  },
  backText: { color: colors.primary, fontSize: 15, fontWeight: "600" },
  headerTitle: { color: colors.textPrimary, fontSize: 18, fontWeight: "700" },
  card: {
    margin: 20,
    padding: 22,
    backgroundColor: colors.surface,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: colors.border,
  },
  videoIdLabel: {
    color: colors.textSecondary,
    fontSize: 12,
    fontWeight: "700",
    letterSpacing: 1,
  },
  messageText: {
    color: colors.textPrimary,
    fontSize: 17,
    fontWeight: "600",
    marginTop: 8,
    marginBottom: 24,
  },
  stepList: { gap: 18 },
  stepRow: { flexDirection: "row", alignItems: "center" },
  stepDot: {
    width: 14,
    height: 14,
    borderRadius: 7,
    backgroundColor: colors.surfaceElevated,
    borderWidth: 2,
    borderColor: colors.border,
    marginRight: 12,
  },
  stepDotActive: {
    borderColor: colors.primary,
    backgroundColor: colors.primary,
  },
  stepDotDone: {
    borderColor: colors.accent,
    backgroundColor: colors.accent,
  },
  stepLabel: { color: colors.textSecondary, fontSize: 14 },
  stepLabelActive: { color: colors.textPrimary, fontWeight: "600" },
  errorBox: {
    marginTop: 24,
    padding: 16,
    backgroundColor: "rgba(239, 68, 68, 0.15)",
    borderRadius: 12,
  },
  errorTitle: { color: colors.danger, fontWeight: "700", fontSize: 15 },
  errorDesc: { color: colors.textPrimary, fontSize: 13, marginTop: 4 },
  retryBtn: {
    marginTop: 14,
    backgroundColor: colors.danger,
    paddingVertical: 10,
    borderRadius: 8,
    alignItems: "center",
  },
  retryBtnText: { color: "#FFF", fontWeight: "700" },
  netErrText: { color: colors.warning, fontSize: 12, marginTop: 14 },
});
