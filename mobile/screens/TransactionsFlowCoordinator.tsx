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
  category_id?: string | null;
  idempotency_key?: string | null;
}

interface ApiCategory {
  id: string;
  name: string;
  kind: string;
  icon_symbol: string | null;
}

interface TransactionsFlowCoordinatorProps {
  onBack?: () => void;
}

export default function TransactionsFlowCoordinator({
  onBack,
}: TransactionsFlowCoordinatorProps) {
  const [transactions, setTransactions] = useState<Transaction[]>([]);
  const [categories, setCategories] = useState<ApiCategory[]>([]);
  const [selectedTx, setSelectedTx] = useState<Transaction | null>(null);
  const [loading, setLoading] = useState(true);
  const [requestError, setRequestError] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setRequestError(null);
    try {
      const [txData, catData] = await Promise.all([
        authenticatedGet<ApiTransaction[]>('/transactions'),
        authenticatedGet<ApiCategory[]>('/categories'),
      ]);
      setCategories(catData);

      const catMap = new Map(catData.map((c) => [c.id, c.name]));

      const mapped: Transaction[] = txData.map((transaction) => {
        const isCredit = transaction.transaction_type === 'DEPOSIT' || transaction.transaction_type === 'UPI_RECEIPT';
        const catName = (transaction.category_id && catMap.get(transaction.category_id)) ||
          (isCredit ? 'Income' : 'Transfer');

        const dateIso = transaction.transacted_at || transaction.created_at || new Date().toISOString();
        const dateObj = new Date(dateIso);

        return {
          id: transaction.id,
          title: transaction.note || transaction.description || (isCredit ? 'Credit Received' : 'Payment / Transfer'),
          subtitle: `Sandbox Ledger • ${dateObj.toLocaleDateString()}`,
          category: catName as Transaction['category'],
          amountPaise: transaction.amount_paise,
          amountRupees: Math.round(transaction.amount_paise / 100),
          isCredit,
          dateStr: dateObj.toLocaleDateString('en-IN', { day: 'numeric', month: 'short' }),
          fullDate: dateObj.toLocaleString('en-IN'),
          badge: transaction.transaction_type,
          iconSymbol: isCredit ? '💼' : '💸',
          refId: transaction.idempotency_key || `FS-TX-${transaction.id.slice(0, 8)}`,
          accountName: 'FinSight Wallet',
          accountMasked: '•••• 1001',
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
