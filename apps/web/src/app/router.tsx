import { Navigate, createBrowserRouter } from 'react-router';

import { ForgotPasswordPage, ResetPasswordPage } from '@/modules/auth';
import { SlotTokenLandingPage } from '@/modules/candidat';
import { CareersPage } from '@/modules/carrieres';

import { RouteError } from './RouteError';
import { CandidateGate, GuestGate, SessionGate } from './RouteGuards';

export const router = createBrowserRouter([
  {
    path: '/login',
    element: <GuestGate />,
    errorElement: <RouteError />,
  },
  {
    path: '/forgot-password',
    element: <ForgotPasswordPage />,
    errorElement: <RouteError />,
  },
  {
    path: '/reset-password/:token',
    element: <ResetPasswordPage />,
    errorElement: <RouteError />,
  },
  {
    path: '/carrieres',
    element: <CareersPage />,
    errorElement: <RouteError />,
  },
  {
    path: '/carrieres/:offreId',
    element: <CareersPage />,
    errorElement: <RouteError />,
  },
  {
    path: '/candidat/creneau/:token',
    element: <SlotTokenLandingPage />,
    errorElement: <RouteError />,
  },
  {
    path: '/candidat/entretiens/:entretienId',
    element: <SlotTokenLandingPage />,
    errorElement: <RouteError />,
  },
  {
    path: '/candidat/candidatures',
    element: <CandidateGate />,
    errorElement: <RouteError />,
  },
  {
    path: '/candidat',
    element: <CandidateGate />,
    errorElement: <RouteError />,
  },
  {
    path: '/',
    element: <SessionGate />,
    errorElement: <RouteError />,
  },
  {
    path: '*',
    element: <Navigate to="/" replace />,
    errorElement: <RouteError />,
  },
]);
