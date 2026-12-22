import { useHealth } from './api';

export function HealthStatus() {
  const { data, isPending, isError } = useHealth();

  if (isPending) {
    return <p role="status">Vérification de l’API…</p>;
  }
  if (isError) {
    return (
      <p role="status" data-state="error">
        API injoignable.
      </p>
    );
  }
  if (data.status === 'degraded') {
    return (
      <p role="status" data-state="degraded">
        API démarrée, base de données injoignable.
      </p>
    );
  }
  return (
    <p role="status" data-state="ok">
      API et base de données opérationnelles.
    </p>
  );
}
