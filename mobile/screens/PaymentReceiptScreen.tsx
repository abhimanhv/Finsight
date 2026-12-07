import React, { useMemo, useState } from 'react';
import {
  ScrollView,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Radii, Spacing, Typography, useTheme, ThemeColors } from '../theme';
import { BankAccount, Payee } from './PaymentsHubScreen';

interface PaymentReceiptScreenProps {
  receiptData: {
    recipient: Payee;
    amount: number;
    note: string;
    account: BankAccount;
    referenceId: string;
    timestamp: string;
    reconciledBalance: number;
  };
  onReturnToHome: () => void;
  onMakeAnotherPayment: () => void;
}

export default function PaymentReceiptScreen({
  receiptData,
  onReturnToHome,
  onMakeAnotherPayment,
}: PaymentReceiptScreenProps) {
  const insets = useSafeAreaInsets();
  const { colors, isDark } = useTheme();
  const styles = useMemo(() => getStyles(colors, isDark), [colors, isDark]);

  const { recipient, amount, note, account, referenceId, timestamp, reconciledBalance } = receiptData;

  const [copiedToast, setCopiedToast] = useState(false);
  const [sharedToast, setSharedToast] = useState(false);

  const handleCopyRef = () => {
    setCopiedToast(true);
    setTimeout(() => setCopiedToast(false), 2000);
  };

  const handleShare = () => {
    setSharedToast(true);
    setTimeout(() => setSharedToast(false), 2500);
  };

  return (
    <View style={[styles.screenContainer, { paddingTop: insets.top }]}>
      {/* Header */}
      <View style={styles.header}>
        <TouchableOpacity style={styles.backButton} onPress={onReturnToHome} activeOpacity={0.7}>
          <Text style={styles.backButtonText}>←</Text>
        </TouchableOpacity>
        <Text style={styles.headerTitle}>Payment Receipt</Text>
        <View style={styles.headerRightAvatar}>
          <Text style={styles.headerRightGlyph}>👤</Text>
        </View>
      </View>

      <ScrollView
        contentContainerStyle={[styles.scrollContent, { paddingBottom: insets.bottom + 40 }]}
        showsVerticalScrollIndicator={false}
      >
        {/* Top Sandbox Badge */}
        <View style={styles.sandboxPill}>
          <View style={styles.pulseDot} />
          <Text style={styles.sandboxPillText}>
            SIMULATED SANDBOX RECEIPT • DEMO RECORD
          </Text>
        </View>

        {/* Success Hero Section */}
        <View style={styles.heroSection}>
          <View style={styles.checkCircleGlow} />
          <View style={styles.checkCircle}>
            <Text style={styles.checkIconText}>✓</Text>
          </View>

          <Text style={styles.heroSuccessTitle}>Simulated Payment Successful</Text>
          <Text style={styles.heroAmount}>₹{amount.toLocaleString('en-IN')}.00</Text>

          <Text style={styles.heroRecipientSub}>
            Transferred to <Text style={styles.heroRecipientBold}>{recipient.name}</Text> • Instant Settlement
          </Text>

          <View style={styles.timestampRow}>
            <Text style={styles.clockIcon}>🕒</Text>
            <Text style={styles.timestampText}>{timestamp}</Text>
          </View>
        </View>

        {/* Transaction Voucher Card */}
        <View style={styles.voucherCard}>
          <View style={styles.voucherHeader}>
            <View style={styles.voucherHeaderLeft}>
              <Text style={styles.voucherIcon}>📄</Text>
              <Text style={styles.voucherTitle}>Transaction Voucher</Text>
            </View>
            <View style={styles.verifiedBadge}>
              <Text style={styles.verifiedBadgeText}>SETTLED</Text>
            </View>
          </View>

          <View style={styles.voucherList}>
            {/* Reference ID Row */}
            <View style={styles.voucherRow}>
              <Text style={styles.voucherLabel}>Reference No.</Text>
              <TouchableOpacity style={styles.copyRefBtn} onPress={handleCopyRef} activeOpacity={0.7}>
                <Text style={styles.refIdText}>{referenceId}</Text>
                <Text style={styles.copyIcon}>📋</Text>
              </TouchableOpacity>
            </View>

            {/* Recipient VPA */}
            <View style={styles.voucherRow}>
              <Text style={styles.voucherLabel}>Paid To (VPA)</Text>
              <View style={styles.recipientBadgeGroup}>
                <View style={styles.smallAvatar}>
                  <Text style={styles.smallAvatarText}>{recipient.initials}</Text>
                </View>
                <Text style={styles.voucherValue}>{recipient.handle}</Text>
              </View>
            </View>

            {/* Debited Account */}
            <View style={styles.voucherRow}>
              <Text style={styles.voucherLabel}>Debited Account</Text>
              <View style={styles.debitedFromMeta}>
                <Text style={styles.voucherValue}>{account.name}</Text>
                <Text style={styles.voucherSubMuted}>{account.masked_number || account.masked || ''}</Text>
              </View>
            </View>

            {/* Purpose Note */}
            {note ? (
              <View style={styles.voucherRow}>
                <Text style={styles.voucherLabel}>Purpose Note</Text>
                <Text style={styles.voucherValue}>{note}</Text>
              </View>
            ) : null}

            {/* Reconciled Balance */}
            <View style={styles.voucherRow}>
              <Text style={styles.voucherLabel}>Ledger Balance Left</Text>
              <Text style={styles.reconciledBalanceValue}>
                ₹{reconciledBalance.toLocaleString('en-IN')}.00
              </Text>
            </View>

            {/* Verification Status */}
            <View style={[styles.voucherRow, styles.voucherRowLast]}>
              <Text style={styles.voucherLabel}>Internal Status</Text>
              <View style={styles.executionStatusPill}>
                <View style={styles.statusDot} />
                <Text style={styles.executionStatusText}>P2P Simulation Confirmed</Text>
              </View>
            </View>
          </View>
        </View>

        {/* AI Financial Health Impact Card */}
        <View style={styles.aiLedgerCard}>
          <View style={styles.aiLedgerHeader}>
            <View style={styles.aiLedgerIcon}>
              <Text style={styles.aiLedgerSparkle}>✨</Text>
            </View>
            <Text style={styles.aiLedgerTitle}>FinAI Ledger Sync</Text>
          </View>

          <Text style={styles.aiLedgerBody}>
            This <Text style={styles.boldWhite}>₹{amount.toLocaleString('en-IN')}</Text> transfer was logged under discretionary expenses. Your remaining liquid balance is <Text style={styles.boldEmerald}>₹{reconciledBalance.toLocaleString('en-IN')}</Text>. Next automated mandate remains fully shielded.
          </Text>

          <View style={styles.aiProgressTrack}>
            <View style={styles.aiProgressFill} />
          </View>
          <View style={styles.aiProgressLabels}>
            <Text style={styles.aiProgressCaps}>MONTHLY DISCRETIONARY CAP</Text>
            <Text style={styles.aiProgressCaps}>64% UTILIZED</Text>
          </View>
        </View>

        {/* Toasts */}
        {copiedToast && (
          <View style={styles.toast}>
            <Text style={styles.toastText}>✓ Reference ID copied to clipboard</Text>
          </View>
        )}
        {sharedToast && (
          <View style={styles.toast}>
            <Text style={styles.toastText}>📤 Receipt concept ready to share</Text>
          </View>
        )}

        {/* Actions */}
        <View style={styles.actionsContainer}>
          <TouchableOpacity
            style={styles.returnHomeBtn}
            onPress={onReturnToHome}
            activeOpacity={0.85}
          >
            <Text style={styles.returnHomeBtnText}>Return to Home Dashboard</Text>
          </TouchableOpacity>

          <TouchableOpacity
            style={styles.anotherPaymentBtn}
            onPress={onMakeAnotherPayment}
            activeOpacity={0.8}
          >
            <Text style={styles.anotherPaymentBtnText}>Make Another Simulated Payment</Text>
          </TouchableOpacity>

          <TouchableOpacity
            style={styles.shareBtn}
            onPress={handleShare}
            activeOpacity={0.7}
          >
            <Text style={styles.shareBtnText}>🔗 Share Receipt Concept</Text>
          </TouchableOpacity>
        </View>

        {/* Disclaimer Footer */}
        <View style={styles.footerDisclaimer}>
          <Text style={styles.footerDisclaimerText}>
            This transaction was simulated in the FinSight sandbox demonstration environment. No fiat funds, real bank accounts, or banking networks were involved.
          </Text>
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
    sandboxPill: {
      flexDirection: 'row',
      alignItems: 'center',
      alignSelf: 'center',
      backgroundColor: colors.surfaceContainer,
      paddingHorizontal: 12,
      paddingVertical: 5,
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
    sandboxPillText: {
      ...Typography.labelCaps,
      color: colors.onSurfaceVariant,
    },
    heroSection: {
      alignItems: 'center',
      paddingVertical: Spacing.md,
      position: 'relative',
    },
    checkCircleGlow: {
      position: 'absolute',
      top: 10,
      width: 90,
      height: 90,
      borderRadius: 45,
      backgroundColor: colors.primaryContainerBg,
    },
    checkCircle: {
      width: 64,
      height: 64,
      borderRadius: 32,
      backgroundColor: colors.primary,
      alignItems: 'center',
      justifyContent: 'center',
      shadowColor: colors.primary,
      shadowOffset: { width: 0, height: 6 },
      shadowOpacity: 0.4,
      shadowRadius: 12,
      elevation: 8,
      marginBottom: 10,
    },
    checkIconText: {
      color: colors.onPrimary,
      fontSize: 32,
      fontWeight: '900',
    },
    heroSuccessTitle: {
      ...Typography.headlineSm,
      color: colors.textPrimary,
      fontWeight: '700',
    },
    heroAmount: {
      ...Typography.currencyDisplay,
      color: colors.primaryBright,
      fontWeight: '700',
      marginTop: 4,
    },
    heroRecipientSub: {
      ...Typography.bodyMd,
      color: colors.textSecondary,
      marginTop: 4,
    },
    heroRecipientBold: {
      color: colors.textPrimary,
      fontWeight: '600',
    },
    timestampRow: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 6,
      marginTop: 6,
    },
    clockIcon: {
      fontSize: 12,
    },
    timestampText: {
      ...Typography.bodySm,
      color: colors.textMuted,
    },
    voucherCard: {
      backgroundColor: colors.card,
      borderRadius: Radii.lg,
      padding: Spacing.md,
      borderWidth: 1,
      borderColor: colors.cardBorder,
      gap: 10,
      shadowColor: colors.shadowColor,
      shadowOffset: { width: 0, height: 4 },
      shadowOpacity: isDark ? 0.3 : 0.06,
      shadowRadius: 10,
      elevation: 2,
    },
    voucherHeader: {
      flexDirection: 'row',
      justifyContent: 'space-between',
      alignItems: 'center',
      borderBottomWidth: 1,
      borderBottomColor: colors.border,
      paddingBottom: 8,
    },
    voucherHeaderLeft: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 6,
    },
    voucherIcon: {
      fontSize: 16,
    },
    voucherTitle: {
      ...Typography.headlineSm,
      color: colors.textPrimary,
    },
    verifiedBadge: {
      backgroundColor: colors.primaryContainerBg,
      paddingHorizontal: 8,
      paddingVertical: 3,
      borderRadius: Radii.xs,
    },
    verifiedBadgeText: {
      ...Typography.labelCaps,
      color: colors.primary,
      fontWeight: '700',
    },
    voucherList: {
      gap: 10,
    },
    voucherRow: {
      flexDirection: 'row',
      justifyContent: 'space-between',
      alignItems: 'center',
    },
    voucherRowLast: {
      paddingTop: 4,
    },
    voucherLabel: {
      ...Typography.bodySm,
      color: colors.textSecondary,
    },
    voucherValue: {
      ...Typography.labelMd,
      color: colors.textPrimary,
    },
    copyRefBtn: {
      flexDirection: 'row',
      alignItems: 'center',
      backgroundColor: colors.surfaceContainer,
      paddingHorizontal: 8,
      paddingVertical: 4,
      borderRadius: Radii.xs,
      gap: 6,
    },
    refIdText: {
      ...Typography.labelSm,
      color: colors.textPrimary,
    },
    copyIcon: {
      fontSize: 12,
    },
    recipientBadgeGroup: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 6,
    },
    smallAvatar: {
      width: 20,
      height: 20,
      borderRadius: 10,
      backgroundColor: colors.secondaryContainerBg,
      alignItems: 'center',
      justifyContent: 'center',
    },
    smallAvatarText: {
      ...Typography.labelCaps,
      fontSize: 8,
      color: colors.accentLavender,
      fontWeight: '700',
    },
    debitedFromMeta: {
      alignItems: 'flex-end',
    },
    voucherSubMuted: {
      ...Typography.bodySm,
      color: colors.textMuted,
    },
    reconciledBalanceValue: {
      ...Typography.currencyBody,
      color: colors.primary,
      fontWeight: '700',
    },
    executionStatusPill: {
      flexDirection: 'row',
      alignItems: 'center',
      backgroundColor: colors.primaryContainerBg,
      paddingHorizontal: 8,
      paddingVertical: 3,
      borderRadius: Radii.full,
      gap: 6,
    },
    statusDot: {
      width: 6,
      height: 6,
      borderRadius: 3,
      backgroundColor: colors.primary,
    },
    executionStatusText: {
      ...Typography.labelSm,
      color: colors.primary,
      fontWeight: '600',
    },
    aiLedgerCard: {
      backgroundColor: colors.card,
      borderRadius: Radii.lg,
      padding: Spacing.md,
      gap: 8,
      borderWidth: 1,
      borderColor: isDark ? 'rgba(129, 140, 248, 0.25)' : 'rgba(99, 102, 241, 0.2)',
    },
    aiLedgerHeader: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 6,
    },
    aiLedgerIcon: {
      width: 24,
      height: 24,
      borderRadius: 12,
      backgroundColor: colors.secondaryContainerBg,
      alignItems: 'center',
      justifyContent: 'center',
    },
    aiLedgerSparkle: {
      fontSize: 12,
    },
    aiLedgerTitle: {
      ...Typography.labelMd,
      color: colors.accentLavender,
      fontWeight: '700',
    },
    aiLedgerBody: {
      ...Typography.bodySm,
      color: colors.textPrimary,
      lineHeight: 18,
    },
    boldWhite: {
      fontWeight: '700',
      color: colors.textPrimary,
    },
    boldEmerald: {
      fontWeight: '700',
      color: colors.primary,
    },
    aiProgressTrack: {
      height: 6,
      borderRadius: Radii.full,
      backgroundColor: colors.surfaceContainerHigh,
      overflow: 'hidden',
      marginTop: 4,
    },
    aiProgressFill: {
      width: '64%',
      height: '100%',
      backgroundColor: colors.accentLavender,
      borderRadius: Radii.full,
    },
    aiProgressLabels: {
      flexDirection: 'row',
      justifyContent: 'space-between',
    },
    aiProgressCaps: {
      ...Typography.labelCaps,
      color: colors.textMuted,
    },
    toast: {
      alignSelf: 'center',
      backgroundColor: colors.surfaceContainerHighest,
      paddingHorizontal: 16,
      paddingVertical: 8,
      borderRadius: Radii.full,
      shadowColor: colors.shadowColor,
      shadowOffset: { width: 0, height: 4 },
      shadowOpacity: 0.3,
      shadowRadius: 8,
      elevation: 6,
    },
    toastText: {
      ...Typography.labelSm,
      color: colors.textPrimary,
      fontWeight: '600',
    },
    actionsContainer: {
      gap: 8,
      marginTop: 6,
    },
    returnHomeBtn: {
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
    returnHomeBtnText: {
      ...Typography.labelMd,
      color: colors.onPrimary,
      fontWeight: '700',
    },
    anotherPaymentBtn: {
      backgroundColor: colors.surfaceContainer,
      borderRadius: Radii.lg,
      paddingVertical: 12,
      alignItems: 'center',
      justifyContent: 'center',
      borderWidth: 1,
      borderColor: colors.cardBorder,
    },
    anotherPaymentBtnText: {
      ...Typography.labelMd,
      color: colors.textPrimary,
      fontWeight: '600',
    },
    shareBtn: {
      paddingVertical: 8,
      alignItems: 'center',
      justifyContent: 'center',
    },
    shareBtnText: {
      ...Typography.bodySm,
      color: colors.textSecondary,
    },
    footerDisclaimer: {
      paddingHorizontal: Spacing.sm,
      paddingVertical: 8,
    },
    footerDisclaimerText: {
      ...Typography.bodySm,
      color: colors.textMuted,
      textAlign: 'center',
      lineHeight: 16,
    },
  });
