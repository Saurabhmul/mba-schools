/* The application: bootstrap, then one of two shells chosen by role.
 *
 * **The bootstrap distinguishes a network failure from a refusal.** A 401 means
 * "not signed in" and shows the login page; a dropped request means "we could
 * not ask" and retries with a backoff before showing an unreachable screen.
 * Collapsing the two would sign a student out mid-session the first time their
 * campus wifi blinked -- which is acharya-ai's reason for the same code.
 *
 * Phase 1B has no intelligence anywhere. The student lab below is the real
 * three-pane layout reading real seeded rows; its interaction layer arrives in
 * Phase 3. That is a clean seam: layout survives, behaviour is added.
 */
import { useCallback, useEffect, useState } from 'react'
import { BrowserRouter, Navigate, Route, Routes, useNavigate, useParams } from 'react-router-dom'

import Sidebar from './components/Sidebar.jsx'
import { Spinner, Strip } from './components/ui.jsx'
import { AuthContext, useAuth } from './context/auth.js'
import { EMPTY_AUTH, isFaculty, isStudent, normalizeAuth } from './lib/auth.js'
import { apiFetch } from './lib/api.js'
import { buildFacultyNav, buildStudentNav } from './lib/nav.js'
import LoginPage from './pages/LoginPage.jsx'
import AccountPage from './pages/faculty/AccountPage.jsx'
import CaseFlowPage from './pages/faculty/CaseFlowPage.jsx'
import CasesPage from './pages/faculty/CasesPage.jsx'
import CohortsPage from './pages/faculty/CohortsPage.jsx'
import DashboardPage from './pages/faculty/DashboardPage.jsx'
import EvaluationsPage from './pages/faculty/EvaluationsPage.jsx'
import InstitutionPage from './pages/faculty/InstitutionPage.jsx'
import ReportPage from './pages/faculty/ReportPage.jsx'
import StudentsPage from './pages/faculty/StudentsPage.jsx'
import AssignmentsPage from './pages/student/AssignmentsPage.jsx'
import SettingsPage from './pages/student/SettingsPage.jsx'
import StudentLabPage from './pages/student/StudentLabPage.jsx'

const BOOTSTRAP_BACKOFF = [400, 1200, 3000]

function Shell({ nav, children }) {
  const auth = useAuth()
  const navigate = useNavigate()

  async function signOut() {
    try {
      await apiFetch('/api/auth/logout', { method: 'POST' })
    } catch {
      /* Signing out locally regardless: the cookie is the server's to clear,
         and a failed call must not trap someone in a session. */
    }
    // A real navigation, so the heap goes with it rather than lingering with
    // another user's data in it.
    window.location.replace('/')
  }

  return (
    <div className="flex min-h-screen bg-slate-50">
      <Sidebar
        items={nav}
        tenantName={auth.tenant?.name}
        user={auth.user}
        onSignOut={signOut}
        onNavigate={() => navigate}
      />
      <main className="min-w-0 flex-1 md:ml-64">
        <div className="p-4 md:p-8">{children}</div>
      </main>
    </div>
  )
}

/* The old case-review and lab-console URLs, resolved onto the step of the
 * create flow that did their job. */
function ResumeCase() {
  const { caseId } = useParams()
  return <Navigate to={`/cases/new?case=${caseId}&step=2`} replace />
}

function ResumeLab() {
  const { assignmentId } = useParams()
  return <Navigate to={`/cases/new?lab=${assignmentId}&step=4`} replace />
}

export default function App() {
  const [auth, setAuth] = useState(EMPTY_AUTH)
  const [phase, setPhase] = useState('loading') // loading | unreachable | ready

  const load = useCallback(async () => {
    for (let attempt = 0; attempt <= BOOTSTRAP_BACKOFF.length; attempt += 1) {
      try {
        const payload = await apiFetch('/api/auth/me')
        setAuth(normalizeAuth(payload))
        setPhase('ready')
        return
      } catch (err) {
        if (!err.isNetworkError) {
          // A refusal. Nobody is signed in, which is a normal state.
          setAuth(EMPTY_AUTH)
          setPhase('ready')
          return
        }
        if (attempt === BOOTSTRAP_BACKOFF.length) {
          setPhase('unreachable')
          return
        }
        await new Promise((r) => setTimeout(r, BOOTSTRAP_BACKOFF[attempt]))
      }
    }
  }, [])

  useEffect(() => {
    // The one legitimate case for this rule's exception: a bootstrap fetch on
    // mount, whose every state write happens after an await. Restructuring it
    // to satisfy the lint statically would make the retry/backoff harder to
    // read without changing what runs.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    load()
  }, [load])

  if (phase === 'loading') {
    return (
      <div className="grid min-h-screen place-items-center bg-slate-50">
        <Spinner label="Loading the lab…" />
      </div>
    )
  }

  if (phase === 'unreachable') {
    return (
      <div className="grid min-h-screen place-items-center bg-slate-50 px-4">
        <div className="max-w-md">
          <Strip tone="caution">
            The server could not be reached. Your work is not lost — this page will work again
            once the connection returns.
          </Strip>
          <button
            type="button"
            className="mt-3 text-sm font-medium text-primary hover:text-primary-dark"
            onClick={() => {
              setPhase('loading')
              load()
            }}
          >
            Try again
          </button>
        </div>
      </div>
    )
  }

  if (!auth.user) {
    return <LoginPage onSignedIn={(payload) => setAuth(normalizeAuth(payload))} />
  }

  const value = { ...auth, refresh: load }

  return (
    <AuthContext.Provider value={value}>
      <BrowserRouter>
        {isStudent(auth) ? (
          <Shell nav={buildStudentNav()}>
            <Routes>
              <Route path="/" element={<AssignmentsPage />} />
              <Route path="/lab/:sessionId" element={<StudentLabPage />} />
              <Route path="/settings" element={<SettingsPage />} />
              <Route path="*" element={<Navigate to="/" replace />} />
            </Routes>
          </Shell>
        ) : isFaculty(auth) ? (
          <Shell nav={buildFacultyNav(auth.permissions)}>
            <Routes>
              <Route path="/" element={<DashboardPage />} />
              <Route path="/cases" element={<CasesPage />} />
              <Route path="/cases/new" element={<CaseFlowPage />} />
              {/* The four screens the create flow absorbed. Kept as redirects
                  rather than deleted: a teacher's bookmark, a link in an email
                  from last term and the browser's own history all still point
                  here, and landing on "page not found" would read as lost
                  work rather than a moved screen. */}
              <Route path="/cases/:caseId" element={<ResumeCase />} />
              <Route path="/labs" element={<Navigate to="/cases" replace />} />
              <Route path="/labs/new" element={<Navigate to="/cases/new" replace />} />
              <Route path="/labs/:assignmentId" element={<ResumeLab />} />
              <Route path="/evaluations" element={<EvaluationsPage />} />
              <Route path="/reports/:sessionId" element={<ReportPage />} />
              <Route path="/cohorts" element={<CohortsPage />} />
              <Route path="/students" element={<StudentsPage />} />
              <Route path="/institution" element={<InstitutionPage />} />
              <Route path="/account" element={<AccountPage />} />
              <Route path="*" element={<Navigate to="/" replace />} />
            </Routes>
          </Shell>
        ) : (
          <div className="grid min-h-screen place-items-center px-4">
            <Strip tone="caution">This account has no access to the lab.</Strip>
          </div>
        )}
      </BrowserRouter>
    </AuthContext.Provider>
  )
}
