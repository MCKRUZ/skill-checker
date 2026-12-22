import { HookClaudeProposal, HookTrial } from '../../core/hook-models';
import { dollars } from '../../shared/format';

/** What one trial run showed, in a sentence. */
export function trialText(t: HookTrial): string {
  if (t.timed_out) return `It was stopped after ${t.seconds} seconds, its time limit.`;
  const ended = t.exit_code === 0 ? 'finished without errors' : `ended with code ${t.exit_code}`;
  if (!t.sample) return `It ran for ${t.seconds} seconds and ${ended}.`;
  const file = t.changed ? `changed ${t.sample}` : `left ${t.sample} as it was`;
  return `It ran for ${t.seconds} seconds, ${ended}, and ${file}.`;
}

export function tryConfirm(): string {
  return (
    'Try it runs this hook once for real, handed a made-up file in a temp folder, for up to a minute. ' +
    'A project’s hook runs in its project, as Claude Code would run it. Run it now?'
  );
}

export function applyConfirm(withScript = false): string {
  const what = withScript ? 'its settings file and its script' : 'its settings file';
  return `Apply this fix? It changes ${what}. Undo in the bar at the top puts it back.`;
}

export function askConfirm(price: number): string {
  return (
    `Ask Claude for a fix? It usually costs about ${dollars(price)}, and counts toward today’s limit for ` +
    'asking Claude about hooks. Nothing changes until you apply the fix.'
  );
}

export function askLabel(price: number): string {
  return `Fix with Claude (about ${dollars(price)})`;
}

/** What Claude's fix cost, or '' when that isn't known. */
export function costText(p: HookClaudeProposal): string {
  return p.cost_usd === null ? '' : `Claude’s fix cost ${dollars(p.cost_usd)}.`;
}
