import { HookCard, HookExplainStatus, HookReviewGroup, HookVerdict } from '../../core/hook-models';
import { dollars } from '../../shared/format';
import { eventWords } from './hook-words';

export interface BoardColumn {
  readonly id: HookReviewGroup;
  readonly title: string;
  readonly hint: string;
}

/** Left to right is the order to work in: what needs you first, what you've settled last. */
export const BOARD_COLUMNS: readonly BoardColumn[] = [
  { id: 'look', title: 'Worth a look', hint: 'Something found on this PC, or Claude doubts it' },
  { id: 'unreviewed', title: 'Not reviewed', hint: 'Nothing found. Keep it once you’ve looked' },
  { id: 'kept', title: 'Kept', hint: 'You looked and kept it. Clears when it changes' },
  { id: 'off', title: 'Off', hint: 'Turned off, or its plugin is off' },
];

/** Live progress of the automatic run, from its job's progress events. */
export interface ExplainProgress {
  readonly done: number;
  readonly total: number;
  readonly spent_usd: number;
}

export function cardsIn(cards: readonly HookCard[], group: HookReviewGroup): HookCard[] {
  return cards.filter((c) => c.group === group);
}

/** What the card is called: why it's here in its author's words, else its script, command or prompt. */
export function cardTitle(c: HookCard): string {
  const script = c.script.split(/[/\\]/).pop() ?? '';
  return c.purpose || script || c.command || c.detail || c.text || 'A hook';
}

export function whenText(c: HookCard): string {
  const at = eventWords(c.event);
  return c.matcher && c.matcher !== '*' ? `${at} · ${c.matcher}` : at;
}

export function whoseText(c: HookCard): string {
  if (c.aside_id) return 'Set aside by skillcheck';
  if (c.scope === 'user') return 'Yours';
  if (c.scope === 'project') return c.project_name;
  if (c.scope === 'local') return `${c.project_name}, this computer only`;
  if (c.scope === 'managed') return 'Your organization';
  return c.project_name ? `${c.plugin}, for ${c.project_name}` : c.plugin;
}

const TONES: Record<HookVerdict, string> = {
  keep: 'good',
  review: 'warn',
  not_needed: 'warn',
  '': 'quiet',
};

export function verdictTone(c: HookCard): string {
  return TONES[c.verdict];
}

/**
 * Claude's verdict line when the card doesn't already give it as a reason, or what to expect when there isn't one
 * yet. '' for a set-aside hook: Claude never sees those.
 */
export function verdictText(c: HookCard): string {
  if (c.aside_id) return '';
  if (!c.verdict_line) return 'Claude hasn’t explained it yet.';
  return c.reasons.includes(c.verdict_line) ? '' : c.verdict_line;
}

function waits(n: number): string {
  return n === 1 ? '1 hook waits' : `${n} hooks wait`;
}

/** The line above the board about explaining every hook automatically. */
export function explainText(
  s: HookExplainStatus | null,
  p: ExplainProgress | null,
  logsRead: boolean,
): string {
  if (!s) return '';
  const cap = `up to ${dollars(s.limit_usd)} a day`;
  if (s.job) {
    const at = p ? `${p.done} of ${p.total} · ${dollars(p.spent_usd)} so far` : 'starting';
    return `Claude is explaining your hooks: ${at}, ${cap}.`;
  }
  if (!s.waiting) return 'Claude has explained every hook. It asks again only when one changes.';
  const n = waits(s.waiting);
  if (!s.room_today) {
    return `${n} for Claude’s explanation. Today’s ${dollars(s.limit_usd)} for explaining is used up, so they go tomorrow. The cap is in Settings.`;
  }
  if (!s.enabled) {
    return `${n} for Claude’s explanation. Explaining them on its own is off in Settings.`;
  }
  if (!logsRead) {
    return `${n} for Claude’s explanation. They’re explained on their own once Claude Code’s logs are read, ${cap}.`;
  }
  return `${n} for Claude’s explanation, ${cap}.`;
}

/** Whether Explain now can do anything: something waits, nothing runs, and today's cap has room. */
export function canExplain(s: HookExplainStatus | null): boolean {
  return !!s && !s.job && s.waiting > 0 && s.room_today;
}

export function progressOf(data: Readonly<Record<string, unknown>>): ExplainProgress | null {
  const done = data['done'];
  const total = data['total'];
  const spent = data['spent_usd'];
  if (typeof done !== 'number' || typeof total !== 'number') return null;
  return { done, total, spent_usd: typeof spent === 'number' ? spent : 0 };
}
