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
import { Transaction } from '../store/financialStore';

interface TransactionDetailsScreenProps {
  transaction: Transaction;
  onBack: () => void;
}

export default function TransactionDetailsScreen({
  transaction,
  onBack,
}: TransactionDetailsScreenProps) {
  const insets = useSafeAreaInsets();
  const { colors, isDark } = useTheme();
  const styles = useMemo(() => getStyles(colors, isDark), [colors, isDark]);

  const [toastMsg, setToastMsg] = useState('');

  const rupees = Number.isFinite(transaction.amountPaise)
    ? transaction.amountPaise / 100
    : transaction.amountRupees;
  const formattedAmount = `₹${rupees.toLocaleString('en-IN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
  const amountPrefix = transaction.isTransfer ? '' : transaction.isCredit ? '+' : '-';

  const showToast = (msg: string) => {
    setToastMsg(msg);
    setTimeout(() => setToastMsg(''), 2000);
  };

  return (
    <View style={[styles.screenContainer, { paddingTop: insets.top }]}>
      {/* Header */}
      <View style={styles.header}>
        <TouchableOpacity style={styles.backBtn} onPress={onBack} activeOpacity={0.7}>
          <Text style={styles.backBtnText}>←</Text>
        </TouchableOpacity>
        <Text style={styles.headerTitle}>Transaction Details</Text>
        <View style={styles.headerRightAvatar}>
          <Text style={styles.headerRightGlyph}>👤</Text>
        </View>
      </View>

      <ScrollView
        contentContainerStyle={[styles.scrollContent, { paddingBottom: insets.bottom + 40 }]}
        showsVerticalScrollIndicator={false}
      >
        {/* Top Sandbox Pill */}
        <View style={styles.sandboxPill}>
          <View style={styles.pulseDot} />
          <Text style={styles.sandboxPillText}>
            SIMULATED SANDBOX • NO REAL MONEY TRANSFERRED
          </Text>
        </View>

        {/* Hero Details Card */}
        <View style={styles.heroCard}>
          <View style={styles.heroGlow} />

          <View style={styles.merchantIconWrapper}>
            <View style={styles.merchantIconInner}>
              <Text style={styles.merchantGlyph}>{transaction.iconSymbol}</Text>
            </View>
            <View style={styles.verifiedDot}>
              <Text style={styles.verifiedDotIcon}>✓</Text>
            </View>
          </View>

          <Text style={styles.merchantTitle}>{transaction.title}</Text>
          <Text style={styles.merchantSubtitle}>{transaction.subtitle}</Text>

          <Text
            style={[
              styles.amountDisplay,
              transaction.isTransfer
                ? styles.amountDebit
                : transaction.isCredit
                ? styles.amountCredit
                : styles.amountDebit,
            ]}
          >
            {amountPrefix}{formattedAmount}
          </Text>

          <View style={styles.settlementBadge}>
            <Text style={styles.settlementBadgeText}>
              ✓ Simulated Instant Settlement (Completed)
            </Text>
          </View>

          <Text style={styles.timestampText}>{transaction.fullDate}</Text>
        </View>

        {/* Cash Flow Impact Card */}
        <View style={styles.impactCard}>
          <View style={styles.impactHeader}>
            <View style={styles.impactHeaderLeft}>
              <Text style={styles.walletIcon}>👛</Text>
              <Text style={styles.impactTitle}>Cash Flow Impact</Text>
            </View>
            <Text
              style={[
                styles.impactAmount,
                transaction.isTransfer
                  ? styles.amountDebit
                  : transaction.isCredit
                  ? styles.amountCredit
                  : styles.impactDebit,
              ]}
            >
              {amountPrefix}{formattedAmount}
            </Text>
          </View>

          {/* Account line */}
          <View style={styles.impactRow}>
            <Text style={styles.impactLabel}>AFFECTED SANDBOX LEDGER</Text>
            <View style={styles.accountRow}>
              <Text style={styles.accountName}>{transaction.accountName}</Text>
              <View style={styles.accountBadge}>
                <Text style={styles.accountBadgeText}>{transaction.accountMasked}</Text>
              </View>
            </View>
          </View>

          {/* Category Buffer Bar if available */}
          {transaction.categoryBufferRemaining ? (
            <View style={styles.budgetSection}>
              <View style={styles.budgetHeader}>
                <Text style={styles.budgetLabel}>CATEGORY MONTHLY BUFFER</Text>
                <Text style={styles.budgetBuffer}>{transaction.categoryBufferRemaining}</Text>
              </View>
              <View style={styles.budgetTrack}>
                <View style={[styles.budgetFill, { width: '65%' }]} />
              </View>
              <View style={styles.budgetFoot}>
                <Text style={styles.budgetFootText}>Healthy allocation</Text>
                <Text style={styles.budgetFootMuted}>65% capacity remaining</Text>
              </View>
            </View>
          ) : null}
        </View>

        {/* FinAI Smart Guard Callout */}
        <View style={styles.aiGuardCallout}>
          <View style={styles.aiGuardIconCircle}>
            <Text style={styles.aiGuardSparkle}>✨</Text>
          </View>
          <View style={styles.aiGuardMeta}>
            <View style={styles.aiGuardTop}>
              <Text style={styles.aiGuardTitle}>FinAI Transaction Audit</Text>
              <View style={styles.optimizedBadge}>
                <Text style={styles.optimizedText}>AUDITED</Text>
              </View>
            </View>
            <Text style={styles.aiGuardBody}>
              {transaction.badge === 'UPI_RECEIPT'
                ? 'Incoming simulated P2P payment credited to your account. Sender private notes and source account details are omitted.'
                : transaction.isTransfer
                ? 'Internal ledger movement recorded between your FinSight sandbox accounts.'
                : transaction.isCredit
                ? 'Incoming credit posted to your FinSight sandbox ledger.'
                : 'Expense verified under normal patterns. No duplicate mandates or micro-charge anomalies found in the ledger.'}
            </Text>
          </View>
        </View>

        {/* Technical Ledger Audit Table Card */}
        <View style={styles.infoTableCard}>
          <Text style={styles.infoTableTitle}>TECHNICAL LEDGER AUDIT</Text>

          <View style={styles.tableRow}>
            <Text style={styles.tableLabel}>Reference ID</Text>
            <TouchableOpacity
              style={styles.copyBtn}
              onPress={() => showToast('Reference ID copied to clipboard')}
              activeOpacity={0.7}
            >
              <Text style={styles.refText}>{transaction.refId}</Text>
              <Text style={styles.copyGlyph}>📋</Text>
            </TouchableOpacity>
          </View>

          <View style={styles.tableRow}>
            <Text style={styles.tableLabel}>Transaction Type</Text>
            <Text style={styles.tableValue}>{transaction.badge}</Text>
          </View>

          <View style={styles.tableRow}>
            <Text style={styles.tableLabel}>Category</Text>
            <Text style={styles.tableValue}>{transaction.category}</Text>
          </View>

          <View style={styles.tableRow}>
            <Text style={styles.tableLabel}>Settlement Protocol</Text>
            <Text style={styles.tableValue}>Simulated Local Ledger Engine</Text>
          </View>

          <View style={[styles.tableRow, styles.tableRowLast]}>
            <Text style={styles.tableLabel}>Status</Text>
            <View style={styles.statusPill}>
              <View style={styles.statusDot} />
              <Text style={styles.statusText}>Settled Successfully</Text>
            </View>
          </View>
        </View>

        {toastMsg ? (
          <View style={styles.toast}>
            <Text style={styles.toastText}>✓ {toastMsg}</Text>
          </View>
        ) : null}

        {/* Actions */}
        <View style={styles.actionButtons}>
          <TouchableOpacity
            style={styles.shareBtn}
            onPress={() => showToast('Simulated voucher ready to export')}
            activeOpacity={0.8}
          >
            <Text style={styles.shareBtnText}>📄 Export Simulated Receipt</Text>
          </TouchableOpacity>

          <TouchableOpacity style={styles.closeBtn} onPress={onBack} activeOpacity={0.7}>
            <Text style={styles.closeBtnText}>Back to History</Text>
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
    backBtn: {
      width: 36,
      height: 36,
      borderRadius: 18,
      alignItems: 'center',
      justifyContent: 'center',
    },
    backBtnText: {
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
    sandboxPillText: {
      ...Typography.labelCaps,
      fontSize: 9,
      color: colors.onSurfaceVariant,
    },
    heroCard: {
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
      shadowRadius: 10,
      elevation: 2,
    },
    heroGlow: {
      position: 'absolute',
      top: -20,
      right: -20,
      width: 80,
      height: 80,
      borderRadius: 40,
      backgroundColor: colors.primaryContainerBg,
    },
    merchantIconWrapper: {
      position: 'relative',
      width: 64,
      height: 64,
      borderRadius: 32,
      backgroundColor: colors.surfaceContainerHigh,
      alignItems: 'center',
      justifyContent: 'center',
      marginBottom: 8,
    },
    merchantIconInner: {
      width: 52,
      height: 52,
      borderRadius: 26,
      backgroundColor: colors.surfaceContainer,
      alignItems: 'center',
      justifyContent: 'center',
    },
    merchantGlyph: {
      fontSize: 24,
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
    merchantTitle: {
      ...Typography.headlineSm,
      color: colors.textPrimary,
      fontWeight: '700',
    },
    merchantSubtitle: {
      ...Typography.bodySm,
      color: colors.textSecondary,
      marginTop: 2,
    },
    amountDisplay: {
      ...Typography.currencyDisplay,
      fontWeight: '700',
      marginVertical: 8,
    },
    amountCredit: {
      color: colors.primaryBright,
    },
    amountDebit: {
      color: colors.textPrimary,
    },
    settlementBadge: {
      backgroundColor: colors.primaryContainerBg,
      paddingHorizontal: 12,
      paddingVertical: 4,
      borderRadius: Radii.full,
      marginBottom: 6,
    },
    settlementBadgeText: {
      ...Typography.labelSm,
      color: colors.primary,
      fontWeight: '600',
    },
    timestampText: {
      ...Typography.bodySm,
      color: colors.textMuted,
    },
    impactCard: {
      backgroundColor: colors.card,
      borderRadius: Radii.lg,
      padding: Spacing.md,
      gap: 10,
      borderWidth: 1,
      borderColor: colors.cardBorder,
    },
    impactHeader: {
      flexDirection: 'row',
      justifyContent: 'space-between',
      alignItems: 'center',
      borderBottomWidth: 1,
      borderBottomColor: colors.border,
      paddingBottom: 8,
    },
    impactHeaderLeft: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 6,
    },
    walletIcon: {
      fontSize: 16,
    },
    impactTitle: {
      ...Typography.headlineSm,
      color: colors.textPrimary,
    },
    impactAmount: {
      ...Typography.currencyBody,
      fontWeight: '700',
    },
    impactDebit: {
      color: colors.error,
    },
    impactRow: {
      gap: 4,
    },
    impactLabel: {
      ...Typography.labelCaps,
      color: colors.textMuted,
    },
    accountRow: {
      flexDirection: 'row',
      alignItems: 'center',
      justifyContent: 'space-between',
    },
    accountName: {
      ...Typography.bodyMd,
      color: colors.textPrimary,
      fontWeight: '500',
    },
    accountBadge: {
      backgroundColor: colors.surfaceContainer,
      paddingHorizontal: 8,
      paddingVertical: 2,
      borderRadius: Radii.xs,
    },
    accountBadgeText: {
      ...Typography.labelSm,
      color: colors.textSecondary,
    },
    budgetSection: {
      backgroundColor: colors.surfaceContainer,
      borderRadius: Radii.md,
      padding: 10,
      gap: 6,
    },
    budgetHeader: {
      flexDirection: 'row',
      justifyContent: 'space-between',
      alignItems: 'center',
    },
    budgetLabel: {
      ...Typography.labelCaps,
      color: colors.textMuted,
    },
    budgetBuffer: {
      ...Typography.labelSm,
      color: colors.primary,
      fontWeight: '600',
    },
    budgetTrack: {
      height: 6,
      borderRadius: Radii.full,
      backgroundColor: colors.surfaceContainerHigh,
      overflow: 'hidden',
    },
    budgetFill: {
      height: '100%',
      backgroundColor: colors.primary,
      borderRadius: Radii.full,
    },
    budgetFoot: {
      flexDirection: 'row',
      justifyContent: 'space-between',
    },
    budgetFootText: {
      ...Typography.bodySm,
      color: colors.textSecondary,
    },
    budgetFootMuted: {
      ...Typography.bodySm,
      color: colors.textMuted,
    },
    aiGuardCallout: {
      flexDirection: 'row',
      backgroundColor: colors.card,
      borderRadius: Radii.lg,
      padding: Spacing.md,
      gap: 10,
      borderWidth: 1,
      borderColor: isDark ? 'rgba(129, 140, 248, 0.25)' : 'rgba(99, 102, 241, 0.2)',
    },
    aiGuardIconCircle: {
      width: 32,
      height: 32,
      borderRadius: 16,
      backgroundColor: colors.secondaryContainerBg,
      alignItems: 'center',
      justifyContent: 'center',
      marginTop: 2,
    },
    aiGuardSparkle: {
      fontSize: 16,
    },
    aiGuardMeta: {
      flex: 1,
      gap: 4,
    },
    aiGuardTop: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 8,
    },
    aiGuardTitle: {
      ...Typography.labelMd,
      color: colors.accentLavender,
      fontWeight: '700',
    },
    optimizedBadge: {
      backgroundColor: colors.secondaryContainerBg,
      paddingHorizontal: 6,
      paddingVertical: 2,
      borderRadius: 4,
    },
    optimizedText: {
      ...Typography.labelCaps,
      color: colors.accentLavender,
    },
    aiGuardBody: {
      ...Typography.bodySm,
      color: colors.textSecondary,
      lineHeight: 18,
    },
    infoTableCard: {
      backgroundColor: colors.card,
      borderRadius: Radii.lg,
      padding: Spacing.md,
      borderWidth: 1,
      borderColor: colors.cardBorder,
      gap: 8,
    },
    infoTableTitle: {
      ...Typography.labelCaps,
      color: colors.textSecondary,
      marginBottom: 4,
    },
    tableRow: {
      flexDirection: 'row',
      justifyContent: 'space-between',
      alignItems: 'center',
      paddingVertical: 4,
      borderBottomWidth: 1,
      borderBottomColor: colors.border,
    },
    tableRowLast: {
      borderBottomWidth: 0,
    },
    tableLabel: {
      ...Typography.bodySm,
      color: colors.textSecondary,
    },
    tableValue: {
      ...Typography.labelMd,
      color: colors.textPrimary,
    },
    copyBtn: {
      flexDirection: 'row',
      alignItems: 'center',
      backgroundColor: colors.surfaceContainer,
      paddingHorizontal: 8,
      paddingVertical: 3,
      borderRadius: Radii.xs,
      gap: 4,
    },
    refText: {
      ...Typography.labelSm,
      color: colors.textPrimary,
    },
    copyGlyph: {
      fontSize: 11,
    },
    statusPill: {
      flexDirection: 'row',
      alignItems: 'center',
      backgroundColor: colors.primaryContainerBg,
      paddingHorizontal: 8,
      paddingVertical: 3,
      borderRadius: Radii.full,
      gap: 5,
    },
    statusDot: {
      width: 6,
      height: 6,
      borderRadius: 3,
      backgroundColor: colors.primary,
    },
    statusText: {
      ...Typography.labelSm,
      color: colors.primary,
      fontWeight: '600',
    },
    toast: {
      alignSelf: 'center',
      backgroundColor: colors.surfaceContainerHighest,
      paddingHorizontal: 16,
      paddingVertical: 8,
      borderRadius: Radii.full,
    },
    toastText: {
      ...Typography.labelSm,
      color: colors.textPrimary,
    },
    actionButtons: {
      gap: 8,
      marginTop: 4,
    },
    shareBtn: {
      backgroundColor: colors.surfaceContainer,
      borderRadius: Radii.lg,
      paddingVertical: 12,
      alignItems: 'center',
      justifyContent: 'center',
      borderWidth: 1,
      borderColor: colors.cardBorder,
    },
    shareBtnText: {
      ...Typography.labelMd,
      color: colors.textPrimary,
      fontWeight: '600',
    },
    closeBtn: {
      paddingVertical: 10,
      alignItems: 'center',
    },
    closeBtnText: {
      ...Typography.labelMd,
      color: colors.textSecondary,
    },
  });
