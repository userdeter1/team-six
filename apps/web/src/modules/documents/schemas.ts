import { z } from 'zod';

export const documentTypeSchema = z.enum(['cv', 'lettre', 'diplome', 'certificat', 'autre']);
export type DocumentType = z.infer<typeof documentTypeSchema>;

export const documentMimeSchema = z.enum([
  'application/pdf',
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  'image/png',
  'image/jpeg',
]);
export type DocumentMime = z.infer<typeof documentMimeSchema>;

export const documentReadSchema = z.object({
  id: z.number().int(),
  candidature_id: z.number().int(),
  type: documentTypeSchema,
  nom_fichier: z.string(),
  mime: documentMimeSchema,
  taille_octets: z.number().int().nonnegative(),
  sha256: z.string(),
  indexe_le: z.string().nullable(),
  created_at: z.string(),
});
export type DocumentRead = z.infer<typeof documentReadSchema>;

export const documentListReadSchema = z.object({
  items: z.array(documentReadSchema),
  total: z.number().int(),
  limit: z.number().int(),
  offset: z.number().int(),
});
export type DocumentListRead = z.infer<typeof documentListReadSchema>;

export interface RagCitationContext {
  documentId?: number | null;
  filename?: string | null;
  section?: string | null;
  excerpt?: string | null;
  page?: number | null;
  score?: number | null;
  candidateLabel?: string | null;
  query?: string | null;
}

function readOptionalString(
  record: Readonly<Record<string, unknown>>,
  keys: readonly string[],
): string | null {
  for (const key of keys) {
    const val = record[key];
    if (typeof val === 'string' && val.trim().length > 0) {
      return val.trim();
    }
  }
  return null;
}

function readOptionalPositiveInt(
  record: Readonly<Record<string, unknown>>,
  keys: readonly string[],
): number | null {
  for (const key of keys) {
    const val = record[key];
    if (typeof val === 'number' && Number.isInteger(val) && val > 0) {
      return val;
    }
    if (typeof val === 'string') {
      const parsed = Number(val);
      if (Number.isInteger(parsed) && parsed > 0) {
        return parsed;
      }
    }
  }
  return null;
}

function readOptionalNumber(
  record: Readonly<Record<string, unknown>>,
  keys: readonly string[],
): number | null {
  for (const key of keys) {
    const val = record[key];
    if (typeof val === 'number' && Number.isFinite(val)) {
      return val;
    }
    if (typeof val === 'string') {
      const parsed = Number(val);
      if (Number.isFinite(parsed)) {
        return parsed;
      }
    }
  }
  return null;
}

/**
 * Extrait un contexte de citation RAG (compatible `rag_results_card` snake_case et camelCase)
 * depuis le `payload` transmis au panneau latéral droit (`RightPanelHost`).
 */
export function parseDocumentViewerPayload(
  payload: Readonly<Record<string, unknown>> | undefined,
): {
  documentId: number | null;
  candidatureId: number | null;
  filename: string | null;
  citation: RagCitationContext | null;
} {
  if (!payload) {
    return { documentId: null, candidatureId: null, filename: null, citation: null };
  }

  const documentId = readOptionalPositiveInt(payload, ['document_id', 'documentId', 'id']);
  const candidatureId = readOptionalPositiveInt(payload, ['candidature_id', 'candidatureId']);
  const filename = readOptionalString(payload, ['filename', 'nom_fichier', 'nomFichier']);
  const section = readOptionalString(payload, ['section', 'section_label', 'sectionLabel']);
  const excerpt = readOptionalString(payload, ['excerpt', 'extrait', 'quote', 'citation']);
  const page = readOptionalPositiveInt(payload, ['page', 'page_number', 'pageNumber']);
  const score = readOptionalNumber(payload, ['score', 'similarity', 'pertinence']);
  const candidateLabel = readOptionalString(payload, [
    'candidate_label',
    'candidateLabel',
    'candidat_nom',
    'candidatNom',
  ]);
  const query = readOptionalString(payload, ['query', 'requete']);

  const hasCitation = Boolean(excerpt || section || page !== null || candidateLabel);
  const citation: RagCitationContext | null = hasCitation
    ? {
        documentId,
        filename,
        section,
        excerpt,
        page,
        score,
        candidateLabel,
        query,
      }
    : null;

  return { documentId, candidatureId, filename, citation };
}

export const DOCUMENT_TYPE_LABELS: Readonly<Record<DocumentType, string>> = {
  cv: 'CV',
  lettre: 'Lettre de motivation',
  diplome: 'Diplôme',
  certificat: 'Certificat',
  autre: 'Autre pièce',
};

export function formatFileSize(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) return '—';
  if (bytes < 1024) return `${String(bytes)} o`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} Ko`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} Mo`;
}
