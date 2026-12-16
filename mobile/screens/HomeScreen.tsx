import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ActivityIndicator,
  Alert,
  ScrollView,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useFocusEffect, useNavigation } from '@react-navigation/native';
import { Radii, Spacing, Typography, useTheme, ThemeColors } from '../theme';
import { apiGet } from '../services/api';
import { authenticatedGet, type UserProfile } from '../services/auth';
import { getUserInitials } from '../store/authStore';
import NotificationsModal from '../components/NotificationsModal';
import BudgetsRecurringModal from '../components/BudgetsRecurringModal';
import { ServerUrlModal } from '../components/ServerUrlModal';

interface Account {
  id: string;
  account_type: string;
  name: string;
  institution_name: string | null;
  masked_number: string | null;
  currency: string;
  upi_vpa: string | null;
  is_active: boolean;
  balance_paise: number;
}

interface BackendTransaction {
  id: string;
  transaction_type: string;
  status: string;
  amount_paise: number;
  currency: string;
  source_account_id: string | null;
  destination_account_id: string | null;
  description: string | null;
  transacted_at: string;
  created_at: string;
}

interface OverviewResponse {
  cashflow: {
    month_key: string;
    inflow_paise: number;
    outflow_paise: number;
    net_savings_paise: number;
    savings_rate_pct: number;
    transaction_count: number;
  };
  health_score: {
    total_score: number;
    grade: string;
  };
  anomalies?: {
    status: string;
    anomalies: Array<{ title: string; amount_paise: number }>;
  };
  forecast?: {
    status: string;
    predicted_outflow_paise: number;
    trend_direction?: string;
  };
}

interface BackendGoal {
  id: string;
  name: string;
  category: string;
  target_paise: number;
  current_paise: number;
  deadline_label: string;
  monthly_pace_paise: number;
  icon_symbol: string;
  is_auto_debit: boolean;
  status: string;
  progress_pct: number;
}

interface HomeScreenProps {
  user: UserProfile;
  onLogout: () => Promise<string | null>;
  onNavigateToPayments?: () => void;
  onNavigateToHealthCheck?: () => void;
  onNavigateToTransactions?: () => void;
  onNavigateToInsights?: () => void;
  onNavigateToGoals?: () => void;
}

/** Formats paise (integer) as Indian locale rupee string e.g. ₹1,42,450.00 */
function formatPaise(paise: number): string {
  const sign = paise < 0 ? '-' : '';
  return `${sign}\u20B9${(Math.abs(paise) / 100).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

/** Returns month name for a given ISO date string */
function monthName(isoDate: string): string {
  try {
    return new Date(isoDate).toLocaleString('en-IN', { month: 'long' }).toUpperCase();
  } catch {
    return '';
  }
}

function formatMonthTitle(monthKey: string): string {
  try {
    const [year, month] = monthKey.split('-').map(Number);
    if (!year || !month) return 'Monthly Cash Flow';
    const d = new Date(Date.UTC(year, month - 1, 1));
    return d.toLocaleString('en-IN', { month: 'long', timeZone: 'UTC' }) + ' Cash Flow';
  } catch {
    return 'Monthly Cash Flow';
  }
}

const CREDIT_TRANSACTION_TYPES = new Set([
  'DEPOSIT',
  'UPI_RECEIPT',
  'REFUND',
  'CASH_INCOME',
  'OPENING_BALANCE',
]);
const TRANSFER_TRANSACTION_TYPES = new Set(['TRANSFER', 'REVERSAL']);

export default function HomeScreen({
  user,
  onLogout,
  onNavigateToPayments,
  onNavigateToHealthCheck,
  onNavigateToTransactions,
  onNavigateToInsights,
  onNavigateToGoals,
}: HomeScreenProps) {
  const insets = useSafeAreaInsets();
  const navigation = useNavigation<any>();
  const { colors, isDark, themePreference, cycleTheme } = useTheme();
  const styles = useMemo(() => getStyles(colors, isDark), [colors, isDark]);
  const openProfile = () => {
    const parent = navigation.getParent?.();
    if (parent) {
      parent.navigate('Profile');
    } else {
      navigation.navigate('Profile');
    }
  };

  const [accounts, setAccounts] = useState<Account[]>([]);
  const [transactions, setTransactions] = useState<BackendTransaction[]>([]);
  const [overview, setOverview] = useState<OverviewResponse | null>(null);
  const [activeGoal, setActiveGoal] = useState<BackendGoal | null>(null);
  const [loadingAccounts, setLoadingAccounts] = useState(true);
  const [loadingTransactions, setLoadingTransactions] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [wakingUpServer, setWakingUpServer] = useState(false);
  const [isConnected, setIsConnected] = useState<boolean | null>(null);
  const [showNotificationsModal, setShowNotificationsModal] = useState(false);
  const [showBudgetsModal, setShowBudgetsModal] = useState(false);
  const [showServerUrlModal, setShowServerUrlModal] = useState(false);
  const [unreadCount, setUnreadCount] = useState(0);

  const totalLiquidBalance = accounts.reduce((s, a) => s + a.balance_paise, 0);

  const now = new Date();
  const inflowPaise = overview?.cashflow.inflow_paise ?? 0;
  const outflowPaise = overview?.cashflow.outflow_paise ?? 0;
  const netPaise = overview?.cashflow.net_savings_paise ?? 0;
  const savingsRatePct = overview?.cashflow.savings_rate_pct ?? 0;
  const savingsRatio =
    inflowPaise > 0
      ? Math.max(0, Math.min(1, netPaise / inflowPaise))
      : outflowPaise > 0
      ? 0
      : 0.5;
  const expenseRatio =
    inflowPaise > 0
      ? Math.max(0, 1 - savingsRatio)
      : outflowPaise > 0
      ? 1
      : 0.5;
  const cashFlowMonth = overview?.cashflow.month_key
    ? formatMonthTitle(overview.cashflow.month_key)
    : now.toLocaleString('en-IN', { month: 'long' }) + ' Cash Flow';

  const fetchData = useCallback(async () => {
    setLoadError(null);
    setWakingUpServer(false);
    const slowTimer = setTimeout(() => setWakingUpServer(true), 3000);
    try {
      await apiGet('/health', { timeoutMs: 55000 });
      setIsConnected(true);
    } catch {
      setIsConnected(false);
      setLoadingAccounts(false);
      setLoadingTransactions(false);
      setLoadError('Backend unreachable. Check your internet connection or server URL.');
      return;
    } finally {
      clearTimeout(slowTimer);
      setWakingUpServer(false);
    }

    setLoadingAccounts(true);
    setLoadingTransactions(true);

    const [acctResult, txResult, overviewResult, goalsResult] = await Promise.allSettled([
      authenticatedGet<Account[]>('/accounts'),
      authenticatedGet<BackendTransaction[]>('/transactions?limit=10'),
      authenticatedGet<OverviewResponse>('/insights/overview'),
      authenticatedGet<BackendGoal[]>('/goals'),
    ]);

    if (acctResult.status === 'fulfilled') {
      setAccounts(acctResult.value);
    } else {
      setLoadError(acctResult.reason instanceof Error ? acctResult.reason.message : 'Failed to load accounts.');
    }
    setLoadingAccounts(false);

    if (txResult.status === 'fulfilled') {
      setTransactions(txResult.value);
    }
    setLoadingTransactions(false);

    if (overviewResult.status === 'fulfilled') {
      setOverview(overviewResult.value);
    }

    if (goalsResult.status === 'fulfilled') {
      const nextActive = goalsResult.value.find((g) => g.status.toLowerCase() === 'active') ?? goalsResult.value[0] ?? null;
      setActiveGoal(nextActive);
    }

    authenticatedGet<{ unread_count: number }>('/notifications')
      .then((res) => setUnreadCount(res.unread_count))
      .catch(() => {});
  }, []);

  // Fetch on mount
  useEffect(() => {
    void fetchData();
  }, [fetchData]);

  // Re-fetch when screen comes into focus (e.g. after returning from payments)
  useFocusEffect(
    useCallback(() => {
      void fetchData();
    }, [fetchData])
  );

  const confirmSignOut = () => {
    Alert.alert('Sign out of FinSight?', 'Your secure session will be cleared from this device.', [
      { text: 'Cancel', style: 'cancel' },
      {
        text: 'Sign out',
        style: 'destructive',
        onPress: () => {
          void onLogout().then((warning) => {
            if (warning) {
              Alert.alert(
                'Signed out on this device',
                `The local session was cleared, but the server session could not be revoked: ${warning}`,
              );
            }
          });
        },
      },
    ]);
  };

  return (
    <View style={[styles.screenContainer, { paddingTop: insets.top }]}>
      {/* Top Application Header */}
      <View style={styles.header}>
        <View style={styles.brandRow}>
          <View style={styles.logoBadge}>
            <Text style={styles.logoGlyph}>❖</Text>
          </View>
          <Text style={styles.brandTitle}>FinSight</Text>
          <View style={styles.aiPill}>
            <Text style={styles.aiPillText}>AI</Text>
          </View>
        </View>

        <View style={styles.headerRightActions}>
          {/* User-Accessible Theme Switcher (System / Dark / Light) */}
          <TouchableOpacity
            style={styles.themeToggleBtn}
            onPress={cycleTheme}
            activeOpacity={0.7}
            accessibilityLabel={`Theme: ${themePreference}. Tap to switch.`}
          >
            <Text style={styles.themeToggleIcon}>
              {themePreference === 'system' ? '💻' : isDark ? '🌙' : '☀️'}
            </Text>
            <Text style={styles.themeToggleText}>
              {themePreference === 'system' ? 'AUTO' : isDark ? 'DARK' : 'LIGHT'}
            </Text>
          </TouchableOpacity>

          {/* Environment Tag */}
          <View style={styles.sandboxPill}>
            <Text style={styles.sandboxText}>SANDBOX</Text>
          </View>

          {/* Health-check quick access button for development */}
          <TouchableOpacity
            style={[
              styles.healthCheckBtn,
              isConnected === true && styles.healthCheckBtnConnected,
            ]}
            onPress={onNavigateToHealthCheck}
            activeOpacity={0.7}
            accessibilityLabel="Backend Health Check"
          >
            <View
              style={[
                styles.healthIndicatorDot,
                isConnected === true && styles.healthDotGreen,
                isConnected === false && styles.healthDotRed,
              ]}
            />
            <Text style={styles.healthCheckBtnText}>
              {isConnected === true ? 'API: OK' : 'Health'}
            </Text>
          </TouchableOpacity>

          {/* Notifications Icon with unread badge */}
          <TouchableOpacity
            style={styles.notificationBtn}
            onPress={() => setShowNotificationsModal(true)}
            activeOpacity={0.7}
            accessibilityLabel="Open Notifications"
          >
            <Text style={styles.notificationIcon}>🔔</Text>
            {unreadCount > 0 ? (
              <View
                style={[
                  styles.notificationDot,
                  {
                    minWidth: 16,
                    height: 16,
                    borderRadius: 8,
                    paddingHorizontal: 3,
                    alignItems: 'center',
                    justifyContent: 'center',
                    backgroundColor: colors.primary,
                  },
                ]}
              >
                <Text style={{ fontSize: 9, color: '#fff', fontWeight: 'bold' }}>
                  {unreadCount > 9 ? '9+' : unreadCount}
                </Text>
              </View>
            ) : null}
          </TouchableOpacity>

          {/* User Profile Avatar — navigates to Profile screen */}
          <TouchableOpacity
            style={styles.avatarRing}
            onPress={openProfile}
            accessibilityRole="button"
            accessibilityLabel="Open profile"
          >
            <Text style={styles.avatarText}>{getUserInitials(user.display_name)}</Text>
          </TouchableOpacity>
        </View>
      </View>

      <ScrollView
        contentContainerStyle={[
          styles.scrollContent,
          { paddingBottom: insets.bottom + 90 },
        ]}
        showsVerticalScrollIndicator={false}
      >
        {/* Top Welcome & Environment Banner */}
        <View style={styles.welcomeBanner}>
          <View style={styles.bannerTopRow}>
            <View style={styles.demoPill}>
              <View style={styles.pulseDot} />
              <Text style={styles.demoPillText}>
                SIMULATED ENVIRONMENT • SANDBOX
              </Text>
            </View>
            <Text style={styles.dateText}>
              {now.toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric', month: 'short' })}
            </Text>
          </View>

          <View style={styles.greetingContainer}>
            <Text style={styles.greetingTitle}>
              Namaste, {user.display_name}
            </Text>
            <View style={styles.healthScoreRow}>
              <Text style={styles.verifiedCheck}>✓</Text>
              <Text style={styles.healthScoreText}>
                {overview
                  ? `Financial health: ${overview.health_score.grade} `
                  : 'Financial health score pending '}
                {overview ? (
                  <Text style={styles.healthScoreValue}>
                    ({overview.health_score.total_score}/100)
                  </Text>
                ) : null}
              </Text>
            </View>
          </View>
        </View>

        {/* Cold-start waking banner (non-blocking) */}
        {wakingUpServer && (
          <View style={[styles.heroCard, { backgroundColor: colors.primaryContainerBg, borderColor: colors.primary, borderWidth: 1 }]}>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: 10 }}>
              <ActivityIndicator size="small" color={colors.primary} />
              <Text style={[styles.heroLabel, { color: colors.primary, flex: 1 }]}>
                Waking up server (may take up to 50s on first load)...
              </Text>
            </View>
            <View style={{ flexDirection: 'row', gap: 16, marginTop: 10 }}>
              <TouchableOpacity onPress={() => void fetchData()} activeOpacity={0.7}>
                <Text style={[styles.viewAllText, { color: colors.primary }]}>Retry →</Text>
              </TouchableOpacity>
              <TouchableOpacity onPress={() => setShowServerUrlModal(true)} activeOpacity={0.7}>
                <Text style={[styles.viewAllText, { color: colors.textSecondary }]}>Server URL</Text>
              </TouchableOpacity>
            </View>
          </View>
        )}

        {/* Error banner */}
        {loadError && (
          <View style={[styles.heroCard, { backgroundColor: colors.errorContainerBg, borderColor: colors.error, borderWidth: 1 }]}>
            <Text style={[styles.heroLabel, { color: colors.error }]}>⚠ {loadError}</Text>
            <View style={{ flexDirection: 'row', gap: 16, marginTop: 8 }}>
              <TouchableOpacity onPress={() => void fetchData()} activeOpacity={0.7}>
                <Text style={[styles.viewAllText, { color: colors.primary }]}>Tap to retry →</Text>
              </TouchableOpacity>
              <TouchableOpacity onPress={() => setShowServerUrlModal(true)} activeOpacity={0.7}>
                <Text style={[styles.viewAllText, { color: colors.textSecondary }]}>Server URL</Text>
              </TouchableOpacity>
            </View>
          </View>
        )}

        {/* Hero Net Worth / Total Balance Card */}
        <View style={styles.heroCard}>
          <View style={styles.heroHeader}>
            <Text style={styles.heroLabel}>Live Wallet Balance</Text>
            {loadingAccounts ? (
              <ActivityIndicator size="small" color={colors.primary} />
            ) : (
              <View style={styles.deltaPill}>
                <Text style={styles.deltaText}>
                  {accounts.length > 0 ? `${accounts.length} account${accounts.length > 1 ? 's' : ''}` : 'No accounts'}
                </Text>
              </View>
            )}
          </View>

          <Text style={styles.heroAmount}>
            {loadingAccounts ? '—' : accounts.length > 0 ? formatPaise(totalLiquidBalance) : '₹0.00'}
          </Text>

          {/* Stylized Trend Sparkline Visual */}
          <View style={styles.sparklineContainer}>
            <View style={styles.sparklineTrack}>
              <View style={[styles.sparklineBar, { height: '35%' }]} />
              <View style={[styles.sparklineBar, { height: '42%' }]} />
              <View style={[styles.sparklineBar, { height: '38%' }]} />
              <View style={[styles.sparklineBar, { height: '52%' }]} />
              <View style={[styles.sparklineBar, { height: '48%' }]} />
              <View style={[styles.sparklineBar, { height: '65%' }]} />
              <View style={[styles.sparklineBar, { height: '58%' }]} />
              <View style={[styles.sparklineBar, { height: '78%' }]} />
              <View style={[styles.sparklineBar, { height: '74%' }]} />
              <View style={[styles.sparklineBar, { height: '88%' }]} />
              <View style={[styles.sparklineBar, { height: '84%' }]} />
              <View
                style={[
                  styles.sparklineBar,
                  { height: '100%', backgroundColor: colors.primaryBright },
                ]}
              />
            </View>
          </View>

          {/* Sub Balances Split (Liquid & Investments) */}
          <View style={styles.subBalancesGrid}>
            <View style={styles.subBalanceBox}>
              <View style={styles.subBalanceHeader}>
                <Text style={styles.subBalanceIcon}>👛</Text>
                <Text style={styles.subBalanceLabel}>Liquid Balance</Text>
              </View>
              <Text style={styles.subBalanceAmount}>
                {loadingAccounts ? '—' : accounts.length > 0 ? formatPaise(totalLiquidBalance) : '₹0.00'}
              </Text>
              <Text style={styles.subBalanceSubtext}>
                {accounts.length > 0
                  ? accounts.map((a) => a.name).join(' & ')
                  : 'No accounts yet'}
              </Text>
            </View>

            <View style={styles.subBalanceBox}>
              <View style={styles.subBalanceHeader}>
                <Text style={styles.subBalanceIcon}>📈</Text>
                <Text style={styles.subBalanceLabel}>Investments</Text>
              </View>
              <Text style={styles.subBalanceAmount}>
                Not Linked
              </Text>
              <Text style={styles.subBalanceSubtext}>
                No investment accounts tracked
              </Text>
            </View>
          </View>
        </View>

        {/* Quick Actions Bar (4 Columns) */}
        <View style={styles.quickActionsGrid}>
          <TouchableOpacity
            style={styles.quickActionItem}
            onPress={onNavigateToPayments}
            activeOpacity={0.8}
          >
            <View style={[styles.quickActionCircle, styles.sendActionCircle]}>
              <Text style={styles.sendActionIcon}>↗</Text>
            </View>
            <Text style={[styles.quickActionLabel, styles.sendActionLabel]}>Send ₹</Text>
          </TouchableOpacity>

          <TouchableOpacity
            style={styles.quickActionItem}
            onPress={onNavigateToPayments}
            activeOpacity={0.8}
          >
            <View style={styles.quickActionCircle}>
              <Text style={styles.quickActionIcon}>⛶</Text>
            </View>
            <Text style={styles.quickActionLabel}>Receive</Text>
          </TouchableOpacity>

          <TouchableOpacity
            style={styles.quickActionItem}
            onPress={onNavigateToTransactions || onNavigateToPayments}
            activeOpacity={0.8}
          >
            <View style={styles.quickActionCircle}>
              <Text style={styles.quickActionIcon}>≡</Text>
            </View>
            <Text style={styles.quickActionLabel}>Passbook</Text>
          </TouchableOpacity>

          <TouchableOpacity
            style={styles.quickActionItem}
            onPress={() => setShowBudgetsModal(true)}
            activeOpacity={0.8}
          >
            <View style={styles.quickActionCircle}>
              <Text style={styles.quickActionIcon}>📊</Text>
            </View>
            <Text style={styles.quickActionLabel}>Budgets</Text>
          </TouchableOpacity>
        </View>

        {/* FinAI Smart Insight Card */}
        <View style={styles.aiInsightCard}>
          <View style={styles.aiInsightGlow} />
          <View style={styles.aiInsightHeader}>
            <View style={styles.aiBadge}>
              <Text style={styles.aiBadgeSparkle}>✨</Text>
              <Text style={styles.aiBadgeText}>FINAI SMART INSIGHT</Text>
            </View>
            {overview?.forecast ? (
              <Text style={styles.aiProjectedText}>
                Est. Next Mo {formatPaise(overview.forecast.predicted_outflow_paise)}
              </Text>
            ) : null}
          </View>

          <Text style={styles.aiTitle}>
            {overview
              ? overview.anomalies && overview.anomalies.anomalies.length > 0
                ? `${overview.anomalies.anomalies.length} Spending Anomal${overview.anomalies.anomalies.length === 1 ? 'y' : 'ies'} Flagged`
                : `Health Score: ${overview.health_score.total_score}/100 (${overview.health_score.grade})`
              : 'Live Financial Intelligence'}
          </Text>
          <Text style={styles.aiDescription}>
            {overview
              ? overview.cashflow.transaction_count > 0
                ? `Net savings this month are ${formatPaise(netPaise)} across ${overview.cashflow.transaction_count} posted transactions.`
                : 'No posted transactions recorded this month yet. Add or simulate activity to unlock personalized insights.'
              : 'Connect to the backend to load your live ledger-grounded forecast and anomaly summary.'}
          </Text>

          <View style={styles.aiActionRow}>
            <TouchableOpacity
              style={styles.aiReviewBtn}
              onPress={onNavigateToInsights}
              activeOpacity={0.8}
            >
              <Text style={styles.aiReviewBtnText}>Review Insights →</Text>
            </TouchableOpacity>
            <Text style={styles.zeroLockInText}>Ledger-grounded</Text>
          </View>
        </View>

        {/* Monthly Cash Flow Summary — authoritative backend /insights/overview */}
        <View style={styles.cashFlowCard}>
          <View style={styles.cashFlowHeader}>
            <Text style={styles.cashFlowTitle}>
              {cashFlowMonth}
            </Text>
            <View style={styles.cashFlowPill}>
              <Text style={styles.cashFlowPillText}>
                {overview && inflowPaise > 0
                  ? `${savingsRatePct.toFixed(1)}% Retained`
                  : '0.0% Retained'}
              </Text>
            </View>
          </View>

          {/* Metrics Row (Inflow, Outflow, Net) */}
          <View style={styles.metricsRow}>
            <View style={styles.metricCol}>
              <Text style={styles.metricLabel}>↑ INFLOW</Text>
              <Text style={[styles.metricValue, { color: colors.primary }]}>
                +{formatPaise(inflowPaise)}
              </Text>
            </View>
            <View style={styles.metricCol}>
              <Text style={styles.metricLabel}>↓ OUTFLOW</Text>
              <Text style={[styles.metricValue, { color: colors.error }]}>
                -{formatPaise(outflowPaise)}
              </Text>
            </View>
            <View style={styles.metricCol}>
              <Text style={styles.metricLabel}>❖ NET</Text>
              <Text style={[styles.metricValue, { color: colors.textPrimary }]}>
                {(netPaise > 0 ? '+' : '') + formatPaise(netPaise)}
              </Text>
            </View>
          </View>

          {/* Dual Progress Ratio Bar */}
          <View style={styles.progressBarWrapper}>
            <View style={styles.progressTrack}>
              <View
                style={[
                  styles.progressFillSavings,
                  { flex: savingsRatio, backgroundColor: colors.primary },
                ]}
              />
              <View
                style={[
                  styles.progressFillExpense,
                  { flex: expenseRatio, backgroundColor: colors.error },
                ]}
              />
            </View>
            <View style={styles.progressLegendRow}>
              <Text style={styles.progressLegendText}>
                Net Retained ({formatPaise(Math.max(0, netPaise))})
              </Text>
              <Text style={styles.progressLegendText}>
                Outflows ({formatPaise(outflowPaise)})
              </Text>
            </View>
          </View>
        </View>

        {/* Active Savings Goal Progress Card */}
        {activeGoal ? (
          <TouchableOpacity style={styles.goalCard} onPress={onNavigateToGoals} activeOpacity={0.85}>
            <View style={styles.goalHeaderRow}>
              <View style={styles.goalTitleContainer}>
                <View style={styles.goalIconContainer}>
                  <Text style={styles.goalIcon}>{activeGoal.icon_symbol || '🎯'}</Text>
                </View>
                <View>
                  <Text style={styles.goalTitle}>
                    {activeGoal.name}
                  </Text>
                  <Text style={styles.goalSubtitle}>
                    {activeGoal.category} • {activeGoal.deadline_label}
                  </Text>
                </View>
              </View>
              <Text style={styles.goalPercent}>
                {Math.min(100, Math.round(activeGoal.progress_pct))}%
              </Text>
            </View>

            <View style={styles.goalProgressTrack}>
              <View
                style={[
                  styles.goalProgressFill,
                  {
                    width: `${Math.max(0, Math.min(100, activeGoal.progress_pct))}%`,
                    backgroundColor: colors.primary,
                  },
                ]}
              />
            </View>

            <View style={styles.goalAmountsRow}>
              <Text style={styles.goalSavedAmount}>
                {formatPaise(activeGoal.current_paise)} saved
              </Text>
              <Text style={styles.goalTargetAmount}>
                Target: {formatPaise(activeGoal.target_paise)}
              </Text>
            </View>

            <View style={styles.mandateBox}>
              <Text style={styles.mandateLabel}>
                {activeGoal.is_auto_debit ? '⏱ Monthly Mandate Pace' : 'Planned Monthly Pace'}
              </Text>
              <Text style={styles.mandateValue}>
                {formatPaise(activeGoal.monthly_pace_paise)}/mo
              </Text>
            </View>
          </TouchableOpacity>
        ) : (
          <TouchableOpacity style={styles.goalCard} onPress={onNavigateToGoals} activeOpacity={0.85}>
            <View style={styles.goalHeaderRow}>
              <View style={styles.goalTitleContainer}>
                <View style={styles.goalIconContainer}>
                  <Text style={styles.goalIcon}>🎯</Text>
                </View>
                <View>
                  <Text style={styles.goalTitle}>No Active Savings Goals</Text>
                  <Text style={styles.goalSubtitle}>Tap to create a savings goal</Text>
                </View>
              </View>
            </View>
          </TouchableOpacity>
        )}

        {/* Recent Activity List */}
        <View style={styles.recentSection}>
          <View style={styles.recentHeader}>
            <Text style={styles.recentTitle}>Recent Activity</Text>
            <Text style={styles.recentMonthBadge}>
              {transactions.length > 0 && transactions[0]
                ? monthName(transactions[0].transacted_at)
                : now.toLocaleString('en-IN', { month: 'long' }).toUpperCase()}
            </Text>
          </View>

          <View style={styles.transactionsContainer}>
            {loadingTransactions ? (
              <ActivityIndicator size="small" color={colors.primary} style={{ marginVertical: 16 }} />
            ) : transactions.length === 0 ? (
              <View style={{ paddingVertical: 24, alignItems: 'center' }}>
                <Text style={[styles.txSubtitle, { textAlign: 'center', color: colors.textSecondary }]}>
                  No transactions yet.{'\n'}Send a simulated payment to get started.
                </Text>
              </View>
            ) : (
              transactions.slice(0, 10).map((tx, idx) => {
                const isCredit = CREDIT_TRANSACTION_TYPES.has(tx.transaction_type);
                const isTransfer = TRANSFER_TRANSACTION_TYPES.has(tx.transaction_type);
                const amountStr = isTransfer
                  ? formatPaise(tx.amount_paise)
                  : isCredit
                  ? `+${formatPaise(tx.amount_paise)}`
                  : `-${formatPaise(tx.amount_paise)}`;
                const dateStr = (() => {
                  try {
                    return new Date(tx.transacted_at).toLocaleDateString('en-IN', {
                      day: 'numeric', month: 'short',
                    });
                  } catch { return ''; }
                })();
                const fallbackTitle = isTransfer
                  ? 'Internal Transfer'
                  : tx.transaction_type === 'UPI_RECEIPT'
                  ? 'Payment Received'
                  : isCredit
                  ? 'Incoming Credit'
                  : 'Payment Sent';
                return (
                  <View
                    key={tx.id}
                    style={[
                      styles.transactionItem,
                      isCredit && styles.transactionItemCredit,
                      idx === Math.min(transactions.length, 10) - 1 && styles.transactionItemLast,
                    ]}
                  >
                    <View style={styles.transactionLeft}>
                      <View
                        style={[
                          styles.txIconContainer,
                          isCredit && styles.txIconContainerCredit,
                        ]}
                      >
                        <Text style={styles.txIconText}>{isTransfer ? '⇄' : isCredit ? '↓' : '↑'}</Text>
                      </View>
                      <View style={styles.txDetails}>
                        <Text style={styles.txTitle}>
                          {tx.description || fallbackTitle}
                        </Text>
                        <Text style={styles.txSubtitle}>
                          {tx.transaction_type} • {dateStr}
                        </Text>
                      </View>
                    </View>

                    <View style={styles.transactionRight}>
                      <Text
                        style={[
                          styles.txAmount,
                          isTransfer
                            ? { color: colors.textPrimary }
                            : isCredit
                            ? styles.txAmountCredit
                            : styles.txAmountDebit,
                        ]}
                      >
                        {amountStr}
                      </Text>
                      <Text
                        style={[
                          styles.txBadge,
                          isCredit && styles.txBadgeCredit,
                        ]}
                      >
                        {tx.status}
                      </Text>
                    </View>
                  </View>
                );
              })
            )}
          </View>

          <TouchableOpacity
            style={styles.viewAllBtn}
            onPress={onNavigateToTransactions || onNavigateToPayments}
            activeOpacity={0.7}
          >
            <Text style={styles.viewAllText}>View all transactions →</Text>
          </TouchableOpacity>
        </View>
      </ScrollView>

      {/* In-App Notifications Modal */}
      <NotificationsModal
        visible={showNotificationsModal}
        onClose={() => setShowNotificationsModal(false)}
        onUnreadCountChange={setUnreadCount}
      />

      {/* Budgets & Recurring Bills Management Modal */}
      <BudgetsRecurringModal
        visible={showBudgetsModal}
        onClose={() => {
          setShowBudgetsModal(false);
          void fetchData();
        }}
      />

      {/* Runtime Server URL Override Modal */}
      <ServerUrlModal
        visible={showServerUrlModal}
        onClose={() => setShowServerUrlModal(false)}
        onUrlApplied={() => void fetchData()}
      />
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
      flexDirection: 'row',
      alignItems: 'center',
      justifyContent: 'space-between',
      paddingHorizontal: Spacing.margin,
      paddingVertical: 12,
      borderBottomWidth: 1,
      borderBottomColor: colors.border,
      backgroundColor: colors.surfaceDim,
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
      gap: 6,
    },
    themeToggleBtn: {
      flexDirection: 'row',
      alignItems: 'center',
      backgroundColor: colors.surfaceContainerHigh,
      borderWidth: 1,
      borderColor: colors.border,
      paddingHorizontal: 7,
      paddingVertical: 4,
      borderRadius: Radii.full,
      gap: 3,
    },
    themeToggleIcon: {
      fontSize: 11,
    },
    themeToggleText: {
      ...Typography.labelCaps,
      fontSize: 9,
      color: colors.textPrimary,
      fontWeight: '700',
    },
    sandboxPill: {
      backgroundColor: colors.surfaceContainer,
      paddingHorizontal: 7,
      paddingVertical: 4,
      borderRadius: Radii.full,
    },
    sandboxText: {
      ...Typography.labelCaps,
      fontSize: 9,
      color: colors.textSecondary,
    },
    healthCheckBtn: {
      flexDirection: 'row',
      alignItems: 'center',
      backgroundColor: colors.surfaceContainer,
      borderWidth: 1,
      borderColor: colors.border,
      paddingHorizontal: 7,
      paddingVertical: 4,
      borderRadius: Radii.full,
      gap: 4,
    },
    healthCheckBtnConnected: {
      borderColor: colors.primary,
    },
    healthIndicatorDot: {
      width: 6,
      height: 6,
      borderRadius: 3,
      backgroundColor: colors.textMuted,
    },
    healthDotGreen: {
      backgroundColor: colors.primary,
    },
    healthDotRed: {
      backgroundColor: colors.error,
    },
    healthCheckBtnText: {
      ...Typography.labelCaps,
      fontSize: 9,
      color: colors.textSecondary,
    },
    notificationBtn: {
      position: 'relative',
      width: 32,
      height: 32,
      borderRadius: 16,
      backgroundColor: colors.surfaceContainer,
      alignItems: 'center',
      justifyContent: 'center',
    },
    notificationIcon: {
      fontSize: 14,
    },
    notificationDot: {
      position: 'absolute',
      top: 6,
      right: 6,
      width: 7,
      height: 7,
      borderRadius: 4,
      backgroundColor: colors.primary,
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
      paddingTop: Spacing.md,
      gap: Spacing.md,
    },
    welcomeBanner: {
      gap: Spacing.xs,
    },
    bannerTopRow: {
      flexDirection: 'row',
      alignItems: 'center',
      justifyContent: 'space-between',
    },
    demoPill: {
      flexDirection: 'row',
      alignItems: 'center',
      backgroundColor: colors.surfaceContainer,
      paddingHorizontal: 10,
      paddingVertical: 4,
      borderRadius: Radii.full,
      gap: 6,
    },
    pulseDot: {
      width: 6,
      height: 6,
      borderRadius: 3,
      backgroundColor: colors.primary,
    },
    demoPillText: {
      ...Typography.labelCaps,
      color: colors.onSurfaceVariant,
    },
    dateText: {
      ...Typography.bodySm,
      color: colors.textSecondary,
    },
    greetingContainer: {
      marginTop: 4,
    },
    greetingTitle: {
      ...Typography.headlineMd,
      color: colors.textPrimary,
      fontWeight: '700',
    },
    healthScoreRow: {
      flexDirection: 'row',
      alignItems: 'center',
      marginTop: 2,
      gap: 4,
    },
    verifiedCheck: {
      color: colors.primary,
      fontSize: 14,
      fontWeight: '700',
    },
    healthScoreText: {
      ...Typography.bodySm,
      color: colors.textSecondary,
    },
    healthScoreValue: {
      ...Typography.labelMd,
      color: colors.primary,
      fontWeight: '600',
    },
    heroCard: {
      backgroundColor: colors.card,
      borderRadius: Radii.lg,
      padding: Spacing.md,
      borderWidth: 1,
      borderColor: colors.cardBorder,
      gap: Spacing.sm,
      shadowColor: colors.shadowColor,
      shadowOffset: { width: 0, height: 4 },
      shadowOpacity: isDark ? 0.3 : 0.05,
      shadowRadius: 12,
      elevation: 3,
    },
    heroHeader: {
      flexDirection: 'row',
      alignItems: 'center',
      justifyContent: 'space-between',
    },
    heroLabel: {
      ...Typography.bodySm,
      color: colors.textSecondary,
      fontWeight: '500',
    },
    deltaPill: {
      backgroundColor: colors.primaryContainerBg,
      paddingHorizontal: 8,
      paddingVertical: 3,
      borderRadius: Radii.full,
    },
    deltaText: {
      ...Typography.labelSm,
      color: colors.primary,
      fontWeight: '600',
    },
    heroAmount: {
      ...Typography.currencyDisplay,
      color: colors.textPrimary,
      fontWeight: '700',
    },
    sparklineContainer: {
      height: 36,
      justifyContent: 'center',
      marginVertical: 4,
    },
    sparklineTrack: {
      flexDirection: 'row',
      alignItems: 'flex-end',
      height: '100%',
      gap: 8,
    },
    sparklineBar: {
      flex: 1,
      backgroundColor: colors.primary,
      opacity: isDark ? 0.7 : 0.5,
      borderRadius: Radii.xs,
    },
    subBalancesGrid: {
      flexDirection: 'row',
      gap: Spacing.sm,
      paddingTop: 8,
    },
    subBalanceBox: {
      flex: 1,
      backgroundColor: colors.surfaceContainer,
      borderRadius: Radii.md,
      padding: 10,
    },
    subBalanceHeader: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 6,
    },
    subBalanceIcon: {
      fontSize: 14,
    },
    subBalanceLabel: {
      ...Typography.labelSm,
      color: colors.textSecondary,
    },
    subBalanceAmount: {
      ...Typography.currencyBody,
      color: colors.textPrimary,
      marginTop: 4,
    },
    subBalanceSubtext: {
      ...Typography.labelCaps,
      color: colors.textMuted,
      marginTop: 2,
    },
    quickActionsGrid: {
      flexDirection: 'row',
      justifyContent: 'space-around',
      paddingHorizontal: 4,
    },
    quickActionItem: {
      alignItems: 'center',
      gap: 6,
    },
    quickActionCircle: {
      width: 48,
      height: 48,
      borderRadius: 24,
      backgroundColor: colors.surfaceContainer,
      borderWidth: 1,
      borderColor: colors.border,
      alignItems: 'center',
      justifyContent: 'center',
    },
    sendActionCircle: {
      backgroundColor: colors.primary,
      borderColor: colors.primary,
    },
    sendActionIcon: {
      color: colors.onPrimary,
      fontSize: 22,
      fontWeight: '700',
    },
    sendActionLabel: {
      fontWeight: '700',
      color: colors.primary,
    },
    quickActionIcon: {
      color: colors.textPrimary,
      fontSize: 20,
    },
    quickActionLabel: {
      ...Typography.labelSm,
      color: colors.textPrimary,
      fontWeight: '500',
    },
    aiInsightCard: {
      backgroundColor: colors.card,
      borderRadius: Radii.lg,
      padding: Spacing.md,
      borderWidth: 1,
      borderColor: isDark ? 'rgba(129, 140, 248, 0.25)' : 'rgba(99, 102, 241, 0.2)',
      position: 'relative',
      overflow: 'hidden',
      gap: Spacing.xs,
      shadowColor: colors.shadowColor,
      shadowOffset: { width: 0, height: 4 },
      shadowOpacity: isDark ? 0.3 : 0.05,
      shadowRadius: 10,
      elevation: 2,
    },
    aiInsightGlow: {
      position: 'absolute',
      top: -30,
      right: -30,
      width: 80,
      height: 80,
      borderRadius: 40,
      backgroundColor: colors.secondaryContainerBg,
      opacity: 0.6,
    },
    aiInsightHeader: {
      flexDirection: 'row',
      alignItems: 'center',
      justifyContent: 'space-between',
    },
    aiBadge: {
      flexDirection: 'row',
      alignItems: 'center',
      backgroundColor: colors.secondaryContainerBg,
      paddingHorizontal: 8,
      paddingVertical: 3,
      borderRadius: Radii.full,
      gap: 4,
    },
    aiBadgeSparkle: {
      fontSize: 12,
    },
    aiBadgeText: {
      ...Typography.labelCaps,
      color: colors.accentLavender,
    },
    aiProjectedText: {
      ...Typography.labelCaps,
      color: colors.secondary,
    },
    aiTitle: {
      ...Typography.headlineSm,
      color: colors.textPrimary,
      marginTop: 4,
    },
    aiDescription: {
      ...Typography.bodyMd,
      color: colors.textSecondary,
      lineHeight: 20,
    },
    aiActionRow: {
      flexDirection: 'row',
      alignItems: 'center',
      justifyContent: 'space-between',
      paddingTop: 6,
    },
    aiReviewBtn: {
      backgroundColor: colors.secondaryContainerBg,
      paddingHorizontal: 14,
      paddingVertical: 7,
      borderRadius: Radii.full,
      borderWidth: 1,
      borderColor: colors.accentLavender,
    },
    aiReviewBtnText: {
      ...Typography.labelMd,
      color: colors.accentLavender,
      fontWeight: '600',
    },
    zeroLockInText: {
      ...Typography.bodySm,
      color: colors.textMuted,
    },
    cashFlowCard: {
      backgroundColor: colors.card,
      borderRadius: Radii.lg,
      padding: Spacing.md,
      gap: Spacing.sm,
      borderWidth: 1,
      borderColor: colors.cardBorder,
    },
    cashFlowHeader: {
      flexDirection: 'row',
      alignItems: 'center',
      justifyContent: 'space-between',
    },
    cashFlowTitle: {
      ...Typography.headlineSm,
      color: colors.textPrimary,
    },
    cashFlowPill: {
      backgroundColor: colors.primaryContainerBg,
      paddingHorizontal: 8,
      paddingVertical: 3,
      borderRadius: Radii.full,
    },
    cashFlowPillText: {
      ...Typography.labelSm,
      color: colors.primary,
      fontWeight: '600',
    },
    metricsRow: {
      flexDirection: 'row',
      justifyContent: 'space-between',
      paddingVertical: 4,
    },
    metricCol: {
      flex: 1,
    },
    metricLabel: {
      ...Typography.labelCaps,
      color: colors.textSecondary,
    },
    metricValue: {
      ...Typography.bodyMd,
      fontWeight: '700',
      marginTop: 2,
    },
    progressBarWrapper: {
      gap: 6,
      paddingTop: 4,
    },
    progressTrack: {
      height: 8,
      borderRadius: Radii.full,
      backgroundColor: colors.surfaceContainerHigh,
      flexDirection: 'row',
      overflow: 'hidden',
    },
    progressFillSavings: {
      height: '100%',
    },
    progressFillExpense: {
      opacity: 0.8,
      height: '100%',
    },
    progressLegendRow: {
      flexDirection: 'row',
      justifyContent: 'space-between',
    },
    progressLegendText: {
      ...Typography.labelCaps,
      color: colors.textMuted,
    },
    goalCard: {
      backgroundColor: colors.card,
      borderRadius: Radii.lg,
      padding: Spacing.md,
      borderWidth: 1,
      borderColor: colors.cardBorder,
      gap: Spacing.sm,
    },
    goalHeaderRow: {
      flexDirection: 'row',
      alignItems: 'center',
      justifyContent: 'space-between',
    },
    goalTitleContainer: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 8,
    },
    goalIconContainer: {
      width: 34,
      height: 34,
      borderRadius: 17,
      backgroundColor: colors.surfaceContainer,
      alignItems: 'center',
      justifyContent: 'center',
    },
    goalIcon: {
      fontSize: 16,
    },
    goalTitle: {
      ...Typography.headlineSm,
      color: colors.textPrimary,
    },
    goalSubtitle: {
      ...Typography.bodySm,
      color: colors.textSecondary,
    },
    goalPercent: {
      ...Typography.headlineSm,
      color: colors.primary,
      fontWeight: '700',
    },
    goalProgressTrack: {
      height: 9,
      borderRadius: Radii.full,
      backgroundColor: colors.surfaceContainerHigh,
      overflow: 'hidden',
    },
    goalProgressFill: {
      height: '100%',
      borderRadius: Radii.full,
    },
    goalAmountsRow: {
      flexDirection: 'row',
      justifyContent: 'space-between',
    },
    goalSavedAmount: {
      ...Typography.bodySm,
      color: colors.textPrimary,
      fontWeight: '500',
    },
    goalTargetAmount: {
      ...Typography.bodySm,
      color: colors.textSecondary,
    },
    mandateBox: {
      flexDirection: 'row',
      justifyContent: 'space-between',
      alignItems: 'center',
      backgroundColor: colors.surfaceContainer,
      paddingHorizontal: 12,
      paddingVertical: 8,
      borderRadius: Radii.md,
      marginTop: 4,
    },
    mandateLabel: {
      ...Typography.labelSm,
      color: colors.textSecondary,
    },
    mandateValue: {
      ...Typography.labelMd,
      color: colors.textPrimary,
      fontWeight: '600',
    },
    recentSection: {
      gap: Spacing.sm,
      marginTop: 4,
    },
    recentHeader: {
      flexDirection: 'row',
      justifyContent: 'space-between',
      alignItems: 'center',
      paddingHorizontal: 2,
    },
    recentTitle: {
      ...Typography.headlineSm,
      color: colors.textPrimary,
    },
    recentMonthBadge: {
      ...Typography.labelCaps,
      color: colors.textSecondary,
    },
    transactionsContainer: {
      backgroundColor: colors.card,
      borderRadius: Radii.lg,
      borderWidth: 1,
      borderColor: colors.cardBorder,
      overflow: 'hidden',
    },
    transactionItem: {
      flexDirection: 'row',
      alignItems: 'center',
      justifyContent: 'space-between',
      padding: 14,
      borderBottomWidth: 1,
      borderBottomColor: colors.border,
    },
    transactionItemCredit: {
      backgroundColor: colors.primaryContainerBg,
    },
    transactionItemLast: {
      borderBottomWidth: 0,
    },
    transactionLeft: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 12,
    },
    txIconContainer: {
      width: 38,
      height: 38,
      borderRadius: 19,
      backgroundColor: colors.surfaceContainerHigh,
      alignItems: 'center',
      justifyContent: 'center',
    },
    txIconContainerCredit: {
      backgroundColor: colors.primaryContainerBg,
    },
    txIconText: {
      fontSize: 16,
    },
    txDetails: {
      gap: 2,
    },
    txTitle: {
      ...Typography.bodyMd,
      color: colors.textPrimary,
      fontWeight: '600',
    },
    txSubtitle: {
      ...Typography.bodySm,
      color: colors.textSecondary,
    },
    transactionRight: {
      alignItems: 'flex-end',
      gap: 2,
    },
    txAmount: {
      ...Typography.currencyBody,
      fontWeight: '700',
    },
    txAmountDebit: {
      color: colors.textPrimary,
    },
    txAmountCredit: {
      color: colors.primary,
    },
    txBadge: {
      ...Typography.labelCaps,
      color: colors.textMuted,
    },
    txBadgeCredit: {
      color: colors.primary,
    },
    viewAllBtn: {
      alignItems: 'center',
      paddingVertical: 10,
    },
    viewAllText: {
      ...Typography.labelMd,
      color: colors.textSecondary,
      fontWeight: '600',
    },
  });
