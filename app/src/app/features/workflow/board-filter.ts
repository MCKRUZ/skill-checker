import { SkillSummary } from '../../core/models';
import { FROM_KIND_LABEL, FromKind, originTags } from '../../shared/origin-tags';

/**
 * What the board shows: free text, where a skill applies, where it came from, how recently it ran, and its
 * switch (on, off or user-only) or copies ('' = any).
 */
export interface BoardFilter {
  readonly text: string;
  readonly where: string;
  readonly from: string;
  readonly used: string;
  readonly state: string;
}

/** Switch choices. Only global and project skills have a switch; plugin skills switch with their plugin. */
export const STATE_LABEL: Record<string, string> = {
  switchable: 'Can be switched',
  off: 'Switched off',
  user: 'User-only',
  some: 'Off or user-only in some projects',
  multi: 'In more than one place',
};

/** The names more than one skill on the board has. */
export function sharedNames(skills: readonly SkillSummary[]): ReadonlySet<string> {
  const seen = new Set<string>();
  const shared = new Set<string>();
  for (const s of skills) (seen.has(s.name) ? shared : seen).add(s.name);
  return shared;
}

function stateIs(s: SkillSummary, state: string, shared: ReadonlySet<string>): boolean {
  switch (state) {
    case 'switchable':
      return !!s.switch;
    case 'off':
      return s.switch?.state === 'off';
    case 'user':
      return s.switch?.state === 'user';
    case 'some':
      return s.switch?.state === 'some';
    case 'multi':
      return shared.has(s.name);
    default:
      return true;
  }
}

const DAY = 86_400_000;

/** Usage choices. A skill with no runs found counts as unused. */
export const USED_LABEL: Record<string, string> = {
  recent: 'Used in the last 30 days',
  idle30: 'Not used in 30 days',
  idle90: 'Not used in 90 days',
  never: 'No runs found',
};

function usedAs(s: SkillSummary, used: string, now: number): boolean {
  const last = s.usage ? Date.parse(s.usage.last_used) : Number.NaN;
  const age = Number.isNaN(last) ? Infinity : now - last;
  switch (used) {
    case 'recent':
      return age <= 30 * DAY;
    case 'idle30':
      return age > 30 * DAY;
    case 'idle90':
      return age > 90 * DAY;
    case 'never':
      return !s.usage;
    default:
      return true;
  }
}

export interface FilterOption {
  readonly value: string;
  readonly label: string;
  readonly count: number;
}

export function matches(
  s: SkillSummary,
  f: BoardFilter,
  now = Date.now(),
  shared: ReadonlySet<string> = new Set(),
): boolean {
  const tags = originTags(s.origin);
  if (f.state && !stateIs(s, f.state, shared)) return false;
  if (f.where && tags.whereKey !== f.where) return false;
  if (f.from && tags.fromKind !== f.from) return false;
  if (f.used && !usedAs(s, f.used, now)) return false;
  const q = f.text.trim().toLowerCase();
  if (!q) return true;
  const hay = [s.name, s.description, s.origin_ref, tags.where ?? '', tags.from].join(' ');
  return hay.toLowerCase().includes(q);
}

/** The "where" choices that some skill has: Global, each project by name, Set aside, then the rest. */
export function whereOptions(skills: readonly SkillSummary[]): FilterOption[] {
  const counts = new Map<string, { label: string; count: number }>();
  for (const s of skills) {
    const t = originTags(s.origin);
    const label = t.where ? t.where.replace(/^Project: /, '') : 'Not loaded by Claude Code';
    const prev = counts.get(t.whereKey);
    counts.set(t.whereKey, { label, count: (prev?.count ?? 0) + 1 });
  }
  const RANK: Record<string, number> = { global: 0, aside: 2, none: 3 };
  const rank = (key: string): number => RANK[key] ?? 1;
  return [...counts.entries()]
    .map(([value, v]) => ({ value, ...v }))
    .sort((a, b) => rank(a.value) - rank(b.value) || a.label.localeCompare(b.label));
}

/** The "came from" choices that some skill has, in a fixed order. */
export function fromOptions(skills: readonly SkillSummary[]): FilterOption[] {
  const counts = new Map<FromKind, number>();
  for (const s of skills) {
    const kind = originTags(s.origin).fromKind;
    counts.set(kind, (counts.get(kind) ?? 0) + 1);
  }
  return (Object.keys(FROM_KIND_LABEL) as FromKind[])
    .filter((k) => counts.has(k))
    .map((k) => ({ value: k, label: FROM_KIND_LABEL[k], count: counts.get(k) ?? 0 }));
}

/** The usage choices, each with how many skills it keeps. */
export function usedOptions(skills: readonly SkillSummary[], now = Date.now()): FilterOption[] {
  return Object.entries(USED_LABEL).map(([value, label]) => ({
    value,
    label,
    count: skills.filter((s) => usedAs(s, value, now)).length,
  }));
}

/** The switch choices, each with how many skills it keeps. */
export function stateOptions(skills: readonly SkillSummary[]): FilterOption[] {
  const shared = sharedNames(skills);
  return Object.entries(STATE_LABEL).map(([value, label]) => ({
    value,
    label,
    count: skills.filter((s) => stateIs(s, value, shared)).length,
  }));
}
