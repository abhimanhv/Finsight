import React, { useEffect } from 'react';
import { ScrollView, StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import * as SplashScreen from 'expo-splash-screen';
import AppNavigator from './navigation';

export { ConnectionTest } from './components/ConnectionTest';

interface ErrorBoundaryState {
  error: Error | null;
}

class RootErrorBoundary extends React.Component<
  { children: React.ReactNode },
  ErrorBoundaryState
> {
  state: ErrorBoundaryState = { error: null };

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { error };
  }

  render() {
    if (this.state.error) {
      return (
        <View style={errorStyles.container}>
          <ScrollView contentContainerStyle={errorStyles.content}>
            <Text style={errorStyles.brand}>FinSight</Text>
            <Text style={errorStyles.title}>Something went wrong on startup</Text>
            <Text style={errorStyles.message}>
              {this.state.error.name}: {this.state.error.message}
            </Text>
            {this.state.error.stack ? (
              <Text style={errorStyles.stack} numberOfLines={12}>
                {this.state.error.stack}
              </Text>
            ) : null}
            <TouchableOpacity
              style={errorStyles.retryBtn}
              onPress={() => this.setState({ error: null })}
            >
              <Text style={errorStyles.retryText}>Retry</Text>
            </TouchableOpacity>
          </ScrollView>
        </View>
      );
    }

    return this.props.children;
  }
}

export default function App() {
  useEffect(() => {
    let cancelled = false;
    const hideSplash = async () => {
      try {
        await SplashScreen.hideAsync();
      } catch {
        // Ignore if native splash is already hidden
      } finally {
        if (!cancelled) {
          // Ensure splash never blocks UI even on unexpected state
        }
      }
    };
    void hideSplash();
    const failsafe = setTimeout(() => {
      void SplashScreen.hideAsync().catch(() => undefined);
    }, 1000);
    return () => {
      cancelled = true;
      clearTimeout(failsafe);
    };
  }, []);

  return (
    <RootErrorBoundary>
      <AppNavigator />
    </RootErrorBoundary>
  );
}

const errorStyles = StyleSheet.create({
  container: {
    flex: 1,
    backgroundColor: '#0F172A',
    justifyContent: 'center',
  },
  content: {
    flexGrow: 1,
    justifyContent: 'center',
    padding: 24,
  },
  brand: {
    color: '#10B981',
    fontSize: 18,
    fontWeight: '700',
    marginBottom: 8,
  },
  title: {
    color: '#F8FAFC',
    fontSize: 22,
    fontWeight: '700',
    marginBottom: 12,
  },
  message: {
    color: '#FCA5A5',
    fontSize: 14,
    marginBottom: 12,
  },
  stack: {
    color: '#94A3B8',
    fontSize: 11,
    fontFamily: 'monospace',
    marginBottom: 20,
  },
  retryBtn: {
    backgroundColor: '#10B981',
    borderRadius: 10,
    paddingVertical: 12,
    alignItems: 'center',
  },
  retryText: {
    color: '#003824',
    fontWeight: '700',
    fontSize: 14,
  },
});
