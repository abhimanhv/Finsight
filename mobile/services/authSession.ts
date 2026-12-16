import { Platform } from 'react-native';
import AsyncStorage from '@react-native-async-storage/async-storage';
import * as SecureStore from 'expo-secure-store';
import { ApiError, normalizeApiBaseUrl } from './api';

const ACCESS_TOKEN_KEY = 'finsight_access_token';
const REFRESH_TOKEN_KEY = 'finsight_refresh_token';
const AUTH_SERVER_URL_KEY = 'finsight_auth_server_url';
const LEGACY_PIN_HASH_KEY = 'userPinHash';
const CACHED_USER_KEY = '@finsight/cached_user_profile';

export interface AuthTokens {
  accessToken: string;
  refreshToken: string;
}

export interface CachedUserProfile {
  id: string;
  email: string;
  display_name: string;
  phone_e164: string | null;
  is_active: boolean;
}

function assertNativeSecureStorage(): void {
  if (Platform.OS !== 'android' && Platform.OS !== 'ios') {
    throw new ApiError(
      'Secure authentication is currently available only on Android and iOS.',
      'configuration',
    );
  }
}

export async function readCachedUserProfile(): Promise<CachedUserProfile | null> {
  try {
    const raw = await AsyncStorage.getItem(CACHED_USER_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<CachedUserProfile>;
    if (
      typeof parsed?.id === 'string' &&
      typeof parsed?.email === 'string' &&
      typeof parsed?.display_name === 'string' &&
      (typeof parsed?.phone_e164 === 'string' || parsed?.phone_e164 === null) &&
      typeof parsed?.is_active === 'boolean'
    ) {
      return parsed as CachedUserProfile;
    }
  } catch {
    // Ignore cache corruption
  }
  return null;
}

export async function saveCachedUserProfile(user: CachedUserProfile): Promise<void> {
  try {
    await AsyncStorage.setItem(CACHED_USER_KEY, JSON.stringify(user));
  } catch {
    // Non-fatal cache failure
  }
}

export async function clearCachedUserProfile(): Promise<void> {
  try {
    await AsyncStorage.removeItem(CACHED_USER_KEY);
  } catch {
    // Non-fatal cache failure
  }
}

export async function readAuthTokens(expectedServerUrl?: string): Promise<AuthTokens | null> {
  assertNativeSecureStorage();
  const [accessToken, refreshToken, tokenServerUrl] = await Promise.all([
    SecureStore.getItemAsync(ACCESS_TOKEN_KEY),
    SecureStore.getItemAsync(REFRESH_TOKEN_KEY),
    SecureStore.getItemAsync(AUTH_SERVER_URL_KEY),
  ]);

  if (!accessToken && !refreshToken) {
    return null;
  }
  if (!accessToken || !refreshToken) {
    await clearAuthTokens();
    return null;
  }

  if (expectedServerUrl !== undefined) {
    const normalizedExpected = normalizeApiBaseUrl(expectedServerUrl);
    const normalizedStored = tokenServerUrl ? normalizeApiBaseUrl(tokenServerUrl) : '';
    if (!normalizedExpected || !normalizedStored || normalizedExpected !== normalizedStored) {
      await clearAuthTokens();
      return null;
    }
  }

  return { accessToken, refreshToken };
}

export async function saveAuthTokens(tokens: AuthTokens, serverUrl?: string): Promise<void> {
  assertNativeSecureStorage();
  await SecureStore.setItemAsync(ACCESS_TOKEN_KEY, tokens.accessToken);
  try {
    await SecureStore.setItemAsync(REFRESH_TOKEN_KEY, tokens.refreshToken);
    if (serverUrl !== undefined) {
      const normalizedServerUrl = normalizeApiBaseUrl(serverUrl);
      if (normalizedServerUrl) {
        await SecureStore.setItemAsync(AUTH_SERVER_URL_KEY, normalizedServerUrl);
      } else {
        await SecureStore.deleteItemAsync(AUTH_SERVER_URL_KEY).catch(() => undefined);
      }
    }
  } catch (error) {
    await SecureStore.deleteItemAsync(ACCESS_TOKEN_KEY).catch(() => undefined);
    await SecureStore.deleteItemAsync(REFRESH_TOKEN_KEY).catch(() => undefined);
    await SecureStore.deleteItemAsync(AUTH_SERVER_URL_KEY).catch(() => undefined);
    throw error;
  }
}

export async function clearAuthTokens(): Promise<void> {
  assertNativeSecureStorage();
  await Promise.all([
    SecureStore.deleteItemAsync(ACCESS_TOKEN_KEY),
    SecureStore.deleteItemAsync(REFRESH_TOKEN_KEY),
    SecureStore.deleteItemAsync(AUTH_SERVER_URL_KEY).catch(() => undefined),
    SecureStore.deleteItemAsync(LEGACY_PIN_HASH_KEY).catch(() => undefined),
    clearCachedUserProfile(),
  ]);
}
