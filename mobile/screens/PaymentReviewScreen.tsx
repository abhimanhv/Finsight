import React, { useMemo, useState } from 'react';
import {
  ActivityIndicator,
  ScrollView,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useNavigation } from '@react-navigation/native';
import { Radii, Spacing, Typography, useTheme, ThemeColors } from '../theme';
import { BankAccount, Payee } from './PaymentsHubScreen';

interface PaymentReviewScreenProps {
  paymentData: {
    recipient: Payee;
    amount: number;
    note: string;
    account: BankAccount;
    idempotencyKey?: string;
  };
  onConfirmSuccess?: (receiptData: {
    referenceId: string;
    timestamp: string;
    reconciledBalance: number;
  }) => void;
  onEditDetails: () => void;
}

export default function PaymentReviewScreen({
  paymentData,
  onConfirmSuccess,
  onEditDetails,
}: PaymentReviewScreenProps) {
  const insets = useSafeAreaInsets();
  const navigation = useNavigation<any>();
  const { colors, isDark } = useTheme();
  const styles = useMemo(() => getStyles(colors, isDark), [colors, isDark]);

  const { recipient, amount, note, account, idempotencyKey } = paymentData;
  const [isProcessing, setIsProcessing] = useState(false);
  const [errorMessage, setErrorMessage] = useState('');

  const currentBalanceRupees = account.balance_paise != null
    ? account.balance_paise / 100
    : (typeof account.balanceRupees === 'number' ? account.balanceRupees : 0);
  const balanceAfter = Math.max(0, currentBalanceRupees - amount);

  const handleConfirm = () => {
    navigation.navigate('VerifyPin', {
      paymentData: { recipient, amount, note, account, idempotencyKey },
    });
  };

  return (
    <View style={[styles.screenContainer, { paddingTop: insets.top }]}>
      {/* Header */}
      <View style={styles.header}>
        <TouchableOpacity
          style={styles.backButton}
          onPress={onEditDetails}
          disabled={isProcessing}
          activeOpacity={0.7}
        >
          <Text style={styles.backButtonText}>←</Text>
        </TouchableOpacity>
        <Text style={styles.headerTitle}>Payment Review</Text>
        <View style={styles.headerRightAvatar}>
          <Text style={styles.headerRightGlyph}>👤</Text>
        </View>
      </View>

      <ScrollView
        contentContainerStyle={[styles.scrollContent, { paddingBottom: insets.bottom + 40 }]}
        showsVerticalScrollIndicator={false}
      >
        {/* Top Sandbox Simulation Banner */}
        <View style={styles.simulatedBanner}>
          <View style={styles.pulseDot} />
          <Text style={styles.simulatedBannerText}>
            SIMULATED PAYMENT REVIEW • NO REAL MONEY TRANSFERRED
          </Text>
        </View>

        {/* Primary Transfer Summary Card */}
        <View style={styles.summaryCard}>
          <View style={styles.ambientGlow} />

          <View style={styles.avatarContainer}>
            <View style={styles.avatarInner}>
              <Text style={styles.avatarInitials}>{recipient.initials}</Text>
            </View>
            <View style={styles.verifiedDot}>
              <Text style={styles.verifiedDotIcon}>✓</Text>
            </View>
          </View>

          <Text style={styles.totalPayableLabel}>TOTAL PAYABLE</Text>
          <Text style={styles.totalPayableAmount}>
            ₹{amount.toLocaleString('en-IN')}
            <Text style={styles.totalPayableDecimals}>.00</Text>
          </Text>

          <View style={styles.recipientPill}>
            <Text style={styles.recipientPillText}>
              To <Text style={styles.recipientPillBold}>{recipient.name}</Text>
              <Text style={styles.recipientPillMuted}> ({recipient.handle})</Text>
            </Text>
          </View>

          {note ? (
            <View style={styles.noteBox}>
              <Text style={styles.noteText}>"{note}"</Text>
            </View>
          ) : null}
        </View>

        {/* Breakdown Card */}
        <View style={styles.breakdownCard}>
          <View style={styles.breakdownHeader}>
            <View style={styles.breakdownHeaderLeft}>
              <Text style={styles.walletIcon}>👛</Text>
              <Text style={styles.breakdownTitle}>Settlement Breakdown</Text>
            </View>
            <View style={styles.reconciledBadge}>
              <Text style={styles.reconciledBadgeText}>SANDBOX RECONCILED</Text>
            </View>
          </View>

          <View style={styles.breakdownRow}>
            <Text style={styles.breakdownLabel}>Transfer Amount</Text>
            <Text style={styles.breakdownValue}>₹{amount.toLocaleString('en-IN')}.00</Text>
          </View>

          <View style={styles.breakdownRow}>
            <Text style={styles.breakdownLabel}>UPI Facilitation Fee</Text>
            <View style={styles.feeGroup}>
              <Text style={styles.feeStrikethrough}>₹25.00</Text>
              <View style={styles.freePill}>
                <Text style={styles.freePillText}>FREE</Text>
              </View>
            </View>
          </View>

          <View style={styles.breakdownRow}>
            <Text style={styles.breakdownLabel}>Estimated Settlement</Text>
            <Text style={[styles.breakdownValue, { color: colors.primary }]}>Instant (0s)</Text>
          </View>

          <View style={styles.divider} />

          <View style={styles.breakdownRow}>
            <Text style={styles.totalDebitLabel}>Total Debited</Text>
            <Text style={styles.totalDebitValue}>₹{amount.toLocaleString('en-IN')}.00</Text>
          </View>

          {/* Ledger Impact Section */}
          <View style={styles.ledgerImpactSection}>
            <View style={styles.breakdownRow}>
              <Text style={styles.breakdownLabel}>Debiting Account</Text>
              <View style={styles.accountRightMeta}>
                <Text style={styles.accountNameText}>{account.name}</Text>
                <Text style={styles.accountMaskedText}>{account.masked_number || account.masked || ''}</Text>
              </View>
            </View>

            <View style={styles.balanceAfterBox}>
              <View style={styles.balanceAfterLeft}>
                <Text style={styles.trendDownIcon}>↘</Text>
                <Text style={styles.balanceAfterLabel}>Balance After Transfer</Text>
              </View>
              <Text style={styles.balanceAfterValue}>
                ₹{balanceAfter.toLocaleString('en-IN')}.00
              </Text>
            </View>
          </View>
        </View>

        {/* Security & Sandbox Protocol Assurance Box */}
        <View style={styles.protocolBox}>
          <Text style={styles.protocolIcon}>🛡</Text>
          <View style={styles.protocolTextGroup}>
            <Text style={styles.protocolTitle}>Zero Risk Sandbox Environment</Text>
            <Text style={styles.protocolDesc}>
              This simulation verifies recipient routing and debits your local FinSight ledger. No commercial banking networks or UPI APIs are connected.
            </Text>
          </View>
        </View>

        {errorMessage ? (
          <View style={styles.errorBox}>
            <Text style={styles.errorText}>⚠ {errorMessage}</Text>
          </View>
        ) : null}

        {/* Action Buttons */}
        <View style={styles.actionButtons}>
          <TouchableOpacity
            style={[styles.confirmButton, isProcessing && styles.confirmButtonDisabled]}
            onPress={handleConfirm}
            disabled={isProcessing}
            activeOpacity={0.85}
          >
            {isProcessing ? (
              <View style={styles.processingRow}>
                <ActivityIndicator color={colors.onPrimary} size="small" />
                <Text style={styles.confirmButtonText}>Processing Simulation...</Text>
              </View>
            ) : (
              <View style={styles.processingRow}>
                <Text style={styles.lockIcon}>🔒</Text>
                <Text style={styles.confirmButtonText}>
                  Confirm & Authorize ₹{amount.toLocaleString('en-IN')}
                </Text>
              </View>
            )}
          </TouchableOpacity>

          <TouchableOpacity
            style={styles.editButton}
            onPress={onEditDetails}
            disabled={isProcessing}
            activeOpacity={0.7}
          >
            <Text style={styles.editButtonText}>Edit Transfer Details</Text>
          </TouchableOpacity>
        </View>
      </ScrollView>
    </View>
  );
}

const getStyles = (colors: ThemeColors, isDark: boolean) =>
  StyleSheet.create({
    screenContainer: {
      flex: 1,
      backgroundColor: colors.background,
    },
    header: {
      height: 56,
      flexDirection: 'row',
      alignItems: 'center',
      justifyContent: 'space-between',
      paddingHorizontal: Spacing.margin,
      backgroundColor: colors.surfaceDim,
      borderBottomWidth: 1,
      borderBottomColor: colors.border,
    },
    backButton: {
      width: 36,
      height: 36,
      borderRadius: 18,
      alignItems: 'center',
      justifyContent: 'center',
    },
    backButtonText: {
      fontSize: 22,
      color: colors.textPrimary,
    },
    headerTitle: {
      ...Typography.headlineSm,
      color: colors.textPrimary,
      fontWeight: '700',
    },
    headerRightAvatar: {
      width: 32,
      height: 32,
      borderRadius: 16,
      backgroundColor: colors.primaryContainerBg,
      alignItems: 'center',
      justifyContent: 'center',
    },
    headerRightGlyph: {
      fontSize: 16,
    },
    scrollContent: {
      paddingHorizontal: Spacing.margin,
      paddingTop: Spacing.sm,
      gap: Spacing.sm,
    },
    simulatedBanner: {
      flexDirection: 'row',
      alignItems: 'center',
      alignSelf: 'center',
      backgroundColor: colors.surfaceContainer,
      paddingHorizontal: 12,
      paddingVertical: 4,
      borderRadius: Radii.full,
      gap: 6,
      marginVertical: 4,
      borderWidth: 1,
      borderColor: colors.cardBorder,
    },
    pulseDot: {
      width: 6,
      height: 6,
      borderRadius: 3,
      backgroundColor: colors.primary,
    },
    simulatedBannerText: {
      ...Typography.labelCaps,
      color: colors.onSurfaceVariant,
    },
    summaryCard: {
      backgroundColor: colors.card,
      borderRadius: Radii.lg,
      padding: Spacing.lg,
      alignItems: 'center',
      borderWidth: 1,
      borderColor: colors.cardBorder,
      position: 'relative',
      overflow: 'hidden',
      shadowColor: colors.shadowColor,
      shadowOffset: { width: 0, height: 4 },
      shadowOpacity: isDark ? 0.3 : 0.06,
      shadowRadius: 12,
      elevation: 3,
    },
    ambientGlow: {
      position: 'absolute',
      top: -20,
      right: -20,
      width: 90,
      height: 90,
      borderRadius: 45,
      backgroundColor: colors.primaryContainerBg,
    },
    avatarContainer: {
      position: 'relative',
      width: 64,
      height: 64,
      borderRadius: 32,
      backgroundColor: colors.surfaceContainerHigh,
      alignItems: 'center',
      justifyContent: 'center',
      marginBottom: 8,
    },
    avatarInner: {
      width: 54,
      height: 54,
      borderRadius: 27,
      backgroundColor: colors.surfaceContainer,
      alignItems: 'center',
      justifyContent: 'center',
    },
    avatarInitials: {
      ...Typography.headlineSm,
      color: colors.primary,
      fontWeight: '700',
    },
    verifiedDot: {
      position: 'absolute',
      bottom: -1,
      right: -1,
      width: 20,
      height: 20,
      borderRadius: 10,
      backgroundColor: colors.primary,
      alignItems: 'center',
      justifyContent: 'center',
    },
    verifiedDotIcon: {
      color: colors.onPrimary,
      fontSize: 11,
      fontWeight: '800',
    },
    totalPayableLabel: {
      ...Typography.labelCaps,
      color: colors.textSecondary,
      letterSpacing: 1,
    },
    totalPayableAmount: {
      ...Typography.currencyDisplay,
      color: colors.textPrimary,
      fontWeight: '700',
      marginTop: 2,
      marginBottom: 6,
    },
    totalPayableDecimals: {
      fontSize: 22,
      color: colors.textSecondary,
      fontWeight: '400',
    },
    recipientPill: {
      backgroundColor: colors.surfaceContainer,
      paddingHorizontal: 12,
      paddingVertical: 5,
      borderRadius: Radii.full,
      marginBottom: 8,
    },
    recipientPillText: {
      ...Typography.bodySm,
      color: colors.textSecondary,
    },
    recipientPillBold: {
      color: colors.textPrimary,
      fontWeight: '600',
    },
    recipientPillMuted: {
      color: colors.textMuted,
    },
    noteBox: {
      backgroundColor: colors.surfaceContainerLow,
      borderRadius: Radii.md,
      paddingHorizontal: 14,
      paddingVertical: 8,
      width: '100%',
      alignItems: 'center',
    },
    noteText: {
      ...Typography.bodySm,
      color: colors.textSecondary,
      fontStyle: 'italic',
    },
    breakdownCard: {
      backgroundColor: colors.card,
      borderRadius: Radii.lg,
      padding: Spacing.md,
      borderWidth: 1,
      borderColor: colors.cardBorder,
      gap: 8,
    },
    breakdownHeader: {
      flexDirection: 'row',
      justifyContent: 'space-between',
      alignItems: 'center',
      marginBottom: 4,
    },
    breakdownHeaderLeft: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 6,
    },
    walletIcon: {
      fontSize: 16,
    },
    breakdownTitle: {
      ...Typography.headlineSm,
      color: colors.textPrimary,
    },
    reconciledBadge: {
      backgroundColor: colors.secondaryContainerBg,
      paddingHorizontal: 8,
      paddingVertical: 3,
      borderRadius: Radii.xs,
    },
    reconciledBadgeText: {
      ...Typography.labelCaps,
      color: colors.secondary,
    },
    breakdownRow: {
      flexDirection: 'row',
      justifyContent: 'space-between',
      alignItems: 'center',
      paddingVertical: 3,
    },
    breakdownLabel: {
      ...Typography.bodyMd,
      color: colors.textSecondary,
    },
    breakdownValue: {
      ...Typography.currencyBody,
      color: colors.textPrimary,
    },
    feeGroup: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 6,
    },
    feeStrikethrough: {
      ...Typography.currencyBody,
      color: colors.textMuted,
      textDecorationLine: 'line-through',
    },
    freePill: {
      backgroundColor: colors.primaryContainerBg,
      paddingHorizontal: 8,
      paddingVertical: 2,
      borderRadius: Radii.full,
    },
    freePillText: {
      ...Typography.labelSm,
      color: colors.primary,
      fontWeight: '600',
    },
    divider: {
      height: 1,
      backgroundColor: colors.border,
      marginVertical: 4,
    },
    totalDebitLabel: {
      ...Typography.labelMd,
      color: colors.textPrimary,
    },
    totalDebitValue: {
      ...Typography.currencyLarge,
      color: colors.primaryBright,
      fontWeight: '700',
    },
    ledgerImpactSection: {
      gap: 6,
    },
    accountRightMeta: {
      alignItems: 'flex-end',
    },
    accountNameText: {
      ...Typography.labelSm,
      color: colors.textPrimary,
    },
    accountMaskedText: {
      ...Typography.bodySm,
      color: colors.textMuted,
    },
    balanceAfterBox: {
      flexDirection: 'row',
      justifyContent: 'space-between',
      alignItems: 'center',
      backgroundColor: colors.surfaceContainer,
      paddingHorizontal: 12,
      paddingVertical: 8,
      borderRadius: Radii.md,
      marginTop: 4,
    },
    balanceAfterLeft: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 6,
    },
    trendDownIcon: {
      fontSize: 14,
    },
    balanceAfterLabel: {
      ...Typography.labelSm,
      color: colors.textPrimary,
    },
    balanceAfterValue: {
      ...Typography.currencyBody,
      color: colors.textPrimary,
      fontWeight: '700',
    },
    protocolBox: {
      flexDirection: 'row',
      alignItems: 'flex-start',
      backgroundColor: colors.primaryContainerBg,
      borderRadius: Radii.lg,
      padding: 12,
      gap: 10,
      borderWidth: 1,
      borderColor: colors.border,
    },
    protocolIcon: {
      fontSize: 18,
      marginTop: 2,
    },
    protocolTextGroup: {
      flex: 1,
      gap: 2,
    },
    protocolTitle: {
      ...Typography.labelMd,
      color: colors.primary,
      fontWeight: '700',
    },
    protocolDesc: {
      ...Typography.bodySm,
      color: colors.textSecondary,
      lineHeight: 18,
    },
    errorBox: {
      backgroundColor: colors.errorContainerBg,
      borderWidth: 1,
      borderColor: colors.error,
      borderRadius: Radii.md,
      padding: 10,
    },
    errorText: {
      ...Typography.bodySm,
      color: colors.error,
    },
    actionButtons: {
      gap: 8,
      marginTop: 4,
    },
    confirmButton: {
      backgroundColor: colors.primary,
      borderRadius: Radii.lg,
      paddingVertical: 14,
      alignItems: 'center',
      justifyContent: 'center',
      shadowColor: colors.primary,
      shadowOffset: { width: 0, height: 4 },
      shadowOpacity: 0.3,
      shadowRadius: 10,
      elevation: 4,
    },
    confirmButtonDisabled: {
      opacity: 0.7,
    },
    processingRow: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 8,
    },
    lockIcon: {
      fontSize: 14,
    },
    confirmButtonText: {
      ...Typography.labelMd,
      color: colors.onPrimary,
      fontWeight: '700',
    },
    editButton: {
      backgroundColor: colors.surfaceContainer,
      borderRadius: Radii.lg,
      paddingVertical: 12,
      alignItems: 'center',
      justifyContent: 'center',
      borderWidth: 1,
      borderColor: colors.cardBorder,
    },
    editButtonText: {
      ...Typography.labelMd,
      color: colors.textPrimary,
    },
  });
