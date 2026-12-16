import { Verdict } from '../../core/models';
import { InventorySkill } from '../../core/skill-inventory-models';
import { originTags } from '../../shared/origin-tags';

/** Where a skill comes from, which decides where Claude Code loads it and how it is switched. */
export type Place = 'yours' | 'project' | 'plugin' | 'claude_ai';

export const PLACE_HEADINGS: readonly { place: Place; title: string; text: string }[] = [
  {
    place: 'yours',
    title: 'Your skills',
    text: 'In your skills folder. Claude Code loads them in every project unless you switch one off.',
  },
  {
    place: 'project',
    title: 'Project skills',
    text: 'In a project’s own skills folder. They load only when you work in that project.',
  },
  {
    place: 'plugin',
    title: 'From plugins',
    text: 'They come with a plugin and are on wherever the plugin is on. Switch them with the plugin.',
  },
  {
    place: 'claude_ai',
    title: 'From Claude.ai',
    text: 'Synced from your Claude.ai account. Switch them in Claude.ai.',
  },
];

export function placeOf(s: InventorySkill): Place {
  if (s.via === 'claude_ai') return 'claude_ai';
  if (s.via === 'plugin') return 'plugin';
  return s.applies === 'project' ? 'project' : 'yours';
}

/** "Your skill", "Skill pack: owner/repo", "Plugin: design", …: the board's own words for where a skill came from. */
export function sourceLine(s: InventorySkill): string {
  return originTags({
    via: s.via,
    applies: s.applies,
    repo: s.repo,
    plugin: s.plugin,
    linked_from: s.linked_from,
    project: s.project,
  }).from;
}

function names(list: readonly string[], projects: number): string {
  if (list.length === 1) return list[0];
  if (list.length === 2) return `${list[0]} and ${list[1]}`;
  return `${list.length} of ${projects} projects`;
}

/** Whether Claude Code loads it, and where. */
export function onLine(s: InventorySkill, projects: number): string {
  if (s.via === 'claude_ai') return 'On, set in Claude.ai';
  if (s.plugin_on !== null) {
    if (s.plugin_on)
      return s.plugin_differs.length
        ? `On, except in ${names(s.plugin_differs, projects)} (plugin off there)`
        : 'On with its plugin';
    return s.plugin_differs.length
      ? `Plugin off, except in ${names(s.plugin_differs, projects)}`
      : 'Off: its plugin is off';
  }
  const w = s.switch;
  if (!w) return 'On';
  if (s.applies === 'project') return `${w.state === 'off' ? 'Off' : 'On'} in ${s.project_name}`;
  if (w.state === 'off')
    return w.on_in.length ? `Off, except in ${names(w.on_in, projects)}` : 'Off everywhere';
  if (w.state === 'some') return `Off in ${names(w.off_in, projects)}`;
  return 'On everywhere';
}

/** Off everywhere it would load: shown greyed. */
export function isOff(s: InventorySkill): boolean {
  if (s.plugin_on !== null) return !s.plugin_on && !s.plugin_differs.length;
  return s.switch?.state === 'off' && !s.switch.on_in.length;
}

/** Switched off at least somewhere. */
export function offSomewhere(s: InventorySkill): boolean {
  if (s.plugin_on !== null) return !s.plugin_on || s.plugin_differs.length > 0;
  return s.switch?.state === 'off' || s.switch?.state === 'some';
}

/** Runs Claude Code's logs show in the last 30 days; '—' when it isn't on the board, so its runs aren't counted. */
export function runsText(s: InventorySkill): string {
  if (!s.board_id) return '—';
  return String(s.usage?.uses_30d ?? 0);
}

/** Loads in every session wherever you work: your skills, plugins' and Claude.ai's, while on. */
export function loadsEverywhere(s: InventorySkill): boolean {
  return placeOf(s) !== 'project' && !isOff(s);
}

/** A search over what a person would type: the name, what it does, its project and its plugin. */
export function matchesSearch(s: InventorySkill, text: string): boolean {
  const t = text.trim().toLowerCase();
  if (!t) return true;
  return [s.name, s.description, s.project_name, s.plugin].some((x) => x.toLowerCase().includes(t));
}

export interface SkillSection {
  readonly place: Place;
  readonly title: string;
  readonly text: string;
  readonly count: number;
  /** Project skills come in one group per project; the other places have one unnamed group. */
  readonly groups: readonly {
    readonly label: string;
    readonly skills: readonly InventorySkill[];
  }[];
}

const byName = (a: InventorySkill, b: InventorySkill) =>
  a.name.localeCompare(b.name) || a.ref.localeCompare(b.ref);

/** The columns of the Skills table, each sortable either way. */
export type SkillSortKey = 'name' | 'on' | 'check' | 'runs' | 'tokens';
export interface SkillSort {
  readonly key: SkillSortKey;
  readonly dir: 'asc' | 'desc';
}
export const DEFAULT_SORT: SkillSort = { key: 'name', dir: 'asc' };

/** A column's first click: names A to Z, most switched on first, worst check first, the most runs and context first. */
const FIRST_DIR: Readonly<Record<SkillSortKey, SkillSort['dir']>> = {
  name: 'asc',
  on: 'asc',
  check: 'desc',
  runs: 'desc',
  tokens: 'desc',
};

/** Clicking the sorted column flips it; clicking another starts it in its most useful direction. */
export function nextSort(current: SkillSort, key: SkillSortKey): SkillSort {
  if (current.key === key) return { key, dir: current.dir === 'asc' ? 'desc' : 'asc' };
  return { key, dir: FIRST_DIR[key] };
}

const CHECK_RANK: Readonly<Record<Verdict, number>> = {
  PASS: 0,
  REVIEW: 1,
  INCOMPLETE: 2,
  BLOCK: 3,
};

/** What a column sorts by; null when the skill has no value there (not checked, or its runs aren't counted). */
function sortValue(s: InventorySkill, key: SkillSortKey): string | number | null {
  switch (key) {
    case 'name':
      return s.name;
    case 'on':
      return isOff(s) ? 2 : offSomewhere(s) ? 1 : 0;
    case 'check':
      return s.verdict ? CHECK_RANK[s.verdict] : null;
    case 'runs':
      return s.board_id ? (s.usage?.uses_30d ?? 0) : null;
    case 'tokens':
      return s.tokens;
  }
}

/** Orders by the chosen column; a missing value goes last either way, and a tie goes by name. */
export function compareSkills(sort: SkillSort): (a: InventorySkill, b: InventorySkill) => number {
  return (a, b) => {
    const x = sortValue(a, sort.key);
    const y = sortValue(b, sort.key);
    if (x === null || y === null) return x === y ? byName(a, b) : x === null ? 1 : -1;
    const order =
      typeof x === 'string' && typeof y === 'string' ? x.localeCompare(y) : Number(x) - Number(y);
    return (sort.dir === 'asc' ? order : -order) || byName(a, b);
  };
}

export function sections(
  skills: readonly InventorySkill[],
  sort: SkillSort = DEFAULT_SORT,
): SkillSection[] {
  return PLACE_HEADINGS.flatMap((h) => {
    const here = skills.filter((s) => placeOf(s) === h.place);
    if (!here.length) return [];
    const labels =
      h.place === 'project'
        ? [...new Set(here.map((s) => s.project_name))].sort((a, b) => a.localeCompare(b))
        : [''];
    const groups = labels.map((label) => ({
      label,
      skills: here
        .filter((s) => h.place !== 'project' || s.project_name === label)
        .sort(compareSkills(sort)),
    }));
    return [{ ...h, count: here.length, groups }];
  });
}
