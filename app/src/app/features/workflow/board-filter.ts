import { SkillSummary } from '../../core/models';
import { GridColumn } from '../../shared/data-grid/grid-model';
import { timeOf } from '../../shared/format';
import { FROM_KIND_LABEL, FromKind, originTags } from '../../shared/origin-tags';
import { verdictWord } from '../../shared/verdict-badge';

/** The names more than one skill on the board has. */
function sharedNames(skills: readonly SkillSummary[]): ReadonlySet<string> {
  const seen = new Set<string>();
  const shared = new Set<string>();
  for (const s of skills) (seen.has(s.name) ? shared : seen).add(s.name);
  return shared;
}

/** The board's search box: a skill's name, description and labels. */
export function matchesText(s: SkillSummary, text: string): boolean {
  const tags = originTags(s.origin);
  const hay = [s.name, s.description, s.origin_ref, tags.where ?? '', tags.from].join(' ');
  return hay.toLowerCase().includes(text.trim().toLowerCase());
}

/** Global first, then each project by name, Set aside, and the rest. */
const WHERE_RANK: Readonly<Record<string, number>> = { global: 0, aside: 2, none: 3 };

function whereText(s: SkillSummary): string {
  return originTags(s.origin).where?.replace(/^Project: /, '') ?? 'Not loaded by Claude Code';
}

/** Names each skill's place, with the full path where two projects' folders share a name. */
function placeNames(skills: readonly SkillSummary[]): (s: SkillSummary) => string {
  const keys = new Map<string, Set<string>>();
  for (const s of skills) {
    const name = whereText(s);
    keys.set(name, (keys.get(name) ?? new Set()).add(originTags(s.origin).whereKey));
  }
  return (s) => {
    const name = whereText(s);
    const shared = (keys.get(name)?.size ?? 0) > 1 && s.origin['applies'] === 'project';
    return shared ? String(s.origin['project']) : name;
  };
}

const FROM_KINDS = Object.keys(FROM_KIND_LABEL) as FromKind[];

/** Only global and project skills have a switch; plugin skills switch with their plugin. */
const SWITCH_TEXT = {
  on: 'On',
  some: 'Off or user-only in some projects',
  user: 'User-only',
  off: 'Switched off',
  none: 'Can’t be switched',
} as const;
const SWITCH_STATES = Object.keys(SWITCH_TEXT) as (keyof typeof SWITCH_TEXT)[];

const switchState = (s: SkillSummary) => s.switch?.state ?? 'none';

const USAGE: readonly GridColumn<SkillSummary>[] = [
  { id: 'runs', header: 'Runs, 30 d', value: (s) => s.usage?.uses_30d ?? 0, filter: 'number' },
  { id: 'last', header: 'Last used', value: (s) => timeOf(s.usage?.last_used), filter: 'date' },
];

/**
 * What the board filters by, given every skill on it. The usage filters wait until Claude Code's logs have been read,
 * because every skill looks unused before then.
 */
export function boardColumns(
  skills: readonly SkillSummary[],
  usageRead: boolean,
): readonly GridColumn<SkillSummary>[] {
  const shared = sharedNames(skills);
  const place = placeNames(skills);
  return [
    {
      id: 'where',
      header: 'Applies to',
      value: (s) => `${WHERE_RANK[originTags(s.origin).whereKey] ?? 1} ${place(s)}`,
      text: place,
      filter: 'choice',
    },
    {
      id: 'from',
      header: 'Came from',
      value: (s) => FROM_KINDS.indexOf(originTags(s.origin).fromKind),
      text: (s) => FROM_KIND_LABEL[originTags(s.origin).fromKind],
      filter: 'choice',
    },
    {
      id: 'switch',
      header: 'Switch',
      value: (s) => SWITCH_STATES.indexOf(switchState(s)),
      text: (s) => SWITCH_TEXT[switchState(s)],
      filter: 'choice',
    },
    {
      id: 'copies',
      header: 'Copies',
      value: (s) => (shared.has(s.name) ? 'In more than one place' : 'In one place'),
      filter: 'choice',
    },
    ...(usageRead ? USAGE : []),
    {
      id: 'check',
      header: 'Check',
      value: (s) => (s.latest_check?.verdict ? verdictWord(s.latest_check.verdict) : 'Not checked'),
      filter: 'choice',
    },
  ];
}
