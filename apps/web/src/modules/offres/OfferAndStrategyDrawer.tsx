import { type SyntheticEvent, useState } from 'react';

import { ApiError } from '@/shared/api/http';
import { openPanel } from '@/shared/panelStore';
import {
  AlertTriangleIcon,
  BriefcaseIcon,
  CheckCircleIcon,
  ExternalLinkIcon,
  HelpCircleIcon,
  TableIcon,
  UsersIcon,
} from '@/shared/ui/Icons';
import { ErrorState, LoadingState } from '@/shared/ui/StateViews';
import { StatusBadge } from '@/shared/ui/StatusBadge';

import {
  useCabinetsQuery,
  useCreateOffreVersionMutation,
  useOffreDetailQuery,
  useProposeStrategieMutation,
} from './api';
import {
  CANAL_DIFFUSION_LABELS,
  type CanalDiffusion,
  PIECE_REQUISE_LABELS,
  type TypePieceRequise,
  diffusionStrategyCreateSchema,
  offreVersionCreateSchema,
} from './schemas';

const ALL_CANAUX: readonly CanalDiffusion[] = [
  'DIFFUSION_INTERNE',
  'PLATEFORME_EMPLOI',
  'RESEAUX_PROFESSIONNELS',
  'CABINET_SPECIALISE',
];

const ALL_PIECES: readonly TypePieceRequise[] = ['cv', 'lettre', 'diplome', 'certificat', 'autre'];

export interface StrategyPrefill {
  canaux?: readonly CanalDiffusion[];
  justification?: string;
  cabinet_id?: number | null;
  cabinet_nom_ou_type?: string | null;
  motif_penurie?: string | null;
  delai_budget_indicatif?: string | null;
}

export interface OfferAndStrategyDrawerProps {
  offreId: number;
  prefillStrategy?: StrategyPrefill | null;
}

export function OfferAndStrategyDrawer({
  offreId,
  prefillStrategy = null,
}: OfferAndStrategyDrawerProps) {
  const detailQuery = useOffreDetailQuery(offreId);
  const cabinetsQuery = useCabinetsQuery(true);
  const proposeMutation = useProposeStrategieMutation(offreId);
  const versionMutation = useCreateOffreVersionMutation(offreId);

  const detail = detailQuery.data ?? null;
  const currentStrategy = detail?.strategie_courante ?? null;

  const [hydratedStrategyId, setHydratedStrategyId] = useState<number | null>(
    prefillStrategy ? -1 : null,
  );
  const [canaux, setCanaux] = useState<CanalDiffusion[]>(
    prefillStrategy?.canaux && prefillStrategy.canaux.length > 0
      ? [...prefillStrategy.canaux]
      : ['PLATEFORME_EMPLOI'],
  );
  const [justification, setJustification] = useState(prefillStrategy?.justification ?? '');
  const [cabinetId, setCabinetId] = useState<string>(
    prefillStrategy?.cabinet_id ? String(prefillStrategy.cabinet_id) : '',
  );
  const [cabinetNom, setCabinetNom] = useState(prefillStrategy?.cabinet_nom_ou_type ?? '');
  const [motifPenurie, setMotifPenurie] = useState(prefillStrategy?.motif_penurie ?? '');
  const [delaiBudget, setDelaiBudget] = useState(prefillStrategy?.delai_budget_indicatif ?? '');

  if (currentStrategy && hydratedStrategyId === null) {
    setHydratedStrategyId(currentStrategy.id);
    if (currentStrategy.canaux.length > 0) {
      setCanaux([...currentStrategy.canaux]);
    }
    setJustification(currentStrategy.justification);
    setCabinetId(currentStrategy.cabinet_id ? String(currentStrategy.cabinet_id) : '');
    setCabinetNom(currentStrategy.cabinet_nom_ou_type ?? '');
    setMotifPenurie(currentStrategy.motif_penurie ?? '');
    setDelaiBudget(currentStrategy.delai_budget_indicatif ?? '');
  }
  const [strategyError, setStrategyError] = useState<string | null>(null);
  const [strategySuccess, setStrategySuccess] = useState<string | null>(null);
  const [copiedApplyLink, setCopiedApplyLink] = useState(false);

  // Formulaire de création d'une nouvelle version v2+ (RG-13)
  const [isEditingVersion, setIsEditingVersion] = useState(false);
  const [vIntitule, setVIntitule] = useState('');
  const [vLieu, setVLieu] = useState('');
  const [vMissions, setVMissions] = useState('');
  const [vQualifications, setVQualifications] = useState('');
  const [vConditions, setVConditions] = useState('');
  const [vPieces, setVPieces] = useState<TypePieceRequise[]>(['cv']);
  const [vMotif, setVMotif] = useState('');
  const [versionError, setVersionError] = useState<string | null>(null);
  const [versionSuccess, setVersionSuccess] = useState<string | null>(null);

  if (detailQuery.isPending) {
    return <LoadingState label="Chargement du détail de l’offre…" compact />;
  }

  if (detailQuery.isError) {
    return (
      <ErrorState
        title="Impossible de charger l’offre"
        message={
          detailQuery.error instanceof ApiError
            ? detailQuery.error.detail
            : 'Erreur lors de la récupération de l’offre.'
        }
        onRetry={() => {
          void detailQuery.refetch();
        }}
      />
    );
  }

  if (!detail) return null;

  const usesCabinet = canaux.includes('CABINET_SPECIALISE');
  const canProposeStrategy =
    detail.statut === 'OFFRE_EN_PREPARATION' || detail.statut === 'REVISION_STRATEGIE_DEMANDEE';
  const trimmedApplyUrl = (detail.public_apply_url ?? '').trim();
  const publicApplyUrl =
    trimmedApplyUrl.length > 0
      ? trimmedApplyUrl
      : typeof window !== 'undefined'
        ? `${window.location.origin}/carrieres/${String(detail.id)}`
        : `/carrieres/${String(detail.id)}`;
  const isPublicApplyOpen =
    detail.statut === 'OUVERTE_PRESELECTION' || detail.statut === 'EN_EVALUATION';

  function handleCopyApplyUrl() {
    if (typeof navigator !== 'undefined' && 'clipboard' in navigator) {
      void navigator.clipboard.writeText(publicApplyUrl).then(() => {
        setCopiedApplyLink(true);
        window.setTimeout(() => {
          setCopiedApplyLink(false);
        }, 2500);
      });
    }
  }

  function toggleCanal(canal: CanalDiffusion) {
    setStrategyError(null);
    setCanaux((prev) =>
      prev.includes(canal) ? prev.filter((item) => item !== canal) : [...prev, canal],
    );
  }

  function handleOpenVersionEditor() {
    if (!detail) return;
    setVIntitule(detail.current_version.intitule);
    setVLieu(detail.current_version.lieu);
    setVMissions(detail.current_version.missions);
    setVQualifications(detail.current_version.qualifications);
    setVConditions(detail.current_version.conditions);
    setVPieces([...detail.current_version.pieces_requises]);
    setVMotif('');
    setVersionError(null);
    setVersionSuccess(null);
    setIsEditingVersion(true);
  }

  function togglePiece(piece: TypePieceRequise) {
    setVPieces((prev) =>
      prev.includes(piece) ? prev.filter((item) => item !== piece) : [...prev, piece],
    );
  }

  function handleSubmitVersion(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!detail) return;
    setVersionError(null);

    const parsed = offreVersionCreateSchema.safeParse({
      fiche_version_id: detail.fiche_version_id,
      intitule: vIntitule,
      lieu: vLieu,
      missions: vMissions,
      qualifications: vQualifications,
      conditions: vConditions,
      pieces_requises: vPieces,
      motif_modification: vMotif,
    });

    if (!parsed.success) {
      setVersionError(parsed.error.issues[0]?.message ?? 'Vérifiez les champs de la version.');
      return;
    }

    versionMutation.mutate(parsed.data, {
      onSuccess: (updated) => {
        setIsEditingVersion(false);
        setVMotif('');
        setVersionSuccess(
          `Version v${String(updated.version_courante)} créée et enregistrée dans l’historique immuable.`,
        );
      },
    });
  }

  function handleSubmitStrategy(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    setStrategyError(null);
    setStrategySuccess(null);

    const parsed = diffusionStrategyCreateSchema.safeParse({
      canaux,
      justification,
      cabinet_id: usesCabinet && cabinetId ? Number(cabinetId) : null,
      cabinet_nom_ou_type: usesCabinet ? cabinetNom.trim() || null : null,
      motif_penurie: usesCabinet ? motifPenurie.trim() || null : null,
      delai_budget_indicatif: usesCabinet ? delaiBudget.trim() || null : null,
    });

    if (!parsed.success) {
      setStrategyError(
        parsed.error.issues[0]?.message ?? 'Veuillez compléter les champs obligatoires.',
      );
      return;
    }

    proposeMutation.mutate(parsed.data, {
      onSuccess: (updated) => {
        setStrategySuccess(
          `Stratégie transmise à la DRH pour validation (offre #${String(updated.id)} → Stratégie à valider).`,
        );
      },
    });
  }

  return (
    <section
      className="drh-detail-card"
      aria-label={`Offre #${String(detail.id)} et stratégie de diffusion`}
    >
      <header className="drh-detail-card__header">
        <div>
          <div className="drh-detail-card__eyebrow">
            <span>Offre #{detail.id}</span>
            <span>Demande #{detail.demande_id}</span>
            <span className="drh-version-pill">Fiche source #{detail.fiche_version_id}</span>
            <span className="drh-version-pill">Offre v{detail.version_courante}</span>
          </div>
          <h3 className="drh-detail-card__title">{detail.current_version.intitule}</h3>
        </div>
        <StatusBadge status={detail.statut} />
      </header>

      <div className="rec-quick-actions">
        <button
          type="button"
          className="btn btn--secondary btn--sm"
          onClick={() => {
            openPanel({
              id: `recruteur-candidatures-${String(detail.id)}`,
              kind: 'recruteur-candidatures',
              title: 'Candidatures',
              subtitle: detail.current_version.intitule,
              payload: { offre_id: detail.id },
            });
          }}
        >
          <UsersIcon size={14} />
          <span>Candidatures & Présélection</span>
        </button>
        <button
          type="button"
          className="btn btn--secondary btn--sm"
          onClick={() => {
            openPanel({
              id: `recruteur-synthese-${String(detail.id)}`,
              kind: 'recruteur-synthese',
              title: 'Synthèse',
              subtitle: detail.current_version.intitule,
              payload: { offre_id: detail.id },
            });
          }}
        >
          <TableIcon size={14} />
          <span>Synthèse</span>
        </button>
        <button type="button" className="btn btn--ghost btn--sm" onClick={handleOpenVersionEditor}>
          Créer version v{detail.version_courante + 1}
        </button>
      </div>

      {versionSuccess ? (
        <div className="drh-banner drh-banner--success" role="status">
          <CheckCircleIcon size={15} />
          <span>{versionSuccess}</span>
        </div>
      ) : null}

      <section
        className="drh-callout drh-callout--neutral"
        aria-label="Lien public de candidature"
        style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem' }}
      >
        <div
          className="drh-callout__head"
          style={{ justifyContent: 'space-between', flexWrap: 'wrap', gap: '0.4rem' }}
        >
          <strong>Lien public de candidature (généré automatiquement)</strong>
          <span className={isPublicApplyOpen ? 'drh-version-pill' : 'drh-chip'}>
            {isPublicApplyOpen
              ? 'Formulaire ouvert aux candidats'
              : 'Actif dès ouverture de la présélection'}
          </span>
        </div>
        <p className="drh-callout__text" style={{ margin: 0 }}>
          Partagez ce lien directement sur vos canaux : les candidats y déposent leurs coordonnées,
          leur CV PDF et leur photo (stockés dans RustFS).
        </p>
        <div style={{ display: 'flex', gap: '0.45rem', flexWrap: 'wrap', alignItems: 'center' }}>
          <input
            type="text"
            readOnly
            aria-label="URL publique du formulaire de candidature"
            className="drh-input"
            style={{ flex: '1 1 240px', fontSize: '0.82rem' }}
            value={publicApplyUrl}
            onFocus={(event) => {
              event.currentTarget.select();
            }}
          />
          <button type="button" className="btn btn--secondary btn--sm" onClick={handleCopyApplyUrl}>
            {copiedApplyLink ? 'Lien copié' : 'Copier le lien'}
          </button>
          <a
            href={publicApplyUrl}
            target="_blank"
            rel="noreferrer"
            className="btn btn--ghost btn--sm"
            style={{
              textDecoration: 'none',
              display: 'inline-flex',
              alignItems: 'center',
              gap: '0.3rem',
            }}
          >
            <span>Ouvrir</span>
            <ExternalLinkIcon size={13} />
          </a>
        </div>
      </section>

      <dl className="drh-meta-grid">
        <div>
          <dt>Lieu</dt>
          <dd>{detail.current_version.lieu}</dd>
        </div>
        <div>
          <dt>Pièces requises</dt>
          <dd>
            {detail.current_version.pieces_requises
              .map((piece) => PIECE_REQUISE_LABELS[piece])
              .join(', ')}
          </dd>
        </div>
        <div className="drh-meta-grid__full">
          <dt>Conditions</dt>
          <dd>{detail.current_version.conditions}</dd>
        </div>
      </dl>

      {isEditingVersion ? (
        <form className="drh-decision-form" onSubmit={handleSubmitVersion} noValidate>
          <div className="drh-callout drh-callout--warning">
            <div className="drh-callout__head">
              <AlertTriangleIcon size={15} />
              <strong>
                Nouvelle version v{detail.version_courante + 1} (versioning immuable RG-13)
              </strong>
            </div>
            <p className="drh-callout__text">
              La version v{detail.version_courante} (liée à la fiche source #
              {detail.fiche_version_id}) reste conservée intacte. Un motif de modification est
              obligatoire.
            </p>
          </div>

          <div className="drh-field">
            <label className="drh-field-label" htmlFor="rec-v-intitule">
              Intitulé *
            </label>
            <input
              id="rec-v-intitule"
              className="drh-input"
              value={vIntitule}
              onChange={(event) => {
                setVIntitule(event.target.value);
              }}
            />
          </div>

          <div className="drh-field">
            <label className="drh-field-label" htmlFor="rec-v-lieu">
              Lieu *
            </label>
            <input
              id="rec-v-lieu"
              className="drh-input"
              value={vLieu}
              onChange={(event) => {
                setVLieu(event.target.value);
              }}
            />
          </div>

          <div className="drh-field">
            <label className="drh-field-label" htmlFor="rec-v-missions">
              Missions *
            </label>
            <textarea
              id="rec-v-missions"
              className="drh-textarea"
              rows={2}
              value={vMissions}
              onChange={(event) => {
                setVMissions(event.target.value);
              }}
            />
          </div>

          <div className="drh-field">
            <label className="drh-field-label" htmlFor="rec-v-qualifs">
              Qualifications *
            </label>
            <textarea
              id="rec-v-qualifs"
              className="drh-textarea"
              rows={2}
              value={vQualifications}
              onChange={(event) => {
                setVQualifications(event.target.value);
              }}
            />
          </div>

          <div className="drh-field">
            <label className="drh-field-label" htmlFor="rec-v-conditions">
              Conditions *
            </label>
            <textarea
              id="rec-v-conditions"
              className="drh-textarea"
              rows={2}
              value={vConditions}
              onChange={(event) => {
                setVConditions(event.target.value);
              }}
            />
          </div>

          <fieldset className="drh-checkbox-fieldset">
            <legend className="drh-field-label">Pièces requises *</legend>
            <div className="rec-pieces-grid">
              {ALL_PIECES.map((piece) => (
                <label key={piece} className="drh-checkbox-row">
                  <input
                    type="checkbox"
                    checked={vPieces.includes(piece)}
                    onChange={() => {
                      togglePiece(piece);
                    }}
                  />
                  <span>{PIECE_REQUISE_LABELS[piece]}</span>
                </label>
              ))}
            </div>
          </fieldset>

          <div className="drh-field">
            <label className="drh-field-label" htmlFor="rec-v-motif">
              Motif de modification (création v{detail.version_courante + 1}) *
            </label>
            <textarea
              id="rec-v-motif"
              className="drh-textarea"
              rows={2}
              value={vMotif}
              placeholder="Ex. : Précision sur le télétravail hybride suite au retour DRH."
              onChange={(event) => {
                setVMotif(event.target.value);
              }}
            />
          </div>

          {versionError ? (
            <p className="drh-form-error" role="alert">
              {versionError}
            </p>
          ) : null}

          {versionMutation.isError ? (
            <p className="drh-form-error" role="alert">
              {versionMutation.error instanceof ApiError
                ? versionMutation.error.detail
                : 'Impossible de créer la nouvelle version.'}
            </p>
          ) : null}

          <div className="drh-form-actions">
            <button
              type="button"
              className="btn btn--secondary btn--sm"
              onClick={() => {
                setIsEditingVersion(false);
              }}
            >
              Annuler
            </button>
            <button
              type="submit"
              className="btn btn--primary btn--sm"
              disabled={versionMutation.isPending}
            >
              {versionMutation.isPending
                ? 'Création…'
                : `Enregistrer la version v${String(detail.version_courante + 1)}`}
            </button>
          </div>
        </form>
      ) : null}

      {detail.statut === 'REVISION_STRATEGIE_DEMANDEE' && currentStrategy?.motif_revision ? (
        <div className="drh-callout drh-callout--warning" role="alert">
          <div className="drh-callout__head">
            <HelpCircleIcon size={15} />
            <strong>Révision de stratégie demandée par la DRH</strong>
          </div>
          <p className="drh-callout__text">{currentStrategy.motif_revision}</p>
        </div>
      ) : null}

      {strategySuccess ? (
        <div className="drh-banner drh-banner--success" role="status">
          <CheckCircleIcon size={15} />
          <span>{strategySuccess}</span>
        </div>
      ) : null}

      {canProposeStrategy ? (
        <form className="drh-decision-form" onSubmit={handleSubmitStrategy} noValidate>
          <div className="drh-section-heading">
            <h4>Stratégie de diffusion (Étape 4)</h4>
            <p className="drh-muted">
              Sélectionnez les canaux et justifiez votre recommandation avant validation DRH.
            </p>
          </div>

          <fieldset className="drh-checkbox-fieldset">
            <legend className="drh-field-label">Canaux de diffusion *</legend>
            {ALL_CANAUX.map((canal) => (
              <label key={canal} className="drh-checkbox-row">
                <input
                  type="checkbox"
                  checked={canaux.includes(canal)}
                  onChange={() => {
                    toggleCanal(canal);
                  }}
                />
                <span>{CANAL_DIFFUSION_LABELS[canal]}</span>
              </label>
            ))}
          </fieldset>

          {usesCabinet ? (
            <section className="drh-cabinet-card" aria-label="Paramètres Cabinet spécialisé">
              <div className="drh-cabinet-card__head">
                <BriefcaseIcon size={15} />
                <strong>Bloc conditionnel · Cabinet spécialisé (obligatoire)</strong>
              </div>

              {(cabinetsQuery.data?.items.length ?? 0) > 0 ? (
                <div className="drh-field">
                  <label className="drh-field-label" htmlFor="rec-cabinet-ref">
                    Cabinet référencé
                  </label>
                  <select
                    id="rec-cabinet-ref"
                    className="drh-select"
                    value={cabinetId}
                    onChange={(event) => {
                      const nextId = event.target.value;
                      setCabinetId(nextId);
                      const found = cabinetsQuery.data?.items.find(
                        (item) => String(item.id) === nextId,
                      );
                      if (found && !cabinetNom.trim()) {
                        setCabinetNom(found.nom);
                      }
                    }}
                  >
                    <option value="">Saisie libre ou choisir un cabinet…</option>
                    {(cabinetsQuery.data?.items ?? []).map((cab) => (
                      <option key={cab.id} value={String(cab.id)}>
                        {cab.nom}
                        {cab.wilaya ? ` (${cab.wilaya})` : ''}
                      </option>
                    ))}
                  </select>
                </div>
              ) : null}

              <div className="drh-field">
                <label className="drh-field-label" htmlFor="rec-cabinet-nom">
                  Nom ou type de cabinet spécialisé *
                </label>
                <input
                  id="rec-cabinet-nom"
                  className="drh-input"
                  value={cabinetNom}
                  placeholder="Ex. : Atlas Executive Search (IT & Data)"
                  onChange={(event) => {
                    setCabinetNom(event.target.value);
                  }}
                />
              </div>

              <div className="drh-field">
                <label className="drh-field-label" htmlFor="rec-cabinet-penurie">
                  Motif de pénurie / profil rare *
                </label>
                <textarea
                  id="rec-cabinet-penurie"
                  className="drh-textarea"
                  rows={2}
                  value={motifPenurie}
                  placeholder="Expliquez la tension marché justifiant le recours à un cabinet externe."
                  onChange={(event) => {
                    setMotifPenurie(event.target.value);
                  }}
                />
              </div>

              <div className="drh-field">
                <label className="drh-field-label" htmlFor="rec-cabinet-budget">
                  Délai & budget indicatifs *
                </label>
                <input
                  id="rec-cabinet-budget"
                  className="drh-input"
                  value={delaiBudget}
                  placeholder="Ex. : 6 semaines · 1,2 mois de salaire brut"
                  onChange={(event) => {
                    setDelaiBudget(event.target.value);
                  }}
                />
              </div>
            </section>
          ) : null}

          <div className="drh-field">
            <label className="drh-field-label" htmlFor="rec-strategy-justification">
              Justification globale de la stratégie *
            </label>
            <textarea
              id="rec-strategy-justification"
              className="drh-textarea"
              rows={3}
              value={justification}
              placeholder="Expliquez pourquoi cette combinaison de canaux est adaptée au profil recherché."
              onChange={(event) => {
                setJustification(event.target.value);
              }}
            />
          </div>

          {strategyError ? (
            <p className="drh-form-error" role="alert">
              {strategyError}
            </p>
          ) : null}

          {proposeMutation.isError ? (
            <p className="drh-form-error" role="alert">
              {proposeMutation.error instanceof ApiError
                ? proposeMutation.error.detail
                : 'Impossible de soumettre la stratégie.'}
            </p>
          ) : null}

          <div className="drh-form-actions">
            <button type="submit" className="btn btn--primary" disabled={proposeMutation.isPending}>
              {proposeMutation.isPending ? 'Transmission…' : 'Soumettre la stratégie à la DRH'}
            </button>
          </div>
        </form>
      ) : currentStrategy ? (
        <div className="drh-strategy-box">
          <div className="drh-strategy-box__head">
            <h4>Stratégie active (#{currentStrategy.id})</h4>
            <StatusBadge status={currentStrategy.statut} />
          </div>
          <div className="drh-canal-list">
            {currentStrategy.canaux.map((canal) => (
              <span
                key={canal}
                className={`drh-canal-pill${
                  canal === 'CABINET_SPECIALISE' ? ' drh-canal-pill--cabinet' : ''
                }`}
              >
                {CANAL_DIFFUSION_LABELS[canal]}
              </span>
            ))}
          </div>
          <p className="drh-muted">{currentStrategy.justification}</p>
        </div>
      ) : null}
    </section>
  );
}
