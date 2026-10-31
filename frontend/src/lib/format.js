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
