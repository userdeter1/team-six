import { type SubmitEvent, useState } from 'react';

import { useDrhDemandeDetailQuery } from '@/modules/demandes';
import { ApiError } from '@/shared/api/http';
import { CheckCircleIcon, FileTextIcon, ShieldIcon, SparklesIcon } from '@/shared/ui/Icons';
import { LoadingState } from '@/shared/ui/StateViews';

import { useCreateOffreMutation } from './api';
import {
  PIECE_REQUISE_LABELS,
  type OffreDetailRead,
  type TypePieceRequise,
  offreCreateSchema,
} from './schemas';

export interface OfferDraftPrefill {
  intitule?: string | null;
  lieu?: string | null;
  missions?: string | null;
  qualifications?: string | null;
  conditions?: string | null;
  pieces?: readonly string[];
}

const ALL_PIECES: readonly TypePieceRequise[] = ['cv', 'lettre', 'diplome', 'certificat', 'autre'];

function mapDraftPieces(rawPieces: readonly string[] | undefined): TypePieceRequise[] {
  if (!rawPieces || rawPieces.length === 0) return ['cv', 'lettre'];
  const mapped = new Set<TypePieceRequise>();
  for (const raw of rawPieces) {
    const norm = raw.trim().toLowerCase();
    if (norm.includes('cv')) mapped.add('cv');
    else if (norm.includes('lettre')) mapped.add('lettre');
    else if (norm.includes('dipl')) mapped.add('diplome');
    else if (norm.includes('certif')) mapped.add('certificat');
    else mapped.add('autre');
  }
  if (mapped.size === 0) mapped.add('cv');
  return [...mapped];
}

type DemandeDetailData = ReturnType<typeof useDrhDemandeDetailQuery>['data'];

function buildDefaultsFromDemande(
  detail: DemandeDetailData,
  prefill: OfferDraftPrefill | null | undefined,
) {
  const latestVersion = detail?.versions[detail.versions.length - 1];
  const lieuxText =
    latestVersion && latestVersion.lieux_json.length > 0
      ? latestVersion.lieux_json.map((l) => `${l.wilaya} (${String(l.nb_postes)})`).join(', ')
      : 'Alger';

  const criteres = latestVersion?.criteres ?? [];
  const indispensables = criteres.filter((c) => c.categorie === 'INDISPENSABLE');
  const formables = criteres.filter((c) => c.categorie === 'FORMABLE');

  const qualLines: string[] = [];
  if (indispensables.length > 0) {
    qualLines.push('Critères indispensables :');
    for (const c of indispensables) {
      qualLines.push(`- ${c.libelle}${c.description ? ` (${c.description})` : ''}`);
    }
  }
  if (formables.length > 0) {
    qualLines.push('Critères formables / appréciés :');
    for (const c of formables) {
      qualLines.push(`- ${c.libelle}${c.description ? ` (${c.description})` : ''}`);
    }
  }
  if (latestVersion && latestVersion.experience_min_mois > 0) {
    const years = Math.round((latestVersion.experience_min_mois / 12) * 10) / 10;
    qualLines.push(
      `Expérience minimale souhaitée : ${String(latestVersion.experience_min_mois)} mois (~${String(years)} an(s)).`,
    );
  }
  if (latestVersion && latestVersion.langues_json.length > 0) {
    const langStr = latestVersion.langues_json.map((l) => `${l.langue} (${l.niveau})`).join(', ');
    qualLines.push(`Langues : ${langStr}.`);
  }

  const missionParts: string[] = [];
  if (latestVersion?.missions) missionParts.push(latestVersion.missions.trim());
  if (latestVersion?.responsabilites) {
    missionParts.push(`Responsabilités clés :\n${latestVersion.responsabilites.trim()}`);
  }

  const condParts: string[] = [];
  condParts.push(
    latestVersion?.type_contrat ? `Contrat : ${latestVersion.type_contrat}` : 'CDI — Temps plein',
  );
  if (latestVersion) {
    condParts.push(`Postes à pourvoir : ${String(latestVersion.nb_postes)}`);
  }
  if (latestVersion?.date_souhaitee) {
    condParts.push(`Prise de poste souhaitée : ${latestVersion.date_souhaitee}`);
  }

  return {
    ficheVersionId: latestVersion?.id ?? null,
    intitule: prefill?.intitule?.trim() || latestVersion?.intitule || '',
    lieu: prefill?.lieu?.trim() || lieuxText,
    missions: prefill?.missions?.trim() || missionParts.join('\n\n') || '',
    qualifications:
      prefill?.qualifications?.trim() ||
      qualLines.join('\n') ||
      'Qualifications conformes à la demande validée.',
    conditions: prefill?.conditions?.trim() || condParts.join(' · '),
    pieces: mapDraftPieces(prefill?.pieces),
    indispensables,
    formables,
  };
}

export interface CreateOfferFromDemandeFormProps {
  demandeId: number;
  draftPrefill?: OfferDraftPrefill | null;
  onCreated?: (offre: OffreDetailRead) => void;
  onCancel?: () => void;
}

export function CreateOfferFromDemandeForm({
  demandeId,
  draftPrefill = null,
  onCreated,
  onCancel,
}: CreateOfferFromDemandeFormProps) {
  const detailQuery = useDrhDemandeDetailQuery(demandeId);
  const createMutation = useCreateOffreMutation(demandeId);

  const defaults = buildDefaultsFromDemande(detailQuery.data, draftPrefill);
  const syncKey = `${String(demandeId)}:${String(defaults.ficheVersionId ?? 0)}`;

  const [syncedFor, setSyncedFor] = useState<string>('');
  const [intitule, setIntitule] = useState(defaults.intitule);
  const [lieu, setLieu] = useState(defaults.lieu);
  const [missions, setMissions] = useState(defaults.missions);
  const [qualifications, setQualifications] = useState(defaults.qualifications);
  const [conditions, setConditions] = useState(defaults.conditions);
  const [pieces, setPieces] = useState<TypePieceRequise[]>(defaults.pieces);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [createdBanner, setCreatedBanner] = useState<string | null>(null);

  if (detailQuery.data && syncedFor !== syncKey) {
    setSyncedFor(syncKey);
    setIntitule(defaults.intitule);
    setLieu(defaults.lieu);
    setMissions(defaults.missions);
    setQualifications(defaults.qualifications);
    setConditions(defaults.conditions);
    setPieces(defaults.pieces);
  }

  function togglePiece(piece: TypePieceRequise) {
    setPieces((prev) => {
      if (prev.includes(piece)) {
        return prev.length > 1 ? prev.filter((p) => p !== piece) : prev;
      }
      return [...prev, piece];
    });
  }

  function handleSubmit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    setValidationError(null);
    setCreatedBanner(null);

    const parsed = offreCreateSchema.safeParse({
      fiche_version_id: defaults.ficheVersionId,
      intitule,
      lieu,
      missions,
      qualifications,
      conditions,
      pieces_requises: pieces,
    });
    if (!parsed.success) {
      setValidationError(parsed.error.issues[0]?.message ?? 'Vérifiez les champs obligatoires.');
      return;
    }

    createMutation.mutate(parsed.data, {
      onSuccess: (created) => {
        setCreatedBanner(
          `Offre #${String(created.id)} créée (v1 · ${created.statut_libelle}). Vous pouvez maintenant proposer sa stratégie de diffusion.`,
        );
        onCreated?.(created);
      },
      onError: (err) => {
        setValidationError(
          err instanceof ApiError
            ? err.detail
            : 'Impossible de créer le brouillon d’offre pour cette demande.',
        );
      },
    });
  }

  if (detailQuery.isPending) {
    return (
      <LoadingState
        label={`Chargement des critères validés de la demande #${String(demandeId)}…`}
        compact
      />
    );
  }

  return (
    <section
      className="drh-detail-card"
      aria-label={`Préparation d'offre — Demande #${String(demandeId)}`}
    >
      <header className="drh-detail-card__head">
        <div>
          <p className="ai-card__eyebrow">
            <SparklesIcon size={12} />
            <span>Préparation d’offre fidèle à la Demande #{demandeId} (validée DRH)</span>
          </p>
          <h3 className="drh-detail-card__title">
            {defaults.intitule || `Nouvelle offre — Demande #${String(demandeId)}`}
          </h3>
        </div>
        {onCancel ? (
          <button type="button" className="btn btn--ghost btn--sm" onClick={onCancel}>
            Fermer le brouillon
          </button>
        ) : null}
      </header>

      {defaults.indispensables.length > 0 || defaults.formables.length > 0 ? (
        <div className="ai-p1__criteria-grid" aria-label="Critères décidés par le Manager">
          {defaults.indispensables.length > 0 ? (
            <div className="ai-p1__criteria-col">
              <span className="ai-chip ai-chip--info">
                INDISPENSABLE ({defaults.indispensables.length})
              </span>
              <ul className="ai-p1__criteria-list">
                {defaults.indispensables.map((c) => (
                  <li key={c.id}>
                    {c.libelle} ({Math.round(c.poids)}%)
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
          {defaults.formables.length > 0 ? (
            <div className="ai-p1__criteria-col">
              <span className="ai-chip ai-chip--success">
                FORMABLE ({defaults.formables.length})
              </span>
              <ul className="ai-p1__criteria-list">
                {defaults.formables.map((c) => (
                  <li key={c.id}>{c.libelle}</li>
                ))}
              </ul>
            </div>
          ) : null}
        </div>
      ) : null}

      <form className="drh-form" onSubmit={handleSubmit}>
        <div className="drh-filters">
          <div className="drh-filter-field">
            <label htmlFor={`offre-create-intitule-${String(demandeId)}`}>
              Intitulé du poste *
            </label>
            <input
              id={`offre-create-intitule-${String(demandeId)}`}
              type="text"
              className="drh-input"
              required
              value={intitule}
              onChange={(event) => {
                setIntitule(event.target.value);
              }}
            />
          </div>
          <div className="drh-filter-field">
            <label htmlFor={`offre-create-lieu-${String(demandeId)}`}>Lieu / Wilaya *</label>
            <input
              id={`offre-create-lieu-${String(demandeId)}`}
              type="text"
              className="drh-input"
              required
              value={lieu}
              onChange={(event) => {
                setLieu(event.target.value);
              }}
            />
          </div>
        </div>

        <div className="drh-filter-field">
          <label htmlFor={`offre-create-missions-${String(demandeId)}`}>
            Missions & responsabilités *
          </label>
          <textarea
            id={`offre-create-missions-${String(demandeId)}`}
            className="drh-textarea"
            rows={4}
            required
            value={missions}
            onChange={(event) => {
              setMissions(event.target.value);
            }}
          />
        </div>

        <div className="drh-filter-field">
          <label htmlFor={`offre-create-qualifications-${String(demandeId)}`}>
            Qualifications & critères requis (issus de la demande validée) *
          </label>
          <textarea
            id={`offre-create-qualifications-${String(demandeId)}`}
            className="drh-textarea"
            rows={4}
            required
            value={qualifications}
            onChange={(event) => {
              setQualifications(event.target.value);
            }}
          />
        </div>

        <div className="drh-filter-field">
          <label htmlFor={`offre-create-conditions-${String(demandeId)}`}>
            Conditions de travail & contrat *
          </label>
          <input
            id={`offre-create-conditions-${String(demandeId)}`}
            type="text"
            className="drh-input"
            required
            value={conditions}
            onChange={(event) => {
              setConditions(event.target.value);
            }}
          />
        </div>

        <fieldset className="drh-filter-field">
          <legend>Pièces demandées aux candidats *</legend>
          <div className="ai-chip-row">
            {ALL_PIECES.map((piece) => {
              const checked = pieces.includes(piece);
              return (
                <label key={piece} className="drh-checkbox-chip">
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={() => {
                      togglePiece(piece);
                    }}
                  />
                  <span>{PIECE_REQUISE_LABELS[piece]}</span>
                </label>
              );
            })}
          </div>
        </fieldset>

        {validationError ? (
          <p className="ai-card__error" role="alert">
            {validationError}
          </p>
        ) : null}

        {createdBanner ? (
          <p className="grill-studio__answered-note" role="status">
            <CheckCircleIcon size={14} />
            <span>{createdBanner}</span>
          </p>
        ) : null}

        <div className="grill-studio__footer">
          <span className="grill-studio__guard">
            <ShieldIcon size={12} />
            <span>Fidèle aux critères validés — aucune publication automatique</span>
          </span>
          <button
            type="submit"
            className="btn btn--primary btn--sm"
            disabled={createMutation.isPending}
          >
            <FileTextIcon size={13} />
            <span>
              {createMutation.isPending
                ? 'Création en cours…'
                : 'Enregistrer le brouillon d’offre (v1)'}
            </span>
          </button>
        </div>
      </form>
    </section>
  );
}
