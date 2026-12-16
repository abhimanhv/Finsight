import React, { useEffect, useState } from 'react';
import {
  Alert,
  Dimensions,
  Keyboard,
  Modal,
  Platform,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from 'react-native';
import { NavigationContainer } from '@react-navigation/native';
import { createNativeStackNavigator } from '@react-navigation/native-stack';
import { createBottomTabNavigator, BottomTabBarProps } from '@react-navigation/bottom-tabs';
import {
  SafeAreaProvider,
  initialWindowMetrics,
  useSafeAreaInsets,
} from 'react-native-safe-area-context';
import { StatusBar } from 'expo-status-bar';

import HomeScreen from './screens/HomeScreen';
import PaymentsFlowCoordinator from './screens/PaymentsFlowCoordinator';
import FinAIScreen from './screens/FinAIScreen';
import FinancialInsightsScreen from './screens/FinancialInsightsScreen';
import SavingsGoalsFlowCoordinator from './screens/SavingsGoalsFlowCoordinator';
import TransactionsFlowCoordinator from './screens/TransactionsFlowCoordinator';
import QRScannerScreen from './screens/QRScannerScreen';
import VerifyPinScreen from './screens/VerifyPinScreen';
import ProfileScreen from './screens/ProfileScreen';
import { ConnectionTest } from './components/ConnectionTest';
import { Radii, Typography, ThemeProvider, useTheme } from './theme';
import { AuthProvider, useAuth } from './store/authStore';
import {
  AuthScreen,
  SessionRestoreScreen,
  WebAuthUnsupportedScreen,
} from './screens/AuthScreen';

const RootStack = createNativeStackNavigator();
const Tab = createBottomTabNavigator();

const PRIMARY_TABS = [
  { name: 'Home', icon: '⌂', label: 'Home', isAi: false },
  { name: 'Payments', icon: '↗', label: 'Payments', isAi: false },
  { name: 'FinAI', icon: '✨', label: 'FinAI', isAi: true },
  { name: 'Insights', icon: '📊', label: 'Insights', isAi: false },
  { name: 'Goals', icon: '🎯', label: 'Goals', isAi: false },
] as const;

function CustomFloatingTabBar({ state, descriptors, navigation }: BottomTabBarProps) {
  const insets = useSafeAreaInsets();
  const { colors, isDark } = useTheme();
  const [keyboardVisible, setKeyboardVisible] = useState(false);

  useEffect(() => {
    const showEvent = Platform.OS === 'ios' ? 'keyboardWillShow' : 'keyboardDidShow';
    const hideEvent = Platform.OS === 'ios' ? 'keyboardWillHide' : 'keyboardDidHide';
    const showSubscription = Keyboard.addListener(showEvent, () => setKeyboardVisible(true));
    const hideSubscription = Keyboard.addListener(hideEvent, () => setKeyboardVisible(false));

    return () => {
      showSubscription.remove();
      hideSubscription.remove();
    };
  }, []);

  // Exactly five visible tabs
  const visibleRoutes = state.routes.filter((route: any) =>
    PRIMARY_TABS.some((tab) => tab.name === route.name)
  );

  if (keyboardVisible) return null;

  return (
    <View style={[navStyles.floatingBarWrapper, { bottom: Math.max(insets.bottom, 12) }]}>
      <View
        style={[
          navStyles.floatingBar,
          {
            backgroundColor: colors.floatingBarBg,
            borderColor: colors.floatingBarBorder,
            shadowColor: colors.shadowColor,
            shadowOpacity: isDark ? 0.5 : 0.12,
          },
        ]}
      >
        {visibleRoutes.map((route: any) => {
          const tabConfig = PRIMARY_TABS.find((t) => t.name === route.name) || {
            icon: '⌂',
            label: route.name,
            isAi: false,
          };
          const routeIndex = state.routes.findIndex((r: any) => r.key === route.key);
          const isFocused = state.index === routeIndex;

          const onPress = () => {
            const event = navigation.emit({
              type: 'tabPress',
              target: route.key,
              canPreventDefault: true,
            });

            if (!isFocused && !event.defaultPrevented) {
              navigation.navigate(route.name);
            }
          };

          const iconColor = isFocused
            ? tabConfig.isAi
              ? colors.accentLavender
              : colors.primary
            : tabConfig.isAi
            ? colors.accentLavender
            : colors.textSecondary;

          const textColor = isFocused
            ? tabConfig.isAi
              ? colors.accentLavender
              : colors.primary
            : colors.textSecondary;

          return (
            <TouchableOpacity
              key={route.key}
              accessibilityRole="button"
              accessibilityState={isFocused ? { selected: true } : {}}
              onPress={onPress}
              style={[
                navStyles.tabItem,
                tabConfig.isAi && isFocused && {
                  borderRadius: Radii.full,
                  backgroundColor: colors.secondaryContainerBg,
                },
              ]}
              activeOpacity={0.8}
            >
              <Text
                style={[
                  navStyles.tabIcon,
                  { color: iconColor },
                  tabConfig.isAi && { fontSize: 19 },
                ]}
              >
                {tabConfig.icon}
              </Text>
              <Text
                style={[
                  navStyles.tabLabel,
                  { color: textColor },
                  isFocused && navStyles.tabLabelActive,
                ]}
              >
                {tabConfig.label}
              </Text>
              {isFocused && (
                <View
                  style={[
                    navStyles.activeDot,
                    {
                      backgroundColor: tabConfig.isAi
                        ? colors.accentLavender
                        : colors.primary,
                    },
                  ]}
                />
              )}
            </TouchableOpacity>
          );
        })}
      </View>
    </View>
  );
}

interface MainTabsProps {
  user: NonNullable<ReturnType<typeof useAuth>['user']>;
  onLogout: () => Promise<string | null>;
  onOpenHealthModal: () => void;
  onOpenTransactionsModal: () => void;
}

function MainTabNavigator({
  user,
  onLogout,
  onOpenHealthModal,
  onOpenTransactionsModal,
}: MainTabsProps) {
  return (
    <Tab.Navigator
      tabBar={(props: BottomTabBarProps) => <CustomFloatingTabBar {...props} />}
      screenOptions={{
        headerShown: false,
      }}
    >
      <Tab.Screen name="Home">
        {({ navigation }: { navigation: any }) => (
          <HomeScreen
            user={user}
            onLogout={onLogout}
            onNavigateToPayments={() => navigation.navigate('Payments')}
            onNavigateToHealthCheck={onOpenHealthModal}
            onNavigateToTransactions={onOpenTransactionsModal}
            onNavigateToInsights={() => navigation.navigate('Insights')}
            onNavigateToGoals={() => navigation.navigate('Goals')}
          />
        )}
      </Tab.Screen>

      <Tab.Screen name="Payments">
        {({ navigation }: { navigation: any }) => (
          <PaymentsFlowCoordinator
            onReturnToHome={() => navigation.navigate('Home')}
          />
        )}
      </Tab.Screen>

      <Tab.Screen name="FinAI" component={FinAIScreen} />

      <Tab.Screen name="Insights">
        {({ navigation }: { navigation: any }) => (
          <FinancialInsightsScreen
            onNavigateToGoal={() => navigation.navigate('Goals')}
          />
        )}
      </Tab.Screen>

      <Tab.Screen name="Goals">
        {() => <SavingsGoalsFlowCoordinator />}
      </Tab.Screen>
    </Tab.Navigator>
  );
}

function AuthenticatedNavigator({ user }: { user: NonNullable<ReturnType<typeof useAuth>['user']> }) {
  const { colors, isDark } = useTheme();
  const { logout } = useAuth();
  const [showHealthModal, setShowHealthModal] = useState(false);
  const [showTransactionsModal, setShowTransactionsModal] = useState(false);

  return (
    <>
      <StatusBar style={isDark ? 'light' : 'dark'} />
      <NavigationContainer>
        <RootStack.Navigator
          screenOptions={{
            headerShown: false,
            animation: 'slide_from_right',
          }}
        >
          {/* Main 5-tab application */}
          <RootStack.Screen name="MainTabs">
            {() => (
              <MainTabNavigator
                user={user}
                onLogout={logout}
                onOpenHealthModal={() => setShowHealthModal(true)}
                onOpenTransactionsModal={() => setShowTransactionsModal(true)}
              />
            )}
          </RootStack.Screen>

          {/* Hidden full-screen utility routes: NO bottom tab bar rendered */}
          <RootStack.Screen
            name="QRScanner"
            component={QRScannerScreen}
            options={{
              presentation: 'fullScreenModal',
              animation: 'slide_from_bottom',
            }}
          />

          <RootStack.Screen
            name="VerifyPin"
            component={VerifyPinScreen}
            options={{
              presentation: 'fullScreenModal',
              animation: 'slide_from_bottom',
            }}
          />

          <RootStack.Screen
            name="Profile"
            component={ProfileScreen}
            options={{
              presentation: 'modal',
              animation: 'slide_from_bottom',
            }}
          />
        </RootStack.Navigator>
      </NavigationContainer>

      {/* Transactions History & Details Modal */}
      <Modal
        visible={showTransactionsModal}
        animationType="slide"
        presentationStyle="pageSheet"
        onRequestClose={() => setShowTransactionsModal(false)}
      >
        <TransactionsFlowCoordinator
          onBack={() => setShowTransactionsModal(false)}
        />
      </Modal>

      {/* Development Health Check Modal to preserve Milestone 1 connection test */}
      <Modal
        visible={showHealthModal}
        animationType="slide"
        presentationStyle="pageSheet"
        onRequestClose={() => setShowHealthModal(false)}
      >
        <View style={[navStyles.modalHeader, { backgroundColor: colors.surfaceDim, borderBottomColor: colors.border }]}>
          <TouchableOpacity
            style={[navStyles.closeBtn, { backgroundColor: colors.surfaceContainerHigh }]}
            onPress={() => setShowHealthModal(false)}
          >
            <Text style={[navStyles.closeBtnText, { color: colors.primary }]}>✕ Close Health Check</Text>
          </TouchableOpacity>
        </View>
        <ConnectionTest />
      </Modal>
    </>
  );
}

function AuthGate() {
  const auth = useAuth();

  if (auth.status === 'unsupported' || Platform.OS === 'web') {
    return <WebAuthUnsupportedScreen />;
  }
  if (auth.status === 'restoring') {
    return <SessionRestoreScreen />;
  }
  if (auth.status === 'error') {
    return (
      <SessionRestoreScreen
        error={auth.restorationError ?? 'Could not restore your session.'}
        onRetry={() => void auth.retryRestoration()}
        onSignOut={() => {
          void auth.logout().then((warning) => {
            if (warning) {
              Alert.alert(
                'Local session cleared',
                `The server session could not be revoked: ${warning}`,
              );
            }
          });
        }}
      />
    );
  }
  if (auth.status === 'unauthenticated' || !auth.user) {
    return <AuthScreen />;
  }

  return <AuthenticatedNavigator key={auth.user.id} user={auth.user} />;
}

const FALLBACK_INITIAL_METRICS = {
  frame: {
    x: 0,
    y: 0,
    width: Dimensions.get('window').width,
    height: Dimensions.get('window').height,
  },
  insets: { top: 0, right: 0, bottom: 0, left: 0 },
};

export default function AppNavigator() {
  return (
    <SafeAreaProvider initialMetrics={initialWindowMetrics ?? FALLBACK_INITIAL_METRICS}>
      <ThemeProvider>
        <AuthProvider>
          <AuthGate />
        </AuthProvider>
      </ThemeProvider>
    </SafeAreaProvider>
  );
}

const navStyles = StyleSheet.create({
  floatingBarWrapper: {
    position: 'absolute',
    left: 0,
    right: 0,
    alignItems: 'center',
    justifyContent: 'center',
    pointerEvents: 'box-none',
  },
  floatingBar: {
    width: 358,
    maxWidth: '92%',
    height: 64,
    borderRadius: Radii.full,
    borderWidth: 1,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: 8,
    shadowOffset: { width: 0, height: 12 },
    shadowRadius: 20,
    elevation: 12,
  },
  tabItem: {
    flex: 1,
    height: 50,
    alignItems: 'center',
    justifyContent: 'center',
    position: 'relative',
    gap: 2,
  },
  tabIcon: {
    fontSize: 18,
    fontWeight: '700',
  },
  tabLabel: {
    ...Typography.labelCaps,
    fontSize: 9,
  },
  tabLabelActive: {
    fontWeight: '700',
  },
  activeDot: {
    position: 'absolute',
    bottom: 4,
    width: 4,
    height: 4,
    borderRadius: 2,
  },
  modalHeader: {
    paddingHorizontal: 16,
    paddingTop: 16,
    paddingBottom: 10,
    flexDirection: 'row',
    justifyContent: 'flex-end',
    borderBottomWidth: 1,
  },
  closeBtn: {
    paddingVertical: 6,
    paddingHorizontal: 12,
    borderRadius: Radii.sm,
  },
  closeBtnText: {
    fontWeight: '700',
    fontSize: 13,
  },
});
