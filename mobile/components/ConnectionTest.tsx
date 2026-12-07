import React, { useEffect, useState } from 'react';
import {
  ActivityIndicator,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { StatusBar } from 'expo-status-bar';
import {
  ApiError,
  apiGet,
  getApiBaseUrl,
  resetApiBaseUrl,
  setApiBaseUrl,
  subscribeToApiBaseUrl,
} from '../services/api';

export interface HealthResponse {
  status: string;
  service: string;
}

export interface DatabaseHealthResponse {
  status: string;
  database: string;
}

type CheckState<T> =
  | { status: 'idle' | 'loading' }
  | { status: 'success'; data: T }
  | { status: 'error'; error: string };

async function checkEndpoint<T extends { status: string }>(
  request: () => Promise<T>,
): Promise<CheckState<T>> {
  try {
    const data = await request();
    if (data.status !== 'ok') {
      return { status: 'error', error: `Endpoint reported status "${data.status}".` };
    }
    return { status: 'success', data };
  } catch (error) {
    if (error instanceof ApiError) {
      return { status: 'error', error: error.message };
    }
    return {
      status: 'error',
      error: error instanceof Error ? error.message : 'An unexpected request error occurred.',
    };
  }
}

export function ConnectionTest() {
  const [defaultUrl, setDefaultUrl] = useState<string>(getApiBaseUrl());
  const [apiUrl, setApiUrl] = useState<string>(getApiBaseUrl());
  const [backendCheck, setBackendCheck] = useState<CheckState<HealthResponse>>({ status: 'idle' });
  const [databaseCheck, setDatabaseCheck] = useState<CheckState<DatabaseHealthResponse>>({ status: 'idle' });
  const [checking, setChecking] = useState(false);
  const [lastChecked, setLastChecked] = useState<string>('');
  const [saveMessage, setSaveMessage] = useState<string>('');

  useEffect(() => {
    return subscribeToApiBaseUrl((url) => {
      setDefaultUrl(url);
      setApiUrl(url);
    });
  }, []);

  const checkConnection = async (targetUrl: string = apiUrl) => {
    setChecking(true);
    setSaveMessage('');
    setBackendCheck({ status: 'loading' });
    setDatabaseCheck({ status: 'loading' });
    const baseUrl = targetUrl.trim().replace(/\/+$/, '');
    const [backendResult, databaseResult] = await Promise.all([
      checkEndpoint(() => apiGet<HealthResponse>('/health', { baseUrl, timeoutMs: 55000 })),
      checkEndpoint(() => apiGet<DatabaseHealthResponse>('/health/database', { baseUrl, timeoutMs: 15000 })),
    ]);

    setBackendCheck(backendResult);
    setDatabaseCheck(databaseResult);
    setLastChecked(new Date().toLocaleTimeString());
    setChecking(false);
  };

  useEffect(() => {
    checkConnection(getApiBaseUrl());
  }, []);

  return (
    <SafeAreaView style={styles.safeArea} edges={['top', 'left', 'right']}>
      <StatusBar style="light" />
      <ScrollView contentContainerStyle={styles.container}>
        {/* App Header */}
        <View style={styles.headerContainer}>
          <Text style={styles.brandTitle}>FinSight</Text>
          <Text style={styles.brandSubtitle}>Personal Finance Intelligence</Text>
          <View style={styles.badgeContainer}>
            <Text style={styles.badgeText}>Milestone 1: Backend Connection Test</Text>
          </View>
        </View>

        {/* Live Connectivity Card */}
        <View style={styles.card}>
          <Text style={styles.cardTitle}>FastAPI Backend Status</Text>
          <Text style={styles.cardDescription}>
            Probing <Text style={{ fontWeight: '700', color: '#93c5fd' }}>/api/health</Text> and{' '}
            <Text style={{ fontWeight: '700', color: '#93c5fd' }}>/api/health/database</Text>.
          </Text>

          {backendCheck.status === 'loading' && (
            <View style={styles.statusBox}>
              <ActivityIndicator color="#38bdf8" />
              <Text style={styles.statusText}>Checking backend API...</Text>
            </View>
          )}
          {backendCheck.status === 'success' && (
            <View style={[styles.statusBox, styles.successBox]}>
              <Text style={styles.successTitle}>Backend API: {backendCheck.data.status}</Text>
              <View style={styles.dataRow}>
                <Text style={styles.dataLabel}>Service:</Text>
                <Text style={styles.dataValue}>{backendCheck.data.service}</Text>
              </View>
              <View style={styles.dataRow}>
                <Text style={styles.dataLabel}>Target URL:</Text>
                <Text style={styles.dataValue}>{apiUrl}</Text>
              </View>
            </View>
          )}
          {backendCheck.status === 'error' && (
            <View style={[styles.statusBox, styles.errorBox]}>
              <Text style={styles.errorTitle}>Backend API unavailable</Text>
              <Text style={styles.errorDescription}>{backendCheck.error}</Text>
            </View>
          )}

          {databaseCheck.status === 'loading' && (
            <View style={styles.statusBox}>
              <ActivityIndicator color="#38bdf8" />
              <Text style={styles.statusText}>Checking database...</Text>
            </View>
          )}
          {databaseCheck.status === 'success' && (
            <View style={[styles.statusBox, styles.successBox]}>
              <Text style={styles.successTitle}>Database: {databaseCheck.data.status}</Text>
              <View style={styles.dataRow}>
                <Text style={styles.dataLabel}>Connection:</Text>
                <Text style={styles.dataValue}>{databaseCheck.data.database}</Text>
              </View>
            </View>
          )}
          {databaseCheck.status === 'error' && (
            <View style={[styles.statusBox, styles.errorBox]}>
              <Text style={styles.errorTitle}>Database unavailable</Text>
              <Text style={styles.errorDescription}>{databaseCheck.error}</Text>
            </View>
          )}
          {lastChecked ? (
            <Text
              style={[
                styles.timestampText,
                backendCheck.status === 'success' && databaseCheck.status === 'success'
                  ? { color: '#6ee7b7' }
                  : null,
              ]}
            >
              Last checked: {lastChecked}
            </Text>
          ) : null}
          {backendCheck.status === 'idle' && databaseCheck.status === 'idle' && (
            <Text style={styles.statusText}>Connection checks have not run yet.</Text>
          )}
        </View>

        {/* Dynamic Host Configuration Card */}
        <View style={styles.card}>
          <Text style={styles.cardTitle}>Configuration</Text>
          <Text style={styles.cardDescription}>
            When testing on an Android Emulator or physical device, adjust the target URL below.
          </Text>

          <TextInput
            style={styles.input}
            value={apiUrl}
            onChangeText={setApiUrl}
            placeholder="http://192.168.1.X:8000"
            placeholderTextColor="#64748b"
            autoCapitalize="none"
            autoCorrect={false}
          />

          <TouchableOpacity
            style={styles.primaryButton}
            onPress={() => checkConnection(apiUrl)}
            disabled={checking}
          >
            <Text style={styles.primaryButtonText}>
              {checking ? 'Checking...' : 'Retest Connection'}
            </Text>
          </TouchableOpacity>

          <TouchableOpacity
            style={styles.secondaryButton}
            onPress={() => {
              void setApiBaseUrl(apiUrl)
                .then((saved) => {
                  setSaveMessage(`Active Server URL updated to ${saved}`);
                  return checkConnection(saved);
                })
                .catch((err) => {
                  setSaveMessage(err instanceof Error ? err.message : 'Invalid URL.');
                });
            }}
            disabled={checking}
          >
            <Text style={styles.secondaryButtonText}>Save & Use This Server URL</Text>
          </TouchableOpacity>

          <TouchableOpacity
            style={styles.secondaryButton}
            onPress={() => {
              void resetApiBaseUrl().then((restored) => {
                setApiUrl(restored);
                setSaveMessage('Reset to build default URL.');
                return checkConnection(restored);
              });
            }}
            disabled={checking}
          >
            <Text style={styles.secondaryButtonText}>Reset to configured API URL</Text>
          </TouchableOpacity>

          {saveMessage ? (
            <Text style={[styles.timestampText, { marginTop: 10, color: '#93c5fd' }]}>
              {saveMessage}
            </Text>
          ) : null}
        </View>

        {/* Mobile Testing Help */}
        <View style={styles.infoCard}>
          <Text style={styles.infoTitle}>Testing on a Physical Smartphone</Text>
          <Text style={styles.infoText}>
            1. Ensure your PC and phone are on the same Wi-Fi network.{'\n'}
            2. Run `ipconfig` in Windows PowerShell to find your IPv4 Address (e.g., 192.168.1.45).{'\n'}
            3. Enter `http://&lt;IPv4&gt;:8000` in the Backend API URL field above.{'\n'}
            4. Make sure the FastAPI server is running with `host="0.0.0.0"`.
          </Text>
        </View>
      </ScrollView>
    </SafeAreaView>
  );
}

export default ConnectionTest;

const styles = StyleSheet.create({
  safeArea: {
    flex: 1,
    backgroundColor: '#0f172a',
  },
  container: {
    padding: 20,
    paddingTop: 40,
    alignItems: 'stretch',
  },
  headerContainer: {
    alignItems: 'center',
    marginBottom: 24,
  },
  brandTitle: {
    fontSize: 32,
    fontWeight: '800',
    color: '#38bdf8',
    letterSpacing: 0.5,
  },
  brandSubtitle: {
    fontSize: 14,
    color: '#94a3b8',
    marginTop: 4,
  },
  badgeContainer: {
    backgroundColor: '#1e293b',
    paddingVertical: 6,
    paddingHorizontal: 12,
    borderRadius: 20,
    marginTop: 12,
    borderWidth: 1,
    borderColor: '#334155',
  },
  badgeText: {
    color: '#cbd5e1',
    fontSize: 12,
    fontWeight: '600',
  },
  card: {
    backgroundColor: '#1e293b',
    borderRadius: 14,
    padding: 18,
    marginBottom: 16,
    borderWidth: 1,
    borderColor: '#334155',
  },
  cardTitle: {
    fontSize: 18,
    fontWeight: '700',
    color: '#f8fafc',
    marginBottom: 6,
  },
  cardDescription: {
    fontSize: 13,
    color: '#94a3b8',
    marginBottom: 12,
    lineHeight: 18,
  },
  statusBox: {
    padding: 16,
    borderRadius: 10,
    backgroundColor: '#0f172a',
    alignItems: 'center',
    marginVertical: 12,
  },
  statusText: {
    color: '#cbd5e1',
    marginTop: 10,
    fontSize: 14,
  },
  successBox: {
    backgroundColor: '#064e3b',
    borderColor: '#059669',
    borderWidth: 1,
    alignItems: 'stretch',
  },
  successIcon: {
    color: '#34d399',
    fontSize: 28,
    textAlign: 'center',
    marginBottom: 4,
    fontWeight: 'bold',
  },
  successTitle: {
    color: '#34d399',
    fontSize: 18,
    fontWeight: 'bold',
    textAlign: 'center',
    marginBottom: 12,
  },
  dataRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    paddingVertical: 4,
    borderBottomWidth: 1,
    borderBottomColor: '#047857',
  },
  dataLabel: {
    color: '#a7f3d0',
    fontSize: 14,
    fontWeight: '500',
  },
  dataValue: {
    color: '#ecfdf5',
    fontSize: 14,
    fontWeight: '700',
  },
  errorBox: {
    backgroundColor: '#450a0a',
    borderColor: '#dc2626',
    borderWidth: 1,
    alignItems: 'stretch',
  },
  errorIcon: {
    color: '#f87171',
    fontSize: 26,
    textAlign: 'center',
    marginBottom: 4,
  },
  errorTitle: {
    color: '#f87171',
    fontSize: 18,
    fontWeight: 'bold',
    textAlign: 'center',
    marginBottom: 8,
  },
  errorDescription: {
    color: '#fca5a5',
    fontSize: 13,
    lineHeight: 18,
    textAlign: 'center',
    marginBottom: 8,
  },
  timestampText: {
    color: '#f87171',
    fontSize: 11,
    textAlign: 'center',
    marginTop: 4,
  },
  input: {
    backgroundColor: '#0f172a',
    borderWidth: 1,
    borderColor: '#475569',
    color: '#f8fafc',
    borderRadius: 8,
    paddingHorizontal: 14,
    paddingVertical: 10,
    fontSize: 15,
    marginBottom: 10,
  },
  primaryButton: {
    backgroundColor: '#0284c7',
    paddingVertical: 12,
    borderRadius: 8,
    alignItems: 'center',
    marginTop: 6,
  },
  primaryButtonText: {
    color: '#ffffff',
    fontSize: 15,
    fontWeight: '700',
  },
  secondaryButton: {
    paddingVertical: 8,
    alignItems: 'center',
  },
  secondaryButtonText: {
    color: '#38bdf8',
    fontSize: 13,
  },
  infoCard: {
    backgroundColor: '#172554',
    borderColor: '#1d4ed8',
    borderWidth: 1,
    borderRadius: 12,
    padding: 16,
    marginBottom: 20,
  },
  infoTitle: {
    color: '#bfdbfe',
    fontSize: 14,
    fontWeight: '700',
    marginBottom: 6,
  },
  infoText: {
    color: '#93c5fd',
    fontSize: 12,
    lineHeight: 18,
  },
});
