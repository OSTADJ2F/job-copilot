/**
 * Polls `read` until the posting is on the page, or `timeoutMs` passes (then returns the current text): the text
 * differs from `last` (null: nothing to compare against), `ready()` holds (the site shows its posting, see
 * postingShown), and the text has not changed for `quietMs`. A results page changes its URL at once and fills
 * its detail pane in later, so a read at the URL change alone would see the pane still loading.
 */
export async function waitForPosting(
  read: () => string, last: string | null, ready: () => boolean,
  intervalMs: number, quietMs: number, timeoutMs: number,
): Promise<string> {
  const deadline = Date.now() + timeoutMs;
  let seen: string | null = null;
  let since = 0;
  for (;;) {
    const text = read();
    const now = Date.now();
    if (text !== seen) {
      seen = text;
      since = now;
    }
    if (now >= deadline) return text;
    if ((last === null || text !== last) && now - since >= quietMs && ready()) return text;
    await new Promise((r) => setTimeout(r, intervalMs));
  }
}
