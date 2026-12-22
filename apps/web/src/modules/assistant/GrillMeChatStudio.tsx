import { type KeyboardEvent, type SubmitEvent, useState } from 'react';

import { ManagerDemandeDrawer } from '@/modules/demandes';
import {
  AlertTriangleIcon,
  ArrowRightIcon,
  CheckCircleIcon,
  FileTextIcon,
  SendIcon,
  ShieldIcon,
  SparklesIcon,
} from '@/shared/ui/Icons';

import type { OpenPanelDirective, PanelParamValue } from './schemas';

const CAUSE_LABELS: Readonly<Record<string, string>> = {
  CREATION: 'Création de poste',
  creation_poste: 'Création de poste',
  REMPLACEMENT: 'Remplacement / départ',
  depart: 'Remplacement / départ',
  SURCROIT: 'Hausse d’activité',
  hausse_activite: 'Hausse d’activité',
};

function readStringList(value: PanelParamValue | undefined): string[] {
  if (!Array.isArray(value)) return [];
  return value.filter((item): item is string => typeof item === 'string' && item.trim().length > 0);
}

export interface GrillMeChatStudioProps {
  directive: OpenPanelDirective;
  isLocked?: boolean;
  isAnswered?: boolean;
  onSelectPrompt?: (prompt: string) => void;
}

/**
 * Studio interactif « Demande guidée (Grill-me) » rendu directement dans le chat Manager.
 * Combine saisie de texte libre + suggestions rapides contextuelles + challenges Nassim
 * + bascule inline vers le formulaire complet (`ManagerDemandeDrawer`) sans quitter le chat.
 */
export function GrillMeChatStudio({
  directive,
  isLocked = false,
  isAnswered = false,
  onSelectPrompt,
}: GrillMeChatStudioProps) {
  const params = directive.params;
  const isGrillMode = params.grill_mode === true;
  const isReady = params.grill_ready === true;

  const [activeTab, setActiveTab] = useState<'grill' | 'form'>(
    isGrillMode && !isReady ? 'grill' : 'form',
  );
  const [freeReply, setFreeReply] = useState('');
  const [localAnswered, setLocalAnswered] = useState(false);

  const isStepAnswered = isAnswered || localAnswered;
  const controlsDisabled = isLocked || isStepAnswered;

  const intitule =
    typeof params.intitule === 'string' && params.intitule.trim().length > 0
      ? params.intitule.trim()
      : 'Nouveau besoin de recrutement';
  const departmentName =
    typeof params.department_name === 'string' && params.department_name.trim().length > 0
      ? params.department_name.trim()
      : null;
  const causeRaw = typeof params.cause === 'string' ? params.cause : null;
  const causeLabel = causeRaw ? (CAUSE_LABELS[causeRaw] ?? causeRaw) : null;
  const nbPostes = typeof params.nb_postes === 'number' ? params.nb_postes : null;
  const lieux = readStringList(params.lieux);
  const missions = readStringList(params.missions);
  const indispensables = readStringList(params.criteres_indispensables);
  const importants = readStringList(params.criteres_importants);
  const formables = readStringList(params.criteres_formables);
  const langues = readStringList(params.langues);

  const grillTurn = typeof params.grill_turn === 'number' ? params.grill_turn : 1;
  const completionPct =
    typeof params.grill_completion_pct === 'number'
      ? Math.max(0, Math.min(100, params.grill_completion_pct))
      : isReady
        ? 100
        : 45;
  const missingKeys = new Set(readStringList(params.grill_missing));
  const alertes = readStringList(params.grill_alertes);
  const questions = readStringList(params.grill_questions);
  const quickChoices = readStringList(params.grill_quick_choices);

  const activeQuestion = questions[0] ?? alertes[0] ?? null;
  const remainingQuestions = questions.slice(1);

  const pillars = [
    {
      key: 'intitule',
      label: 'Poste',
      done: !missingKeys.has('intitule') && Boolean(params.intitule),
    },
    { key: 'cause', label: 'Motif', done: !missingKeys.has('cause') && causeLabel !== null },
    {
      key: 'nb_postes',
      label: 'Effectif',
      done: !missingKeys.has('nb_postes') && nbPostes !== null,
    },
    {
      key: 'postes_par_lieu',
      label: 'Lieux',
      done: !missingKeys.has('postes_par_lieu') && lieux.length > 0,
    },
    {
      key: 'missions',
      label: 'Missions',
      done: !missingKeys.has('missions') && missions.length > 0,
    },
    {
      key: 'criteres_indispensables',
      label: 'Critères',
      done: !missingKeys.has('criteres_indispensables') && indispensables.length > 0,
    },
  ];

  const completedCount = pillars.filter((p) => p.done).length;

  function submitFreeReply() {
    const cleaned = freeReply.trim();
    if (!cleaned || !onSelectPrompt || controlsDisabled) return;
    setLocalAnswered(true);
    onSelectPrompt(cleaned);
    setFreeReply('');
  }

  function handleFreeFormSubmit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    submitFreeReply();
  }

  function handleFreeKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      submitFreeReply();
    }
  }

  return (
    <div className="grill-studio" data-grill-turn={String(grillTurn)}>
      <div className="grill-studio__topbar">
        <div className="grill-studio__meta">
          <span className="grill-studio__pill-badge">
            <SparklesIcon size={12} />
            <span>Demande guidée · Étape {grillTurn}</span>
          </span>
          {departmentName ? <span className="drh-chip">{departmentName}</span> : null}
          <span className={`grill-studio__status-pill${isReady ? ' is-ready' : ''}`}>
            {isReady
              ? 'Prêt pour soumission DRH'
              : `${String(completedCount)}/6 piliers · ${String(completionPct)}%`}
          </span>
        </div>

        <div
          className="grill-studio__tabs"
          role="tablist"
          aria-label="Mode de saisie de la demande"
        >
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'grill'}
            className={`grill-studio__tab${activeTab === 'grill' ? ' is-active' : ''}`}
            onClick={() => {
              setActiveTab('grill');
            }}
          >
            <SparklesIcon size={13} />
            <span>Demande guidée</span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'form'}
            className={`grill-studio__tab${activeTab === 'form' ? ' is-active' : ''}`}
            disabled={isStepAnswered && isGrillMode}
            onClick={() => {
              if (isStepAnswered && isGrillMode) return;
              setActiveTab('form');
            }}
          >
            <FileTextIcon size={13} />
            <span>Formulaire & Soumission</span>
          </button>
        </div>
      </div>

      <div className="grill-studio__progress" aria-label={`Avancement ${String(completionPct)}%`}>
        <div
          className="grill-studio__progress-bar"
          style={{ width: `${String(completionPct)}%` }}
        />
      </div>

      <ul className="grill-studio__pillars" aria-label="Piliers de la demande">
        {pillars.map((pillar) => (
          <li key={pillar.key} className={`grill-studio__pillar${pillar.done ? ' is-done' : ''}`}>
            <CheckCircleIcon size={12} />
            <span>{pillar.label}</span>
          </li>
        ))}
      </ul>

      {activeTab === 'grill' ? (
        <div className="grill-studio__content">
          {activeQuestion ? (
            <div className="grill-studio__focus-card">
              <p className="grill-studio__section-label">Question en cours</p>
              <p className="grill-studio__focus-question">{activeQuestion}</p>

              {isStepAnswered ? (
                <p className="grill-studio__answered-note" role="status">
                  <CheckCircleIcon size={13} />
                  <span>
                    Réponse enregistrée — cette étape est verrouillée. Poursuivez dans le message le
                    plus récent ci-dessous.
                  </span>
                </p>
              ) : null}

              {onSelectPrompt && !isStepAnswered ? (
                <form className="grill-studio__free-form" onSubmit={handleFreeFormSubmit}>
                  <label className="sr-only" htmlFor={`grill-free-input-${String(grillTurn)}`}>
                    Votre réponse libre pour la demande guidée
                  </label>
                  <textarea
                    id={`grill-free-input-${String(grillTurn)}`}
                    className="grill-studio__textarea"
                    rows={2}
                    placeholder="Saisissez votre réponse libre ici (ex. Création de 2 postes à Oran, intitulé exact, missions ou critères)…"
                    value={freeReply}
                    disabled={controlsDisabled}
                    onChange={(event) => {
                      setFreeReply(event.target.value);
                    }}
                    onKeyDown={handleFreeKeyDown}
                  />
                  <div className="grill-studio__free-actions">
                    <span className="grill-studio__hint">
                      Entrée pour envoyer · Maj+Entrée pour nouvelle ligne
                    </span>
                    <button
                      type="submit"
                      className="btn btn--primary btn--sm"
                      disabled={controlsDisabled || !freeReply.trim()}
                    >
                      <SendIcon size={13} />
                      <span>Envoyer ma réponse</span>
                    </button>
                  </div>
                </form>
              ) : null}

              {quickChoices.length > 0 && onSelectPrompt ? (
                <div className="grill-studio__choices" aria-label="Suggestions rapides">
                  <p className="grill-studio__section-label">Ou choisir une réponse rapide</p>
                  <div className="grill-studio__choices-row">
                    {quickChoices.map((choice) => (
                      <button
                        key={choice}
                        type="button"
                        className="grill-studio__choice-btn"
                        disabled={controlsDisabled}
                        onClick={() => {
                          if (controlsDisabled) return;
                          setLocalAnswered(true);
                          onSelectPrompt(choice);
                        }}
                      >
                        <span>{choice}</span>
                        <ArrowRightIcon size={12} />
                      </button>
                    ))}
                  </div>
                </div>
              ) : null}
            </div>
          ) : null}

          {alertes.length > 0 ? (
            <div className="grill-studio__challenges" role="status">
              <div className="grill-studio__section-head">
                <AlertTriangleIcon size={14} />
                <strong>Points de vigilance détectés avant validation DRH</strong>
              </div>
              <ul className="grill-studio__list">
                {alertes.map((alerte, idx) => (
                  <li key={`grill-alerte-${String(idx)}`}>{alerte}</li>
                ))}
              </ul>
            </div>
          ) : null}

          {remainingQuestions.length > 0 ? (
            <div className="grill-studio__questions">
              <p className="grill-studio__section-label">Prochains points à aborder</p>
              <ul className="grill-studio__list">
                {remainingQuestions.map((q, idx) => (
                  <li key={`grill-q-${String(idx)}`}>{q}</li>
                ))}
              </ul>
            </div>
          ) : null}

          <div className="grill-studio__draft-card">
            <div className="grill-studio__draft-head">
              <h4 className="grill-studio__draft-title">{intitule}</h4>
              <div className="ai-chip-row">
                {causeLabel ? <span className="ai-chip">{causeLabel}</span> : null}
                {nbPostes !== null ? (
                  <span className="ai-chip">
                    {nbPostes} {nbPostes > 1 ? 'postes' : 'poste'}
                  </span>
                ) : null}
                {lieux.map((lieu) => (
                  <span key={lieu} className="ai-chip">
                    {lieu.replace(':', ' · ')}
                  </span>
                ))}
                {langues.map((lang) => (
                  <span key={lang} className="ai-chip">
                    {lang}
                  </span>
                ))}
              </div>
            </div>

            {missions.length > 0 ? (
              <div className="grill-studio__draft-block">
                <p className="grill-studio__section-label">Missions identifiées</p>
                <ul className="grill-studio__list">
                  {missions.map((mission, idx) => (
                    <li key={`grill-m-${String(idx)}`}>{mission}</li>
                  ))}
                </ul>
              </div>
            ) : null}

            {indispensables.length > 0 || importants.length > 0 || formables.length > 0 ? (
              <div className="ai-p1__criteria-grid">
                {indispensables.length > 0 ? (
                  <div className="ai-p1__criteria-col">
                    <span className="ai-chip ai-chip--info">
                      INDISPENSABLE ({indispensables.length})
                    </span>
                    <ul className="ai-p1__criteria-list">
                      {indispensables.map((item) => (
                        <li key={`g-ind-${item}`}>{item}</li>
                      ))}
                    </ul>
                  </div>
                ) : null}
                {importants.length > 0 ? (
                  <div className="ai-p1__criteria-col">
                    <span className="ai-chip ai-chip--warning">
                      IMPORTANT ({importants.length})
                    </span>
                    <ul className="ai-p1__criteria-list">
                      {importants.map((item) => (
                        <li key={`g-imp-${item}`}>{item}</li>
                      ))}
                    </ul>
                  </div>
                ) : null}
                {formables.length > 0 ? (
                  <div className="ai-p1__criteria-col">
                    <span className="ai-chip ai-chip--success">FORMABLE ({formables.length})</span>
                    <ul className="ai-p1__criteria-list">
                      {formables.map((item) => (
                        <li key={`g-form-${item}`}>{item}</li>
                      ))}
                    </ul>
                  </div>
                ) : null}
              </div>
            ) : null}
          </div>

          <footer className="grill-studio__footer">
            <span className="grill-studio__guard">
              <ShieldIcon size={12} />
              <span>Aucune soumission automatique — validation humaine requise</span>
            </span>
            <button
              type="button"
              className="btn btn--primary btn--sm"
              disabled={isStepAnswered}
              onClick={() => {
                if (isStepAnswered) return;
                setActiveTab('form');
              }}
            >
              <span>Finaliser dans le formulaire & soumettre</span>
              <ArrowRightIcon size={13} />
            </button>
          </footer>
        </div>
      ) : (
        <div className="grill-studio__form-wrap">
          <ManagerDemandeDrawer
            initialPayload={{
              ...params,
              auto_submit: false,
              source: 'A1',
            }}
          />
        </div>
      )}
    </div>
  );
}
