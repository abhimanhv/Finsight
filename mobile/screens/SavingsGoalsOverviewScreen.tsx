import React, { useMemo } from 'react';
import {
  ScrollView,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from 'react-native';
import { useNavigation } from '@react-navigation/native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Radii, Spacing, Typography, useTheme, ThemeColors } from '../theme';
import { SavingsGoal } from '../store/financialStore';
import { getUserInitials, useAuth } from '../store/authStore';

interface SavingsGoalsOverviewScreenProps {
  goals: SavingsGoal[];
  onCreateGoal: () => void;
  onEditGoal: (goal: SavingsGoal) => void;
}

export default function SavingsGoalsOverviewScreen({
  goals,
  onCreateGoal,
  onEditGoal,
}: SavingsGoalsOverviewScreenProps) {
  const insets = useSafeAreaInsets();
  const navigation = useNavigation<any>();
  const { colors, isDark } = useTheme();
  const { user } = useAuth();
  const styles = useMemo(() => getStyles(colors, isDark), [colors, isDark]);
  const openProfile = () => {
    const parent = navigation.getParent?.();
    if (parent) {
      parent.navigate('Profile');
    } else {
      navigation.navigate('Profile');
    }
  };

  const totalCurrent = goals.reduce((sum, g) => sum + g.currentAmountRupees, 0);
  const totalTarget = goals.reduce((sum, g) => sum + g.targetAmountRupees, 0);
  const completedPct = totalTarget > 0 ? ((totalCurrent / totalTarget) * 100).toFixed(1) : '0';
  const totalMonthlyPace = goals.reduce((sum, g) => sum + g.monthlyPaceRupees, 0);
  const totalRemaining = Math.max(0, totalTarget - totalCurrent);

  return (
    <View style={[styles.screenContainer, { paddingTop: insets.top }]}>
      {/* Header */}
      <View style={styles.header}>
        <View style={styles.brandRow}>
          <View style={styles.logoBadge}>
            <Text style={styles.logoGlyph}>❖</Text>
          </View>
          <Text style={styles.brandTitle}>FinSight</Text>
          <View style={styles.aiPill}>
            <Text style={styles.aiPillText}>GOALS</Text>
          </View>
        </View>

        <View style={styles.headerRightActions}>
          <View style={styles.sandboxPill}>
            <Text style={styles.sandboxText}>SANDBOX</Text>
          </View>
          <TouchableOpacity
            style={styles.avatarRing}
            onPress={openProfile}
            accessibilityRole="button"
            accessibilityLabel="Open profile"
          >
            <Text style={styles.avatarText}>{getUserInitials(user?.display_name ?? 'U')}</Text>
          </TouchableOpacity>
        </View>
      </View>

      <ScrollView
        contentContainerStyle={[styles.scrollContent, { paddingBottom: insets.bottom + 90 }]}
        showsVerticalScrollIndicator={false}
      >
        {/* Title Section */}
        <View style={styles.titleSection}>
          <Text style={styles.pageTitle}>Wealth & Goals</Text>
          <Text style={styles.pageSubtitle}>
            Simulated portfolio mandates and wealth accumulation milestones
          </Text>
        </View>

        {/* Hero Goal Accumulation Summary Card */}
        <View style={styles.summaryCard}>
          <View style={styles.ambientGlow} />

          <View style={styles.summaryTopRow}>
            <View style={styles.summaryTopLeft}>
              <View style={styles.walletIconCircle}>
                <Text style={styles.walletIcon}>🛡</Text>
              </View>
              <Text style={styles.summaryLabel}>Total Accumulated Savings</Text>
            </View>
            <View style={styles.completedPill}>
              <Text style={styles.completedPillText}>{completedPct}% Funded</Text>
            </View>
          </View>

          <View style={styles.amountsRow}>
            <Text style={styles.totalAccumulated}>₹{totalCurrent.toLocaleString('en-IN')}</Text>
            <Text style={styles.totalTargetText}>/ ₹{totalTarget.toLocaleString('en-IN')}</Text>
          </View>

          <View style={styles.trendRow}>
            <Text style={styles.trendIcon}>📈</Text>
            <Text style={styles.trendText}>+₹{totalMonthlyPace.toLocaleString('en-IN')}/mo auto-mandate pace</Text>
          </View>

          {/* Progress bar */}
          <View style={styles.progressBarWrapper}>
            <View style={styles.progressTrack}>
              <View
                style={[
                  styles.progressFillPrimary,
                  { width: `${Math.min(100, parseFloat(completedPct))}%` },
                ]}
              />
            </View>
            <View style={styles.progressLabelsRow}>
              <Text style={styles.progressLabel}>₹0</Text>
              <Text style={styles.progressLabelCenter}>₹{totalRemaining.toLocaleString('en-IN')} remaining</Text>
              <Text style={styles.progressLabel}>₹{totalTarget.toLocaleString('en-IN')}</Text>
            </View>
          </View>

          {/* Micro metrics strip */}
          <View style={styles.microMetricsStrip}>
            <View style={styles.microMetric}>
              <Text style={styles.microLabel}>ACTIVE GOALS</Text>
              <Text style={styles.microValue}>{goals.length} Mandates</Text>
            </View>
            <View style={styles.microMetric}>
              <Text style={styles.microLabel}>MONTHLY SIP PACE</Text>
              <Text style={styles.microValue}>₹{totalMonthlyPace.toLocaleString('en-IN')}</Text>
            </View>
            <View style={styles.microMetric}>
              <Text style={styles.microLabel}>EST. COMPLETION</Text>
              <Text style={styles.microValue}>Oct 2027</Text>
            </View>
          </View>
        </View>

        {/* Primary CTA: Create New Goal */}
        <TouchableOpacity style={styles.createGoalBtn} onPress={onCreateGoal} activeOpacity={0.85}>
          <Text style={styles.plusCircleIcon}>+</Text>
          <Text style={styles.createGoalBtnText}>Create New Savings Goal</Text>
        </TouchableOpacity>

        {/* FinAI Smart Surplus Insight Box */}
        <View style={styles.finAiAlertBox}>
          <View style={styles.finAiIconCircle}>
            <Text style={styles.aiSparkle}>✨</Text>
          </View>
          <View style={styles.finAiMeta}>
            <View style={styles.finAiTop}>
              <Text style={styles.finAiTitle}>FinAI Goal Intelligence</Text>
              <View style={styles.surplusPill}>
                <Text style={styles.surplusText}>OPPORTUNITY</Text>
              </View>
            </View>
            <Text style={styles.finAiBody}>
              Your current <Text style={styles.highlightEmerald}>45.3% savings rate</Text> comfortably allows raising the Emergency Fund monthly pace by <Text style={styles.highlightLavender}>+₹5,000</Text> without impacting discretionary spending.
            </Text>
          </View>
        </View>

        {/* Goals List Section */}
        <View style={styles.goalsSection}>
          <Text style={styles.goalsSectionTitle}>Active Wealth Goals ({goals.length})</Text>

          <View style={styles.goalsList}>
            {goals.length === 0 ? (
              <View style={[styles.goalCard, { paddingVertical: 24, alignItems: 'center' }]}>
                <Text style={[styles.goalName, { textAlign: 'center', color: colors.textSecondary }]}>
                  No savings goals yet.
                </Text>
                <Text style={[styles.goalDeadline, { textAlign: 'center', marginTop: 4 }]}>
                  Tap "+ Create New Savings Goal" above to start building your wealth target.
                </Text>
              </View>
            ) : (
              goals.map((goal) => {
              const pct = goal.targetAmountRupees > 0
                ? Math.min(100, Math.round((goal.currentAmountRupees / goal.targetAmountRupees) * 100))
                : 0;

              return (
                <TouchableOpacity
                  key={goal.id}
                  style={styles.goalCard}
                  onPress={() => onEditGoal(goal)}
                  activeOpacity={0.8}
                >
                  <View style={styles.goalCardHeader}>
                    <View style={styles.goalCardLeft}>
                      <View style={styles.goalAvatarCircle}>
                        <Text style={styles.goalGlyph}>{goal.iconSymbol}</Text>
                      </View>
                      <View>
                        <Text style={styles.goalName}>{goal.name}</Text>
                        <Text style={styles.goalDeadline}>Target: {goal.deadline}</Text>
                      </View>
                    </View>
                    <Text style={styles.goalPctText}>{pct}%</Text>
                  </View>

                  <View style={styles.goalTrack}>
                    <View style={[styles.goalFill, { width: `${pct}%` }]} />
                  </View>

                  <View style={styles.goalAmountsRow}>
                    <Text style={styles.goalCurrentText}>
                      ₹{goal.currentAmountRupees.toLocaleString('en-IN')} saved
                    </Text>
                    <Text style={styles.goalTargetText}>
                      Goal: ₹{goal.targetAmountRupees.toLocaleString('en-IN')}
                    </Text>
                  </View>

                  <View style={styles.goalMandateStrip}>
                    <Text style={styles.mandateLabel}>
                      {goal.isAutoDebit ? '⏱ Auto-Debit Active' : 'Manual Contribution'}
                    </Text>
                    <Text style={styles.mandatePace}>
                      ₹{goal.monthlyPaceRupees.toLocaleString('en-IN')}/mo
                    </Text>
                  </View>
                </TouchableOpacity>
              );
            }))}
          </View>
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
    brandRow: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: Spacing.xs,
    },
    logoBadge: {
      width: 28,
      height: 28,
      borderRadius: Radii.sm,
      backgroundColor: colors.primaryContainerBg,
      alignItems: 'center',
      justifyContent: 'center',
    },
    logoGlyph: {
      color: colors.primary,
      fontSize: 18,
      fontWeight: '800',
    },
    brandTitle: {
      ...Typography.headlineSm,
      color: colors.textPrimary,
      fontWeight: '700',
    },
    aiPill: {
      backgroundColor: colors.secondaryContainerBg,
      paddingHorizontal: 6,
      paddingVertical: 2,
      borderRadius: Radii.full,
    },
    aiPillText: {
      ...Typography.labelCaps,
      color: colors.accentLavender,
    },
    headerRightActions: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 8,
    },
    sandboxPill: {
      backgroundColor: colors.surfaceContainer,
      paddingHorizontal: 8,
      paddingVertical: 4,
      borderRadius: Radii.full,
    },
    sandboxText: {
      ...Typography.labelCaps,
      color: colors.textSecondary,
    },
    avatarRing: {
      width: 32,
      height: 32,
      borderRadius: 16,
      borderWidth: 1.5,
      borderColor: colors.primary,
      backgroundColor: colors.surfaceContainerHigh,
      alignItems: 'center',
      justifyContent: 'center',
    },
    avatarText: {
      ...Typography.labelSm,
      color: colors.primaryBright,
      fontWeight: '700',
    },
    scrollContent: {
      paddingHorizontal: Spacing.margin,
      paddingTop: Spacing.sm,
      gap: Spacing.sm,
    },
    titleSection: {
      gap: 2,
      marginVertical: 2,
    },
    pageTitle: {
      ...Typography.headlineMd,
      color: colors.textPrimary,
      fontWeight: '700',
    },
    pageSubtitle: {
      ...Typography.bodySm,
      color: colors.textSecondary,
    },
    summaryCard: {
      backgroundColor: colors.card,
      borderRadius: Radii.lg,
      padding: Spacing.md,
      borderWidth: 1,
      borderColor: colors.cardBorder,
      gap: Spacing.sm,
      position: 'relative',
      overflow: 'hidden',
      shadowColor: colors.shadowColor,
      shadowOffset: { width: 0, height: 4 },
      shadowOpacity: isDark ? 0.3 : 0.06,
      shadowRadius: 10,
      elevation: 2,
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
    summaryTopRow: {
      flexDirection: 'row',
      justifyContent: 'space-between',
      alignItems: 'center',
    },
    summaryTopLeft: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 6,
    },
    walletIconCircle: {
      width: 24,
      height: 24,
      borderRadius: 6,
      backgroundColor: colors.surfaceContainer,
      alignItems: 'center',
      justifyContent: 'center',
    },
    walletIcon: {
      fontSize: 12,
    },
    summaryLabel: {
      ...Typography.labelMd,
      color: colors.textPrimary,
      fontWeight: '600',
    },
    completedPill: {
      backgroundColor: colors.primaryContainerBg,
      paddingHorizontal: 8,
      paddingVertical: 3,
      borderRadius: Radii.full,
    },
    completedPillText: {
      ...Typography.labelSm,
      color: colors.primary,
      fontWeight: '700',
    },
    amountsRow: {
      flexDirection: 'row',
      alignItems: 'baseline',
      gap: 6,
    },
    totalAccumulated: {
      ...Typography.currencyDisplay,
      color: colors.textPrimary,
      fontWeight: '700',
    },
    totalTargetText: {
      ...Typography.currencyBody,
      color: colors.textMuted,
    },
    trendRow: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 6,
    },
    trendIcon: {
      fontSize: 13,
    },
    trendText: {
      ...Typography.bodySm,
      color: colors.primary,
    },
    progressBarWrapper: {
      gap: 4,
      paddingTop: 2,
    },
    progressTrack: {
      height: 8,
      borderRadius: Radii.full,
      backgroundColor: colors.surfaceContainerHigh,
      overflow: 'hidden',
    },
    progressFillPrimary: {
      height: '100%',
      backgroundColor: colors.primary,
      borderRadius: Radii.full,
    },
    progressLabelsRow: {
      flexDirection: 'row',
      justifyContent: 'space-between',
    },
    progressLabel: {
      ...Typography.labelCaps,
      color: colors.textMuted,
    },
    progressLabelCenter: {
      ...Typography.labelCaps,
      color: colors.onSurfaceVariant,
      fontWeight: '600',
    },
    microMetricsStrip: {
      flexDirection: 'row',
      justifyContent: 'space-between',
      backgroundColor: colors.surfaceContainerLow,
      borderRadius: Radii.md,
      padding: 10,
      marginTop: 2,
    },
    microMetric: {
      flex: 1,
    },
    microLabel: {
      ...Typography.labelCaps,
      color: colors.textMuted,
    },
    microValue: {
      ...Typography.labelMd,
      color: colors.textPrimary,
      marginTop: 2,
    },
    createGoalBtn: {
      flexDirection: 'row',
      alignItems: 'center',
      justifyContent: 'center',
      backgroundColor: colors.primary,
      borderRadius: Radii.full,
      paddingVertical: 14,
      gap: 8,
      shadowColor: colors.primary,
      shadowOffset: { width: 0, height: 4 },
      shadowOpacity: 0.3,
      shadowRadius: 10,
      elevation: 4,
    },
    plusCircleIcon: {
      fontSize: 18,
      color: colors.onPrimary,
      fontWeight: '900',
    },
    createGoalBtnText: {
      ...Typography.labelMd,
      color: colors.onPrimary,
      fontWeight: '700',
      letterSpacing: 0.5,
    },
    finAiAlertBox: {
      flexDirection: 'row',
      backgroundColor: colors.card,
      borderRadius: Radii.lg,
      padding: Spacing.md,
      gap: 10,
      borderWidth: 1,
      borderColor: isDark ? 'rgba(129, 140, 248, 0.25)' : 'rgba(99, 102, 241, 0.2)',
    },
    finAiIconCircle: {
      width: 32,
      height: 32,
      borderRadius: 16,
      backgroundColor: colors.secondaryContainerBg,
      alignItems: 'center',
      justifyContent: 'center',
      marginTop: 2,
    },
    aiSparkle: {
      fontSize: 16,
    },
    finAiMeta: {
      flex: 1,
      gap: 4,
    },
    finAiTop: {
      flexDirection: 'row',
      justifyContent: 'space-between',
      alignItems: 'center',
    },
    finAiTitle: {
      ...Typography.labelSm,
      color: colors.accentLavender,
      fontWeight: '700',
    },
    surplusPill: {
      backgroundColor: colors.secondaryContainerBg,
      paddingHorizontal: 6,
      paddingVertical: 2,
      borderRadius: 4,
    },
    surplusText: {
      ...Typography.labelCaps,
      fontSize: 8,
      color: colors.accentLavender,
    },
    finAiBody: {
      ...Typography.bodySm,
      color: colors.textPrimary,
      lineHeight: 18,
    },
    highlightEmerald: {
      color: colors.primary,
      fontWeight: '700',
    },
    highlightLavender: {
      color: colors.accentLavender,
      fontWeight: '700',
    },
    goalsSection: {
      gap: 8,
      marginTop: 4,
    },
    goalsSectionTitle: {
      ...Typography.headlineSm,
      color: colors.textPrimary,
    },
    goalsList: {
      gap: 10,
    },
    goalCard: {
      backgroundColor: colors.card,
      borderRadius: Radii.lg,
      padding: Spacing.md,
      borderWidth: 1,
      borderColor: colors.cardBorder,
      gap: 8,
      shadowColor: colors.shadowColor,
      shadowOffset: { width: 0, height: 2 },
      shadowOpacity: isDark ? 0.2 : 0.04,
      shadowRadius: 6,
      elevation: 2,
    },
    goalCardHeader: {
      flexDirection: 'row',
      justifyContent: 'space-between',
      alignItems: 'center',
    },
    goalCardLeft: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 10,
    },
    goalAvatarCircle: {
      width: 38,
      height: 38,
      borderRadius: 19,
      backgroundColor: colors.surfaceContainer,
      alignItems: 'center',
      justifyContent: 'center',
    },
    goalGlyph: {
      fontSize: 18,
    },
    goalName: {
      ...Typography.labelMd,
      color: colors.textPrimary,
      fontWeight: '600',
    },
    goalDeadline: {
      ...Typography.bodySm,
      color: colors.textSecondary,
    },
    goalPctText: {
      ...Typography.headlineSm,
      color: colors.primary,
      fontWeight: '700',
    },
    goalTrack: {
      height: 7,
      borderRadius: Radii.full,
      backgroundColor: colors.surfaceContainerHigh,
      overflow: 'hidden',
    },
    goalFill: {
      height: '100%',
      backgroundColor: colors.primary,
      borderRadius: Radii.full,
    },
    goalAmountsRow: {
      flexDirection: 'row',
      justifyContent: 'space-between',
    },
    goalCurrentText: {
      ...Typography.bodySm,
      color: colors.textPrimary,
      fontWeight: '500',
    },
    goalTargetText: {
      ...Typography.bodySm,
      color: colors.textSecondary,
    },
    goalMandateStrip: {
      flexDirection: 'row',
      justifyContent: 'space-between',
      alignItems: 'center',
      backgroundColor: colors.surfaceContainer,
      borderRadius: Radii.sm,
      paddingHorizontal: 10,
      paddingVertical: 6,
      marginTop: 2,
    },
    mandateLabel: {
      ...Typography.labelCaps,
      color: colors.textSecondary,
    },
    mandatePace: {
      ...Typography.labelSm,
      color: colors.textPrimary,
      fontWeight: '600',
    },
  });
