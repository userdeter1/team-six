import type { z } from 'zod';

/** Type utilitaire partagé pour extraire le type inféré d'un schéma Zod. */
export type SchemaOutput<T extends z.ZodType> = z.infer<T>;
