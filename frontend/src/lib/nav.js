/* The navigation trees.
 *
 * **Nav is built here and passed into Sidebar as a prop**, never computed
 * inside it. That is load-bearing, and the reason is acharya-ai's: it keeps one
 * role's tree from being reachable from the other's code path, which is what
 * lets a student bundle stay free of faculty screens if the builds are ever
 * split.
 *
 * A group with no visible children is dropped rather than rendered empty.
 *
 * Labels are the design file's, verbatim: "Case Labs", "Create Case Lab",
 * "View My Labs", "Evaluations", "My Programme", "My Batches", "My Students".
 * The one change is Batches -> Cohorts, which is the MBA noun.
 */
import { can } from './auth.js'

export function buildFacultyNav(permissions) {
  const groups = [
    { path: '/', label: 'Dashboard', icon: 'home', end: true },
    {
      key: 'labs',
      label: 'Case Labs',
      icon: 'labs',
      defaultOpen: true,
      children: [
        can(permissions, 'case:upload') && { path: '/cases/new', label: 'Upload a Case' },
        can(permissions, 'case:view') && { path: '/cases', label: 'My Cases', end: true },
        can(permissions, 'assignment:manage') && { path: '/labs/new', label: 'Create Case Lab' },
        can(permissions, 'assignment:view') && { path: '/labs', label: 'View My Labs', end: true },
        can(permissions, 'evaluation:view') && { path: '/evaluations', label: 'Evaluations' },
      ].filter(Boolean),
    },
    {
      key: 'programme',
      label: 'My Programme',
      icon: 'people',
      defaultOpen: true,
      children: [
        can(permissions, 'cohort:view') && { path: '/cohorts', label: 'My Cohorts' },
        can(permissions, 'student:view') && { path: '/students', label: 'My Students' },
      ].filter(Boolean),
    },
  ]
  return groups.filter((g) => !g.children || g.children.length > 0)
}

/* Two items. The Build Brief: "Students get a plain list of their assignments.
 * No weakest-topics view, no progress cards." */
export function buildStudentNav() {
  return [
    { path: '/', label: 'My Assignments', icon: 'labs', end: true },
    { path: '/settings', label: 'Settings', icon: 'settings' },
  ]
}

/** The landing path, derived from the nav itself -- so it can never be a route
 *  the user would immediately be bounced out of. */
export function facultyLanding(permissions) {
  const flat = buildFacultyNav(permissions).flatMap((g) => (g.children ? g.children : [g]))
  return flat[0]?.path || '/'
}
