import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { RightPanelHost } from '@/app/RightPanelHost';
import { AuthProvider, type UserRole } from '@/modules/auth';
import { resetHttpAuthState } from '@/shared/api/http';
import { resetPanel } from '@/shared/panelStore';

import { A1GrillMeCard } from './cards/A1GrillMeCard';
import { A8SynthesisCard } from './cards/A8SynthesisCard';
import { GrillMeChatStudio } from './GrillMeChatStudio';

function stubApiForRole(role: UserRole, prenom: string) {
  vi.stubGlobal(
    'fetch',
    vi.fn((url: string) => {
      if (url === '/api/auth/refresh') {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              access_token: `jwt-${role}`,
              token_type: 'bearer',
              expires_in: 900,
              user: {
                id: role === 'drh' ? 2 : 1,
                email: `${prenom.toLowerCase()}@doxa.dz`,
                nom: 'Doxa',
                prenom,
                role,
                department_id: 1,
                actif: true,
                created_at: '2026-12-01T08:00:00Z',
              },
            }),
            { status: 200 },
          ),
        );
      }

      if (url.startsWith('/api/organisation/departements/1')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              id: 1,
              code: 'DSI',
              nom: 'Direction SI & Data',
              langues_defaut: ['Français'],
              criteres_defaut: [],
              criteria_catalog: [],
            }),
            { status: 200 },
          ),
        );
      }

      if (url.startsWith('/api/organisation/departements')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: [{ id: 1, code: 'DSI', nom: 'Direction SI & Data' }],
              total: 1,
              limit: 50,
              offset: 0,
            }),
            { status: 200 },
          ),
        );
      }

      if (url === '/api/offres/7/synthese' || url === '/api/offres/7/decision') {
        return Promise.resolve(
          new Response(JSON.stringify({ detail: 'Non prêt' }), { status: 404 }),
        );
      }

      if (url.startsWith('/api/offres')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: [
                {
                  id: 7,
                  demande_id: 10,
                  department_id: 1,
                  recruteur_id: 3,
                  fiche_version_id: 2,
                  statut: 'DESACCORD_A_ARBITRER',
                  statut_libelle: 'Désaccord à arbitrer',
                  version_courante: 2,
                  intitule_courant: 'Data Analyst Senior',
                  lieu_courant: 'Alger',
                  canaux_courants: ['DIFFUSION_INTERNE', 'PLATEFORME_EMPLOI'],
                  strategie_statut: 'VALIDEE',
                  created_at: '2026-12-10T09:00:00Z',
                },
              ],
              total: 1,
              limit: 100,
              offset: 0,
              counts_by_status: { DESACCORD_A_ARBITRER: 1 },
            }),
            { status: 200 },
          ),
        );
      }

      if (url.startsWith('/api/decisions/')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              offre_id: 7,
              statut_offre: 'DESACCORD_A_ARBITRER',
              synthese_version: 2,
              version_mismatch_warning: true,
              candidats: [],
              decision_finale: null,
            }),
            { status: 200 },
          ),
        );
      }

      return Promise.resolve(new Response(JSON.stringify({}), { status: 200 }));
    }),
  );
}

describe('Bonus P1 Flows (FE-09)', () => {
  afterEach(() => {
    resetPanel();
    resetHttpAuthState();
    vi.restoreAllMocks();
  });

  it('P1.1 — pré-remplit ManagerDemandeDrawer et CriteriaOrderer depuis A1GrillMeCard sans soumission auto', async () => {
    stubApiForRole('manager', 'Nassim');
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });

    render(
      <QueryClientProvider client={client}>
        <AuthProvider>
          <MemoryRouter>
            <A1GrillMeCard
              userRole="manager"
              directive={{
                panel_id: 'demande_form',
                title: 'Brouillon demande — Développeur polyvalent',
                params: {
                  intitule: 'Développeur polyvalent',
                  cause: 'CREATION',
                  nb_postes: 2,
                  lieux: ['Alger:1', 'Oran:1'],
                  missions: [
                    'Concevoir les API FastAPI et composants React',
                    'Écrire les tests automatisés',
                  ],
                  criteres_indispensables: ['Python / FastAPI', 'SQL / PostgreSQL'],
                  criteres_importants: ['Expérience minimale de 3 ans'],
                  criteres_formables: ['Docker / CI-CD', 'Outil interne Doxa'],
                  langues: ['Français', 'Anglais technique'],
                  auto_submit: false,
                },
              }}
            />
            <RightPanelHost />
          </MemoryRouter>
        </AuthProvider>
      </QueryClientProvider>,
    );

    expect(screen.getByText(/Non soumis automatiquement/i)).toBeInTheDocument();
    expect(screen.getByText('Python / FastAPI')).toBeInTheDocument();
    expect(screen.getByText('Docker / CI-CD')).toBeInTheDocument();

    fireEvent.click(
      screen.getByRole('button', { name: /Ajuster et soumettre dans le tiroir Demande/i }),
    );

    expect(
      await screen.findByText(/Brouillon pré-rempli par l’assistant A1 \(Grill-me\)/i),
    ).toBeInTheDocument();
    const drawer = screen.getByRole('complementary');
    expect(within(drawer).getByDisplayValue('Développeur polyvalent')).toBeInTheDocument();
    expect(within(drawer).getByDisplayValue('Alger')).toBeInTheDocument();
    expect(within(drawer).getByDisplayValue('Oran')).toBeInTheDocument();
    expect(within(drawer).getByDisplayValue(/Concevoir les API FastAPI/i)).toBeInTheDocument();
    expect(within(drawer).getByText('Outil interne Doxa')).toBeInTheDocument();
  });

  it('P1.2 — affiche la synthèse factuelle A8 (0 recommandation) et la relie à DrhDecisionsPanel', async () => {
    stubApiForRole('drh', 'Samira');
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });

    render(
      <QueryClientProvider client={client}>
        <AuthProvider>
          <MemoryRouter>
            <A8SynthesisCard
              userRole="drh"
              content={[
                'Synthèse factuelle établie sur 4 grilles soumises (2 points de divergence) :',
                '- [ecart] Amina Boudiaf — Écart de 2.5 points sur « Power BI » (notes : 5 et 2.5, éval #11/#12).',
                '- [criteres_differents] Karim Mansouri — Avis Manager orienté leadership absent de la grille technique.',
              ].join('\n')}
              directive={{
                panel_id: 'synthese_decision',
                title: 'Synthèse & Décisions — Offre #7',
                params: { offre_id: 7 },
              }}
            />
            <RightPanelHost />
          </MemoryRouter>
        </AuthProvider>
      </QueryClientProvider>,
    );

    expect(screen.getByText(/0 recommandation de candidat/i)).toBeInTheDocument();
    expect(screen.getByText(/Écart ≥ 2 pts/i)).toBeInTheDocument();
    expect(screen.getByText(/Critères Manager \/ Évaluateur/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Ouvrir dans Décisions & Arbitrage DRH/i }));

    expect(
      await screen.findByText(/Synthèse factuelle A8 · Points à vérifier \(0 recommandation\)/i),
    ).toBeInTheDocument();
    expect(await screen.findByText('Data Analyst Senior')).toBeInTheDocument();
  });

  it('Skill Grill-me inline — affiche jauge, challenges, réponses 1-clic et bascule inline vers le formulaire', async () => {
    stubApiForRole('manager', 'Nassim');
    const onSelectPrompt = vi.fn();
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });

    render(
      <QueryClientProvider client={client}>
        <AuthProvider>
          <MemoryRouter>
            <GrillMeChatStudio
              onSelectPrompt={onSelectPrompt}
              directive={{
                panel_id: 'demande_form',
                title: 'Grill-me · Développeur polyvalent',
                params: {
                  intitule: 'Développeur polyvalent',
                  cause: null,
                  nb_postes: null,
                  lieux: [],
                  missions: ['Concevoir les API FastAPI'],
                  criteres_indispensables: ['Expérience minimale de 5 ans', 'Outil interne Doxa'],
                  criteres_importants: [],
                  criteres_formables: ['Docker'],
                  langues: ['Français'],
                  auto_submit: false,
                  grill_mode: true,
                  grill_turn: 1,
                  grill_completion_pct: 50,
                  grill_ready: false,
                  grill_missing: ['cause', 'nb_postes', 'postes_par_lieu'],
                  grill_alertes: [
                    'Critère « Outil interne Doxa » est spécifique à Doxa : proposez-le en FORMABLE.',
                  ],
                  grill_questions: [
                    'Quelle est la cause du recrutement (Création, Remplacement ou Surcroît) ?',
                  ],
                  grill_quick_choices: [
                    "Reclasser l'outil interne en FORMABLE",
                    'Cause : Création de poste',
                  ],
                  department_name: 'Direction SI & Data',
                },
              }}
            />
          </MemoryRouter>
        </AuthProvider>
      </QueryClientProvider>,
    );

    expect(screen.getByText(/Demande guidée · Étape 1/i)).toBeInTheDocument();
    expect(
      screen.getByText(/Points de vigilance détectés avant validation DRH/i),
    ).toBeInTheDocument();

    // Saisie de texte libre directement dans Demande guidée -> envoie et verrouille l'étape
    const freeTextarea = screen.getByLabelText(/Votre réponse libre pour la demande guidée/i);
    fireEvent.change(freeTextarea, { target: { value: 'Création de 2 postes à Oran' } });
    fireEvent.click(screen.getByRole('button', { name: /Envoyer ma réponse/i }));
    expect(onSelectPrompt).toHaveBeenCalledTimes(1);
    expect(onSelectPrompt).toHaveBeenCalledWith('Création de 2 postes à Oran');

    // Une fois la réponse livrée, les boutons de l'étape précédente sont verrouillés
    const lockedChoiceBtn = screen.getByRole('button', {
      name: /Reclasser l'outil interne en FORMABLE/i,
    });
    expect(lockedChoiceBtn).toBeDisabled();
    fireEvent.click(lockedChoiceBtn);
    expect(onSelectPrompt).toHaveBeenCalledTimes(1);

    // Sur un nouveau tour non répondu : bascule inline vers le formulaire pré-rempli
    const onSelectPromptTurn2 = vi.fn();
    render(
      <QueryClientProvider client={client}>
        <AuthProvider>
          <MemoryRouter>
            <GrillMeChatStudio
              onSelectPrompt={(prompt) => {
                onSelectPromptTurn2(prompt);
              }}
              directive={{
                panel_id: 'demande_form',
                title: 'Demande guidée — Tour 2',
                params: {
                  intitule: 'Développeur polyvalent',
                  missions: ['Concevoir les API FastAPI'],
                  criteres_indispensables: ['Expérience minimale de 5 ans'],
                  auto_submit: false,
                  grill_mode: true,
                  grill_turn: 2,
                  grill_completion_pct: 80,
                  grill_ready: false,
                  grill_questions: ['Confirmez les critères ?'],
                  grill_quick_choices: ['Cause : Création de poste'],
                },
              }}
            />
          </MemoryRouter>
        </AuthProvider>
      </QueryClientProvider>,
    );

    const finalizeButtons = screen.getAllByRole('button', {
      name: /Finaliser dans le formulaire & soumettre/i,
    });
    const lastFinalizeBtn = finalizeButtons.at(-1);
    expect(lastFinalizeBtn).toBeDefined();
    if (lastFinalizeBtn) {
      fireEvent.click(lastFinalizeBtn);
    }
    expect(await screen.findByDisplayValue('Développeur polyvalent')).toBeInTheDocument();
  });
});
