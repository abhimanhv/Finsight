import React, { useEffect, useMemo, useRef, useState } from 'react';
import { View, Text, TextInput, TouchableOpacity, StyleSheet, Alert, ActivityIndicator } from 'react-native';
import { useNavigation, useRoute, RouteProp } from '@react-navigation/native';
import * as SecureStore from 'expo-secure-store';
import * as Crypto from 'expo-crypto';
import { Radii, Spacing, Typography, useTheme, ThemeColors } from '../theme';
import { ApiError } from '../services/api';
import { authenticatedGet, authenticatedPost } from '../services/auth';

type PinScreenRouteParams = {
  paymentData?: {
    recipient: any;
    amount: number;
    note: string;
    account: any;
    idempotencyKey?: string;
  };
};

interface PinStatusResponse {
  has_pin: boolean;
  is_locked: boolean;
  locked_until?: string | null;
}

const PIN_PATTERN = /^\d{4,6}$/;

export default function VerifyPinScreen() {
  const navigation = useNavigation<any>();
  const route = useRoute<RouteProp<Record<string, PinScreenRouteParams>, string>>();
  const { paymentData } = route.params || {};

  const { colors, isDark } = useTheme();
  const styles = useMemo(() => getStyles(colors, isDark), [colors, isDark]);

  const [pin, setPin] = useState('');
  const [confirmPin, setConfirmPin] = useState('');
  const [mode, setMode] = useState<'setup' | 'verify'>('verify');
  const [checkingStatus, setCheckingStatus] = useState(true);
  const [locked, setLocked] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const submittingRef = useRef(false);
  const fallbackKeyRef = useRef<string | null>(null);

  const getStableIdempotencyKey = (provided?: string) => {
    if (provided && provided.trim()) {
      return provided.trim();
    }
    if (!fallbackKeyRef.current) {
      try {
        fallbackKeyRef.current = `fs-p2p-${Crypto.randomUUID()}`;
      } catch {
        fallbackKeyRef.current = `fs-p2p-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
      }
    }
    return fallbackKeyRef.current;
  };

  useEffect(() => {
    let active = true;
    // Remove any legacy device-local PIN hash; PIN authorization is enforced server-side.
    void SecureStore.deleteItemAsync('userPinHash').catch(() => undefined);

    authenticatedGet<PinStatusResponse>('/auth/pin/status')
      .then((status) => {
        if (!active) return;
        setMode(status.has_pin ? 'verify' : 'setup');
        setLocked(Boolean(status.is_locked));
      })
      .catch(() => {
        if (!active) return;
        setMode('verify');
      })
      .finally(() => {
        if (active) setCheckingStatus(false);
      });

    return () => {
      active = false;
    };
  }, []);

  const handleSetup = async () => {
    if (checkingStatus || isSubmitting || submittingRef.current) {
      return;
    }
    if (!PIN_PATTERN.test(pin)) {
      Alert.alert('Invalid PIN', 'Payment PIN must be 4 to 6 numeric digits.');
      return;
    }
    if (pin !== confirmPin) {
      Alert.alert('PIN entries do not match');
      return;
    }

    submittingRef.current = true;
    setIsSubmitting(true);
    try {
      const status = await authenticatedPost<PinStatusResponse>('/auth/pin', { pin });
      setMode(status.has_pin ? 'verify' : 'setup');
      setLocked(Boolean(status.is_locked));
      setPin('');
      setConfirmPin('');
      Alert.alert('PIN set successfully');
    } catch (err: unknown) {
      Alert.alert(
        'Could Not Save PIN',
        err instanceof Error ? err.message : 'Unable to configure payment PIN.',
      );
    } finally {
      setIsSubmitting(false);
      submittingRef.current = false;
    }
  };

  const handleVerify = async () => {
    if (checkingStatus || locked || isSubmitting || submittingRef.current) {
      if (locked) Alert.alert('Too many failed attempts. Try again later.');
      return;
    }
    if (!PIN_PATTERN.test(pin)) {
      Alert.alert('Invalid PIN', 'Enter your 4 to 6 digit payment PIN.');
      return;
    }
    if (!paymentData) {
      Alert.alert(
        'Missing Payment Details',
        'Payment details could not be found. Returning to payments.',
        [{ text: 'OK', onPress: () => navigation.goBack() }]
      );
      return;
    }

    submittingRef.current = true;
    setIsSubmitting(true);

    const { recipient, amount, note, account, idempotencyKey } = paymentData;
    const stableIdempotencyKey = getStableIdempotencyKey(idempotencyKey);
    const currentBalanceRupees = account.balance_paise != null
      ? account.balance_paise / 100
      : (typeof account.balanceRupees === 'number' ? account.balanceRupees : 0);
    const balanceAfter = Math.max(0, currentBalanceRupees - amount);
    const nowStr = new Date().toLocaleString('en-IN', {
      weekday: 'long',
      day: 'numeric',
      month: 'long',
      year: 'numeric',
      hour: 'numeric',
      minute: 'numeric',
      hour12: true,
    });

    try {
      const body = await authenticatedPost<{ reference?: string; id?: string }>(
        '/payments',
        {
          source_account_id: account.id,
          amount_paise: Math.round(amount * 100),
          recipient_handle: recipient.handle,
          recipient_confirmed: true,
          pin,
          idempotency_key: stableIdempotencyKey,
          note,
        },
        { timeoutMs: 10000 },
      );

      setPin('');
      navigation.navigate('MainTabs', {
        screen: 'Payments',
        params: {
          paymentSuccess: {
            referenceId: body.reference || body.id || stableIdempotencyKey,
            timestamp: nowStr,
            reconciledBalance: balanceAfter,
            recipient,
            amount,
            note,
            account,
          },
          paymentResultId: stableIdempotencyKey,
        },
      });
    } catch (err: unknown) {
      setPin('');
      if (err instanceof ApiError && err.statusCode === 429) {
        setLocked(true);
        Alert.alert('Maximum attempts exceeded', 'Too many failed PIN attempts. Try again later.');
      } else if (err instanceof ApiError && err.statusCode === 403) {
        if (err.message.toLowerCase().includes('configured')) {
          setMode('setup');
          Alert.alert('Set Payment PIN', 'Please create your payment PIN before sending money.');
        } else {
          Alert.alert('Incorrect PIN', 'Please check your payment PIN and try again.');
        }
      } else {
        const failureReason = err instanceof ApiError && err.kind === 'timeout'
          ? 'Connection timed out. The backend is not reachable.'
          : err instanceof Error
            ? err.message
            : 'Network communication error.';
        Alert.alert(
          'Payment Unsuccessful',
          `The transaction could not be processed:\n\n${failureReason}\n\nNo success receipt was created.`,
          [
            { text: 'Retry', onPress: () => {} },
            { text: 'Cancel', onPress: () => navigation.goBack(), style: 'cancel' },
          ],
        );
      }
    } finally {
      setIsSubmitting(false);
      submittingRef.current = false;
    }
  };

  return (
    <View style={styles.container}>
      <View style={styles.card}>
        <View style={styles.shieldIconContainer}>
          <Text style={styles.shieldIcon}>🔒</Text>
        </View>

        <Text style={styles.title}>
          {mode === 'setup' ? 'Set Payment PIN' : 'Enter Payment PIN'}
        </Text>
        <Text style={styles.subtitle}>
          {mode === 'setup'
            ? 'Create a 4-6 digit security PIN for authorizing simulated transfers.'
            : 'Enter your FinSight security PIN to authorize this transfer.'}
        </Text>

        <View style={styles.inputBox}>
          <Text style={styles.label}>PIN (4‑6 digits)</Text>
          <TextInput
            style={styles.input}
            keyboardType="numeric"
            secureTextEntry
            maxLength={6}
            value={pin}
            onChangeText={setPin}
            placeholder="••••"
            placeholderTextColor={colors.textMuted}
            editable={!isSubmitting}
          />
        </View>

        {mode === 'setup' && (
          <View style={styles.inputBox}>
            <Text style={styles.label}>Confirm PIN</Text>
            <TextInput
              style={styles.input}
              keyboardType="numeric"
              secureTextEntry
              maxLength={6}
              value={confirmPin}
              onChangeText={setConfirmPin}
              placeholder="••••"
              placeholderTextColor={colors.textMuted}
              editable={!isSubmitting}
            />
          </View>
        )}

        <TouchableOpacity
          style={[styles.button, (checkingStatus || locked || isSubmitting) && styles.buttonDisabled]}
          onPress={mode === 'setup' ? handleSetup : handleVerify}
          disabled={checkingStatus || locked || isSubmitting}
          activeOpacity={0.85}
        >
          {checkingStatus || isSubmitting ? (
            <ActivityIndicator color={colors.onPrimary || '#ffffff'} size="small" />
          ) : (
            <Text style={styles.buttonText}>{mode === 'setup' ? 'Save PIN' : 'Verify & Pay'}</Text>
          )}
        </TouchableOpacity>

        <TouchableOpacity
          style={styles.cancelBtn}
          onPress={() => navigation.goBack()}
          disabled={isSubmitting}
          activeOpacity={0.7}
        >
          <Text style={styles.cancelBtnText}>Cancel</Text>
        </TouchableOpacity>

        {locked && (
          <View style={styles.lockedContainer}>
            <Text style={styles.lockedText}>Locked due to multiple failed attempts.</Text>
          </View>
        )}
      </View>
    </View>
  );
}

const getStyles = (colors: ThemeColors, isDark: boolean) =>
  StyleSheet.create({
    container: {
      flex: 1,
      backgroundColor: colors.background,
      padding: Spacing.margin,
      justifyContent: 'center',
      alignItems: 'center',
    },
    card: {
      width: '100%',
      maxWidth: 360,
      backgroundColor: colors.card,
      borderRadius: Radii.lg,
      padding: Spacing.lg,
      borderWidth: 1,
      borderColor: colors.cardBorder,
      alignItems: 'center',
      shadowColor: colors.shadowColor,
      shadowOffset: { width: 0, height: 8 },
      shadowOpacity: isDark ? 0.35 : 0.08,
      shadowRadius: 16,
      elevation: 6,
    },
    shieldIconContainer: {
      width: 52,
      height: 52,
      borderRadius: 26,
      backgroundColor: colors.primaryContainerBg,
      alignItems: 'center',
      justifyContent: 'center',
      marginBottom: 14,
    },
    shieldIcon: {
      fontSize: 24,
    },
    title: {
      ...Typography.headlineSm,
      color: colors.textPrimary,
      textAlign: 'center',
      fontWeight: '700',
    },
    subtitle: {
      ...Typography.bodySm,
      color: colors.textSecondary,
      textAlign: 'center',
      marginTop: 4,
      marginBottom: 20,
      lineHeight: 18,
    },
    inputBox: {
      width: '100%',
      marginBottom: 16,
    },
    label: {
      ...Typography.labelCaps,
      color: colors.textSecondary,
      marginBottom: 6,
    },
    input: {
      borderWidth: 1,
      borderColor: colors.border,
      borderRadius: Radii.md,
      backgroundColor: colors.surfaceContainer,
      paddingHorizontal: 16,
      paddingVertical: 12,
      fontSize: 22,
      letterSpacing: 8,
      color: colors.textPrimary,
      textAlign: 'center',
    },
    button: {
      width: '100%',
      backgroundColor: colors.primary,
      paddingVertical: 14,
      borderRadius: Radii.full,
      alignItems: 'center',
      marginTop: 8,
      shadowColor: colors.primary,
      shadowOffset: { width: 0, height: 4 },
      shadowOpacity: 0.3,
      shadowRadius: 8,
      elevation: 4,
    },
    buttonDisabled: {
      opacity: 0.5,
    },
    buttonText: {
      ...Typography.labelMd,
      color: colors.onPrimary,
      fontWeight: '700',
    },
    cancelBtn: {
      paddingVertical: 12,
      marginTop: 4,
    },
    cancelBtnText: {
      ...Typography.bodySm,
      color: colors.textSecondary,
    },
    lockedContainer: {
      backgroundColor: colors.errorContainerBg,
      paddingHorizontal: 12,
      paddingVertical: 8,
      borderRadius: Radii.md,
      marginTop: 12,
      width: '100%',
    },
    lockedText: {
      ...Typography.bodySm,
      color: colors.error,
      textAlign: 'center',
    },
  });
