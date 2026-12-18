/** What each Docker checker does, for the confirm. The numbers match the engine's defaults
 * (skillcheck/adapters/live.py: T3_CASES, T3_LIMITS and T3_STALL_MINUTES). */
const WHAT_IT_DOES: Readonly<Record<string, string>> = {
  'skillevaluator-t3':
    'Claude writes 10 test tasks for this skill (or uses its own, if it has at least 5). Claude Code agents then do ' +
    'each task with and without the skill, in Docker on this machine, one at a time, with at most 2 CPUs and ' +
    '4 GB of memory. It can take an hour or more.',
};
const ANY_DOCKER_CHECKER = 'It runs the skill with a Claude agent in Docker on this machine.';

export function startCheckerConfirm(tool: string, display: string): string {
  return (
    `Run ${display}?\n\n${WHAT_IT_DOES[tool] ?? ANY_DOCKER_CHECKER} ` +
    'It is stopped if it shows no progress for 15 minutes, and it spends Anthropic API tokens.'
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
  if (!ask(startCheckerConfirm(tool, display))) return false;
  await store.check(skillId, versionId, { only: [tool] });
  return true;
}
