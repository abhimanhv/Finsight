import React, { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, Alert, StyleSheet, Text, View } from 'react-native';
import SavingsGoalsOverviewScreen from './SavingsGoalsOverviewScreen';
import CreateEditSavingsGoalScreen from './CreateEditSavingsGoalScreen';
import { SavingsGoal } from '../store/financialStore';
import { Colors } from '../theme';
import { authenticatedGet, authenticatedPost, authenticatedRequest } from '../services/auth';
import { ApiError } from '../services/api';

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
  created_at: string;
  updated_at: string;
}

function mapBackendToGoal(bg: BackendGoal): SavingsGoal {
  return {
    id: bg.id,
    name: bg.name,
    category: (bg.category as SavingsGoal['category']) || 'emergency',
    currentAmountRupees: Math.round(bg.current_paise / 100),
    targetAmountRupees: Math.round(bg.target_paise / 100),
    deadline: bg.deadline_label,
    monthlyPaceRupees: Math.round(bg.monthly_pace_paise / 100),
    iconSymbol: bg.icon_symbol || '🎯',
    isAutoDebit: bg.is_auto_debit,
  };
}

export default function SavingsGoalsFlowCoordinator() {
  const [goals, setGoals] = useState<SavingsGoal[]>([]);
  const [loading, setLoading] = useState(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [activeStep, setActiveStep] = useState<'overview' | 'create_edit'>('overview');
  const [editingGoal, setEditingGoal] = useState<SavingsGoal | null>(null);

  const fetchGoals = useCallback(async () => {
    setLoading(true);
    setErrorMessage(null);
    try {
      const data = await authenticatedGet<BackendGoal[]>('/goals');
      setGoals(data.map(mapBackendToGoal));
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : 'Could not load savings goals.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void fetchGoals();
  }, [fetchGoals]);

  const handleCreateNew = () => {
    setEditingGoal(null);
    setActiveStep('create_edit');
  };

  const handleEdit = (goal: SavingsGoal) => {
    setEditingGoal(goal);
    setActiveStep('create_edit');
  };

  const handleSaveGoal = async (savedGoal: SavingsGoal) => {
    try {
      if (editingGoal) {
        await authenticatedRequest<BackendGoal>(`/goals/${editingGoal.id}`, {
          method: 'PATCH',
          body: {
            name: savedGoal.name,
            category: savedGoal.category,
            target_paise: Math.round(savedGoal.targetAmountRupees * 100),
            deadline_label: savedGoal.deadline,
            monthly_pace_paise: Math.round(savedGoal.monthlyPaceRupees * 100),
            icon_symbol: savedGoal.iconSymbol,
            is_auto_debit: savedGoal.isAutoDebit,
          },
        });
      } else {
        await authenticatedPost<BackendGoal>('/goals', {
          name: savedGoal.name,
          category: savedGoal.category,
          target_paise: Math.round(savedGoal.targetAmountRupees * 100),
          current_paise: Math.round(savedGoal.currentAmountRupees * 100),
          deadline_label: savedGoal.deadline,
          monthly_pace_paise: Math.round(savedGoal.monthlyPaceRupees * 100),
          icon_symbol: savedGoal.iconSymbol,
          is_auto_debit: savedGoal.isAutoDebit,
        });
      }
      await fetchGoals();
      setActiveStep('overview');
    } catch (err) {
      Alert.alert('Error', err instanceof ApiError ? err.message : 'Could not save savings goal.');
    }
  };

  const handleDeleteGoal = async (goalId: string) => {
    try {
      await authenticatedRequest(`/goals/${goalId}`, { method: 'DELETE' });
      await fetchGoals();
      setActiveStep('overview');
    } catch (err) {
      Alert.alert('Error', err instanceof ApiError ? err.message : 'Could not delete savings goal.');
    }
  };

  if (loading && goals.length === 0) {
    return (
      <View style={[styles.container, styles.centered]}>
        <ActivityIndicator size="large" color={Colors.primary} />
        <Text style={styles.loadingText}>Loading savings goals...</Text>
      </View>
    );
  }

  return (
    <View style={styles.container}>
      {errorMessage ? (
        <View style={styles.errorBanner}>
          <Text style={styles.errorText}>⚠ {errorMessage}</Text>
        </View>
      ) : null}
      {activeStep === 'overview' ? (
        <SavingsGoalsOverviewScreen
          goals={goals}
          onCreateGoal={handleCreateNew}
          onEditGoal={handleEdit}
        />
      ) : (
        <CreateEditSavingsGoalScreen
          initialGoal={editingGoal}
          onSaveGoal={handleSaveGoal}
          onDeleteGoal={handleDeleteGoal}
          onCancel={() => setActiveStep('overview')}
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
  errorBanner: {
    backgroundColor: 'rgba(239, 68, 68, 0.15)',
    padding: 10,
    borderBottomWidth: 1,
    borderBottomColor: Colors.error,
  },
  errorText: {
    color: Colors.error,
    fontSize: 13,
    textAlign: 'center',
  },
});
