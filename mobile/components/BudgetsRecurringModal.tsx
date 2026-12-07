import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ActivityIndicator,
  Alert,
  Modal,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Radii, Spacing, Typography, useTheme, ThemeColors } from '../theme';
import { authenticatedGet, authenticatedPost, authenticatedRequest } from '../services/auth';
import { ApiError } from '../services/api';

interface Budget {
  id: string;
  category_name: string;
  month_key: string;
  limit_paise: number;
  alert_threshold_pct: number;
  spent_paise: number;
  remaining_paise: number;
  utilization_pct: number;
  is_over_threshold: boolean;
}

interface Recurring {
  id: string;
  title: string;
  category_name: string;
  amount_paise: number;
  cadence: string;
  next_due_date: string;
  is_active: boolean;
}

interface Category {
  id: string;
  name: string;
  kind: string;
  icon_symbol: string | null;
}

interface BudgetsRecurringModalProps {
  visible: boolean;
  onClose: () => void;
}

export default function BudgetsRecurringModal({ visible, onClose }: BudgetsRecurringModalProps) {
  const insets = useSafeAreaInsets();
  const { colors, isDark } = useTheme();
  const styles = useMemo(() => getStyles(colors, isDark), [colors, isDark]);

  const [activeTab, setActiveTab] = useState<'budgets' | 'recurring'>('budgets');
  const [budgets, setBudgets] = useState<Budget[]>([]);
  const [recurring, setRecurring] = useState<Recurring[]>([]);
  const [categories, setCategories] = useState<Category[]>([]);
  const [loading, setLoading] = useState(true);

  // New Budget Form State
  const [showAddBudget, setShowAddBudget] = useState(false);
  const [selectedCategory, setSelectedCategory] = useState('Food');
  const [budgetLimitStr, setBudgetLimitStr] = useState('10,000');
  const [thresholdStr, setThresholdStr] = useState('80');

  // New Recurring Bill State
  const [showAddRecurring, setShowAddRecurring] = useState(false);
  const [recTitle, setRecTitle] = useState('');
  const [recCategory, setRecCategory] = useState('Utilities');
  const [recAmountStr, setRecAmountStr] = useState('1,500');
  const [recCadence, setRecCadence] = useState<'weekly' | 'monthly' | 'yearly'>('monthly');

  const currentMonth = useMemo(() => {
    const d = new Date();
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
  }, []);

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      const [bData, rData, cData] = await Promise.all([
        authenticatedGet<Budget[]>(`/budgets?month=${currentMonth}`),
        authenticatedGet<Recurring[]>('/recurring'),
        authenticatedGet<Category[]>('/categories'),
      ]);
      setBudgets(bData);
      setRecurring(rData);
      setCategories(cData);
      if (cData.length > 0 && !selectedCategory) {
        setSelectedCategory(cData[0].name);
      }
    } catch {
      // Keep silent on background failure
    } finally {
      setLoading(false);
    }
  }, [currentMonth, selectedCategory]);

  useEffect(() => {
    if (visible) {
      void loadData();
    }
  }, [visible, loadData]);

  const parseNumber = (val: string): number => {
    const clean = val.replace(/[^0-9.]/g, '');
    const num = parseFloat(clean);
    return isNaN(num) ? 0 : num;
  };

  const handleCreateBudget = async () => {
    const limit = parseNumber(budgetLimitStr);
    const threshold = parseInt(thresholdStr, 10) || 80;
    if (limit <= 0) {
      Alert.alert('Invalid limit', 'Please enter a budget limit greater than ₹0.');
      return;
    }
    try {
      await authenticatedPost('/budgets', {
        category_name: selectedCategory,
        month_key: currentMonth,
        limit_paise: Math.round(limit * 100),
        alert_threshold_pct: threshold,
      });
      setShowAddBudget(false);
      await loadData();
    } catch (err) {
      Alert.alert('Error', err instanceof ApiError ? err.message : 'Could not create budget.');
    }
  };

  const handleDeleteBudget = async (id: string) => {
    try {
      await authenticatedRequest(`/budgets/${id}`, { method: 'DELETE' });
      await loadData();
    } catch (err) {
      Alert.alert('Error', err instanceof ApiError ? err.message : 'Could not delete budget.');
    }
  };

  const handleCreateRecurring = async () => {
    const amount = parseNumber(recAmountStr);
    if (!recTitle.trim()) {
      Alert.alert('Missing title', 'Please enter a bill or subscription title.');
      return;
    }
    if (amount <= 0) {
      Alert.alert('Invalid amount', 'Please enter an amount greater than ₹0.');
      return;
    }
    try {
      const today = new Date().toISOString().split('T')[0];
      await authenticatedPost('/recurring', {
        title: recTitle.trim(),
        category_name: recCategory,
        amount_paise: Math.round(amount * 100),
        cadence: recCadence,
        next_due_date: today,
      });
      setRecTitle('');
      setShowAddRecurring(false);
      await loadData();
    } catch (err) {
      Alert.alert('Error', err instanceof ApiError ? err.message : 'Could not add recurring bill.');
    }
  };

  const handleToggleRecurring = async (item: Recurring) => {
    try {
      await authenticatedRequest(`/recurring/${item.id}`, {
        method: 'PATCH',
        body: { is_active: !item.is_active },
      });
      await loadData();
    } catch (err) {
      Alert.alert('Error', err instanceof ApiError ? err.message : 'Could not toggle recurring bill.');
    }
  };

  const handleDeleteRecurring = async (id: string) => {
    try {
      await authenticatedRequest(`/recurring/${id}`, { method: 'DELETE' });
      await loadData();
    } catch (err) {
      Alert.alert('Error', err instanceof ApiError ? err.message : 'Could not delete recurring bill.');
    }
  };

  return (
    <Modal visible={visible} animationType="slide" presentationStyle="pageSheet" onRequestClose={onClose}>
      <View style={[styles.container, { paddingTop: insets.top || 16 }]}>
        {/* Header */}
        <View style={styles.header}>
          <TouchableOpacity style={styles.closeBtn} onPress={onClose} activeOpacity={0.7}>
            <Text style={styles.closeBtnText}>✕ Close</Text>
          </TouchableOpacity>
          <Text style={styles.headerTitle}>Budgets & Recurring</Text>
          <View style={styles.headerRightSpacer} />
        </View>

        {/* Tab switcher */}
        <View style={styles.tabBar}>
          <TouchableOpacity
            style={[styles.tabBtn, activeTab === 'budgets' && styles.tabBtnActive]}
            onPress={() => setActiveTab('budgets')}
            activeOpacity={0.8}
          >
            <Text style={[styles.tabBtnText, activeTab === 'budgets' && styles.tabBtnTextActive]}>
              Monthly Budgets ({budgets.length})
            </Text>
          </TouchableOpacity>

          <TouchableOpacity
            style={[styles.tabBtn, activeTab === 'recurring' && styles.tabBtnActive]}
            onPress={() => setActiveTab('recurring')}
            activeOpacity={0.8}
          >
            <Text style={[styles.tabBtnText, activeTab === 'recurring' && styles.tabBtnTextActive]}>
              Recurring Bills ({recurring.length})
            </Text>
          </TouchableOpacity>
        </View>

        <ScrollView
          contentContainerStyle={[styles.scrollContent, { paddingBottom: insets.bottom + 30 }]}
          showsVerticalScrollIndicator={false}
        >
          {loading ? (
            <View style={styles.centerBox}>
              <ActivityIndicator size="small" color={colors.primary} />
            </View>
          ) : activeTab === 'budgets' ? (
            /* Budgets Tab */
            <>
              <View style={styles.actionRow}>
                <Text style={styles.sectionHeaderTitle}>Category Budgets ({currentMonth})</Text>
                <TouchableOpacity
                  style={styles.addSmallBtn}
                  onPress={() => setShowAddBudget(!showAddBudget)}
                  activeOpacity={0.7}
                >
                  <Text style={styles.addSmallBtnText}>{showAddBudget ? '— Cancel' : '+ Set Budget'}</Text>
                </TouchableOpacity>
              </View>

              {showAddBudget && (
                <View style={styles.createCard}>
                  <Text style={styles.cardHeader}>SET CATEGORY LIMIT</Text>
                  <Text style={styles.label}>Select Category</Text>
                  <ScrollView horizontal showsHorizontalScrollIndicator={false} style={{ marginVertical: 6 }}>
                    {categories.map((c) => (
                      <TouchableOpacity
                        key={c.id}
                        style={[styles.catChip, selectedCategory === c.name && styles.catChipActive]}
                        onPress={() => setSelectedCategory(c.name)}
                      >
                        <Text style={[styles.catChipText, selectedCategory === c.name && styles.catChipTextActive]}>
                          {c.icon_symbol || '📁'} {c.name}
                        </Text>
                      </TouchableOpacity>
                    ))}
                  </ScrollView>

                  <Text style={styles.label}>Monthly Limit (₹)</Text>
                  <TextInput
                    style={styles.input}
                    value={budgetLimitStr}
                    onChangeText={setBudgetLimitStr}
                    keyboardType="numeric"
                    placeholder="10,000"
                    placeholderTextColor={colors.textMuted}
                  />

                  <Text style={styles.label}>Alert Threshold (% of limit)</Text>
                  <TextInput
                    style={styles.input}
                    value={thresholdStr}
                    onChangeText={setThresholdStr}
                    keyboardType="numeric"
                    placeholder="80"
                    placeholderTextColor={colors.textMuted}
                  />

                  <TouchableOpacity style={styles.submitBtn} onPress={handleCreateBudget} activeOpacity={0.8}>
                    <Text style={styles.submitBtnText}>Save Budget</Text>
                  </TouchableOpacity>
                </View>
              )}

              {budgets.length === 0 ? (
                <View style={styles.emptyBox}>
                  <Text style={styles.emptyIcon}>📊</Text>
                  <Text style={styles.emptyTitle}>No Budgets Set</Text>
                  <Text style={styles.emptySub}>
                    Set spending limits per category to receive automated budget alerts.
                  </Text>
                </View>
              ) : (
                budgets.map((b) => (
                  <View key={b.id} style={styles.budgetCard}>
                    <View style={styles.budgetTop}>
                      <Text style={styles.budgetName}>{b.category_name}</Text>
                      {b.is_over_threshold ? (
                        <View style={styles.overPill}>
                          <Text style={styles.overPillText}>⚠ {b.utilization_pct}% Used</Text>
                        </View>
                      ) : (
                        <Text style={styles.utilText}>{b.utilization_pct}% used</Text>
                      )}
                    </View>

                    <View style={styles.progressBar}>
                      <View
                        style={[
                          styles.progressFill,
                          {
                            width: `${Math.min(100, b.utilization_pct)}%`,
                            backgroundColor: b.is_over_threshold ? colors.error : colors.primary,
                          },
                        ]}
                      />
                    </View>

                    <View style={styles.budgetMetaRow}>
                      <Text style={styles.budgetMetaText}>
                        Spent: ₹{(b.spent_paise / 100).toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                      </Text>
                      <Text style={styles.budgetMetaText}>
                        Limit: ₹{(b.limit_paise / 100).toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                      </Text>
                    </View>

                    <TouchableOpacity
                      style={styles.delBtn}
                      onPress={() => handleDeleteBudget(b.id)}
                      activeOpacity={0.7}
                    >
                      <Text style={styles.delBtnText}>Delete</Text>
                    </TouchableOpacity>
                  </View>
                ))
              )}
            </>
          ) : (
            /* Recurring Tab */
            <>
              <View style={styles.actionRow}>
                <Text style={styles.sectionHeaderTitle}>Scheduled Bills & Subs</Text>
                <TouchableOpacity
                  style={styles.addSmallBtn}
                  onPress={() => setShowAddRecurring(!showAddRecurring)}
                  activeOpacity={0.7}
                >
                  <Text style={styles.addSmallBtnText}>{showAddRecurring ? '— Cancel' : '+ Add Bill'}</Text>
                </TouchableOpacity>
              </View>

              {showAddRecurring && (
                <View style={styles.createCard}>
                  <Text style={styles.cardHeader}>ADD RECURRING BILL</Text>
                  <Text style={styles.label}>Bill / Subscription Title</Text>
                  <TextInput
                    style={styles.input}
                    value={recTitle}
                    onChangeText={setRecTitle}
                    placeholder="e.g. Netflix, Electricity, Rent"
                    placeholderTextColor={colors.textMuted}
                  />

                  <Text style={styles.label}>Amount (₹)</Text>
                  <TextInput
                    style={styles.input}
                    value={recAmountStr}
                    onChangeText={setRecAmountStr}
                    keyboardType="numeric"
                    placeholder="1,500"
                    placeholderTextColor={colors.textMuted}
                  />

                  <Text style={styles.label}>Frequency Cadence</Text>
                  <View style={styles.cadenceRow}>
                    {(['weekly', 'monthly', 'yearly'] as const).map((cad) => (
                      <TouchableOpacity
                        key={cad}
                        style={[styles.cadChip, recCadence === cad && styles.cadChipActive]}
                        onPress={() => setRecCadence(cad)}
                      >
                        <Text style={[styles.cadChipText, recCadence === cad && styles.cadChipTextActive]}>
                          {cad.charAt(0).toUpperCase() + cad.slice(1)}
                        </Text>
                      </TouchableOpacity>
                    ))}
                  </View>

                  <TouchableOpacity style={styles.submitBtn} onPress={handleCreateRecurring} activeOpacity={0.8}>
                    <Text style={styles.submitBtnText}>Add Scheduled Bill</Text>
                  </TouchableOpacity>
                </View>
              )}

              {recurring.length === 0 ? (
                <View style={styles.emptyBox}>
                  <Text style={styles.emptyIcon}>⏱</Text>
                  <Text style={styles.emptyTitle}>No Recurring Expenses</Text>
                  <Text style={styles.emptySub}>
                    Track your utility bills, subscriptions, and regular mandates here.
                  </Text>
                </View>
              ) : (
                recurring.map((r) => (
                  <View key={r.id} style={styles.recurringCard}>
                    <View style={styles.recLeft}>
                      <View style={styles.recIconCircle}>
                        <Text style={styles.recIconText}>⏱</Text>
                      </View>
                      <View>
                        <Text style={styles.recTitle}>{r.title}</Text>
                        <Text style={styles.recSub}>
                          {r.cadence.toUpperCase()} • {r.category_name}
                        </Text>
                      </View>
                    </View>

                    <View style={styles.recRight}>
                      <Text style={styles.recAmount}>
                        ₹{(r.amount_paise / 100).toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                      </Text>
                      <View style={styles.recActionRow}>
                        <TouchableOpacity
                          style={[styles.statusToggle, r.is_active ? styles.statusActive : styles.statusInactive]}
                          onPress={() => handleToggleRecurring(r)}
                        >
                          <Text style={styles.statusToggleText}>{r.is_active ? 'Active' : 'Paused'}</Text>
                        </TouchableOpacity>
                        <TouchableOpacity onPress={() => handleDeleteRecurring(r.id)} style={{ padding: 4 }}>
                          <Text style={{ color: colors.error, fontSize: 12 }}>✕</Text>
                        </TouchableOpacity>
                      </View>
                    </View>
                  </View>
                ))
              )}
            </>
          )}
        </ScrollView>
      </View>
    </Modal>
  );
}

const getStyles = (colors: ThemeColors, isDark: boolean) =>
  StyleSheet.create({
    container: {
      flex: 1,
      backgroundColor: colors.background,
    },
    header: {
      flexDirection: 'row',
      alignItems: 'center',
      justifyContent: 'space-between',
      paddingHorizontal: Spacing.margin,
      paddingVertical: 14,
      borderBottomWidth: 1,
      borderBottomColor: colors.border,
      backgroundColor: colors.surfaceDim,
    },
    closeBtn: {
      backgroundColor: colors.surfaceContainerHigh,
      paddingHorizontal: 10,
      paddingVertical: 5,
      borderRadius: Radii.full,
    },
    closeBtnText: {
      ...Typography.labelSm,
      color: colors.primary,
      fontWeight: '700',
    },
    headerTitle: {
      ...Typography.headlineSm,
      color: colors.textPrimary,
      fontWeight: '700',
    },
    headerRightSpacer: {
      width: 50,
    },
    tabBar: {
      flexDirection: 'row',
      backgroundColor: colors.surfaceDim,
      paddingHorizontal: Spacing.margin,
      borderBottomWidth: 1,
      borderBottomColor: colors.border,
      gap: 12,
    },
    tabBtn: {
      paddingVertical: 12,
      borderBottomWidth: 2,
      borderBottomColor: 'transparent',
    },
    tabBtnActive: {
      borderBottomColor: colors.primary,
    },
    tabBtnText: {
      ...Typography.labelMd,
      color: colors.textSecondary,
    },
    tabBtnTextActive: {
      color: colors.primary,
      fontWeight: '700',
    },
    scrollContent: {
      padding: Spacing.margin,
      gap: 12,
    },
    actionRow: {
      flexDirection: 'row',
      justifyContent: 'space-between',
      alignItems: 'center',
      marginTop: 4,
    },
    sectionHeaderTitle: {
      ...Typography.labelMd,
      color: colors.textPrimary,
      fontWeight: '700',
    },
    addSmallBtn: {
      backgroundColor: colors.primaryContainerBg,
      paddingHorizontal: 10,
      paddingVertical: 5,
      borderRadius: Radii.md,
    },
    addSmallBtnText: {
      ...Typography.labelSm,
      color: colors.primary,
      fontWeight: '700',
    },
    createCard: {
      backgroundColor: colors.card,
      borderRadius: Radii.lg,
      padding: Spacing.md,
      borderWidth: 1,
      borderColor: colors.cardBorder,
      gap: 6,
    },
    cardHeader: {
      ...Typography.labelCaps,
      color: colors.textSecondary,
      marginBottom: 4,
    },
    label: {
      ...Typography.labelSm,
      color: colors.textSecondary,
      marginTop: 4,
    },
    input: {
      backgroundColor: colors.surfaceContainerLow,
      borderWidth: 1,
      borderColor: colors.border,
      borderRadius: Radii.md,
      paddingHorizontal: 10,
      paddingVertical: 8,
      color: colors.textPrimary,
      ...Typography.bodyMd,
    },
    catChip: {
      backgroundColor: colors.surfaceContainerHigh,
      paddingHorizontal: 10,
      paddingVertical: 6,
      borderRadius: Radii.full,
      marginRight: 6,
    },
    catChipActive: {
      backgroundColor: colors.primaryContainerBg,
      borderWidth: 1,
      borderColor: colors.primary,
    },
    catChipText: {
      ...Typography.labelSm,
      color: colors.textSecondary,
    },
    catChipTextActive: {
      color: colors.primary,
      fontWeight: '700',
    },
    cadenceRow: {
      flexDirection: 'row',
      gap: 8,
      marginVertical: 4,
    },
    cadChip: {
      flex: 1,
      backgroundColor: colors.surfaceContainerHigh,
      paddingVertical: 8,
      alignItems: 'center',
      borderRadius: Radii.md,
    },
    cadChipActive: {
      backgroundColor: colors.primaryContainerBg,
      borderWidth: 1,
      borderColor: colors.primary,
    },
    cadChipText: {
      ...Typography.labelSm,
      color: colors.textSecondary,
    },
    cadChipTextActive: {
      color: colors.primary,
      fontWeight: '700',
    },
    submitBtn: {
      backgroundColor: colors.primary,
      borderRadius: Radii.md,
      paddingVertical: 10,
      alignItems: 'center',
      marginTop: 10,
    },
    submitBtnText: {
      ...Typography.labelSm,
      color: colors.onPrimary,
      fontWeight: '700',
    },
    centerBox: {
      padding: 40,
      alignItems: 'center',
    },
    emptyBox: {
      alignItems: 'center',
      paddingVertical: 60,
      gap: 8,
    },
    emptyIcon: {
      fontSize: 36,
      marginBottom: 8,
    },
    emptyTitle: {
      ...Typography.headlineSm,
      color: colors.textPrimary,
      fontWeight: '600',
    },
    emptySub: {
      ...Typography.bodySm,
      color: colors.textSecondary,
      textAlign: 'center',
      maxWidth: 260,
    },
    budgetCard: {
      backgroundColor: colors.card,
      borderRadius: Radii.lg,
      padding: Spacing.md,
      borderWidth: 1,
      borderColor: colors.cardBorder,
      gap: 8,
    },
    budgetTop: {
      flexDirection: 'row',
      justifyContent: 'space-between',
      alignItems: 'center',
    },
    budgetName: {
      ...Typography.headlineSm,
      fontSize: 16,
      color: colors.textPrimary,
      fontWeight: '700',
    },
    overPill: {
      backgroundColor: 'rgba(239, 68, 68, 0.15)',
      paddingHorizontal: 8,
      paddingVertical: 3,
      borderRadius: Radii.full,
    },
    overPillText: {
      ...Typography.labelCaps,
      color: colors.error,
      fontWeight: '700',
    },
    utilText: {
      ...Typography.labelSm,
      color: colors.textSecondary,
    },
    progressBar: {
      height: 6,
      borderRadius: 3,
      backgroundColor: colors.surfaceContainerHigh,
      overflow: 'hidden',
    },
    progressFill: {
      height: '100%',
      borderRadius: 3,
    },
    budgetMetaRow: {
      flexDirection: 'row',
      justifyContent: 'space-between',
    },
    budgetMetaText: {
      ...Typography.bodySm,
      color: colors.textSecondary,
    },
    delBtn: {
      alignSelf: 'flex-end',
      paddingVertical: 2,
    },
    delBtnText: {
      ...Typography.labelCaps,
      color: colors.textMuted,
    },
    recurringCard: {
      backgroundColor: colors.card,
      borderRadius: Radii.lg,
      padding: Spacing.md,
      borderWidth: 1,
      borderColor: colors.cardBorder,
      flexDirection: 'row',
      justifyContent: 'space-between',
      alignItems: 'center',
    },
    recLeft: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 10,
    },
    recIconCircle: {
      width: 36,
      height: 36,
      borderRadius: 18,
      backgroundColor: colors.surfaceContainerHigh,
      alignItems: 'center',
      justifyContent: 'center',
    },
    recIconText: {
      fontSize: 16,
    },
    recTitle: {
      ...Typography.labelMd,
      color: colors.textPrimary,
      fontWeight: '700',
    },
    recSub: {
      ...Typography.labelCaps,
      color: colors.textSecondary,
      marginTop: 2,
    },
    recRight: {
      alignItems: 'flex-end',
      gap: 4,
    },
    recAmount: {
      ...Typography.labelMd,
      color: colors.textPrimary,
      fontWeight: '700',
    },
    recActionRow: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 6,
    },
    statusToggle: {
      paddingHorizontal: 8,
      paddingVertical: 2,
      borderRadius: Radii.full,
    },
    statusActive: {
      backgroundColor: 'rgba(16, 185, 129, 0.15)',
    },
    statusInactive: {
      backgroundColor: colors.surfaceContainerHigh,
    },
    statusToggleText: {
      ...Typography.labelCaps,
      fontSize: 10,
      color: colors.textSecondary,
    },
  });
