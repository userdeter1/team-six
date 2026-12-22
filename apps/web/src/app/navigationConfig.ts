import type { ComponentType } from 'react';

import type { ChatFeatureSuggestion } from '@/modules/assistant';
import type { UserRole } from '@/modules/auth';
import type { PanelKind } from '@/shared/panelStore';
import {
  BriefcaseIcon,
  CalendarIcon,
  CheckSquareIcon,
  ClipboardCheckIcon,
  ClockIcon,
  CompassIcon,
  FilePlusIcon,
  FileTextIcon,
  ShieldIcon,
  SparklesIcon,
  TableIcon,
  UserCheckIcon,
  UsersIcon,
} from '@/shared/ui/Icons';

export interface SidebarPanelItem {
  id: string;
  kind: PanelKind;
  label: string;
  subtitle: string;
  description: string;
  icon: ComponentType<{ size?: number; className?: string }>;
  ownerTag: string;
}

export interface RoleWorkspaceConfig {
  tagline: string;
  composerPlaceholder: string;
  panels: readonly SidebarPanelItem[];
  chatSuggestions: readonly ChatFeatureSuggestion[];
  samplePrompts: readonly string[];
}

const PANELS: Readonly<Record<string, SidebarPanelItem>> = {
  managerDemandes: {
    id: 'manager-demandes',
    kind: 'manager-demandes',
    label: 'Mes demandes',
    subtitle: 'Suivi de vos besoins en recrutement',
    description:
      'Consultez l’avancement de vos demandes sur les 9 étapes, les versions figées et les demandes de précision DRH.',
    icon: FileTextIcon,
    ownerTag: 'FE-02',
  },
  managerNouvelleDemande: {
    id: 'manager-nouvelle-demande',
    kind: 'manager-nouvelle-demande',
    label: 'Nouvelle demande',
    subtitle: 'Formulaire structuré et critères pondérés',
    description:
      'Décrivez un besoin avec lieu(x), cause et critères classés Indispensable / Formable (somme = 100).',
    icon: FilePlusIcon,
    ownerTag: 'FE-02',
  },
  managerDecisions: {
    id: 'manager-decisions',
    kind: 'manager-decisions',
    label: 'Décisions',
    subtitle: 'Avis manager et co-validation finale',
    description:
      'Donnez votre avis sur les profils transmis et co-validez ou contestez la proposition de décision finale.',
    icon: CheckSquareIcon,
    ownerTag: 'FE-02',
  },
  drhDemandes: {
    id: 'drh-demandes',
    kind: 'drh-demandes',
    label: 'Demandes à examiner',
    subtitle: 'Examen, validation ou précision demandée',
    description:
      'Examinez les demandes reçues, validez, refusez avec motif ou renvoyez avec questions (« À préciser »).',
    icon: ClipboardCheckIcon,
    ownerTag: 'FE-03',
  },
  drhStrategies: {
    id: 'drh-strategies',
    kind: 'drh-strategies',
    label: 'Stratégies',
    subtitle: 'Validation profil d’offre et canaux',
    description:
      'Contrôlez l’alignement offre/demande et approuvez la stratégie de diffusion proposée par le recruteur.',
    icon: CompassIcon,
    ownerTag: 'FE-03',
  },
  drhDecisions: {
    id: 'drh-decisions',
    kind: 'drh-decisions',
    label: 'Décisions',
    subtitle: 'Double validation & arbitrage DRH',
    description:
      'Suivez la double validation DRH/Manager et arbitrez les désaccords avant clôture définitive de l’offre.',
    icon: CheckSquareIcon,
    ownerTag: 'FE-03',
  },
  drhAudit: {
    id: 'drh-audit',
    kind: 'drh-audit',
    label: 'Journal d’audit',
    subtitle: 'Traçabilité immuable append-only',
    description:
      'Reconstituez l’historique complet d’un recrutement : acteur, rôle, date, avant/après, motif et origine.',
    icon: ShieldIcon,
    ownerTag: 'FE-03',
  },
  recruteurOffres: {
    id: 'recruteur-offres',
    kind: 'recruteur-offres',
    label: 'Mes offres',
    subtitle: 'Pipelines actifs et versions',
    description:
      'Rédigez, versionnez et pilotez vos offres validées ainsi que leurs stratégies de diffusion multi-canaux.',
    icon: BriefcaseIcon,
    ownerTag: 'FE-05',
  },
  recruteurCandidatures: {
    id: 'recruteur-candidatures',
    kind: 'recruteur-candidatures',
    label: 'Candidatures',
    subtitle: 'Kanban, pièces et présélection',
    description:
      'Classez les dossiers par statut, vérifiez les pièces requises et consultez les scores étayés par preuves.',
    icon: UsersIcon,
    ownerTag: 'FE-05',
  },
  recruteurSynthese: {
    id: 'recruteur-synthese',
    kind: 'recruteur-synthese',
    label: 'Synthèse',
    subtitle: 'Comparaison candidats × critères',
    description:
      'Préparez et transmettez le tableau de synthèse dès que toutes les grilles d’entretien sont soumises.',
    icon: TableIcon,
    ownerTag: 'FE-06',
  },
  evalInternePlanning: {
    id: 'eval-interne-planning',
    kind: 'eval-interne-planning',
    label: 'Planning',
    subtitle: 'Créneaux, conflits et replanifications',
    description:
      'Visualisez les entretiens planifiés, traitez les reports et reprogrammez après désistement.',
    icon: CalendarIcon,
    ownerTag: 'FE-07',
  },
  evalInterneAffectations: {
    id: 'eval-interne-affectations',
    kind: 'eval-interne-affectations',
    label: 'Affectations',
    subtitle: 'Compétences et couverture des critères',
    description:
      'Affectez des évaluateurs compétents (niveau ≥ 4) sur chaque critère évaluable en entretien.',
    icon: UserCheckIcon,
    ownerTag: 'FE-07',
  },
  evalOpeEntretiens: {
    id: 'eval-ope-entretiens',
    kind: 'eval-ope-entretiens',
    label: 'Mes entretiens',
    subtitle: 'Dossiers assignés et grilles',
    description:
      'Consultez uniquement les candidats qui vous sont assignés et soumettez vos grilles d’évaluation.',
    icon: ClipboardCheckIcon,
    ownerTag: 'FE-07',
  },
  evalOpeDisponibilites: {
    id: 'eval-ope-disponibilites',
    kind: 'eval-ope-disponibilites',
    label: 'Disponibilités',
    subtitle: 'Déclaration de vos créneaux libres',
    description:
      'Renseignez vos disponibilités et signalez tout empêchement pour déclencher une replanification.',
    icon: ClockIcon,
    ownerTag: 'FE-07',
  },
  adminUsers: {
    id: 'admin-users',
    kind: 'admin-users',
    label: 'Comptes & Organisation',
    subtitle: 'Utilisateurs, rôles, départements et compétences',
    description:
      'Créez et gérez les comptes collaborateurs, départements et compétences évaluateurs.',
    icon: UsersIcon,
    ownerTag: 'ADMIN',
  },
  accountSecurity: {
    id: 'account-security',
    kind: 'account-security',
    label: 'Sécurité du compte',
    subtitle: 'Mot de passe et sessions actives',
    description: 'Modifiez votre mot de passe et sécurisez votre compte.',
    icon: ShieldIcon,
    ownerTag: 'AUTH',
  },
  analyticsDashboard: {
    id: 'analytics-dashboard',
    kind: 'analytics-dashboard',
    label: 'Pilotage & KPI',
    subtitle: 'Indicateurs recrutement et exports CSV',
    description: 'Suivez vos délais de recrutement, conversions par canal et exportez vos données.',
    icon: TableIcon,
    ownerTag: 'KPI',
  },
  suiviDemandes: {
    id: 'suivi-demandes',
    kind: 'suivi-demandes',
    label: 'Suivi des demandes',
    subtitle: 'Avancement sur les 9 étapes selon votre rôle',
    description:
      'Suivez en temps réel l’avancement des demandes et recrutements accessibles à votre rôle.',
    icon: ClipboardCheckIcon,
    ownerTag: 'SUIVI',
  },
};

function requirePanels(...keys: string[]): readonly SidebarPanelItem[] {
  const result: SidebarPanelItem[] = [];
  for (const key of keys) {
    const item = PANELS[key];
    if (item) {
      result.push(item);
    }
  }
  return result;
}

const ROLE_WORKSPACES: Readonly<Record<Exclude<UserRole, 'candidat'>, RoleWorkspaceConfig>> = {
  manager: {
    tagline: 'Exprimez vos besoins, suivez l’avancement et co-validez les décisions.',
    composerPlaceholder:
      'Décrivez un besoin de recrutement ou posez une question sur vos demandes…',
    panels: requirePanels(
      'suiviDemandes',
      'managerDemandes',
      'managerNouvelleDemande',
      'managerDecisions',
    ),
    chatSuggestions: [
      {
        id: 'chat-mgr-besoin',
        title: 'Demande guidée (Grill-me)',
        subtitle: 'Formuler un besoin étape par étape avec critères Indispensables vs Formables',
        prompt:
          'Grill-me : j’ai besoin de recruter un développeur polyvalent avec 5 ans d’expérience et maîtrise de l’outil interne Doxa.',
        icon: SparklesIcon,
      },
      {
        id: 'chat-mgr-suivi',
        title: 'Suivi de mes demandes',
        subtitle: 'Afficher l’état d’avancement de mes demandes dans le chat',
        prompt: 'Fais-moi le point sur le suivi de mes demandes de recrutement.',
        icon: ClipboardCheckIcon,
      },
      {
        id: 'chat-mgr-precisions',
        title: 'Précisions DRH en attente',
        subtitle: 'Lister les demandes qui attendent une réponse de ma part',
        prompt: 'Quelles demandes attendent une précision de ma part ?',
        icon: FileTextIcon,
      },
      {
        id: 'chat-mgr-decisions',
        title: 'Décisions à co-valider',
        subtitle: 'Résumer les dossiers prêts pour mon avis final',
        prompt: 'Résume les décisions finales à co-valider.',
        icon: CheckSquareIcon,
      },
    ],
    samplePrompts: [
      'J’ai besoin de recruter un profil, aide-moi à structurer ma demande et les critères.',
      'Fais-moi le point sur le suivi de mes demandes de recrutement.',
      'Quelles demandes attendent une précision de ma part ?',
    ],
  },
  drh: {
    tagline: 'Examinez les besoins, validez les stratégies et garantissez la traçabilité.',
    composerPlaceholder: 'Interrogez l’état des demandes, des stratégies ou du journal d’audit…',
    panels: requirePanels(
      'suiviDemandes',
      'drhDemandes',
      'drhStrategies',
      'drhDecisions',
      'drhAudit',
      'analyticsDashboard',
      'adminUsers',
    ),
    chatSuggestions: [
      {
        id: 'chat-drh-demandes',
        title: 'Demandes à examiner',
        subtitle: 'Afficher les demandes en attente de validation DRH',
        prompt: 'Liste les demandes de recrutement en attente d’examen DRH.',
        icon: ClipboardCheckIcon,
      },
      {
        id: 'chat-drh-divergences',
        title: 'Analyser les divergences',
        subtitle: 'Synthétiser les écarts entre évaluateurs avant arbitrage',
        prompt: 'Résume les divergences entre évaluateurs sur les dossiers actifs.',
        icon: SparklesIcon,
      },
      {
        id: 'chat-drh-suivi',
        title: 'Suivi global des campagnes',
        subtitle: 'Obtenir un point consolidé sur toutes les demandes en cours',
        prompt: 'Fais-moi un point global sur le suivi de toutes les demandes en cours.',
        icon: FileTextIcon,
      },
      {
        id: 'chat-drh-audit',
        title: 'Synthèse de l’audit',
        subtitle: 'Consulter les dernières décisions tracées sur la plateforme',
        prompt: 'Fais un récapitulatif des dernières décisions enregistrées dans l’audit.',
        icon: ShieldIcon,
      },
    ],
    samplePrompts: [
      'Liste les demandes de recrutement en attente d’examen DRH.',
      'Résume les divergences entre évaluateurs sur les dossiers actifs.',
      'Fais-moi un point global sur le suivi de toutes les demandes en cours.',
    ],
  },
  recruteur: {
    tagline: 'Pilotez vos offres, vos candidatures et votre assistant RAG documentaire.',
    composerPlaceholder: 'Interrogez les CV de vos offres ou demandez une action de présélection…',
    panels: requirePanels(
      'suiviDemandes',
      'recruteurOffres',
      'recruteurCandidatures',
      'recruteurSynthese',
      'analyticsDashboard',
    ),
    chatSuggestions: [
      {
        id: 'chat-rec-rag',
        title: 'Rechercher dans les CV',
        subtitle: 'Filtrer les profils avec preuves et citations exactes',
        prompt: 'Quels candidats maîtrisent les compétences clés sur mes offres actives ?',
        icon: SparklesIcon,
      },
      {
        id: 'chat-rec-canaux',
        title: 'Stratégie de canaux',
        subtitle: 'Obtenir une recommandation canaux et cabinet spécialisé',
        prompt: 'Propose une stratégie de canaux de diffusion adaptée à mon offre active.',
        icon: CompassIcon,
      },
      {
        id: 'chat-rec-synthese',
        title: 'Synthèse des évaluations',
        subtitle: 'Comparer les candidatures évaluées selon les critères',
        prompt: 'Prépare la synthèse comparative des candidatures évaluées.',
        icon: TableIcon,
      },
      {
        id: 'chat-rec-offres',
        title: 'Point sur mes offres',
        subtitle: 'Afficher mes offres actives et leur avancement dans le chat',
        prompt: 'Fais-moi le point sur le suivi de mes offres et candidatures en cours.',
        icon: BriefcaseIcon,
      },
    ],
    samplePrompts: [
      'Quels candidats maîtrisent les compétences clés sur mes offres actives ?',
      'Propose une stratégie de canaux de diffusion adaptée à mon offre active.',
      'Prépare la synthèse comparative des candidatures évaluées.',
    ],
  },
  evaluateur_interne: {
    tagline: 'Orchestrez les entretiens sans conflit et affectez les bons évaluateurs.',
    composerPlaceholder: 'Demandez un planning d’entretiens ou signalez un désistement…',
    panels: requirePanels('suiviDemandes', 'evalInternePlanning', 'evalInterneAffectations'),
    chatSuggestions: [
      {
        id: 'chat-evi-planning',
        title: 'Afficher mon planning',
        subtitle: 'Consulter les entretiens planifiés et créneaux directement ici',
        prompt: 'Quel est le planning actuel des entretiens et les créneaux à traiter ?',
        icon: CalendarIcon,
      },
      {
        id: 'chat-evi-organiser',
        title: 'Organiser sans conflit',
        subtitle: 'Proposer créneaux et affectations d’évaluateurs opérationnels',
        prompt: 'Aide-moi à organiser les entretiens des candidats présélectionnés sans conflit.',
        icon: SparklesIcon,
      },
      {
        id: 'chat-evi-replan',
        title: 'Gérer reports & conflits',
        subtitle: 'Identifier les entretiens à reprogrammer après désistement',
        prompt: 'Quels entretiens sont en attente de reprogrammation ou en conflit ?',
        icon: ClockIcon,
      },
      {
        id: 'chat-evi-suivi',
        title: 'Suivi phase d’évaluation',
        subtitle: 'Voir l’avancement des postes ouverts aux entretiens',
        prompt: 'Fais-moi le suivi des demandes arrivées en phase d’évaluation.',
        icon: UserCheckIcon,
      },
    ],
    samplePrompts: [
      'Quel est le planning actuel des entretiens et les créneaux à traiter ?',
      'Aide-moi à organiser les entretiens des candidats présélectionnés sans conflit.',
      'Quels entretiens sont en attente de reprogrammation ou en conflit ?',
    ],
  },
  evaluateur: {
    tagline: 'Préparez vos entretiens assignés, déclarez vos créneaux et soumettez vos grilles.',
    composerPlaceholder: 'Préparez un entretien assigné ou consultez vos grilles à soumettre…',
    panels: requirePanels('suiviDemandes', 'evalOpeEntretiens', 'evalOpeDisponibilites'),
    chatSuggestions: [
      {
        id: 'chat-evo-entretiens',
        title: 'Mes entretiens assignés',
        subtitle: 'Afficher la liste et les horaires de mes entretiens dans le chat',
        prompt: 'Quel est le planning de mes entretiens assignés ?',
        icon: CalendarIcon,
      },
      {
        id: 'chat-evo-questions',
        title: 'Préparer mes questions',
        subtitle: 'Générer des questions ciblées à partir du CV du candidat assigné',
        prompt: 'Prépare des questions d’entretien ciblées pour mon prochain candidat assigné.',
        icon: SparklesIcon,
      },
      {
        id: 'chat-evo-grille',
        title: 'Aide à la grille',
        subtitle: 'Structurer mes notes brutes dans le brouillon d’évaluation',
        prompt: 'Aide-moi à structurer mes notes dans le brouillon de ma grille d’évaluation.',
        icon: ClipboardCheckIcon,
      },
      {
        id: 'chat-evo-indispo',
        title: 'Signaler un empêchement',
        subtitle: 'Déclarer une indisponibilité pour déclencher une replanification',
        prompt: 'Je dois déclarer une indisponibilité sur un créneau d’entretien.',
        icon: ClockIcon,
      },
    ],
    samplePrompts: [
      'Quel est le planning de mes entretiens assignés ?',
      'Prépare des questions d’entretien ciblées pour mon prochain candidat assigné.',
      'Je dois déclarer une indisponibilité sur un créneau d’entretien.',
    ],
  },
  admin: {
    tagline: 'Administration complète des comptes, de l’organisation et des recrutements.',
    composerPlaceholder: 'Posez une question ou demandez une synthèse dans le chat…',
    panels: requirePanels(
      'adminUsers',
      'suiviDemandes',
      'analyticsDashboard',
      'drhDemandes',
      'recruteurOffres',
      'evalInternePlanning',
      'drhDecisions',
      'drhAudit',
    ),
    chatSuggestions: [
      {
        id: 'chat-adm-etat',
        title: 'État global Doxa',
        subtitle: 'Synthèse des demandes, offres et entretiens enregistrés',
        prompt: 'Fais-moi un résumé de l’état actuel des demandes, offres et entretiens.',
        icon: SparklesIcon,
      },
      {
        id: 'chat-adm-suivi',
        title: 'Suivi de toutes les demandes',
        subtitle: 'Afficher l’avancement complet des recrutements dans le chat',
        prompt: 'Affiche le suivi de toutes les demandes de recrutement en cours.',
        icon: ClipboardCheckIcon,
      },
      {
        id: 'chat-adm-planning',
        title: 'Planning global des entretiens',
        subtitle: 'Consulter les entretiens planifiés sur la plateforme',
        prompt: 'Quel est le planning global des entretiens enregistrés ?',
        icon: CalendarIcon,
      },
      {
        id: 'chat-adm-decisions',
        title: 'Décisions en attente',
        subtitle: 'Identifier les dossiers en attente de validation ou clôture',
        prompt: 'Résume les dossiers en attente de décision finale.',
        icon: CheckSquareIcon,
      },
    ],
    samplePrompts: [
      'Fais-moi un résumé de l’état actuel des demandes, offres et entretiens.',
      'Affiche le suivi de toutes les demandes de recrutement en cours.',
      'Quel est le planning global des entretiens enregistrés ?',
    ],
  },
};

export function getRoleWorkspaceConfig(role: UserRole): RoleWorkspaceConfig {
  if (role === 'candidat') {
    return ROLE_WORKSPACES.manager;
  }
  return ROLE_WORKSPACES[role];
}

export function getPanelMetaByKind(kind: PanelKind): SidebarPanelItem | undefined {
  return Object.values(PANELS).find((item) => item.kind === kind);
}
