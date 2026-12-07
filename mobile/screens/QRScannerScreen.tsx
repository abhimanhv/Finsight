import React, { useEffect, useState, useCallback, useMemo } from 'react';
import { View, Text, StyleSheet, TouchableOpacity, Alert } from 'react-native';
import { CameraView, useCameraPermissions } from 'expo-camera';
import { useNavigation } from '@react-navigation/native';
import { Radii, Spacing, Typography, useTheme, ThemeColors } from '../theme';

// Canonical backend prefix and handle validator for simulated P2P payments
const QR_PREFIX = 'FS-P2P:1:';
const HANDLE_REGEX = /^[a-zA-Z0-9][a-zA-Z0-9._-]{1,61}@[a-zA-Z0-9][a-zA-Z0-9.-]{1,61}$/;

export interface ParsedPaymentQr {
  handle: string;
  name: string;
  amount?: number;
  rawPayload: string;
}

export function parsePaymentQr(data: string): ParsedPaymentQr | null {
  if (!data || typeof data !== 'string') return null;
  const trimmed = data.trim();

  // 1. Canonical backend format: FS-P2P:1:<handle> (with optional query parameters)
  if (trimmed.startsWith(QR_PREFIX)) {
    const afterPrefix = trimmed.slice(QR_PREFIX.length);
    const [handlePart, queryPart] = afterPrefix.split('?');
    const handle = handlePart.trim().toLowerCase();
    if (!HANDLE_REGEX.test(handle)) {
      return null;
    }
    let amount: number | undefined;
    if (queryPart) {
      const match = queryPart.match(/(?:^|&)amount=([0-9]+(?:\.[0-9]{1,2})?)/);
      if (match) {
        const parsedAmt = parseFloat(match[1]);
        if (!isNaN(parsedAmt) && parsedAmt > 0) {
          amount = parsedAmt;
        }
      }
    }
    const namePart = handle.split('@')[0];
    const formattedName =
      namePart
        .split(/[._-]/)
        .map((s) => s.charAt(0).toUpperCase() + s.slice(1))
        .join(' ') || 'Recipient';

    return {
      handle,
      name: formattedName,
      amount,
      rawPayload: trimmed,
    };
  }

  // 2. JSON payload format: { handle: string, amount?: number, name?: string }
  if (trimmed.startsWith('{') && trimmed.endsWith('}')) {
    try {
      const payload = JSON.parse(trimmed);
      if (typeof payload.handle === 'string') {
        const handle = payload.handle.trim().toLowerCase();
        if (HANDLE_REGEX.test(handle)) {
          const amount =
            typeof payload.amount === 'number' && payload.amount > 0
              ? payload.amount
              : undefined;
          const name =
            typeof payload.name === 'string' && payload.name.trim().length > 0
              ? payload.name.trim()
              : handle.split('@')[0];
          return {
            handle,
            name,
            amount,
            rawPayload: trimmed,
          };
        }
      }
    } catch {
      // Malformed JSON ignored, falls through to next check
    }
  }

  // 3. Raw handle format: name@domain
  if (HANDLE_REGEX.test(trimmed.toLowerCase())) {
    const handle = trimmed.toLowerCase();
    const namePart = handle.split('@')[0];
    return {
      handle,
      name: namePart.charAt(0).toUpperCase() + namePart.slice(1),
      rawPayload: trimmed,
    };
  }

  return null;
}

export default function QRScannerScreen() {
  const navigation = useNavigation<any>();

  const { colors, isDark } = useTheme();
  const styles = useMemo(() => getStyles(colors, isDark), [colors, isDark]);

  const [permission, requestPermission] = useCameraPermissions();
  const [scanned, setScanned] = useState(false);

  useEffect(() => {
    // Request permission on mount
    if (!permission?.granted) {
      requestPermission();
    }
  }, []);

  const handleClose = useCallback(() => {
    if (navigation.canGoBack()) {
      navigation.goBack();
    } else {
      navigation.navigate('MainTabs', { screen: 'Payments' });
    }
  }, [navigation]);

  const handleBarCodeScanned = useCallback(
    (event: { data: string }) => {
      if (scanned) return; // prevent duplicate handling
      setScanned(true);

      const parsed = parsePaymentQr(event.data);
      if (!parsed) {
        Alert.alert(
          'Invalid QR Code',
          'The scanned code does not match a valid FinSight payment payload (e.g. FS-P2P:1:handle@finsight).',
          [{ text: 'OK', onPress: () => setScanned(false) }]
        );
        return;
      }

      const recipient = {
        id: 'qr-' + Date.now(),
        name: parsed.name,
        handle: parsed.handle,
        initials: (parsed.name[0] || parsed.handle[0] || 'R').toUpperCase(),
        bankNode: 'Simulated QR Node',
      };

      // Return to Payments flow with serializable data
      navigation.navigate('MainTabs', {
        screen: 'Payments',
        params: {
          scannedData: {
            recipient,
            amount: parsed.amount,
            rawPayload: parsed.rawPayload,
          },
          scanId: Date.now().toString(),
        },
      });
    },
    [scanned, navigation]
  );

  if (!permission) {
    return <View style={styles.container} />; // waiting for permission status
  }

  if (!permission.granted) {
    return (
      <View style={styles.container}>
        <View style={styles.permissionCard}>
          <Text style={styles.permissionIcon}>📷</Text>
          <Text style={styles.permissionTitle}>Camera Access Required</Text>
          <Text style={styles.info}>
            FinSight uses your camera strictly to read simulated Bharat QR / UPI payment payload codes.
          </Text>
          <TouchableOpacity style={styles.button} onPress={() => requestPermission()} activeOpacity={0.85}>
            <Text style={styles.buttonText}>Grant Permission</Text>
          </TouchableOpacity>
          <TouchableOpacity style={styles.cancel} onPress={handleClose}>
            <Text style={styles.cancelText}>Return to Payments</Text>
          </TouchableOpacity>
        </View>
      </View>
    );
  }

  return (
    <View style={styles.container}>
      <CameraView
        style={styles.camera}
        onBarcodeScanned={handleBarCodeScanned}
        barcodeScannerSettings={{ barcodeTypes: ['qr'] }}
      />
      <View style={styles.overlay}>
        <View style={styles.reticleCornerTopLeft} />
        <View style={styles.reticleCornerTopRight} />
        <View style={styles.reticleCornerBottomLeft} />
        <View style={styles.reticleCornerBottomRight} />
        <Text style={styles.overlayText}>Align QR code within the frame</Text>
        <Text style={styles.overlaySubtext}>Simulated FinSight Pay</Text>
      </View>
      <TouchableOpacity
        style={styles.cancelBtn}
        onPress={handleClose}
        activeOpacity={0.8}
      >
        <Text style={styles.cancelBtnText}>✕ Close Scanner</Text>
      </TouchableOpacity>
    </View>
  );
}

const getStyles = (colors: ThemeColors, isDark: boolean) =>
  StyleSheet.create({
    container: {
      flex: 1,
      backgroundColor: colors.background,
      justifyContent: 'center',
      alignItems: 'center',
    },
    camera: {
      flex: 1,
      width: '100%',
    },
    overlay: {
      position: 'absolute',
      top: '28%',
      left: '12%',
      right: '12%',
      height: 260,
      borderRadius: Radii.lg,
      justifyContent: 'center',
      alignItems: 'center',
      backgroundColor: 'rgba(0, 0, 0, 0.45)',
      borderWidth: 1,
      borderColor: 'rgba(255, 255, 255, 0.2)',
    },
    reticleCornerTopLeft: {
      position: 'absolute',
      top: 0,
      left: 0,
      width: 24,
      height: 24,
      borderTopWidth: 3,
      borderLeftWidth: 3,
      borderColor: colors.primary,
      borderTopLeftRadius: Radii.lg,
    },
    reticleCornerTopRight: {
      position: 'absolute',
      top: 0,
      right: 0,
      width: 24,
      height: 24,
      borderTopWidth: 3,
      borderRightWidth: 3,
      borderColor: colors.primary,
      borderTopRightRadius: Radii.lg,
    },
    reticleCornerBottomLeft: {
      position: 'absolute',
      bottom: 0,
      left: 0,
      width: 24,
      height: 24,
      borderBottomWidth: 3,
      borderLeftWidth: 3,
      borderColor: colors.primary,
      borderBottomLeftRadius: Radii.lg,
    },
    reticleCornerBottomRight: {
      position: 'absolute',
      bottom: 0,
      right: 0,
      width: 24,
      height: 24,
      borderBottomWidth: 3,
      borderRightWidth: 3,
      borderColor: colors.primary,
      borderBottomRightRadius: Radii.lg,
    },
    overlayText: {
      color: '#FFFFFF',
      ...Typography.bodyMd,
      fontWeight: '600',
    },
    overlaySubtext: {
      color: colors.primaryBright,
      ...Typography.labelCaps,
      marginTop: 6,
    },
    cancelBtn: {
      position: 'absolute',
      bottom: 44,
      paddingHorizontal: 24,
      paddingVertical: 12,
      backgroundColor: colors.surface,
      borderRadius: Radii.full,
      borderWidth: 1,
      borderColor: colors.border,
      shadowColor: colors.shadowColor,
      shadowOffset: { width: 0, height: 4 },
      shadowOpacity: 0.3,
      shadowRadius: 10,
      elevation: 6,
    },
    cancelBtnText: {
      color: colors.textPrimary,
      ...Typography.labelMd,
      fontWeight: '700',
    },
    permissionCard: {
      backgroundColor: colors.card,
      borderRadius: Radii.lg,
      padding: Spacing.xl,
      marginHorizontal: Spacing.margin,
      alignItems: 'center',
      borderWidth: 1,
      borderColor: colors.cardBorder,
    },
    permissionIcon: {
      fontSize: 36,
      marginBottom: 12,
    },
    permissionTitle: {
      ...Typography.headlineSm,
      color: colors.textPrimary,
      fontWeight: '700',
      marginBottom: 8,
    },
    info: {
      ...Typography.bodyMd,
      color: colors.textSecondary,
      marginBottom: 20,
      textAlign: 'center',
      lineHeight: 20,
    },
    button: {
      backgroundColor: colors.primary,
      paddingHorizontal: 24,
      paddingVertical: 12,
      borderRadius: Radii.full,
      marginBottom: 12,
      shadowColor: colors.primary,
      shadowOffset: { width: 0, height: 4 },
      shadowOpacity: 0.3,
      shadowRadius: 8,
      elevation: 4,
    },
    buttonText: {
      color: colors.onPrimary,
      ...Typography.labelMd,
      fontWeight: '700',
    },
    cancel: {
      padding: 8,
    },
    cancelText: {
      color: colors.textSecondary,
      ...Typography.bodySm,
    },
  });
