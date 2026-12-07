import React, { useEffect, useState } from 'react';
import {
  ActivityIndicator,
  Modal,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from 'react-native';
import {
  ApiError,
  apiGet,
  getApiBaseUrl,
  getDefaultApiBaseUrl,
  resetApiBaseUrl,
  setApiBaseUrl,
} from '../services/api';
import { Radii, Typography, useTheme } from '../theme';

interface ServerUrlModalProps {
  visible: boolean;
  onClose: () => void;
  onUrlApplied?: (url: string) => void;
}

export function ServerUrlModal({ visible, onClose, onUrlApplied }: ServerUrlModalProps) {
  const { colors } = useTheme();
  const [urlInput, setUrlInput] = useState(getApiBaseUrl());
  const [testing, setTesting] = useState(false);
  const [wakingUp, setWakingUp] = useState(false);
  const [saving, setSaving] = useState(false);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  useEffect(() => {
    if (visible) {
      setUrlInput(getApiBaseUrl());
      setStatusMessage(null);
      setErrorMessage(null);
      setWakingUp(false);
    }
  }, [visible]);

  const handleTest = async () => {
    setTesting(true);
    setWakingUp(false);
    setStatusMessage(null);
    setErrorMessage(null);

    const slowTimer = setTimeout(() => setWakingUp(true), 3000);
    try {
      const target = urlInput.trim().replace(/\/+$/, '');
      const health = await apiGet<{ status?: string; service?: string }>('/health', {
        baseUrl: target,
        timeoutMs: 55000,
      });
      if (health?.status !== 'ok') {
        throw new ApiError('Unexpected /api/health response from server.', 'parse');
      }
      const db = await apiGet<{ status?: string; database?: string }>('/health/database', {
        baseUrl: target,
        timeoutMs: 15000,
      }).catch(() => null);
      const dbLabel = db?.status === 'ok' ? 'Database connected' : 'API reachable';
      setStatusMessage(`Connected (${health.service || 'FinSight API'} • ${dbLabel})`);
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : 'Could not reach server.');
    } finally {
      clearTimeout(slowTimer);
      setWakingUp(false);
      setTesting(false);
    }
  };

  const handleSave = async () => {
    setSaving(true);
    setErrorMessage(null);
    setStatusMessage(null);
    try {
      const saved = await setApiBaseUrl(urlInput);
      setUrlInput(saved);
      setStatusMessage(`Saved active server URL: ${saved}`);
      onUrlApplied?.(saved);
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : 'Invalid server URL.');
    } finally {
      setSaving(false);
    }
  };

  const handleReset = async () => {
    setSaving(true);
    setErrorMessage(null);
    setStatusMessage(null);
    try {
      const restored = await resetApiBaseUrl();
      setUrlInput(restored);
      setStatusMessage(
        restored
          ? `Reset to build default: ${restored}`
          : 'Cleared override (no build default configured).',
      );
      onUrlApplied?.(restored);
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : 'Could not reset URL.');
    } finally {
      setSaving(false);
    }
  };

  const defaultUrl = getDefaultApiBaseUrl();

  return (
    <Modal
      visible={visible}
      transparent
      animationType="fade"
      onRequestClose={onClose}
    >
      <View style={styles.backdrop}>
        <View style={[styles.card, { backgroundColor: colors.surface, borderColor: colors.border }]}>
          <View style={styles.headerRow}>
            <Text style={[styles.title, { color: colors.textPrimary }]}>Server URL</Text>
            <TouchableOpacity onPress={onClose} hitSlop={8}>
              <Text style={[styles.closeText, { color: colors.textSecondary }]}>✕</Text>
            </TouchableOpacity>
          </View>

          <Text style={[styles.subtitle, { color: colors.textSecondary }]}>
            Switch between your cloud Render backend and a local server without rebuilding the APK.
          </Text>

          <TextInput
            style={[
              styles.input,
              {
                color: colors.textPrimary,
                backgroundColor: colors.inputBg,
                borderColor: colors.border,
              },
            ]}
            value={urlInput}
            onChangeText={setUrlInput}
            placeholder="https://your-service.onrender.com"
            placeholderTextColor={colors.textMuted}
            autoCapitalize="none"
            autoCorrect={false}
            keyboardType="url"
            editable={!testing && !saving}
          />

          {defaultUrl ? (
            <Text style={[styles.defaultHint, { color: colors.textMuted }]} numberOfLines={1}>
              Default: {defaultUrl}
            </Text>
          ) : null}

          {wakingUp ? (
            <View style={[styles.feedbackBox, { backgroundColor: colors.primaryContainerBg }]}>
              <ActivityIndicator size="small" color={colors.primary} />
              <Text style={[styles.feedbackText, { color: colors.primary }]}>
                Waking up server (may take up to 50s on first load)...
              </Text>
            </View>
          ) : null}

          {statusMessage ? (
            <View style={[styles.feedbackBox, { backgroundColor: colors.successContainerBg }]}>
              <Text style={[styles.feedbackText, { color: colors.success }]}>✓ {statusMessage}</Text>
            </View>
          ) : null}

          {errorMessage ? (
            <View style={[styles.feedbackBox, { backgroundColor: colors.errorContainerBg }]}>
              <Text style={[styles.feedbackText, { color: colors.error }]}>⚠ {errorMessage}</Text>
            </View>
          ) : null}

          <View style={styles.buttonRow}>
            <TouchableOpacity
              style={[styles.secondaryBtn, { borderColor: colors.border }]}
              onPress={() => void handleTest()}
              disabled={testing || saving}
            >
              {testing ? (
                <ActivityIndicator size="small" color={colors.primary} />
              ) : (
                <Text style={[styles.secondaryBtnText, { color: colors.textPrimary }]}>Test</Text>
              )}
            </TouchableOpacity>

            <TouchableOpacity
              style={[styles.secondaryBtn, { borderColor: colors.border }]}
              onPress={() => void handleReset()}
              disabled={testing || saving}
            >
              <Text style={[styles.secondaryBtnText, { color: colors.textSecondary }]}>Reset</Text>
            </TouchableOpacity>

            <TouchableOpacity
              style={[styles.primaryBtn, { backgroundColor: colors.primary }]}
              onPress={() => void handleSave()}
              disabled={testing || saving}
            >
              {saving ? (
                <ActivityIndicator size="small" color={colors.onPrimary} />
              ) : (
                <Text style={[styles.primaryBtnText, { color: colors.onPrimary }]}>Save</Text>
              )}
            </TouchableOpacity>
          </View>
        </View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  backdrop: {
    flex: 1,
    backgroundColor: 'rgba(2, 6, 23, 0.72)',
    justifyContent: 'center',
    padding: 20,
  },
  card: {
    borderWidth: 1,
    borderRadius: Radii.xl,
    padding: 20,
  },
  headerRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    marginBottom: 6,
  },
  title: {
    ...Typography.headlineSm,
  },
  closeText: {
    fontSize: 18,
    fontWeight: '700',
    paddingHorizontal: 4,
  },
  subtitle: {
    ...Typography.bodySm,
    marginBottom: 14,
  },
  input: {
    borderWidth: 1,
    borderRadius: Radii.md,
    paddingHorizontal: 12,
    paddingVertical: 11,
    fontSize: 14,
  },
  defaultHint: {
    ...Typography.bodySm,
    fontSize: 11,
    marginTop: 6,
  },
  feedbackBox: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    borderRadius: Radii.md,
    padding: 10,
    marginTop: 12,
  },
  feedbackText: {
    ...Typography.bodySm,
    flex: 1,
  },
  buttonRow: {
    flexDirection: 'row',
    gap: 8,
    marginTop: 16,
  },
  secondaryBtn: {
    flex: 1,
    minHeight: 42,
    borderWidth: 1,
    borderRadius: Radii.md,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 10,
  },
  secondaryBtnText: {
    ...Typography.labelMd,
  },
  primaryBtn: {
    flex: 1.2,
    minHeight: 42,
    borderRadius: Radii.md,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 12,
  },
  primaryBtnText: {
    ...Typography.labelMd,
  },
});
