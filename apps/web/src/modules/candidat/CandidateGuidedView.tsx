import { useQuery, useQueryClient } from '@tanstack/react-query';
import { type SyntheticEvent, useMemo, useState } from 'react';
import { useNavigate } from 'react-router';

import { ROLE_LABELS, useAuth } from '@/modules/auth';
import { type PublicOffre, fetchPublicOffres, submitPublicApplication } from '@/modules/carrieres';
import { ApiError } from '@/shared/api/http';
import {
  ArrowRightIcon,
  BrandMarkIcon,
  BriefcaseIcon,
  CalendarIcon,
  ChevronDownIcon,
  FileTextIcon,
  LogOutIcon,
  MailIcon,
} from '@/shared/ui/Icons';
import { EmptyState, ErrorState, LoadingState } from '@/shared/ui/StateViews';
import { StatusBadge } from '@/shared/ui/StatusBadge';

import { CandidateInterviewCard } from './CandidateInterviewCard';
import {
  candidatKeys,
  useMyCandidaturesQuery,
  useMyEntretiensQuery,
  useMyNotificationsQuery,
} from './api';
import {
  CANDIDATE_STATUS_DISPLAY,
  type EntretienRead,
  type MeCandidatureRead,
  NOTIFICATION_EVENT_LABELS,
  type NotificationRead,
} from './schemas';

function formatShortDate(iso: string | null | undefined): string {
  if (!iso) return '—';
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return new Intl.DateTimeFormat('fr-FR', {
    day: '2-digit',
    month: 'long',
    year: 'numeric',
  }).format(parsed);
}

function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return '—';
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return new Intl.DateTimeFormat('fr-FR', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  }).format(parsed);
}

/**
 * Tente d'extraire un titre d'offre lisible depuis les e-mails reçus par le candidat
 * lorsque `MeCandidatureRead.offre_titre` n'est pas renseigné par le backend.
 */
function inferOfferTitleFromEmails(
  candidature: MeCandidatureRead,
  notifications: readonly NotificationRead[],
): string {
  if (candidature.offre_titre && candidature.offre_titre.trim().length > 0) {
    return candidature.offre_titre.trim();
  }
  const idHint = `#${String(candidature.offre_id)}`;
  for (const notif of notifications) {
    if (notif.body_text.includes(idHint) || notif.subject.includes(idHint)) {
      const dashMatch = /—\s*(.+)$/.exec(notif.subject);
      if (dashMatch?.[1]) {
        return dashMatch[1].trim();
      }
    }
  }
  return `Offre #${String(candidature.offre_id)}`;
}

type CandidatePortalTab = 'applications' | 'schedule' | 'jobs';

export function CandidateGuidedView() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [activeTab, setActiveTab] = useState<CandidatePortalTab>('applications');
  const [expandedEmailId, setExpandedEmailId] = useState<number | null>(null);

  // Onglet Offres ouvertes · Postuler
  const [jobSearch, setJobSearch] = useState('');
  const [selectedJobId, setSelectedJobId] = useState<number | null>(null);
  const [telephone, setTelephone] = useState('');
  const [cvFile, setCvFile] = useState<File | null>(null);
  const [photoFile, setPhotoFile] = useState<File | null>(null);
  const [lettreFile, setLettreFile] = useState<File | null>(null);
  const [applySubmitting, setApplySubmitting] = useState(false);
  const [applyError, setApplyError] = useState<string | null>(null);
  const [applySuccess, setApplySuccess] = useState<string | null>(null);

  const candidaturesQuery = useMyCandidaturesQuery(true);
  const entretiensQuery = useMyEntretiensQuery(true);
  const notificationsQuery = useMyNotificationsQuery(true);
  const publicOffresQuery = useQuery({
    queryKey: ['public', 'offres', 'candidate-portal', jobSearch],
    queryFn: ({ signal }) => fetchPublicOffres({ q: jobSearch }, signal),
    enabled: activeTab === 'jobs',
  });

  const candidatures = useMemo(() => candidaturesQuery.data?.items ?? [], [candidaturesQuery.data]);
  const notifications = useMemo(
    () => notificationsQuery.data?.items ?? [],
    [notificationsQuery.data],
  );
  const allEntretiens = useMemo(() => entretiensQuery.data?.items ?? [], [entretiensQuery.data]);
  const openJobs = useMemo(() => publicOffresQuery.data?.items ?? [], [publicOffresQuery.data]);
  const appliedOffreIds = useMemo(
    () => new Set(candidatures.map((cand) => cand.offre_id)),
    [candidatures],
  );
  const selectedJob: PublicOffre | null = useMemo(() => {
    if (selectedJobId !== null) {
      const found = openJobs.find((job) => job.id === selectedJobId);
      if (found) return found;
    }
    return openJobs[0] ?? null;
  }, [openJobs, selectedJobId]);

  const offerTitleByCandidatureId = useMemo(() => {
    const map = new Map<number, string>();
    for (const cand of candidatures) {
      map.set(cand.id, inferOfferTitleFromEmails(cand, notifications));
    }
    return map;
  }, [candidatures, notifications]);

  const entretiensByCandidature = useMemo(() => {
    const map = new Map<number, EntretienRead[]>();
    for (const item of allEntretiens) {
      const existing = map.get(item.candidature_id) ?? [];
      existing.push(item);
      map.set(item.candidature_id, existing);
    }
    return map;
  }, [allEntretiens]);

  const sortedSchedule = useMemo(
    () =>
      [...allEntretiens].sort((a, b) => {
        const ta = a.debut ? Date.parse(a.debut) : Number.MAX_SAFE_INTEGER;
        const tb = b.debut ? Date.parse(b.debut) : Number.MAX_SAFE_INTEGER;
        return ta - tb;
      }),
    [allEntretiens],
  );

  const pendingActionCount = useMemo(
    () =>
      allEntretiens.filter(
        (item) =>
          (item.statut === 'PROPOSE' || item.statut === 'REPROGRAMME') &&
          item.proposed_slots.some((slot) => slot.statut === 'PROPOSE'),
      ).length,
    [allEntretiens],
  );

  async function handlePortalApply(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedJob || !user) return;
    setApplyError(null);
    setApplySuccess(null);

    if (!cvFile) {
      setApplyError('Veuillez joindre votre CV au format PDF (10 Mo max.).');
      return;
    }

    setApplySubmitting(true);
    try {
      const res = await submitPublicApplication(selectedJob.id, {
        nom: user.nom,
        prenom: user.prenom,
        email: user.email,
        telephone,
        cv: cvFile,
        photo: photoFile,
        lettre: lettreFile,
      });
      setApplySuccess(res.message);
      setTelephone('');
      setCvFile(null);
      setPhotoFile(null);
      setLettreFile(null);
      void queryClient.invalidateQueries({ queryKey: candidatKeys.candidatures });
      void queryClient.invalidateQueries({ queryKey: candidatKeys.notifications });
    } catch (err) {
      setApplyError(
        err instanceof ApiError ? err.detail : 'Impossible d’enregistrer votre candidature.',
      );
    } finally {
      setApplySubmitting(false);
    }
  }

  async function handleLogout() {
    await logout();
    void navigate('/login', { replace: true });
  }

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
          <button
            type="button"
            className="btn btn--secondary btn--sm"
            onClick={() => {
              void handleLogout();
            }}
          >
            <LogOutIcon size={14} />
            <span>Déconnexion</span>
          </button>
        </div>
      </header>

      <main className="cand-feed-container">
        <section className="cand-welcome-card" aria-label="Présentation de l’espace candidat">
          <p className="candidate-portal__eyebrow">{ROLE_LABELS.candidat}</p>
          <h1 className="cand-welcome-card__title">
            Bonjour {user?.prenom ?? ''}, suivez vos candidatures en toute clarté
          </h1>
          <p className="cand-welcome-card__subtitle">
            Chaque candidature évolue indépendamment. Vous recevez un e-mail à chaque changement
            d’étape, même en cas de non-sélection.
          </p>

          <div className="cand-summary-pills">
            <span className="cand-summary-pill">
              <BriefcaseIcon size={13} />
              <span>
                <strong>{candidatures.length}</strong> candidature
                {candidatures.length > 1 ? 's' : ''} suivie{candidatures.length > 1 ? 's' : ''}
              </span>
            </span>
            {pendingActionCount > 0 ? (
              <span className="cand-summary-pill cand-summary-pill--accent">
                <CalendarIcon size={13} />
                <span>
                  <strong>{pendingActionCount}</strong> créneau
                  {pendingActionCount > 1 ? 'x' : ''} à confirmer
                </span>
              </span>
            ) : null}
            <span className="cand-summary-pill">
              <MailIcon size={13} />
              <span>
                <strong>{notifications.length}</strong> e-mail{notifications.length > 1 ? 's' : ''}{' '}
                reçu{notifications.length > 1 ? 's' : ''}
              </span>
            </span>
          </div>

          <div
            className="segmented-control segmented-control--full"
            role="tablist"
            aria-label="Navigation espace candidat"
            style={{ marginTop: '1rem' }}
          >
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === 'applications'}
              className={`segmented-control__btn${activeTab === 'applications' ? ' segmented-control__btn--active' : ''}`}
              onClick={() => {
                setActiveTab('applications');
              }}
            >
              Mes candidatures ({candidatures.length})
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === 'schedule'}
              className={`segmented-control__btn${activeTab === 'schedule' ? ' segmented-control__btn--active' : ''}`}
              onClick={() => {
                setActiveTab('schedule');
              }}
            >
              Mon planning ({allEntretiens.length})
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === 'jobs'}
              className={`segmented-control__btn${activeTab === 'jobs' ? ' segmented-control__btn--active' : ''}`}
              onClick={() => {
                setActiveTab('jobs');
              }}
            >
              Offres ouvertes · Postuler
            </button>
          </div>
        </section>

        {activeTab === 'schedule' ? (
          <section className="cand-section" aria-labelledby="cand-schedule-heading">
            <div className="cand-section__header">
              <h2 id="cand-schedule-heading">Mon planning d’entretiens</h2>
              <p className="cand-muted">
                Retrouvez l’ensemble de vos entretiens programmés, confirmés ou en attente de choix
                de créneau.
              </p>
            </div>

            {entretiensQuery.isPending ? (
              <LoadingState label="Chargement de votre planning d’entretiens…" compact />
            ) : entretiensQuery.isError ? (
              <ErrorState
                title="Impossible de charger votre planning"
                message={
                  entretiensQuery.error instanceof ApiError
                    ? entretiensQuery.error.detail
                    : 'Une erreur est survenue lors du chargement de vos entretiens.'
                }
                onRetry={() => {
                  void entretiensQuery.refetch();
                }}
              />
            ) : sortedSchedule.length === 0 ? (
              <EmptyState
                icon={<CalendarIcon size={20} />}
                title="Aucun entretien planifié pour le moment"
                description="Dès qu’une équipe vous convoquera, vos créneaux apparaîtront ici."
              />
            ) : (
              <div className="cand-applications-list">
                {sortedSchedule.map((entretien) => (
                  <CandidateInterviewCard
                    key={entretien.id}
                    entretien={entretien}
                    offreTitre={
                      offerTitleByCandidatureId.get(entretien.candidature_id) ??
                      `Offre #${String(entretien.offre_id)}`
                    }
                  />
                ))}
              </div>
            )}
          </section>
        ) : null}

        {activeTab === 'jobs' ? (
          <section className="cand-section" aria-labelledby="cand-jobs-heading">
            <div className="cand-section__header">
              <h2 id="cand-jobs-heading">Offres d’emploi ouvertes</h2>
              <p className="cand-muted">
                Postulez directement avec votre profil ({user?.prenom} {user?.nom} · {user?.email}
                ). Vos pièces (CV PDF, photo, lettre) sont enregistrées dans le stockage sécurisé
                RustFS.
              </p>
            </div>

            <div style={{ marginBottom: '0.85rem' }}>
              <input
                type="search"
                className="field__input"
                placeholder="Rechercher un poste ou une compétence…"
                value={jobSearch}
                onChange={(e) => {
                  setJobSearch(e.target.value);
                }}
              />
            </div>

            {publicOffresQuery.isPending ? (
              <LoadingState label="Chargement des offres ouvertes…" compact />
            ) : publicOffresQuery.isError ? (
              <ErrorState
                title="Impossible de charger les offres ouvertes"
                message="Réessayez dans quelques instants."
                onRetry={() => {
                  void publicOffresQuery.refetch();
                }}
              />
            ) : openJobs.length === 0 ? (
              <EmptyState
                icon={<BriefcaseIcon size={20} />}
                title="Aucune offre ouverte pour le moment"
                description="Revenez prochainement ou ajustez votre recherche."
              />
            ) : (
              <div
                style={{
                  display: 'grid',
                  gridTemplateColumns: 'minmax(220px, 280px) minmax(0, 1fr)',
                  gap: '1rem',
                  alignItems: 'start',
                }}
              >
                <ul
                  style={{
                    listStyle: 'none',
                    margin: 0,
                    padding: 0,
                    display: 'flex',
                    flexDirection: 'column',
                    gap: '0.55rem',
                  }}
                >
                  {openJobs.map((job) => {
                    const isSelected = selectedJob?.id === job.id;
                    const alreadyApplied = appliedOffreIds.has(job.id);
                    return (
                      <li key={job.id}>
                        <button
                          type="button"
                          onClick={() => {
                            setSelectedJobId(job.id);
                            setApplyError(null);
                            setApplySuccess(null);
                          }}
                          style={{
                            width: '100%',
                            textAlign: 'left',
                            padding: '0.75rem',
                            borderRadius: '10px',
                            border: isSelected
                              ? '1.5px solid var(--accent)'
                              : '1px solid var(--border-subtle)',
                            background: 'var(--bg-surface)',
                            cursor: 'pointer',
                          }}
                        >
                          <strong style={{ display: 'block', fontSize: '0.92rem' }}>
                            {job.intitule}
                          </strong>
                          <span style={{ fontSize: '0.8rem', color: 'var(--text-secondary)' }}>
                            {job.lieu}
                            {alreadyApplied ? ' · Déjà postulé' : ''}
                          </span>
                        </button>
                      </li>
                    );
                  })}
                </ul>

                {selectedJob ? (
                  <article
                    className="cand-application-card"
                    style={{ display: 'flex', flexDirection: 'column', gap: '0.8rem' }}
                  >
                    <header className="cand-application-card__head">
                      <div>
                        <p className="cand-application-card__ref">
                          Offre #{selectedJob.id} · {selectedJob.lieu}
                        </p>
                        <h3 className="cand-application-card__title">{selectedJob.intitule}</h3>
                      </div>
                      {appliedOffreIds.has(selectedJob.id) ? (
                        <StatusBadge
                          status="DEJA_POSTULE"
                          label="Candidature déposée"
                          tone="success"
                        />
                      ) : null}
                    </header>

                    <div style={{ fontSize: '0.88rem', whiteSpace: 'pre-line' }}>
                      <strong>Missions :</strong>
                      <p style={{ margin: '0.25rem 0 0' }}>{selectedJob.missions}</p>
                    </div>
                    <div style={{ fontSize: '0.88rem', whiteSpace: 'pre-line' }}>
                      <strong>Profil recherché :</strong>
                      <p style={{ margin: '0.25rem 0 0' }}>{selectedJob.qualifications}</p>
                    </div>

                    <form
                      style={{ display: 'flex', flexDirection: 'column', gap: '0.7rem' }}
                      onSubmit={(event) => {
                        void handlePortalApply(event);
                      }}
                    >
                      <h4
                        style={{
                          margin: '0.25rem 0 0',
                          fontSize: '0.95rem',
                          display: 'flex',
                          alignItems: 'center',
                          gap: '0.4rem',
                        }}
                      >
                        <FileTextIcon size={15} />
                        <span>Postuler à cette offre</span>
                      </h4>

                      <input
                        type="tel"
                        className="field__input"
                        placeholder="Téléphone (optionnel)"
                        value={telephone}
                        onChange={(e) => {
                          setTelephone(e.target.value);
                        }}
                      />

                      <div
                        style={{
                          display: 'grid',
                          gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))',
                          gap: '0.55rem',
                        }}
                      >
                        <label className="field">
                          <span className="field__label">CV PDF (obligatoire) *</span>
                          <input
                            type="file"
                            accept=".pdf,application/pdf"
                            onChange={(e) => {
                              setCvFile(e.target.files?.[0] ?? null);
                            }}
                            required
                          />
                        </label>
                        <label className="field">
                          <span className="field__label">Photo (PNG/JPG, optionnel)</span>
                          <input
                            type="file"
                            accept="image/png,image/jpeg,.png,.jpg,.jpeg"
                            onChange={(e) => {
                              setPhotoFile(e.target.files?.[0] ?? null);
                            }}
                          />
                        </label>
                        <label className="field">
                          <span className="field__label">Lettre (PDF, optionnel)</span>
                          <input
                            type="file"
                            accept=".pdf,application/pdf"
                            onChange={(e) => {
                              setLettreFile(e.target.files?.[0] ?? null);
                            }}
                          />
                        </label>
                      </div>

                      {applyError ? (
                        <p role="alert" className="login-form__error" style={{ margin: 0 }}>
                          {applyError}
                        </p>
                      ) : null}
                      {applySuccess ? (
                        <p
                          role="status"
                          style={{
                            margin: 0,
                            padding: '0.65rem',
                            borderRadius: '8px',
                            background: 'var(--bg-subtle)',
                            color: 'var(--status-success-fg)',
                            fontSize: '0.86rem',
                          }}
                        >
                          {applySuccess}
                        </p>
                      ) : null}

                      <button type="submit" className="btn btn--primary" disabled={applySubmitting}>
                        <span>
                          {applySubmitting ? 'Envoi en cours…' : 'Envoyer ma candidature'}
                        </span>
                        <ArrowRightIcon size={15} />
                      </button>
                    </form>
                  </article>
                ) : null}
              </div>
            )}
          </section>
        ) : null}

        {activeTab === 'applications' ? (
          <>
            <section className="cand-section" aria-labelledby="cand-applications-heading">
              <div className="cand-section__header">
                <h2 id="cand-applications-heading">Mes candidatures</h2>
                <p className="cand-muted">
                  Suivi indépendant par offre — cliquez sur un créneau proposé pour le confirmer.
                </p>
              </div>

              {candidaturesQuery.isPending ? (
                <LoadingState label="Chargement de vos candidatures…" compact />
              ) : candidaturesQuery.isError ? (
                <ErrorState
                  title="Impossible de charger vos candidatures"
                  message={
                    candidaturesQuery.error instanceof ApiError
                      ? candidaturesQuery.error.detail
                      : 'Une erreur est survenue lors du chargement de votre dossier.'
                  }
                  onRetry={() => {
                    void candidaturesQuery.refetch();
                  }}
                />
              ) : candidatures.length === 0 ? (
                <EmptyState
                  icon={<BriefcaseIcon size={20} />}
                  title="Aucune candidature enregistrée"
                  description="Vos candidatures déposées chez Doxa apparaîtront automatiquement ici."
                />
              ) : (
                <div className="cand-applications-list">
                  {candidatures.map((cand) => {
                    const statusMeta = CANDIDATE_STATUS_DISPLAY[cand.statut];
                    const offerTitle = inferOfferTitleFromEmails(cand, notifications);
                    const linkedEntretiens = entretiensByCandidature.get(cand.id) ?? [];

                    return (
                      <article
                        key={cand.id}
                        className="cand-application-card"
                        aria-label={`Candidature ${offerTitle}`}
                      >
                        <header className="cand-application-card__head">
                          <div>
                            <p className="cand-application-card__ref">
                              Candidature #{cand.id} · Déposée le {formatShortDate(cand.recue_le)}
                            </p>
                            <h3 className="cand-application-card__title">{offerTitle}</h3>
                          </div>
                          <StatusBadge
                            status={cand.statut}
                            label={statusMeta.label}
                            tone={statusMeta.tone}
                          />
                        </header>

                        <p className="cand-application-card__desc">{statusMeta.description}</p>

                        <div className="cand-application-card__meta">
                          <span>
                            Dernière mise à jour : {formatShortDate(cand.derniere_mise_a_jour)}
                          </span>
                          {cand.pieces_manquantes.length > 0 ? (
                            <span className="cand-missing-pill">
                              Pièce(s) attendue(s) : {cand.pieces_manquantes.join(', ')}
                            </span>
                          ) : null}
                        </div>

                        {linkedEntretiens.length > 0 ? (
                          <div className="cand-application-card__interviews">
                            {linkedEntretiens.map((entretien) => (
                              <CandidateInterviewCard
                                key={entretien.id}
                                entretien={entretien}
                                offreTitre={offerTitle}
                              />
                            ))}
                          </div>
                        ) : null}
                      </article>
                    );
                  })}
                </div>
              )}
            </section>

            <section className="cand-section" aria-labelledby="cand-emails-heading">
              <div className="cand-section__header">
                <h2 id="cand-emails-heading">Historique des e-mails reçus</h2>
                <p className="cand-muted">
                  Tous les messages envoyés par DoxaHire concernant vos candidatures et entretiens.
                </p>
              </div>

              {notificationsQuery.isPending ? (
                <LoadingState label="Chargement de vos e-mails…" compact />
              ) : notificationsQuery.isError ? (
                <ErrorState
                  title="Historique des e-mails indisponible"
                  message={
                    notificationsQuery.error instanceof ApiError
                      ? notificationsQuery.error.detail
                      : 'Impossible de charger vos e-mails reçus.'
                  }
                  onRetry={() => {
                    void notificationsQuery.refetch();
                  }}
                />
              ) : notifications.length === 0 ? (
                <EmptyState
                  icon={<MailIcon size={20} />}
                  title="Aucun e-mail reçu pour le moment"
                  description="Chaque convocation, confirmation de créneau ou décision vous sera envoyée par e-mail et archivée ici."
                />
              ) : (
                <ul className="cand-email-list" aria-label="E-mails reçus">
                  {notifications.map((email) => {
                    const isOpen = expandedEmailId === email.id;
                    const eventLabel =
                      NOTIFICATION_EVENT_LABELS[email.event_type] ?? 'Notification';
                    return (
                      <li key={email.id} className="cand-email-item">
                        <button
                          type="button"
                          className="cand-email-item__toggle"
                          aria-expanded={isOpen}
                          onClick={() => {
                            setExpandedEmailId(isOpen ? null : email.id);
                          }}
                        >
                          <span className="cand-email-item__left">
                            <span className="cand-email-item__tag">{eventLabel}</span>
                            <strong className="cand-email-item__subject">{email.subject}</strong>
                          </span>
                          <span className="cand-email-item__right">
                            <time dateTime={email.sent_at ?? email.created_at}>
                              {formatDateTime(email.sent_at ?? email.created_at)}
                            </time>
                            <ChevronDownIcon
                              size={14}
                              className={isOpen ? 'cand-chevron is-open' : 'cand-chevron'}
                            />
                          </span>
                        </button>

                        {isOpen ? (
                          <div className="cand-email-item__body">
                            <p className="cand-email-item__recipient">
                              Destinataire : {email.recipient_email}
                            </p>
                            <pre className="cand-email-item__text">{email.body_text}</pre>
                          </div>
                        ) : null}
                      </li>
                    );
                  })}
                </ul>
              )}
            </section>
          </>
        ) : null}
      </main>
    </div>
  );
}
