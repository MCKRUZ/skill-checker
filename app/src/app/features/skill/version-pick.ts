/**
 * Which version the skill page shows after its skill reloads (versions are newest first). It follows the newest
 * version unless the user had picked an older one that still exists, and follows a new version made from that one.
 */
export function pickVersion(
  before: readonly { readonly id: string }[] | undefined,
  shown: string,
  after: readonly { readonly id: string; readonly parent_id?: string | null }[],
): string {
  const newest = after[0]?.id ?? '';
  const wasNewest = !before || shown === '' || shown === before[0]?.id;
  const madeFromShown = after[0]?.parent_id === shown && !before?.some((v) => v.id === newest);
  if (wasNewest || madeFromShown || !after.some((v) => v.id === shown)) return newest;
  return shown;
}

/** An open install offer, only while the version it was made for is the one on screen. */
export function offeredPlan<P extends { readonly version_id: string }>(
  plan: P | null,
  shown: string,
): P | null {
  return plan?.version_id === shown ? plan : null;
}
