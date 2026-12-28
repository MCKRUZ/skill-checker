/** Words for what /insights in Claude Code wrote: outcomes, dates, and the counts it keeps per session. */
import { InsightOutcomes } from '../../core/insight-models';
import { dollars } from '../usage/usage-words';

export type OutcomeTone = 'good' | 'warning' | 'critical' | 'unknown';

const OUTCOMES: Readonly<Record<string, { readonly label: string; readonly tone: OutcomeTone }>> = {
  fully_achieved: { label: 'Done as asked', tone: 'good' },
  mostly_achieved: { label: 'Mostly done', tone: 'good' },
  partially_achieved: { label: 'Partly done', tone: 'warning' },
  not_achieved: { label: 'Not done', tone: 'critical' },
};
const WORKED = new Set(['fully_achieved', 'mostly_achieved']);
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const DAY_MS = 86_400_000;

/** "buggy_code" as "Buggy code". */
export function plainLabel(key: string): string {
  const words = key.replace(/_/g, ' ').trim();
  return words ? words[0].toUpperCase() + words.slice(1) : '';
}

export function outcomeText(outcome: string): string {
  return OUTCOMES[outcome]?.label ?? plainLabel(outcome);
}

/** Best to worst, then any other word /insights used, then not judged. */
export function outcomeRank(outcome: string): number {
  const at = Object.keys(OUTCOMES).indexOf(outcome);
  return at >= 0 ? at : outcome ? 90 : 99;
}

export function outcomeTone(outcome: string): OutcomeTone {
  return OUTCOMES[outcome]?.tone ?? 'unknown';
}

/** A count per kind, largest first, ties by name. */
export function counted(
  counts: Readonly<Record<string, number>>,
): { readonly label: string; readonly n: number }[] {
  return Object.entries(counts)
    .map(([key, n]) => ({ label: plainLabel(key), n }))
    .sort((a, b) => b.n - a.n || a.label.localeCompare(b.label));
}

function parts(at: string): number[] {
  return (at.match(/\d+/g) ?? []).map(Number);
}

/** "2026-12-16T11:43:15" (local time, as /insights names its file) as "Dec 16, 2026 at 11:43". */
export function reportDate(at: string): string {
  const [y, mo, d, h, mi] = parts(at);
  return `${MONTHS[mo - 1]} ${d}, ${y} at ${String(h).padStart(2, '0')}:${String(mi).padStart(2, '0')}`;
}

/** Whole days between the report's day and today. */
export function reportAgeDays(at: string, now: Date): number {
  const [y, mo, d] = parts(at);
  const then = new Date(y, mo - 1, d);
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  return Math.round((today.getTime() - then.getTime()) / DAY_MS);
}

/** The outcomes panel's sentence: how many judged sessions worked, and what the rest cost at API prices. */
export function outcomesLine(o: InsightOutcomes): string {
  if (!o.judged) return '';
  const missed = o.judged - o.worked;
  const head = `Of ${o.judged} sessions /insights judged, ${missed ? o.worked : `all ${o.worked}`} were done fully or mostly as asked.`;
  if (!missed) return head;
  const unpriced = o.groups
    .filter((g) => !WORKED.has(g.outcome))
    .reduce((n, g) => n + g.sessions - g.costed, 0);
  const note = unpriced
    ? `; ${unpriced} of them ${unpriced === 1 ? 'has' : 'have'} no replies on record, so ${unpriced === 1 ? 'its' : 'their'} cost is not in that.`
    : '.';
  return `${head} The ${missed} that ${missed === 1 ? 'was' : 'were'} not cost ${dollars(o.missed_cost)} at API prices${note}`;
}
