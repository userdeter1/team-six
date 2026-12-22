import { Link, useParams, useSearchParams } from 'react-router';

import { ApiError } from '@/shared/api/http';
import { AlertTriangleIcon, BrandMarkIcon, CheckCircleIcon, ShieldIcon } from '@/shared/ui/Icons';
import { LoadingState } from '@/shared/ui/StateViews';

import { CandidateInterviewCard } from './CandidateInterviewCard';
import { useSlotTokenEntretienQuery } from './api';

function resolveTokenErrorCopy(error: unknown): {
  title: string;
  description: string;
  tone: 'warning' | 'info' | 'danger';
} {
  if (error instanceof ApiError) {
    if (error.code === 'SLOT_TOKEN_ALREADY_USED') {
      return {
        title: 'Vous avez déjà répondu via ce lien',
        description:
          'Votre choix de créneau a bien été enregistré. Pour suivre vos candidatures ou consulter votre e-mail de confirmation, accédez à votre espace candidat.',
        tone: 'info',
      };
    }
    if (error.code === 'SLOT_TOKEN_EXPIRED') {
      return {
        title: 'Ce lien sécurisé a expiré',
        description:
          'Par sécurité, les liens de sélection de créneau ont une durée de validité limitée. Connectez-vous à votre espace candidat ou ouvrez le dernier e-mail reçu.',
        tone: 'warning',
      };
    }
    if (error.code === 'SLOT_TOKEN_INVALID') {
      return {
        title: 'Lien de sélection invalide',
        description:
          'Ce lien ne correspond à aucune proposition de créneau active. Vérifiez le lien reçu dans votre e-mail DoxaHire.',
        tone: 'danger',
      };
    }
    return {
      title: 'Impossible d’ouvrir ce créneau',
      description: error.detail,
      tone: 'danger',
    };
  }
  return {
    title: 'Lien indisponible',
    description: 'Une erreur est survenue lors de la vérification de votre lien sécurisé.',
    tone: 'danger',
  };
}

export function SlotTokenLandingPage() {
  const params = useParams<{ token?: string; entretienId?: string }>();
  const [searchParams] = useSearchParams();

  const resolvedToken = params.token ?? searchParams.get('token') ?? null;
  const query = useSlotTokenEntretienQuery(resolvedToken);

  const errorCopy = query.isError ? resolveTokenErrorCopy(query.error) : null;

  return (
    <div className="candidate-portal">
      <header className="candidate-portal__header">
        <div className="candidate-portal__brand">
          <span className="sidebar__brand-mark">
            <BrandMarkIcon size={17} />
          </span>
          <span>DoxaHire · Espace Candidat</span>
        </div>

        <div className="candidate-portal__actions">
          <Link to="/candidat" className="btn btn--secondary btn--sm">
            Accéder à mes candidatures
          </Link>
        </div>
      </header>

      <main className="cand-feed-container cand-feed-container--narrow">
        {!resolvedToken ? (
          <section className="cand-token-state cand-token-state--danger" role="alert">
            <AlertTriangleIcon size={22} />
            <h1>Lien de sélection incomplet</h1>
            <p>
              Ce lien ne contient pas de jeton sécurisé. Veuillez ouvrir le bouton directement
              depuis votre e-mail de convocation DoxaHire.
            </p>
            <Link to="/login" className="btn btn--primary">
              Se connecter à l’espace candidat
            </Link>
          </section>
        ) : query.isPending ? (
          <div className="cand-welcome-card">
            <LoadingState label="Vérification de votre lien sécurisé…" />
          </div>
        ) : query.isError && errorCopy ? (
          <section className={`cand-token-state cand-token-state--${errorCopy.tone}`} role="alert">
            {errorCopy.tone === 'info' ? (
              <CheckCircleIcon size={22} />
            ) : (
              <AlertTriangleIcon size={22} />
            )}
            <h1>{errorCopy.title}</h1>
            <p>{errorCopy.description}</p>
            <div className="cand-token-state__actions">
              <Link to="/candidat" className="btn btn--primary">
                Ouvrir mon espace candidat
              </Link>
              <Link to="/login" className="btn btn--secondary">
                Connexion
              </Link>
            </div>
          </section>
        ) : query.data ? (
          <>
            <section className="cand-welcome-card">
              <p className="candidate-portal__eyebrow">Lien sécurisé · sans mot de passe</p>
              <h1 className="cand-welcome-card__title">
                {query.data.candidat_prenom
                  ? `Bonjour ${query.data.candidat_prenom}, confirmez votre entretien`
                  : 'Confirmation de votre entretien'}
              </h1>
              {query.data.offre_titre ? (
                <p className="cand-welcome-card__subtitle">
                  Poste concerné : <strong>{query.data.offre_titre}</strong>
                </p>
              ) : null}
            </section>

            <CandidateInterviewCard
              entretien={query.data.entretien}
              offreTitre={query.data.offre_titre ?? null}
              slotToken={resolvedToken}
            />

            <p className="cand-security-note">
              <ShieldIcon size={14} />
              <span>
                Ce lien personnel est à usage unique et ne nécessite pas de mot de passe. Ne le
                transférez pas.
              </span>
            </p>
          </>
        ) : null}
      </main>
    </div>
  );
}
