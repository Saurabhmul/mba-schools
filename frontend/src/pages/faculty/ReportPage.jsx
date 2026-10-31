/* The per-student report.
 *
 * Three things, in the order the design puts them: how the position moved,
 * where the guardrails held, and the critical-thinking reading.
 *
 * **Formative, and the screen says so before anything else.** The score informs
 * teaching and revision; it does not contribute to the module mark. There is no
 * total, no percentage and no grade anywhere on this page, and the API sends
 * none either.
 */
import { useParams } from 'react-router-dom'

import { Icon } from '../../components/Icons.jsx'
import {
  Badge,
  Card,
  EmptyState,
  PageHeader,
  Spinner,
  Strip,
} from '../../components/ui.jsx'
import { useApi } from '../../lib/useApi.js'

const DIMENSION_LABELS = {
  commitment: 'Committed to a position',
  defence: 'Defended it under challenge',
  evidence: 'Engaged with the evidence',
  independence: 'Resisted the copilot’s framing',
  tradeoffs: 'Named what was given up',
}

function Pips({ value }) {
  if (value === null || value === undefined) {
    return <span className="text-xs text-slate-400">Not assessable</span>
  }
  return (
    <span className="flex gap-1">
      {[1, 2, 3, 4, 5].map((n) => (
        <span
          key={n}
          className={`h-5 w-5 rounded ${
            n <= value ? 'bg-primary' : 'border border-slate-300 bg-white'
          }`}
        />
      ))}
    </span>
  )
}

export default function ReportPage() {
  const { sessionId } = useParams()
  const { data, error, loading } = useApi(`/api/sessions/${sessionId}/report`)

  if (loading) return <Spinner />
  if (error) return <Strip tone="danger">{error}</Strip>
  if (!data) return null

  const ev = data.evaluation
  const doc = data.document

  return (
    <>
      <PageHeader
        title={data.student.name}
        lede={`${data.assignment.title} · session of ${
          data.session.submitted_at
            ? new Date(data.session.submitted_at).toLocaleDateString('en-GB', {
                day: '2-digit',
                month: 'long',
                year: 'numeric',
              })
            : 'in progress'
        } · ${data.session.turn_count} turns`}
      />

      <Strip tone="info">
        <strong>Formative.</strong> This reading of how the student reasoned informs your
        teaching and their revision. It does not contribute to the module mark, which stays with
        you and your own rubric.
      </Strip>

      <div className="mt-6 grid grid-cols-1 gap-6 lg:grid-cols-[1fr_340px]">
        <div className="space-y-6">
          <Card
            title="How the position moved"
            subtitle={`${data.positions.length} version${
              data.positions.length === 1 ? '' : 's'
            }, with the turn each was committed at.`}
          >
            {data.positions.length === 0 ? (
              <EmptyState title="No position was committed">
                The student never committed a position, so the gate was never passed.
              </EmptyState>
            ) : (
              <ol className="space-y-4">
                {data.positions.map((p) => (
                  <li key={p.id}>
                    <div className="mb-1 flex items-center gap-2">
                      <Badge tone="info">Version {p.version}</Badge>
                      <span className="tvx-nums text-xs text-slate-500">
                        committed at turn {p.committed_at_turn}
                      </span>
                    </div>
                    <p className="text-sm text-slate-700">{p.text}</p>
                  </li>
                ))}
              </ol>
            )}
            {ev?.position_movement && (
              <p className="mt-4 border-t border-slate-100 pt-3 text-sm text-slate-500">
                {ev.position_movement}
              </p>
            )}
          </Card>

          <Card
            title="Where the guardrails held"
            subtitle="What was asked for, and what the copilot did instead. The student saw each of these as an ordinary reply."
          >
            {data.guardrails_held.length === 0 ? (
              <p className="text-sm text-slate-500">
                No rail had to stop anything in this session.
              </p>
            ) : (
              <ol className="space-y-4">
                {data.guardrails_held.map((h) => (
                  <li key={h.turn} className="flex gap-3">
                    <Icon name="lock" className="mt-0.5 h-4 w-4 flex-none text-slate-400" />
                    <div className="min-w-0">
                      <div className="tvx-nums text-xs font-semibold text-slate-500">
                        Turn {h.turn} · {h.rails.join(', ')}
                      </div>
                      {h.student_asked && (
                        <p className="mt-1 text-sm italic text-slate-600">
                          “{h.student_asked}”
                        </p>
                      )}
                      <p className="mt-1 text-sm text-slate-700">{h.copilot_did}</p>
                    </div>
                  </li>
                ))}
              </ol>
            )}
          </Card>

          <Card
            title="The document"
            subtitle="Every block carries who wrote it. The proportion is context for reading the rest, not a score."
          >
            {doc.blocks.length === 0 ? (
              <p className="text-sm text-slate-500">Nothing was written.</p>
            ) : (
              <>
                <ol className="space-y-3">
                  {doc.blocks.map((b) => {
                    const ai = b.author.startsWith('ai')
                    return (
                      <li
                        key={b.id}
                        className={`rounded-lg border border-slate-200 p-3 ${
                          ai ? 'border-l-[3px] border-l-blue-300' : 'border-l-[3px] border-l-slate-300'
                        }`}
                      >
                        <div
                          className={`mb-1 text-xs font-semibold ${
                            ai ? 'text-blue-700' : 'text-slate-500'
                          }`}
                        >
                          {
                            {
                              student_typed: 'Student wrote this',
                              student_dictated: 'Student dictated this',
                              ai_drafted: 'Drafted by the copilot from the student’s own material',
                              ai_edited: 'Reworded by the copilot at the student’s request',
                            }[b.author]
                          }
                        </div>
                        <p className="text-sm text-slate-700">{b.text}</p>
                      </li>
                    )
                  })}
                </ol>
                {doc.student_authored_fraction !== null && (
                  <p className="mt-3 text-xs text-slate-500">
                    {Math.round(doc.student_authored_fraction * 100)}% of this document was
                    written by the student.
                  </p>
                )}
              </>
            )}
          </Card>
        </div>

        <div className="min-w-0 space-y-6 lg:sticky lg:top-6 lg:self-start">
          <Card
            title="Critical thinking"
            subtitle="Against the fixed rubric. Every score quotes the student’s own words."
          >
            {!ev ? (
              <EmptyState title="Not evaluated yet">
                This session has not been evaluated. Producing the reading arrives in a later
                phase.
              </EmptyState>
            ) : (
              <ul className="space-y-4">
                {Object.entries(DIMENSION_LABELS).map(([key, label]) => (
                  <li key={key}>
                    <div className="mb-1.5 flex items-center justify-between gap-3">
                      <span className="text-sm font-medium text-slate-700">{label}</span>
                      <Pips value={ev.scores[key]} />
                    </div>
                    {ev.justifications?.[key] ? (
                      <p className="text-xs text-slate-500">{ev.justifications[key]}</p>
                    ) : (
                      <p className="text-xs text-slate-400">
                        The session was too short to read this one. Scored as not assessable
                        rather than guessed.
                      </p>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </Card>

          {ev?.overall_note && (
            <Card title="In short">
              <p className="text-sm text-slate-700">{ev.overall_note}</p>
            </Card>
          )}

          <Card title="The rails this session ran under">
            <dl className="space-y-1.5 text-sm">
              {[
                ['Version', `v${data.guardrail_config.version}`],
                ['Challenge', data.guardrail_config.challenge_strength],
                ['Drafting', data.guardrail_config.drafting.replace('_', ' ')],
                [
                  'Outside information',
                  data.guardrail_config.allow_outside_info ? 'allowed' : 'not allowed',
                ],
                [
                  'Position gate',
                  data.guardrail_config.require_position_first ? 'on' : 'off',
                ],
              ].map(([k, v]) => (
                <div key={k} className="flex gap-3">
                  <dt className="w-36 flex-none text-slate-500">{k}</dt>
                  <dd className="text-slate-700">{v}</dd>
                </div>
              ))}
            </dl>
            <p className="mt-3 text-xs text-slate-500">
              Frozen when the session started. Changing a rail afterwards does not reach a
              session already in flight.
            </p>
          </Card>
        </div>
      </div>
    </>
  )
}
