import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { z } from 'zod';

import { useAuth } from '@/modules/auth';
import { ApiError, apiGet, getAccessToken } from '@/shared/api/http';
import { ErrorState, LoadingState } from '@/shared/ui/StateViews';

const channelKpiSchema = z.object({
  canal_source: z.string(),
  total: z.number().int(),
  preselectionnees: z.number().int(),
  retenues: z.number().int(),
});

const departmentKpiSchema = z.object({
  department_nom: z.string(),
  demandes: z.number().int(),
  offres: z.number().int(),
  candidatures: z.number().int(),
});

const analyticsOverviewSchema = z.object({
  total_demandes: z.number().int(),
  demandes_en_attente_drh: z.number().int(),
  total_offres: z.number().int(),
  offres_actives: z.number().int(),
  offres_cloturees: z.number().int(),
  total_candidatures: z.number().int(),
  total_entretiens: z.number().int(),
  total_evaluations: z.number().int(),
  candidatures_par_statut: z.record(z.string(), z.number().int()),
  offres_par_statut: z.record(z.string(), z.number().int()),
  par_canal: z.array(channelKpiSchema),
  par_departement: z.array(departmentKpiSchema),
});

async function downloadCsv(path: string, filename: string): Promise<void> {
  const token = getAccessToken();
  const response = await fetch(`/api${path}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : undefined,
  });
  if (!response.ok) {
    throw new ApiError(`Export impossible (${String(response.status)}).`, response.status, null);
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

export function AnalyticsDashboardPanel() {
  const { user } = useAuth();
  const [exportError, setExportError] = useState<string | null>(null);
  const [exporting, setExporting] = useState<string | null>(null);

  const overviewQuery = useQuery({
    queryKey: ['analytics', 'overview'],
    queryFn: ({ signal }) => apiGet('/analytics/overview', analyticsOverviewSchema, { signal }),
  });

  async function handleExport(kind: 'candidatures' | 'audit') {
    setExportError(null);
    setExporting(kind);
    try {
      if (kind === 'candidatures') {
        await downloadCsv('/analytics/export/candidatures.csv', 'candidatures_doxa.csv');
      } else {
        await downloadCsv('/analytics/export/audit.csv', 'audit_logs_doxa.csv');
      }
    } catch (err) {
      setExportError(err instanceof ApiError ? err.detail : 'Échec du téléchargement CSV.');
    } finally {
      setExporting(null);
    }
  }

  if (overviewQuery.isLoading) {
    return <LoadingState label="Calcul des indicateurs de recrutement…" />;
  }

  if (overviewQuery.isError || !overviewQuery.data) {
    return (
      <ErrorState
        title="Indicateurs indisponibles"
        message="Impossible de charger les statistiques de recrutement."
        onRetry={() => {
          void overviewQuery.refetch();
        }}
      />
    );
  }

  const data = overviewQuery.data;
  const maxChannel = Math.max(1, ...data.par_canal.map((c) => c.total));
  const canExportAudit = user?.role === 'drh' || user?.role === 'admin';

  return (
    <section className="panel-stack" aria-label="Tableau de bord KPI et exports">
      <div
        style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(2, minmax(0, 1fr))',
          gap: '0.6rem',
        }}
      >
        <div className="panel-card">
          <span style={{ fontSize: '0.78rem', color: 'var(--text-secondary)' }}>
            Offres actives
          </span>
          <strong style={{ display: 'block', fontSize: '1.4rem' }}>
            {data.offres_actives} / {data.total_offres}
          </strong>
        </div>
        <div className="panel-card">
          <span style={{ fontSize: '0.78rem', color: 'var(--text-secondary)' }}>Candidatures</span>
          <strong style={{ display: 'block', fontSize: '1.4rem' }}>
            {data.total_candidatures}
          </strong>
        </div>
        <div className="panel-card">
          <span style={{ fontSize: '0.78rem', color: 'var(--text-secondary)' }}>
            Demandes à traiter DRH
          </span>
          <strong style={{ display: 'block', fontSize: '1.4rem' }}>
            {data.demandes_en_attente_drh} / {data.total_demandes}
          </strong>
        </div>
        <div className="panel-card">
          <span style={{ fontSize: '0.78rem', color: 'var(--text-secondary)' }}>
            Entretiens · Évaluations
          </span>
          <strong style={{ display: 'block', fontSize: '1.4rem' }}>
            {data.total_entretiens} · {data.total_evaluations}
          </strong>
        </div>
      </div>

      <div
        className="panel-card"
        style={{ display: 'flex', flexDirection: 'column', gap: '0.55rem' }}
      >
        <h3 className="panel-card__title" style={{ margin: 0 }}>
          Performance par canal source
        </h3>
        {data.par_canal.length === 0 ? (
          <p style={{ fontSize: '0.84rem', color: 'var(--text-secondary)', margin: 0 }}>
            Aucune candidature enregistrée.
          </p>
        ) : (
          data.par_canal.map((item) => {
            const pct = Math.round((item.total / maxChannel) * 100);
            const conv =
              item.total > 0 ? Math.round((item.preselectionnees / item.total) * 100) : 0;
            return (
              <div
                key={item.canal_source}
                style={{ display: 'flex', flexDirection: 'column', gap: '0.2rem' }}
              >
                <div
                  style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.82rem' }}
                >
                  <strong>{item.canal_source}</strong>
                  <span>
                    {item.total} reçues · {conv}% présélection ({item.retenues} retenues)
                  </span>
                </div>
                <div
                  style={{
                    height: '6px',
                    background: 'var(--bg-subtle)',
                    borderRadius: '99px',
                    overflow: 'hidden',
                  }}
                >
                  <div
                    style={{
                      width: `${String(pct)}%`,
                      height: '100%',
                      background: 'var(--accent)',
                    }}
                  />
                </div>
              </div>
            );
          })
        )}
      </div>

      <div
        className="panel-card"
        style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem' }}
      >
        <h3 className="panel-card__title" style={{ margin: 0 }}>
          Volume par département
        </h3>
        <ul
          style={{
            listStyle: 'none',
            padding: 0,
            margin: 0,
            display: 'flex',
            flexDirection: 'column',
            gap: '0.35rem',
            fontSize: '0.84rem',
          }}
        >
          {data.par_departement.map((dept) => (
            <li
              key={dept.department_nom}
              style={{
                display: 'flex',
                justifyContent: 'space-between',
                padding: '0.4rem 0.55rem',
                borderRadius: '6px',
                background: 'var(--bg-subtle)',
              }}
            >
              <strong>{dept.department_nom}</strong>
              <span>
                {dept.demandes} dem. · {dept.offres} offres · {dept.candidatures} cand.
              </span>
            </li>
          ))}
        </ul>
      </div>

      <div
        className="panel-card"
        style={{ display: 'flex', flexDirection: 'column', gap: '0.55rem' }}
      >
        <h3 className="panel-card__title" style={{ margin: 0 }}>
          Exports Excel / CSV sécurisés
        </h3>
        {exportError ? (
          <p role="alert" className="login-form__error" style={{ margin: 0 }}>
            {exportError}
          </p>
        ) : null}
        <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
          <button
            type="button"
            className="btn btn--secondary btn--sm"
            disabled={exporting !== null}
            onClick={() => {
              void handleExport('candidatures');
            }}
          >
            {exporting === 'candidatures' ? 'Export…' : 'Exporter candidatures (.csv)'}
          </button>
          {canExportAudit ? (
            <button
              type="button"
              className="btn btn--secondary btn--sm"
              disabled={exporting !== null}
              onClick={() => {
                void handleExport('audit');
              }}
            >
              {exporting === 'audit' ? 'Export…' : 'Exporter journal d’audit (.csv)'}
            </button>
          ) : null}
        </div>
      </div>
    </section>
  );
}
