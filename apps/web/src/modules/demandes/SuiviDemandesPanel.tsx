import { useQuery } from '@tanstack/react-query';
import { z } from 'zod';

import { apiGet } from '@/shared/api/http';
import { CalendarIcon, ClipboardCheckIcon, FileTextIcon, UsersIcon } from '@/shared/ui/Icons';
import { EmptyState, ErrorState, LoadingState } from '@/shared/ui/StateViews';
import { StatusBadge } from '@/shared/ui/StatusBadge';

import { NineStepTimeline } from './NineStepTimeline';
import { demandeStatusSchema } from './schemas';

const demandeSuiviItemSchema = z.object({
  demande_id: z.number().int(),
  intitule: z.string(),
  department_nom: z.string().nullable().optional(),
  statut_demande: demandeStatusSchema,
  statut_libelle: z.string(),
  etape_courante: z.number().int().min(1).max(9),
  etape_libelle: z.string(),
  nb_postes: z.number().int(),
  version_courante: z.number().int(),
  created_at: z.string(),
  offre_id: z.number().int().nullable().optional(),
  offre_statut: z.string().nullable().optional(),
  precisions_en_attente: z.number().int().default(0),
  candidatures_total: z.number().int().nullable().optional(),
  candidatures_preselectionnees: z.number().int().nullable().optional(),
  entretiens_total: z.number().int().nullable().optional(),
  entretiens_confirmes: z.number().int().nullable().optional(),
  entretiens_a_reprogrammer: z.number().int().nullable().optional(),
  role_resume: z.string(),
});

const demandeSuiviListSchema = z.object({
  role: z.string(),
  scope_description: z.string(),
  items: z.array(demandeSuiviItemSchema),
  total: z.number().int(),
});

type DemandeSuiviItem = z.infer<typeof demandeSuiviItemSchema>;

function timelineToneForItem(item: DemandeSuiviItem) {
  if (item.statut_demande === 'REFUSEE' || item.offre_statut === 'CLOTUREE_SANS_SUITE') {
    return 'danger' as const;
  }
  if (
    item.statut_demande === 'PRECISION_DEMANDEE' ||
    item.offre_statut === 'REVISION_STRATEGIE_DEMANDEE' ||
    item.offre_statut === 'DESACCORD_A_ARBITRER' ||
    (item.entretiens_a_reprogrammer ?? 0) > 0
  ) {
    return 'warning' as const;
  }
  if (item.offre_statut === 'CLOTUREE_RETENUE') {
    return 'success' as const;
  }
  return 'accent' as const;
}

export function SuiviDemandesPanel() {
  const suiviQuery = useQuery({
    queryKey: ['demandes', 'suivi'],
    queryFn: ({ signal }) => apiGet('/demandes/suivi', demandeSuiviListSchema, { signal }),
    staleTime: 10_000,
  });

  if (suiviQuery.isPending) {
    return <LoadingState label="Chargement du suivi des demandes…" compact />;
  }

  if (suiviQuery.isError) {
    return (
      <ErrorState
        title="Suivi indisponible"
        message="Impossible de charger le suivi des demandes pour votre rôle."
        onRetry={() => {
          void suiviQuery.refetch();
        }}
      />
    );
  }

  const data = suiviQuery.data;

  return (
    <section className="drh-panel" aria-label="Suivi des demandes de recrutement">
      <div className="drh-panel__intro">
        <p className="drh-muted">{data.scope_description}</p>
        <div className="drh-kpi-strip">
          <span className="drh-kpi-pill">
            <strong>{data.total}</strong> dossier{data.total > 1 ? 's' : ''} suivi
            {data.total > 1 ? 's' : ''}
          </span>
        </div>
      </div>

      {data.items.length === 0 ? (
        <EmptyState
          icon={<FileTextIcon size={20} />}
          title="Aucune demande dans votre périmètre"
          description="Les demandes et campagnes de recrutement autorisées pour votre rôle apparaîtront ici en temps réel."
        />
      ) : (
        <ul className="drh-list" aria-label="Liste du suivi des demandes">
          {data.items.map((item) => (
            <li key={item.demande_id} className="eval-plan-card">
              <div className="drh-list-card__top">
                <div>
                  <div className="drh-detail-card__eyebrow">
                    <span>Demande #{item.demande_id}</span>
                    {item.department_nom ? <span>{item.department_nom}</span> : null}
                    <span>
                      {item.nb_postes} poste{item.nb_postes > 1 ? 's' : ''}
                    </span>
                    <span>v{item.version_courante}</span>
                  </div>
                  <strong className="drh-list-card__title">{item.intitule}</strong>
                </div>
                <StatusBadge status={item.offre_statut ?? item.statut_demande} />
              </div>

              <NineStepTimeline
                currentStep={item.etape_courante}
                tone={timelineToneForItem(item)}
                compact
              />

              <p className="drh-muted" style={{ margin: '0.25rem 0 0' }}>
                {item.role_resume}
              </p>

              <div className="eval-badges-row">
                <span className="drh-chip">
                  <ClipboardCheckIcon size={12} /> Étape {item.etape_courante}/9 ·{' '}
                  {item.etape_libelle}
                </span>
                {item.precisions_en_attente > 0 ? (
                  <span className="eval-flag-pill eval-flag-pill--danger">
                    {item.precisions_en_attente} précision
                    {item.precisions_en_attente > 1 ? 's' : ''} en attente
                  </span>
                ) : null}
                {item.candidatures_total !== null && item.candidatures_total !== undefined ? (
                  <span className="drh-chip">
                    <UsersIcon size={12} /> {item.candidatures_total} CV (
                    {item.candidatures_preselectionnees ?? 0} présél.)
                  </span>
                ) : null}
                {item.entretiens_total !== null && item.entretiens_total !== undefined ? (
                  <span className="drh-chip">
                    <CalendarIcon size={12} /> {item.entretiens_total} entretien
                    {item.entretiens_total > 1 ? 's' : ''} ({item.entretiens_confirmes ?? 0}{' '}
                    confirmé{(item.entretiens_confirmes ?? 0) > 1 ? 's' : ''})
                  </span>
                ) : null}
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
