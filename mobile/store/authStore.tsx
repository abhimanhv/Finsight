import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from 'react';
import { Platform } from 'react-native';
import { initApiBaseUrl } from '../services/api';
import {
  getOptimisticCachedSession,
  login as loginRequest,
  logout as logoutRequest,
  register as registerRequest,
  restoreSession,
  subscribeToAuthSession,
  type LoginCredentials,
  type RegisterCredentials,
  type UserProfile,
} from '../services/auth';

type AuthStatus = 'restoring' | 'authenticated' | 'unauthenticated' | 'error' | 'unsupported';

interface AuthContextValue {
  status: AuthStatus;
  user: UserProfile | null;
  restorationError: string | null;
  login: (credentials: LoginCredentials) => Promise<void>;
  register: (credentials: RegisterCredentials) => Promise<void>;
  logout: () => Promise<string | null>;
  retryRestoration: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [status, setStatus] = useState<AuthStatus>(
    Platform.OS === 'web' ? 'unsupported' : 'restoring',
  );
  const [user, setUser] = useState<UserProfile | null>(null);
  const [restorationError, setRestorationError] = useState<string | null>(null);

  const restore = useCallback(async () => {
    setStatus('restoring');
    setRestorationError(null);
    try {
      await initApiBaseUrl();
      const cached = await getOptimisticCachedSession();
      if (!cached.hasTokens) {
        setUser(null);
        setStatus('unauthenticated');
        return;
      }

      if (cached.user) {
        setUser(cached.user);
        setStatus('authenticated');
        // Validate and refresh session in background so startup never blocks on network
        void restoreSession()
          .then((freshUser) => {
            if (freshUser) {
              setUser(freshUser);
            } else {
              setUser(null);
              setStatus('unauthenticated');
            }
          })
          .catch(() => {
            // Keep optimistic session during cold start / transient offline state
          });
        return;
      }

      const restoredUser = await restoreSession();
      setUser(restoredUser);
      setStatus(restoredUser ? 'authenticated' : 'unauthenticated');
    } catch (error) {
      setUser(null);
      setRestorationError(
        error instanceof Error ? error.message : 'Could not restore your session.',
      );
      setStatus('error');
    }
  }, []);

  useEffect(() => {
    if (Platform.OS === 'web') {
      return;
    }

    const unsubscribe = subscribeToAuthSession((nextUser) => {
      setUser(nextUser);
      setStatus(nextUser ? 'authenticated' : 'unauthenticated');
      if (!nextUser) {
        setRestorationError(null);
      }
    });

    void restore();
    return unsubscribe;
  }, [restore]);

  const login = useCallback(async (credentials: LoginCredentials) => {
    const authenticatedUser = await loginRequest(credentials);
    setUser(authenticatedUser);
    setRestorationError(null);
    setStatus('authenticated');
  }, []);

  const register = useCallback(async (credentials: RegisterCredentials) => {
    const authenticatedUser = await registerRequest(credentials);
    setUser(authenticatedUser);
    setRestorationError(null);
    setStatus('authenticated');
  }, []);

  const logout = useCallback(async () => {
    const warning = await logoutRequest();
    setUser(null);
    setStatus('unauthenticated');
    return warning;
  }, []);

  const value = useMemo<AuthContextValue>(
    () => ({
      status,
      user,
      restorationError,
      login,
      register,
      logout,
      retryRestoration: restore,
    }),
    [status, user, restorationError, login, register, logout, restore],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within AuthProvider.');
  }
  return context;
}

export function getUserInitials(displayName: string): string {
  const initials = displayName
    .trim()
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0].toUpperCase())
    .join('');
  return initials || 'U';
}
