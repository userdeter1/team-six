import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { StatusBadge } from './StatusBadge';

describe('StatusBadge', () => {
  it('affiche PRECISION_DEMANDEE en ambre (warning) et jamais en rouge refus', () => {
    render(<StatusBadge status="PRECISION_DEMANDEE" />);
    const badge = screen.getByText('À préciser').closest('[data-status]');
    expect(badge).toHaveAttribute('data-status', 'PRECISION_DEMANDEE');
    expect(badge).toHaveAttribute('data-tone', 'warning');
  });

  it('affiche REFUSEE en danger (rouge)', () => {
    render(<StatusBadge status="REFUSEE" />);
    const badge = screen.getByText('Refusée').closest('[data-status]');
    expect(badge).toHaveAttribute('data-status', 'REFUSEE');
    expect(badge).toHaveAttribute('data-tone', 'danger');
  });

  it('distingue DESACCORD_A_ARBITRER avec le ton disagreement', () => {
    render(<StatusBadge status="DESACCORD_A_ARBITRER" />);
    const badge = screen.getByText('Désaccord à arbitrer').closest('[data-status]');
    expect(badge).toHaveAttribute('data-tone', 'disagreement');
  });

  it('affiche REPORT_A_TRAITER en ambre (warning)', () => {
    render(<StatusBadge status="REPORT_A_TRAITER" />);
    const badge = screen.getByText('Report à traiter').closest('[data-status]');
    expect(badge).toHaveAttribute('data-tone', 'warning');
  });

  it('formate proprement un statut inconnu sans erreur', () => {
    render(<StatusBadge status="NOUVEAU_STATUT_TEST" />);
    const badge = screen.getByText('Nouveau statut test').closest('[data-status]');
    expect(badge).toHaveAttribute('data-tone', 'neutral');
  });
});
