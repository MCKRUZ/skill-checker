/**
 * Which version the skill page shows after its skill reloads (versions are newest first). It follows the newest
 * version unless the user had picked an older one that still exists.
 */
export function pickVersion(
  before: readonly { readonly id: string }[] | undefined,
  shown: string,
  after: readonly { readonly id: string }[],
): string {
  const newest = after[0]?.id ?? '';
  const wasNewest = !before || shown === '' || shown === before[0]?.id;
  if (wasNewest || !after.some((v) => v.id === shown)) return newest;
  return shown;
}
