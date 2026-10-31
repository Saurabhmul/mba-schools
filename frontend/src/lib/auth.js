/* The session payload, normalised once.
 *
 * `permissions` becomes a Set, because every caller asks "do I have this one".
 * Everything else is **passed through verbatim** -- acharya-ai's note on the
 * same function records why: a hand-copied key list once silently dropped a
 * flag, and nobody noticed until a feature was invisible for one tenant.
 */
export const EMPTY_AUTH = {
  user: null,
  tenant: null,
  permissions: new Set(),
  isPlatformActor: false,
  forcePasswordChange: false,
}

export function normalizeAuth(payload) {
  if (!payload || !payload.user) return EMPTY_AUTH
  return {
    ...payload,
    user: payload.user,
    tenant: payload.tenant ?? null,
    permissions: new Set(payload.permissions || []),
    isPlatformActor: Boolean(payload.is_platform_actor),
    forcePasswordChange: Boolean(payload.force_password_change),
  }
}

/** Accepts a Set or an Array, so a caller never has to know which it holds. */
export function can(permissions, permission) {
  if (!permissions) return false
  return permissions instanceof Set ? permissions.has(permission) : permissions.includes(permission)
}

export const isStudent = (auth) => auth?.user?.role === 'student'
export const isFaculty = (auth) =>
  ['faculty', 'university_admin', 'platform_admin'].includes(auth?.user?.role)
