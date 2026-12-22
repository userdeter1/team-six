import { z } from 'zod';

import { ApiError, apiGet } from '@/shared/api/http';

export const publicOffreSchema = z.object({
  id: z.number().int(),
  intitule: z.string(),
  missions: z.string(),
  lieu: z.string(),
  qualifications: z.string(),
  conditions: z.string(),
  pieces_requises: z.array(z.string()),
  statut: z.string(),
  created_at: z.string(),
});

export type PublicOffre = z.infer<typeof publicOffreSchema>;

export const publicOffreListSchema = z.object({
  items: z.array(publicOffreSchema),
  total: z.number().int(),
});

export const applicationCreatedSchema = z.object({
  candidature_id: z.number().int(),
  offre_id: z.number().int(),
  document_id: z.number().int().nullable(),
  message: z.string(),
});

export type ApplicationCreated = z.infer<typeof applicationCreatedSchema>;

export function fetchPublicOffres(params?: { q?: string; lieu?: string }, signal?: AbortSignal) {
  const qs = new URLSearchParams();
  if (params?.q?.trim()) qs.set('q', params.q.trim());
  if (params?.lieu?.trim()) qs.set('lieu', params.lieu.trim());
  const suffix = qs.toString() ? `?${qs.toString()}` : '';
  return apiGet(`/public/offres${suffix}`, publicOffreListSchema, {
    skipAuth: true,
    skipRefresh: true,
    signal,
  });
}

export async function submitPublicApplication(
  offreId: number,
  payload: {
    nom: string;
    prenom: string;
    email: string;
    telephone?: string;
    cv: File;
    lettre?: File | null;
    photo?: File | null;
  },
): Promise<ApplicationCreated> {
  const form = new FormData();
  form.append('nom', payload.nom.trim());
  form.append('prenom', payload.prenom.trim());
  form.append('email', payload.email.trim().toLowerCase());
  if (payload.telephone?.trim()) form.append('telephone', payload.telephone.trim());
  form.append('cv', payload.cv);
  if (payload.lettre) form.append('lettre', payload.lettre);
  if (payload.photo) form.append('photo', payload.photo);

  const response = await fetch(`/api/public/offres/${String(offreId)}/postuler`, {
    method: 'POST',
    body: form,
  });
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    let detail = `Erreur ${String(response.status)}`;
    if (body && typeof body === 'object' && 'detail' in body) {
      const raw = body.detail;
      if (typeof raw === 'string') detail = raw;
      else if (raw && typeof raw === 'object' && 'error' in raw && typeof raw.error === 'string') {
        detail = raw.error;
      }
    }
    throw new ApiError(detail, response.status, body);
  }
  return applicationCreatedSchema.parse(body);
}
