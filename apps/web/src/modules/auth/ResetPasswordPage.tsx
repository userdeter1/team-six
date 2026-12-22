import { type SubmitEvent, useId, useState } from 'react';
import { Link, useParams } from 'react-router';

import { ApiError } from '@/shared/api/http';
import { ArrowRightIcon, BrandMarkIcon } from '@/shared/ui/Icons';

import { confirmPasswordReset } from './api';

export function ResetPasswordPage() {
  const { token } = useParams<{ token: string }>();
  const passwordId = useId();
  const confirmId = useId();

  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  async function handleSubmit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    setErrorMessage(null);
    setSuccessMessage(null);

    if (!token) {
      setErrorMessage('Jeton de réinitialisation manquant.');
      return;
    }
    if (newPassword.length < 10) {
      setErrorMessage('Le mot de passe doit contenir au moins 10 caractères.');
      return;
    }
    if (newPassword !== confirmPassword) {
      setErrorMessage('Les deux mots de passe ne correspondent pas.');
      return;
    }

    setIsSubmitting(true);
    try {
      const response = await confirmPasswordReset(token, newPassword);
      setSuccessMessage(response.message);
      setNewPassword('');
      setConfirmPassword('');
    } catch (error) {
      setErrorMessage(
        error instanceof ApiError
          ? error.detail
          : 'Lien invalide ou expiré. Veuillez renouveler votre demande.',
      );
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <main className="login-page">
      <div className="login-card">
        <div className="login-brand">
          <span className="login-brand__mark">
            <BrandMarkIcon size={20} />
          </span>
          <span className="login-brand__name">Doxa Recrutement</span>
        </div>

        <div className="login-heading">
          <h1 className="login-heading__title">Définir un nouveau mot de passe</h1>
          <p className="login-heading__subtitle">
            Choisissez un mot de passe d&apos;au moins 10 caractères incluant lettres et chiffres.
          </p>
        </div>

        <form
          className="login-form"
          onSubmit={(event) => {
            void handleSubmit(event);
          }}
          noValidate
        >
          <div className="field">
            <label htmlFor={passwordId} className="field__label">
              Nouveau mot de passe
            </label>
            <input
              id={passwordId}
              type="password"
              autoComplete="new-password"
              className="field__input"
              value={newPassword}
              onChange={(event) => {
                setNewPassword(event.target.value);
              }}
              disabled={isSubmitting}
              required
            />
          </div>

          <div className="field">
            <label htmlFor={confirmId} className="field__label">
              Confirmer le mot de passe
            </label>
            <input
              id={confirmId}
              type="password"
              autoComplete="new-password"
              className="field__input"
              value={confirmPassword}
              onChange={(event) => {
                setConfirmPassword(event.target.value);
              }}
              disabled={isSubmitting}
              required
            />
          </div>

          {errorMessage ? (
            <p role="alert" className="login-form__error">
              {errorMessage}
            </p>
          ) : null}

          {successMessage ? (
            <p
              role="status"
              style={{
                padding: '0.75rem',
                borderRadius: '8px',
                background: 'var(--bg-subtle)',
                border: '1px solid var(--border-subtle)',
                fontSize: '0.88rem',
              }}
            >
              {successMessage}
            </p>
          ) : null}

          <button type="submit" className="btn btn--primary btn--full" disabled={isSubmitting}>
            <span>{isSubmitting ? 'Validation…' : 'Enregistrer le mot de passe'}</span>
            <ArrowRightIcon size={15} />
          </button>
        </form>

        <div style={{ marginTop: '1rem', textAlign: 'center' }}>
          <Link to="/login" style={{ fontSize: '0.86rem', color: 'var(--accent)' }}>
            Aller à la page de connexion
          </Link>
        </div>
      </div>
    </main>
  );
}
