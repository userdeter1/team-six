import type { UserRole } from '@/modules/auth';
import {
  ArrowRightIcon,
  FilePlusIcon,
  PanelRightIcon,
  ShieldIcon,
  SparklesIcon,
} from '@/shared/ui/Icons';

import { openPanelFromDirective } from '../panelBridge';
import type { OpenPanelDirective, PanelParamValue } from '../schemas';

const A1_CAUSE_LABELS: Readonly<Record<string, string>> = {
  CREATION: 'Création de poste',
  creation_poste: 'Création de poste',
  REMPLACEMENT: 'Remplacement / départ',
  depart: 'Remplacement / départ',
  SURCROIT: 'Surcroît d’activité',
  hausse_activite: 'Surcroît d’activité',
};

function readStringList(value: PanelParamValue | undefined): string[] {
  if (!Array.isArray(value)) return [];
  return value.filter((item): item is string => typeof item === 'string' && item.trim().length > 0);
}

export interface A1GrillMeCardProps {
  directive: OpenPanelDirective;
  userRole: UserRole;
}

/**
 * Carte bonus P1.1 (A1 — Grill-me Manager) couplée à `ManagerDemandeDrawer` & `CriteriaOrderer`.
 * Affiche le brouillon extrait (`intitule`, missions, critères INDISPENSABLE/IMPORTANT/FORMABLE,
 * lieux, langues) avec garantie « zéro soumission automatique ».
 */
export function A1GrillMeCard({ directive, userRole }: A1GrillMeCardProps) {
  const params = directive.params;
  const intitule =
    typeof params.intitule === 'string' && params.intitule.trim().length > 0
      ? params.intitule.trim()
      : (directive.title ?? 'Nouveau besoin de recrutement');
  const causeRaw = typeof params.cause === 'string' ? params.cause : null;
  const causeLabel = causeRaw ? (A1_CAUSE_LABELS[causeRaw] ?? causeRaw) : null;
  const nbPostes = typeof params.nb_postes === 'number' ? params.nb_postes : null;
  const lieux = readStringList(params.lieux);
  const missions = readStringList(params.missions);
  const indispensables = readStringList(params.criteres_indispensables);
  const importants = readStringList(params.criteres_importants);
  const formables = readStringList(params.criteres_formables);
  const langues = readStringList(params.langues);

  const hasStructuredDraft =
    missions.length > 0 ||
    indispensables.length > 0 ||
    importants.length > 0 ||
    formables.length > 0 ||
    lieux.length > 0;

  return (
    <section className="ai-card ai-card--p1-a1" aria-label={`Brouillon A1 Grill-me : ${intitule}`}>
      <header className="ai-card__header">
        <div className="ai-card__title-group">
          <span className="ai-card__icon" aria-hidden="true">
            <SparklesIcon size={15} />
          </span>
          <div>
            <p className="ai-card__eyebrow">
              <span>Grill-me Manager (A1)</span>
              {causeLabel ? <span>· {causeLabel}</span> : null}
              {nbPostes !== null ? (
                <span>
                  · {nbPostes} {nbPostes > 1 ? 'postes' : 'poste'}
                </span>
              ) : null}
            </p>
            <h3 className="ai-card__title">{intitule}</h3>
          </div>
        </div>
        <span className="ai-chip ai-chip--info">
          <ShieldIcon size={11} />
          <span>Non soumis automatiquement</span>
        </span>
      </header>

      {lieux.length > 0 ? (
        <div className="ai-p1__section">
          <p className="ai-approval__label">Répartition par lieu</p>
          <div className="ai-chip-row">
            {lieux.map((lieu) => (
              <span key={lieu} className="ai-chip">
                {lieu.replace(':', ' · ')}
              </span>
            ))}
          </div>
        </div>
      ) : null}

      {missions.length > 0 ? (
        <div className="ai-p1__section">
          <p className="ai-approval__label">Missions proposées</p>
          <ul className="ai-approval__effects">
            {missions.map((mission, idx) => (
              <li key={`a1-mission-${String(idx)}`}>{mission}</li>
            ))}
          </ul>
        </div>
      ) : null}

      {indispensables.length > 0 || importants.length > 0 || formables.length > 0 ? (
        <div className="ai-p1__criteria-grid">
          {indispensables.length > 0 ? (
            <div className="ai-p1__criteria-col">
              <span className="ai-chip ai-chip--info">INDISPENSABLE ({indispensables.length})</span>
              <ul className="ai-p1__criteria-list">
                {indispensables.map((item) => (
                  <li key={`indisp-${item}`}>{item}</li>
                ))}
              </ul>
            </div>
          ) : null}

          {importants.length > 0 ? (
            <div className="ai-p1__criteria-col">
              <span className="ai-chip ai-chip--warning">IMPORTANT ({importants.length})</span>
              <ul className="ai-p1__criteria-list">
                {importants.map((item) => (
                  <li key={`imp-${item}`}>{item}</li>
                ))}
              </ul>
            </div>
          ) : null}

          {formables.length > 0 ? (
            <div className="ai-p1__criteria-col">
              <span className="ai-chip ai-chip--success">FORMABLE ({formables.length})</span>
              <ul className="ai-p1__criteria-list">
                {formables.map((item) => (
                  <li key={`form-${item}`}>{item}</li>
                ))}
              </ul>
            </div>
          ) : null}
        </div>
      ) : null}

      {langues.length > 0 ? (
        <div className="ai-chip-row" aria-label="Langues proposées">
          {langues.map((lang) => (
            <span key={lang} className="ai-chip">
              Langue · {lang}
            </span>
          ))}
        </div>
      ) : null}

      {!hasStructuredDraft ? (
        <p className="ai-card__summary">
          Ouvrez le tiroir Demande pour compléter les critères pondérés et soumettre votre besoin à
          la DRH.
        </p>
      ) : null}

      <footer className="ai-card__footer">
        <button
          type="button"
          className="btn btn--primary btn--sm"
          onClick={() => {
            openPanelFromDirective(directive, userRole, { auto_submit: false, source: 'A1' });
          }}
        >
          <FilePlusIcon size={14} />
          <span>Ajuster et soumettre dans le tiroir Demande</span>
          <PanelRightIcon size={13} />
          <ArrowRightIcon size={13} />
        </button>
      </footer>
    </section>
  );
}
