import { z } from 'zod';

import { apiGet, apiPatch, apiPost, apiPostNoContent, apiPut } from '@/shared/api/http';

export const userRoleSchema = z.enum([
  'manager',
  'drh',
  'recruteur',
  'evaluateur_interne',
  'evaluateur',
  'candidat',
  'admin',
]);

export type UserRole = z.infer<typeof userRoleSchema>;

export const userReadSchema = z.object({
  id: z.number().int(),
  email: z.string(),
  nom: z.string(),
  prenom: z.string(),
  role: userRoleSchema,
  department_id: z.number().int().nullable(),
  actif: z.boolean(),
  created_at: z.string(),
});

export type User = z.infer<typeof userReadSchema>;

export const tokenResponseSchema = z.object({
  access_token: z.string().min(1),
  token_type: z.literal('bearer'),
  expires_in: z.number().int().positive(),
  user: userReadSchema,
});

export type TokenResponse = z.infer<typeof tokenResponseSchema>;

export const messageResponseSchema = z.object({
  message: z.string(),
});

export const adminUserCreatedSchema = userReadSchema.extend({
  email_sent: z.boolean().default(false),
  email_error: z.string().nullable().optional(),
  temporary_password: z.string().nullable().optional(),
});

export type AdminUserCreated = z.infer<typeof adminUserCreatedSchema>;

export const adminUserListSchema = z.object({
  items: z.array(userReadSchema),
  total: z.number().int(),
  limit: z.number().int(),
  offset: z.number().int(),
});

export type AdminUserList = z.infer<typeof adminUserListSchema>;

export const adminResetPasswordResponseSchema = z.object({
  message: z.string(),
  email_sent: z.boolean(),
  email_error: z.string().nullable().optional(),
  reset_url: z.string().nullable().optional(),
});

export const departmentReadSchema = z.object({
  id: z.number().int(),
  nom: z.string(),
  langues_defaut: z.array(z.string()),
  criteres_defaut: z.array(z.record(z.string(), z.unknown())),
  created_at: z.string(),
});

export type DepartmentItem = z.infer<typeof departmentReadSchema>;

export const departmentListSchema = z.object({
  items: z.array(departmentReadSchema),
  total: z.number().int(),
  limit: z.number().int(),
  offset: z.number().int(),
});

export const competenceReadSchema = z.object({
  id: z.number().int(),
  libelle: z.string(),
  categorie: z.string().nullable(),
});

export type CompetenceItem = z.infer<typeof competenceReadSchema>;

export const ROLE_LABELS: Readonly<Record<UserRole, string>> = {
  manager: 'Manager',
  drh: 'DRH',
  recruteur: 'Recruteur',
  evaluateur_interne: 'Évaluateur interne',
  evaluateur: 'Évaluateur opérationnel',
  candidat: 'Candidat',
  admin: 'Administrateur',
};

export function loginWithPassword(email: string, password: string): Promise<TokenResponse> {
  return apiPost(
    '/auth/login',
    { email: email.trim().toLowerCase(), password },
    tokenResponseSchema,
    { skipAuth: true, skipRefresh: true },
  );
}

export function registerCandidateAccount(payload: {
  email: string;
  password: string;
  nom: string;
  prenom: string;
}): Promise<TokenResponse> {
  return apiPost(
    '/auth/register-candidat',
    {
      email: payload.email.trim().toLowerCase(),
      password: payload.password,
      nom: payload.nom.trim(),
      prenom: payload.prenom.trim(),
    },
    tokenResponseSchema,
    { skipAuth: true, skipRefresh: true },
  );
}

export function refreshSession(signal?: AbortSignal): Promise<TokenResponse> {
  return apiPost('/auth/refresh', undefined, tokenResponseSchema, {
    skipAuth: true,
    skipRefresh: true,
    signal,
  });
}

export function logoutSession(): Promise<void> {
  return apiPostNoContent('/auth/logout', undefined, {
    skipAuth: true,
    skipRefresh: true,
  });
}

export function fetchCurrentUser(signal?: AbortSignal): Promise<User> {
  return apiGet('/auth/me', userReadSchema, { signal });
}

export function changePassword(currentPassword: string, newPassword: string) {
  return apiPost(
    '/auth/change-password',
    { current_password: currentPassword, new_password: newPassword },
    messageResponseSchema,
  );
}

export function requestPasswordReset(email: string) {
  return apiPost(
    '/auth/forgot-password',
    { email: email.trim().toLowerCase() },
    messageResponseSchema,
    { skipAuth: true, skipRefresh: true },
  );
}

export function confirmPasswordReset(token: string, newPassword: string) {
  return apiPost(
    '/auth/reset-password',
    { token: token.trim(), new_password: newPassword },
    messageResponseSchema,
    { skipAuth: true, skipRefresh: true },
  );
}

export function listAdminUsers(
  params?: { q?: string; role?: UserRole | ''; actif?: boolean },
  signal?: AbortSignal,
): Promise<AdminUserList> {
  const search = new URLSearchParams();
  if (params?.q?.trim()) search.set('q', params.q.trim());
  if (params?.role) search.set('role', params.role);
  if (params?.actif !== undefined) search.set('actif', String(params.actif));
  search.set('limit', '100');
  const qs = search.toString();
  return apiGet(`/admin/users${qs ? `?${qs}` : ''}`, adminUserListSchema, { signal });
}

export function createAdminUser(payload: {
  email: string;
  nom: string;
  prenom: string;
  role: UserRole;
  department_id?: number | null;
  department_name?: string | null;
  password?: string;
  send_invitation_email?: boolean;
}): Promise<AdminUserCreated> {
  return apiPost('/admin/users', payload, adminUserCreatedSchema);
}

export function updateAdminUser(
  userId: number,
  payload: {
    nom?: string;
    prenom?: string;
    role?: UserRole;
    department_id?: number | null;
    clear_department?: boolean;
    actif?: boolean;
  },
): Promise<User> {
  return apiPatch(`/admin/users/${String(userId)}`, payload, userReadSchema);
}

export function triggerAdminPasswordReset(userId: number) {
  return apiPost(
    `/admin/users/${String(userId)}/reset-password`,
    undefined,
    adminResetPasswordResponseSchema,
  );
}

export function listDepartmentsAdmin(signal?: AbortSignal) {
  return apiGet('/organisation/departments?limit=100', departmentListSchema, { signal });
}

export function createDepartmentAdmin(payload: { nom: string; langues_defaut: string[] }) {
  return apiPost('/organisation/departments', payload, departmentReadSchema);
}

export function listCompetencesAdmin(signal?: AbortSignal) {
  return apiGet('/organisation/competences', z.array(competenceReadSchema), { signal });
}

export function createCompetenceAdmin(payload: { libelle: string; categorie?: string | null }) {
  return apiPost('/organisation/competences', payload, competenceReadSchema);
}

export function updateEvaluatorCompetences(
  userId: number,
  competences: Array<{ competence_id: number; niveau: number }>,
) {
  return apiPut(
    `/organisation/evaluateurs/${String(userId)}/competences`,
    { competences },
    z.array(z.unknown()),
  );
}
