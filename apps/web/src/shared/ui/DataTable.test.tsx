import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { DataTable, type DataTableColumn } from './DataTable';

interface CandidateRow {
  id: number;
  nom: string;
  statut: string;
  canal: string;
  score: number;
}

const COLUMNS: readonly DataTableColumn<CandidateRow>[] = [
  { id: 'nom', header: 'Candidat', sortable: true, cell: (row) => row.nom },
  { id: 'statut', header: 'Statut', cell: (row) => row.statut },
  { id: 'canal', header: 'Canal', cell: (row) => row.canal },
  {
    id: 'score',
    header: 'Score',
    sortable: true,
    align: 'right',
    cell: (row) => `${String(row.score)} %`,
  },
];

const ROWS: CandidateRow[] = [
  { id: 1, nom: 'Amina Boudiaf', statut: 'PRESELECTIONNEE', canal: 'plateforme', score: 92 },
  { id: 2, nom: 'Yacine Khelifi', statut: 'EN_ANALYSE', canal: 'reseau_pro', score: 84 },
];

describe('DataTable', () => {
  it('gère la recherche debouncée, les filtres (statut/canal), le tri et la pagination serveur (scénario 300 CV)', async () => {
    const onSearchChange = vi.fn();
    const onStatutChange = vi.fn();
    const onCanalChange = vi.fn();
    const onSortChange = vi.fn();
    const onPageChange = vi.fn();
    const onRowClick = vi.fn();

    render(
      <DataTable
        columns={COLUMNS}
        rows={ROWS}
        getRowKey={(row) => row.id}
        ariaLabel="Candidatures"
        searchValue=""
        onSearchChange={onSearchChange}
        searchPlaceholder="Rechercher un candidat…"
        searchDebounceMs={30}
        filters={[
          {
            id: 'statut',
            label: 'Statut',
            value: '',
            options: [
              { value: 'PRESELECTIONNEE', label: 'Présélectionnée', count: 45 },
              { value: 'EN_ANALYSE', label: 'En analyse', count: 120 },
            ],
            onChange: onStatutChange,
          },
          {
            id: 'canal_source',
            label: 'Canal',
            value: '',
            options: [
              { value: 'plateforme', label: 'Plateforme d’emploi' },
              { value: 'reseau_pro', label: 'Réseau pro' },
            ],
            onChange: onCanalChange,
          },
        ]}
        sortBy="score"
        sortDir="desc"
        onSortChange={onSortChange}
        page={1}
        pageSize={20}
        total={300}
        onPageChange={onPageChange}
        onRowClick={onRowClick}
      />,
    );

    expect(screen.getByText('300')).toBeInTheDocument();
    expect(screen.getByText('Page 1 / 15')).toBeInTheDocument();

    // Recherche debouncée
    fireEvent.change(screen.getByPlaceholderText('Rechercher un candidat…'), {
      target: { value: 'Amina' },
    });
    await waitFor(() => {
      expect(onSearchChange).toHaveBeenCalledWith('Amina');
    });

    // Filtres statut & canal
    fireEvent.change(screen.getByLabelText('Statut'), { target: { value: 'PRESELECTIONNEE' } });
    expect(onStatutChange).toHaveBeenCalledWith('PRESELECTIONNEE');

    fireEvent.change(screen.getByLabelText('Canal'), { target: { value: 'plateforme' } });
    expect(onCanalChange).toHaveBeenCalledWith('plateforme');

    // Tri colonne (score desc -> asc)
    fireEvent.click(screen.getByRole('button', { name: /Score/i }));
    expect(onSortChange).toHaveBeenCalledWith('score', 'asc');

    // Pagination page suivante
    fireEvent.click(screen.getByRole('button', { name: 'Suivant' }));
    expect(onPageChange).toHaveBeenCalledWith(2);

    // Clic sur une ligne
    fireEvent.click(screen.getByText('Amina Boudiaf'));
    expect(onRowClick).toHaveBeenCalledWith(ROWS[0]);
  });

  it('distingue les états loading, error (avec retry), empty et filtered empty', () => {
    const onRetry = vi.fn();
    const onReset = vi.fn();

    const { rerender } = render(
      <DataTable
        columns={COLUMNS}
        rows={[]}
        getRowKey={(row) => row.id}
        page={1}
        pageSize={20}
        total={0}
        onPageChange={vi.fn()}
        isLoading
        loadingLabel="Chargement des 300 CV…"
      />,
    );
    expect(screen.getByText('Chargement des 300 CV…')).toBeInTheDocument();

    rerender(
      <DataTable
        columns={COLUMNS}
        rows={[]}
        getRowKey={(row) => row.id}
        page={1}
        pageSize={20}
        total={0}
        onPageChange={vi.fn()}
        error="Service temporairement indisponible."
        onRetry={onRetry}
      />,
    );
    expect(screen.getByText('Service temporairement indisponible.')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Réessayer' }));
    expect(onRetry).toHaveBeenCalledTimes(1);

    // État vide sans filtre
    rerender(
      <DataTable
        columns={COLUMNS}
        rows={[]}
        getRowKey={(row) => row.id}
        page={1}
        pageSize={20}
        total={0}
        onPageChange={vi.fn()}
        emptyTitle="Aucune candidature reçue"
      />,
    );
    expect(screen.getByText('Aucune candidature reçue')).toBeInTheDocument();

    // État vide avec filtre actif -> bouton Réinitialiser
    rerender(
      <DataTable
        columns={COLUMNS}
        rows={[]}
        getRowKey={(row) => row.id}
        searchValue="introuvable"
        onSearchChange={vi.fn()}
        onResetFilters={onReset}
        page={1}
        pageSize={20}
        total={0}
        onPageChange={vi.fn()}
        filteredEmptyTitle="Aucun candidat correspondant"
      />,
    );
    expect(screen.getByText('Aucun candidat correspondant')).toBeInTheDocument();
    const resetButtons = screen.getAllByRole('button', { name: 'Réinitialiser les filtres' });
    const firstReset = resetButtons[0];
    expect(firstReset).toBeDefined();
    if (firstReset) {
      fireEvent.click(firstReset);
    }
    expect(onReset).toHaveBeenCalledTimes(1);
  });
});
