/* The school's settings. One section so far: exam conditions.
 *
 * **Why this screen exists.** Exam conditions used to be a per-case switch,
 * off by default, sitting below the fold of the last step of the case wizard,
 * and named on no other screen in the product. Three cases were built and
 * published believing they were proctored; none of them was, and there was no
 * surface anywhere that would have said so. A default a teacher sets once, in
 * a place they can go back and look at, is the fix for that -- the per-case
 * switch stays, for the case that needs to differ.
 *
 * **It is a default, not a policy, and the screen says so.** What is saved
 * here seeds a new case and has no authority afterwards: the case keeps its
 * own copy, and a session freezes the case's copy when a student starts. A
 * teacher must not read this and believe they have just changed the rules for
 * a student who is mid-case, because they have not, and that is the property
 * that makes an appeal answerable.
 *
 * No tab strip. There is one section; a bar of one tab is furniture that says
 * nothing. It goes in when there is a second thing to put beside it.
 */
import { useCallback, useEffect, useRef, useState } from 'react'

import { BTN_PRIMARY, Card, ControlRow, PageHeader, Spinner, Strip } from '../../components/ui.jsx'
import { apiFetch } from '../../lib/api.js'

export default function InstitutionPage() {
  const [data, setData] = useState(null)
  const [recording, setRecording] = useState(false)
  const [autoSubmit, setAutoSubmit] = useState(false)
  const [awayLimit, setAwayLimit] = useState(false)
  const [state, setState] = useState({ error: null, busy: false })
  /* A transient confirmation beside the button, as the reference does it --
   * not a banner that stays until something else dismisses it. Once the
   * button has gone back to disabled, "saved" is already what the screen
   * says; a standing strip would be repeating it. */
  const [flash, setFlash] = useState('')
  const flashTimer = useRef(null)
  useEffect(() => () => clearTimeout(flashTimer.current), [])

  /* Fetched here rather than through useApi because the response seeds two
   * pieces of form state, and every write happens in the promise callback --
   * a setState run synchronously in an effect body cascades, and React's own
   * lint rejects it. */
  const load = useCallback(() => {
    let ignore = false
    apiFetch('/api/institution/settings')
      .then((d) => {
        if (ignore) return
        setData(d)
        setRecording(!!d.exam_conditions.integrity_recording)
        setAutoSubmit(!!d.exam_conditions.integrity_auto_submit)
        setAwayLimit(!!d.exam_conditions.integrity_away_limit)
      })
      .catch((err) => {
        if (!ignore) setState((s) => ({ ...s, error: err.message }))
      })
    return () => {
      ignore = true
    }
  }, [])

  useEffect(load, [load])

  const dirty =
    !!data &&
    (recording !== !!data.exam_conditions.integrity_recording ||
      autoSubmit !== !!data.exam_conditions.integrity_auto_submit ||
      awayLimit !== !!data.exam_conditions.integrity_away_limit)

  async function save() {
    setState({ error: null, busy: true })
    try {
      const d = await apiFetch('/api/institution/settings/exam-conditions', {
        method: 'PUT',
        body: {
          integrity_recording: recording,
          integrity_auto_submit: autoSubmit,
          integrity_away_limit: awayLimit,
        },
      })
      /* Seeded from what came BACK, not from what was sent. The server applies
       * the invariant -- auto-submit cannot survive recording being turned off
       * -- so trusting the draft would leave the screen showing a pair the
       * database does not hold, and the button would stay dirty for ever. */
      setData(d)
      setRecording(!!d.exam_conditions.integrity_recording)
      setAutoSubmit(!!d.exam_conditions.integrity_auto_submit)
      setAwayLimit(!!d.exam_conditions.integrity_away_limit)
      setState({ error: null, busy: false })
      setFlash('Saved')
      clearTimeout(flashTimer.current)
      flashTimer.current = setTimeout(() => setFlash(''), 2600)
    } catch (err) {
      setState({ error: err.message, busy: false })
    }
  }

  if (!data) return state.error ? <Strip tone="danger">{state.error}</Strip> : <Spinner />

  const readOnly = !data.can_manage

  return (
    <>
      <PageHeader
        title="Institute Configurations"
        lede={`How cases are sat at ${data.institution.name}.`}
      />

      {/* Full width, like every other screen in this console. The two pages
          under Administration were the only ones capped, and on a laptop that
          left a column of settings in a third of the window. */}
      <div className="space-y-6">
        {state.error && <Strip tone="danger">{state.error}</Strip>}

        <Card
          title="Exam conditions"
          subtitle="The default for a new case. Each case keeps its own switches, so you can still change one case without changing the rest."
          right={
            !readOnly && (
              /* **Disabled until something has actually changed**, and sitting
                 in the header beside what it saves -- the pattern the exam
                 product uses, and the reason is that a Save button that is
                 always live says nothing about whether the screen in front of
                 you matches the database. The flash is transient: once the
                 button greys out again, "saved" is what the screen already
                 says. */
              <div className="flex flex-none items-center gap-3">
                {flash && (
                  <span className="text-sm font-medium text-green-700">&#10003; {flash}</span>
                )}
                <button
                  type="button"
                  className={BTN_PRIMARY}
                  onClick={save}
                  disabled={state.busy || !dirty}
                >
                  {state.busy ? 'Saving…' : 'Save changes'}
                </button>
              </div>
            )
          }
        >
          <ControlRow
            label="Record when a student leaves the case"
            description="The case opens full screen, and pasting and right click are turned off. Every time a student moves away from the page it is timed and recorded, and you see a line per student on their report. Nothing is judged for you."
            checked={recording}
            disabled={readOnly}
            onChange={(v) => {
              setRecording(v)
              if (!v) {
                setAutoSubmit(false)
                setAwayLimit(false)
              }
              setFlash('')
            }}
          />
          <ControlRow
            label="Submit automatically after two warnings"
            description="On a laptop: the first two departures warn the student, and the third submits their session as it stands. Phones and tablets are never warned and never auto-submitted — a call is not cheating — but they are still recorded."
            checked={autoSubmit}
            disabled={readOnly || !recording}
            onChange={(v) => {
              setAutoSubmit(v)
              if (!v) setAwayLimit(false)
              setFlash('')
            }}
          />
          <ControlRow
            label={`Submit after ${Math.round((data.max_away_seconds || 300) / 60)} minutes away in total`}
            description="Strikes count how often a student left, never how long — one long trip to another tab costs a single strike. This adds every departure's time together, and when the total is spent the session is submitted. Short blips never add up. Closing a laptop counts as time away, and students are told so before they begin."
            checked={awayLimit}
            disabled={readOnly || !autoSubmit}
            onChange={(v) => {
              setAwayLimit(v)
              setFlash('')
            }}
          />

          <div className="mt-4 space-y-1.5 border-t border-slate-100 pt-4 text-xs text-slate-500">
            {/* Said plainly, because the honest limit of this screen is the
                thing a teacher is most likely to get wrong about it. */}
            <p>
              Applies to cases you create after saving. Cases already published, and students
              already working, keep what they started under.
            </p>
            <p>
              This sees another tab, window or app on the same laptop. It cannot see a second
              device, and a student is told what is recorded before they begin.
            </p>
            {readOnly && (
              <p>You can see this but not change it. Ask an administrator at your institution.</p>
            )}
          </div>
        </Card>
      </div>
    </>
  )
}
