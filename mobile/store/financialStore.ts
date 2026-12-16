/**
 * FinSight Isolated Financial Data Store
 * Sourced from Google Stitch reference data and calculated dynamically.
 * Kept strictly isolated from production banking logic.
 */

export interface Transaction {
  id: string;
  title: string;
  subtitle: string;
  category: 'Food' | 'Income' | 'Fitness' | 'Transfer' | 'Housing' | 'Shopping' | 'Transit';
  amountPaise: number; // integer paise
  amountRupees: number;
  isCredit: boolean;
  isTransfer?: boolean;
  dateStr: string;
  fullDate: string;
  badge: string;
  iconSymbol: string;
  refId: string;
  accountName: string;
  accountMasked: string;
  categoryBufferRemaining?: string;
}

export interface SavingsGoal {
  id: string;
  name: string;
  category: 'emergency' | 'home' | 'travel' | 'education' | 'vehicle' | 'other';
  currentAmountRupees: number;
  targetAmountRupees: number;
  deadline: string;
  monthlyPaceRupees: number;
  iconSymbol: string;
  isAutoDebit: boolean;
}

export const INITIAL_SAVINGS_GOALS: SavingsGoal[] = [
  {
    id: 'goal-1',
    name: 'Emergency Fund',
    category: 'emergency',
    currentAmountRupees: 360000,
    targetAmountRupees: 500000,
    deadline: 'Aug 2026',
    monthlyPaceRupees: 15000,
    iconSymbol: '🛡',
    isAutoDebit: true,
  },
  {
    id: 'goal-2',
    name: 'Electric Vehicle (EV)',
    category: 'vehicle',
    currentAmountRupees: 270000,
    targetAmountRupees: 450000,
    deadline: 'Dec 2026',
    monthlyPaceRupees: 20000,
    iconSymbol: '🚗',
    isAutoDebit: true,
  },
  {
    id: 'goal-3',
    name: 'Japan Autumn Trip',
    category: 'travel',
    currentAmountRupees: 180000,
    targetAmountRupees: 300000,
    deadline: 'Oct 2027',
    monthlyPaceRupees: 10000,
    iconSymbol: '✈',
    isAutoDebit: false,
  },
];

