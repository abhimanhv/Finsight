import React, { useCallback, useEffect, useState } from 'react';
import {
  ActivityIndicator,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from 'react-native';
import { useFocusEffect, useNavigation } from '@react-navigation/native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Radii, Spacing, Typography, useTheme, ThemeColors } from '../theme';
import {
  authenticatedGet,
  authenticatedPost,
  authenticatedRunStressTestSimulation,
} from '../services/auth';
import { getUserInitials, useAuth } from '../store/authStore';

interface Cashflow {
  month_key: string;
  inflow_paise: number;
  outflow_paise: number;
  net_savings_paise: number;
  savings_rate_pct: number;
  transaction_count: number;
  category_breakdown: CategoryBreakdown[];
}

interface CategoryBreakdown {
  category: string;
  amount_paise: number;
  share_pct: number;
}

interface HealthPillar {
  score: number;
  max_score: number;
  runway_months?: number;
  anomaly_count?: number;
}

interface Overview {
  cashflow: Cashflow;
  category_breakdown: CategoryBreakdown[];
  health_score: {
    total_score: number;
    grade: string;
    breakdown: {
      savings_rate_score: HealthPillar;
      budget_adherence_score: HealthPillar;
      liquidity_runway_score: HealthPillar;
      spending_stability_score: HealthPillar;
    };
  };
  anomalies: {
    status: string;
    anomalies: Array<{
      transaction_id: string;
      title: string;
      category: string;
      amount_paise: number;
      baseline_median_paise: number;
      z_score: number | null;
      reason: string;
    }>;
  };
  forecast: {
    status: string;
    predicted_outflow_paise: number;
    low_estimate_paise?: number;
    high_estimate_paise?: number;
    trend_direction?: string;
    confidence: string;
    method: string;
  };
  goal_feasibility: Array<{
    goal_id: string;
    name: string;
    progress_pct: number;
    months_to_target_at_current_pace: number | null;
    feasibility: 'on_track' | 'behind_pace' | 'completed';
  }>;
}

interface PurchaseImpact {
  can_afford_from_liquid: boolean;
  post_purchase_liquid_paise: number;
  recommendation: string;
  budget_impact: {
    has_budget: boolean;
    breaches_budget: boolean;
    breach_amount_paise: number;
  };
}

interface StressTestResult {
  liquid_before_paise: number;
  liquid_after_shock_paise: number;
  runway_months: number | null;
  goal_shortfall_risk: Record<string, number>;
  goal_delay_months: Record<string, number>;
  goals_under_stress: string[];
  recourse_plan: Record<string, number>;
  required_monthly_recovery_paise: number;
  max_recoverable_capacity_paise: number;
  infeasible_via_cuts: boolean;
}

interface FinancialInsightsScreenProps {
  onNavigateToGoal?: () => void;
}

const PURCHASE_CATEGORIES = ['Shopping', 'Food', 'Transit', 'Utilities', 'Fitness', 'Housing'];
const CATEGORY_COLORS = ['#818CF8', '#10B981', '#45DFA4', '#F59E0B', '#F87171', '#38BDF8'];
const INCOME_SHOCKS = [0, 10, 20, 30, 50];
const EXPENSE_INFLATION = [0, 10, 20, 30];
const EMERGENCY_OUTFLOWS = [0, 10_000, 15_000, 25_000, 50_000];
const HEALTH_PILLARS: Array<{ key: keyof Overview['health_score']['breakdown']; label: string }> = [
  { key: 'savings_rate_score', label: 'Savings rate' },
  { key: 'budget_adherence_score', label: 'Budget adherence' },
  { key: 'liquidity_runway_score', label: 'Liquidity runway' },
  { key: 'spending_stability_score', label: 'Spending stability' },
];

function formatPaise(paise: number): string {
  const sign = paise < 0 ? '-' : '';
  return `${sign}₹${(Math.abs(paise) / 100).toLocaleString('en-IN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

function SectionCard({
  title,
  colors,
  children,
}: {
  title: string;
  colors: ThemeColors;
  children: React.ReactNode;
}) {
  return (
    <View style={[styles.card, { backgroundColor: colors.card, borderColor: colors.cardBorder }]}>
      <Text style={[styles.cardTitle, { color: colors.textPrimary }]}>{title}</Text>
      {children}
    </View>
  );
}

export default function FinancialInsightsScreen({
  onNavigateToGoal,
}: FinancialInsightsScreenProps) {
  const insets = useSafeAreaInsets();
  const navigation = useNavigation<any>();
  const { colors } = useTheme();
  const { user } = useAuth();
  const openProfile = () => {
    const parent = navigation.getParent?.();
    if (parent) {
      parent.navigate('Profile');
    } else {
      navigation.navigate('Profile');
    }
  };
  const [overview, setOverview] = useState<Overview | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [purchaseAmount, setPurchaseAmount] = useState('');
  const [purchaseCategory, setPurchaseCategory] = useState(PURCHASE_CATEGORIES[0]);
  const [purchaseImpact, setPurchaseImpact] = useState<PurchaseImpact | null>(null);
  const [simulating, setSimulating] = useState(false);
  const [simulationError, setSimulationError] = useState<string | null>(null);
  const [incomeShockPct, setIncomeShockPct] = useState(0);
  const [expenseInflationPct, setExpenseInflationPct] = useState(0);
  const [emergencyOutflowPaise, setEmergencyOutflowPaise] = useState(0);
  const [stressResult, setStressResult] = useState<StressTestResult | null>(null);
  const [stressLoading, setStressLoading] = useState(false);
  const [stressError, setStressError] = useState<string | null>(null);
  const loadOverview = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const data = await authenticatedGet<Overview>('/insights/overview');
      setOverview(data);
    } catch (error) {
      setLoadError(error instanceof Error ? error.message : 'Could not load financial insights.');
    } finally {
      setLoading(false);
    }
  }, []);

  useFocusEffect(
    useCallback(() => {
      void loadOverview();
    }, [loadOverview]),
  );

  const simulatePurchase = useCallback(async () => {
    const normalizedAmount = purchaseAmount.trim().replace(/,/g, '');
    if (!/^\d+(\.\d{0,2})?$/.test(normalizedAmount)) {
      setSimulationError('Enter a valid purchase amount in rupees.');
      return;
    }
    const amountPaise = Math.round(Number(normalizedAmount) * 100);
    if (!Number.isSafeInteger(amountPaise) || amountPaise <= 0) {
      setSimulationError('Enter an amount greater than ₹0.');
      return;
    }

    setSimulating(true);
    setSimulationError(null);
    setPurchaseImpact(null);
    try {
      const result = await authenticatedPost<PurchaseImpact>('/insights/simulate-purchase', {
        amount_paise: amountPaise,
        category_name: purchaseCategory,
        label: 'Planned Purchase',
      });
      setPurchaseImpact(result);
    } catch (error) {
      setSimulationError(error instanceof Error ? error.message : 'Could not simulate this purchase.');
    } finally {
      setSimulating(false);
    }
  }, [purchaseAmount, purchaseCategory]);

  useEffect(() => {
    const timeoutId = setTimeout(() => {
      setStressLoading(true);
      setStressError(null);
      void authenticatedRunStressTestSimulation({
        delta_inc: incomeShockPct / 100,
        delta_exp: expenseInflationPct / 100,
        delta_shock_paise: emergencyOutflowPaise,
        horizon_months: 12,
      })
        .then((result) => setStressResult(result as StressTestResult))
        .catch((error: unknown) => {
          setStressError(error instanceof Error ? error.message : 'Could not run the shock stress test.');
        })
        .finally(() => setStressLoading(false));
    }, 300);
    return () => clearTimeout(timeoutId);
  }, [incomeShockPct, expenseInflationPct, emergencyOutflowPaise]);

  const categories = overview?.category_breakdown ?? [];
  const topCategory = categories.reduce<CategoryBreakdown | null>(
    (top, category) => (!top || category.amount_paise > top.amount_paise ? category : top),
    null,
  );

  return (
    <View style={[styles.screen, { backgroundColor: colors.background, paddingTop: insets.top }]}>
      <View style={[styles.header, { backgroundColor: colors.surfaceDim, borderBottomColor: colors.border }]}>
        <View style={styles.brandRow}>
          <View style={[styles.logoBadge, { backgroundColor: colors.primaryContainerBg }]}>
            <Text style={[styles.logoGlyph, { color: colors.primary }]}>❖</Text>
          </View>
          <Text style={[styles.brandTitle, { color: colors.textPrimary }]}>FinSight</Text>
          <View style={[styles.headerPill, { backgroundColor: colors.secondaryContainerBg }]}>
            <Text style={[styles.headerPillText, { color: colors.accentLavender }]}>INSIGHTS</Text>
          </View>
        </View>
        <TouchableOpacity
          style={[styles.avatar, { borderColor: colors.primary, backgroundColor: colors.surfaceContainerHigh }]}
          onPress={openProfile}
          accessibilityRole="button"
          accessibilityLabel="Open profile"
        >
          <Text style={[styles.avatarText, { color: colors.primaryBright }]}>
            {getUserInitials(user?.display_name ?? 'U')}
          </Text>
        </TouchableOpacity>
      </View>

      <ScrollView
        contentContainerStyle={[styles.content, { paddingBottom: insets.bottom + 100 }]}
        showsVerticalScrollIndicator={false}
      >
        {loadError && (
          <View style={[styles.notice, { backgroundColor: colors.errorContainerBg, borderColor: colors.error }]}>
            <Text style={[styles.noticeText, { color: colors.error }]}>{loadError}</Text>
            <TouchableOpacity onPress={() => void loadOverview()} disabled={loading}>
              <Text style={[styles.link, { color: colors.error }]}>Retry</Text>
            </TouchableOpacity>
          </View>
        )}

        {!overview && loading && (
          <View style={styles.centerState}>
            <ActivityIndicator color={colors.primary} />
            <Text style={[styles.mutedText, { color: colors.textSecondary }]}>Loading your financial insights…</Text>
          </View>
        )}

        {!overview && !loading && !loadError && (
          <View style={styles.centerState}>
            <Text style={[styles.mutedText, { color: colors.textSecondary }]}>
              No insights were returned for this account.
            </Text>
            <TouchableOpacity onPress={() => void loadOverview()}>
              <Text style={[styles.link, { color: colors.primary }]}>Retry</Text>
            </TouchableOpacity>
          </View>
        )}

        {overview && (
          <>
            <View style={[styles.eyebrow, { backgroundColor: colors.surfaceContainer, borderColor: colors.cardBorder }]}>
              <View style={[styles.statusDot, { backgroundColor: colors.primary }]} />
              <Text style={[styles.eyebrowText, { color: colors.onSurfaceVariant }]}>
                LIVE ACCOUNT ANALYTICS
              </Text>
            </View>

            <SectionCard title="Monthly Cash Flow" colors={colors}>
              <View style={styles.monthAndRate}>
                <Text style={[styles.monthText, { color: colors.textSecondary }]}>
                  {new Date(`${overview.cashflow.month_key}-01T00:00:00Z`).toLocaleDateString('en-IN', {
                    month: 'long',
                    year: 'numeric',
                    timeZone: 'UTC',
                  })}
                </Text>
                <Text style={[styles.rateBadge, { color: colors.primary, backgroundColor: colors.primaryContainerBg }]}>
                  {overview.cashflow.savings_rate_pct}% saved
                </Text>
              </View>
              <View style={styles.metricsRow}>
                <Metric label="INFLOW" value={formatPaise(overview.cashflow.inflow_paise)} color={colors.primary} />
                <Metric label="OUTFLOW" value={formatPaise(overview.cashflow.outflow_paise)} color={colors.error} />
              </View>
              <View style={[styles.netRow, { backgroundColor: colors.surfaceContainer }]}>
                <Text style={[styles.netLabel, { color: colors.textPrimary }]}>Net savings</Text>
                <Text style={[styles.netValue, { color: overview.cashflow.net_savings_paise >= 0 ? colors.primary : colors.error }]}>
                  {formatPaise(overview.cashflow.net_savings_paise)}
                </Text>
              </View>
              <Text style={[styles.smallNote, { color: colors.textMuted }]}>
                {overview.cashflow.transaction_count} posted transactions this month
              </Text>
            </SectionCard>

            <SectionCard title="Category Breakdown" colors={colors}>
              {categories.length === 0 ? (
                <Text style={[styles.mutedText, { color: colors.textSecondary }]}>
                  No categorized outflows recorded this month.
                </Text>
              ) : (
                <>
                  <View style={[styles.segmentTrack, { backgroundColor: colors.surfaceContainerHigh }]}>
                    {categories.map((category, index) => (
                      <View
                        key={category.category}
                        style={{
                          width: `${Math.max(0, Math.min(100, category.share_pct))}%`,
                          backgroundColor: CATEGORY_COLORS[index % CATEGORY_COLORS.length],
                          height: 8,
                        }}
                      />
                    ))}
                  </View>
                  {topCategory && (
                    <Text style={[styles.smallNote, { color: colors.textSecondary }]}>
                      Top category: {topCategory.category} ({topCategory.share_pct}%)
                    </Text>
                  )}
                  {categories.map((category, index) => (
                    <View key={category.category} style={[styles.categoryRow, { borderBottomColor: colors.border }]}>
                      <View style={styles.categoryNameWrap}>
                        <View style={[styles.categoryDot, { backgroundColor: CATEGORY_COLORS[index % CATEGORY_COLORS.length] }]} />
                        <Text style={[styles.categoryName, { color: colors.textPrimary }]}>{category.category}</Text>
                      </View>
                      <Text style={[styles.categoryValue, { color: colors.textSecondary }]}>
                        {formatPaise(category.amount_paise)} · {category.share_pct}%
                      </Text>
                    </View>
                  ))}
                </>
              )}
            </SectionCard>

            <SectionCard title="Financial Health Score" colors={colors}>
              <View style={styles.scoreHeader}>
                <Text style={[styles.scoreNumber, { color: colors.primary }]}>
                  {overview.health_score.total_score}
                  <Text style={[styles.scoreOutOf, { color: colors.textSecondary }]}> / 100</Text>
                </Text>
                <Text style={[styles.rateBadge, { color: colors.accentLavender, backgroundColor: colors.secondaryContainerBg }]}>
                  {overview.health_score.grade}
                </Text>
              </View>
              {HEALTH_PILLARS.map((pillar) => {
                const item = overview.health_score.breakdown[pillar.key];
                return (
                  <View key={pillar.key} style={styles.pillar}>
                    <View style={styles.pillarLabels}>
                      <Text style={[styles.categoryName, { color: colors.textPrimary }]}>{pillar.label}</Text>
                      <Text style={[styles.categoryValue, { color: colors.textSecondary }]}>
                        {item.score} / {item.max_score}
                      </Text>
                    </View>
                    <View style={[styles.progressTrack, { backgroundColor: colors.surfaceContainerHigh }]}>
                      <View
                        style={[
                          styles.progressFill,
                          {
                            width: `${item.max_score ? (item.score / item.max_score) * 100 : 0}%`,
                            backgroundColor: colors.primary,
                          },
                        ]}
                      />
                    </View>
                    {pillar.key === 'liquidity_runway_score' && item.runway_months !== undefined && (
                      <Text style={[styles.smallNote, { color: colors.textMuted }]}>
                        {item.runway_months} months of liquidity runway
                      </Text>
                    )}
                    {pillar.key === 'spending_stability_score' && item.anomaly_count !== undefined && (
                      <Text style={[styles.smallNote, { color: colors.textMuted }]}>
                        {item.anomaly_count} detected anomalies
                      </Text>
                    )}
                  </View>
                );
              })}
            </SectionCard>

            <SectionCard title="Next-Month Expense Forecast" colors={colors}>
              <Text style={[styles.forecastAmount, { color: colors.textPrimary }]}>
                {formatPaise(overview.forecast.predicted_outflow_paise)}
              </Text>
              <Text style={[styles.mutedText, { color: colors.textSecondary }]}>Predicted outflow</Text>
              {overview.forecast.low_estimate_paise !== undefined &&
                overview.forecast.high_estimate_paise !== undefined ? (
                <Text style={[styles.forecastRange, { color: colors.textSecondary }]}>
                  Range: {formatPaise(overview.forecast.low_estimate_paise)} – {formatPaise(overview.forecast.high_estimate_paise)}
                </Text>
              ) : (
                <Text style={[styles.forecastRange, { color: colors.textSecondary }]}>
                  Confidence range unavailable: insufficient monthly history.
                </Text>
              )}
              <View style={styles.badgeRow}>
                <Badge text={overview.forecast.trend_direction ?? 'trend unavailable'} colors={colors} />
                <Badge
                  text={overview.forecast.method === 'weighted_moving_average_trend'
                    ? 'Weighted moving average'
                    : 'Current-month baseline'}
                  colors={colors}
                />
                <Badge text={`${overview.forecast.confidence} confidence`} colors={colors} />
              </View>
            </SectionCard>

            <SectionCard title="Spending Anomalies · MAD + IQR" colors={colors}>
              {overview.anomalies.status === 'insufficient_data' ? (
                <Badge text="Needs at least 5 debit transactions for anomaly baseline" colors={colors} />
              ) : overview.anomalies.anomalies.length === 0 ? (
                <Badge text="No statistical anomalies detected" colors={colors} />
              ) : (
                overview.anomalies.anomalies.map((anomaly) => (
                  <View key={anomaly.transaction_id} style={[styles.anomalyItem, { backgroundColor: colors.surfaceContainer }]}>
                    <View style={styles.pillarLabels}>
                      <Text style={[styles.categoryName, { color: colors.textPrimary }]}>{anomaly.title}</Text>
                      <Text style={[styles.categoryValue, { color: colors.error }]}>{formatPaise(anomaly.amount_paise)}</Text>
                    </View>
                    <Text style={[styles.smallNote, { color: colors.textSecondary }]}>
                      {anomaly.category} · baseline median {formatPaise(anomaly.baseline_median_paise)}
                      {' · '}Z-score {anomaly.z_score === null ? 'unavailable' : anomaly.z_score}
                    </Text>
                    <Text style={[styles.smallNote, { color: colors.textSecondary }]}>{anomaly.reason}</Text>
                  </View>
                ))
              )}
            </SectionCard>

            <SectionCard title="Savings Goals Feasibility" colors={colors}>
              {overview.goal_feasibility.length === 0 ? (
                <Text style={[styles.mutedText, { color: colors.textSecondary }]}>No active savings goals to evaluate.</Text>
              ) : (
                overview.goal_feasibility.map((goal) => (
                  <View key={goal.goal_id} style={[styles.goalItem, { borderBottomColor: colors.border }]}>
                    <View style={styles.pillarLabels}>
                      <Text style={[styles.categoryName, { color: colors.textPrimary, flex: 1 }]}>{goal.name}</Text>
                      <Badge text={goal.feasibility.replace('_', ' ')} colors={colors} />
                    </View>
                    <View style={[styles.progressTrack, { backgroundColor: colors.surfaceContainerHigh }]}>
                      <View style={[styles.progressFill, { width: `${Math.max(0, Math.min(100, goal.progress_pct))}%`, backgroundColor: colors.primary }]} />
                    </View>
                    <Text style={[styles.smallNote, { color: colors.textSecondary }]}>
                      {goal.progress_pct}% complete · {goal.months_to_target_at_current_pace === null
                        ? 'Time to target unavailable at current pace'
                        : `${goal.months_to_target_at_current_pace} months to target at current pace`}
                    </Text>
                  </View>
                ))
              )}
              {onNavigateToGoal && (
                <TouchableOpacity
                  style={[styles.secondaryButton, { borderColor: colors.accentLavender }]}
                  onPress={onNavigateToGoal}
                  activeOpacity={0.75}
                >
                  <Text style={[styles.secondaryButtonText, { color: colors.accentLavender }]}>Open Goals</Text>
                </TouchableOpacity>
              )}
            </SectionCard>
          </>
        )}

        <SectionCard title="What-If Shock Stress-Test & Recourse" colors={colors}>
          <Text style={[styles.mutedText, { color: colors.textSecondary }]}>
            Adjust income, inflation, and emergency outflow assumptions. Results sync automatically.
          </Text>

          <Text style={[styles.inputLabel, { color: colors.textSecondary }]}>INCOME SHOCK</Text>
          <View style={styles.categoryChoices}>
            {INCOME_SHOCKS.map((value) => (
              <TouchableOpacity
                key={value}
                onPress={() => setIncomeShockPct(value)}
                style={[
                  styles.categoryChoice,
                  {
                    backgroundColor: incomeShockPct === value ? colors.primaryContainerBg : colors.surfaceContainer,
                    borderColor: incomeShockPct === value ? colors.primary : colors.border,
                  },
                ]}
              >
                <Text style={[styles.choiceText, { color: incomeShockPct === value ? colors.primary : colors.textSecondary }]}>
                  {value}%
                </Text>
              </TouchableOpacity>
            ))}
          </View>

          <Text style={[styles.inputLabel, { color: colors.textSecondary }]}>EXPENSE INFLATION</Text>
          <View style={styles.categoryChoices}>
            {EXPENSE_INFLATION.map((value) => (
              <TouchableOpacity
                key={value}
                onPress={() => setExpenseInflationPct(value)}
                style={[
                  styles.categoryChoice,
                  {
                    backgroundColor: expenseInflationPct === value ? colors.primaryContainerBg : colors.surfaceContainer,
                    borderColor: expenseInflationPct === value ? colors.primary : colors.border,
                  },
                ]}
              >
                <Text style={[styles.choiceText, { color: expenseInflationPct === value ? colors.primary : colors.textSecondary }]}>
                  {value}%
                </Text>
              </TouchableOpacity>
            ))}
          </View>

          <Text style={[styles.inputLabel, { color: colors.textSecondary }]}>EMERGENCY OUTFLOW</Text>
          <View style={styles.categoryChoices}>
            {EMERGENCY_OUTFLOWS.map((paise) => (
              <TouchableOpacity
                key={paise}
                onPress={() => setEmergencyOutflowPaise(paise)}
                style={[
                  styles.categoryChoice,
                  {
                    backgroundColor: emergencyOutflowPaise === paise ? colors.primaryContainerBg : colors.surfaceContainer,
                    borderColor: emergencyOutflowPaise === paise ? colors.primary : colors.border,
                  },
                ]}
              >
                <Text style={[styles.choiceText, { color: emergencyOutflowPaise === paise ? colors.primary : colors.textSecondary }]}>
                  {paise === 0 ? '₹0' : `₹${(paise / 100).toLocaleString('en-IN')}`}
                </Text>
              </TouchableOpacity>
            ))}
          </View>

          <View style={[styles.simulationResult, { backgroundColor: colors.surfaceContainer }]}>
            <Text style={[styles.resultValue, { color: colors.textPrimary }]}>
              Local adjusted liquid buffer:{' '}
              {formatPaise(
                (stressResult?.liquid_before_paise ?? 0) - emergencyOutflowPaise,
              )}
            </Text>
            {stressLoading && (
              <View style={styles.pillarLabels}>
                <ActivityIndicator size="small" color={colors.primary} />
                <Text style={[styles.smallNote, { color: colors.textSecondary }]}>Syncing stress test…</Text>
              </View>
            )}
            {stressError && <Text style={[styles.errorText, { color: colors.error }]}>{stressError}</Text>}
            {stressResult && (
              <>
                <Text style={[styles.resultValue, { color: colors.textPrimary }]}>
                  Adjusted liquid buffer: {formatPaise(stressResult.liquid_after_shock_paise)}
                </Text>
                <Badge
                  text={
                    stressResult.runway_months === null
                      ? '> 12 mo runway'
                      : `${stressResult.runway_months} mo runway`
                  }
                  colors={colors}
                  warning={stressResult.runway_months !== null}
                />

                {stressResult.goals_under_stress.length > 0 && (
                  <View style={styles.categoryChoices}>
                    {stressResult.goals_under_stress.map((goalId) => {
                      const risk = stressResult.goal_shortfall_risk[goalId] ?? 0;
                      const tier = risk === 0 ? 'On-Track' : risk <= 0.20 ? 'Moderate' : 'Critical';
                      const delay = stressResult.goal_delay_months[goalId] ?? 0;
                      return (
                        <View key={goalId} style={[styles.goalRiskItem, { backgroundColor: colors.surfaceContainerHigh }]}>
                          <Badge
                            text={tier}
                            colors={colors}
                            warning={tier !== 'On-Track'}
                          />
                          <Text style={[styles.smallNote, { color: colors.textSecondary }]}>
                            {goalId.slice(0, 8)} · risk {(risk * 100).toFixed(1)}%
                          </Text>
                          <Text style={[styles.smallNote, { color: colors.textSecondary }]}>
                            Projected delay: {delay} mo
                          </Text>
                        </View>
                      );
                    })}
                  </View>
                )}

                {stressResult.infeasible_via_cuts ? (
                  <View style={[styles.notice, { backgroundColor: colors.errorContainerBg, borderColor: colors.error }]}>
                    <Text style={[styles.noticeText, { color: colors.error }]}>
                      Infeasible via spending cuts alone — consider extending the goal deadline.
                    </Text>
                  </View>
                ) : (
                  <View style={styles.recourseList}>
                    {Object.entries(stressResult.recourse_plan).length === 0 ? (
                      <Text style={[styles.smallNote, { color: colors.textSecondary }]}>
                        No discretionary category trims are currently recommended.
                      </Text>
                    ) : Object.entries(stressResult.recourse_plan).map(([category, cut]) => (
                      <View key={category} style={styles.pillarLabels}>
                        <Text style={[styles.categoryName, { color: colors.textPrimary }]}>{category}</Text>
                        <Text style={[styles.categoryValue, { color: colors.primary }]}>
                          -{formatPaise(cut)}
                        </Text>
                      </View>
                    ))}
                  </View>
                )}
              </>
            )}
          </View>
        </SectionCard>

        <SectionCard title="What-If Purchase Impact" colors={colors}>
          <Text style={[styles.mutedText, { color: colors.textSecondary }]}>
            Check a planned purchase against your liquid balance and category budget.
          </Text>
          <TextInput
            style={[styles.amountInput, { backgroundColor: colors.inputBg, borderColor: colors.border, color: colors.textPrimary }]}
            value={purchaseAmount}
            onChangeText={setPurchaseAmount}
            keyboardType="decimal-pad"
            placeholder="Amount in ₹"
            placeholderTextColor={colors.textMuted}
            accessibilityLabel="Purchase amount in rupees"
          />
          <Text style={[styles.inputLabel, { color: colors.textSecondary }]}>CATEGORY</Text>
          <View style={styles.categoryChoices}>
            {PURCHASE_CATEGORIES.map((category) => {
              const selected = purchaseCategory === category;
              return (
                <TouchableOpacity
                  key={category}
                  onPress={() => setPurchaseCategory(category)}
                  style={[
                    styles.categoryChoice,
                    {
                      backgroundColor: selected ? colors.primaryContainerBg : colors.surfaceContainer,
                      borderColor: selected ? colors.primary : colors.border,
                    },
                  ]}
                  accessibilityRole="button"
                  accessibilityState={{ selected }}
                >
                  <Text style={[styles.choiceText, { color: selected ? colors.primary : colors.textSecondary }]}>
                    {category}
                  </Text>
                </TouchableOpacity>
              );
            })}
          </View>
          <TouchableOpacity
            style={[styles.primaryButton, { backgroundColor: colors.primary, opacity: simulating ? 0.65 : 1 }]}
            onPress={() => void simulatePurchase()}
            disabled={simulating}
            activeOpacity={0.8}
          >
            {simulating
              ? <ActivityIndicator color={colors.onPrimary} />
              : <Text style={[styles.primaryButtonText, { color: colors.onPrimary }]}>Simulate Impact</Text>}
          </TouchableOpacity>
          {simulationError && <Text style={[styles.errorText, { color: colors.error }]}>{simulationError}</Text>}
          {purchaseImpact && (
            <View style={[styles.simulationResult, { backgroundColor: colors.surfaceContainer }]}>
              <Badge
                text={purchaseImpact.can_afford_from_liquid ? 'Affordable from liquid funds' : 'Exceeds liquid balance'}
                colors={colors}
                warning={!purchaseImpact.can_afford_from_liquid}
              />
              <Text style={[styles.resultValue, { color: colors.textPrimary }]}>
                Post-purchase liquid: {formatPaise(purchaseImpact.post_purchase_liquid_paise)}
              </Text>
              {purchaseImpact.budget_impact.breaches_budget && (
                <Text style={[styles.errorText, { color: colors.error }]}>
                  Budget breach: {formatPaise(purchaseImpact.budget_impact.breach_amount_paise)} over budget.
                </Text>
              )}
              <Text style={[styles.recommendation, { color: colors.textSecondary }]}>
                {purchaseImpact.recommendation}
              </Text>
            </View>
          )}
        </SectionCard>
      </ScrollView>
    </View>
  );
}

function Metric({ label, value, color }: { label: string; value: string; color: string }) {
  const { colors } = useTheme();
  return (
    <View style={[styles.metricTile, { backgroundColor: colors.surfaceContainer }]}>
      <Text style={[styles.metricLabel, { color: colors.textSecondary }]}>{label}</Text>
      <Text style={[styles.metricValue, { color }]}>{value}</Text>
    </View>
  );
}

function Badge({ text, colors, warning = false }: { text: string; colors: ThemeColors; warning?: boolean }) {
  return (
    <View style={[styles.badge, { backgroundColor: warning ? colors.errorContainerBg : colors.secondaryContainerBg }]}>
      <Text style={[styles.badgeText, { color: warning ? colors.error : colors.accentLavender }]}>{text}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1 },
  header: {
    height: 56,
    paddingHorizontal: Spacing.margin,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    borderBottomWidth: 1,
  },
  brandRow: { flexDirection: 'row', alignItems: 'center', gap: Spacing.xs },
  logoBadge: { width: 28, height: 28, borderRadius: Radii.sm, alignItems: 'center', justifyContent: 'center' },
  logoGlyph: { fontSize: 18, fontWeight: '800' },
  brandTitle: { ...Typography.headlineSm, fontWeight: '700' },
  headerPill: { paddingHorizontal: 7, paddingVertical: 3, borderRadius: Radii.full },
  headerPillText: { ...Typography.labelCaps },
  avatar: { width: 32, height: 32, borderWidth: 1.5, borderRadius: 16, alignItems: 'center', justifyContent: 'center' },
  avatarText: { ...Typography.labelSm, fontWeight: '700' },
  content: { paddingHorizontal: Spacing.margin, paddingTop: Spacing.sm, gap: Spacing.sm },
  card: { borderWidth: 1, borderRadius: Radii.lg, padding: Spacing.md, gap: 12 },
  cardTitle: { ...Typography.headlineSm, fontWeight: '700' },
  eyebrow: {
    alignSelf: 'center', flexDirection: 'row', alignItems: 'center', gap: 7,
    borderWidth: 1, borderRadius: Radii.full, paddingHorizontal: 12, paddingVertical: 6,
  },
  statusDot: { width: 6, height: 6, borderRadius: 3 },
  eyebrowText: { ...Typography.labelCaps },
  monthAndRate: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  monthText: { ...Typography.bodySm },
  rateBadge: { ...Typography.labelSm, borderRadius: Radii.full, overflow: 'hidden', paddingHorizontal: 9, paddingVertical: 5 },
  metricsRow: { flexDirection: 'row', gap: 10 },
  metricTile: { flex: 1, borderRadius: Radii.md, padding: 12, gap: 5 },
  metricLabel: { ...Typography.labelCaps },
  metricValue: { ...Typography.headlineSm, fontWeight: '700' },
  netRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', padding: 12, borderRadius: Radii.md },
  netLabel: { ...Typography.bodyMd, fontWeight: '600' },
  netValue: { ...Typography.currencyBody, fontWeight: '700' },
  smallNote: { ...Typography.bodySm, lineHeight: 18 },
  segmentTrack: { height: 8, flexDirection: 'row', borderRadius: Radii.full, overflow: 'hidden' },
  categoryRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingVertical: 8, borderBottomWidth: 1 },
  categoryNameWrap: { flexDirection: 'row', alignItems: 'center', gap: 9, flex: 1 },
  categoryDot: { width: 9, height: 9, borderRadius: 5 },
  categoryName: { ...Typography.bodyMd, fontWeight: '500' },
  categoryValue: { ...Typography.bodySm, textAlign: 'right' },
  scoreHeader: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  scoreNumber: { ...Typography.currencyDisplay },
  scoreOutOf: { ...Typography.bodyMd, fontWeight: '500' },
  pillar: { gap: 5 },
  pillarLabels: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 8 },
  progressTrack: { height: 7, borderRadius: Radii.full, overflow: 'hidden' },
  progressFill: { height: '100%', borderRadius: Radii.full },
  forecastAmount: { ...Typography.currencyDisplay },
  mutedText: { ...Typography.bodySm, lineHeight: 18 },
  forecastRange: { ...Typography.bodyMd, marginTop: 3 },
  badgeRow: { flexDirection: 'row', flexWrap: 'wrap', gap: 7 },
  badge: { alignSelf: 'flex-start', borderRadius: Radii.full, paddingHorizontal: 9, paddingVertical: 5 },
  badgeText: { ...Typography.labelSm, textTransform: 'capitalize' },
  anomalyItem: { borderRadius: Radii.md, padding: 10, gap: 6 },
  goalItem: { paddingBottom: 10, marginBottom: 2, borderBottomWidth: 1, gap: 7 },
  secondaryButton: { alignSelf: 'flex-start', borderWidth: 1, borderRadius: Radii.full, paddingHorizontal: 14, paddingVertical: 9 },
  secondaryButtonText: { ...Typography.labelSm, fontWeight: '700' },
  amountInput: { height: 46, borderWidth: 1, borderRadius: Radii.md, paddingHorizontal: 12, ...Typography.bodyMd },
  inputLabel: { ...Typography.labelCaps },
  categoryChoices: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  categoryChoice: { borderWidth: 1, borderRadius: Radii.full, paddingHorizontal: 11, paddingVertical: 7 },
  choiceText: { ...Typography.labelSm },
  primaryButton: { minHeight: 44, alignItems: 'center', justifyContent: 'center', borderRadius: Radii.full, paddingHorizontal: 16, paddingVertical: 10 },
  primaryButtonText: { ...Typography.labelMd, fontWeight: '700' },
  simulationResult: { borderRadius: Radii.md, padding: 12, gap: 8 },
  resultValue: { ...Typography.bodyMd, fontWeight: '600' },
  goalRiskItem: { flexGrow: 1, minWidth: 150, borderRadius: Radii.md, padding: 9, gap: 5 },
  recourseList: { gap: 7 },
  recommendation: { ...Typography.bodySm, lineHeight: 18 },
  errorText: { ...Typography.bodySm, lineHeight: 18 },
  notice: { borderWidth: 1, borderRadius: Radii.md, padding: 12, gap: 8 },
  noticeText: { ...Typography.bodySm, lineHeight: 18 },
  link: { ...Typography.labelSm, fontWeight: '700' },
  centerState: { alignItems: 'center', justifyContent: 'center', padding: 24, gap: 12 },
});
