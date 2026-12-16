import React, { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, Alert, StyleSheet, Text, View } from 'react-native';
import TransactionHistoryScreen from './TransactionHistoryScreen';
import TransactionDetailsScreen from './TransactionDetailsScreen';
import { Transaction } from '../store/financialStore';
import { Colors } from '../theme';
import { authenticatedGet, authenticatedPost, authenticatedRequest } from '../services/auth';
import { ApiError } from '../services/api';

interface ApiTransaction {
  id: string;
  note?: string | null;
  description?: string | null;
  transaction_type: string;
  created_at?: string;
  transacted_at?: string;
  amount_paise: number;
  source_account_id?: string | null;
  destination_account_id?: string | null;
  category_id?: string | null;
  idempotency_key?: string | null;
}

interface ApiCategory {
  id: string;
  name: string;
  kind: string;
  icon_symbol: string | null;
}

interface ApiAccount {
  id: string;
  name: string;
  masked_number: string | null;
}

export interface AuthoritativeCashflow {
  month_key: string;
  inflow_paise: number;
  outflow_paise: number;
  net_savings_paise: number;
  savings_rate_pct: number;
  transaction_count: number;
}

interface OverviewPayload {
  cashflow: AuthoritativeCashflow;
}

const CREDIT_TYPES = new Set([
  'DEPOSIT',
  'UPI_RECEIPT',
  'REFUND',
  'CASH_INCOME',
  'OPENING_BALANCE',
]);
const TRANSFER_TYPES = new Set(['TRANSFER', 'REVERSAL']);

interface TransactionsFlowCoordinatorProps {
  onBack?: () => void;
}

export default function TransactionsFlowCoordinator({
  onBack,
}: TransactionsFlowCoordinatorProps) {
  const [transactions, setTransactions] = useState<Transaction[]>([]);
  const [categories, setCategories] = useState<ApiCategory[]>([]);
  const [cashflow, setCashflow] = useState<AuthoritativeCashflow | null>(null);
  const [selectedTx, setSelectedTx] = useState<Transaction | null>(null);
  const [loading, setLoading] = useState(true);
  const [requestError, setRequestError] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setRequestError(null);
    try {
      const [txData, catData, acctData, overviewData] = await Promise.all([
        authenticatedGet<ApiTransaction[]>('/transactions'),
        authenticatedGet<ApiCategory[]>('/categories'),
        authenticatedGet<ApiAccount[]>('/accounts').catch(() => [] as ApiAccount[]),
        authenticatedGet<OverviewPayload>('/insights/overview').catch(() => null),
      ]);
      setCategories(catData);
      setCashflow(overviewData?.cashflow ?? null);

      const catMap = new Map(catData.map((c) => [c.id, c.name]));
      const acctMap = new Map(acctData.map((a) => [a.id, a]));

      const mapped: Transaction[] = txData.map((transaction) => {
        const isTransfer = TRANSFER_TYPES.has(transaction.transaction_type);
        const isCredit = !isTransfer && CREDIT_TYPES.has(transaction.transaction_type);
        const catName = (transaction.category_id && catMap.get(transaction.category_id)) ||
          (isTransfer ? 'Transfer' : isCredit ? 'Income' : 'Transfer');

        const accountRef =
          acctMap.get(transaction.source_account_id ?? '') ||
          acctMap.get(transaction.destination_account_id ?? '');

        const dateIso = transaction.transacted_at || transaction.created_at || new Date().toISOString();
        const dateObj = new Date(dateIso);

        const defaultTitle = isTransfer
          ? 'Internal Transfer'
          : transaction.transaction_type === 'UPI_RECEIPT'
          ? 'Payment Received'
          : isCredit
          ? 'Credit Received'
          : 'Payment / Transfer';

        return {
          id: transaction.id,
          title: transaction.note || transaction.description || defaultTitle,
          subtitle: `Sandbox Ledger • ${dateObj.toLocaleDateString()}`,
          category: catName as Transaction['category'],
          amountPaise: transaction.amount_paise,
          amountRupees: transaction.amount_paise / 100,
          isCredit,
          isTransfer,
          dateStr: dateObj.toLocaleDateString('en-IN', { day: 'numeric', month: 'short' }),
          fullDate: dateObj.toLocaleString('en-IN'),
          badge: transaction.transaction_type,
          iconSymbol: isTransfer ? '⇄' : isCredit ? '💼' : '💸',
          refId: transaction.idempotency_key || `FS-TX-${transaction.id.slice(0, 8)}`,
          accountName: accountRef?.name || 'FinSight Account',
          accountMasked: accountRef?.masked_number ? `•••• ${accountRef.masked_number}` : 'SANDBOX',
        };
      });
      setTransactions(mapped);
    } catch (error) {
      setRequestError(
        error instanceof Error ? error.message : 'Could not load transactions from backend.',
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  // Edit transaction note or category
  const handleUpdateTransaction = async (txId: string, note?: string, categoryId?: string) => {
    try {
      await authenticatedRequest(`/transactions/${txId}`, {
        method: 'PATCH',
        body: { note, category_id: categoryId },
      });
      await loadData();
    } catch (err) {
      Alert.alert('Error', err instanceof ApiError ? err.message : 'Could not update transaction.');
    }
  };

  if (loading && transactions.length === 0) {
    return (
      <View style={[styles.container, styles.centered]}>
        <ActivityIndicator size="large" color={Colors.primary} />
        <Text style={styles.loadingText}>Loading transactions...</Text>
      </View>
    );
  }

  return (
    <View style={styles.container}>
      {requestError ? <Text style={styles.requestError}>⚠ {requestError}</Text> : null}
      {selectedTx ? (
        <TransactionDetailsScreen
          transaction={selectedTx}
          onBack={() => setSelectedTx(null)}
        />
      ) : (
        <TransactionHistoryScreen
          transactions={transactions}
          cashflow={cashflow}
          onSelectTransaction={(tx) => setSelectedTx(tx)}
          onBack={onBack}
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
  centered: {
    justifyContent: 'center',
    alignItems: 'center',
    padding: 24,
  },
  loadingText: {
    color: Colors.textSecondary,
    marginTop: 12,
    fontSize: 14,
  },
  requestError: {
    color: Colors.error,
    padding: 12,
    textAlign: 'center',
    backgroundColor: 'rgba(239, 68, 68, 0.1)',
  },
});
