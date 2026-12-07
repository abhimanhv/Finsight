import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ActivityIndicator,
  Alert,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useNavigation } from '@react-navigation/native';
import { Radii, Spacing, Typography, useTheme, ThemeColors } from '../theme';
import { useAuth } from '../store/authStore';
import { authenticatedGet, authenticatedPost, authenticatedRequest } from '../services/auth';
import { ApiError } from '../services/api';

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

export default function ProfileScreen() {
  const insets = useSafeAreaInsets();
  const navigation = useNavigation<any>();
  const { colors, isDark, themePreference, cycleTheme } = useTheme();
  const styles = useMemo(() => getStyles(colors, isDark), [colors, isDark]);
  const { user, logout } = useAuth();

  // Display name editing
  const [displayName, setDisplayName] = useState(user?.display_name ?? '');
  const [savingName, setSavingName] = useState(false);
  const [nameSaveError, setNameSaveError] = useState('');
  const [nameSaveSuccess, setNameSaveSuccess] = useState(false);

  // Accounts
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [loadingAccounts, setLoadingAccounts] = useState(true);
  const [accountsError, setAccountsError] = useState('');

  // Create account form
  const [showCreateForm, setShowCreateForm] = useState(false);
  const [newAccountName, setNewAccountName] = useState('');
  const [newAccountType, setNewAccountType] = useState<'SAVINGS' | 'CURRENT' | 'GOAL_SAVINGS'>('SAVINGS');
  const [newInstitution, setNewInstitution] = useState('');
  const [newUpiVpa, setNewUpiVpa] = useState('');
  const [creatingAccount, setCreatingAccount] = useState(false);
  const [createError, setCreateError] = useState('');

  const fetchAccounts = useCallback(() => {
    setLoadingAccounts(true);
    setAccountsError('');
    authenticatedGet<Account[]>('/accounts')
      .then(setAccounts)
      .catch((err) => {
        setAccountsError(err instanceof Error ? err.message : 'Failed to load accounts.');
      })
      .finally(() => setLoadingAccounts(false));
  }, []);

  useEffect(() => {
    fetchAccounts();
  }, [fetchAccounts]);

  const handleSaveDisplayName = async () => {
    const trimmed = displayName.trim();
    if (!trimmed || trimmed.length > 120) {
      setNameSaveError('Display name must be 1–120 characters.');
      return;
    }
    setSavingName(true);
    setNameSaveError('');
    setNameSaveSuccess(false);
    try {
      await authenticatedRequest('/auth/me', {
        method: 'PATCH',
        body: { display_name: trimmed },
      });
      setNameSaveSuccess(true);
      setTimeout(() => setNameSaveSuccess(false), 2500);
    } catch (err) {
      setNameSaveError(err instanceof ApiError ? err.message : 'Could not update display name.');
    } finally {
      setSavingName(false);
    }
  };

  const handleCreateAccount = async () => {
    const name = newAccountName.trim();
    if (!name) {
      setCreateError('Account name is required.');
      return;
    }
    setCreatingAccount(true);
    setCreateError('');
    try {
      await authenticatedPost<Account>('/accounts', {
        name,
        account_type: newAccountType,
        institution_name: newInstitution.trim() || null,
        upi_vpa: newUpiVpa.trim() || null,
      });
      setNewAccountName('');
      setNewInstitution('');
      setNewUpiVpa('');
      setShowCreateForm(false);
      fetchAccounts();
    } catch (err) {
      setCreateError(err instanceof ApiError ? err.message : 'Could not create account.');
    } finally {
      setCreatingAccount(false);
    }
  };

  const handleDeactivate = (account: Account) => {
    if (account.account_type === 'WALLET') {
      Alert.alert('Cannot Deactivate', 'Your primary FinSight Wallet cannot be deactivated.');
      return;
    }
    Alert.alert(
      'Deactivate Account?',
      `This will deactivate "${account.name}". You can reactivate it later.`,
      [
        { text: 'Cancel', style: 'cancel' },
        {
          text: 'Deactivate',
          style: 'destructive',
          onPress: async () => {
            try {
              await authenticatedPost(`/accounts/${account.id}/deactivate`, {});
              fetchAccounts();
            } catch (err) {
              Alert.alert('Error', err instanceof Error ? err.message : 'Could not deactivate.');
            }
          },
        },
      ]
    );
  };

  const handleLogout = () => {
    Alert.alert('Sign out of FinSight?', 'Your secure session will be cleared.', [
      { text: 'Cancel', style: 'cancel' },
      {
        text: 'Sign out',
        style: 'destructive',
        onPress: () => {
          void logout().then((warning) => {
            if (warning) {
              Alert.alert('Signed out', `Server session may not be fully revoked: ${warning}`);
            }
          });
        },
      },
    ]);
  };

  const themeLabel = themePreference === 'system' ? 'System (Auto)' : isDark ? 'Dark' : 'Light';
  const themeIcon = themePreference === 'system' ? '💻' : isDark ? '🌙' : '☀️';

  return (
    <View style={[styles.container, { paddingTop: insets.top }]}>
      {/* Header */}
      <View style={styles.header}>
        <TouchableOpacity
          style={styles.backBtn}
          onPress={() => navigation.goBack()}
          activeOpacity={0.7}
        >
          <Text style={styles.backBtnText}>✕ Close</Text>
        </TouchableOpacity>
        <Text style={styles.headerTitle}>Profile</Text>
        <View style={styles.headerRight} />
      </View>

      <ScrollView
        contentContainerStyle={[styles.scrollContent, { paddingBottom: insets.bottom + 24 }]}
        showsVerticalScrollIndicator={false}
      >
        {/* User Info Section */}
        <View style={styles.card}>
          <Text style={styles.sectionLabel}>ACCOUNT INFO</Text>

          <View style={styles.row}>
            <Text style={styles.rowLabel}>Email</Text>
            <Text style={styles.rowValue} numberOfLines={1}>{user?.email ?? '—'}</Text>
          </View>

          <View style={[styles.row, { borderBottomWidth: 0 }]}>
            <Text style={styles.rowLabel}>Phone</Text>
            <Text style={styles.rowValue}>{user?.phone_e164 ?? '—'}</Text>
          </View>
        </View>

        {/* Display Name Editor */}
        <View style={styles.card}>
          <Text style={styles.sectionLabel}>DISPLAY NAME</Text>
          <View style={styles.inputRow}>
            <TextInput
              style={styles.input}
              value={displayName}
              onChangeText={(t) => {
                setDisplayName(t);
                setNameSaveError('');
                setNameSaveSuccess(false);
              }}
              placeholder="Your display name"
              placeholderTextColor={colors.textMuted}
              maxLength={120}
            />
            <TouchableOpacity
              style={[styles.saveName, nameSaveSuccess && styles.saveNameSuccess]}
              onPress={handleSaveDisplayName}
              disabled={savingName}
              activeOpacity={0.8}
            >
              {savingName ? (
                <ActivityIndicator size="small" color={colors.onPrimary} />
              ) : (
                <Text style={styles.saveNameText}>{nameSaveSuccess ? '✓ Saved' : 'Save'}</Text>
              )}
            </TouchableOpacity>
          </View>
          {nameSaveError ? (
            <Text style={styles.errorText}>⚠ {nameSaveError}</Text>
          ) : null}
        </View>

        {/* Accounts Section */}
        <View style={styles.card}>
          <View style={styles.sectionHeaderRow}>
            <Text style={styles.sectionLabel}>ACCOUNTS</Text>
            <TouchableOpacity onPress={fetchAccounts} activeOpacity={0.7}>
              <Text style={[styles.linkText, { fontSize: 12 }]}>↻ Refresh</Text>
            </TouchableOpacity>
          </View>

          {loadingAccounts ? (
            <ActivityIndicator size="small" color={colors.primary} style={{ marginVertical: 12 }} />
          ) : accountsError ? (
            <Text style={styles.errorText}>⚠ {accountsError}</Text>
          ) : accounts.length === 0 ? (
            <Text style={styles.emptyText}>No accounts found.</Text>
          ) : (
            accounts.map((acc) => (
              <View key={acc.id} style={styles.accountItem}>
                <View style={styles.accountItemLeft}>
                  <View style={styles.accountTypeBadge}>
                    <Text style={styles.accountTypeBadgeText}>
                      {acc.account_type === 'WALLET' ? '👛' : acc.account_type === 'GOAL_SAVINGS' ? '🎯' : '🏦'}
                    </Text>
                  </View>
                  <View style={styles.accountItemMeta}>
                    <Text style={styles.accountItemName}>{acc.name}</Text>
                    <Text style={styles.accountItemSub}>
                      {acc.upi_vpa || acc.masked_number || acc.account_type}
                      {' · '}₹{(acc.balance_paise / 100).toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                    </Text>
                  </View>
                </View>
                {acc.is_active && acc.account_type !== 'WALLET' && (
                  <TouchableOpacity
                    style={styles.deactivateBtn}
                    onPress={() => handleDeactivate(acc)}
                    activeOpacity={0.7}
                  >
                    <Text style={styles.deactivateBtnText}>Deactivate</Text>
                  </TouchableOpacity>
                )}
                {!acc.is_active && (
                  <View style={styles.inactivePill}>
                    <Text style={styles.inactivePillText}>Inactive</Text>
                  </View>
                )}
              </View>
            ))
          )}

          <TouchableOpacity
            style={styles.addAccountBtn}
            onPress={() => setShowCreateForm(!showCreateForm)}
            activeOpacity={0.8}
          >
            <Text style={styles.addAccountBtnText}>
              {showCreateForm ? '— Cancel' : '+ Add Account'}
            </Text>
          </TouchableOpacity>

          {showCreateForm && (
            <View style={styles.createForm}>
              <TextInput
                style={styles.input}
                value={newAccountName}
                onChangeText={setNewAccountName}
                placeholder="Account name"
                placeholderTextColor={colors.textMuted}
              />
              <TextInput
                style={[styles.input, { marginTop: 8 }]}
                value={newInstitution}
                onChangeText={setNewInstitution}
                placeholder="Institution name (optional)"
                placeholderTextColor={colors.textMuted}
              />
              <TextInput
                style={[styles.input, { marginTop: 8 }]}
                value={newUpiVpa}
                onChangeText={setNewUpiVpa}
                placeholder="UPI VPA (optional, e.g. name@finsight)"
                placeholderTextColor={colors.textMuted}
                autoCapitalize="none"
              />
              <View style={styles.typeRow}>
                {(['SAVINGS', 'CURRENT', 'GOAL_SAVINGS'] as const).map((t) => (
                  <TouchableOpacity
                    key={t}
                    style={[styles.typeChip, newAccountType === t && styles.typeChipActive]}
                    onPress={() => setNewAccountType(t)}
                    activeOpacity={0.8}
                  >
                    <Text style={[styles.typeChipText, newAccountType === t && styles.typeChipTextActive]}>
                      {t === 'GOAL_SAVINGS' ? 'Goal' : t.charAt(0) + t.slice(1).toLowerCase()}
                    </Text>
                  </TouchableOpacity>
                ))}
              </View>
              {createError ? (
                <Text style={[styles.errorText, { marginTop: 8 }]}>⚠ {createError}</Text>
              ) : null}
              <TouchableOpacity
                style={[styles.saveName, { marginTop: 10, alignSelf: 'flex-start', paddingHorizontal: 20 }]}
                onPress={handleCreateAccount}
                disabled={creatingAccount}
                activeOpacity={0.8}
              >
                {creatingAccount ? (
                  <ActivityIndicator size="small" color={colors.onPrimary} />
                ) : (
                  <Text style={styles.saveNameText}>Create Account</Text>
                )}
              </TouchableOpacity>
            </View>
          )}
        </View>

        {/* Theme Section */}
        <View style={styles.card}>
          <Text style={styles.sectionLabel}>APPEARANCE</Text>
          <TouchableOpacity
            style={styles.themeRow}
            onPress={cycleTheme}
            activeOpacity={0.7}
          >
            <Text style={styles.themeIcon}>{themeIcon}</Text>
            <View style={styles.themeMeta}>
              <Text style={styles.rowLabel}>Theme</Text>
              <Text style={styles.rowValue}>{themeLabel}</Text>
            </View>
            <Text style={[styles.rowValue, { color: colors.primary }]}>Change →</Text>
          </TouchableOpacity>
        </View>

        {/* Sign Out */}
        <TouchableOpacity
          style={styles.signOutBtn}
          onPress={handleLogout}
          activeOpacity={0.85}
        >
          <Text style={styles.signOutBtnText}>Sign Out</Text>
        </TouchableOpacity>
      </ScrollView>
    </View>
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
    backBtn: {
      paddingVertical: 4,
      paddingHorizontal: 8,
      borderRadius: Radii.full,
      backgroundColor: colors.surfaceContainerHigh,
    },
    backBtnText: {
      ...Typography.labelSm,
      color: colors.primary,
      fontWeight: '700',
    },
    headerTitle: {
      ...Typography.headlineSm,
      color: colors.textPrimary,
      fontWeight: '700',
    },
    headerRight: {
      width: 64,
    },
    scrollContent: {
      paddingHorizontal: Spacing.margin,
      paddingTop: Spacing.md,
      gap: Spacing.sm,
    },
    card: {
      backgroundColor: colors.card,
      borderRadius: Radii.lg,
      padding: Spacing.md,
      borderWidth: 1,
      borderColor: colors.cardBorder,
      gap: 2,
    },
    sectionLabel: {
      ...Typography.labelCaps,
      color: colors.textSecondary,
      marginBottom: 8,
    },
    sectionHeaderRow: {
      flexDirection: 'row',
      justifyContent: 'space-between',
      alignItems: 'center',
      marginBottom: 8,
    },
    row: {
      flexDirection: 'row',
      justifyContent: 'space-between',
      alignItems: 'center',
      paddingVertical: 10,
      borderBottomWidth: 1,
      borderBottomColor: colors.border,
    },
    rowLabel: {
      ...Typography.labelMd,
      color: colors.textSecondary,
    },
    rowValue: {
      ...Typography.labelMd,
      color: colors.textPrimary,
      fontWeight: '600',
      flexShrink: 1,
      marginLeft: 8,
      textAlign: 'right',
    },
    inputRow: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 8,
    },
    input: {
      flex: 1,
      ...Typography.bodyMd,
      color: colors.textPrimary,
      backgroundColor: colors.surfaceContainerLow,
      borderRadius: Radii.md,
      paddingHorizontal: 12,
      paddingVertical: 10,
      borderWidth: 1,
      borderColor: colors.border,
    },
    saveName: {
      backgroundColor: colors.primary,
      borderRadius: Radii.md,
      paddingVertical: 10,
      paddingHorizontal: 14,
      alignItems: 'center',
      justifyContent: 'center',
    },
    saveNameSuccess: {
      backgroundColor: colors.success || colors.primary,
    },
    saveNameText: {
      ...Typography.labelSm,
      color: colors.onPrimary,
      fontWeight: '700',
    },
    errorText: {
      ...Typography.bodySm,
      color: colors.error,
      marginTop: 4,
    },
    emptyText: {
      ...Typography.bodySm,
      color: colors.textMuted,
      paddingVertical: 8,
    },
    linkText: {
      ...Typography.labelSm,
      color: colors.primary,
      fontWeight: '600',
    },
    accountItem: {
      flexDirection: 'row',
      alignItems: 'center',
      justifyContent: 'space-between',
      paddingVertical: 10,
      borderBottomWidth: 1,
      borderBottomColor: colors.border,
    },
    accountItemLeft: {
      flexDirection: 'row',
      alignItems: 'center',
      flex: 1,
      gap: 10,
    },
    accountTypeBadge: {
      width: 36,
      height: 36,
      borderRadius: 18,
      backgroundColor: colors.surfaceContainerHigh,
      alignItems: 'center',
      justifyContent: 'center',
    },
    accountTypeBadgeText: {
      fontSize: 18,
    },
    accountItemMeta: {
      flex: 1,
    },
    accountItemName: {
      ...Typography.labelMd,
      color: colors.textPrimary,
      fontWeight: '600',
    },
    accountItemSub: {
      ...Typography.bodySm,
      color: colors.textMuted,
      marginTop: 2,
    },
    deactivateBtn: {
      backgroundColor: colors.errorContainerBg,
      borderRadius: Radii.full,
      paddingHorizontal: 10,
      paddingVertical: 5,
    },
    deactivateBtnText: {
      ...Typography.labelCaps,
      color: colors.error,
      fontWeight: '700',
    },
    inactivePill: {
      backgroundColor: colors.surfaceContainer,
      borderRadius: Radii.full,
      paddingHorizontal: 10,
      paddingVertical: 5,
    },
    inactivePillText: {
      ...Typography.labelCaps,
      color: colors.textMuted,
    },
    addAccountBtn: {
      marginTop: 10,
      alignSelf: 'flex-start',
      backgroundColor: colors.primaryContainerBg,
      borderRadius: Radii.md,
      paddingVertical: 8,
      paddingHorizontal: 14,
    },
    addAccountBtnText: {
      ...Typography.labelSm,
      color: colors.primary,
      fontWeight: '700',
    },
    createForm: {
      marginTop: 12,
      gap: 0,
    },
    typeRow: {
      flexDirection: 'row',
      gap: 8,
      marginTop: 8,
    },
    typeChip: {
      flex: 1,
      paddingVertical: 8,
      borderRadius: Radii.md,
      backgroundColor: colors.surfaceContainerHigh,
      alignItems: 'center',
    },
    typeChipActive: {
      backgroundColor: colors.primaryContainerBg,
      borderWidth: 1,
      borderColor: colors.primary,
    },
    typeChipText: {
      ...Typography.labelSm,
      color: colors.textSecondary,
    },
    typeChipTextActive: {
      color: colors.primary,
      fontWeight: '700',
    },
    themeRow: {
      flexDirection: 'row',
      alignItems: 'center',
      paddingVertical: 8,
      gap: 12,
    },
    themeIcon: {
      fontSize: 22,
    },
    themeMeta: {
      flex: 1,
    },
    signOutBtn: {
      backgroundColor: colors.errorContainerBg,
      borderWidth: 1,
      borderColor: colors.error,
      borderRadius: Radii.full,
      paddingVertical: 14,
      alignItems: 'center',
      marginTop: 4,
    },
    signOutBtnText: {
      ...Typography.labelMd,
      color: colors.error,
      fontWeight: '700',
    },
  });
