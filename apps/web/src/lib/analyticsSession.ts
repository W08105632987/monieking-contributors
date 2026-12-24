const SESSION_KEY = 'monieking-analytics-session'

/** The id the app's tracker uses for this browser. Sent with every API call too, so the server's own record and the tracker describe the same person. */
export function getSessionId(): string {
  try {
    let id = localStorage.getItem(SESSION_KEY)
    if (!id) { id = crypto.randomUUID(); localStorage.setItem(SESSION_KEY, id) }
    return id
  } catch { return '' }
}
