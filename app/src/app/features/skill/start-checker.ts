/** What the confirm says before a Docker checker starts. The limits match the engine's Tier 3 defaults
 * (skillcheck/adapters/live.py, T3_LIMITS and T3_STALL_MINUTES). */
export function startCheckerConfirm(display: string): string {
  return (
    `Run ${display}?\n\n` +
    'It starts Claude Code agents in Docker on this machine: up to 3 test cases, one at a time, ' +
    'with at most 2 CPUs and 4 GB of memory. It is stopped if it shows no progress for 15 minutes, ' +
    'and it spends Anthropic API tokens.'
  );
}

/** Asks first, then starts a check limited to that one checker. Docker checkers never run in an ordinary check,
 * so this is the only way they start. Returns whether it started. */
export async function startChecker(
  store: { check(skillId: string, versionId?: string, options?: object): Promise<unknown> },
  skillId: string,
  versionId: string | undefined,
  tool: string,
  display: string,
  ask: (text: string) => boolean = (text) => confirm(text),
): Promise<boolean> {
  if (!ask(startCheckerConfirm(display))) return false;
  await store.check(skillId, versionId, { only: [tool] });
  return true;
}
