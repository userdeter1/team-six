import { type SubmitEvent, useId, useState } from 'react';
import { Link } from 'react-router';

import { ApiError } from '@/shared/api/http';
import { ArrowRightIcon, BrandMarkIcon } from '@/shared/ui/Icons';

import { requestPasswordReset } from './api';

export function ForgotPasswordPage() {
  const emailId = useId();
  const [email, setEmail] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [confirmation, setConfirmation] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  async function handleSubmit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    setErrorMessage(null);
    setConfirmation(null);

    const trimmed = email.trim();
    if (!trimmed) {
      setErrorMessage('Veuillez saisir votre adresse email professionnelle.');
      return;
    }

    setIsSubmitting(true);
    try {
      const response = await requestPasswordReset(trimmed);
      setConfirmation(response.message);
    } catch (error) {
      setErrorMessage(
        error instanceof ApiError
          ? error.detail
          : 'Impossible de traiter votre demande pour le moment.',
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
          <h1 className="login-heading__title">Réinitialiser votre mot de passe</h1>
          <p className="login-heading__subtitle">
            Saisissez votre adresse email pour recevoir un lien sécurisé valide 30 minutes.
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
            <label htmlFor={emailId} className="field__label">
              Adresse email
            </label>
            <input
              id={emailId}
              type="email"
              name="email"
              autoComplete="email"
              placeholder="prenom.nom@entreprise.com"
              className="field__input"
              value={email}
              onChange={(event) => {
                setEmail(event.target.value);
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

          {confirmation ? (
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
              {confirmation}
            </p>
          ) : null}

          <button type="submit" className="btn btn--primary btn--full" disabled={isSubmitting}>
            <span>{isSubmitting ? 'Envoi en cours…' : 'Envoyer le lien'}</span>
            <ArrowRightIcon size={15} />
          </button>
        </form>

        <div style={{ marginTop: '1rem', textAlign: 'center' }}>
          <Link to="/login" style={{ fontSize: '0.86rem', color: 'var(--accent)' }}>
            Retour à la connexion
          </Link>
        </div>
      </div>
    </main>
  );
}
