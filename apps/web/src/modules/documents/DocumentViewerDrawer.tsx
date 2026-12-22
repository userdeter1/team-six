import { useEffect, useMemo, useState } from 'react';

import { ApiError } from '@/shared/api/http';
import { closePanel } from '@/shared/panelStore';
import {
  AlertTriangleIcon,
  ExternalLinkIcon,
  FileTextIcon,
  RefreshIcon,
  ShieldIcon,
} from '@/shared/ui/Icons';
import { EmptyState, ErrorState, LoadingState } from '@/shared/ui/StateViews';

import { useCandidatureDocumentsQuery, useDocumentDownloadQuery } from './api';
import { DOCUMENT_TYPE_LABELS, type RagCitationContext, formatFileSize } from './schemas';

function useObjectUrl(blob: Blob | null): string | null {
  const [url, setUrl] = useState<string | null>(null);

  useEffect(() => {
    if (!blob || typeof URL.createObjectURL !== 'function') {
      return undefined;
    }
    let active = true;
    const created = URL.createObjectURL(blob);
    queueMicrotask(() => {
      if (active) {
        setUrl(created);
      }
    });
    return () => {
      active = false;
      if (typeof URL.revokeObjectURL === 'function') {
        URL.revokeObjectURL(created);
      }
    };
  }, [blob]);

  return blob ? url : null;
}

export interface DocumentViewerDrawerProps {
  documentId?: number | null;
  candidatureId?: number | null;
  filename?: string | null;
  citation?: RagCitationContext | null;
  onSelectDocument?: (documentId: number) => void;
}

export function DocumentViewerDrawer({
  documentId = null,
  candidatureId = null,
  filename = null,
  citation = null,
  onSelectDocument,
}: DocumentViewerDrawerProps) {
  const [selectedDocId, setSelectedDocId] = useState<number | null>(documentId);

  const documentsListQuery = useCandidatureDocumentsQuery(candidatureId);
  const availableDocs = useMemo(
    () => documentsListQuery.data?.items ?? [],
    [documentsListQuery.data],
  );

  const activeDocumentId = useMemo(() => {
    if (selectedDocId !== null) return selectedDocId;
    if (documentId !== null) return documentId;
    return availableDocs[0]?.id ?? null;
  }, [availableDocs, documentId, selectedDocId]);

  const activeDocMeta = useMemo(
    () => availableDocs.find((item) => item.id === activeDocumentId) ?? null,
    [activeDocumentId, availableDocs],
  );

  const downloadQuery = useDocumentDownloadQuery(activeDocumentId);
  const objectUrl = useObjectUrl(downloadQuery.data?.blob ?? null);

  const isForbidden =
    (downloadQuery.isError &&
      downloadQuery.error instanceof ApiError &&
      downloadQuery.error.status === 403) ||
    (documentsListQuery.isError &&
      documentsListQuery.error instanceof ApiError &&
      documentsListQuery.error.status === 403);

  const forbiddenError =
    downloadQuery.isError &&
    downloadQuery.error instanceof ApiError &&
    downloadQuery.error.status === 403
      ? downloadQuery.error
      : documentsListQuery.isError &&
          documentsListQuery.error instanceof ApiError &&
          documentsListQuery.error.status === 403
        ? documentsListQuery.error
        : null;

  const isNotFound =
    downloadQuery.isError &&
    downloadQuery.error instanceof ApiError &&
    downloadQuery.error.status === 404;

  const resolvedFilename =
    downloadQuery.data?.filename ??
    activeDocMeta?.nom_fichier ??
    citation?.filename ??
    filename ??
    (activeDocumentId !== null ? `document-${String(activeDocumentId)}.pdf` : 'Document');

  const resolvedContentType =
    downloadQuery.data?.contentType ?? activeDocMeta?.mime ?? 'application/pdf';
  const isPdf = resolvedContentType.toLowerCase().includes('pdf');
  const isImage =
    resolvedContentType.toLowerCase().startsWith('image/png') ||
    resolvedContentType.toLowerCase().startsWith('image/jpeg');

  const pdfPreviewSrc =
    objectUrl && isPdf && citation?.page ? `${objectUrl}#page=${String(citation.page)}` : objectUrl;

  const showCitationBanner = Boolean(citation?.excerpt || citation?.section);

  function handlePickDocument(nextDocId: number) {
    setSelectedDocId(nextDocId);
    onSelectDocument?.(nextDocId);
  }

  return (
    <div className="doc-viewer">
      {availableDocs.length > 1 ? (
        <div className="doc-viewer__switcher" role="tablist" aria-label="Pièces du dossier">
          {availableDocs.map((doc) => {
            const isActive = doc.id === activeDocumentId;
            return (
              <button
                key={doc.id}
                type="button"
                role="tab"
                aria-selected={isActive}
                className={`doc-viewer__tab${isActive ? ' is-active' : ''}`}
                onClick={() => {
                  handlePickDocument(doc.id);
                }}
              >
                <FileTextIcon size={13} />
                <span>{DOCUMENT_TYPE_LABELS[doc.type]}</span>
                <span className="doc-viewer__tab-name">{doc.nom_fichier}</span>
              </button>
            );
          })}
        </div>
      ) : null}

      {showCitationBanner && citation ? (
        <section className="doc-viewer__citation" aria-label="Extrait cité par l’assistant RAG">
          <div className="doc-viewer__citation-head">
            <span className="doc-viewer__citation-badge">Extrait cité (RAG sourcé)</span>
            <div className="doc-viewer__citation-meta">
              {citation.section ? (
                <span className="doc-viewer__pill">{citation.section}</span>
              ) : null}
              {citation.page ? (
                <span className="doc-viewer__pill">Page {citation.page}</span>
              ) : null}
              {citation.score !== null && citation.score !== undefined ? (
                <span className="doc-viewer__pill">
                  Pertinence {Math.round(citation.score * 100)} %
                </span>
              ) : null}
            </div>
          </div>

          {citation.candidateLabel ? (
            <p className="doc-viewer__citation-cand">{citation.candidateLabel}</p>
          ) : null}

          {citation.excerpt ? (
            <blockquote className="doc-viewer__quote">{citation.excerpt}</blockquote>
          ) : null}
        </section>
      ) : null}

      {isForbidden ? (
        <section
          className="doc-viewer__forbidden"
          role="alert"
          aria-label="Accès documentaire refusé"
        >
          <div className="doc-viewer__forbidden-icon" aria-hidden="true">
            <ShieldIcon size={24} />
          </div>
          <span className="doc-viewer__forbidden-code">HTTP 403 · Accès interdit (ABAC)</span>
          <h3 className="doc-viewer__forbidden-title">Accès révoqué ou hors périmètre</h3>
          <p className="doc-viewer__forbidden-message">
            Accès révoqué ou hors périmètre — vos droits sur ce dossier ont expiré.
          </p>
          {forbiddenError &&
          forbiddenError.detail !==
            'Accès révoqué ou hors périmètre — vos droits sur ce dossier ont expiré.' ? (
            <p className="doc-viewer__forbidden-detail">{forbiddenError.detail}</p>
          ) : null}
          <p className="doc-viewer__forbidden-audit">
            <AlertTriangleIcon size={14} />
            <span>
              Contrôle ABAC temps réel : cette tentative a été journalisée dans l’audit de sécurité
              (<code>document.access_denied</code>).
            </span>
          </p>
          <button type="button" className="btn btn--secondary btn--sm" onClick={closePanel}>
            Fermer le panneau
          </button>
        </section>
      ) : activeDocumentId === null ? (
        documentsListQuery.isPending ? (
          <LoadingState label="Recherche des pièces du dossier…" compact />
        ) : (
          <EmptyState
            icon={<FileTextIcon size={20} />}
            title="Aucun document sélectionné"
            description="Sélectionnez un CV depuis un dossier candidature ou cliquez sur une citation RAG dans le chat."
          />
        )
      ) : downloadQuery.isPending ? (
        <LoadingState label="Chargement sécurisé du document…" compact />
      ) : isNotFound ? (
        <ErrorState
          title="Document introuvable"
          message="Ce document n’existe plus ou n’est pas disponible dans le stockage sécurisé."
          onRetry={() => {
            void downloadQuery.refetch();
          }}
        />
      ) : downloadQuery.isError ? (
        <ErrorState
          title="Impossible d’afficher le document"
          message={
            downloadQuery.error instanceof ApiError
              ? downloadQuery.error.detail
              : 'Une erreur réseau est survenue lors du téléchargement du fichier.'
          }
          onRetry={() => {
            void downloadQuery.refetch();
          }}
        />
      ) : (
        <div className="doc-viewer__surface">
          <header className="doc-viewer__bar">
            <div className="doc-viewer__file-info">
              <strong className="doc-viewer__filename" title={resolvedFilename}>
                {resolvedFilename}
              </strong>
              <span className="doc-viewer__file-meta">
                {activeDocMeta ? `${DOCUMENT_TYPE_LABELS[activeDocMeta.type]} · ` : ''}
                {formatFileSize(downloadQuery.data.sizeBytes)}
                {citation?.page ? ` · Page ${String(citation.page)}` : ''}
              </span>
            </div>

            <div className="doc-viewer__bar-actions">
              {objectUrl ? (
                <>
                  <a
                    href={objectUrl}
                    download={resolvedFilename}
                    className="btn btn--secondary btn--sm"
                  >
                    Télécharger
                  </a>
                  <a
                    href={pdfPreviewSrc ?? objectUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="btn btn--ghost btn--sm"
                    aria-label="Ouvrir dans un nouvel onglet"
                  >
                    <ExternalLinkIcon size={13} />
                    <span>Ouvrir</span>
                  </a>
                </>
              ) : null}
              <button
                type="button"
                className="btn btn--ghost btn--sm"
                aria-label="Actualiser le document"
                onClick={() => {
                  void downloadQuery.refetch();
                }}
              >
                <RefreshIcon size={13} />
              </button>
            </div>
          </header>

          {isPdf && pdfPreviewSrc ? (
            <iframe
              title={`Aperçu PDF — ${resolvedFilename}`}
              src={pdfPreviewSrc}
              className="doc-viewer__frame"
            />
          ) : isImage && objectUrl ? (
            <div className="doc-viewer__image-wrap">
              <img
                src={objectUrl}
                alt={`Aperçu de ${resolvedFilename}`}
                className="doc-viewer__image"
              />
            </div>
          ) : (
            <div className="doc-viewer__fallback">
              <FileTextIcon size={24} />
              <p>
                L’aperçu intégré n’est pas disponible pour ce format ({resolvedContentType}).
                Utilisez le bouton « Télécharger » pour consulter le fichier.
              </p>
              {objectUrl ? (
                <a
                  href={objectUrl}
                  download={resolvedFilename}
                  className="btn btn--primary btn--sm"
                >
                  Télécharger {resolvedFilename}
                </a>
              ) : null}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
