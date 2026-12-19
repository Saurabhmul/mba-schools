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
 * **Three items under Cases, not five.** The earlier tree split one job across
 * four of them -- upload a case, review the parse, create a lab, view the labs
 * -- and a teacher who had uploaded a document had no way of knowing that three
 * more screens stood between them and a cohort. Uploading, reviewing, choosing
 * the question, setting the rails and assigning are one flow and now live on
 * one screen. Everything that flow has produced, at whatever stage it stopped,
 * is one list.
 *
 * **The word "lab" is gone from the interface.** A case and the exercise set on
 * it were two nouns for what a teacher does once, and the distinction was ours
 * rather than theirs. The API, the models and the tables still say assignment
 * and lab; nothing a teacher reads does.
 */
import { can } from './auth.js'

export function buildFacultyNav(permissions) {
  const groups = [
    { path: '/', label: 'Dashboard', icon: 'home', end: true },
    {
      key: 'cases',
      label: 'My Teachings',
      icon: 'labs',
      defaultOpen: true,
      children: [
        // Creating needs both halves of what used to be two screens, so it
        // takes the stricter of the two permissions rather than either.
        can(permissions, 'case:upload') &&
          can(permissions, 'assignment:manage') && { path: '/cases/new', label: 'Create a Case' },
        can(permissions, 'assignment:view') && { path: '/cases', label: 'View Cases', end: true },
        can(permissions, 'evaluation:view') && { path: '/evaluations', label: 'Evaluations' },
      ].filter(Boolean),
    },
    {
      key: 'programme',
      label: 'My Classroom',
      icon: 'people',
      defaultOpen: true,
      children: [
        can(permissions, 'cohort:view') && { path: '/cohorts', label: 'My Batches' },
        can(permissions, 'student:view') && { path: '/students', label: 'My Students' },
      ].filter(Boolean),
    },
    {
      /* Administration. Closed by default, unlike the two above: it is where a
       * teacher goes once to set something up, not where they work.
       *
       * Exam conditions live here as well as on the case wizard, and that is
       * deliberate rather than duplication. On the wizard they are this case's
       * switches; here they are the school's default, which every case created
       * afterwards starts from. A teacher who wants proctored cases sets it
       * once instead of remembering a switch every time -- which is exactly
       * what went wrong before this screen existed. */
      key: 'administration',
      label: 'Administration',
      icon: 'settings',
      children: [
        can(permissions, 'tenant:settings:view') && {
          path: '/institution',
          label: 'Institute Configurations',
        },
        { path: '/account', label: 'Change Password' },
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
