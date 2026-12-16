import React, { useState, useEffect, useRef } from 'react';
import { StyleSheet, View } from 'react-native';
import { useNavigation, useRoute } from '@react-navigation/native';
import * as Crypto from 'expo-crypto';

import PaymentsHubScreen, { Account, Payee } from './PaymentsHubScreen';
import RecipientConfirmationScreen from './RecipientConfirmationScreen';
import PaymentReviewScreen from './PaymentReviewScreen';
import PaymentReceiptScreen from './PaymentReceiptScreen';
import { Colors } from '../theme';

interface PaymentsFlowCoordinatorProps {
  onReturnToHome: () => void;
}

type PaymentStep = 'hub' | 'confirmation' | 'review' | 'receipt';

interface PaymentState {
  recipient: Payee;
  amount: number;
  note: string;
  account: Account;
  idempotencyKey: string;
  referenceId: string;
  timestamp: string;
  reconciledBalance: number;
}

function createIdempotencyKey(): string {
  try {
    return `fs-p2p-${Crypto.randomUUID()}`;
  } catch {
    return `fs-p2p-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
  }
}

const DEFAULT_PAYMENT_STATE: PaymentState = {
  recipient: {
    id: '',
    name: '',
    handle: '',
    initials: '?',
    bankNode: 'FinSight Sandbox Node',
  },
  amount: 0,
  note: '',
  account: {
    id: '',
    account_type: 'WALLET',
    name: 'FinSight Wallet',
    institution_name: null,
    masked_number: null,
    currency: 'INR',
    upi_vpa: null,
    is_active: true,
    balance_paise: 0,
  },
  idempotencyKey: '',
  referenceId: '',
  timestamp: '',
  reconciledBalance: 0,
};

export default function PaymentsFlowCoordinator({ onReturnToHome }: PaymentsFlowCoordinatorProps) {
  const navigation = useNavigation<any>();
  const route = useRoute<any>();
  const [step, setStep] = useState<PaymentStep>('hub');
  const [paymentData, setPaymentData] = useState<PaymentState>(DEFAULT_PAYMENT_STATE);

  // Deduplication refs to prevent double-processing on re-render
  const lastProcessedScanId = useRef<string | null>(null);
  const lastProcessedPaymentResultId = useRef<string | null>(null);

  // Listen for QR scan results delivered via serializable route params
  useEffect(() => {
    const params = route.params as any;
    if (!params?.scannedData || !params?.scanId) return;
    if (params.scanId === lastProcessedScanId.current) return;

    lastProcessedScanId.current = params.scanId;
    const { recipient, amount } = params.scannedData;

    setPaymentData((prev) => ({
      ...prev,
      recipient,
      amount: amount ?? prev.amount,
      idempotencyKey: createIdempotencyKey(),
    }));
    setStep('confirmation');

    // Clear consumed params to prevent re-trigger if user navigates away and back
    if (navigation.setParams) {
      navigation.setParams({ scannedData: undefined, scanId: undefined });
    }
  }, [route.params]);

  // Listen for payment success results delivered via serializable route params
  useEffect(() => {
    const params = route.params as any;
    if (!params?.paymentSuccess || !params?.paymentResultId) return;
    if (params.paymentResultId === lastProcessedPaymentResultId.current) return;

    lastProcessedPaymentResultId.current = params.paymentResultId;
    const result = params.paymentSuccess;

    setPaymentData((prev) => ({
      ...prev,
      referenceId: result.referenceId,
      timestamp: result.timestamp,
      reconciledBalance: result.reconciledBalance,
      // Preserve recipient/amount/note/account from the successful payment
      ...(result.recipient ? { recipient: result.recipient } : {}),
      ...(result.amount != null ? { amount: result.amount } : {}),
      ...(result.note != null ? { note: result.note } : {}),
      ...(result.account ? { account: result.account } : {}),
    }));
    setStep('receipt');

    // Clear consumed params
    if (navigation.setParams) {
      navigation.setParams({ paymentSuccess: undefined, paymentResultId: undefined });
    }
  }, [route.params]);

  // Step 1: Payments Hub -> Step 2: Recipient Confirmation
  const handleHubContinue = (data: {
    recipient: Payee;
    amount: number;
    note: string;
    account: Account;
  }) => {
    setPaymentData((prev) => ({
      ...prev,
      recipient: data.recipient,
      amount: data.amount,
      note: data.note,
      account: data.account,
      idempotencyKey: createIdempotencyKey(),
    }));
    setStep('confirmation');
  };

  // QR scanner integration – no callback passed; results arrive via route params
  const handleShowQR = () => {
    navigation.navigate('QRScanner');
  };

  // Step 2: Confirmation -> Step 3: Payment Review
  const handleProceedToReview = () => setStep('review');

  // Step 3: Review -> Step 4: Success Receipt (used only for direct prop-based flow)
  const handleConfirmSuccess = (receipt: {
    referenceId: string;
    timestamp: string;
    reconciledBalance: number;
  }) => {
    setPaymentData((prev) => ({
      ...prev,
      referenceId: receipt.referenceId,
      timestamp: receipt.timestamp,
      reconciledBalance: receipt.reconciledBalance,
    }));
    setStep('receipt');
  };

  // Make another payment (resets to Hub with fresh state)
  const handleResetFlow = () => {
    setPaymentData({ ...DEFAULT_PAYMENT_STATE, idempotencyKey: '' });
    setStep('hub');
  };

  return (
    <View style={styles.container}>
      {step === 'hub' && (
        <PaymentsHubScreen onContinue={handleHubContinue} onShowQR={handleShowQR} />
      )}

      {step === 'confirmation' && (
        <RecipientConfirmationScreen
          paymentData={paymentData}
          onProceedToReview={handleProceedToReview}
          onCancel={() => setStep('hub')}
        />
      )}

      {step === 'review' && (
        <PaymentReviewScreen
          paymentData={paymentData}
          onConfirmSuccess={handleConfirmSuccess}
          onEditDetails={() => setStep('hub')}
        />
      )}

      {step === 'receipt' && (
        <PaymentReceiptScreen
          receiptData={paymentData}
          onReturnToHome={onReturnToHome}
          onMakeAnotherPayment={handleResetFlow}
        />
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    backgroundColor: Colors.background,
  },
});
