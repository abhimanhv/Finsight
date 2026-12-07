import React, { useEffect, useState } from 'react';
import {
  ActivityIndicator,
  KeyboardAvoidingView,
  Platform,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { useTheme, Typography } from '../theme';
import { useAuth } from '../store/authStore';
import type { LoginCredentials, RegisterCredentials } from '../services/auth';
import { getApiBaseUrl, subscribeToApiBaseUrl } from '../services/api';
import { ServerUrlModal } from '../components/ServerUrlModal';

type AuthMode = 'login' | 'register';

function validateCredentials(
  mode: AuthMode,
  input: { email: string; displayName: string; phone: string; password: string },
): string | null {
  const email = input.email.trim();
  if (!email || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
    return 'Enter a valid email address.';
  }

  if (mode === 'register') {
    if (!input.displayName.trim() || input.displayName.trim().length > 120) {
      return 'Display name must be between 1 and 120 characters.';
    }
    const phone = input.phone.trim().replace(/[\s()-]/g, '');
    if (!/^\+[1-9]\d{7,14}$/.test(phone)) {
      return 'Enter a valid phone number in E.164 format, such as +919876543210.';
    }
    if (input.password.length < 12) {
      return 'Password must be at least 12 characters.';
    }
  } else if (!input.password) {
    return 'Enter your password.';
  }

  return null;
}

export function AuthScreen() {
  const { colors } = useTheme();
  const { login, register } = useAuth();
  const [mode, setMode] = useState<AuthMode>('login');
  const [email, setEmail] = useState('');
  const [displayName, setDisplayName] = useState('');
  const [phone, setPhone] = useState('');
  const [password, setPassword] = useState('');
  const [errorMessage, setErrorMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [wakingUp, setWakingUp] = useState(false);
  const [serverModalVisible, setServerModalVisible] = useState(false);
  const [activeServerUrl, setActiveServerUrl] = useState(getApiBaseUrl());

  useEffect(() => {
    return subscribeToApiBaseUrl(setActiveServerUrl);
  }, []);

  const submit = async () => {
    const validationError = validateCredentials(mode, { email, displayName, phone, password });
    if (validationError) {
      setErrorMessage(validationError);
      return;
    }

    setBusy(true);
    setWakingUp(false);
    setErrorMessage('');
    const slowTimer = setTimeout(() => setWakingUp(true), 3000);
    try {
      if (mode === 'login') {
        const credentials: LoginCredentials = { email: email.trim(), password };
        await login(credentials);
      } else {
        const credentials: RegisterCredentials = {
          email: email.trim(),
          display_name: displayName.trim(),
          phone: phone.trim().replace(/[\s()-]/g, ''),
          password,
        };
        await register(credentials);
      }
      setPassword('');
    } catch (error) {
      setErrorMessage(
        error instanceof Error ? error.message : 'Authentication request failed. Please try again.',
      );
    } finally {
      clearTimeout(slowTimer);
      setWakingUp(false);
      setBusy(false);
    }
  };

  const switchMode = (nextMode: AuthMode) => {
    setMode(nextMode);
    setErrorMessage('');
  };

  return (
    <SafeAreaView style={[styles.safeArea, { backgroundColor: colors.background }]}>
      <KeyboardAvoidingView
        style={styles.flex}
        behavior={Platform.OS === 'ios' ? 'padding' : undefined}
      >
        <ScrollView contentContainerStyle={styles.content} keyboardShouldPersistTaps="handled">
          <View style={[styles.card, { backgroundColor: colors.surface, borderColor: colors.border }]}>
            <Text style={[styles.brand, { color: colors.primary }]}>FinSight</Text>
            <Text style={[styles.title, { color: colors.textPrimary }]}>
              {mode === 'login' ? 'Welcome back' : 'Create your account'}
            </Text>
            <Text style={[styles.subtitle, { color: colors.textSecondary }]}>
              {mode === 'login'
                ? 'Sign in to your FinSight account.'
                : 'Register with the details required for your account.'}
            </Text>

            {mode === 'register' && (
              <>
                <TextInput
                  accessibilityLabel="Display name"
                  style={[styles.input, { color: colors.textPrimary, backgroundColor: colors.inputBg, borderColor: colors.border }]}
                  value={displayName}
                  onChangeText={setDisplayName}
                  placeholder="Display name"
                  placeholderTextColor={colors.textMuted}
                  autoCapitalize="words"
                  maxLength={120}
                  editable={!busy}
                />
                <TextInput
                  accessibilityLabel="Phone number in E.164 format"
                  style={[styles.input, { color: colors.textPrimary, backgroundColor: colors.inputBg, borderColor: colors.border }]}
                  value={phone}
                  onChangeText={setPhone}
                  placeholder="Phone (e.g. +919876543210)"
                  placeholderTextColor={colors.textMuted}
                  keyboardType="phone-pad"
                  autoCapitalize="none"
                  editable={!busy}
                />
              </>
            )}

            <TextInput
              accessibilityLabel="Email address"
              style={[styles.input, { color: colors.textPrimary, backgroundColor: colors.inputBg, borderColor: colors.border }]}
              value={email}
              onChangeText={setEmail}
              placeholder="Email address"
              placeholderTextColor={colors.textMuted}
              keyboardType="email-address"
              autoCapitalize="none"
              autoCorrect={false}
              textContentType="emailAddress"
              editable={!busy}
            />
            <TextInput
              accessibilityLabel="Password"
              style={[styles.input, { color: colors.textPrimary, backgroundColor: colors.inputBg, borderColor: colors.border }]}
              value={password}
              onChangeText={setPassword}
              placeholder={mode === 'register' ? 'Password (12+ characters)' : 'Password'}
              placeholderTextColor={colors.textMuted}
              secureTextEntry
              autoCapitalize="none"
              textContentType={mode === 'register' ? 'newPassword' : 'password'}
              editable={!busy}
            />

            {wakingUp ? (
              <Text style={[styles.wakingHint, { color: colors.primary }]}>
                Waking up server (may take up to 50s on first load)...
              </Text>
            ) : null}

            {errorMessage ? (
              <Text accessibilityRole="alert" style={[styles.error, { color: colors.error }]}>
                {errorMessage}
              </Text>
            ) : null}

            <TouchableOpacity
              accessibilityRole="button"
              style={[styles.submitButton, { backgroundColor: colors.primary }]}
              onPress={() => void submit()}
              disabled={busy}
            >
              {busy ? (
                <ActivityIndicator color={colors.onPrimary} />
              ) : (
                <Text style={[styles.submitText, { color: colors.onPrimary }]}>
                  {mode === 'login' ? 'Sign in' : 'Create account'}
                </Text>
              )}
            </TouchableOpacity>

            <View style={styles.modeRow}>
              <Text style={[styles.modeText, { color: colors.textSecondary }]}>
                {mode === 'login' ? 'New to FinSight?' : 'Already registered?'}
              </Text>
              <TouchableOpacity
                onPress={() => switchMode(mode === 'login' ? 'register' : 'login')}
                disabled={busy}
              >
                <Text style={[styles.modeAction, { color: colors.primary }]}>
                  {mode === 'login' ? ' Create account' : ' Sign in'}
                </Text>
              </TouchableOpacity>
            </View>

            <TouchableOpacity
              style={[styles.serverUrlBtn, { borderColor: colors.border }]}
              onPress={() => setServerModalVisible(true)}
              disabled={busy}
            >
              <Text style={[styles.serverUrlText, { color: colors.textSecondary }]} numberOfLines={1}>
                ⚙ Server URL: {activeServerUrl || 'Not configured'}
              </Text>
            </TouchableOpacity>
          </View>
        </ScrollView>
      </KeyboardAvoidingView>
      <ServerUrlModal
        visible={serverModalVisible}
        onClose={() => setServerModalVisible(false)}
        onUrlApplied={(url) => setActiveServerUrl(url)}
      />
    </SafeAreaView>
  );
}

export function SessionRestoreScreen({
  error,
  onRetry,
  onSignOut,
}: {
  error?: string;
  onRetry?: () => void;
  onSignOut?: () => void;
}) {
  const { colors } = useTheme();
  const [wakingUp, setWakingUp] = useState(false);
  const [serverModalVisible, setServerModalVisible] = useState(false);

  useEffect(() => {
    if (error) {
      setWakingUp(false);
      return;
    }
    const timer = setTimeout(() => setWakingUp(true), 3000);
    return () => clearTimeout(timer);
  }, [error]);

  return (
    <SafeAreaView style={[styles.safeArea, { backgroundColor: colors.background }]}>
      <View style={[styles.recoveryCard, { backgroundColor: colors.surface, borderColor: colors.border }]}>
        {error ? (
          <>
            <Text style={[styles.title, { color: colors.textPrimary }]}>Could not restore session</Text>
            <Text accessibilityRole="alert" style={[styles.subtitle, { color: colors.error }]}>{error}</Text>
            {onRetry ? (
              <TouchableOpacity
                style={[styles.submitButton, { backgroundColor: colors.primary }]}
                onPress={onRetry}
              >
                <Text style={[styles.submitText, { color: colors.onPrimary }]}>Retry</Text>
              </TouchableOpacity>
            ) : null}
            {onSignOut ? (
              <TouchableOpacity style={styles.recoveryAction} onPress={onSignOut}>
                <Text style={[styles.modeAction, { color: colors.primary }]}>Clear session and sign in</Text>
              </TouchableOpacity>
            ) : null}
            <TouchableOpacity style={styles.recoveryAction} onPress={() => setServerModalVisible(true)}>
              <Text style={[styles.modeText, { color: colors.textSecondary }]}>⚙ Configure Server URL</Text>
            </TouchableOpacity>
          </>
        ) : (
          <>
            <ActivityIndicator size="large" color={colors.primary} />
            <Text style={[styles.title, { color: colors.textPrimary, marginTop: 16 }]}>
              Restoring your secure session…
            </Text>
            {wakingUp ? (
              <Text style={[styles.wakingHint, { color: colors.primary, marginTop: 10 }]}>
                Waking up server (may take up to 50s on first load)...
              </Text>
            ) : null}
          </>
        )}
      </View>
      <ServerUrlModal
        visible={serverModalVisible}
        onClose={() => setServerModalVisible(false)}
      />
    </SafeAreaView>
  );
}

export function WebAuthUnsupportedScreen() {
  const { colors } = useTheme();
  return (
    <SafeAreaView style={[styles.safeArea, { backgroundColor: colors.background }]}>
      <View style={[styles.recoveryCard, { backgroundColor: colors.surface, borderColor: colors.border }]}>
        <Text style={[styles.brand, { color: colors.primary }]}>FinSight</Text>
        <Text style={[styles.title, { color: colors.textPrimary }]}>Sign-in unavailable on web</Text>
        <Text style={[styles.subtitle, { color: colors.textSecondary }]}>
          Secure authentication is currently supported on Android and iOS only.
        </Text>
      </View>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safeArea: { flex: 1 },
  flex: { flex: 1 },
  content: { flexGrow: 1, justifyContent: 'center', padding: 24 },
  card: { borderWidth: 1, borderRadius: 22, padding: 24 },
  recoveryCard: { flex: 1, justifyContent: 'center', margin: 24, padding: 24, borderWidth: 1, borderRadius: 22 },
  brand: { ...Typography.headlineSm, textAlign: 'center', marginBottom: 12 },
  title: { ...Typography.headlineLg, textAlign: 'center' },
  subtitle: { ...Typography.bodyMd, textAlign: 'center', marginTop: 8, marginBottom: 20 },
  input: { borderWidth: 1, borderRadius: 10, paddingHorizontal: 14, paddingVertical: 13, marginTop: 12, fontSize: 15 },
  error: { ...Typography.bodySm, marginTop: 12, textAlign: 'center' },
  submitButton: { minHeight: 48, borderRadius: 10, alignItems: 'center', justifyContent: 'center', marginTop: 18 },
  submitText: { ...Typography.labelMd },
  modeRow: { flexDirection: 'row', justifyContent: 'center', alignItems: 'center', marginTop: 20 },
  modeText: { ...Typography.bodySm },
  modeAction: { ...Typography.labelMd },
  recoveryAction: { alignItems: 'center', marginTop: 16 },
  wakingHint: { ...Typography.bodySm, marginTop: 12, textAlign: 'center' },
  serverUrlBtn: {
    marginTop: 16,
    borderTopWidth: 1,
    paddingTop: 12,
    alignItems: 'center',
  },
  serverUrlText: { ...Typography.bodySm, fontSize: 12 },
});
