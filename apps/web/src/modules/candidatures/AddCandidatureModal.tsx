import { useQueryClient } from '@tanstack/react-query';
import { type SubmitEvent, useState } from 'react';

import { ApiError, getAccessToken } from '@/shared/api/http';

import { CANAL_SOURCE_LABELS, type CanalSource } from './schemas';

export interface AddCandidatureModalProps {
  offreId: number;
  onClose: () => void;
  onSuccess: (message: string) => void;
}

export function AddCandidatureModal({ offreId, onClose, onSuccess }: AddCandidatureModalProps) {
  const queryClient = useQueryClient();
  const [prenom, setPrenom] = useState('');
  const [nom, setNom] = useState('');
  const [email, setEmail] = useState('');
  const [telephone, setTelephone] = useState('');
  const [canalSource, setCanalSource] = useState<CanalSource>('cabinet');
  const [cvFile, setCvFile] = useState<File | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      const form = new FormData();
      form.append('nom', nom.trim());
      form.append('prenom', prenom.trim());
      form.append('email', email.trim().toLowerCase());
      const apiCanal = canalSource === 'spontanee' ? 'PLATEFORME' : canalSource.toUpperCase();
      form.append('canal_source', apiCanal);
      if (telephone.trim()) form.append('telephone', telephone.trim());
      if (cvFile) form.append('cv', cvFile);

      const token = getAccessToken();
      const response = await fetch(`/api/offres/${String(offreId)}/candidatures`, {
        method: 'POST',
        headers: token ? { Authorization: `Bearer ${token}` } : undefined,
        body: form,
      });
      const body: unknown = await response.json().catch(() => null);
      if (!response.ok) {
        let detail = `Erreur ${String(response.status)}`;
        if (body && typeof body === 'object' && 'detail' in body) {
          const raw = body.detail;
          if (typeof raw === 'string') detail = raw;
          else if (
            raw &&
            typeof raw === 'object' &&
            'error' in raw &&
            typeof raw.error === 'string'
          ) {
            detail = raw.error;
          }
        }
        throw new ApiError(detail, response.status, body);
      }
      const message =
        body && typeof body === 'object' && 'message' in body && typeof body.message === 'string'
          ? body.message
          : 'Candidature ajoutée et CV mis en file d’indexation RAG.';
      await queryClient.invalidateQueries({ queryKey: ['candidatures', 'offre', offreId] });
      onSuccess(message);
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Impossible d’ajouter la candidature.');
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div
      className="panel-card"
      role="region"
      aria-label="Ajouter une candidature manuellement"
      style={{ marginBottom: '0.75rem', border: '1.5px solid var(--accent)' }}
    >
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          marginBottom: '0.6rem',
        }}
      >
        <h3 className="panel-card__title" style={{ margin: 0 }}>
          Ajouter une candidature (Offre #{offreId})
        </h3>
        <button type="button" className="btn btn--ghost btn--sm" onClick={onClose}>
          Fermer
        </button>
      </div>

      <form
        style={{ display: 'flex', flexDirection: 'column', gap: '0.55rem' }}
        onSubmit={(event) => {
          void handleSubmit(event);
        }}
      >
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.5rem' }}>
          <input
            type="text"
            className="field__input"
            placeholder="Prénom *"
            value={prenom}
            onChange={(e) => {
              setPrenom(e.target.value);
            }}
            required
          />
          <input
            type="text"
            className="field__input"
            placeholder="Nom *"
            value={nom}
            onChange={(e) => {
              setNom(e.target.value);
            }}
            required
          />
        </div>
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.5rem' }}>
          <input
            type="email"
            className="field__input"
            placeholder="Email *"
            value={email}
            onChange={(e) => {
              setEmail(e.target.value);
            }}
            required
          />
          <input
            type="tel"
            className="field__input"
            placeholder="Téléphone"
            value={telephone}
            onChange={(e) => {
              setTelephone(e.target.value);
            }}
          />
        </div>
        <div
          style={{
            display: 'grid',
            gridTemplateColumns: '1fr 1fr',
            gap: '0.5rem',
            alignItems: 'center',
          }}
        >
          <select
            className="field__input"
            aria-label="Canal source"
            value={canalSource}
            onChange={(e) => {
              setCanalSource(e.target.value as CanalSource);
            }}
          >
            {(Object.entries(CANAL_SOURCE_LABELS) as [CanalSource, string][]).map(
              ([val, label]) => (
                <option key={val} value={val}>
                  {label}
                </option>
              ),
            )}
          </select>
          <input
            type="file"
            accept=".pdf,application/pdf"
            aria-label="CV PDF"
            onChange={(e) => {
              setCvFile(e.target.files?.[0] ?? null);
            }}
          />
        </div>

        {error ? (
          <p role="alert" className="login-form__error" style={{ margin: 0 }}>
            {error}
          </p>
        ) : null}

        <button type="submit" className="btn btn--primary btn--sm" disabled={submitting}>
          {submitting ? 'Enregistrement & indexation…' : 'Enregistrer la candidature'}
        </button>
      </form>
    </div>
  );
}
