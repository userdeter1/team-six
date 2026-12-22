import { type DragEvent, useState } from 'react';

import {
  type CritereCategorie,
  type EditableCriterion,
  MODE_VERIFICATION_LABELS,
  type ModeVerification,
  computeAutoWeights,
  computeWeightsTotal,
  formatWeightPercent,
} from './schemas';

const MODE_OPTIONS: readonly ModeVerification[] = ['cv', 'entretien', 'test', 'mise_en_situation'];

export interface CriteriaOrdererProps {
  criteria: readonly EditableCriterion[];
  weightMode: 'auto' | 'manual';
  onChangeCriteria: (next: EditableCriterion[]) => void;
  onChangeWeightMode: (mode: 'auto' | 'manual') => void;
  error?: string | null;
  disabled?: boolean;
}

export function CriteriaOrderer({
  criteria,
  weightMode,
  onChangeCriteria,
  onChangeWeightMode,
  error,
  disabled = false,
}: CriteriaOrdererProps) {
  const [newLabel, setNewLabel] = useState('');
  const [newCategory, setNewCategory] = useState<CritereCategorie>('INDISPENSABLE');
  const [newMode, setNewMode] = useState<ModeVerification>('entretien');
  const [draggedIndex, setDraggedIndex] = useState<number | null>(null);
  const [dragOverIndex, setDragOverIndex] = useState<number | null>(null);

  const autoWeights = computeAutoWeights(criteria.length);
  const effectiveWeights =
    weightMode === 'auto' ? autoWeights : criteria.map((item) => item.manualWeight);
  const totalWeight = computeWeightsTotal(effectiveWeights);
  const indispensableCount = criteria.filter((item) => item.categorie === 'INDISPENSABLE').length;
  const isSumValid = Math.round(totalWeight * 100) === 10000;
  const hasIndispensable = indispensableCount >= 1;

  function reorder(fromIndex: number, toIndex: number): void {
    if (
      disabled ||
      fromIndex === toIndex ||
      fromIndex < 0 ||
      toIndex < 0 ||
      fromIndex >= criteria.length ||
      toIndex >= criteria.length
    ) {
      return;
    }
    const next = [...criteria];
    const [moved] = next.splice(fromIndex, 1);
    if (!moved) return;
    next.splice(toIndex, 0, moved);
    if (weightMode === 'auto') {
      const recalculated = computeAutoWeights(next.length);
      onChangeCriteria(
        next.map((item, idx) => ({
          ...item,
          manualWeight: recalculated[idx] ?? item.manualWeight,
        })),
      );
      return;
    }
    onChangeCriteria(next);
  }

  function toggleCategory(index: number): void {
    if (disabled) return;
    const next = criteria.map((item, idx) => {
      if (idx !== index) return item;
      const toggled: CritereCategorie =
        item.categorie === 'INDISPENSABLE' ? 'FORMABLE' : 'INDISPENSABLE';
      return { ...item, categorie: toggled };
    });
    onChangeCriteria(next);
  }

  function updateMode(index: number, mode: ModeVerification): void {
    if (disabled) return;
    onChangeCriteria(
      criteria.map((item, idx) => (idx === index ? { ...item, mode_verification: mode } : item)),
    );
  }

  function updateManualWeight(index: number, rawValue: string): void {
    if (disabled) return;
    const normalized = rawValue.replace(',', '.');
    const parsed = normalized === '' ? 0 : Number(normalized);
    if (!Number.isFinite(parsed) || parsed < 0 || parsed > 100) return;
    onChangeCriteria(
      criteria.map((item, idx) => (idx === index ? { ...item, manualWeight: parsed } : item)),
    );
  }

  function removeCriterion(index: number): void {
    if (disabled || criteria.length <= 1) return;
    const next = criteria.filter((_, idx) => idx !== index);
    const recalculated = computeAutoWeights(next.length);
    if (weightMode === 'auto') {
      onChangeCriteria(
        next.map((item, idx) => ({
          ...item,
          manualWeight: recalculated[idx] ?? item.manualWeight,
        })),
      );
      return;
    }
    onChangeCriteria(next);
  }

  function handleAddCriterion(): void {
    const trimmed = newLabel.trim();
    if (disabled || trimmed.length === 0) return;
    const nextList: EditableCriterion[] = [
      ...criteria,
      {
        clientId: `crit-${String(Date.now())}-${String(criteria.length)}`,
        libelle: trimmed,
        competence_id: null,
        categorie: newCategory,
        mode_verification: newMode,
        description: null,
        manualWeight: 0,
      },
    ];
    const recalculated = computeAutoWeights(nextList.length);
    if (weightMode === 'auto') {
      onChangeCriteria(
        nextList.map((item, idx) => ({
          ...item,
          manualWeight: recalculated[idx] ?? 0,
        })),
      );
    } else {
      onChangeCriteria(nextList);
    }
    setNewLabel('');
  }

  function handleSwitchWeightMode(nextMode: 'auto' | 'manual'): void {
    if (disabled || nextMode === weightMode) return;
    if (nextMode === 'manual') {
      const seeded = computeAutoWeights(criteria.length);
      onChangeCriteria(
        criteria.map((item, idx) => ({
          ...item,
          manualWeight: seeded[idx] ?? item.manualWeight,
        })),
      );
    }
    onChangeWeightMode(nextMode);
  }

  function handleRecalculateAutoToManual(): void {
    if (disabled) return;
    const recalculated = computeAutoWeights(criteria.length);
    onChangeCriteria(
      criteria.map((item, idx) => ({
        ...item,
        manualWeight: recalculated[idx] ?? 0,
      })),
    );
  }

  function handleDragStart(index: number, event: DragEvent<HTMLLIElement>): void {
    if (disabled) return;
    setDraggedIndex(index);
    event.dataTransfer.effectAllowed = 'move';
    event.dataTransfer.setData('text/plain', String(index));
  }

  function handleDragOver(index: number, event: DragEvent<HTMLLIElement>): void {
    if (disabled) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = 'move';
    if (dragOverIndex !== index) {
      setDragOverIndex(index);
    }
  }

  function handleDrop(targetIndex: number, event: DragEvent<HTMLLIElement>): void {
    event.preventDefault();
    const rawIndex = event.dataTransfer.getData('text/plain');
    const sourceIndex = draggedIndex ?? (rawIndex ? Number(rawIndex) : null);
    setDraggedIndex(null);
    setDragOverIndex(null);
    if (sourceIndex !== null && Number.isInteger(sourceIndex)) {
      reorder(sourceIndex, targetIndex);
    }
  }

  function handleDragEnd(): void {
    setDraggedIndex(null);
    setDragOverIndex(null);
  }

  return (
    <section className="criteria-orderer" aria-label="Ordonnanceur des critères pondérés">
      <div className="criteria-orderer__header">
        <div>
          <h3 className="criteria-orderer__title">Critères pondérés (ordre décroissant)</h3>
          <p className="criteria-orderer__hint">
            Classez par priorité via ↑/↓ ou glisser-déposer. En mode auto, le poids suit{' '}
            <code>(N + 1 - r)</code> normalisé à 100 %.
          </p>
        </div>
        <div
          className="segmented-control"
          role="group"
          aria-label="Mode de calcul des poids des critères"
        >
          <button
            type="button"
            className={`segmented-control__btn${weightMode === 'auto' ? ' segmented-control__btn--active' : ''}`}
            aria-pressed={weightMode === 'auto'}
            onClick={() => {
              handleSwitchWeightMode('auto');
            }}
            disabled={disabled}
          >
            Auto (rang)
          </button>
          <button
            type="button"
            className={`segmented-control__btn${weightMode === 'manual' ? ' segmented-control__btn--active' : ''}`}
            aria-pressed={weightMode === 'manual'}
            onClick={() => {
              handleSwitchWeightMode('manual');
            }}
            disabled={disabled}
          >
            Manuel
          </button>
        </div>
      </div>

      <div
        className={`criteria-orderer__summary${isSumValid && hasIndispensable ? ' criteria-orderer__summary--valid' : ' criteria-orderer__summary--invalid'}`}
        role="status"
        aria-live="polite"
      >
        <span>
          Total des poids :{' '}
          <strong data-testid="criteria-weight-total">{formatWeightPercent(totalWeight)}</strong>
          {!isSumValid ? ' (doit valoir exactement 100 %)' : ''}
        </span>
        <span>
          Indispensables : <strong>{indispensableCount}</strong> / {criteria.length}
        </span>
        {weightMode === 'manual' && !isSumValid ? (
          <button
            type="button"
            className="btn-inline-link"
            onClick={handleRecalculateAutoToManual}
            disabled={disabled}
          >
            Rééquilibrer à 100 %
          </button>
        ) : null}
      </div>

      {!hasIndispensable ? (
        <div className="demande-alert demande-alert--danger" role="alert">
          Au moins un critère doit être classé <strong>INDISPENSABLE</strong> pour soumettre la
          demande.
        </div>
      ) : null}

      {error ? (
        <div className="demande-alert demande-alert--danger" role="alert">
          {error}
        </div>
      ) : null}

      <ol className="criteria-orderer__list">
        {criteria.map((criterion, index) => {
          const weight = effectiveWeights[index] ?? 0;
          const isIndispensable = criterion.categorie === 'INDISPENSABLE';
          const isDropTarget = dragOverIndex === index && draggedIndex !== index;

          return (
            <li
              key={criterion.clientId}
              className={`criteria-row${isDropTarget ? ' criteria-row--drop-target' : ''}`}
              draggable={!disabled}
              onDragStart={(event) => {
                handleDragStart(index, event);
              }}
              onDragOver={(event) => {
                handleDragOver(index, event);
              }}
              onDrop={(event) => {
                handleDrop(index, event);
              }}
              onDragEnd={handleDragEnd}
            >
              <div className="criteria-row__top">
                <span
                  className="criteria-row__rank"
                  title="Glisser-déposer pour changer l’ordre"
                  aria-label={`Rang ${String(index + 1)}`}
                >
                  #{index + 1}
                </span>

                <span className="criteria-row__label">{criterion.libelle}</span>

                <button
                  type="button"
                  className={`criteria-pill criteria-pill--${isIndispensable ? 'indispensable' : 'formable'}`}
                  aria-pressed={isIndispensable}
                  aria-label={`Basculer la catégorie de ${criterion.libelle} (actuellement ${criterion.categorie})`}
                  onClick={() => {
                    toggleCategory(index);
                  }}
                  disabled={disabled}
                >
                  {isIndispensable ? 'INDISPENSABLE' : 'FORMABLE'}
                </button>

                {weightMode === 'manual' ? (
                  <label className="criteria-row__weight-input-wrap">
                    <span className="sr-only">Poids en % pour {criterion.libelle}</span>
                    <input
                      type="number"
                      className="criteria-row__weight-input"
                      aria-label={`Poids de ${criterion.libelle}`}
                      min={0.01}
                      max={100}
                      step={0.5}
                      value={criterion.manualWeight}
                      onChange={(event) => {
                        updateManualWeight(index, event.target.value);
                      }}
                      disabled={disabled}
                    />
                    <span aria-hidden="true">%</span>
                  </label>
                ) : (
                  <strong
                    className="criteria-row__weight-value"
                    data-testid={`criteria-weight-${String(index)}`}
                  >
                    {formatWeightPercent(weight)}
                  </strong>
                )}
              </div>

              <div className="criteria-row__bottom">
                <label className="criteria-row__mode">
                  <span className="criteria-row__mode-label">Vérifié par</span>
                  <select
                    className="form-select form-select--compact"
                    aria-label={`Mode de vérification pour ${criterion.libelle}`}
                    value={criterion.mode_verification}
                    onChange={(event) => {
                      updateMode(index, event.target.value as ModeVerification);
                    }}
                    disabled={disabled}
                  >
                    {MODE_OPTIONS.map((mode) => (
                      <option key={mode} value={mode}>
                        {MODE_VERIFICATION_LABELS[mode]}
                      </option>
                    ))}
                  </select>
                </label>

                <div className="criteria-row__actions">
                  <button
                    type="button"
                    className="criteria-move-btn"
                    aria-label={`Monter ${criterion.libelle}`}
                    disabled={disabled || index === 0}
                    onClick={() => {
                      reorder(index, index - 1);
                    }}
                  >
                    ↑
                  </button>
                  <button
                    type="button"
                    className="criteria-move-btn"
                    aria-label={`Descendre ${criterion.libelle}`}
                    disabled={disabled || index === criteria.length - 1}
                    onClick={() => {
                      reorder(index, index + 1);
                    }}
                  >
                    ↓
                  </button>
                  <button
                    type="button"
                    className="criteria-remove-btn"
                    aria-label={`Retirer ${criterion.libelle}`}
                    disabled={disabled || criteria.length <= 1}
                    onClick={() => {
                      removeCriterion(index);
                    }}
                  >
                    ×
                  </button>
                </div>
              </div>
            </li>
          );
        })}
      </ol>

      <div className="criteria-orderer__add">
        <input
          type="text"
          className="form-input"
          aria-label="Nouveau critère à ajouter"
          placeholder="Ajouter un critère (ex. Négociation B2B, Power BI…)"
          value={newLabel}
          onChange={(event) => {
            setNewLabel(event.target.value);
          }}
          onKeyDown={(event) => {
            if (event.key === 'Enter') {
              event.preventDefault();
              handleAddCriterion();
            }
          }}
          disabled={disabled}
        />
        <select
          className="form-select form-select--compact"
          aria-label="Catégorie du nouveau critère"
          value={newCategory}
          onChange={(event) => {
            setNewCategory(event.target.value as CritereCategorie);
          }}
          disabled={disabled}
        >
          <option value="INDISPENSABLE">Indispensable</option>
          <option value="FORMABLE">Formable</option>
        </select>
        <select
          className="form-select form-select--compact"
          aria-label="Mode de vérification du nouveau critère"
          value={newMode}
          onChange={(event) => {
            setNewMode(event.target.value as ModeVerification);
          }}
          disabled={disabled}
        >
          {MODE_OPTIONS.map((mode) => (
            <option key={mode} value={mode}>
              {MODE_VERIFICATION_LABELS[mode]}
            </option>
          ))}
        </select>
        <button
          type="button"
          className="btn-secondary btn-secondary--sm"
          onClick={handleAddCriterion}
          disabled={disabled || newLabel.trim().length === 0}
        >
          + Ajouter
        </button>
      </div>
    </section>
  );
}
