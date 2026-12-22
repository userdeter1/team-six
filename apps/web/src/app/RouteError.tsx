import { isRouteErrorResponse, useRouteError } from 'react-router';

import { ErrorState } from '@/shared/ui/StateViews';

/** Frontière d'erreur de l'interface : toute erreur de rendu ou de route aboutit ici. */
export function RouteError() {
  const error = useRouteError();
  const notFound = isRouteErrorResponse(error) && error.status === 404;

  if (!notFound) {
    console.error(error);
  }

  return (
    <main className="route-error-page">
      <ErrorState
        title={notFound ? 'Page introuvable' : 'Une erreur est survenue'}
        message={
          notFound
            ? 'La ressource demandée n’existe pas ou a été déplacée.'
            : 'L’interface a rencontré un problème inattendu.'
        }
        retryLabel="Revenir à l’accueil"
        onRetry={() => {
          window.location.assign('/');
        }}
      />
    </main>
  );
}
