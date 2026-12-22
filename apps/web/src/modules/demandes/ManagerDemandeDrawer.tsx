import { type SyntheticEvent, useMemo, useState } from 'react';

import { useAuth } from '@/modules/auth';
import { ApiError } from '@/shared/api/http';
import { openPanel } from '@/shared/panelStore';
import { LoadingState } from '@/shared/ui/StateViews';

import { useCreateDemande, useDepartmentDetail, useDepartments } from './api';
import { CriteriaOrderer } from './CriteriaOrderer';
import {
  CAUSE_LABELS,
  type CritereCategorie,
  type DemandeCause,
  type DepartmentDetailRead,
  type EditableCriterion,
  type LangueExigee,
  type LieuRepartition,
  type ModeVerification,
  computeAutoWeights,
  demandeFormSchema,
} from './schemas';

const CAUSE_OPTIONS: readonly DemandeCause[] = ['depart', 'creation_poste', 'hausse_activite'];

export interface ManagerDemandeDrawerProps {
  /** Pré-remplissage optionnel depuis le fil de chat (ex. `open_panel` de A1 Grill-me). */
  initialPayload?: Readonly<Record<string, unknown>>;
}

function readStringPayload(
  payload: Readonly<Record<string, unknown>> | undefined,
  key: string,
  fallback = '',
): string {
  const raw = payload?.[key];
  return typeof raw === 'string' ? raw : fallback;
}

function readNumberPayload(
  payload: Readonly<Record<string, unknown>> | undefined,
  key: string,
  fallback: number,
): number {
  const raw = payload?.[key];
  return typeof raw === 'number' && Number.isFinite(raw) ? raw : fallback;
}

function readCausePayload(payload: Readonly<Record<string, unknown>> | undefined): DemandeCause {
  const raw = payload?.cause;
  if (raw === 'depart' || raw === 'creation_poste' || raw === 'hausse_activite') {
    return raw;
  }
  if (raw === 'REMPLACEMENT') return 'depart';
  if (raw === 'CREATION') return 'creation_poste';
  if (raw === 'SURCROIT') return 'hausse_activite';
  return 'hausse_activite';
}

function readMissionsPayload(payload: Readonly<Record<string, unknown>> | undefined): string {
  const raw = payload?.missions;
  if (typeof raw === 'string') return raw;
  if (Array.isArray(raw)) {
    const lines = raw
      .filter((item): item is string => typeof item === 'string' && item.trim().length > 0)
      .map((item) => `• ${item.trim()}`);
    return lines.join('\n');
  }
  return '';
}

function readLieuxPayload(
  payload: Readonly<Record<string, unknown>> | undefined,
  fallbackTotal: number,
): LieuRepartition[] {
  const raw = payload?.lieux;
  if (Array.isArray(raw)) {
    const valid: LieuRepartition[] = [];
    for (const entry of raw as unknown[]) {
      if (typeof entry === 'string') {
        const [rawWilaya, rawCount] = entry.split(':');
        const wilaya = rawWilaya?.trim() ?? '';
        const parsedCount = Number(rawCount);
        if (wilaya.length > 0) {
          valid.push({
            wilaya,
            nb_postes:
              Number.isFinite(parsedCount) && parsedCount > 0 ? Math.round(parsedCount) : 1,
          });
        }
        continue;
      }
      if (typeof entry !== 'object' || entry === null) continue;
      const rec = entry as Record<string, unknown>;
      if (
        typeof rec.wilaya === 'string' &&
        typeof rec.nb_postes === 'number' &&
        rec.nb_postes > 0
      ) {
        valid.push({ wilaya: rec.wilaya, nb_postes: Math.round(rec.nb_postes) });
      }
    }
    if (valid.length > 0) return valid;
  }
  return [{ wilaya: 'Oran', nb_postes: Math.max(1, fallbackTotal) }];
}

function readStringArrayField(
  payload: Readonly<Record<string, unknown>> | undefined,
  key: string,
): string[] {
  const raw = payload?.[key];
  if (!Array.isArray(raw)) return [];
  return raw.filter((item): item is string => typeof item === 'string' && item.trim().length > 0);
}

function readInitialCriteriaFromPayload(
  payload: Readonly<Record<string, unknown>> | undefined,
): EditableCriterion[] | null {
  const parsed: EditableCriterion[] = [];
  const raw = payload?.criteres;
  if (Array.isArray(raw) && raw.length > 0) {
    for (let idx = 0; idx < raw.length; idx += 1) {
      const entry: unknown = raw[idx];
      if (typeof entry !== 'object' || entry === null) continue;
      const rec = entry as Record<string, unknown>;
      const libelle = typeof rec.libelle === 'string' ? rec.libelle.trim() : '';
      if (!libelle) continue;
      const categorie: CritereCategorie =
        rec.categorie === 'FORMABLE' ? 'FORMABLE' : 'INDISPENSABLE';
      const rawMode = rec.mode_verification;
      const mode: ModeVerification =
        rawMode === 'cv' ||
        rawMode === 'entretien' ||
        rawMode === 'test' ||
        rawMode === 'mise_en_situation'
          ? rawMode
          : 'entretien';
      parsed.push({
        clientId: `prefill-${String(idx)}-${libelle}`,
        libelle,
        competence_id: typeof rec.competence_id === 'number' ? rec.competence_id : null,
        categorie,
        mode_verification: mode,
        description: typeof rec.description === 'string' ? rec.description : null,
        manualWeight: typeof rec.poids === 'number' ? rec.poids : 0,
      });
    }
  } else if (payload) {
    // Format natif A1 Grill-me (`_build_draft_panel_params`)
    const indispensables = readStringArrayField(payload, 'criteres_indispensables');
    const importants = readStringArrayField(payload, 'criteres_importants');
    const formables = readStringArrayField(payload, 'criteres_formables');
    let seq = 0;
    for (const label of indispensables) {
      parsed.push({
        clientId: `a1-indisp-${String(seq)}-${label}`,
        libelle: label.trim(),
        competence_id: null,
        categorie: 'INDISPENSABLE',
        mode_verification: 'entretien',
        description: 'Suggéré INDISPENSABLE par l’assistant A1 (Grill-me)',
        manualWeight: 0,
      });
      seq += 1;
    }
    for (const label of importants) {
      parsed.push({
        clientId: `a1-imp-${String(seq)}-${label}`,
        libelle: label.trim(),
        competence_id: null,
        categorie: 'INDISPENSABLE',
        mode_verification: 'entretien',
        description: 'Classé IMPORTANT par A1 — reclassable en FORMABLE si besoin',
        manualWeight: 0,
      });
      seq += 1;
    }
    for (const label of formables) {
      parsed.push({
        clientId: `a1-form-${String(seq)}-${label}`,
        libelle: label.trim(),
        competence_id: null,
        categorie: 'FORMABLE',
        mode_verification: 'cv',
        description: 'Suggéré FORMABLE par l’assistant A1 (acquérable à l’intégration)',
        manualWeight: 0,
      });
      seq += 1;
    }
  }
  if (parsed.length === 0) return null;
  const weights = computeAutoWeights(parsed.length);
  return parsed.map((item, idx) => ({
    ...item,
    manualWeight: item.manualWeight > 0 ? item.manualWeight : (weights[idx] ?? 0),
  }));
}

function readInitialLanguesFromPayload(
  payload: Readonly<Record<string, unknown>> | undefined,
): LangueExigee[] | null {
  const list = readStringArrayField(payload, 'langues');
  if (list.length === 0) return null;
  return list.map((lang) => ({
    langue: lang.trim(),
    niveau: 'Courant',
    categorie: 'INDISPENSABLE',
  }));
}

function buildCriteriaFromDepartment(dept: DepartmentDetailRead | undefined): EditableCriterion[] {
  if (!dept) {
    const fallbackWeights = computeAutoWeights(2);
    return [
      {
        clientId: 'default-0',
        libelle: 'Maîtrise du cœur de métier',
        competence_id: null,
        categorie: 'INDISPENSABLE',
        mode_verification: 'entretien',
        description: null,
        manualWeight: fallbackWeights[0] ?? 66.67,
      },
      {
        clientId: 'default-1',
        libelle: 'Outils internes & reporting',
        competence_id: null,
        categorie: 'FORMABLE',
        mode_verification: 'cv',
        description: null,
        manualWeight: fallbackWeights[1] ?? 33.33,
      },
    ];
  }

  const catalog = dept.criteria_catalog;
  if (catalog.length > 0) {
    const weights = computeAutoWeights(catalog.length);
    return catalog.map((item, idx) => ({
      clientId: `dept-${String(dept.id)}-cat-${String(item.id)}`,
      libelle: item.libelle,
      competence_id: null,
      categorie: item.categorie_defaut,
      mode_verification: idx === 0 ? 'entretien' : 'cv',
      description: item.description,
      manualWeight: weights[idx] ?? 0,
    }));
  }

  const fallbackFromJson: EditableCriterion[] = [];
  for (let idx = 0; idx < dept.criteres_defaut.length; idx += 1) {
    const raw = dept.criteres_defaut[idx];
    const libelle = typeof raw?.libelle === 'string' ? raw.libelle.trim() : '';
    if (!libelle) continue;
    const categorie: CritereCategorie =
      raw?.categorie === 'FORMABLE' ? 'FORMABLE' : 'INDISPENSABLE';
    fallbackFromJson.push({
      clientId: `dept-${String(dept.id)}-def-${String(idx)}`,
      libelle,
      competence_id: null,
      categorie,
      mode_verification: 'entretien',
      description: typeof raw?.description === 'string' ? raw.description : null,
      manualWeight: 0,
    });
  }
  if (fallbackFromJson.length > 0) {
    const weights = computeAutoWeights(fallbackFromJson.length);
    return fallbackFromJson.map((item, idx) => ({
      ...item,
      manualWeight: weights[idx] ?? 0,
    }));
  }

  return buildCriteriaFromDepartment(undefined);
}

export function ManagerDemandeDrawer({ initialPayload }: ManagerDemandeDrawerProps) {
  const { user } = useAuth();
  const departmentsQuery = useDepartments();
  const createMutation = useCreateDemande();

  const initialLieux = readLieuxPayload(
    initialPayload,
    readNumberPayload(initialPayload, 'nb_postes', 1),
  );
  const initialLieuxSum = initialLieux.reduce((acc, item) => acc + item.nb_postes, 0);
  const initialNbPostes = Math.max(
    1,
    readNumberPayload(initialPayload, 'nb_postes', initialLieuxSum),
  );
  const payloadDeptId = readNumberPayload(initialPayload, 'department_id', 0);

  const [selectedDepartmentId, setSelectedDepartmentId] = useState<number | null>(
    payloadDeptId > 0 ? payloadDeptId : (user?.department_id ?? null),
  );

  const resolvedDepartmentId = selectedDepartmentId ?? departmentsQuery.data?.items[0]?.id ?? null;

  const departmentDetailQuery = useDepartmentDetail(resolvedDepartmentId);

  const [intitule, setIntitule] = useState(() => readStringPayload(initialPayload, 'intitule'));
  const [cause, setCause] = useState<DemandeCause>(() => readCausePayload(initialPayload));
  const [posteRemplace, setPosteRemplace] = useState(() =>
    readStringPayload(initialPayload, 'poste_remplace'),
  );
  const [justification, setJustification] = useState(() =>
    readStringPayload(initialPayload, 'justification'),
  );
  const [missions, setMissions] = useState(() => readMissionsPayload(initialPayload));
  const [responsabilites, setResponsabilites] = useState(() =>
    readStringPayload(initialPayload, 'responsabilites'),
  );
  const [nbPostes, setNbPostes] = useState<number>(initialNbPostes);
  const [lieux, setLieux] = useState<LieuRepartition[]>(() => initialLieux);
  const [experienceMinMois, setExperienceMinMois] = useState<number>(() =>
    Math.max(0, readNumberPayload(initialPayload, 'experience_min_mois', 12)),
  );
  const [typeContrat, setTypeContrat] = useState(() =>
    readStringPayload(initialPayload, 'type_contrat', 'CDI'),
  );
  const [dateSouhaitee, setDateSouhaitee] = useState(() =>
    readStringPayload(initialPayload, 'date_souhaitee'),
  );
  const [languesOverride, setLanguesOverride] = useState<LangueExigee[] | null>(() =>
    readInitialLanguesFromPayload(initialPayload),
  );
  const [weightMode, setWeightMode] = useState<'auto' | 'manual'>('auto');
  const [criteriaOverride, setCriteriaOverride] = useState<EditableCriterion[] | null>(() =>
    readInitialCriteriaFromPayload(initialPayload),
  );
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [submitMode, setSubmitMode] = useState<'draft' | 'submit'>('submit');

  const defaultDepartmentCriteria = useMemo(
    () => buildCriteriaFromDepartment(departmentDetailQuery.data),
    [departmentDetailQuery.data],
  );
  const activeCriteria = criteriaOverride ?? defaultDepartmentCriteria;

  const defaultDepartmentLangues = useMemo<LangueExigee[]>(() => {
    const raw = departmentDetailQuery.data?.langues_defaut ?? ['Français'];
    return raw.map((lang) => ({ langue: lang, niveau: 'Courant', categorie: 'INDISPENSABLE' }));
  }, [departmentDetailQuery.data]);
  const activeLangues = languesOverride ?? defaultDepartmentLangues;

  const lieuxTotal = lieux.reduce((acc, item) => acc + item.nb_postes, 0);
  const lieuxBalanced = lieuxTotal === nbPostes;
  const justificationLen = justification.trim().length;
  const indispensableCount = activeCriteria.filter((c) => c.categorie === 'INDISPENSABLE').length;

  function handleDepartmentChange(nextId: number): void {
    setSelectedDepartmentId(nextId);
    // Recharge automatiquement le catalogue du nouveau département.
    setCriteriaOverride(null);
    setLanguesOverride(null);
    setWeightMode('auto');
    setFieldErrors((prev) => {
      const copy = { ...prev };
      delete copy.department_id;
      return copy;
    });
  }

  function handleAddLieu(): void {
    const remaining = Math.max(1, nbPostes - lieuxTotal);
    setLieux((prev) => [...prev, { wilaya: '', nb_postes: remaining }]);
  }

  function handleUpdateLieu(index: number, patch: Partial<LieuRepartition>): void {
    setLieux((prev) => prev.map((item, idx) => (idx === index ? { ...item, ...patch } : item)));
    setFieldErrors((prev) => {
      const copy = { ...prev };
      delete copy.lieux;
      return copy;
    });
  }

  function handleRemoveLieu(index: number): void {
    if (lieux.length <= 1) return;
    setLieux((prev) => prev.filter((_, idx) => idx !== index));
  }

  function handleAddLangue(): void {
    setLanguesOverride([
      ...activeLangues,
      { langue: 'Anglais', niveau: 'Professionnel', categorie: 'FORMABLE' },
    ]);
  }

  function handleUpdateLangue(index: number, patch: Partial<LangueExigee>): void {
    setLanguesOverride(
      activeLangues.map((item, idx) => (idx === index ? { ...item, ...patch } : item)),
    );
  }

  function handleRemoveLangue(index: number): void {
    setLanguesOverride(activeLangues.filter((_, idx) => idx !== index));
  }

  async function executeSave(soumettreImmediatement: boolean): Promise<void> {
    setSubmitError(null);
    setFieldErrors({});
    setSubmitMode(soumettreImmediatement ? 'submit' : 'draft');

    const candidateValues = {
      department_id: resolvedDepartmentId ?? 0,
      cause,
      poste_remplace: posteRemplace,
      justification,
      intitule,
      missions,
      responsabilites,
      nb_postes: nbPostes,
      lieux,
      experience_min_mois: experienceMinMois,
      langues: activeLangues,
      date_souhaitee: dateSouhaitee,
      type_contrat: typeContrat,
      weightMode,
      criteres: activeCriteria,
    };

    const parsed = demandeFormSchema.safeParse(candidateValues);
    if (!parsed.success) {
      const nextErrors: Record<string, string> = {};
      for (const issue of parsed.error.issues) {
        const key = String(issue.path[0] ?? 'form');
        if (!nextErrors[key]) {
          nextErrors[key] = issue.message;
        }
      }
      setFieldErrors(nextErrors);
      setSubmitError('Corrigez les champs signalés avant d’enregistrer la demande.');
      return;
    }

    const valid = parsed.data;
    try {
      const created = await createMutation.mutateAsync({
        department_id: valid.department_id,
        soumettre_immediatement: soumettreImmediatement,
        cause: valid.cause,
        poste_remplace: valid.cause === 'depart' ? valid.poste_remplace.trim() : null,
        justification: valid.justification.trim(),
        intitule: valid.intitule.trim(),
        missions: valid.missions.trim(),
        responsabilites: valid.responsabilites.trim(),
        nb_postes: valid.nb_postes,
        lieux: valid.lieux.map((item) => ({
          wilaya: item.wilaya.trim(),
          nb_postes: item.nb_postes,
        })),
        experience_min_mois: valid.experience_min_mois,
        langues: valid.langues,
        date_souhaitee: valid.date_souhaitee.trim().length > 0 ? valid.date_souhaitee.trim() : null,
        type_contrat: valid.type_contrat.trim().length > 0 ? valid.type_contrat.trim() : null,
        criteres: valid.criteres.map((crit, idx) => ({
          libelle: crit.libelle.trim(),
          competence_id: crit.competence_id,
          categorie: crit.categorie,
          rang: idx + 1,
          ...(valid.weightMode === 'manual' ? { poids: crit.manualWeight } : {}),
          mode_verification: crit.mode_verification,
          description: crit.description,
        })),
      });

      openPanel({
        id: `demande-${String(created.id)}`,
        kind: 'manager-demandes',
        title: 'Mes demandes',
        subtitle: `Demande #${String(created.id)} créée (v${String(created.version_courante)})`,
        payload: {
          demandeId: created.id,
          flashMessage: soumettreImmediatement
            ? `Demande « ${valid.intitule} » soumise à la DRH (v${String(created.version_courante)}).`
            : `Brouillon « ${valid.intitule} » enregistré (v${String(created.version_courante)}).`,
        },
      });
    } catch (err: unknown) {
      if (err instanceof ApiError) {
        setSubmitError(err.message);
      } else {
        setSubmitError('Erreur lors de la création de la demande.');
      }
    }
  }

  function handleFormSubmit(event: SyntheticEvent<HTMLFormElement>): void {
    event.preventDefault();
    void executeSave(true);
  }

  if (departmentsQuery.isPending) {
    return <LoadingState label="Chargement des départements et critères par défaut…" />;
  }

  const departments = departmentsQuery.data?.items ?? [];

  return (
    <form className="demande-form" onSubmit={handleFormSubmit} noValidate>
      {initialPayload && Object.keys(initialPayload).length > 0 ? (
        <div className="demande-alert demande-alert--info" role="status">
          {initialPayload.auto_submit === false
            ? 'Brouillon pré-rempli par l’assistant A1 (Grill-me) — non soumis automatiquement. Ajustez les missions, critères et poids puis soumettez à la DRH.'
            : 'Formulaire pré-rempli depuis le fil de conversation. Relisez les critères et validez avant envoi à la DRH.'}
        </div>
      ) : null}

      <div className="demande-form__section">
        <div className="form-grid-2">
          <label className="form-field">
            <span className="form-label">Département *</span>
            <select
              className="form-select"
              aria-label="Département"
              value={resolvedDepartmentId ?? ''}
              onChange={(event) => {
                const next = Number(event.target.value);
                if (Number.isInteger(next) && next > 0) {
                  handleDepartmentChange(next);
                }
              }}
              disabled={createMutation.isPending}
            >
              {departments.length === 0 ? (
                <option value="">Aucun département</option>
              ) : (
                departments.map((dept) => (
                  <option key={dept.id} value={dept.id}>
                    {dept.nom}
                  </option>
                ))
              )}
            </select>
            {fieldErrors.department_id ? (
              <span className="form-error">{fieldErrors.department_id}</span>
            ) : null}
          </label>

          <label className="form-field">
            <span className="form-label">Type de contrat</span>
            <select
              className="form-select"
              aria-label="Type de contrat"
              value={typeContrat}
              onChange={(event) => {
                setTypeContrat(event.target.value);
              }}
              disabled={createMutation.isPending}
            >
              <option value="CDI">CDI</option>
              <option value="CDD">CDD</option>
              <option value="Stage">Stage / PFE</option>
              <option value="Consultant">Mission / Consultant</option>
            </select>
          </label>
        </div>

        <label className="form-field">
          <span className="form-label">Intitulé du poste *</span>
          <input
            type="text"
            className="form-input"
            placeholder="Ex. Chargé de clientèle B2B, Analyste de données commerciales…"
            value={intitule}
            onChange={(event) => {
              setIntitule(event.target.value);
            }}
            disabled={createMutation.isPending}
          />
          {fieldErrors.intitule ? <span className="form-error">{fieldErrors.intitule}</span> : null}
        </label>

        <fieldset className="form-fieldset">
          <legend className="form-label">Cause du recrutement *</legend>
          <div className="cause-pills" role="group" aria-label="Cause du recrutement">
            {CAUSE_OPTIONS.map((option) => {
              const active = cause === option;
              return (
                <button
                  key={option}
                  type="button"
                  className={`choice-pill${active ? ' choice-pill--active' : ''}`}
                  aria-pressed={active}
                  onClick={() => {
                    setCause(option);
                  }}
                  disabled={createMutation.isPending}
                >
                  {CAUSE_LABELS[option]}
                </button>
              );
            })}
          </div>
        </fieldset>

        {cause === 'depart' ? (
          <label className="form-field">
            <span className="form-label">Poste remplacé *</span>
            <input
              type="text"
              className="form-input"
              placeholder="Indiquez le poste remplacé (obligatoire en cas de départ)"
              value={posteRemplace}
              onChange={(event) => {
                setPosteRemplace(event.target.value);
              }}
              disabled={createMutation.isPending}
            />
            {fieldErrors.poste_remplace ? (
              <span className="form-error">{fieldErrors.poste_remplace}</span>
            ) : (
              <span className="form-hint">
                Champ obligatoire lorsqu’il s’agit d’un remplacement de départ.
              </span>
            )}
          </label>
        ) : null}

        <label className="form-field">
          <span className="form-label-row">
            <span className="form-label">Justification du besoin *</span>
            <span className={`form-counter${justificationLen >= 30 ? ' form-counter--ok' : ''}`}>
              {justificationLen} / 30 car. min
            </span>
          </span>
          <textarea
            className="form-textarea"
            rows={3}
            placeholder="Expliquez l’impact opérationnel, la hausse d’activité ou l’urgence du poste (30 caractères minimum)…"
            value={justification}
            onChange={(event) => {
              setJustification(event.target.value);
            }}
            disabled={createMutation.isPending}
          />
          {fieldErrors.justification ? (
            <span className="form-error">{fieldErrors.justification}</span>
          ) : null}
        </label>

        <div className="form-grid-2">
          <label className="form-field">
            <span className="form-label">Missions principales *</span>
            <textarea
              className="form-textarea"
              rows={3}
              placeholder="Principales missions attendues au quotidien…"
              value={missions}
              onChange={(event) => {
                setMissions(event.target.value);
              }}
              disabled={createMutation.isPending}
            />
            {fieldErrors.missions ? (
              <span className="form-error">{fieldErrors.missions}</span>
            ) : null}
          </label>

          <label className="form-field">
            <span className="form-label">Responsabilités clés *</span>
            <textarea
              className="form-textarea"
              rows={3}
              placeholder="Périmètre, objectifs, autonomie attendue…"
              value={responsabilites}
              onChange={(event) => {
                setResponsabilites(event.target.value);
              }}
              disabled={createMutation.isPending}
            />
            {fieldErrors.responsabilites ? (
              <span className="form-error">{fieldErrors.responsabilites}</span>
            ) : null}
          </label>
        </div>
      </div>

      <div className="demande-form__section">
        <div className="form-grid-3">
          <label className="form-field">
            <span className="form-label">Nombre de postes *</span>
            <input
              type="number"
              className="form-input"
              aria-label="Nombre total de postes"
              min={1}
              max={500}
              value={nbPostes}
              onChange={(event) => {
                setNbPostes(Math.max(1, Number(event.target.value) || 1));
              }}
              disabled={createMutation.isPending}
            />
          </label>

          <label className="form-field">
            <span className="form-label">Expérience min. (mois)</span>
            <input
              type="number"
              className="form-input"
              aria-label="Expérience minimale en mois"
              min={0}
              max={600}
              value={experienceMinMois}
              onChange={(event) => {
                setExperienceMinMois(Math.max(0, Number(event.target.value) || 0));
              }}
              disabled={createMutation.isPending}
            />
          </label>

          <label className="form-field">
            <span className="form-label">Date souhaitée</span>
            <input
              type="date"
              className="form-input"
              aria-label="Date souhaitée d’entrée"
              value={dateSouhaitee}
              onChange={(event) => {
                setDateSouhaitee(event.target.value);
              }}
              disabled={createMutation.isPending}
            />
          </label>
        </div>

        <div className="form-field">
          <div className="form-label-row">
            <span className="form-label">Répartition multi-lieux *</span>
            <span
              className={`form-counter${lieuxBalanced ? ' form-counter--ok' : ' form-counter--warn'}`}
            >
              Répartis : {lieuxTotal} / {nbPostes} poste{nbPostes > 1 ? 's' : ''}
            </span>
          </div>
          <div className="lieux-list">
            {lieux.map((lieu, idx) => (
              <div key={`lieu-${String(idx)}`} className="lieux-list__row">
                <input
                  type="text"
                  className="form-input"
                  aria-label={`Lieu ${String(idx + 1)}`}
                  placeholder="Wilaya / site (ex. Oran, Tlemcen, Alger)"
                  value={lieu.wilaya}
                  onChange={(event) => {
                    handleUpdateLieu(idx, { wilaya: event.target.value });
                  }}
                  disabled={createMutation.isPending}
                />
                <input
                  type="number"
                  className="form-input lieux-list__count"
                  aria-label={`Postes pour le lieu ${String(idx + 1)}`}
                  min={1}
                  max={500}
                  value={lieu.nb_postes}
                  onChange={(event) => {
                    handleUpdateLieu(idx, {
                      nb_postes: Math.max(1, Number(event.target.value) || 1),
                    });
                  }}
                  disabled={createMutation.isPending}
                />
                <button
                  type="button"
                  className="criteria-remove-btn"
                  aria-label={`Retirer le lieu ${String(idx + 1)}`}
                  disabled={createMutation.isPending || lieux.length <= 1}
                  onClick={() => {
                    handleRemoveLieu(idx);
                  }}
                >
                  ×
                </button>
              </div>
            ))}
          </div>
          <button
            type="button"
            className="btn-inline-link"
            onClick={handleAddLieu}
            disabled={createMutation.isPending}
          >
            + Ajouter un lieu (ex. Tlemcen)
          </button>
          {fieldErrors.lieux ? <span className="form-error">{fieldErrors.lieux}</span> : null}
        </div>

        <div className="form-field">
          <div className="form-label-row">
            <span className="form-label">Langues exigées</span>
            <button
              type="button"
              className="btn-inline-link"
              onClick={handleAddLangue}
              disabled={createMutation.isPending}
            >
              + Ajouter une langue
            </button>
          </div>
          <div className="langues-list">
            {activeLangues.map((item, idx) => (
              <div key={`lang-${String(idx)}`} className="langues-list__row">
                <input
                  type="text"
                  className="form-input"
                  aria-label={`Langue ${String(idx + 1)}`}
                  value={item.langue}
                  onChange={(event) => {
                    handleUpdateLangue(idx, { langue: event.target.value });
                  }}
                  disabled={createMutation.isPending}
                />
                <input
                  type="text"
                  className="form-input"
                  aria-label={`Niveau langue ${String(idx + 1)}`}
                  value={item.niveau}
                  onChange={(event) => {
                    handleUpdateLangue(idx, { niveau: event.target.value });
                  }}
                  disabled={createMutation.isPending}
                />
                <button
                  type="button"
                  className="criteria-remove-btn"
                  aria-label={`Retirer langue ${String(idx + 1)}`}
                  onClick={() => {
                    handleRemoveLangue(idx);
                  }}
                  disabled={createMutation.isPending}
                >
                  ×
                </button>
              </div>
            ))}
          </div>
        </div>
      </div>

      <div className="demande-form__section">
        <div className="demande-form__catalog-bar">
          <span className="form-hint">
            Catalogue département :{' '}
            <strong>{departmentDetailQuery.data?.nom ?? 'Chargement…'}</strong>
          </span>
          {criteriaOverride !== null ? (
            <button
              type="button"
              className="btn-inline-link"
              onClick={() => {
                setCriteriaOverride(null);
                setWeightMode('auto');
              }}
              disabled={createMutation.isPending}
            >
              Recharger le catalogue par défaut
            </button>
          ) : null}
        </div>

        <CriteriaOrderer
          criteria={activeCriteria}
          weightMode={weightMode}
          onChangeCriteria={(next) => {
            setCriteriaOverride(next);
            setFieldErrors((prev) => {
              const copy = { ...prev };
              delete copy.criteres;
              return copy;
            });
          }}
          onChangeWeightMode={setWeightMode}
          error={fieldErrors.criteres}
          disabled={createMutation.isPending}
        />
      </div>

      {submitError ? (
        <div className="demande-alert demande-alert--danger" role="alert">
          {submitError}
        </div>
      ) : null}

      <div className="demande-form__footer">
        <button
          type="button"
          className="btn-secondary"
          disabled={createMutation.isPending || indispensableCount < 1}
          onClick={() => {
            void executeSave(false);
          }}
        >
          {createMutation.isPending && submitMode === 'draft'
            ? 'Enregistrement…'
            : 'Enregistrer en brouillon'}
        </button>
        <button
          type="submit"
          className="btn-primary"
          disabled={createMutation.isPending || indispensableCount < 1}
        >
          {createMutation.isPending && submitMode === 'submit'
            ? 'Soumission…'
            : 'Soumettre à la DRH'}
        </button>
      </div>
    </form>
  );
}
