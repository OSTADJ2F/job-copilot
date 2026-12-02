/**
 * Polls `read` until it returns text different from `last`, or `timeoutMs` passes (then returns the
 * current text). With `last` null there is nothing to compare against, so it returns at once.
 */
export async function waitForNewText(
  read: () => string, last: string | null, intervalMs: number, timeoutMs: number,
): Promise<string> {
  const deadline = Date.now() + timeoutMs;
  for (;;) {
    const text = read();
    if (last === null || text !== last || Date.now() >= deadline) return text;
    await new Promise((r) => setTimeout(r, intervalMs));
  }
}
