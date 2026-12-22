import { type SubmitEvent, useId, useState } from 'react';

import { ApiError } from '@/shared/api/http';

import { changePassword } from './api';
import { useAuth } from './authContext';

export function AccountSecurityPanel() {
  const { user } = useAuth();
  const currentId = useId();
  const nextId = useId();
  const confirmId = useId();

  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  async function handleSubmit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setSuccess(null);

    if (newPassword.length < 10) {
      setError(
        'Le nouveau mot de passe doit contenir au moins 10 caractères (lettres + chiffres).',
      );
      return;
    }
    if (newPassword !== confirmPassword) {
      setError('La confirmation ne correspond pas au nouveau mot de passe.');
      return;
    }

    setSubmitting(true);
    try {
      const res = await changePassword(currentPassword, newPassword);
      setSuccess(res.message);
      setCurrentPassword('');
      setNewPassword('');
      setConfirmPassword('');
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Impossible de modifier le mot de passe.');
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <section className="panel-stack" aria-label="Sécurité du compte">
      <div className="panel-card">
        <h3 className="panel-card__title">Mon compte</h3>
        {user ? (
          <p style={{ fontSize: '0.88rem', color: 'var(--text-secondary)', margin: '0.25rem 0 0' }}>
            {user.prenom} {user.nom} · {user.email}
          </p>
        ) : null}
      </div>

      <form
        className="panel-card"
        style={{ display: 'flex', flexDirection: 'column', gap: '0.85rem' }}
        onSubmit={(event) => {
          void handleSubmit(event);
        }}
      >
        <h3 className="panel-card__title">Modifier mon mot de passe</h3>

        <div className="field">
          <label htmlFor={currentId} className="field__label">
            Mot de passe actuel
          </label>
          <input
            id={currentId}
            type="password"
            className="field__input"
            value={currentPassword}
            onChange={(e) => {
              setCurrentPassword(e.target.value);
            }}
            required
          />
        </div>

        <div className="field">
          <label htmlFor={nextId} className="field__label">
            Nouveau mot de passe (10 caractères min., lettres + chiffres)
          </label>
          <input
            id={nextId}
            type="password"
            className="field__input"
            value={newPassword}
            onChange={(e) => {
              setNewPassword(e.target.value);
            }}
            required
          />
        </div>

        <div className="field">
          <label htmlFor={confirmId} className="field__label">
            Confirmer le nouveau mot de passe
          </label>
          <input
            id={confirmId}
            type="password"
            className="field__input"
            value={confirmPassword}
            onChange={(e) => {
              setConfirmPassword(e.target.value);
            }}
            required
          />
        </div>

        {error ? (
          <p role="alert" className="login-form__error">
            {error}
          </p>
        ) : null}

        {success ? (
          <p role="status" style={{ fontSize: '0.86rem', color: 'var(--status-success-fg)' }}>
            {success}
          </p>
        ) : null}

        <button type="submit" className="btn btn--primary" disabled={submitting}>
          {submitting ? 'Mise à jour…' : 'Mettre à jour le mot de passe'}
        </button>
      </form>
    </section>
  );
}
