import { Navigate } from 'react-router';

import { LoginPage, useAuth } from '@/modules/auth';
import { CandidateGuidedView } from '@/modules/candidat';
import { LoadingState } from '@/shared/ui/StateViews';

import { ChatCentricShell } from './ChatCentricShell';

export function SessionGate() {
  const { status, user } = useAuth();
  if (status === 'loading') {
    return (
      <div className="fullscreen-loading">
        <LoadingState label="Vérification de votre session…" />
      </div>
    );
  }
  if (status === 'unauthenticated' || !user) {
    return <Navigate to="/login" replace />;
  }
  if (user.role === 'candidat') {
    return <Navigate to="/candidat" replace />;
  }
  return <ChatCentricShell />;
}

export function CandidateGate() {
  const { status, user } = useAuth();
  if (status === 'loading') {
    return (
      <div className="fullscreen-loading">
        <LoadingState label="Vérification de votre session…" />
      </div>
    );
  }
  if (status === 'unauthenticated' || !user) {
    return <Navigate to="/login" replace />;
  }
  if (user.role !== 'candidat') {
    return <Navigate to="/" replace />;
  }
  return <CandidateGuidedView />;
}

export function GuestGate() {
  const { status, user } = useAuth();
  if (status === 'loading') {
    return (
      <div className="fullscreen-loading">
        <LoadingState label="Initialisation…" />
      </div>
    );
  }
  if (status === 'authenticated' && user) {
    return <Navigate to={user.role === 'candidat' ? '/candidat' : '/'} replace />;
  }
  return <LoginPage />;
}
