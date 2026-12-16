import Constants from 'expo-constants';
import AsyncStorage from '@react-native-async-storage/async-storage';

export const API_BASE_URL_STORAGE_KEY = '@finsight/api_base_url';

export function normalizeApiBaseUrl(url: string): string {
  return url.trim().replace(/\/+$/, '');
}

const configuredApiBaseUrl = normalizeApiBaseUrl(process.env.EXPO_PUBLIC_API_URL ?? '');

function isValidDevelopmentHost(host: string): boolean {
  const normalizedHost = host.toLowerCase();
  if (
    !normalizedHost ||
    normalizedHost === 'localhost' ||
    normalizedHost.endsWith('.localhost') ||
    normalizedHost === 'exp.direct' ||
    normalizedHost.endsWith('.exp.direct')
  ) {
    return false;
  }

  const ipv4Parts = normalizedHost.split('.');
  if (ipv4Parts.length === 4 && ipv4Parts.every((part) => /^\d+$/.test(part))) {
    const octets = ipv4Parts.map(Number);
    return octets.every((octet) => octet >= 0 && octet <= 255) && octets[0] !== 127;
  }

  return normalizedHost.length <= 253 && normalizedHost.split('.').every(
    (label) =>
      label.length >= 1 &&
      label.length <= 63 &&
      /^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$/.test(label),
  );
}

function resolveDefaultApiBaseUrl(): string {
  if (configuredApiBaseUrl) {
    if (!__DEV__) {
      try {
        const parsed = new URL(configuredApiBaseUrl);
        if (parsed.protocol !== 'https:') {
          return '';
        }
      } catch {
        return '';
      }
    }
    return configuredApiBaseUrl;
  }
  if (__DEV__) {
    const hostUri = Constants.expoConfig?.hostUri;
    const host = hostUri?.split(':')[0];
    if (host && isValidDevelopmentHost(host)) {
      return `http://${host}:8000/api`;
    }
  }
  return '';
}

let activeApiBaseUrl = resolveDefaultApiBaseUrl();
const apiBaseUrlListeners = new Set<(url: string) => void>();
const apiBaseUrlChangeHandlers = new Set<
  (change: { previousUrl: string; nextUrl: string }) => Promise<void> | void
>();

export function registerApiBaseUrlChangeHandler(
  handler: (change: { previousUrl: string; nextUrl: string }) => Promise<void> | void,
): () => void {
  apiBaseUrlChangeHandlers.add(handler);
  return () => apiBaseUrlChangeHandlers.delete(handler);
}

async function notifyApiBaseUrlChanged(previousUrl: string, nextUrl: string): Promise<void> {
  if (previousUrl === nextUrl) {
    return;
  }
  for (const handler of apiBaseUrlChangeHandlers) {
    await handler({ previousUrl, nextUrl });
  }
}

function publishApiBaseUrl(url: string): void {
  apiBaseUrlListeners.forEach((listener) => {
    try {
      listener(url);
    } catch {
      // Ignore listener errors
    }
  });
}

export function subscribeToApiBaseUrl(listener: (url: string) => void): () => void {
  apiBaseUrlListeners.add(listener);
  return () => apiBaseUrlListeners.delete(listener);
}

export function getDefaultApiBaseUrl(): string {
  return resolveDefaultApiBaseUrl();
}

export function getApiBaseUrl(): string {
  return activeApiBaseUrl;
}

function validateBaseUrlInput(url: string): string {
  const normalized = normalizeApiBaseUrl(url);
  if (!normalized) {
    throw new ApiError('Please enter a valid server URL (e.g. https://your-api.onrender.com).', 'configuration');
  }
  let parsed: URL;
  try {
    parsed = new URL(normalized);
  } catch {
    throw new ApiError('Server URL must be a valid absolute URL starting with https:// or http://.', 'configuration');
  }
  if (parsed.protocol !== 'https:' && parsed.protocol !== 'http:') {
    throw new ApiError('Server URL must start with https:// or http://.', 'configuration');
  }
  if (parsed.protocol !== 'https:' && !__DEV__) {
    throw new ApiError('HTTPS is required for server URLs outside development builds.', 'configuration');
  }
  return normalized;
}

export async function initApiBaseUrl(): Promise<string> {
  try {
    const stored = await AsyncStorage.getItem(API_BASE_URL_STORAGE_KEY);
    if (stored && stored.trim()) {
      const normalized = validateBaseUrlInput(stored);
      activeApiBaseUrl = normalized;
      publishApiBaseUrl(activeApiBaseUrl);
      return activeApiBaseUrl;
    }
  } catch {
    await AsyncStorage.removeItem(API_BASE_URL_STORAGE_KEY).catch(() => undefined);
  }
  activeApiBaseUrl = resolveDefaultApiBaseUrl();
  return activeApiBaseUrl;
}

export async function setApiBaseUrl(url: string): Promise<string> {
  const normalized = validateBaseUrlInput(url);
  const previousUrl = activeApiBaseUrl;
  await AsyncStorage.setItem(API_BASE_URL_STORAGE_KEY, normalized);
  activeApiBaseUrl = normalized;
  await notifyApiBaseUrlChanged(previousUrl, normalized);
  publishApiBaseUrl(activeApiBaseUrl);
  return activeApiBaseUrl;
}

export async function resetApiBaseUrl(): Promise<string> {
  const previousUrl = activeApiBaseUrl;
  await AsyncStorage.removeItem(API_BASE_URL_STORAGE_KEY).catch(() => undefined);
  activeApiBaseUrl = resolveDefaultApiBaseUrl();
  await notifyApiBaseUrlChanged(previousUrl, activeApiBaseUrl);
  publishApiBaseUrl(activeApiBaseUrl);
  return activeApiBaseUrl;
}

export const API_BASE_URL = activeApiBaseUrl;

if (__DEV__) {
  console.log('FinSight API base URL:', activeApiBaseUrl);
}

export type ApiErrorKind = 'configuration' | 'network' | 'timeout' | 'http' | 'parse';

export class ApiError extends Error {
  constructor(
    message: string,
    public readonly kind: ApiErrorKind,
    public readonly statusCode?: number,
  ) {
    super(message);
    this.name = 'ApiError';
  }
}

export interface ApiRequestOptions extends Omit<RequestInit, 'body' | 'signal'> {
  body?: unknown;
  timeoutMs?: number;
  baseUrl?: string;
}

function resolveApiUrl(path: string, baseUrl: string): string {
  const trimmedBaseUrl = normalizeApiBaseUrl(baseUrl);
  if (!trimmedBaseUrl) {
    throw new ApiError('API base URL is not configured.', 'configuration');
  }

  let base: URL;
  try {
    base = new URL(trimmedBaseUrl);
  } catch {
    throw new ApiError('API base URL must be a valid absolute URL.', 'configuration');
  }
  if (base.protocol !== 'https:' && base.protocol !== 'http:') {
    throw new ApiError('Server URL must start with https:// or http://.', 'configuration');
  }
  if (base.protocol !== 'https:' && !__DEV__) {
    throw new ApiError('HTTPS is required for API requests outside development builds.', 'configuration');
  }

  const apiRoot = trimmedBaseUrl.replace(/\/api$/i, '');
  const apiPath = path.trim().replace(/^\/+/, '').replace(/^api(?:\/|$)/i, '');
  if (!apiPath) {
    throw new ApiError('An API endpoint path is required.', 'configuration');
  }

  return `${apiRoot}/api/${apiPath}`;
}

function getErrorMessage(body: unknown, statusCode: number): string {
  if (typeof body === 'string' && body.trim()) {
    return `Request failed (${statusCode}): ${body.trim()}`;
  }

  if (body && typeof body === 'object') {
    const values = body as Record<string, unknown>;
    const detail = values.detail ?? values.message ?? values.error;
    if (typeof detail === 'string' && detail.trim()) {
      return `Request failed (${statusCode}): ${detail}`;
    }

    const status = typeof values.status === 'string' ? values.status : undefined;
    const database = typeof values.database === 'string' ? values.database : undefined;
    if (status || database) {
      return `Request failed (${statusCode}): ${[status, database].filter(Boolean).join(' — ')}`;
    }
  }

  return `Request failed with status code ${statusCode}.`;
}

export async function apiRequest<T>(
  path: string,
  options: ApiRequestOptions = {},
): Promise<T> {
  const {
    body,
    baseUrl = activeApiBaseUrl,
    headers,
    timeoutMs = 10000,
    ...requestOptions
  } = options;
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), timeoutMs);

  try {
    let response: Response;
    try {
      response = await fetch(resolveApiUrl(path, baseUrl), {
        ...requestOptions,
        signal: controller.signal,
        headers: {
          Accept: 'application/json',
          ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
          ...headers,
        },
        body: body === undefined ? undefined : JSON.stringify(body),
      });
    } catch (error) {
      if (controller.signal.aborted) {
        throw new ApiError(`Request timed out after ${timeoutMs} ms.`, 'timeout');
      }

      const reason = error instanceof Error ? ` ${error.message}` : '';
      throw new ApiError(`Network request failed.${reason}`, 'network');
    }

    const responseText = await response.text();
    let responseBody: unknown;
    if (responseText) {
      try {
        responseBody = JSON.parse(responseText);
      } catch {
        if (response.ok) {
          throw new ApiError('The server returned an invalid JSON response.', 'parse', response.status);
        }
        responseBody = responseText;
      }
    }

    if (!response.ok) {
      throw new ApiError(
        getErrorMessage(responseBody, response.status),
        'http',
        response.status,
      );
    }

    return responseBody as T;
  } catch (error) {
    if (error instanceof ApiError) {
      throw error;
    }
    if (controller.signal.aborted) {
      throw new ApiError(`Request timed out after ${timeoutMs} ms.`, 'timeout');
    }

    const reason = error instanceof Error ? ` ${error.message}` : '';
    throw new ApiError(`Request failed.${reason}`, 'network');
  } finally {
    clearTimeout(timeoutId);
  }
}

export function apiGet<T>(
  path: string,
  options: Omit<ApiRequestOptions, 'method' | 'body'> = {},
): Promise<T> {
  return apiRequest<T>(path, { ...options, method: 'GET' });
}

export function apiPost<T>(
  path: string,
  body: unknown,
  options: Omit<ApiRequestOptions, 'method' | 'body'> = {},
): Promise<T> {
  return apiRequest<T>(path, { ...options, method: 'POST', body });
}

export interface MultiHorizonForecastResponse {
  initial_unencumbered_liquid_reserves_paise: number;
  horizon_months: number;
  monthly_projections: Array<{
    tau: number;
    month_key: string;
    inflows_paise: number;
    recurring_inflows_paise?: number;
    variable_income_paise?: number;
    fixed_outflows_paise: number;
    variable_category_forecasts_paise: Record<string, number>;
    variable_outflows_paise?: number;
    category_overrun: Record<string, boolean>;
    net_cash_flow_paise: number;
    unencumbered_liquid_reserves_paise: number;
  }>;
  category_overrun_alerts: Array<{
    tau: number;
    categories: string[];
  }>;
  goal_risk_indices: Array<{
    goal_id: string;
    name: string;
    target_paise: number;
    terminal_corpus_paise: number;
    shortfall_risk_index: number;
    risk_tier: 'On-Track' | 'Moderate' | 'Critical';
    projected_deadline_slippage_months: number | null;
  }>;
  normalized_goal_weights: Record<string, number>;
}

export interface StressTestParams {
  delta_inc: number;
  delta_exp: number;
  delta_shock_paise: number;
  horizon_months?: number;
  target_goal_id?: string | null;
}

export interface StressTestResponse {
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

export interface FinAIChatResponse {
  user_message: unknown;
  assistant_message: unknown;
  intent: string;
  grounded_metrics: unknown;
  audited?: boolean;
  audit_retries?: number;
  tools_used?: string[];
  disclaimer?: string;
}

export function fetchMultiHorizonForecast(horizon = 12): Promise<MultiHorizonForecastResponse> {
  return apiGet<MultiHorizonForecastResponse>(
    `/insights/forecast?horizon=${encodeURIComponent(horizon)}`,
  );
}

export function runStressTestSimulation(
  params: StressTestParams,
): Promise<StressTestResponse> {
  return apiPost<StressTestResponse>('/insights/stress-test', params);
}
