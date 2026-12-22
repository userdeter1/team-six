import { useQueryClient } from '@tanstack/react-query';
import { type ReactNode, useCallback, useEffect, useMemo, useState } from 'react';

import {
  registerAuthFailureHandler,
  registerTokenRefresher,
  setAccessToken,
} from '@/shared/api/http';
import { resetPanel } from '@/shared/panelStore';

import {
  type User,
  loginWithPassword,
  logoutSession,
  refreshSession,
  registerCandidateAccount,
} from './api';
import { AuthContext, type AuthStatus, type CandidateRegistrationPayload } from './authContext';

export interface AuthProviderProps {
  children: ReactNode;
  /** Désactive le refresh silencieux au montage (utile dans certains tests). */
  skipInitialRefresh?: boolean;
}

export function AuthProvider({ children, skipInitialRefresh = false }: AuthProviderProps) {
  const queryClient = useQueryClient();
  const [user, setUser] = useState<User | null>(null);
  const [status, setStatus] = useState<AuthStatus>(
    skipInitialRefresh ? 'unauthenticated' : 'loading',
  );

  const applyAuthenticatedSession = useCallback(
    (nextToken: string, nextUser: User, resetCaches: boolean) => {
      setAccessToken(nextToken);
      if (resetCaches) {
        queryClient.clear();
        resetPanel();
      }
      setUser(nextUser);
      setStatus('authenticated');
    },
    [queryClient],
  );

  const clearSession = useCallback(() => {
    setAccessToken(null);
    queryClient.clear();
    resetPanel();
    setUser(null);
    setStatus('unauthenticated');
  }, [queryClient]);

  useEffect(() => {
    registerTokenRefresher(async () => {
      try {
        const refreshed = await refreshSession();
        setAccessToken(refreshed.access_token);
        setUser(refreshed.user);
        setStatus('authenticated');
        return refreshed.access_token;
      } catch {
        return null;
      }
    });

    registerAuthFailureHandler(() => {
      clearSession();
    });

    return () => {
      registerTokenRefresher(null);
      registerAuthFailureHandler(null);
    };
  }, [clearSession]);

  useEffect(() => {
    if (skipInitialRefresh) return;

    const controller = new AbortController();

    void (async () => {
      try {
        const refreshed = await refreshSession(controller.signal);
        if (controller.signal.aborted) return;
        applyAuthenticatedSession(refreshed.access_token, refreshed.user, false);
      } catch {
        if (controller.signal.aborted) return;
        setAccessToken(null);
        setUser(null);
        setStatus('unauthenticated');
      }
    })();

    return () => {
      controller.abort();
    };
  }, [applyAuthenticatedSession, skipInitialRefresh]);

  const login = useCallback(
    async (email: string, password: string): Promise<User> => {
      const response = await loginWithPassword(email, password);
      applyAuthenticatedSession(response.access_token, response.user, true);
      return response.user;
    },
    [applyAuthenticatedSession],
  );

  const registerCandidate = useCallback(
    async (payload: CandidateRegistrationPayload): Promise<User> => {
      const response = await registerCandidateAccount(payload);
      applyAuthenticatedSession(response.access_token, response.user, true);
      return response.user;
    },
    [applyAuthenticatedSession],
  );

  const logout = useCallback(async (): Promise<void> => {
    try {
      await logoutSession();
    } catch {
      // On vide toujours la session locale même si l'appel réseau échoue.
    } finally {
      clearSession();
    }
  }, [clearSession]);

  const value = useMemo(
    () => ({
      user,
      status,
      login,
      registerCandidate,
      logout,
    }),
    [user, status, login, registerCandidate, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
