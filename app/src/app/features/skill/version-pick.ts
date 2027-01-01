interface Listed {
  readonly id: string;
  readonly parent_id?: string | null;
  readonly turned_down_at?: string | null;
}

/** The version the skill is at, from its versions newest first. One you turned down doesn't count. */
export function newestVersion<V extends Listed>(versions: readonly V[]): V | undefined {
  return versions.find((v) => !v.turned_down_at);
}

/**
 * Which version the skill page shows after its skill reloads (versions are newest first). It follows the newest
 * version unless the user had picked an older one that still exists, and follows a new version made from that one.
 */
export function pickVersion(
  before: readonly Listed[] | undefined,
  shown: string,
  after: readonly Listed[],
): string {
  const latest = newestVersion(after);
  const newest = latest?.id ?? '';
  const wasNewest = !before || shown === '' || shown === newestVersion(before)?.id;
  const madeFromShown = latest?.parent_id === shown && !before?.some((v) => v.id === newest);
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
