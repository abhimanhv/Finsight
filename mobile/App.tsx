import React, { useEffect, useState } from 'react';
import {
  ActivityIndicator,
  SafeAreaView,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from 'react-native';
import { StatusBar } from 'expo-status-bar';

interface HealthResponse {
  status: string;
  service: string;
}

export default function App() {
  const defaultUrl = process.env.EXPO_PUBLIC_API_URL || 'http://127.0.0.1:8000';
  const [apiUrl, setApiUrl] = useState<string>(defaultUrl);
  const [connectionStatus, setConnectionStatus] = useState<'idle' | 'loading' | 'success' | 'error'>('idle');
  const [healthData, setHealthData] = useState<HealthResponse | null>(null);
  const [errorMessage, setErrorMessage] = useState<string>('');
  const [lastChecked, setLastChecked] = useState<string>('');

  const checkConnection = async (targetUrl: string = apiUrl) => {
    setConnectionStatus('loading');
    setErrorMessage('');
    const trimmedUrl = targetUrl.trim().replace(/\/+$/, '');

    try {
      // 5-second timeout controller so UI doesn't hang indefinitely on unreachable network
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 5000);

      const response = await fetch(`${trimmedUrl}/api/health`, {
        signal: controller.signal,
        headers: {
          Accept: 'application/json',
        },
      });
      clearTimeout(timeoutId);

      if (!response.ok) {
        throw new Error(`Server responded with status code: ${response.status}`);
      }

      const data: HealthResponse = await response.json();
      setHealthData(data);
      setConnectionStatus('success');
      setLastChecked(new Date().toLocaleTimeString());
    } catch (err: any) {
      setHealthData(null);
      setConnectionStatus('error');
      setLastChecked(new Date().toLocaleTimeString());

      if (err.name === 'AbortError') {
        setErrorMessage('Connection timed out. Check that the backend is running and the IP address is reachable.');
      } else {
        setErrorMessage(
          err.message ||
            'Failed to connect to backend. If testing on a physical phone, ensure both devices are on the same Wi-Fi and use your PC LAN IP.'
        );
      }
    }
  };

  useEffect(() => {
    checkConnection(defaultUrl);
  }, []);

  return (
    <SafeAreaView style={styles.safeArea}>
      <StatusBar style="light" />
      <ScrollView contentContainerStyle={styles.container}>
        {/* App Header */}
        <View style={styles.headerContainer}>
          <Text style={styles.brandTitle}>FinSight</Text>
          <Text style={styles.brandSubtitle}>AI-Powered Financial Platform</Text>
          <View style={styles.badgeContainer}>
            <Text style={styles.badgeText}>Milestone 1 — Connection Test</Text>
          </View>
        </View>

        {/* Status Card */}
        <View style={styles.card}>
          <Text style={styles.cardTitle}>Backend Status</Text>

          {connectionStatus === 'loading' && (
            <View style={styles.statusBox}>
              <ActivityIndicator size="large" color="#0284c7" />
              <Text style={styles.statusText}>Connecting to backend...</Text>
            </View>
          )}

          {connectionStatus === 'success' && healthData && (
            <View style={[styles.statusBox, styles.successBox]}>
              <Text style={styles.successIcon}>✓</Text>
              <Text style={styles.successTitle}>Connected Successfully</Text>
              <View style={styles.dataRow}>
                <Text style={styles.dataLabel}>Service:</Text>
                <Text style={styles.dataValue}>{healthData.service}</Text>
              </View>
              <View style={styles.dataRow}>
                <Text style={styles.dataLabel}>Status:</Text>
                <Text style={styles.dataValue}>{healthData.status}</Text>
              </View>
              <View style={styles.dataRow}>
                <Text style={styles.dataLabel}>Last Checked:</Text>
                <Text style={styles.dataValue}>{lastChecked}</Text>
              </View>
            </View>
          )}

          {connectionStatus === 'error' && (
            <View style={[styles.statusBox, styles.errorBox]}>
              <Text style={styles.errorIcon}>⚠</Text>
              <Text style={styles.errorTitle}>Connection Failed</Text>
              <Text style={styles.errorDescription}>{errorMessage}</Text>
              <Text style={styles.timestampText}>Last Attempt: {lastChecked}</Text>
            </View>
          )}

          {connectionStatus === 'idle' && (
            <View style={styles.statusBox}>
              <Text style={styles.statusText}>Press "Test Connection" below to verify.</Text>
            </View>
          )}

          <TouchableOpacity
            style={styles.primaryButton}
            onPress={() => checkConnection(apiUrl)}
            disabled={connectionStatus === 'loading'}
          >
            <Text style={styles.primaryButtonText}>
              {connectionStatus === 'loading' ? 'Testing...' : 'Test Connection'}
            </Text>
          </TouchableOpacity>
        </View>

        {/* Server Configuration Card */}
        <View style={styles.card}>
          <Text style={styles.cardTitle}>Backend API URL</Text>
          <Text style={styles.cardDescription}>
            Change this URL if testing from a physical smartphone on your Wi-Fi network.
          </Text>

          <TextInput
            style={styles.input}
            value={apiUrl}
            onChangeText={setApiUrl}
            placeholder="http://192.168.1.X:8000"
            placeholderTextColor="#94a3b8"
            autoCapitalize="none"
            autoCorrect={false}
          />

          <TouchableOpacity
            style={styles.secondaryButton}
            onPress={() => setApiUrl('http://127.0.0.1:8000')}
          >
            <Text style={styles.secondaryButtonText}>Reset to Localhost (127.0.0.1:8000)</Text>
          </TouchableOpacity>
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
