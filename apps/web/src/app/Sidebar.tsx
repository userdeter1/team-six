import { useEffect } from 'react';

import { ROLE_LABELS, type User } from '@/modules/auth';
import { openPanel, usePanelState } from '@/shared/panelStore';
import {
  BrandMarkIcon,
  CloseIcon,
  LogOutIcon,
  MessageIcon,
  PanelLeftIcon,
  PlusIcon,
} from '@/shared/ui/Icons';

import type { SidebarPanelItem } from './navigationConfig';

export interface ConversationThreadSummary {
  id: string;
  title: string;
  updatedAtLabel: string;
}

export interface SidebarProps {
  user: User;
  panels: readonly SidebarPanelItem[];
  threads: readonly ConversationThreadSummary[];
  activeThreadId: string | null;
  isCollapsed: boolean;
  isMobileOpen: boolean;
  onToggleCollapse: () => void;
  onCloseMobile: () => void;
  onNewConversation: () => void;
  onSelectThread: (threadId: string) => void;
  onLogout: () => void;
}

function getUserInitials(user: User): string {
  const first = user.prenom.trim().charAt(0);
  const last = user.nom.trim().charAt(0);
  const combined = `${first}${last}`.toUpperCase();
  return combined.length > 0 ? combined : user.email.slice(0, 2).toUpperCase();
}

export function Sidebar({
  user,
  panels,
  threads,
  activeThreadId,
  isCollapsed,
  isMobileOpen,
  onToggleCollapse,
  onCloseMobile,
  onNewConversation,
  onSelectThread,
  onLogout,
}: SidebarProps) {
  const { activePanel } = usePanelState();

  useEffect(() => {
    if (!isMobileOpen) return;
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        onCloseMobile();
      }
    }
    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('keydown', handleKeyDown);
    };
  }, [isMobileOpen, onCloseMobile]);

  function handleOpenPanel(item: SidebarPanelItem) {
    openPanel({
      id: item.id,
      kind: item.kind,
      title: item.label,
      subtitle: item.subtitle,
    });
    onCloseMobile();
  }

  const sidebarClasses = [
    'sidebar',
    isCollapsed ? 'sidebar--collapsed' : '',
    isMobileOpen ? 'sidebar--mobile-open' : '',
  ]
    .filter(Boolean)
    .join(' ');

  return (
    <>
      {isMobileOpen ? (
        <button
          type="button"
          className="sidebar-backdrop"
          aria-label="Fermer la barre latérale"
          onClick={onCloseMobile}
        />
      ) : null}

      <aside className={sidebarClasses} aria-label="Navigation principale">
        <div className="sidebar__header">
          <div className="sidebar__brand">
            <span className="sidebar__brand-mark">
              <BrandMarkIcon size={17} />
            </span>
            <span className="sidebar__brand-text">Doxa</span>
          </div>
          <div className="sidebar__header-actions">
            <button
              type="button"
              className="icon-btn sidebar__collapse-btn"
              aria-label="Réduire la barre latérale"
              title="Réduire la barre latérale"
              onClick={onToggleCollapse}
            >
              <PanelLeftIcon size={17} />
            </button>
            <button
              type="button"
              className="icon-btn sidebar__mobile-close-btn"
              aria-label="Fermer le menu"
              onClick={onCloseMobile}
            >
              <CloseIcon size={17} />
            </button>
          </div>
        </div>

        <div className="sidebar__primary-action">
          <button
            type="button"
            className="new-chat-btn"
            onClick={() => {
              onNewConversation();
              onCloseMobile();
            }}
          >
            <PlusIcon size={15} />
            <span>Nouvelle conversation</span>
          </button>
        </div>

        <div className="sidebar__scroll">
          <section className="sidebar__section" aria-labelledby="sidebar-panels-title">
            <h2 id="sidebar-panels-title" className="sidebar__section-title">
              Espaces de travail
            </h2>
            <ul className="sidebar__list">
              {panels.map((item) => {
                const Icon = item.icon;
                const isActive = activePanel?.kind === item.kind;
                return (
                  <li key={item.id}>
                    <button
                      type="button"
                      className={`sidebar__nav-item${isActive ? ' sidebar__nav-item--active' : ''}`}
                      aria-current={isActive ? 'true' : undefined}
                      onClick={() => {
                        handleOpenPanel(item);
                      }}
                    >
                      <span className="sidebar__nav-icon">
                        <Icon size={15} />
                      </span>
                      <span className="sidebar__nav-label">{item.label}</span>
                    </button>
                  </li>
                );
              })}
            </ul>
          </section>

          <section className="sidebar__section" aria-labelledby="sidebar-history-title">
            <h2 id="sidebar-history-title" className="sidebar__section-title">
              Conversations récentes
            </h2>
            {threads.length === 0 ? (
              <p className="sidebar__empty-hint">
                Vos échanges apparaîtront ici dès votre premier message.
              </p>
            ) : (
              <ul className="sidebar__list">
                {threads.map((thread) => {
                  const isActive = thread.id === activeThreadId;
                  return (
                    <li key={thread.id}>
                      <button
                        type="button"
                        className={`sidebar__thread-item${isActive ? ' sidebar__thread-item--active' : ''}`}
                        aria-current={isActive ? 'page' : undefined}
                        onClick={() => {
                          onSelectThread(thread.id);
                          onCloseMobile();
                        }}
                      >
                        <MessageIcon size={14} className="sidebar__thread-icon" />
                        <span className="sidebar__thread-content">
                          <span className="sidebar__thread-title">{thread.title}</span>
                          <span className="sidebar__thread-date">{thread.updatedAtLabel}</span>
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
          </section>
        </div>

        <footer className="sidebar__footer">
          <div className="sidebar__user-row">
            <button
              type="button"
              className="sidebar__user-card"
              style={{
                border: 'none',
                background: 'transparent',
                cursor: 'pointer',
                textAlign: 'left',
              }}
              title="Sécurité du compte et mot de passe"
              onClick={() => {
                openPanel({
                  id: 'account-security',
                  kind: 'account-security',
                  title: 'Sécurité du compte',
                  subtitle: 'Mot de passe et sessions actives',
                });
                onCloseMobile();
              }}
            >
              <span className="sidebar__user-avatar" aria-hidden="true">
                {getUserInitials(user)}
              </span>
              <span className="sidebar__user-info">
                <span className="sidebar__user-name">
                  {user.prenom} {user.nom}
                </span>
                <span className="sidebar__user-role">{ROLE_LABELS[user.role]}</span>
              </span>
            </button>
            <button
              type="button"
              className="icon-btn"
              aria-label="Se déconnecter"
              title="Se déconnecter"
              onClick={onLogout}
            >
              <LogOutIcon size={16} />
            </button>
          </div>
        </footer>
      </aside>
    </>
  );
}
