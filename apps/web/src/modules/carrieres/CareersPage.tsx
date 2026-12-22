import { useQuery } from '@tanstack/react-query';
import { type SubmitEvent, useMemo, useState } from 'react';
import { Link, useParams } from 'react-router';

import { useAuth } from '@/modules/auth';
import { ApiError } from '@/shared/api/http';
import { ArrowRightIcon, BrandMarkIcon, BriefcaseIcon, FileTextIcon } from '@/shared/ui/Icons';
import { EmptyState, ErrorState, LoadingState } from '@/shared/ui/StateViews';

import { type PublicOffre, fetchPublicOffres, submitPublicApplication } from './api';

export function CareersPage() {
  const { user } = useAuth();
  const { offreId } = useParams<{ offreId?: string }>();
  const initialSelectedId = offreId ? Number(offreId) : null;

  const [search, setSearch] = useState('');
  const [lieuFilter, setLieuFilter] = useState('');
  const [selectedId, setSelectedId] = useState<number | null>(
    initialSelectedId && Number.isInteger(initialSelectedId) ? initialSelectedId : null,
  );

  // Formulaire de candidature
  const [prenom, setPrenom] = useState(user?.prenom ?? '');
  const [nom, setNom] = useState(user?.nom ?? '');
  const [email, setEmail] = useState(user?.email ?? '');
  const [telephone, setTelephone] = useState('');
  const [cvFile, setCvFile] = useState<File | null>(null);
  const [lettreFile, setLettreFile] = useState<File | null>(null);
  const [photoFile, setPhotoFile] = useState<File | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [submitSuccess, setSubmitSuccess] = useState<string | null>(null);

  const offresQuery = useQuery({
    queryKey: ['public', 'offres', search, lieuFilter],
    queryFn: ({ signal }) => fetchPublicOffres({ q: search, lieu: lieuFilter }, signal),
  });

  const offres = useMemo(() => offresQuery.data?.items ?? [], [offresQuery.data]);
  const selectedOffre: PublicOffre | null = useMemo(() => {
    if (selectedId !== null) {
      const match = offres.find((item) => item.id === selectedId);
      if (match) return match;
    }
    return offres[0] ?? null;
  }, [offres, selectedId]);

  async function handleApply(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedOffre) return;
    setSubmitError(null);
    setSubmitSuccess(null);

    if (!cvFile) {
      setSubmitError('Veuillez joindre votre CV au format PDF (10 Mo max.).');
      return;
    }

    setSubmitting(true);
    try {
      const res = await submitPublicApplication(selectedOffre.id, {
        nom,
        prenom,
        email,
        telephone,
        cv: cvFile,
        lettre: lettreFile,
        photo: photoFile,
      });
      setSubmitSuccess(res.message);
      if (!user) {
        setPrenom('');
        setNom('');
        setEmail('');
      }
      setTelephone('');
      setCvFile(null);
      setLettreFile(null);
      setPhotoFile(null);
    } catch (err) {
      setSubmitError(
        err instanceof ApiError ? err.detail : 'Impossible d’enregistrer votre candidature.',
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div
      style={{ minHeight: '100vh', background: 'var(--bg-canvas)', color: 'var(--text-primary)' }}
    >
      <header
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          padding: '1rem 1.5rem',
          borderBottom: '1px solid var(--border-subtle)',
          background: 'var(--bg-surface)',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem', fontWeight: 600 }}>
          <span className="sidebar__brand-mark">
            <BrandMarkIcon size={17} />
          </span>
          <span>Doxa Recrutement · Carrières</span>
        </div>
        <Link
          to={user ? (user.role === 'candidat' ? '/candidat' : '/') : '/login'}
          className="btn btn--secondary btn--sm"
          style={{ textDecoration: 'none' }}
        >
          {user
            ? user.role === 'candidat'
              ? 'Mon espace candidat'
              : 'Retour à la plateforme'
            : 'Espace collaborateur / candidat'}
        </Link>
      </header>

      <main style={{ maxWidth: '1120px', margin: '0 auto', padding: '1.5rem' }}>
        <section style={{ marginBottom: '1.5rem' }}>
          <h1 style={{ fontSize: '1.65rem', margin: '0 0 0.4rem' }}>Nos postes ouverts</h1>
          <p style={{ color: 'var(--text-secondary)', margin: '0 0 1rem' }}>
            Consultez nos opportunités actives et postulez directement en joignant votre CV PDF.
          </p>
          <div style={{ display: 'flex', gap: '0.6rem', flexWrap: 'wrap' }}>
            <input
              type="search"
              className="field__input"
              style={{ flex: '1 1 260px' }}
              placeholder="Rechercher un poste, une compétence…"
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
              }}
            />
            <input
              type="search"
              className="field__input"
              style={{ flex: '0 1 220px' }}
              placeholder="Filtrer par lieu (ex. Alger, Oran)…"
              value={lieuFilter}
              onChange={(e) => {
                setLieuFilter(e.target.value);
              }}
            />
          </div>
        </section>

        {offresQuery.isLoading ? <LoadingState label="Chargement des offres ouvertes…" /> : null}
        {offresQuery.isError ? (
          <ErrorState
            title="Impossible de charger les offres"
            message="Réessayez dans quelques instants."
            onRetry={() => {
              void offresQuery.refetch();
            }}
          />
        ) : null}

        {!offresQuery.isLoading && offres.length === 0 ? (
          <EmptyState
            icon={<BriefcaseIcon size={22} />}
            title="Aucune offre ouverte ne correspond"
            description="Modifiez vos filtres ou revenez prochainement consulter nos nouveaux postes."
          />
        ) : null}

        {offres.length > 0 ? (
          <div
            style={{
              display: 'grid',
              gridTemplateColumns: 'minmax(260px, 340px) minmax(0, 1fr)',
              gap: '1.25rem',
              alignItems: 'start',
            }}
          >
            <ul
              style={{
                listStyle: 'none',
                padding: 0,
                margin: 0,
                display: 'flex',
                flexDirection: 'column',
                gap: '0.65rem',
              }}
            >
              {offres.map((offre) => {
                const isSelected = selectedOffre?.id === offre.id;
                return (
                  <li key={offre.id}>
                    <button
                      type="button"
                      onClick={() => {
                        setSelectedId(offre.id);
                        setSubmitSuccess(null);
                        setSubmitError(null);
                      }}
                      style={{
                        width: '100%',
                        textAlign: 'left',
                        padding: '0.9rem',
                        borderRadius: '10px',
                        border: isSelected
                          ? '1.5px solid var(--accent)'
                          : '1px solid var(--border-subtle)',
                        background: 'var(--bg-surface)',
                        cursor: 'pointer',
                      }}
                    >
                      <strong
                        style={{ display: 'block', fontSize: '0.96rem', marginBottom: '0.25rem' }}
                      >
                        {offre.intitule}
                      </strong>
                      <span style={{ fontSize: '0.82rem', color: 'var(--text-secondary)' }}>
                        {offre.lieu}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>

            {selectedOffre ? (
              <article
                className="panel-card"
                style={{
                  padding: '1.25rem',
                  display: 'flex',
                  flexDirection: 'column',
                  gap: '1rem',
                }}
              >
                <div>
                  <h2 style={{ margin: '0 0 0.25rem', fontSize: '1.3rem' }}>
                    {selectedOffre.intitule}
                  </h2>
                  <p style={{ margin: 0, color: 'var(--text-secondary)', fontSize: '0.9rem' }}>
                    {selectedOffre.lieu} · Pièces requises :{' '}
                    {selectedOffre.pieces_requises.join(', ')}
                  </p>
                </div>

                <div>
                  <h3 style={{ fontSize: '0.95rem', margin: '0 0 0.35rem' }}>Missions</h3>
                  <p style={{ margin: 0, whiteSpace: 'pre-line', fontSize: '0.9rem' }}>
                    {selectedOffre.missions}
                  </p>
                </div>

                <div>
                  <h3 style={{ fontSize: '0.95rem', margin: '0 0 0.35rem' }}>Profil recherché</h3>
                  <p style={{ margin: 0, whiteSpace: 'pre-line', fontSize: '0.9rem' }}>
                    {selectedOffre.qualifications}
                  </p>
                </div>

                <div>
                  <h3 style={{ fontSize: '0.95rem', margin: '0 0 0.35rem' }}>Conditions</h3>
                  <p style={{ margin: 0, whiteSpace: 'pre-line', fontSize: '0.9rem' }}>
                    {selectedOffre.conditions}
                  </p>
                </div>

                <hr
                  style={{
                    border: 0,
                    borderTop: '1px solid var(--border-subtle)',
                    margin: '0.25rem 0',
                  }}
                />

                <form
                  style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem' }}
                  onSubmit={(event) => {
                    void handleApply(event);
                  }}
                >
                  <h3
                    style={{
                      fontSize: '1rem',
                      margin: 0,
                      display: 'flex',
                      alignItems: 'center',
                      gap: '0.45rem',
                    }}
                  >
                    <FileTextIcon size={16} />
                    <span>Postuler à cette offre</span>
                  </h3>

                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.6rem' }}>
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

                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.6rem' }}>
                    <input
                      type="email"
                      className="field__input"
                      placeholder="Adresse email *"
                      value={email}
                      onChange={(e) => {
                        setEmail(e.target.value);
                      }}
                      required
                    />
                    <input
                      type="tel"
                      className="field__input"
                      placeholder="Téléphone (optionnel)"
                      value={telephone}
                      onChange={(e) => {
                        setTelephone(e.target.value);
                      }}
                    />
                  </div>

                  <div
                    style={{
                      display: 'grid',
                      gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))',
                      gap: '0.6rem',
                    }}
                  >
                    <label className="field">
                      <span className="field__label">CV (PDF obligatoire, 10 Mo max.) *</span>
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
                      <span className="field__label">Photo de profil (PNG/JPG, optionnel)</span>
                      <input
                        type="file"
                        accept="image/png,image/jpeg,.png,.jpg,.jpeg"
                        onChange={(e) => {
                          setPhotoFile(e.target.files?.[0] ?? null);
                        }}
                      />
                    </label>
                    <label className="field">
                      <span className="field__label">Lettre de motivation (PDF, optionnel)</span>
                      <input
                        type="file"
                        accept=".pdf,application/pdf"
                        onChange={(e) => {
                          setLettreFile(e.target.files?.[0] ?? null);
                        }}
                      />
                    </label>
                  </div>

                  {submitError ? (
                    <p role="alert" className="login-form__error" style={{ margin: 0 }}>
                      {submitError}
                    </p>
                  ) : null}
                  {submitSuccess ? (
                    <p
                      role="status"
                      style={{
                        margin: 0,
                        padding: '0.75rem',
                        borderRadius: '8px',
                        background: 'var(--bg-subtle)',
                        color: 'var(--status-success-fg)',
                        fontSize: '0.88rem',
                      }}
                    >
                      {submitSuccess}
                    </p>
                  ) : null}

                  <button type="submit" className="btn btn--primary" disabled={submitting}>
                    <span>
                      {submitting ? 'Envoi de la candidature…' : 'Envoyer ma candidature'}
                    </span>
                    <ArrowRightIcon size={15} />
                  </button>
                </form>
              </article>
            ) : null}
          </div>
        ) : null}
      </main>
    </div>
  );
}
