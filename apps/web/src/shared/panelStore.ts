import { useSyncExternalStore } from 'react';

/** Identifiants de panneaux latéraux autorisés dans le shell Chat-Centric. */
export type PanelKind =
  | 'manager-demandes'
  | 'manager-nouvelle-demande'
  | 'manager-decisions'
  | 'drh-demandes'
  | 'drh-strategies'
  | 'drh-decisions'
  | 'drh-audit'
  | 'recruteur-offres'
  | 'recruteur-candidatures'
  | 'recruteur-synthese'
  | 'eval-interne-planning'
  | 'eval-interne-affectations'
  | 'eval-ope-entretiens'
  | 'eval-ope-disponibilites'
  | 'document-viewer'
  | 'evaluation-grille'
  | 'candidat-dossier'
  | 'offre-detail'
  | 'demande-detail'
  | 'suivi-demandes'
  | 'admin-users'
  | 'account-security'
  | 'analytics-dashboard'
  | 'custom';

export interface PanelDescriptor {
  id: string;
  kind: PanelKind;
  title: string;
  subtitle?: string;
  payload?: Readonly<Record<string, unknown>>;
}

export interface PanelStoreState {
  activePanel: PanelDescriptor | null;
  width: number;
  activeOffreId: number | null;
  activeOffreTitle: string | null;
  pendingChatPrompt: string | null;
}

export const PANEL_MIN_WIDTH = 340;
export const PANEL_MAX_WIDTH = 760;
export const PANEL_DEFAULT_WIDTH = 460;

type Listener = () => void;

let state: PanelStoreState = {
  activePanel: null,
  width: PANEL_DEFAULT_WIDTH,
  activeOffreId: null,
  activeOffreTitle: null,
  pendingChatPrompt: null,
};

const listeners = new Set<Listener>();

function emitChange(): void {
  for (const listener of listeners) {
    listener();
  }
}

function clampWidth(width: number): number {
  return Math.min(PANEL_MAX_WIDTH, Math.max(PANEL_MIN_WIDTH, Math.round(width)));
}

function subscribe(listener: Listener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

function getSnapshot(): PanelStoreState {
  return state;
}

/**
 * Ouvre ou remplace le panneau latéral droit (depuis la sidebar ou une carte `JsonUiRenderer`).
 */
export function openPanel(panel: PanelDescriptor): void {
  state = { ...state, activePanel: panel };
  emitChange();
}

/** Ferme le panneau latéral droit sans réinitialiser la largeur choisie. */
export function closePanel(): void {
  if (state.activePanel === null) return;
  state = { ...state, activePanel: null };
  emitChange();
}

/** Ajuste la largeur du panneau latéral droit (bornée entre 340 px et 760 px). */
export function setPanelWidth(width: number): void {
  const nextWidth = clampWidth(width);
  if (nextWidth === state.width) return;
  state = { ...state, width: nextWidth };
  emitChange();
}

/** Définit l'offre active dans le contexte du fil Chat-Centric (utilisé par le recruteur et l'assistant). */
export function setActiveOffreContext(offreId: number | null, offreTitle?: string | null): void {
  const nextTitle = offreId === null ? null : (offreTitle ?? null);
  if (state.activeOffreId === offreId && state.activeOffreTitle === nextTitle) return;
  state = { ...state, activeOffreId: offreId, activeOffreTitle: nextTitle };
  emitChange();
}

/** Pré-remplit le compositeur du fil Chat-Centric (ex. « Replanifier dans le chat » ou désistement). */
export function prefillChatPrompt(prompt: string): void {
  const cleaned = prompt.trim();
  if (!cleaned) return;
  state = { ...state, pendingChatPrompt: cleaned };
  emitChange();
}

export function clearPendingChatPrompt(): void {
  if (state.pendingChatPrompt === null) return;
  state = { ...state, pendingChatPrompt: null };
  emitChange();
}

/** Réinitialise complètement le store (changement de persona, déconnexion, tests). */
export function resetPanel(): void {
  if (
    state.activePanel === null &&
    state.width === PANEL_DEFAULT_WIDTH &&
    state.activeOffreId === null &&
    state.activeOffreTitle === null &&
    state.pendingChatPrompt === null
  ) {
    return;
  }
  state = {
    activePanel: null,
    width: PANEL_DEFAULT_WIDTH,
    activeOffreId: null,
    activeOffreTitle: null,
    pendingChatPrompt: null,
  };
  emitChange();
}

export function usePanelState(): PanelStoreState {
  return useSyncExternalStore(subscribe, getSnapshot, getSnapshot);
}
