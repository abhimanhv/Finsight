import React, { useMemo } from 'react';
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

interface RecipientConfirmationScreenProps {
  paymentData: {
    recipient: Payee;
    amount: number;
    note: string;
    account: BankAccount;
  };
  onProceedToReview: () => void;
  onCancel: () => void;
}

export default function RecipientConfirmationScreen({
  paymentData,
  onProceedToReview,
  onCancel,
}: RecipientConfirmationScreenProps) {
  const insets = useSafeAreaInsets();
  const { colors, isDark } = useTheme();
  const styles = useMemo(() => getStyles(colors, isDark), [colors, isDark]);
  const { recipient, amount, note, account } = paymentData;

  return (
    <View style={[styles.screenContainer, { paddingTop: insets.top }]}>
      {/* Header */}
      <View style={styles.header}>
        <TouchableOpacity style={styles.backButton} onPress={onCancel} activeOpacity={0.7}>
          <Text style={styles.backButtonText}>←</Text>
        </TouchableOpacity>
        <Text style={styles.headerTitle}>Recipient Confirmation</Text>
        <View style={styles.headerRightAvatar}>
          <Text style={styles.headerRightGlyph}>👤</Text>
        </View>
      </View>

      <ScrollView
        contentContainerStyle={[styles.scrollContent, { paddingBottom: insets.bottom + 40 }]}
        showsVerticalScrollIndicator={false}
      >
        {/* Top Simulated Environmental Pill */}
        <View style={styles.simulatedPill}>
          <View style={styles.pulseDot} />
          <Text style={styles.simulatedPillText}>
            SIMULATED PAYMENT WORKFLOW • NO REAL FUNDS MOVED
          </Text>
        </View>

        {/* Hero Recipient Identity Card */}
        <View style={styles.heroRecipientCard}>
          <View style={styles.avatarGlow} />
          <View style={styles.avatarWrapper}>
            <View style={styles.avatarInner}>
              <Text style={styles.avatarInitials}>{recipient.initials}</Text>
            </View>
            <View style={styles.verifiedShield}>
              <Text style={styles.verifiedShieldIcon}>✓</Text>
            </View>
          </View>

          <Text style={styles.recipientName}>{recipient.name}</Text>
          <View style={styles.vpaRow}>
            <Text style={styles.vpaHandle}>{recipient.handle}</Text>
            <View style={styles.copyPill}>
              <Text style={styles.copyPillIcon}>📋</Text>
            </View>
          </View>

          <View style={styles.syncBadge}>
            <Text style={styles.syncBadgeText}>👥 Frequent Payee • Contacts Sync</Text>
          </View>

          <Text style={styles.sandboxDisclaimer}>
            Simulated sandbox recipient profile. Identity presented for demonstration purposes only.
          </Text>
        </View>

        {/* Transfer Amount Card */}
        <View style={styles.amountCard}>
          <View style={styles.amountHeaderRow}>
            <Text style={styles.amountLabel}>TRANSFER AMOUNT</Text>
            <View style={styles.zeroFeeBadge}>
              <Text style={styles.zeroFeeText}>🔒 Instant Zero-Fee</Text>
            </View>
          </View>

          <Text style={styles.amountValue}>
            ₹{amount.toLocaleString('en-IN')}
            <Text style={styles.amountDecimals}>.00</Text>
          </Text>

          {/* Purpose Note */}
          <View style={styles.noteChip}>
            <Text style={styles.noteChipIcon}>📝</Text>
            <Text style={styles.noteChipText} numberOfLines={1}>
              {note}
            </Text>
          </View>
        </View>

        {/* FinAI Contextual Spend Guard Micro-Card */}
        <View style={styles.aiGuardCard}>
          <View style={styles.aiGuardHeader}>
            <View style={styles.aiGuardIcon}>
              <Text style={styles.aiGuardSparkle}>✨</Text>
            </View>
            <View style={styles.aiGuardTitleRow}>
              <Text style={styles.aiGuardTitle}>FinAI Safety Check</Text>
              <View style={styles.passedPill}>
                <Text style={styles.passedText}>PASSED</Text>
              </View>
            </View>
          </View>

          <Text style={styles.aiGuardBody}>
            This <Text style={styles.aiGuardHighlight}>₹{amount.toLocaleString('en-IN')}</Text> transfer fits comfortably within your monthly dining buffer (<Text style={styles.aiGuardPrimary}>₹4,240 remaining</Text>). No budget anomalies detected.
          </Text>
        </View>

        {/* Routing Audit Details Card */}
        <View style={styles.auditCard}>
          <Text style={styles.auditCardTitle}>TRANSACTION ROUTING AUDIT</Text>

          <View style={styles.auditRow}>
            <Text style={styles.auditLabel}>Recipient Legal Name</Text>
            <Text style={styles.auditValue}>{recipient.name}</Text>
          </View>

          <View style={styles.auditRow}>
            <Text style={styles.auditLabel}>UPI VPA Handle</Text>
            <Text style={styles.auditValue}>{recipient.handle}</Text>
          </View>

          <View style={styles.auditRow}>
            <Text style={styles.auditLabel}>Banking Routing Node</Text>
            <View style={styles.nodeValueRow}>
              <View style={styles.nodeDot} />
              <Text style={styles.auditValue}>{recipient.bankNode}</Text>
            </View>
          </View>

          <View style={styles.auditRow}>
            <Text style={styles.auditLabel}>Transfer Protocol</Text>
            <Text style={[styles.auditValue, { color: colors.secondary }]}>P2P Sandbox Transfer</Text>
          </View>

          <View style={[styles.auditRow, styles.auditRowLast]}>
            <Text style={styles.auditLabel}>Debiting Source</Text>
            <Text style={styles.auditValue}>
              {account.name} ({account.masked})
            </Text>
          </View>
        </View>

        {/* Actions */}
        <View style={styles.actionsContainer}>
          <TouchableOpacity
            style={styles.continueButton}
            onPress={onProceedToReview}
            activeOpacity={0.85}
          >
            <Text style={styles.continueButtonText}>Continue to Payment Review →</Text>
          </TouchableOpacity>

          <TouchableOpacity style={styles.cancelButton} onPress={onCancel} activeOpacity={0.7}>
            <Text style={styles.cancelButtonText}>Cancel Transfer</Text>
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
    simulatedPill: {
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
    simulatedPillText: {
      ...Typography.labelCaps,
      color: colors.onSurfaceVariant,
    },
    heroRecipientCard: {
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
    avatarGlow: {
      position: 'absolute',
      top: -20,
      right: -20,
      width: 80,
      height: 80,
      borderRadius: 40,
      backgroundColor: colors.primaryContainerBg,
    },
    avatarWrapper: {
      position: 'relative',
      width: 72,
      height: 72,
      borderRadius: 36,
      backgroundColor: colors.surfaceContainerHigh,
      alignItems: 'center',
      justifyContent: 'center',
      marginBottom: 10,
    },
    avatarInner: {
      width: 60,
      height: 60,
      borderRadius: 30,
      backgroundColor: colors.surfaceContainer,
      alignItems: 'center',
      justifyContent: 'center',
    },
    avatarInitials: {
      ...Typography.headlineMd,
      color: colors.primary,
      fontWeight: '700',
    },
    verifiedShield: {
      position: 'absolute',
      bottom: 0,
      right: 0,
      width: 22,
      height: 22,
      borderRadius: 11,
      backgroundColor: colors.primary,
      alignItems: 'center',
      justifyContent: 'center',
    },
    verifiedShieldIcon: {
      color: colors.onPrimary,
      fontSize: 12,
      fontWeight: '800',
    },
    recipientName: {
      ...Typography.headlineMd,
      color: colors.textPrimary,
      fontWeight: '700',
    },
    vpaRow: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 6,
      marginTop: 2,
      marginBottom: 8,
    },
    vpaHandle: {
      ...Typography.bodyMd,
      color: colors.textSecondary,
    },
    copyPill: {
      backgroundColor: colors.surfaceContainerHigh,
      padding: 3,
      borderRadius: 4,
    },
    copyPillIcon: {
      fontSize: 11,
    },
    syncBadge: {
      backgroundColor: colors.surfaceContainer,
      paddingHorizontal: 12,
      paddingVertical: 4,
      borderRadius: Radii.full,
      marginBottom: 10,
    },
    syncBadgeText: {
      ...Typography.labelSm,
      color: colors.onSurfaceVariant,
    },
    sandboxDisclaimer: {
      ...Typography.bodySm,
      color: colors.textMuted,
      textAlign: 'center',
      maxWidth: 280,
    },
    amountCard: {
      backgroundColor: colors.card,
      borderRadius: Radii.lg,
      padding: Spacing.md,
      borderWidth: 1,
      borderColor: colors.cardBorder,
    },
    amountHeaderRow: {
      flexDirection: 'row',
      justifyContent: 'space-between',
      alignItems: 'center',
    },
    amountLabel: {
      ...Typography.labelCaps,
      color: colors.textSecondary,
    },
    zeroFeeBadge: {
      backgroundColor: colors.primaryContainerBg,
      paddingHorizontal: 8,
      paddingVertical: 2,
      borderRadius: Radii.full,
    },
    zeroFeeText: {
      ...Typography.labelSm,
      color: colors.primary,
      fontWeight: '600',
    },
    amountValue: {
      ...Typography.currencyDisplay,
      color: colors.textPrimary,
      fontWeight: '700',
      marginTop: 4,
    },
    amountDecimals: {
      fontSize: 22,
      color: colors.textSecondary,
      fontWeight: '400',
    },
    noteChip: {
      flexDirection: 'row',
      alignItems: 'center',
      backgroundColor: colors.surfaceContainer,
      borderRadius: Radii.md,
      paddingHorizontal: 10,
      paddingVertical: 8,
      marginTop: 8,
      gap: 8,
    },
    noteChipIcon: {
      fontSize: 14,
    },
    noteChipText: {
      ...Typography.bodySm,
      color: colors.textPrimary,
      flex: 1,
    },
    aiGuardCard: {
      backgroundColor: colors.card,
      borderRadius: Radii.lg,
      padding: Spacing.md,
      borderWidth: 1,
      borderColor: isDark ? 'rgba(129, 140, 248, 0.25)' : 'rgba(99, 102, 241, 0.2)',
    },
    aiGuardHeader: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 8,
      marginBottom: 6,
    },
    aiGuardIcon: {
      width: 28,
      height: 28,
      borderRadius: 14,
      backgroundColor: colors.secondaryContainerBg,
      alignItems: 'center',
      justifyContent: 'center',
    },
    aiGuardSparkle: {
      fontSize: 14,
    },
    aiGuardTitleRow: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 8,
      flex: 1,
    },
    aiGuardTitle: {
      ...Typography.labelMd,
      color: colors.accentLavender,
    },
    passedPill: {
      backgroundColor: colors.primaryContainerBg,
      paddingHorizontal: 6,
      paddingVertical: 2,
      borderRadius: 4,
    },
    passedText: {
      ...Typography.labelCaps,
      color: colors.primary,
    },
    aiGuardBody: {
      ...Typography.bodySm,
      color: colors.textSecondary,
      lineHeight: 18,
    },
    aiGuardHighlight: {
      color: colors.textPrimary,
      fontWeight: '600',
    },
    aiGuardPrimary: {
      color: colors.primary,
      fontWeight: '600',
    },
    auditCard: {
      backgroundColor: colors.card,
      borderRadius: Radii.lg,
      padding: Spacing.md,
      borderWidth: 1,
      borderColor: colors.cardBorder,
      gap: 8,
    },
    auditCardTitle: {
      ...Typography.labelCaps,
      color: colors.textSecondary,
      marginBottom: 4,
    },
    auditRow: {
      flexDirection: 'row',
      justifyContent: 'space-between',
      alignItems: 'center',
      paddingVertical: 4,
      borderBottomWidth: 1,
      borderBottomColor: colors.border,
    },
    auditRowLast: {
      borderBottomWidth: 0,
    },
    auditLabel: {
      ...Typography.bodySm,
      color: colors.textSecondary,
    },
    auditValue: {
      ...Typography.labelMd,
      color: colors.textPrimary,
    },
    nodeValueRow: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 6,
    },
    nodeDot: {
      width: 6,
      height: 6,
      borderRadius: 3,
      backgroundColor: colors.primary,
    },
    actionsContainer: {
      gap: 8,
      marginTop: 6,
    },
    continueButton: {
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
    continueButtonText: {
      ...Typography.labelMd,
      color: colors.onPrimary,
      fontWeight: '700',
    },
    cancelButton: {
      paddingVertical: 10,
      alignItems: 'center',
    },
    cancelButtonText: {
      ...Typography.labelMd,
      color: colors.textSecondary,
    },
  });
