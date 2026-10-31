/* Upload a case.
 *
 * **Teevrix holds no case material and must be built so that it never can.**
 * The licence confirmation is required, recorded as who and when, and worded as
 * an attestation rather than a checkbox someone clicks past.
 *
 * Refusals are specific. A password-protected PDF, a file that is not a case
 * document, and one that is simply too long each get their own message saying
 * what to do — never "invalid file".
 */
import { useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'

import { Icon } from '../../components/Icons.jsx'
import {
  BTN_PRIMARY,
  BTN_SECONDARY,
  Card,
  ChoiceCards,
  Field,
  INPUT,
  PageHeader,
  Strip,
} from '../../components/ui.jsx'
import { useAuth } from '../../context/auth.js'
import { apiUpload } from '../../lib/api.js'
import { fileSize } from '../../lib/format.js'

const ACCEPT = '.pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document'

export default function CaseUploadPage() {
  const auth = useAuth()
  const navigate = useNavigate()
  const inputRef = useRef(null)

  const [file, setFile] = useState(null)
  const [dragging, setDragging] = useState(false)
  const [licence, setLicence] = useState(false)
  const [retention, setRetention] = useState(12)
  const [title, setTitle] = useState('')
  const [progress, setProgress] = useState(null)
  const [error, setError] = useState(null)

  function choose(next) {
    setFile(next || null)
    setError(null)
    if (next && !title) setTitle(next.name.replace(/\.(pdf|docx)$/i, ''))
  }

  async function submit(e) {
    e.preventDefault()
    if (!file || !licence) return
    setError(null)
    setProgress(0)

    const form = new FormData()
    form.append('file', file)
    form.append('licence_confirmed', 'true')
    form.append('retention_months', String(retention))
    if (title) form.append('title', title)

    try {
      const res = await apiUpload('/api/cases', form, {
        onProgress: ({ sent }) => setProgress(Math.round(sent * 100)),
      })
      navigate(`/cases/${res.case.id}`)
    } catch (err) {
      setProgress(null)
      setError(
        err.isNetworkError
          ? 'The server could not be reached, so nothing was uploaded.'
          : err.message,
      )
    }
  }

  const blocker = !file
    ? 'Choose a case document to continue.'
    : !licence
      ? 'Confirm the licence to continue.'
      : null

  return (
    <>
      <button
        type="button"
        className="mb-4 text-sm font-medium text-slate-500 hover:text-slate-700"
        onClick={() => navigate('/cases')}
      >
        ← Back to cases
      </button>
      <PageHeader title="Upload a case" lede="The document your school has licensed." />

      <form onSubmit={submit} className="max-w-3xl space-y-6">
        {error && <Strip tone="danger">{error}</Strip>}

        <Card
          title="The case document"
          subtitle="Teevrix holds no case material. A case stays inside your school, is never shared with another institution, and is stored encrypted."
        >
          <div
            onDragOver={(e) => {
              e.preventDefault()
              setDragging(true)
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={(e) => {
              e.preventDefault()
              setDragging(false)
              choose(e.dataTransfer.files?.[0])
            }}
            className={`rounded-lg border border-dashed px-6 py-9 text-center transition ${
              dragging ? 'border-blue-300 bg-blue-50' : 'border-slate-300 bg-slate-50'
            }`}
          >
            {file ? (
              <div className="flex items-center justify-center gap-3">
                <Icon name="doc" className="h-6 w-6 flex-none text-red-700" />
                <div className="min-w-0 text-left">
                  <div className="truncate text-sm font-medium text-slate-800">{file.name}</div>
                  <div className="tvx-nums text-xs text-slate-500">{fileSize(file.size)}</div>
                </div>
                <button
                  type="button"
                  className="text-sm font-medium text-primary underline"
                  onClick={() => choose(null)}
                >
                  Replace
                </button>
              </div>
            ) : (
              <>
                <Icon name="doc" className="mx-auto h-7 w-7 text-slate-400" />
                <p className="mt-2 text-sm font-medium text-slate-700">
                  Drop a PDF or Word file here
                </p>
                <p className="mt-1 text-xs text-slate-500">
                  Up to 40 MB. Stored encrypted and scoped to {auth.tenant?.name}.
                </p>
                <button
                  type="button"
                  className={`${BTN_SECONDARY} mt-3`}
                  onClick={() => inputRef.current?.click()}
                >
                  Choose a file
                </button>
              </>
            )}
            <input
              ref={inputRef}
              type="file"
              accept={ACCEPT}
              className="sr-only"
              onChange={(e) => {
                choose(e.target.files?.[0])
                // Reset, so choosing the same file twice still fires a change.
                e.target.value = ''
              }}
            />
          </div>

          {/* A PDF gets a vision pass over its exhibits; a Word file has
              nothing to look at, and the teacher should know before they
              upload rather than discover it on the review screen. */}
          {file && /\.docx$/i.test(file.name) && (
            <div className="mt-3">
              <Strip tone="quiet">
                Word documents have no fixed pages and no images to read, so exhibits that are
                pictures rather than tables cannot be transcribed. A PDF parses better.
              </Strip>
            </div>
          )}
        </Card>

        <Card title="Licence confirmation">
          <label className="flex cursor-pointer items-start gap-3">
            <input
              type="checkbox"
              className="mt-0.5 h-4 w-4 flex-none accent-blue-500"
              checked={licence}
              onChange={(e) => setLicence(e.target.checked)}
            />
            <span className="text-sm text-slate-700">
              I confirm that <strong>{auth.tenant?.name}</strong> holds a current licence for this
              case and that its use in this lab is permitted under the publisher’s terms.
            </span>
          </label>
          {licence && (
            <p className="mt-2 pl-7 text-xs text-slate-500">
              Recorded against your account when you upload.
            </p>
          )}
        </Card>

        <Card title="Title and retention">
          <div className="space-y-4">
            <Field label="Title" hint="What you and your students will see.">
              <input
                className={INPUT}
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="The case title"
              />
            </Field>
            <Field
              label="Retention"
              hint="Applies to the case file and every transcript taken against it, measured from when the lab’s window closes."
            >
              <ChoiceCards
                value={retention}
                onChange={setRetention}
                options={[
                  { value: 6, label: '6 months' },
                  { value: 12, label: '12 months' },
                  { value: 24, label: '24 months' },
                ]}
              />
            </Field>
          </div>
        </Card>

        <div className="flex items-center gap-3">
          <button type="submit" className={BTN_PRIMARY} disabled={!!blocker || progress !== null}>
            {progress !== null ? `Uploading… ${progress}%` : 'Upload and parse'}
          </button>
          {blocker && <span className="text-sm text-amber-700">{blocker}</span>}
        </div>
      </form>
    </>
  )
}
