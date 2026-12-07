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
import { SavingsGoal } from '../store/financialStore';

interface CreateEditSavingsGoalScreenProps {
  initialGoal?: SavingsGoal | null;
  onSaveGoal: (goal: SavingsGoal) => void;
  onDeleteGoal?: (goalId: string) => void;
  onCancel: () => void;
}

const CATEGORIES: Array<{
  key: SavingsGoal['category'];
  label: string;
  icon: string;
}> = [
  { key: 'emergency', label: 'Emergency', icon: '🛡' },
  { key: 'home', label: 'Home', icon: '🏠' },
  { key: 'travel', label: 'Travel', icon: '✈' },
  { key: 'education', label: 'Education', icon: '🎓' },
  { key: 'vehicle', label: 'Vehicle', icon: '🚗' },
  { key: 'other', label: 'Other', icon: '✨' },
];

export default function CreateEditSavingsGoalScreen({
  initialGoal,
  onSaveGoal,
  onDeleteGoal,
  onCancel,
}: CreateEditSavingsGoalScreenProps) {
  const insets = useSafeAreaInsets();
  const { colors, isDark } = useTheme();
  const styles = useMemo(() => getStyles(colors, isDark), [colors, isDark]);

  const isEditing = Boolean(initialGoal);
  const [name, setName] = useState(initialGoal?.name || '');
  const [category, setCategory] = useState<SavingsGoal['category']>(
    initialGoal?.category || 'emergency'
  );
  const [targetAmountStr, setTargetAmountStr] = useState(
    initialGoal ? initialGoal.targetAmountRupees.toLocaleString('en-IN') : '5,00,000'
  );
  const [currentAmountStr, setCurrentAmountStr] = useState(
    initialGoal ? initialGoal.currentAmountRupees.toLocaleString('en-IN') : '1,00,000'
  );
  const [deadline, setDeadline] = useState(initialGoal?.deadline || 'Dec 2026');
  const [monthlyPaceStr, setMonthlyPaceStr] = useState(
    initialGoal ? initialGoal.monthlyPaceRupees.toLocaleString('en-IN') : '15,000'
  );
  const [isAutoDebit, setIsAutoDebit] = useState(
    initialGoal ? initialGoal.isAutoDebit : true
  );
  const [errorMessage, setErrorMessage] = useState('');

  const parseNumber = (val: string): number => {
    const clean = val.replace(/[^0-9.]/g, '');
    const num = parseFloat(clean);
    return isNaN(num) ? 0 : num;
  };

  const handleQuickAdd = (delta: number) => {
    const curr = parseNumber(targetAmountStr);
    const updated = curr + delta;
    setTargetAmountStr(updated.toLocaleString('en-IN'));
  };

  const handleSave = () => {
    if (!name.trim()) {
      setErrorMessage('Please enter a goal name.');
      return;
    }
    const target = parseNumber(targetAmountStr);
    if (target <= 0) {
      setErrorMessage('Target amount must be greater than ₹0.');
      return;
    }
    const current = parseNumber(currentAmountStr);
    const pace = parseNumber(monthlyPaceStr);

    const activeCat = CATEGORIES.find((c) => c.key === category);

    const newGoal: SavingsGoal = {
      id: initialGoal?.id || `goal-${Date.now()}`,
      name: name.trim(),
      category,
      currentAmountRupees: current,
      targetAmountRupees: target,
      deadline,
      monthlyPaceRupees: pace || 10000,
      iconSymbol: activeCat?.icon || '🎯',
      isAutoDebit,
    };

    setErrorMessage('');
    onSaveGoal(newGoal);
  };

  return (
    <View style={[styles.screenContainer, { paddingTop: insets.top }]}>
      {/* Header */}
      <View style={styles.header}>
        <TouchableOpacity style={styles.backBtn} onPress={onCancel} activeOpacity={0.7}>
          <Text style={styles.backBtnText}>←</Text>
        </TouchableOpacity>
        <Text style={styles.headerTitle}>
          {isEditing ? 'Edit Savings Goal' : 'Create Savings Goal'}
        </Text>
        <View style={styles.sandboxPill}>
          <Text style={styles.sandboxText}>SANDBOX</Text>
        </View>
      </View>

      <ScrollView
        contentContainerStyle={[styles.scrollContent, { paddingBottom: insets.bottom + 40 }]}
        showsVerticalScrollIndicator={false}
      >
        {/* Top Environment Pill */}
        <View style={styles.simulatedPill}>
          <View style={styles.pulseDot} />
          <Text style={styles.simulatedPillText}>
            SIMULATED MANDATE WORKFLOW • LOCAL SANDBOX LEDGER
          </Text>
        </View>

        {/* Goal Form Card */}
        <View style={styles.formCard}>
          {/* Goal Name Field */}
          <View style={styles.fieldGroup}>
            <Text style={styles.fieldLabel}>GOAL NAME</Text>
            <View style={styles.inputWrapper}>
              <TextInput
                style={styles.textInput}
                placeholder="e.g. Dream Apartment Downpayment"
                placeholderTextColor={colors.textMuted}
                value={name}
                onChangeText={(t) => {
                  setName(t);
                  setErrorMessage('');
                }}
              />
              {name.trim() ? <Text style={styles.validCheck}>✓</Text> : null}
            </View>
          </View>

          {/* Category Selector */}
          <View style={styles.fieldGroup}>
            <View style={styles.fieldLabelRow}>
              <Text style={styles.fieldLabel}>SELECT CATEGORY</Text>
              <Text style={styles.activeCategorySub}>
                {CATEGORIES.find((c) => c.key === category)?.label}
              </Text>
            </View>

            <View style={styles.categoriesGrid}>
              {CATEGORIES.map((cat) => {
                const isSelected = category === cat.key;
                return (
                  <TouchableOpacity
                    key={cat.key}
                    style={[
                      styles.categoryCard,
                      isSelected && styles.categoryCardSelected,
                    ]}
                    onPress={() => setCategory(cat.key)}
                    activeOpacity={0.8}
                  >
                    <View
                      style={[
                        styles.catIconCircle,
                        isSelected && styles.catIconCircleSelected,
                      ]}
                    >
                      <Text style={styles.catGlyph}>{cat.icon}</Text>
                    </View>
                    <Text
                      style={[
                        styles.catLabel,
                        isSelected && styles.catLabelSelected,
                      ]}
                    >
                      {cat.label}
                    </Text>
                  </TouchableOpacity>
                );
              })}
            </View>
          </View>

          {/* Target Amount */}
          <View style={styles.fieldGroup}>
            <Text style={styles.fieldLabel}>TARGET SAVINGS AMOUNT</Text>
            <View style={styles.currencyInputRow}>
              <Text style={styles.currencySymbol}>₹</Text>
              <TextInput
                style={styles.currencyInput}
                keyboardType="numeric"
                value={targetAmountStr}
                onChangeText={setTargetAmountStr}
                placeholder="5,00,000"
                placeholderTextColor={colors.textMuted}
              />
            </View>

            <View style={styles.chipsRow}>
              {[50000, 100000, 250000].map((delta) => (
                <TouchableOpacity
                  key={delta}
                  style={styles.chipBtn}
                  onPress={() => handleQuickAdd(delta)}
                  activeOpacity={0.7}
                >
                  <Text style={styles.chipText}>+₹{(delta / 1000).toFixed(0)}k</Text>
                </TouchableOpacity>
              ))}
            </View>
          </View>

          {/* Initial Existing Balance */}
          <View style={styles.fieldGroup}>
            <Text style={styles.fieldLabel}>ALREADY SAVED (CURRENT SEED)</Text>
            <View style={styles.inputWrapper}>
              <Text style={styles.smallCurrency}>₹</Text>
              <TextInput
                style={styles.textInput}
                keyboardType="numeric"
                value={currentAmountStr}
                onChangeText={setCurrentAmountStr}
                placeholder="0"
                placeholderTextColor={colors.textMuted}
              />
            </View>
          </View>

          {/* Target Deadline */}
          <View style={styles.fieldGroup}>
            <Text style={styles.fieldLabel}>TARGET TIMELINE DEADLINE</Text>
            <View style={styles.deadlinesRow}>
              {['Dec 2026', 'Aug 2027', 'Dec 2027', '2028+'].map((d) => (
                <TouchableOpacity
                  key={d}
                  style={[
                    styles.deadlineChip,
                    deadline === d && styles.deadlineChipActive,
                  ]}
                  onPress={() => setDeadline(d)}
                  activeOpacity={0.8}
                >
                  <Text
                    style={[
                      styles.deadlineChipText,
                      deadline === d && styles.deadlineChipTextActive,
                    ]}
                  >
                    {d}
                  </Text>
                </TouchableOpacity>
              ))}
            </View>
          </View>

          {/* Monthly SIP Pace */}
          <View style={styles.fieldGroup}>
            <Text style={styles.fieldLabel}>MONTHLY AUTO-MANDATE PACE</Text>
            <View style={styles.inputWrapper}>
              <Text style={styles.smallCurrency}>₹</Text>
              <TextInput
                style={styles.textInput}
                keyboardType="numeric"
                value={monthlyPaceStr}
                onChangeText={setMonthlyPaceStr}
                placeholder="15,000"
                placeholderTextColor={colors.textMuted}
              />
            </View>
          </View>

          {/* Auto-Debit Mandate Toggle */}
          <View style={styles.mandateToggleBox}>
            <View style={styles.mandateLeft}>
              <Text style={styles.mandateTitle}>Automate Monthly Auto-Debit</Text>
              <Text style={styles.mandateSub}>
                Automatically simulate debit on 1st of every month
              </Text>
            </View>
            <TouchableOpacity
              style={[
                styles.switchTrack,
                isAutoDebit && styles.switchTrackActive,
              ]}
              onPress={() => setIsAutoDebit(!isAutoDebit)}
              activeOpacity={0.8}
            >
              <View
                style={[
                  styles.switchThumb,
                  isAutoDebit && styles.switchThumbActive,
                ]}
              />
            </TouchableOpacity>
          </View>

          {/* FinAI Feasibility Simulation Note */}
          <View style={styles.feasibilityBox}>
            <Text style={styles.sparkleIcon}>✨</Text>
            <View style={styles.feasibilityText}>
              <Text style={styles.feasibilityTitle}>FinAI Milestone Projection</Text>
              <Text style={styles.feasibilityBody}>
                At ₹{monthlyPaceStr || '15,000'}/mo pace, this target will be achieved comfortably by {deadline} with zero liquidity stress.
              </Text>
            </View>
          </View>

          {/* Error Message */}
          {errorMessage ? (
            <View style={styles.errorBox}>
              <Text style={styles.errorText}>⚠ {errorMessage}</Text>
            </View>
          ) : null}

          {/* Primary Save Action */}
          <TouchableOpacity style={styles.saveBtn} onPress={handleSave} activeOpacity={0.85}>
            <Text style={styles.saveBtnText}>
              {isEditing ? 'Save Changes' : 'Initialize Savings Mandate'}
            </Text>
          </TouchableOpacity>

          {/* Delete Option if editing */}
          {isEditing && onDeleteGoal && initialGoal ? (
            <TouchableOpacity
              style={styles.deleteBtn}
              onPress={() => onDeleteGoal(initialGoal.id)}
              activeOpacity={0.7}
            >
              <Text style={styles.deleteBtnText}>Remove this Goal</Text>
            </TouchableOpacity>
          ) : null}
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
      fontSize: 9,
      color: colors.onSurfaceVariant,
    },
    formCard: {
      backgroundColor: colors.card,
      borderRadius: Radii.lg,
      padding: Spacing.md,
      borderWidth: 1,
      borderColor: colors.cardBorder,
      gap: Spacing.md,
      shadowColor: colors.shadowColor,
      shadowOffset: { width: 0, height: 4 },
      shadowOpacity: isDark ? 0.3 : 0.06,
      shadowRadius: 10,
      elevation: 2,
    },
    fieldGroup: {
      gap: 6,
    },
    fieldLabelRow: {
      flexDirection: 'row',
      justifyContent: 'space-between',
    },
    fieldLabel: {
      ...Typography.labelCaps,
      color: colors.textSecondary,
      letterSpacing: 0.8,
    },
    activeCategorySub: {
      ...Typography.labelCaps,
      color: colors.primary,
    },
    inputWrapper: {
      flexDirection: 'row',
      alignItems: 'center',
      backgroundColor: colors.surfaceContainer,
      borderRadius: Radii.md,
      paddingHorizontal: 12,
      paddingVertical: 8,
      borderWidth: 1,
      borderColor: colors.border,
    },
    textInput: {
      flex: 1,
      ...Typography.bodyMd,
      color: colors.textPrimary,
    },
    validCheck: {
      color: colors.primary,
      fontSize: 16,
      fontWeight: '700',
    },
    smallCurrency: {
      ...Typography.bodyMd,
      color: colors.textSecondary,
      marginRight: 6,
    },
    categoriesGrid: {
      flexDirection: 'row',
      flexWrap: 'wrap',
      gap: 8,
    },
    categoryCard: {
      width: '31%',
      backgroundColor: colors.surfaceContainer,
      borderRadius: Radii.md,
      paddingVertical: 10,
      alignItems: 'center',
      borderWidth: 1,
      borderColor: colors.border,
    },
    categoryCardSelected: {
      backgroundColor: colors.primaryContainerBg,
      borderColor: colors.primary,
    },
    catIconCircle: {
      width: 32,
      height: 32,
      borderRadius: 16,
      backgroundColor: colors.surfaceContainerHigh,
      alignItems: 'center',
      justifyContent: 'center',
      marginBottom: 4,
    },
    catIconCircleSelected: {
      backgroundColor: colors.primaryContainerBg,
    },
    catGlyph: {
      fontSize: 16,
    },
    catLabel: {
      ...Typography.labelSm,
      color: colors.textSecondary,
    },
    catLabelSelected: {
      color: colors.textPrimary,
      fontWeight: '700',
    },
    currencyInputRow: {
      flexDirection: 'row',
      alignItems: 'center',
      backgroundColor: colors.surfaceContainer,
      borderRadius: Radii.md,
      paddingHorizontal: 14,
      paddingVertical: 8,
      borderWidth: 1,
      borderColor: colors.border,
    },
    currencySymbol: {
      ...Typography.headlineMd,
      color: colors.textSecondary,
      marginRight: 6,
    },
    currencyInput: {
      flex: 1,
      ...Typography.currencyLarge,
      color: colors.textPrimary,
      fontWeight: '700',
    },
    chipsRow: {
      flexDirection: 'row',
      gap: 6,
      marginTop: 4,
    },
    chipBtn: {
      flex: 1,
      backgroundColor: colors.surfaceContainer,
      paddingVertical: 6,
      borderRadius: Radii.sm,
      alignItems: 'center',
      borderWidth: 1,
      borderColor: colors.border,
    },
    chipText: {
      ...Typography.labelSm,
      color: colors.textPrimary,
    },
    deadlinesRow: {
      flexDirection: 'row',
      gap: 6,
    },
    deadlineChip: {
      flex: 1,
      backgroundColor: colors.surfaceContainer,
      paddingVertical: 8,
      borderRadius: Radii.md,
      alignItems: 'center',
      borderWidth: 1,
      borderColor: colors.border,
    },
    deadlineChipActive: {
      backgroundColor: colors.secondaryContainerBg,
      borderColor: colors.accentLavender,
    },
    deadlineChipText: {
      ...Typography.labelSm,
      color: colors.textSecondary,
    },
    deadlineChipTextActive: {
      color: colors.accentLavender,
      fontWeight: '700',
    },
    mandateToggleBox: {
      flexDirection: 'row',
      justifyContent: 'space-between',
      alignItems: 'center',
      backgroundColor: colors.surfaceContainer,
      borderRadius: Radii.md,
      padding: 12,
      borderWidth: 1,
      borderColor: colors.border,
    },
    mandateLeft: {
      flex: 1,
      gap: 2,
    },
    mandateTitle: {
      ...Typography.labelMd,
      color: colors.textPrimary,
    },
    mandateSub: {
      ...Typography.bodySm,
      color: colors.textMuted,
    },
    switchTrack: {
      width: 46,
      height: 26,
      borderRadius: 13,
      backgroundColor: colors.surfaceContainerHigh,
      padding: 2,
      justifyContent: 'center',
    },
    switchTrackActive: {
      backgroundColor: colors.primary,
    },
    switchThumb: {
      width: 22,
      height: 22,
      borderRadius: 11,
      backgroundColor: '#FFFFFF',
    },
    switchThumbActive: {
      alignSelf: 'flex-end',
    },
    feasibilityBox: {
      flexDirection: 'row',
      backgroundColor: colors.surfaceContainer,
      borderRadius: Radii.md,
      padding: 12,
      gap: 8,
      borderWidth: 1,
      borderColor: isDark ? 'rgba(129, 140, 248, 0.25)' : 'rgba(99, 102, 241, 0.2)',
    },
    sparkleIcon: {
      fontSize: 16,
      marginTop: 2,
    },
    feasibilityText: {
      flex: 1,
      gap: 2,
    },
    feasibilityTitle: {
      ...Typography.labelSm,
      color: colors.accentLavender,
      fontWeight: '700',
    },
    feasibilityBody: {
      ...Typography.bodySm,
      color: colors.textSecondary,
      lineHeight: 16,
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
    saveBtn: {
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
    saveBtnText: {
      ...Typography.labelMd,
      color: colors.onPrimary,
      fontWeight: '700',
    },
    deleteBtn: {
      paddingVertical: 10,
      alignItems: 'center',
    },
    deleteBtnText: {
      ...Typography.labelSm,
      color: colors.error,
    },
  });
