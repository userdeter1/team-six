import { createContext, useContext } from 'react';

import type { User } from './api';

export type AuthStatus = 'loading' | 'authenticated' | 'unauthenticated';

export interface CandidateRegistrationPayload {
  email: string;
  password: string;
  nom: string;
  prenom: string;
}

export interface AuthContextValue {
  user: User | null;
  status: AuthStatus;
  login: (email: string, password: string) => Promise<User>;
  registerCandidate: (payload: CandidateRegistrationPayload) => Promise<User>;
  logout: () => Promise<void>;
}

export const AuthContext = createContext<AuthContextValue | null>(null);

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth doit être utilisé à l’intérieur de <AuthProvider>.');
  }
  return context;
}
