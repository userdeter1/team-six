import { type SubmitEvent, useId, useState } from 'react';
import { Link, useNavigate } from 'react-router';

import { ApiError } from '@/shared/api/http';
import { ArrowRightIcon, BrandMarkIcon, BriefcaseIcon } from '@/shared/ui/Icons';

import { useAuth } from './authContext';

export function LoginPage() {
  const { login, registerCandidate } = useAuth();
  const navigate = useNavigate();
  const emailId = useId();
  const passwordId = useId();
  const prenomId = useId();
  const nomId = useId();
  const errorId = useId();

  const [mode, setMode] = useState<'login' | 'register'>('login');
  const [prenom, setPrenom] = useState('');
  const [nom, setNom] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  async function handleSubmit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    setErrorMessage(null);

    const trimmedEmail = email.trim();
    if (mode === 'register') {
      if (!prenom.trim() || !nom.trim() || !trimmedEmail || !password) {
        setErrorMessage('Veuillez renseigner votre prénom, nom, email et mot de passe.');
        return;
      }
      if (password.length < 10 || !/[A-Za-z]/.test(password) || !/\d/.test(password)) {
        setErrorMessage(
          'Le mot de passe doit contenir au moins 10 caractères avec au moins une lettre et un chiffre.',
        );
        return;
      }
      setIsSubmitting(true);
      try {
        await registerCandidate({
          prenom: prenom.trim(),
          nom: nom.trim(),
          email: trimmedEmail,
          password,
        });
        void navigate('/candidat', { replace: true });
      } catch (error) {
        const message =
          error instanceof ApiError
            ? error.detail
            : 'Création du compte impossible. Vérifiez vos informations et réessayez.';
        setErrorMessage(message);
      } finally {
        setIsSubmitting(false);
      }
      return;
    }

    if (!trimmedEmail || !password) {
      setErrorMessage('Veuillez saisir votre adresse email et votre mot de passe.');
      return;
    }

    setIsSubmitting(true);
    try {
      const user = await login(trimmedEmail, password);
      void navigate(user.role === 'candidat' ? '/candidat' : '/', { replace: true });
    } catch (error) {
      const message =
        error instanceof ApiError
          ? error.detail
          : 'Connexion impossible. Vérifiez votre connexion et réessayez.';
      setErrorMessage(message);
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
          <h1 className="login-heading__title">
            {mode === 'register'
              ? 'Créez votre espace candidat'
              : 'Votre espace de recrutement augmenté'}
          </h1>
          <p className="login-heading__subtitle">
            {mode === 'register'
              ? 'Postulez aux offres ouvertes, consultez votre planning d’entretiens et suivez chaque candidature en temps réel.'
              : 'Connectez-vous avec votre compte professionnel ou candidat pour accéder à vos recrutements.'}
          </p>
        </div>

        <div
          className="segmented-control segmented-control--full"
          role="tablist"
          aria-label="Mode d’accès"
          style={{ marginBottom: '1rem' }}
        >
          <button
            type="button"
            role="tab"
            aria-selected={mode === 'login'}
            className={`segmented-control__btn${mode === 'login' ? ' segmented-control__btn--active' : ''}`}
            onClick={() => {
              setMode('login');
              setErrorMessage(null);
            }}
          >
            Connexion
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mode === 'register'}
            className={`segmented-control__btn${mode === 'register' ? ' segmented-control__btn--active' : ''}`}
            onClick={() => {
              setMode('register');
              setErrorMessage(null);
            }}
          >
            Compte candidat
          </button>
        </div>

        <form
          className="login-form"
          onSubmit={(event) => {
            void handleSubmit(event);
          }}
          noValidate
          aria-describedby={errorMessage ? errorId : undefined}
        >
          {mode === 'register' ? (
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.6rem' }}>
              <div className="field">
                <label htmlFor={prenomId} className="field__label">
                  Prénom
                </label>
                <input
                  id={prenomId}
                  type="text"
                  name="prenom"
                  autoComplete="given-name"
                  placeholder="Sarah"
                  className="field__input"
                  value={prenom}
                  onChange={(event) => {
                    setPrenom(event.target.value);
                  }}
                  disabled={isSubmitting}
                  required
                />
              </div>
              <div className="field">
                <label htmlFor={nomId} className="field__label">
                  Nom
                </label>
                <input
                  id={nomId}
                  type="text"
                  name="nom"
                  autoComplete="family-name"
                  placeholder="Benali"
                  className="field__input"
                  value={nom}
                  onChange={(event) => {
                    setNom(event.target.value);
                  }}
                  disabled={isSubmitting}
                  required
                />
              </div>
            </div>
          ) : null}

          <div className="field">
            <label htmlFor={emailId} className="field__label">
              Adresse email
            </label>
            <input
              id={emailId}
              type="email"
              name="email"
              autoComplete="email"
              placeholder={
                mode === 'register' ? 'sarah.benali@email.com' : 'prenom.nom@entreprise.com'
              }
              className="field__input"
              value={email}
              onChange={(event) => {
                setEmail(event.target.value);
              }}
              disabled={isSubmitting}
              required
            />
          </div>

          <div className="field">
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <label htmlFor={passwordId} className="field__label">
                Mot de passe
              </label>
              {mode === 'login' ? (
                <Link
                  to="/forgot-password"
                  style={{ fontSize: '0.82rem', color: 'var(--accent)', textDecoration: 'none' }}
                >
                  Mot de passe oublié ?
                </Link>
              ) : null}
            </div>
            <input
              id={passwordId}
              type="password"
              name="password"
              autoComplete={mode === 'register' ? 'new-password' : 'current-password'}
              placeholder={
                mode === 'register' ? 'Min. 10 caractères (lettre + chiffre)' : '••••••••••••'
              }
              className="field__input"
              value={password}
              onChange={(event) => {
                setPassword(event.target.value);
              }}
              disabled={isSubmitting}
              required
            />
          </div>

          {errorMessage ? (
            <p id={errorId} role="alert" className="login-form__error">
              {errorMessage}
            </p>
          ) : null}

          <button type="submit" className="btn btn--primary btn--full" disabled={isSubmitting}>
            <span>
              {isSubmitting
                ? mode === 'register'
                  ? 'Création du compte…'
                  : 'Connexion en cours…'
                : mode === 'register'
                  ? 'Créer mon compte candidat'
                  : 'Se connecter'}
            </span>
            <ArrowRightIcon size={15} />
          </button>
        </form>

        <div
          style={{
            marginTop: '1.25rem',
            paddingTop: '1rem',
            borderTop: '1px solid var(--border-subtle)',
            display: 'flex',
            justifyContent: 'center',
          }}
        >
          <Link
            to="/carrieres"
            className="btn btn--ghost btn--sm"
            style={{ textDecoration: 'none', gap: '0.45rem' }}
          >
            <BriefcaseIcon size={14} />
            <span>Consulter nos offres d&apos;emploi ouvertes</span>
          </Link>
        </div>
      </div>
    </main>
  );
}
