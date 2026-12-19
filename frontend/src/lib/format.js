/* Formatting helpers shared across screens. */

/** A file size a person can read.
 *
 * "0.0 MB" for a 51 KB file is technically true and useless. Below a megabyte
 * this says KB; above it, MB to one decimal.
 */
export function fileSize(bytes) {
  if (!bytes && bytes !== 0) return '—'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

/** "3 questions" / "1 question" -- the plural most of these screens need. */
export function plural(n, one, many) {
  return `${n} ${n === 1 ? one : many || `${one}s`}`
}

/** A length of time in full words: "7 sec", "2 min 14 sec", "5 min".
 *
 * Never rounded: 4 min 59 sec read as "4 min" tells a student they have a
 * minute left when they have one second. Fractions are dropped, negatives and
 * missing values read as zero.
 */
export function formatDuration(seconds) {
  const total = Math.max(Math.floor(Number(seconds) || 0), 0)
  const m = Math.floor(total / 60)
  const s = total % 60
  if (m === 0) return `${s} sec`
  return s === 0 ? `${m} min` : `${m} min ${s} sec`
}
