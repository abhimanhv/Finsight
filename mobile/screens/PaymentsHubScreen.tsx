import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ActivityIndicator,
  Alert,
  ScrollView,
  Share,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from 'react-native';
import { useNavigation } from '@react-navigation/native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import * as Clipboard from 'expo-clipboard';
import QRCode from 'react-native-qrcode-svg';
import { Radii, Spacing, Typography, useTheme, ThemeColors } from '../theme';
import { getUserInitials, useAuth } from '../store/authStore';
import { authenticatedGet } from '../services/auth';
import { ApiError } from '../services/api';

export interface Account {
  id: string;
  account_type: string;
  name: string;
  institution_name: string | null;
  masked_number: string | null;
  currency: string;
  upi_vpa: string | null;
  is_active: boolean;
  balance_paise: number;
  masked?: string | null;
  balanceRupees?: number;
}

export interface RecipientPreview {
  handle: string;
  display_name_masked: string;
}

export interface QrPayloadResponse {
  schema_version: number;
  payload: string;
  recipient: RecipientPreview;
}

// Legacy alias kept for downstream screens that reference BankAccount
export type BankAccount = Account;

export interface Payee {
  id: string;
  name: string;
  handle: string;
  initials: string;
  bankNode: string;
}

interface PaymentsHubScreenProps {
  onContinue: (paymentData: {
    recipient: Payee;
    amount: number;
    note: string;
    account: Account;
  }) => void;
  onShowQR?: () => void;
}

export default function PaymentsHubScreen({ onContinue, onShowQR }: PaymentsHubScreenProps) {
  const insets = useSafeAreaInsets();
  const navigation = useNavigation<any>();
  const { colors, isDark } = useTheme();
  const { user } = useAuth();
  const styles = useMemo(() => getStyles(colors, isDark), [colors, isDark]);

  const [activeTab, setActiveTab] = useState<'pay' | 'request' | 'qr'>('pay');
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [loadingAccounts, setLoadingAccounts] = useState(true);
  const [selectedAccount, setSelectedAccount] = useState<Account | null>(null);
  const [showAccountDropdown, setShowAccountDropdown] = useState(false);

  // Recipient state
  const [customHandle, setCustomHandle] = useState('');
  const [verifyingHandle, setVerifyingHandle] = useState(false);
  const [verifiedRecipient, setVerifiedRecipient] = useState<RecipientPreview | null>(null);
  const [recipientError, setRecipientError] = useState('');

  // QR state
  const [qrPayload, setQrPayload] = useState<QrPayloadResponse | null>(null);
  const [loadingQr, setLoadingQr] = useState(false);
  const [requestAmount, setRequestAmount] = useState('');

  const [amountStr, setAmountStr] = useState('');
  const [note, setNote] = useState('');
  const [errorMessage, setErrorMessage] = useState('');

  // Load accounts on mount
  useEffect(() => {
    setLoadingAccounts(true);
    authenticatedGet<Account[]>('/accounts')
      .then((data) => {
        setAccounts(data);
        if (data.length > 0) setSelectedAccount(data[0]);
      })
      .catch(() => {
        setErrorMessage('Could not load accounts. Check your connection.');
      })
      .finally(() => setLoadingAccounts(false));
  }, []);

  // Load QR when tab is selected
  useEffect(() => {
    if (activeTab !== 'request') return;
    if (qrPayload) return;
    setLoadingQr(true);
    authenticatedGet<QrPayloadResponse>('/payments/my-qr')
      .then(setQrPayload)
      .catch(() => setErrorMessage('Could not load your QR code.'))
      .finally(() => setLoadingQr(false));
  }, [activeTab]);

  const parseAmount = (val: string): number => {
    const clean = val.replace(/[^0-9.]/g, '');
    const num = parseFloat(clean);
    return isNaN(num) ? 0 : num;
  };

  const handleQuickAmount = (delta: number) => {
    const current = parseAmount(amountStr);
    const updated = current + delta;
    setAmountStr(updated.toLocaleString('en-IN'));
    setErrorMessage('');
  };

  const handleCustomAmountChange = (text: string) => {
    setAmountStr(text);
    setErrorMessage('');
  };

  const handleVerifyRecipient = useCallback(async () => {
    const handle = customHandle.trim();
    if (!handle) {
      setRecipientError('Enter a UPI handle to verify.');
      return;
    }
    setVerifyingHandle(true);
    setRecipientError('');
    setVerifiedRecipient(null);
    try {
      const result = await authenticatedGet<RecipientPreview>(
        `/payments/recipient?handle=${encodeURIComponent(handle)}`
      );
      setVerifiedRecipient(result);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : 'Recipient not found.';
      setRecipientError(msg);
    } finally {
      setVerifyingHandle(false);
    }
  }, [customHandle]);

  const handleTriggerContinue = () => {
    const num = parseAmount(amountStr);
    if (num <= 0) {
      setErrorMessage('Please enter an amount greater than ₹0.');
      return;
    }
    if (!selectedAccount) {
      setErrorMessage('No account available. Please try again.');
      return;
    }
    if (!verifiedRecipient) {
      setErrorMessage('Please verify the recipient UPI handle first.');
      return;
    }
    setErrorMessage('');
    const recipient: Payee = {
      id: verifiedRecipient.handle,
      name: verifiedRecipient.display_name_masked,
      handle: verifiedRecipient.handle,
      initials: (verifiedRecipient.display_name_masked[0] || '?').toUpperCase(),
      bankNode: 'FinSight Sandbox Node',
    };
    onContinue({
      recipient,
      amount: num,
      note: note.trim() || 'FinSight Simulated Transfer',
      account: selectedAccount,
    });
  };

  const openProfile = () => {
    const parent = navigation.getParent?.();
    if (parent) {
      parent.navigate('Profile');
    } else {
      navigation.navigate('Profile');
    }
  };

  const normalizedRequestAmount = requestAmount.trim();
  const isValidRequestAmount =
    /^\d+(?:\.\d{1,2})?$/.test(normalizedRequestAmount) &&
    Number.isFinite(Number(normalizedRequestAmount)) &&
    Number(normalizedRequestAmount) > 0;
  const requestQrPayload =
    qrPayload && (!normalizedRequestAmount || isValidRequestAmount)
      ? `${qrPayload.payload.split('?')[0]}${
          normalizedRequestAmount
            ? `?amount=${encodeURIComponent(normalizedRequestAmount)}`
            : ''
        }`
      : null;

  const handleCopyHandle = async () => {
    if (!qrPayload) return;
    try {
      await Clipboard.setStringAsync(qrPayload.recipient.handle);
      Alert.alert('Copied', 'UPI handle copied to clipboard.');
    } catch (error) {
      Alert.alert(
        'Copy failed',
        error instanceof Error ? error.message : 'Could not copy the UPI handle.',
      );
    }
  };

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
            <Text style={styles.aiPillText}>PAYMENTS</Text>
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
        {/* Sandbox Assurance Banner */}
        <View style={styles.assuranceBanner}>
          <View style={styles.bannerLeft}>
            <View style={styles.pulseDot} />
            <Text style={styles.assuranceText} numberOfLines={1}>
              Simulated Sandbox <Text style={styles.dotSeparator}>·</Text> No Real Money Transferred
            </Text>
          </View>
          <Text style={styles.shieldIcon}>🛡</Text>
        </View>

        {/* Primary Hub Actions: Pay, Request (QR), Scan QR */}
        <View style={styles.hubActionsGrid}>
          {/* Pay */}
          <TouchableOpacity
            style={[styles.hubActionCard, activeTab === 'pay' && styles.hubActionCardActive]}
            onPress={() => setActiveTab('pay')}
            activeOpacity={0.8}
          >
            <View style={[styles.hubActionIconCircle, activeTab === 'pay' && styles.hubActionIconCircleActive]}>
              <Text style={[styles.hubActionIcon, activeTab === 'pay' && styles.hubActionIconActive]}>↗</Text>
            </View>
            <Text style={[styles.hubActionTitle, activeTab === 'pay' && styles.hubActionTitleActive]}>Pay UPI</Text>
            <Text style={[styles.hubActionSubtitle, activeTab === 'pay' && styles.hubActionSubtitleActive]}>Mobile / VPA</Text>
          </TouchableOpacity>

          {/* Request */}
          <TouchableOpacity
            style={[styles.hubActionCard, activeTab === 'request' && styles.hubActionCardActive]}
            onPress={() => setActiveTab('request')}
            activeOpacity={0.8}
          >
            <View style={styles.hubActionIconCircle}>
              <Text style={[styles.hubActionIcon, { color: colors.secondary }]}>↙</Text>
            </View>
            <Text style={styles.hubActionTitle}>Request</Text>
            <Text style={styles.hubActionSubtitle}>My QR Code</Text>
          </TouchableOpacity>

          {/* QR Scan */}
          <TouchableOpacity
            style={[styles.hubActionCard, activeTab === 'qr' && styles.hubActionCardActive]}
            onPress={() => {
              if (onShowQR) onShowQR();
            }}
            activeOpacity={0.8}
          >
            <View style={styles.hubActionIconCircle}>
              <Text style={[styles.hubActionIcon, { color: colors.secondary }]}>📷</Text>
            </View>
            <Text style={styles.hubActionTitle}>Scan QR</Text>
            <Text style={styles.hubActionSubtitle}>Receive payment</Text>
          </TouchableOpacity>
        </View>

        {/* MY QR CODE panel (request tab) */}
        {activeTab === 'request' && (
          <View style={styles.payeeCard}>
            {loadingQr ? (
              <ActivityIndicator size="small" color={colors.primary} />
            ) : qrPayload ? (
              <View style={styles.receiveQrContent}>
                <Text style={styles.payeeCardName}>Your UPI Handle</Text>
                <View style={styles.handleRow}>
                  <Text style={[styles.payeeCardHandle, styles.receiveHandle, { color: colors.primary }]}>
                    {qrPayload.recipient.handle}
                  </Text>
                  <TouchableOpacity
                    style={styles.copyHandleButton}
                    onPress={() => void handleCopyHandle()}
                    accessibilityRole="button"
                    accessibilityLabel="Copy UPI handle"
                    activeOpacity={0.75}
                  >
                    <Text style={[styles.copyHandleText, { color: colors.primary }]}>Copy</Text>
                  </TouchableOpacity>
                </View>
                <Text style={[styles.payeeCardHandle, { color: colors.textMuted }]}>
                  Share this to receive payments
                </Text>
                <Text style={[styles.payeeCardName, styles.requestAmountLabel]}>Request Specific Amount (₹)</Text>
                <TextInput
                  style={[styles.requestAmountInput, { borderColor: colors.border, color: colors.textPrimary, backgroundColor: colors.inputBg }]}
                  value={requestAmount}
                  onChangeText={setRequestAmount}
                  placeholder="Optional"
                  placeholderTextColor={colors.textMuted}
                  keyboardType="decimal-pad"
                  accessibilityLabel="Request specific amount in rupees"
                />
                {normalizedRequestAmount !== '' && !isValidRequestAmount && (
                  <Text style={[styles.requestAmountError, { color: colors.error }]}>
                    Enter an amount greater than ₹0 with up to 2 decimal places.
                  </Text>
                )}
                {requestQrPayload ? (
                  <View style={styles.qrCodeContainer}>
                    <QRCode value={requestQrPayload} size={200} color="#000000" backgroundColor="#FFFFFF" />
                  </View>
                ) : null}
                {(requestQrPayload || !normalizedRequestAmount) && (
                  <Text style={[styles.payeeCardHandle, styles.qrPayloadText, { color: colors.textMuted }]}>
                    {requestQrPayload ?? qrPayload.payload}
                  </Text>
                )}
                <TouchableOpacity
                  style={[styles.primaryPayButton, { marginTop: 8 }]}
                  disabled={!requestQrPayload}
                  onPress={() =>
                    Share.share({
                      message: `FinSight payment details\nUPI handle: ${qrPayload.recipient.handle}\nQR payload: ${requestQrPayload}`,
                    })
                  }
                  activeOpacity={0.85}
                >
                  <Text style={styles.primaryPayButtonText}>Share QR Details ↗</Text>
                </TouchableOpacity>
              </View>
            ) : (
              <Text style={[styles.payeeCardHandle, { color: colors.error }]}>
                Could not load QR code. Check connection.
              </Text>
            )}
          </View>
        )}

        {/* PAY tab content */}
        {activeTab === 'pay' && (
          <>
            {/* Recipient UPI handle entry */}
            <View style={styles.sectionBlock}>
              <View style={styles.sectionHeader}>
                <Text style={styles.sectionTitle}>Recipient UPI Handle</Text>
                <Text style={styles.syncTag}>SANDBOX NODE</Text>
              </View>

              <View style={styles.payeeCard}>
                <View style={styles.customPayeeInputRow}>
                  <View style={styles.customAvatar}>
                    <Text style={styles.customAvatarText}>@</Text>
                  </View>
                  <TextInput
                    style={styles.customInput}
                    placeholder="e.g. user@finsight"
                    placeholderTextColor={colors.textMuted}
                    value={customHandle}
                    onChangeText={(t) => {
                      setCustomHandle(t);
                      setRecipientError('');
                      setVerifiedRecipient(null);
                    }}
                    autoCapitalize="none"
                  />
                  <TouchableOpacity
                    style={[styles.chipButton, { paddingHorizontal: 10, backgroundColor: colors.primaryContainerBg }]}
                    onPress={handleVerifyRecipient}
                    disabled={verifyingHandle}
                    activeOpacity={0.8}
                  >
                    {verifyingHandle ? (
                      <ActivityIndicator size="small" color={colors.primary} />
                    ) : (
                      <Text style={[styles.chipText, { color: colors.primary }]}>Verify</Text>
                    )}
                  </TouchableOpacity>
                </View>

                {recipientError ? (
                  <Text style={[styles.payeeCardHandle, { color: colors.error, marginTop: 6 }]}>
                    ⚠ {recipientError}
                  </Text>
                ) : null}

                {verifiedRecipient ? (
                  <View style={[styles.payeeCardLeft, { marginTop: 8, backgroundColor: colors.successContainerBg, borderRadius: 8, padding: 8 }]}>
                    <View style={styles.payeeCardAvatar}>
                      <Text style={styles.payeeCardInitials}>
                        {verifiedRecipient.display_name_masked[0]?.toUpperCase() || '?'}
                      </Text>
                    </View>
                    <View style={styles.payeeCardMeta}>
                      <Text style={styles.payeeCardName}>{verifiedRecipient.display_name_masked}</Text>
                      <Text style={styles.payeeCardHandle}>{verifiedRecipient.handle} · Verified ✓</Text>
                    </View>
                  </View>
                ) : null}
              </View>
            </View>

            {/* Payment Amount Entry Area */}
            <View style={styles.amountCard}>
              <Text style={styles.amountLabel}>TRANSFER AMOUNT</Text>

              <View style={styles.amountInputRow}>
                <Text style={styles.currencyPrefix}>₹</Text>
                <TextInput
                  style={styles.amountInput}
                  value={amountStr}
                  onChangeText={handleCustomAmountChange}
                  keyboardType="numeric"
                  placeholder="0"
                  placeholderTextColor={colors.textMuted}
                />
              </View>

              {/* Quick Increment Chips */}
              <View style={styles.chipsGrid}>
                {[500, 1000, 2000, 5000].map((val) => (
                  <TouchableOpacity
                    key={val}
                    style={styles.chipButton}
                    onPress={() => handleQuickAmount(val)}
                    activeOpacity={0.7}
                  >
                    <Text style={styles.chipText}>+₹{val.toLocaleString('en-IN')}</Text>
                  </TouchableOpacity>
                ))}
              </View>

              {/* Purpose Note Input */}
              <View style={styles.noteInputRow}>
                <Text style={styles.noteIcon}>📝</Text>
                <TextInput
                  style={styles.noteInput}
                  value={note}
                  onChangeText={setNote}
                  placeholder="Dinner bill split, groceries..."
                  placeholderTextColor={colors.textMuted}
                />
                <Text style={styles.aiSparkleIcon}>✨</Text>
              </View>
            </View>

            {/* Source Account Selector */}
            <View style={styles.accountCard}>
              <View style={styles.accountHeaderRow}>
                <Text style={styles.accountHeaderLabel}>DEBITING FROM</Text>
                <Text style={styles.accountHeaderSub}>SANDBOX LEDGER</Text>
              </View>

              {loadingAccounts ? (
                <ActivityIndicator size="small" color={colors.primary} style={{ marginVertical: 8 }} />
              ) : selectedAccount ? (
                <>
                  <TouchableOpacity
                    style={styles.selectedAccountBox}
                    onPress={() => setShowAccountDropdown(!showAccountDropdown)}
                    activeOpacity={0.8}
                  >
                    <View style={styles.accountBoxLeft}>
                      <View style={styles.bankBadge}>
                        <Text style={styles.bankBadgeText}>
                          {selectedAccount.institution_name?.substring(0, 4).toUpperCase() ||
                            selectedAccount.account_type.substring(0, 3)}
                        </Text>
                      </View>
                      <View style={styles.accountMeta}>
                        <Text style={styles.accountName} numberOfLines={1}>
                          {selectedAccount.name}
                          {selectedAccount.masked_number ? ` ${selectedAccount.masked_number}` : ''}
                        </Text>
                        <Text style={styles.accountBalance}>
                          Balance: ₹{(selectedAccount.balance_paise / 100).toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                        </Text>
                      </View>
                    </View>
                    <Text style={styles.dropdownIcon}>{showAccountDropdown ? '▲' : '▼'}</Text>
                  </TouchableOpacity>

                  {showAccountDropdown && (
                    <View style={styles.accountDropdownList}>
                      {accounts.map((acc) => (
                        <TouchableOpacity
                          key={acc.id}
                          style={[
                            styles.accountDropdownOption,
                            acc.id === selectedAccount.id && styles.accountDropdownOptionSelected,
                          ]}
                          onPress={() => {
                            setSelectedAccount(acc);
                            setShowAccountDropdown(false);
                          }}
                        >
                          <View style={styles.accountBoxLeft}>
                            <View style={styles.bankBadge}>
                              <Text style={styles.bankBadgeText}>
                                {acc.institution_name?.substring(0, 4).toUpperCase() ||
                                  acc.account_type.substring(0, 3)}
                              </Text>
                            </View>
                            <View style={styles.accountMeta}>
                              <Text style={styles.accountName}>{acc.name}</Text>
                              <Text style={styles.accountBalance}>
                                ₹{(acc.balance_paise / 100).toLocaleString('en-IN', { minimumFractionDigits: 2 })} available
                              </Text>
                            </View>
                          </View>
                          {acc.id === selectedAccount.id && <Text style={styles.checkIcon}>✓</Text>}
                        </TouchableOpacity>
                      ))}
                    </View>
                  )}
                </>
              ) : (
                <Text style={[styles.accountBalance, { color: colors.error, padding: 8 }]}>
                  No active accounts found. Create one in your Profile.
                </Text>
              )}
            </View>

            {/* Error message display */}
            {errorMessage ? (
              <View style={styles.errorBox}>
                <Text style={styles.errorText}>⚠ {errorMessage}</Text>
              </View>
            ) : null}

            {/* Primary CTA */}
            <TouchableOpacity
              style={[styles.primaryPayButton, (!verifiedRecipient || !selectedAccount) && { opacity: 0.5 }]}
              onPress={handleTriggerContinue}
              activeOpacity={0.85}
              disabled={!verifiedRecipient || !selectedAccount}
            >
              <Text style={styles.lockIcon}>🔒</Text>
              <Text style={styles.primaryPayButtonText}>
                Continue to Pay ₹{parseAmount(amountStr).toLocaleString('en-IN')}
              </Text>
              <View style={styles.btnDot} />
              <Text style={styles.btnTagText}>SIMULATED INSTANT</Text>
            </TouchableOpacity>
          </>
        )}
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
    receiveQrContent: {
      flex: 1,
      alignItems: 'center',
      gap: 8,
      paddingVertical: 8,
    },
    handleRow: {
      flexDirection: 'row',
      alignItems: 'center',
      justifyContent: 'center',
      gap: 10,
    },
    receiveHandle: {
      fontSize: 16,
      fontWeight: '700',
    },
    copyHandleButton: {
      paddingHorizontal: 10,
      paddingVertical: 6,
      borderRadius: Radii.full,
      backgroundColor: colors.primaryContainerBg,
    },
    copyHandleText: {
      ...Typography.labelSm,
      fontWeight: '700',
    },
    requestAmountLabel: {
      alignSelf: 'flex-start',
      marginTop: 4,
    },
    requestAmountInput: {
      width: '100%',
      minHeight: 44,
      borderWidth: 1,
      borderRadius: Radii.md,
      paddingHorizontal: 12,
      ...Typography.bodyMd,
    },
    requestAmountError: {
      ...Typography.bodySm,
      alignSelf: 'flex-start',
    },
    qrCodeContainer: {
      width: 232,
      height: 232,
      padding: 16,
      alignItems: 'center',
      justifyContent: 'center',
      backgroundColor: '#FFFFFF',
      borderRadius: Radii.md,
      marginTop: 4,
    },
    qrPayloadText: {
      textAlign: 'center',
      overflow: 'hidden',
      flexWrap: 'wrap',
    },
    scrollContent: {
      paddingHorizontal: Spacing.margin,
      paddingTop: Spacing.sm,
      gap: Spacing.sm,
    },
    assuranceBanner: {
      flexDirection: 'row',
      alignItems: 'center',
      justifyContent: 'space-between',
      backgroundColor: colors.surfaceContainer,
      paddingHorizontal: Spacing.md,
      paddingVertical: 10,
      borderRadius: Radii.lg,
      borderWidth: 1,
      borderColor: colors.cardBorder,
    },
    bannerLeft: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 8,
      flex: 1,
    },
    pulseDot: {
      width: 8,
      height: 8,
      borderRadius: 4,
      backgroundColor: colors.primary,
    },
    assuranceText: {
      ...Typography.labelSm,
      color: colors.onSurfaceVariant,
      flex: 1,
    },
    dotSeparator: {
      color: colors.outline,
    },
    shieldIcon: {
      fontSize: 14,
      color: colors.outline,
    },
    hubActionsGrid: {
      flexDirection: 'row',
      gap: Spacing.sm,
    },
    hubActionCard: {
      flex: 1,
      backgroundColor: colors.card,
      borderRadius: Radii.lg,
      padding: 12,
      alignItems: 'center',
      justifyContent: 'center',
      borderWidth: 1,
      borderColor: colors.cardBorder,
    },
    hubActionCardActive: {
      backgroundColor: colors.primary,
      borderColor: colors.primary,
    },
    hubActionIconCircle: {
      width: 36,
      height: 36,
      borderRadius: 18,
      backgroundColor: colors.surfaceContainer,
      alignItems: 'center',
      justifyContent: 'center',
      marginBottom: 6,
    },
    hubActionIconCircleActive: {
      backgroundColor: 'rgba(255, 255, 255, 0.2)',
    },
    hubActionIcon: {
      fontSize: 18,
      fontWeight: '700',
    },
    hubActionIconActive: {
      color: colors.onPrimary,
    },
    hubActionTitle: {
      ...Typography.labelMd,
      color: colors.textPrimary,
      fontWeight: '700',
    },
    hubActionTitleActive: {
      color: colors.onPrimary,
    },
    hubActionSubtitle: {
      ...Typography.labelCaps,
      color: colors.textSecondary,
      marginTop: 2,
    },
    hubActionSubtitleActive: {
      color: colors.onPrimary,
      opacity: 0.85,
    },
    sectionBlock: {
      gap: 6,
      marginTop: 4,
    },
    sectionHeader: {
      flexDirection: 'row',
      justifyContent: 'space-between',
      alignItems: 'center',
      paddingHorizontal: 2,
    },
    sectionTitle: {
      ...Typography.labelMd,
      color: colors.textSecondary,
      fontWeight: '600',
    },
    syncTag: {
      ...Typography.labelCaps,
      color: colors.primary,
      fontWeight: '700',
    },
    payeesScroll: {
      gap: 12,
      paddingVertical: 4,
    },
    payeeItem: {
      alignItems: 'center',
      width: 68,
    },
    payeeAvatar: {
      width: 48,
      height: 48,
      borderRadius: 24,
      backgroundColor: colors.surfaceContainer,
      alignItems: 'center',
      justifyContent: 'center',
      borderWidth: 1.5,
      borderColor: 'transparent',
    },
    payeeAvatarSelected: {
      borderColor: colors.primary,
      backgroundColor: colors.secondaryContainerBg,
    },
    payeeInitials: {
      ...Typography.headlineSm,
      color: colors.primary,
      fontWeight: '700',
    },
    payeeInitialsSelected: {
      color: colors.accentLavender,
    },
    plusIcon: {
      fontSize: 22,
      color: colors.outline,
    },
    payeeName: {
      ...Typography.labelSm,
      color: colors.textPrimary,
      marginTop: 4,
      textAlign: 'center',
    },
    payeeNameSelected: {
      color: colors.primary,
      fontWeight: '700',
    },
    payeeHandle: {
      ...Typography.labelCaps,
      color: colors.textMuted,
      textAlign: 'center',
    },
    payeeCard: {
      backgroundColor: colors.card,
      borderRadius: Radii.lg,
      padding: 12,
      flexDirection: 'row',
      alignItems: 'center',
      justifyContent: 'space-between',
      borderWidth: 1,
      borderColor: colors.cardBorder,
    },
    payeeCardLeft: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 10,
      flex: 1,
    },
    payeeCardAvatar: {
      width: 36,
      height: 36,
      borderRadius: 18,
      backgroundColor: colors.secondaryContainerBg,
      alignItems: 'center',
      justifyContent: 'center',
    },
    payeeCardInitials: {
      ...Typography.labelMd,
      color: colors.accentLavender,
      fontWeight: '700',
    },
    payeeCardMeta: {
      flex: 1,
    },
    payeeCardName: {
      ...Typography.labelMd,
      color: colors.textPrimary,
      fontWeight: '600',
    },
    payeeCardHandle: {
      ...Typography.bodySm,
      color: colors.textMuted,
    },
    verifiedPill: {
      backgroundColor: colors.primaryContainerBg,
      paddingHorizontal: 8,
      paddingVertical: 3,
      borderRadius: Radii.full,
    },
    verifiedPillText: {
      ...Typography.labelCaps,
      color: colors.primary,
      fontWeight: '700',
    },
    customPayeeInputRow: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 8,
      flex: 1,
    },
    customAvatar: {
      width: 32,
      height: 32,
      borderRadius: 16,
      backgroundColor: colors.surfaceContainer,
      alignItems: 'center',
      justifyContent: 'center',
    },
    customAvatarText: {
      color: colors.textSecondary,
      fontWeight: '700',
    },
    customInput: {
      flex: 1,
      ...Typography.bodyMd,
      color: colors.textPrimary,
    },
    amountCard: {
      backgroundColor: colors.card,
      borderRadius: Radii.lg,
      padding: Spacing.md,
      alignItems: 'center',
      borderWidth: 1,
      borderColor: colors.cardBorder,
    },
    amountLabel: {
      ...Typography.labelCaps,
      color: colors.textSecondary,
      letterSpacing: 1,
    },
    amountInputRow: {
      flexDirection: 'row',
      alignItems: 'center',
      justifyContent: 'center',
      marginVertical: 4,
    },
    currencyPrefix: {
      ...Typography.currencyDisplay,
      color: colors.textSecondary,
      marginRight: 4,
    },
    amountInput: {
      ...Typography.currencyDisplay,
      color: colors.textPrimary,
      fontWeight: '700',
      minWidth: 140,
      textAlign: 'center',
    },
    chipsGrid: {
      flexDirection: 'row',
      gap: 6,
      width: '100%',
      marginTop: 8,
    },
    chipButton: {
      flex: 1,
      backgroundColor: colors.surfaceContainer,
      paddingVertical: 8,
      borderRadius: Radii.md,
      alignItems: 'center',
    },
    chipText: {
      ...Typography.labelSm,
      color: colors.textPrimary,
      fontWeight: '600',
    },
    noteInputRow: {
      flexDirection: 'row',
      alignItems: 'center',
      backgroundColor: colors.surfaceContainerLow,
      width: '100%',
      borderRadius: Radii.md,
      paddingHorizontal: 12,
      paddingVertical: 8,
      marginTop: 12,
      gap: 8,
    },
    noteIcon: {
      fontSize: 14,
    },
    noteInput: {
      flex: 1,
      ...Typography.bodySm,
      color: colors.textPrimary,
    },
    aiSparkleIcon: {
      fontSize: 14,
    },
    accountCard: {
      backgroundColor: colors.card,
      borderRadius: Radii.lg,
      padding: Spacing.sm,
      gap: 6,
      borderWidth: 1,
      borderColor: colors.cardBorder,
    },
    accountHeaderRow: {
      flexDirection: 'row',
      justifyContent: 'space-between',
      paddingHorizontal: 4,
    },
    accountHeaderLabel: {
      ...Typography.labelCaps,
      color: colors.textSecondary,
    },
    accountHeaderSub: {
      ...Typography.labelCaps,
      color: colors.tertiary,
    },
    selectedAccountBox: {
      flexDirection: 'row',
      alignItems: 'center',
      justifyContent: 'space-between',
      backgroundColor: colors.surfaceContainer,
      borderRadius: Radii.md,
      padding: 10,
    },
    accountBoxLeft: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 10,
      flex: 1,
    },
    bankBadge: {
      width: 40,
      height: 40,
      borderRadius: Radii.sm,
      backgroundColor: colors.primaryContainerBg,
      alignItems: 'center',
      justifyContent: 'center',
    },
    bankBadgeText: {
      ...Typography.labelSm,
      color: colors.primary,
      fontWeight: '700',
    },
    accountMeta: {
      flex: 1,
    },
    accountName: {
      ...Typography.labelMd,
      color: colors.textPrimary,
      fontWeight: '600',
    },
    accountBalance: {
      ...Typography.bodySm,
      color: colors.textMuted,
      marginTop: 2,
    },
    dropdownIcon: {
      fontSize: 12,
      color: colors.textSecondary,
      marginLeft: 8,
    },
    accountDropdownList: {
      backgroundColor: colors.surfaceContainerHigh,
      borderRadius: Radii.md,
      marginTop: 4,
      overflow: 'hidden',
    },
    accountDropdownOption: {
      flexDirection: 'row',
      alignItems: 'center',
      justifyContent: 'space-between',
      padding: 10,
      borderBottomWidth: 1,
      borderBottomColor: colors.border,
    },
    accountDropdownOptionSelected: {
      backgroundColor: colors.surfaceContainerHighest,
    },
    checkIcon: {
      color: colors.primary,
      fontWeight: '700',
      fontSize: 16,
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
    primaryPayButton: {
      flexDirection: 'row',
      alignItems: 'center',
      justifyContent: 'center',
      backgroundColor: colors.primary,
      borderRadius: Radii.full,
      paddingVertical: 14,
      paddingHorizontal: 16,
      gap: 8,
      shadowColor: colors.primary,
      shadowOffset: { width: 0, height: 4 },
      shadowOpacity: 0.3,
      shadowRadius: 10,
      elevation: 4,
      marginTop: 4,
    },
    lockIcon: {
      fontSize: 14,
    },
    primaryPayButtonText: {
      ...Typography.labelMd,
      color: colors.onPrimary,
      fontWeight: '700',
    },
    btnDot: {
      width: 4,
      height: 4,
      borderRadius: 2,
      backgroundColor: 'rgba(255, 255, 255, 0.4)',
    },
    btnTagText: {
      ...Typography.labelCaps,
      color: colors.onPrimary,
      opacity: 0.9,
      fontWeight: '700',
    },
  });
