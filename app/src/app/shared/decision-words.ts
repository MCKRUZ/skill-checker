import { formatDate } from '@angular/common';
import { ImproveBrief, ImproveState } from '../core/models';
import { dollars } from './format';
import { verdictWord } from './verdict-badge';

/** Whether skillcheck leaves the skill alone until it, or the checks, change. */
export function isMarked(i: ImproveState): boolean {
  return i.state === 'nothing' || i.state === 'kept';
}

const day = (at: string) => (at ? formatDate(at, 'MMM d', 'en-US') : '');
/** "Pass, quality 84" */
function said(b: ImproveBrief | null): string {
  if (!b?.verdict) return 'not checked yet';
  const quality = b.scores?.quality;
  return verdictWord(b.verdict) + (quality == null ? '' : `, quality ${Math.round(quality)}`);
}
const v = (b: ImproveBrief | null) => `v${b?.number ?? '?'}`;

/** What cleared the mark, or that there never was one. */
const OPEN_TITLE: Record<ImproveState['why'], string> = {
  '': 'Not improved yet',
  skill: 'Changed since the last look',
  checks: 'Checks changed since the last look',
  installed: 'New version in use',
};

export function stripTitle(i: ImproveState): string {
  switch (i.state) {
    case 'waiting':
      return i.offered?.verdict === 'BLOCK'
        ? `${v(i.offered)} was blocked. Keep yours?`
        : `${v(i.offered)} is ready. Keep yours or switch?`;
    case 'kept':
      return `✓ You kept ${v(i.yours)} · ${day(i.at)}`;
    case 'nothing':
      return `✓ Nothing worth changing · ${day(i.at)}`;
    case 'open':
      return OPEN_TITLE[i.why];
  }
}

/** Why the skill is marked, in one sentence. */
function because(i: ImproveState): string {
  return i.state === 'kept'
    ? `You compared ${v(i.offered)} and kept ${v(i.yours)}.`
    : `Improve read ${v(i.yours)} and found nothing to change.`;
}

export function stripText(i: ImproveState): string {
  if (isMarked(i))
    return `${because(i)} skillcheck will skip it until the skill or the checks change.`;
  if (i.state === 'waiting') {
    const made = [i.at && `Made ${day(i.at)}`, i.cost_usd != null && `cost ${dollars(i.cost_usd)}`];
    const about = made.filter(Boolean).join(', ');
    const both = `Yours: ${said(i.yours)}. New one: ${said(i.offered)}.`;
    return about ? `${both} ${about}.` : both;
  }
  return 'Improve makes a new version to compare. It never changes your installed copy.';
}

/** A maker's summary without its Markdown marks, which the page would show as they are. */
export function plainSummary(summary: string): string {
  return summary.replace(/\*\*|`/g, '').replace(/^(\s*)[-*] /gm, '$1• ');
}

/** The question before paying for the same answer twice. */
export function againText(i: ImproveState): string {
  const cost =
    i.cost_usd == null
      ? ''
      : ` ${i.state === 'kept' ? `Making ${v(i.offered)}` : 'It'} cost ${dollars(i.cost_usd)}.`;
  return (
    `${because(i)} That was ${day(i.at)}.${cost} ` +
    `The skill and skillcheck's checks haven't changed since, so expect much the same answer.`
  );
}

/** The mark on a board card, or '' when there is nothing to say. */
export function cardMark(i: ImproveState): string {
  switch (i.state) {
    case 'waiting':
      return `${v(i.offered)} waiting for you`;
    case 'kept':
      return `✓ Kept yours · ${day(i.at)}`;
    case 'nothing':
      return `✓ Nothing worth changing · ${day(i.at)}`;
    case 'open':
      return i.why === 'skill' || i.why === 'checks' ? OPEN_TITLE[i.why] : '';
  }
}

/** Why Improve can't run on your version, or ''. */
export function cannotImprove(i: ImproveState): string {
  if (!i.yours?.verdict) return 'Check this version first: the maker works from its findings';
  if (i.yours.verdict === 'BLOCK') return 'Blocked skills are never handed to a maker';
  return '';
}

/** Why the new version can't be installed, or ''. The install panel says the rest. */
export function cannotSwitch(i: ImproveState): string {
  if (!i.offered?.verdict) return 'Check this version first';
  if (i.offered.verdict === 'BLOCK') return 'Blocked skills are never installed';
  return '';
}
