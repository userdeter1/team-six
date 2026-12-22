import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { type SubmitEvent, useId, useState } from 'react';

import { ApiError } from '@/shared/api/http';
import { ErrorState, LoadingState } from '@/shared/ui/StateViews';

import {
  ROLE_LABELS,
  type User,
  type UserRole,
  createAdminUser,
  createCompetenceAdmin,
  createDepartmentAdmin,
  listAdminUsers,
  listCompetencesAdmin,
  listDepartmentsAdmin,
  triggerAdminPasswordReset,
  updateAdminUser,
} from './api';
import { useAuth } from './authContext';

const ASSIGNABLE_ROLES: readonly UserRole[] = [
  'manager',
  'drh',
  'recruteur',
  'evaluateur_interne',
  'evaluateur',
  'admin',
];

const TRANSVERSE_NO_DEPARTMENT_ROLES: ReadonlySet<UserRole> = new Set(['drh', 'admin']);

interface CreatedCredentialsNotice {
  email: string;
  password: string;
  reason: string;
}

interface ResetLinkNotice {
  url: string;
  reason: string;
}

export function AdminUsersPanel() {
  const { user: currentUser } = useAuth();
  const queryClient = useQueryClient();
  const deptDatalistId = useId();

  const [tab, setTab] = useState<'users' | 'organisation'>('users');
  const [feedback, setFeedback] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [createdCredentials, setCreatedCredentials] = useState<CreatedCredentialsNotice | null>(
    null,
  );
  const [resetLinkNotice, setResetLinkNotice] = useState<ResetLinkNotice | null>(null);
  const [copiedNotice, setCopiedNotice] = useState(false);

  // Formulaire création utilisateur
  const [email, setEmail] = useState('');
  const [prenom, setPrenom] = useState('');
  const [nom, setNom] = useState('');
  const [role, setRole] = useState<UserRole>('recruteur');
  const [departmentInput, setDepartmentInput] = useState('');
  const [password, setPassword] = useState('');

  // Formulaire création département & compétence
  const [deptName, setDeptName] = useState('');
  const [deptLanguages, setDeptLanguages] = useState('Français, Anglais');
  const [compLabel, setCompLabel] = useState('');
  const [compCategory, setCompCategory] = useState('Technique');

  const usersQuery = useQuery({
    queryKey: ['admin', 'users'],
    queryFn: ({ signal }) => listAdminUsers(undefined, signal),
  });

  const departmentsQuery = useQuery({
    queryKey: ['admin', 'departments'],
    queryFn: ({ signal }) => listDepartmentsAdmin(signal),
  });

  const competencesQuery = useQuery({
    queryKey: ['admin', 'competences'],
    queryFn: ({ signal }) => listCompetencesAdmin(signal),
  });

  const createUserMutation = useMutation({
    mutationFn: createAdminUser,
    onSuccess: (created) => {
      setCopiedNotice(false);
      if (created.email_sent) {
        setFeedback(
          `Compte créé pour ${created.prenom} ${created.nom} (${created.email}) — les identifiants ont été envoyés par email.`,
        );
        setErrorMsg(null);
        setCreatedCredentials(null);
      } else {
        setFeedback(`Compte créé pour ${created.prenom} ${created.nom} (${created.email}).`);
        setErrorMsg(null);
        if (created.temporary_password) {
          setCreatedCredentials({
            email: created.email,
            password: created.temporary_password,
            reason:
              created.email_error ??
              'L’envoi automatique d’email n’a pas abouti. Transmettez ces identifiants au collaborateur.',
          });
        } else if (created.email_error) {
          setErrorMsg(created.email_error);
        }
      }
      setEmail('');
      setPrenom('');
      setNom('');
      setDepartmentInput('');
      setPassword('');
      void queryClient.invalidateQueries({ queryKey: ['admin', 'users'] });
      void queryClient.invalidateQueries({ queryKey: ['admin', 'departments'] });
    },
    onError: (err) => {
      setCreatedCredentials(null);
      setErrorMsg(err instanceof ApiError ? err.detail : 'Impossible de créer le compte.');
    },
  });

  const toggleActiveMutation = useMutation({
    mutationFn: ({ target, nextActif }: { target: User; nextActif: boolean }) =>
      updateAdminUser(target.id, { actif: nextActif }),
    onSuccess: (updated) => {
      setFeedback(
        `${updated.prenom} ${updated.nom} est maintenant ${updated.actif ? 'actif' : 'désactivé'}.`,
      );
      setErrorMsg(null);
      void queryClient.invalidateQueries({ queryKey: ['admin', 'users'] });
    },
    onError: (err) => {
      setErrorMsg(err instanceof ApiError ? err.detail : 'Mise à jour impossible.');
    },
  });

  const resetPwdMutation = useMutation({
    mutationFn: triggerAdminPasswordReset,
    onSuccess: (res) => {
      setFeedback(res.message);
      setErrorMsg(null);
      if (!res.email_sent && res.reset_url) {
        setResetLinkNotice({
          url: res.reset_url,
          reason:
            res.email_error ??
            'L’envoi automatique d’email n’a pas abouti. Copiez ce lien de réinitialisation sécurisé (valide 30 min).',
        });
      } else {
        setResetLinkNotice(null);
      }
    },
    onError: (err) => {
      setResetLinkNotice(null);
      setErrorMsg(err instanceof ApiError ? err.detail : 'Réinitialisation impossible.');
    },
  });

  const createDeptMutation = useMutation({
    mutationFn: createDepartmentAdmin,
    onSuccess: (dept) => {
      setFeedback(`Département « ${dept.nom} » créé.`);
      setErrorMsg(null);
      setDeptName('');
      void queryClient.invalidateQueries({ queryKey: ['admin', 'departments'] });
    },
    onError: (err) => {
      setErrorMsg(err instanceof ApiError ? err.detail : 'Impossible de créer le département.');
    },
  });

  const createCompMutation = useMutation({
    mutationFn: createCompetenceAdmin,
    onSuccess: (comp) => {
      setFeedback(`Compétence « ${comp.libelle} » ajoutée.`);
      setErrorMsg(null);
      setCompLabel('');
      void queryClient.invalidateQueries({ queryKey: ['admin', 'competences'] });
    },
    onError: (err) => {
      setErrorMsg(err instanceof ApiError ? err.detail : 'Impossible de créer la compétence.');
    },
  });

  const departments = departmentsQuery.data?.items ?? [];
  const deptNameById = new Map(departments.map((d) => [d.id, d.nom]));
  const availableRoles =
    currentUser?.role === 'admin'
      ? ASSIGNABLE_ROLES
      : ASSIGNABLE_ROLES.filter((r) => r !== 'admin');

  function handleCreateUser(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    setErrorMsg(null);
    setFeedback(null);
    setCreatedCredentials(null);

    const isTransverseRole = TRANSVERSE_NO_DEPARTMENT_ROLES.has(role);
    const trimmedDept = isTransverseRole ? '' : departmentInput.trim();
    const matchedDept = trimmedDept
      ? departments.find((d) => d.nom.toLowerCase() === trimmedDept.toLowerCase())
      : undefined;

    createUserMutation.mutate({
      email,
      nom,
      prenom,
      role,
      department_id: isTransverseRole ? null : matchedDept ? matchedDept.id : null,
      department_name: isTransverseRole ? null : !matchedDept && trimmedDept ? trimmedDept : null,
      password: password.trim() ? password : undefined,
      send_invitation_email: true,
    });
  }

  function handleCreateDepartment(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!deptName.trim()) return;
    createDeptMutation.mutate({
      nom: deptName.trim(),
      langues_defaut: deptLanguages
        .split(',')
        .map((item) => item.trim())
        .filter(Boolean),
    });
  }

  function handleCreateCompetence(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!compLabel.trim()) return;
    createCompMutation.mutate({
      libelle: compLabel.trim(),
      categorie: compCategory.trim() || null,
    });
  }

  function handleCopyCredentials() {
    if (!createdCredentials) return;
    const text = `Email : ${createdCredentials.email}\nMot de passe : ${createdCredentials.password}`;
    void navigator.clipboard.writeText(text).then(() => {
      setCopiedNotice(true);
    });
  }

  return (
    <section className="panel-stack" aria-label="Administration des comptes et de l'organisation">
      <div style={{ display: 'flex', gap: '0.5rem' }}>
        <button
          type="button"
          className={`btn btn--sm ${tab === 'users' ? 'btn--primary' : 'btn--ghost'}`}
          onClick={() => {
            setTab('users');
          }}
        >
          Utilisateurs ({usersQuery.data?.total ?? 0})
        </button>
        <button
          type="button"
          className={`btn btn--sm ${tab === 'organisation' ? 'btn--primary' : 'btn--ghost'}`}
          onClick={() => {
            setTab('organisation');
          }}
        >
          Départements & Compétences
        </button>
      </div>

      {feedback ? (
        <p
          role="status"
          style={{ fontSize: '0.85rem', color: 'var(--status-success-fg)', margin: 0 }}
        >
          {feedback}
        </p>
      ) : null}

      {errorMsg ? (
        <p role="alert" className="login-form__error" style={{ margin: 0 }}>
          {errorMsg}
        </p>
      ) : null}

      {createdCredentials ? (
        <div
          role="status"
          className="panel-card"
          style={{
            border: '1.5px solid var(--accent)',
            background: 'var(--bg-subtle)',
            display: 'flex',
            flexDirection: 'column',
            gap: '0.45rem',
          }}
        >
          <strong style={{ fontSize: '0.88rem' }}>
            Identifiants générés à transmettre au collaborateur
          </strong>
          <p style={{ margin: 0, fontSize: '0.8rem', color: 'var(--text-secondary)' }}>
            {createdCredentials.reason}
          </p>
          <div
            style={{
              fontFamily: 'monospace',
              fontSize: '0.86rem',
              padding: '0.55rem 0.7rem',
              borderRadius: '6px',
              background: 'var(--color-bg-surface)',
              border: '1px solid var(--border-subtle)',
            }}
          >
            <div>Email : {createdCredentials.email}</div>
            <div>Mot de passe : {createdCredentials.password}</div>
          </div>
          <div>
            <button
              type="button"
              className="btn btn--secondary btn--sm"
              onClick={handleCopyCredentials}
            >
              {copiedNotice ? 'Identifiants copiés ✓' : 'Copier les identifiants'}
            </button>
          </div>
        </div>
      ) : null}

      {resetLinkNotice ? (
        <div
          role="status"
          className="panel-card"
          style={{
            border: '1.5px solid var(--accent)',
            background: 'var(--bg-subtle)',
            display: 'flex',
            flexDirection: 'column',
            gap: '0.45rem',
          }}
        >
          <strong style={{ fontSize: '0.88rem' }}>
            Lien de réinitialisation à transmettre au collaborateur
          </strong>
          <p style={{ margin: 0, fontSize: '0.8rem', color: 'var(--text-secondary)' }}>
            {resetLinkNotice.reason}
          </p>
          <div
            style={{
              fontFamily: 'monospace',
              fontSize: '0.8rem',
              padding: '0.5rem 0.65rem',
              borderRadius: '6px',
              background: 'var(--color-bg-surface)',
              border: '1px solid var(--border-subtle)',
              wordBreak: 'break-all',
            }}
          >
            {resetLinkNotice.url}
          </div>
          <div>
            <button
              type="button"
              className="btn btn--secondary btn--sm"
              onClick={() => {
                void navigator.clipboard.writeText(resetLinkNotice.url);
              }}
            >
              Copier le lien
            </button>
          </div>
        </div>
      ) : null}

      {tab === 'users' ? (
        <>
          <form
            className="panel-card"
            style={{ display: 'flex', flexDirection: 'column', gap: '0.65rem' }}
            onSubmit={handleCreateUser}
          >
            <h3 className="panel-card__title">Créer un compte collaborateur</h3>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.5rem' }}>
              <input
                type="text"
                className="field__input"
                placeholder="Prénom"
                value={prenom}
                onChange={(e) => {
                  setPrenom(e.target.value);
                }}
                required
              />
              <input
                type="text"
                className="field__input"
                placeholder="Nom"
                value={nom}
                onChange={(e) => {
                  setNom(e.target.value);
                }}
                required
              />
            </div>
            <input
              type="email"
              className="field__input"
              placeholder="Email professionnel"
              value={email}
              onChange={(e) => {
                setEmail(e.target.value);
              }}
              required
            />
            <div
              style={{
                display: 'grid',
                gridTemplateColumns: TRANSVERSE_NO_DEPARTMENT_ROLES.has(role) ? '1fr' : '1fr 1fr',
                gap: '0.5rem',
              }}
            >
              <select
                className="field__input"
                aria-label="Rôle"
                value={role}
                onChange={(e) => {
                  const nextRole = e.target.value as UserRole;
                  setRole(nextRole);
                  if (TRANSVERSE_NO_DEPARTMENT_ROLES.has(nextRole)) {
                    setDepartmentInput('');
                  }
                }}
              >
                {availableRoles.map((r) => (
                  <option key={r} value={r}>
                    {ROLE_LABELS[r]}
                  </option>
                ))}
              </select>
              {TRANSVERSE_NO_DEPARTMENT_ROLES.has(role) ? (
                <p
                  style={{
                    margin: 0,
                    fontSize: '0.8rem',
                    color: 'var(--text-secondary)',
                  }}
                >
                  Rôle transverse : aucun département rattaché.
                </p>
              ) : (
                <div>
                  <input
                    type="text"
                    list={deptDatalistId}
                    className="field__input"
                    aria-label="Département"
                    placeholder="Département (choisir ou saisir)…"
                    value={departmentInput}
                    onChange={(e) => {
                      setDepartmentInput(e.target.value);
                    }}
                  />
                  <datalist id={deptDatalistId}>
                    {departments.map((dept) => (
                      <option key={dept.id} value={dept.nom} />
                    ))}
                  </datalist>
                </div>
              )}
            </div>
            <input
              type="password"
              className="field__input"
              placeholder="Mot de passe (optionnel — généré automatiquement et envoyé par email)"
              value={password}
              onChange={(e) => {
                setPassword(e.target.value);
              }}
            />
            <button
              type="submit"
              className="btn btn--primary btn--sm"
              disabled={createUserMutation.isPending}
            >
              {createUserMutation.isPending ? 'Création…' : 'Créer le compte'}
            </button>
          </form>

          <div
            className="panel-card"
            style={{ display: 'flex', flexDirection: 'column', gap: '0.65rem' }}
          >
            <h3 className="panel-card__title" style={{ margin: 0 }}>
              Comptes enregistrés ({usersQuery.data?.total ?? 0})
            </h3>

            {usersQuery.isLoading ? <LoadingState label="Chargement des comptes…" /> : null}
            {usersQuery.isError ? (
              <ErrorState
                title="Erreur de chargement"
                message="Impossible de récupérer la liste des comptes."
                onRetry={() => {
                  void usersQuery.refetch();
                }}
              />
            ) : null}

            <ul
              style={{
                listStyle: 'none',
                padding: 0,
                margin: 0,
                display: 'flex',
                flexDirection: 'column',
                gap: '0.5rem',
              }}
            >
              {(usersQuery.data?.items ?? []).map((item) => {
                const isSelf = item.id === currentUser?.id;
                return (
                  <li
                    key={item.id}
                    style={{
                      padding: '0.65rem',
                      borderRadius: '8px',
                      border: '1px solid var(--border-subtle)',
                      display: 'flex',
                      flexDirection: 'column',
                      gap: '0.35rem',
                      opacity: item.actif ? 1 : 0.65,
                    }}
                  >
                    <div
                      style={{
                        display: 'flex',
                        justifyContent: 'space-between',
                        alignItems: 'center',
                        gap: '0.5rem',
                      }}
                    >
                      <div>
                        <strong style={{ fontSize: '0.9rem' }}>
                          {item.prenom} {item.nom}
                        </strong>
                        <div style={{ fontSize: '0.8rem', color: 'var(--text-secondary)' }}>
                          {item.email}
                        </div>
                      </div>
                      <span className="topbar__role-pill">{ROLE_LABELS[item.role]}</span>
                    </div>
                    <div
                      style={{
                        display: 'flex',
                        justifyContent: 'space-between',
                        alignItems: 'center',
                        fontSize: '0.78rem',
                        color: 'var(--text-secondary)',
                      }}
                    >
                      <span>
                        {item.department_id
                          ? (deptNameById.get(item.department_id) ??
                            `Dép. #${String(item.department_id)}`)
                          : 'Transverse'}{' '}
                        · {item.actif ? 'Actif' : 'Désactivé'}
                      </span>
                      <div style={{ display: 'flex', gap: '0.35rem' }}>
                        <button
                          type="button"
                          className="btn btn--ghost btn--sm"
                          onClick={() => {
                            resetPwdMutation.mutate(item.id);
                          }}
                        >
                          Reset MDP
                        </button>
                        {!isSelf ? (
                          <button
                            type="button"
                            className="btn btn--ghost btn--sm"
                            onClick={() => {
                              toggleActiveMutation.mutate({ target: item, nextActif: !item.actif });
                            }}
                          >
                            {item.actif ? 'Désactiver' : 'Réactiver'}
                          </button>
                        ) : null}
                      </div>
                    </div>
                  </li>
                );
              })}
            </ul>
          </div>
        </>
      ) : (
        <>
          <form
            className="panel-card"
            style={{ display: 'flex', flexDirection: 'column', gap: '0.6rem' }}
            onSubmit={handleCreateDepartment}
          >
            <h3 className="panel-card__title">Départements ({departments.length})</h3>
            <input
              type="text"
              className="field__input"
              placeholder="Nom du département (ex. Ingénierie Plateforme)"
              value={deptName}
              onChange={(e) => {
                setDeptName(e.target.value);
              }}
              required
            />
            <input
              type="text"
              className="field__input"
              placeholder="Langues par défaut séparées par virgule"
              value={deptLanguages}
              onChange={(e) => {
                setDeptLanguages(e.target.value);
              }}
            />
            <button
              type="submit"
              className="btn btn--primary btn--sm"
              disabled={createDeptMutation.isPending}
            >
              Ajouter le département
            </button>
            <ul
              style={{
                listStyle: 'none',
                padding: 0,
                margin: '0.4rem 0 0',
                display: 'flex',
                flexDirection: 'column',
                gap: '0.3rem',
                fontSize: '0.85rem',
              }}
            >
              {departments.map((d) => (
                <li
                  key={d.id}
                  style={{
                    padding: '0.35rem 0.5rem',
                    background: 'var(--bg-subtle)',
                    borderRadius: '6px',
                  }}
                >
                  <strong>{d.nom}</strong>
                  {d.langues_defaut.length > 0 ? ` — ${d.langues_defaut.join(', ')}` : ''}
                </li>
              ))}
            </ul>
          </form>

          <form
            className="panel-card"
            style={{ display: 'flex', flexDirection: 'column', gap: '0.6rem' }}
            onSubmit={handleCreateCompetence}
          >
            <h3 className="panel-card__title">
              Référentiel Compétences ({competencesQuery.data?.length ?? 0})
            </h3>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.5rem' }}>
              <input
                type="text"
                className="field__input"
                placeholder="Compétence (ex. Python, SQL)"
                value={compLabel}
                onChange={(e) => {
                  setCompLabel(e.target.value);
                }}
                required
              />
              <input
                type="text"
                className="field__input"
                placeholder="Catégorie"
                value={compCategory}
                onChange={(e) => {
                  setCompCategory(e.target.value);
                }}
              />
            </div>
            <button
              type="submit"
              className="btn btn--primary btn--sm"
              disabled={createCompMutation.isPending}
            >
              Ajouter la compétence
            </button>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.35rem', marginTop: '0.3rem' }}>
              {(competencesQuery.data ?? []).map((comp) => (
                <span key={comp.id} className="topbar__role-pill">
                  {comp.libelle}
                </span>
              ))}
            </div>
          </form>
        </>
      )}
    </section>
  );
}
