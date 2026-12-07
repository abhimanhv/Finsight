import React, { useEffect, useMemo, useState } from 'react';
import { View, Text, TextInput, TouchableOpacity, StyleSheet, Alert, ActivityIndicator } from 'react-native';
import { useNavigation, useRoute, RouteProp } from '@react-navigation/native';
import * as SecureStore from 'expo-secure-store';
import * as Crypto from 'expo-crypto';
import { Radii, Spacing, Typography, useTheme, ThemeColors } from '../theme';
import { ApiError } from '../services/api';
import { authenticatedPost } from '../services/auth';

type PinScreenRouteParams = {
  paymentData?: {
    recipient: any;
    amount: number;
    note: string;
    account: any;
  };
};

export default function VerifyPinScreen() {
  const navigation = useNavigation<any>();
  const route = useRoute<RouteProp<Record<string, PinScreenRouteParams>, string>>();
  const { paymentData } = route.params || {};

  const { colors, isDark } = useTheme();
  const styles = useMemo(() => getStyles(colors, isDark), [colors, isDark]);

  const [storedHash, setStoredHash] = useState<string | null>(null);
  const [pin, setPin] = useState('');
  const [confirmPin, setConfirmPin] = useState('');
  const [mode, setMode] = useState<'setup' | 'verify'>('verify');
  const [attempts, setAttempts] = useState(0);
  const [locked, setLocked] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);

  useEffect(() => {
    // load stored PIN hash
    SecureStore.getItemAsync('userPinHash').then((hash) => {
      if (hash) {
        setStoredHash(hash);
        setMode('verify');
      } else {
        setMode('setup');
      }
    });
  }, []);

  const handleSetup = async () => {
    if (!pin || pin.length < 4) {
      Alert.alert('PIN must be at least 4 digits');
      return;
    }
    if (pin !== confirmPin) {
      Alert.alert('PIN entries do not match');
      return;
    }
    const hash = await Crypto.digestStringAsync(Crypto.CryptoDigestAlgorithm.SHA256, pin);
    await SecureStore.setItemAsync('userPinHash', hash);
    setStoredHash(hash);
    setMode('verify');
    setPin('');
    setConfirmPin('');
    Alert.alert('PIN set successfully');
  };

  const handleVerify = async () => {
    if (locked || isSubmitting) {
      if (locked) Alert.alert('Too many failed attempts. Try again later.');
      return;
    }
    if (!pin) {
      Alert.alert('Enter PIN');
      return;
    }
    const hash = await Crypto.digestStringAsync(Crypto.CryptoDigestAlgorithm.SHA256, pin);
    if (hash === storedHash) {
      // PIN correct – proceed with payment
      if (!paymentData) {
        Alert.alert(
          'Missing Payment Details',
          'Payment details could not be found. Returning to payments.',
          [{ text: 'OK', onPress: () => navigation.goBack() }]
        );
        return;
      }

      const { recipient, amount, note, account } = paymentData;
      const currentBalanceRupees = account.balance_paise != null
        ? account.balance_paise / 100
        : (typeof account.balanceRupees === 'number' ? account.balanceRupees : 0);
      const balanceAfter = Math.max(0, currentBalanceRupees - amount);
      const refId = `FS-SANDBOX-${Date.now().toString().slice(-8)}${Math.floor(1000 + Math.random() * 9000)}`;
      const nowStr = new Date().toLocaleString('en-IN', {
        weekday: 'long',
        day: 'numeric',
        month: 'long',
        year: 'numeric',
        hour: 'numeric',
        minute: 'numeric',
        hour12: true,
      });

      setIsSubmitting(true);

      try {
        const body = await authenticatedPost<{ reference?: string; id?: string }>(
          '/payments',
          {
            source_account_id: account.id,
            amount_paise: Math.round(amount * 100),
            recipient_handle: recipient.handle,
            recipient_confirmed: true,
            idempotency_key: refId,
            note,
          },
          { timeoutMs: 10000 },
        );
        setIsSubmitting(false);

        navigation.navigate('MainTabs', {
          screen: 'Payments',
          params: {
            paymentSuccess: {
              referenceId: body.reference || body.id || refId,
              timestamp: nowStr,
              reconciledBalance: balanceAfter,
              recipient,
              amount,
              note,
              account,
            },
            paymentResultId: refId,
          },
        });
      } catch (err: unknown) {
        setIsSubmitting(false);
        setPin('');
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
    } else {
      const newAttempts = attempts + 1;
      setAttempts(newAttempts);
      if (newAttempts >= 5) {
        setLocked(true);
        Alert.alert('Maximum attempts exceeded. PIN entry locked.');
      } else {
        Alert.alert('Incorrect PIN');
      }
      setPin('');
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
          style={[styles.button, (locked || isSubmitting) && styles.buttonDisabled]}
          onPress={mode === 'setup' ? handleSetup : handleVerify}
          disabled={locked || isSubmitting}
          activeOpacity={0.85}
        >
          {isSubmitting ? (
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
