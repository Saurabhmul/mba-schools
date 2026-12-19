import { describe, expect, it } from 'vitest'

import { formatDuration } from './format.js'

describe('formatDuration', () => {
  it('says seconds in full words', () => {
    expect(formatDuration(0)).toBe('0 sec')
    expect(formatDuration(7)).toBe('7 sec')
    expect(formatDuration(59)).toBe('59 sec')
  })

  it('drops the seconds on a whole minute', () => {
    expect(formatDuration(60)).toBe('1 min')
    expect(formatDuration(300)).toBe('5 min')
  })

  it('gives minutes and seconds together', () => {
    expect(formatDuration(134)).toBe('2 min 14 sec')
  })

  it('never rounds up into time the student does not have', () => {
    expect(formatDuration(299.9)).toBe('4 min 59 sec')
  })

  it('reads nothing, or nonsense, as zero', () => {
    expect(formatDuration(undefined)).toBe('0 sec')
    expect(formatDuration(-5)).toBe('0 sec')
  })
})
