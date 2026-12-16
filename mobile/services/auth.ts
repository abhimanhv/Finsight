import {
  ApiError,
  apiGet,
  apiPost,
  apiRequest,
  getApiBaseUrl,
  normalizeApiBaseUrl,
  registerApiBaseUrlChangeHandler,
  type ApiRequestOptions,
  type MultiHorizonForecastResponse,
  type StressTestParams,
  type StressTestResponse,
} from './api';
import {
  clearAuthTokens,
  readAuthTokens,
  readCachedUserProfile,
  saveAuthTokens,
  saveCachedUserProfile,
  type AuthTokens,
} from './authSession';

export interface UserProfile {
  id: string;
  email: string;
  display_name: string;
  phone_e164: string | null;
  is_active: boolean;
}

export interface AuthResponse {
  access_token: string;
  refresh_token: string;
  token_type: 'bearer';
  user: UserProfile;
}

export interface RegisterCredentials {
  email: string;
  display_name: string;
  phone: string;
  password: string;
}

export interface LoginCredentials {
  email: string;
  password: string;
}

type SessionListener = (user: UserProfile | null) => void;
const sessionListeners = new Set<SessionListener>();
let refreshInFlight: Promise<AuthResponse> | null = null;
let logoutInProgress = false;
let sessionGeneration = 0;

function assertSessionActive(generation: number): void {
  if (logoutInProgress || generation !== sessionGeneration) {
    throw new ApiError('Sign-out is in progress.', 'http', 401);
  }
}

function publishUser(user: UserProfile | null): void {
  sessionListeners.forEach((listener) => listener(user));
}

export function subscribeToAuthSession(listener: SessionListener): () => void {
  sessionListeners.add(listener);
  return () => sessionListeners.delete(listener);
}

function parseUser(value: unknown): UserProfile {
  if (!value || typeof value !== 'object') {
    throw new ApiError('The server returned an invalid user profile.', 'parse');
  }

  const user = value as Record<string, unknown>;
  if (
    typeof user.id !== 'string' ||
    typeof user.email !== 'string' ||
    typeof user.display_name !== 'string' ||
    !(typeof user.phone_e164 === 'string' || user.phone_e164 === null) ||
    typeof user.is_active !== 'boolean'
  ) {
    throw new ApiError('The server returned an invalid user profile.', 'parse');
  }

  if (!user.is_active) {
    throw new ApiError('This user account is not active.', 'http', 401);
  }

  return {
    id: user.id,
    email: user.email,
    display_name: user.display_name,
    phone_e164: user.phone_e164,
    is_active: user.is_active,
  };
}

function parseAuthResponse(value: unknown): AuthResponse {
  if (!value || typeof value !== 'object') {
    throw new ApiError('The server returned an invalid authentication response.', 'parse');
  }
  const response = value as Record<string, unknown>;
  if (
    typeof response.access_token !== 'string' ||
    !response.access_token ||
    typeof response.refresh_token !== 'string' ||
    !response.refresh_token ||
    response.token_type !== 'bearer'
  ) {
    throw new ApiError('The server returned invalid session credentials.', 'parse');
  }

  return {
    access_token: response.access_token,
    refresh_token: response.refresh_token,
    token_type: 'bearer',
    user: parseUser(response.user),
  };
}

registerApiBaseUrlChangeHandler(async ({ previousUrl, nextUrl }) => {
  if (normalizeApiBaseUrl(previousUrl) === normalizeApiBaseUrl(nextUrl)) {
    return;
  }
  sessionGeneration += 1;
  refreshInFlight = null;
  const previousTokens = await readAuthTokens().catch(() => null);
  await clearAuthTokens().catch(() => undefined);
  publishUser(null);

  if (previousTokens?.refreshToken && normalizeApiBaseUrl(previousUrl)) {
    void apiPost<void>(
      '/auth/logout',
      { refresh_token: previousTokens.refreshToken },
      { baseUrl: previousUrl },
    ).catch(() => undefined);
  }
});

async function persistAuthResponse(value: unknown, serverUrl: string): Promise<AuthResponse> {
  const response = parseAuthResponse(value);
  await saveAuthTokens(
    {
      accessToken: response.access_token,
      refreshToken: response.refresh_token,
    },
    serverUrl,
  );
  await saveCachedUserProfile(response.user);
  publishUser(response.user);
  return response;
}

export async function register(credentials: RegisterCredentials): Promise<UserProfile> {
  sessionGeneration += 1;
  const generation = sessionGeneration;
  const serverUrl = getApiBaseUrl();
  const response = await apiPost<unknown>('/auth/register', credentials, {
    baseUrl: serverUrl,
    timeoutMs: 55000,
  });
  if (generation !== sessionGeneration || normalizeApiBaseUrl(getApiBaseUrl()) !== normalizeApiBaseUrl(serverUrl)) {
    throw new ApiError('Server changed during registration. Please try again.', 'configuration');
  }
  return (await persistAuthResponse(response, serverUrl)).user;
}

export async function login(credentials: LoginCredentials): Promise<UserProfile> {
  sessionGeneration += 1;
  const generation = sessionGeneration;
  const serverUrl = getApiBaseUrl();
  const response = await apiPost<unknown>('/auth/login', credentials, {
    baseUrl: serverUrl,
    timeoutMs: 55000,
  });
  if (generation !== sessionGeneration || normalizeApiBaseUrl(getApiBaseUrl()) !== normalizeApiBaseUrl(serverUrl)) {
    throw new ApiError('Server changed during sign-in. Please try again.', 'configuration');
  }
  return (await persistAuthResponse(response, serverUrl)).user;
}

async function rotateRefreshToken(
  tokens?: AuthTokens,
  generation = sessionGeneration,
): Promise<AuthResponse> {
  assertSessionActive(generation);
  if (!refreshInFlight) {
    refreshInFlight = (async () => {
      assertSessionActive(generation);
      const requestBaseUrl = getApiBaseUrl();
      const currentTokens = tokens ?? (await readAuthTokens(requestBaseUrl));
      if (!currentTokens) {
        throw new ApiError('Your session has expired. Please sign in again.', 'http', 401);
      }

      try {
        const response = await apiPost<unknown>(
          '/auth/refresh',
          { refresh_token: currentTokens.refreshToken },
          { baseUrl: requestBaseUrl },
        );
        assertSessionActive(generation);
        if (normalizeApiBaseUrl(getApiBaseUrl()) !== normalizeApiBaseUrl(requestBaseUrl)) {
          throw new ApiError('Server changed during session refresh. Please sign in again.', 'http', 401);
        }
        const refreshed = parseAuthResponse(response);
        await saveAuthTokens(
          {
            accessToken: refreshed.access_token,
            refreshToken: refreshed.refresh_token,
          },
          requestBaseUrl,
        );
        await saveCachedUserProfile(refreshed.user);
        if (!logoutInProgress && generation === sessionGeneration) {
          publishUser(refreshed.user);
        }
        return refreshed;
      } catch (error) {
        if (
          error instanceof ApiError &&
          error.statusCode === 401 &&
          generation === sessionGeneration &&
          !logoutInProgress
        ) {
          await clearAuthTokens();
          publishUser(null);
        }
        throw error;
      }
    })().finally(() => {
      refreshInFlight = null;
    });
  }
  return refreshInFlight;
}

export async function getOptimisticCachedSession(): Promise<{
  hasTokens: boolean;
  user: UserProfile | null;
}> {
  const [tokens, cachedUser] = await Promise.all([
    readAuthTokens(getApiBaseUrl()),
    readCachedUserProfile(),
  ]);
  if (!tokens) {
    return { hasTokens: false, user: null };
  }
  return { hasTokens: true, user: cachedUser };
}

export async function restoreSession(): Promise<UserProfile | null> {
  const generation = sessionGeneration;
  assertSessionActive(generation);
  const requestBaseUrl = getApiBaseUrl();
  const tokens = await readAuthTokens(requestBaseUrl);
  assertSessionActive(generation);
  if (!tokens) {
    return null;
  }

  try {
    const user = await apiGet<unknown>('/auth/me', {
      baseUrl: requestBaseUrl,
      headers: { Authorization: `Bearer ${tokens.accessToken}` },
      timeoutMs: 25000,
    });
    assertSessionActive(generation);
    if (normalizeApiBaseUrl(getApiBaseUrl()) !== normalizeApiBaseUrl(requestBaseUrl)) {
      return null;
    }
    const parsedUser = parseUser(user);
    await saveCachedUserProfile(parsedUser);
    return parsedUser;
  } catch (error) {
    if (!(error instanceof ApiError) || error.statusCode !== 401) {
      throw error;
    }

    try {
      return (await rotateRefreshToken(tokens, generation)).user;
    } catch (refreshError) {
      if (
        refreshError instanceof ApiError &&
        refreshError.statusCode === 401 &&
        generation === sessionGeneration &&
        !logoutInProgress
      ) {
        await clearAuthTokens();
        publishUser(null);
        return null;
      }
      throw refreshError;
    }
  }
}

export async function logout(): Promise<string | null> {
  logoutInProgress = true;
  sessionGeneration += 1;
  refreshInFlight = null;
  let logoutError: string | null = null;
  const currentBaseUrl = getApiBaseUrl();
  let tokens: AuthTokens | null = null;

  try {
    tokens = await readAuthTokens();
  } catch {
    tokens = null;
  }

  try {
    await clearAuthTokens();
  } catch (error) {
    logoutError = error instanceof Error
      ? `Could not clear secure session storage: ${error.message}`
      : 'Could not clear secure session storage.';
  }
  publishUser(null);

  try {
    if (tokens && normalizeApiBaseUrl(currentBaseUrl)) {
      await apiPost<void>(
        '/auth/logout',
        { refresh_token: tokens.refreshToken },
        { baseUrl: currentBaseUrl },
      );
    }
  } catch (error) {
    if (!logoutError) {
      logoutError = error instanceof Error ? error.message : 'Could not revoke the server session.';
    }
  } finally {
    logoutInProgress = false;
  }

  return logoutError;
}

function withBearerToken(options: ApiRequestOptions, accessToken: string): ApiRequestOptions {
  const headers: Record<string, string> = {};
  new Headers(options.headers).forEach((value, key) => {
    headers[key] = value;
  });
  headers.Authorization = `Bearer ${accessToken}`;

  return {
    ...options,
    headers,
  };
}

export async function authenticatedRequest<T>(
  path: string,
  options: ApiRequestOptions = {},
): Promise<T> {
  const generation = sessionGeneration;
  assertSessionActive(generation);
  const requestBaseUrl = options.baseUrl ?? getApiBaseUrl();
  const tokens = await readAuthTokens(requestBaseUrl);
  assertSessionActive(generation);
  if (!tokens) {
    throw new ApiError('Authentication is required. Please sign in.', 'http', 401);
  }

  try {
    return await apiRequest<T>(path, withBearerToken({ ...options, baseUrl: requestBaseUrl }, tokens.accessToken));
  } catch (error) {
    if (!(error instanceof ApiError) || error.statusCode !== 401) {
      throw error;
    }
  }

  assertSessionActive(generation);
  if (normalizeApiBaseUrl(getApiBaseUrl()) !== normalizeApiBaseUrl(requestBaseUrl)) {
    throw new ApiError('Server changed. Please sign in again.', 'http', 401);
  }
  const refreshed = await rotateRefreshToken(tokens, generation);
  assertSessionActive(generation);
  const method = (options.method ?? 'GET').toUpperCase();
  if (method !== 'GET' && method !== 'HEAD') {
    throw new ApiError(
      'Your session was refreshed. Retry this action to avoid duplicating a request.',
      'http',
      401,
    );
  }

  return apiRequest<T>(path, withBearerToken({ ...options, baseUrl: requestBaseUrl }, refreshed.access_token));
}

export function authenticatedGet<T>(
  path: string,
  options: Omit<ApiRequestOptions, 'method' | 'body'> = {},
): Promise<T> {
  return authenticatedRequest<T>(path, { ...options, method: 'GET' });
}

export function authenticatedPost<T>(
  path: string,
  body: unknown,
  options: Omit<ApiRequestOptions, 'method' | 'body'> = {},
): Promise<T> {
  return authenticatedRequest<T>(path, { ...options, method: 'POST', body });
}

export function authenticatedFetchMultiHorizonForecast(
  horizon = 12,
): Promise<MultiHorizonForecastResponse> {
  return authenticatedGet<MultiHorizonForecastResponse>(
    `/insights/forecast?horizon=${encodeURIComponent(horizon)}`,
  );
}

export function authenticatedRunStressTestSimulation(
  params: StressTestParams,
): Promise<StressTestResponse> {
  return authenticatedPost<StressTestResponse>('/insights/stress-test', params);
}
