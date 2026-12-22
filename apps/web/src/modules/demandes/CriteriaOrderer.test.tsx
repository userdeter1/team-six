import { fireEvent, render, screen } from '@testing-library/react';
import { useState } from 'react';
import { describe, expect, it } from 'vitest';

import { CriteriaOrderer } from './CriteriaOrderer';
import { type EditableCriterion, computeAutoWeights, computeWeightsTotal } from './schemas';

function Harness({ initial }: { initial: EditableCriterion[] }) {
  const [criteria, setCriteria] = useState<EditableCriterion[]>(initial);
  const [weightMode, setWeightMode] = useState<'auto' | 'manual'>('auto');
  return (
    <CriteriaOrderer
      criteria={criteria}
      weightMode={weightMode}
      onChangeCriteria={setCriteria}
      onChangeWeightMode={setWeightMode}
    />
  );
}

const SAMPLE_CRITERIA: EditableCriterion[] = [
  {
    clientId: 'c1',
    libelle: 'Négociation B2B',
    competence_id: null,
    categorie: 'INDISPENSABLE',
    mode_verification: 'entretien',
    description: null,
    manualWeight: 50,
  },
  {
    clientId: 'c2',
    libelle: 'Français & Anglais',
    competence_id: null,
    categorie: 'INDISPENSABLE',
    mode_verification: 'cv',
    description: null,
    manualWeight: 33.33,
  },
  {
    clientId: 'c3',
    libelle: 'Outils CRM',
    competence_id: null,
    categorie: 'FORMABLE',
    mode_verification: 'test',
    description: null,
    manualWeight: 16.67,
  },
];

describe('CriteriaOrderer & computeAutoWeights', () => {
  it('calcule des poids (N + 1 - r) dont la somme vaut toujours exactement 100 %', () => {
    for (const count of [1, 2, 3, 4, 5, 7, 10]) {
      const weights = computeAutoWeights(count);
      expect(weights).toHaveLength(count);
      expect(computeWeightsTotal(weights)).toBe(100);
      for (let i = 1; i < weights.length; i += 1) {
        expect(weights[i - 1]).toBeGreaterThanOrEqual(weights[i] ?? 0);
      }
    }
    expect(computeAutoWeights(3)).toEqual([50, 33.33, 16.67]);
  });

  it('réordonne les critères au clavier et maintient le total à 100 %', () => {
    render(<Harness initial={SAMPLE_CRITERIA} />);

    expect(screen.getByTestId('criteria-weight-total')).toHaveTextContent('100 %');
    expect(screen.getByTestId('criteria-weight-0')).toHaveTextContent('50 %');
    expect(screen.getByTestId('criteria-weight-1')).toHaveTextContent('33,33 %');
    expect(screen.getByTestId('criteria-weight-2')).toHaveTextContent('16,67 %');

    fireEvent.click(screen.getByRole('button', { name: 'Monter Outils CRM' }));
    const rows = screen.getAllByRole('listitem');
    expect(rows[1]).toHaveTextContent('Outils CRM');
    expect(rows[2]).toHaveTextContent('Français & Anglais');
    expect(screen.getByTestId('criteria-weight-total')).toHaveTextContent('100 %');
  });

  it('signale immédiatement l’absence de critère INDISPENSABLE lors du basculement', () => {
    render(<Harness initial={SAMPLE_CRITERIA} />);

    fireEvent.click(
      screen.getByRole('button', {
        name: /Basculer la catégorie de Négociation B2B/i,
      }),
    );
    fireEvent.click(
      screen.getByRole('button', {
        name: /Basculer la catégorie de Français & Anglais/i,
      }),
    );

    expect(screen.getByRole('alert')).toHaveTextContent(
      /Au moins un critère doit être classé INDISPENSABLE/i,
    );
  });

  it('vérifie la somme manuelle en direct et permet de rééquilibrer à 100 %', () => {
    render(<Harness initial={SAMPLE_CRITERIA} />);

    fireEvent.click(screen.getByRole('button', { name: 'Manuel' }));
    const firstInput = screen.getByLabelText('Poids de Négociation B2B');
    fireEvent.change(firstInput, { target: { value: '40' } });

    expect(screen.getByTestId('criteria-weight-total')).toHaveTextContent('90 %');
    expect(screen.getByText(/doit valoir exactement 100 %/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Rééquilibrer à 100 %' }));
    expect(screen.getByTestId('criteria-weight-total')).toHaveTextContent('100 %');
  });

  it('permet d’ajouter un nouveau critère et recalcule les poids à 100 %', () => {
    render(<Harness initial={SAMPLE_CRITERIA} />);

    const input = screen.getByLabelText('Nouveau critère à ajouter');
    fireEvent.change(input, { target: { value: 'Power BI' } });
    fireEvent.click(screen.getByRole('button', { name: '+ Ajouter' }));

    expect(screen.getByText('Power BI')).toBeInTheDocument();
    expect(screen.getAllByRole('listitem')).toHaveLength(4);
    expect(screen.getByTestId('criteria-weight-total')).toHaveTextContent('100 %');
  });
});
