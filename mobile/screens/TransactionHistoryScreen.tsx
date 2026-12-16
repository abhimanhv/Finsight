import React, { useMemo, useState } from 'react';
import {
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Radii, Spacing, Typography, useTheme, ThemeColors } from '../theme';
import { Transaction } from '../store/financialStore';
import type { AuthoritativeCashflow } from './TransactionsFlowCoordinator';

function formatPaise(paise: number): string {
  const sign = paise < 0 ? '-' : '';
  return `${sign}₹${(Math.abs(paise) / 100).toLocaleString('en-IN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

function formatMonthLabel(monthKey?: string): string {
  if (monthKey) {
    const [year, month] = monthKey.split('-').map(Number);
    if (year && month) {
      const d = new Date(Date.UTC(year, month - 1, 1));
      return d.toLocaleString('en-IN', { month: 'long', year: 'numeric', timeZone: 'UTC' }).toUpperCase() + ' CASH FLOW';
    }
  }
  return new Date().toLocaleString('en-IN', { month: 'long', year: 'numeric' }).toUpperCase() + ' CASH FLOW';
}

interface TransactionHistoryScreenProps {
  transactions: Transaction[];
  cashflow?: AuthoritativeCashflow | null;
  onSelectTransaction: (tx: Transaction) => void;
  onBack?: () => void;
}

export default function TransactionHistoryScreen({
  transactions,
  cashflow,
  onSelectTransaction,
  onBack,
}: TransactionHistoryScreenProps) {
  const insets = useSafeAreaInsets();
  const { colors, isDark } = useTheme();
  const styles = useMemo(() => getStyles(colors, isDark), [colors, isDark]);

  const [searchQuery, setSearchQuery] = useState('');
  const [filterType, setFilterType] = useState<'all' | 'expenses' | 'income' | 'transfers'>('all');

  const creditTxs = transactions.filter((t) => !t.isTransfer && t.isCredit);
  const debitTxs = transactions.filter((t) => !t.isTransfer && !t.isCredit);

  // Prefer backend-authoritative monthly cashflow; fallback excludes internal transfers and keeps paise precision
  const totalIncomePaise =
    cashflow?.inflow_paise ??
    creditTxs.reduce((sum, t) => sum + t.amountPaise, 0);

  const totalExpensesPaise =
    cashflow?.outflow_paise ??
    debitTxs.reduce((sum, t) => sum + t.amountPaise, 0);

  const netFlowPaise =
    cashflow?.net_savings_paise ?? (totalIncomePaise - totalExpensesPaise);

  const savingsPct =
    cashflow != null
      ? cashflow.savings_rate_pct.toFixed(1)
      : totalIncomePaise > 0
      ? ((netFlowPaise / totalIncomePaise) * 100).toFixed(1)
      : '0.0';

  const spentPct =
    totalIncomePaise > 0
      ? ((totalExpensesPaise / totalIncomePaise) * 100).toFixed(1)
      : totalExpensesPaise > 0
      ? '100.0'
      : '0.0';

  const spentFlex =
    totalIncomePaise > 0
      ? Math.min(1, Math.max(0, totalExpensesPaise / totalIncomePaise))
      : totalExpensesPaise > 0
      ? 1
      : 0.5;
  const savedFlex =
    totalIncomePaise > 0
      ? Math.max(0, 1 - spentFlex)
      : totalExpensesPaise > 0
      ? 0
      : 0.5;

  // Filtered list
  const filtered = transactions.filter((tx) => {
    const matchesSearch =
      tx.title.toLowerCase().includes(searchQuery.toLowerCase()) ||
      tx.subtitle.toLowerCase().includes(searchQuery.toLowerCase()) ||
      tx.category.toLowerCase().includes(searchQuery.toLowerCase());

    if (!matchesSearch) return false;

    if (filterType === 'expenses') return !tx.isTransfer && !tx.isCredit;
    if (filterType === 'income') return !tx.isTransfer && tx.isCredit;
    if (filterType === 'transfers') {
      return Boolean(tx.isTransfer) || tx.badge === 'TRANSFER' || tx.badge === 'UPI_PAYMENT' || tx.badge === 'UPI_RECEIPT';
    }
    return true;
  });

  return (
    <View style={[styles.screenContainer, { paddingTop: insets.top }]}>
      {/* Header */}
      <View style={styles.header}>
        {onBack ? (
          <TouchableOpacity style={styles.backBtn} onPress={onBack} activeOpacity={0.7}>
            <Text style={styles.backBtnText}>←</Text>
          </TouchableOpacity>
        ) : (
          <View style={styles.logoBadge}>
            <Text style={styles.logoGlyph}>❖</Text>
          </View>
        )}
        <Text style={styles.headerTitle}>Transaction History</Text>
        <View style={styles.sandboxPill}>
          <Text style={styles.sandboxText}>SANDBOX</Text>
        </View>
      </View>

      <ScrollView
        contentContainerStyle={[styles.scrollContent, { paddingBottom: insets.bottom + 90 }]}
        showsVerticalScrollIndicator={false}
      >
        {/* Monthly Summary Overview Card */}
        <View style={styles.summaryCard}>
          <View style={styles.summaryTopRow}>
            <View style={styles.monthBadge}>
              <Text style={styles.calendarIcon}>📅</Text>
              <Text style={styles.monthBadgeText}>{formatMonthLabel(cashflow?.month_key)}</Text>
            </View>
            <View style={styles.reconciledPill}>
              <View style={styles.reconciledDot} />
              <Text style={styles.reconciledPillText}>SIMULATED RECONCILED</Text>
            </View>
          </View>

          <View style={styles.metricsGrid}>
            <View style={styles.metricItem}>
              <Text style={styles.metricLabel}>INCOME</Text>
              <Text style={[styles.metricValue, { color: colors.primary }]}>
                +{formatPaise(totalIncomePaise)}
              </Text>
              <Text style={styles.metricSub}>
                {cashflow ? 'Monthly inflow' : `${creditTxs.length} Credit${creditTxs.length === 1 ? '' : 's'}`}
              </Text>
            </View>

            <View style={styles.metricItem}>
              <Text style={styles.metricLabel}>EXPENSES</Text>
              <Text style={[styles.metricValue, { color: colors.error }]}>
                -{formatPaise(totalExpensesPaise)}
              </Text>
              <Text style={styles.metricSub}>
                {cashflow ? 'Monthly outflow' : `${debitTxs.length} Debit${debitTxs.length === 1 ? '' : 's'}`}
              </Text>
            </View>

            <View style={styles.metricItem}>
              <Text style={styles.metricLabel}>NET SURPLUS</Text>
              <Text style={[styles.metricValue, { color: colors.textPrimary }]}>
                {(netFlowPaise > 0 ? '+' : '') + formatPaise(netFlowPaise)}
              </Text>
              <Text style={styles.metricSub}>{savingsPct}% Saved</Text>
            </View>
          </View>

          {/* Cash flow ratio bar */}
          <View style={styles.ratioBarContainer}>
            <View style={styles.ratioTrack}>
              <View
                style={[
                  styles.ratioFillSpent,
                  { flex: spentFlex, backgroundColor: colors.error },
                ]}
              />
              <View
                style={[
                  styles.ratioFillSaved,
                  { flex: savedFlex, backgroundColor: colors.primary },
                ]}
              />
            </View>
            <View style={styles.ratioLabelsRow}>
              <Text style={styles.ratioLabelText}>Outflow ({spentPct}%)</Text>
              <Text style={styles.ratioLabelText}>Retained ({savingsPct}%)</Text>
            </View>
          </View>
        </View>

        {/* Search Bar */}
        <View style={styles.searchBar}>
          <Text style={styles.searchIcon}>🔍</Text>
          <TextInput
            style={styles.searchInput}
            placeholder="Search by merchant, category, or note..."
            placeholderTextColor={colors.textMuted}
            value={searchQuery}
            onChangeText={setSearchQuery}
          />
          {searchQuery ? (
            <TouchableOpacity onPress={() => setSearchQuery('')}>
              <Text style={styles.clearSearchText}>✕</Text>
            </TouchableOpacity>
          ) : null}
        </View>

        {/* Filter Chips */}
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.filtersScroll}>
          {(['all', 'expenses', 'income', 'transfers'] as const).map((type) => {
            const isActive = filterType === type;
            const labels: Record<string, string> = {
              all: 'All Transactions',
              expenses: 'Outflows Only',
              income: 'Credits Only',
              transfers: 'P2P Transfers',
            };
            return (
              <TouchableOpacity
                key={type}
                style={[
                  styles.filterChip,
                  isActive && styles.filterChipActive,
                ]}
                onPress={() => setFilterType(type)}
                activeOpacity={0.7}
              >
                <Text
                  style={[
                    styles.filterChipText,
                    isActive && styles.filterChipTextActive,
                  ]}
                >
                  {labels[type]}
                </Text>
              </TouchableOpacity>
            );
          })}
        </ScrollView>

        {/* Transactions List */}
        <View style={styles.listSection}>
          <View style={styles.listHeaderRow}>
            <Text style={styles.listHeaderTitle}>Recent Ledger Entries</Text>
            <Text style={styles.listCountText}>{filtered.length} entries</Text>
          </View>

          <View style={styles.transactionsContainer}>
            {filtered.map((tx, idx) => (
              <TouchableOpacity
                key={tx.id}
                style={[
                  styles.txRow,
                  tx.isCredit && styles.txRowCredit,
                  idx === filtered.length - 1 && styles.txRowLast,
                ]}
                onPress={() => onSelectTransaction(tx)}
                activeOpacity={0.7}
              >
                <View style={styles.txLeft}>
                  <View
                    style={[
                      styles.txAvatar,
                      tx.isCredit && styles.txAvatarCredit,
                    ]}
                  >
                    <Text style={styles.txAvatarGlyph}>{tx.iconSymbol}</Text>
                  </View>

                  <View style={styles.txMeta}>
                    <Text style={styles.txTitle}>{tx.title}</Text>
                    <Text style={styles.txSubtitle}>
                      {tx.category} • {tx.dateStr}
                    </Text>
                  </View>
                </View>

                <View style={styles.txRight}>
                  <Text
                    style={[
                      styles.txAmount,
                      tx.isTransfer
                        ? styles.txAmountDebit
                        : tx.isCredit
                        ? styles.txAmountCredit
                        : styles.txAmountDebit,
                    ]}
                  >
                    {tx.isTransfer ? '' : tx.isCredit ? '+' : '-'}
                    {formatPaise(tx.amountPaise)}
                  </Text>
                  <View style={styles.txBadgeBox}>
                    <Text
                      style={[
                        styles.txBadgeText,
                        tx.isCredit && styles.txBadgeTextCredit,
                      ]}
                    >
                      {tx.badge}
                    </Text>
                  </View>
                </View>
              </TouchableOpacity>
            ))}

            {filtered.length === 0 ? (
              <View style={styles.emptyState}>
                <Text style={styles.emptyText}>No matching transactions found.</Text>
              </View>
            ) : null}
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
    headerTitle: {
      ...Typography.headlineSm,
      color: colors.textPrimary,
      fontWeight: '700',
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
    scrollContent: {
      paddingHorizontal: Spacing.margin,
      paddingTop: Spacing.sm,
      gap: Spacing.sm,
    },
    summaryCard: {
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
    summaryTopRow: {
      flexDirection: 'row',
      justifyContent: 'space-between',
      alignItems: 'center',
    },
    monthBadge: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 6,
    },
    calendarIcon: {
      fontSize: 13,
    },
    monthBadgeText: {
      ...Typography.labelCaps,
      color: colors.textSecondary,
      letterSpacing: 0.8,
    },
    reconciledPill: {
      flexDirection: 'row',
      alignItems: 'center',
      backgroundColor: colors.surfaceContainer,
      paddingHorizontal: 8,
      paddingVertical: 3,
      borderRadius: Radii.full,
      gap: 5,
    },
    reconciledDot: {
      width: 5,
      height: 5,
      borderRadius: 2.5,
      backgroundColor: colors.primary,
    },
    reconciledPillText: {
      ...Typography.labelCaps,
      fontSize: 9,
      color: colors.onSurfaceVariant,
    },
    metricsGrid: {
      flexDirection: 'row',
      justifyContent: 'space-between',
      paddingVertical: 4,
    },
    metricItem: {
      flex: 1,
    },
    metricLabel: {
      ...Typography.labelCaps,
      color: colors.textMuted,
    },
    metricValue: {
      ...Typography.bodyMd,
      fontWeight: '700',
      marginTop: 2,
    },
    metricSub: {
      ...Typography.labelCaps,
      color: colors.textMuted,
      marginTop: 2,
    },
    ratioBarContainer: {
      gap: 6,
      paddingTop: 4,
    },
    ratioTrack: {
      height: 7,
      borderRadius: Radii.full,
      backgroundColor: colors.surfaceContainerHigh,
      flexDirection: 'row',
      overflow: 'hidden',
    },
    ratioFillSpent: {
      height: '100%',
      opacity: 0.8,
    },
    ratioFillSaved: {
      height: '100%',
    },
    ratioLabelsRow: {
      flexDirection: 'row',
      justifyContent: 'space-between',
    },
    ratioLabelText: {
      ...Typography.labelCaps,
      color: colors.textMuted,
    },
    searchBar: {
      flexDirection: 'row',
      alignItems: 'center',
      backgroundColor: colors.card,
      borderRadius: Radii.md,
      paddingHorizontal: 12,
      paddingVertical: 8,
      borderWidth: 1,
      borderColor: colors.border,
      gap: 8,
    },
    searchIcon: {
      fontSize: 14,
    },
    searchInput: {
      flex: 1,
      ...Typography.bodyMd,
      color: colors.textPrimary,
    },
    clearSearchText: {
      color: colors.textSecondary,
      fontSize: 14,
      paddingHorizontal: 4,
    },
    filtersScroll: {
      flexDirection: 'row',
      gap: 8,
    },
    filterChip: {
      backgroundColor: colors.surfaceContainer,
      paddingHorizontal: 12,
      paddingVertical: 6,
      borderRadius: Radii.full,
      borderWidth: 1,
      borderColor: colors.cardBorder,
    },
    filterChipActive: {
      backgroundColor: colors.primary,
      borderColor: colors.primary,
    },
    filterChipText: {
      ...Typography.labelSm,
      color: colors.textSecondary,
      fontWeight: '600',
    },
    filterChipTextActive: {
      color: colors.onPrimary,
    },
    listSection: {
      gap: 8,
      marginTop: 4,
    },
    listHeaderRow: {
      flexDirection: 'row',
      justifyContent: 'space-between',
      paddingHorizontal: 2,
    },
    listHeaderTitle: {
      ...Typography.headlineSm,
      color: colors.textPrimary,
    },
    listCountText: {
      ...Typography.bodySm,
      color: colors.textMuted,
    },
    transactionsContainer: {
      backgroundColor: colors.card,
      borderRadius: Radii.lg,
      borderWidth: 1,
      borderColor: colors.cardBorder,
      overflow: 'hidden',
    },
    txRow: {
      flexDirection: 'row',
      justifyContent: 'space-between',
      alignItems: 'center',
      padding: 12,
      borderBottomWidth: 1,
      borderBottomColor: colors.border,
    },
    txRowCredit: {
      backgroundColor: colors.primaryContainerBg,
    },
    txRowLast: {
      borderBottomWidth: 0,
    },
    txLeft: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 10,
      flex: 1,
    },
    txAvatar: {
      width: 38,
      height: 38,
      borderRadius: 19,
      backgroundColor: colors.surfaceContainerHigh,
      alignItems: 'center',
      justifyContent: 'center',
    },
    txAvatarCredit: {
      backgroundColor: colors.primaryContainerBg,
    },
    txAvatarGlyph: {
      fontSize: 16,
    },
    txMeta: {
      flex: 1,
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
    txRight: {
      alignItems: 'flex-end',
      gap: 3,
    },
    txAmount: {
      ...Typography.currencyBody,
      fontWeight: '700',
    },
    txAmountCredit: {
      color: colors.primary,
    },
    txAmountDebit: {
      color: colors.textPrimary,
    },
    txBadgeBox: {
      backgroundColor: colors.surfaceContainer,
      paddingHorizontal: 6,
      paddingVertical: 2,
      borderRadius: 4,
    },
    txBadgeText: {
      ...Typography.labelCaps,
      fontSize: 9,
      color: colors.textMuted,
    },
    txBadgeTextCredit: {
      color: colors.primary,
    },
    emptyState: {
      padding: 24,
      alignItems: 'center',
    },
    emptyText: {
      ...Typography.bodySm,
      color: colors.textMuted,
    },
  });
