import React, { createContext, useContext, useEffect, useState } from 'react';
import { useColorScheme } from 'react-native';
import * as SecureStore from 'expo-secure-store';

/**
 * FinSight Design Tokens - Nocturne Emerald Intelligence & Daylight Precision
 * Sources:
 * - design-reference/nocturne_emerald_intelligence/DESIGN.md
 * - Premium Fintech Visual Refresh Specification (Dark + Light)
 */

export const DarkColors = {
  // Surface System (Deep Midnight / Obsidian)
  background: '#0B0F19',
  surface: '#111827',
  surfaceDim: '#0F131D',
  elevated: '#171B26',
  card: '#171B26',
  surfaceContainerLowest: '#0A0E18',
  surfaceContainerLow: '#171B26',
  surfaceContainer: '#1C1F2A',
  surfaceContainerHigh: '#262A35',
  surfaceContainerHighest: '#313540',
  surfaceBright: '#353944',

  // Primary Emerald Accent Hierarchy
  primary: '#10B981',           // Emerald (dominant calls to action, net worth growth)
  primaryBright: '#34D399',     // Kinetic Delta Accent (upward delta, active tracks)
  primaryDim: '#4EDEA3',
  primaryContainer: '#10B981',
  primaryContainerBg: 'rgba(16, 185, 129, 0.15)',
  onPrimary: '#003824',

  // Kinetic Lavender & Secondary
  accentLavender: '#818CF8',    // Intelligent Assistant / Algorithmic
  secondary: '#BDC2FF',
  secondaryContainer: '#2F3AA3',
  secondaryContainerBg: 'rgba(129, 140, 248, 0.15)',
  secondaryContainerHover: 'rgba(129, 140, 248, 0.25)',
  onSecondary: '#131E8C',
  onSecondaryContainer: '#A8AFFF',

  // Tertiary
  tertiary: '#45DFA4',
  tertiaryContainer: '#00B982',

  // Status & Error
  error: '#F87171',
  errorBright: '#FFB4AB',
  errorContainer: '#93000A',
  errorContainerBg: 'rgba(239, 68, 68, 0.15)',
  success: '#34D399',
  successContainerBg: 'rgba(52, 211, 153, 0.15)',

  // Text & Content
  textPrimary: '#F8FAFC',
  textSecondary: '#94A3B8',
  textMuted: '#64748B',
  onSurface: '#DFE2F1',
  onSurfaceVariant: '#BBCABF',

  // Borders & Dividers
  outline: '#86948A',
  outlineVariant: 'rgba(255, 255, 255, 0.08)',
  border: 'rgba(255, 255, 255, 0.08)',
  borderElevated: 'rgba(255, 255, 255, 0.12)',
  cardBorder: 'rgba(255, 255, 255, 0.08)',
  divider: 'rgba(255, 255, 255, 0.06)',

  // Dock & Floating
  floatingBarBg: 'rgba(23, 27, 38, 0.92)',
  floatingBarBorder: 'rgba(255, 255, 255, 0.12)',
  shadowColor: '#000000',
  inputBg: '#111827',
  badgeBg: '#1C1F2A',
};

export const LightColors: typeof DarkColors = {
  // Surface System (Crisp, High-Contrast Modern Slate & Pure White)
  background: '#F7F9FC',
  surface: '#FFFFFF',
  surfaceDim: '#EDF2F7',
  elevated: '#FFFFFF',
  card: '#FFFFFF',
  surfaceContainerLowest: '#FFFFFF',
  surfaceContainerLow: '#F8FAFC',
  surfaceContainer: '#F1F5F9',
  surfaceContainerHigh: '#E2E8F0',
  surfaceContainerHighest: '#CBD5E1',
  surfaceBright: '#FFFFFF',

  // Primary Emerald Accent Hierarchy
  primary: '#059669',           // Rich Emerald
  primaryBright: '#10B981',     // Active Emerald
  primaryDim: '#047857',
  primaryContainer: '#E6F7F0',
  primaryContainerBg: 'rgba(5, 150, 105, 0.12)',
  onPrimary: '#FFFFFF',

  // Secondary Indigo / Lavender
  accentLavender: '#6366F1',    // Indigo Intelligence
  secondary: '#4F46E5',
  secondaryContainer: '#EEF2FF',
  secondaryContainerBg: 'rgba(99, 102, 241, 0.10)',
  secondaryContainerHover: 'rgba(99, 102, 241, 0.18)',
  onSecondary: '#FFFFFF',
  onSecondaryContainer: '#3730A3',

  // Tertiary
  tertiary: '#0D9488',
  tertiaryContainer: '#CCFBF1',

  // Status & Error
  error: '#DC2626',
  errorBright: '#EF4444',
  errorContainer: '#FEE2E2',
  errorContainerBg: 'rgba(220, 38, 38, 0.10)',
  success: '#10B981',
  successContainerBg: 'rgba(16, 185, 129, 0.12)',

  // Text & Content
  textPrimary: '#111827',
  textSecondary: '#64748B',
  textMuted: '#94A3B8',
  onSurface: '#1E293B',
  onSurfaceVariant: '#475569',

  // Borders & Dividers
  outline: '#CBD5E1',
  outlineVariant: 'rgba(0, 0, 0, 0.06)',
  border: 'rgba(0, 0, 0, 0.08)',
  borderElevated: 'rgba(0, 0, 0, 0.10)',
  cardBorder: 'rgba(0, 0, 0, 0.08)',
  divider: 'rgba(0, 0, 0, 0.06)',

  // Dock & Floating
  floatingBarBg: 'rgba(255, 255, 255, 0.94)',
  floatingBarBorder: 'rgba(0, 0, 0, 0.10)',
  shadowColor: '#64748B',
  inputBg: '#F8FAFC',
  badgeBg: '#F1F5F9',
};

// Default export fallback for backward compatibility
export const Colors = DarkColors;
export type ThemeColors = typeof DarkColors;

export const Spacing = {
  xs: 4,
  sm: 8,
  md: 16,
  lg: 24,
  xl: 32,
  margin: 16,
  gutter: 16,
};

export const Radii = {
  xs: 4,
  sm: 8,
  md: 12,
  lg: 16,
  xl: 20,
  full: 9999,
};

export const Typography = {
  headlineXl: { fontSize: 32, fontWeight: '700' as const, lineHeight: 40 },
  headlineLg: { fontSize: 26, fontWeight: '700' as const, lineHeight: 34 },
  headlineMd: { fontSize: 22, fontWeight: '700' as const, lineHeight: 28 },
  headlineSm: { fontSize: 18, fontWeight: '600' as const, lineHeight: 24 },
  currencyDisplay: { fontSize: 32, fontWeight: '700' as const, lineHeight: 38 },
  currencyLarge: { fontSize: 24, fontWeight: '600' as const, lineHeight: 32 },
  currencyBody: { fontSize: 16, fontWeight: '600' as const, lineHeight: 24 },
  bodyLg: { fontSize: 16, fontWeight: '400' as const, lineHeight: 24 },
  bodyMd: { fontSize: 14, fontWeight: '400' as const, lineHeight: 20 },
  bodySm: { fontSize: 12, fontWeight: '400' as const, lineHeight: 16 },
  labelMd: { fontSize: 13, fontWeight: '600' as const, lineHeight: 16 },
  labelSm: { fontSize: 11, fontWeight: '600' as const, lineHeight: 14 },
  labelCaps: { fontSize: 10, fontWeight: '700' as const, lineHeight: 12, letterSpacing: 0.8 },
};

export type ThemePreference = 'system' | 'light' | 'dark';

export interface ThemeContextValue {
  colors: ThemeColors;
  themePreference: ThemePreference;
  activeTheme: 'light' | 'dark';
  isDark: boolean;
  setThemePreference: (pref: ThemePreference) => void;
  cycleTheme: () => void;
}

const THEME_STORAGE_KEY = 'finsight_theme_preference';

const ThemeContext = createContext<ThemeContextValue>({
  colors: DarkColors,
  themePreference: 'dark',
  activeTheme: 'dark',
  isDark: true,
  setThemePreference: () => {},
  cycleTheme: () => {},
});

export function ThemeProvider({ children }: { children: React.ReactNode }) {
  const systemScheme = useColorScheme();
  const [themePreference, setPreferenceState] = useState<ThemePreference>('dark');

  useEffect(() => {
    // Load persisted theme preference asynchronously
    const loadTheme = async () => {
      try {
        const saved = await SecureStore.getItemAsync(THEME_STORAGE_KEY);
        if (saved === 'system' || saved === 'light' || saved === 'dark') {
          setPreferenceState(saved);
        }
      } catch {
        // Fallback for web or uninitialized secure store
        try {
          if (typeof localStorage !== 'undefined') {
            const saved = localStorage.getItem(THEME_STORAGE_KEY);
            if (saved === 'system' || saved === 'light' || saved === 'dark') {
              setPreferenceState(saved);
            }
          }
        } catch {
          // Ignore fallback error
        }
      }
    };
    loadTheme();
  }, []);

  const setThemePreference = async (pref: ThemePreference) => {
    setPreferenceState(pref);
    try {
      await SecureStore.setItemAsync(THEME_STORAGE_KEY, pref);
    } catch {
      try {
        if (typeof localStorage !== 'undefined') {
          localStorage.setItem(THEME_STORAGE_KEY, pref);
        }
      } catch {
        // Ignore fallback error
      }
    }
  };

  const cycleTheme = () => {
    if (themePreference === 'system') {
      setThemePreference('dark');
    } else if (themePreference === 'dark') {
      setThemePreference('light');
    } else {
      setThemePreference('system');
    }
  };

  const activeTheme: 'light' | 'dark' =
    themePreference === 'system'
      ? systemScheme === 'light'
        ? 'light'
        : 'dark'
      : themePreference;

  const colors = activeTheme === 'light' ? LightColors : DarkColors;
  const isDark = activeTheme === 'dark';

  return React.createElement(
    ThemeContext.Provider,
    {
      value: {
        colors,
        themePreference,
        activeTheme,
        isDark,
        setThemePreference,
        cycleTheme,
      },
    },
    children
  );
}

export function useTheme() {
  return useContext(ThemeContext);
}
