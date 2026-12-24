import { describe, it, expect, vi } from 'vitest'
import { isChunkError, loadWithRetry } from './lazyWithRetry'

describe('isChunkError', () => {
  it('recognises a page that failed to download, in the wording of each browser', () => {
    expect(isChunkError(new Error('Failed to fetch dynamically imported module: https://x/assets/a.js'))).toBe(true)
    expect(isChunkError(new Error('error loading dynamically imported module'))).toBe(true)
    expect(isChunkError(new Error('Loading chunk 12 failed.'))).toBe(true)
    expect(isChunkError(new Error('Importing a module script failed.'))).toBe(true)
  })
  it('does not treat a real bug as a download failure', () => {
    expect(isChunkError(new TypeError("Cannot read properties of undefined (reading 'x')"))).toBe(false)
  })
})

describe('loadWithRetry', () => {
  it('returns the page when the download works', async () => {
    await expect(loadWithRetry(async () => 'page')).resolves.toBe('page')
  })
  it('passes a real error straight through without retrying', async () => {
    const f = vi.fn().mockRejectedValue(new Error('boom'))
    await expect(loadWithRetry(f)).rejects.toThrow('boom')
    expect(f).toHaveBeenCalledTimes(1)
  })
  it('retries a failed download and succeeds when the connection is back', async () => {
    const f = vi.fn().mockRejectedValueOnce(new Error('Failed to fetch dynamically imported module')).mockResolvedValue('page')
    await expect(loadWithRetry(f, 3)).resolves.toBe('page')
    expect(f).toHaveBeenCalledTimes(2)
  })
})
