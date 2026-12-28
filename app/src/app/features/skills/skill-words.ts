import { Verdict } from '../../core/models';
import { InventorySkill, Listed, SkillListing } from '../../core/skill-inventory-models';
import { GridColumn, GridGrouper, GridSort } from '../../shared/data-grid/grid-model';
import { originTags } from '../../shared/origin-tags';
import { verdictWord } from '../../shared/verdict-badge';
import { relativeTime } from '../../shared/format';
import { tokenText } from '../servers/server-words';
import { madeColumn } from './made-words';

const LISTED_WORDS: Readonly<Record<Listed, string>> = {
  name: 'Name only',
  cut: 'Part of it',
  full: 'Description',
  '': '',
};
const LISTED_RANK: Readonly<Record<string, number>> = { name: 0, cut: 1, full: 2 };

/** How much of the skill Claude was shown in the newest chat. */
export function listedText(s: InventorySkill): string {
  return LISTED_WORDS[s.listed] || (s.hidden ? 'Hidden' : 'Not listed');
}

/** What the newest chat's list left out, in one sentence; '' when every description was whole. */
export function listingLine(l: SkillListing): string {
  const some = (n: number) => `${n} ${n === 1 ? 'skill' : 'skills'}`;
  const lost = [
    l.name_only ? `${l.name_only} by name only` : '',
    l.cut ? `${l.cut} with part of the description` : '',
  ].filter(Boolean);
  return lost.length ? `Claude was shown ${some(l.skills)}: ${lost.join(' and ')}.` : '';
}

/** Where a skill comes from, which decides where Claude Code loads it and how it is switched. */
export type Place = 'yours' | 'project' | 'plugin' | 'claude_ai';

export const PLACE_HEADINGS: readonly { place: Place; title: string; text: string }[] = [
  {
    place: 'yours',
    title: 'Personal skills',
    text: 'In your skills folder, whoever made them. Claude Code loads them in every project unless you switch one off or to user-only.',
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

/** "Your skills folder", "Skill pack: owner/repo", "Plugin: design", …: the board's own words for where a skill came from. */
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
  const word = { on: 'On', some: 'On', user: 'User-only', off: 'Off' }[w.state];
  if (s.applies === 'project') return `${word} in ${s.project_name}`;
  const differ = [
    w.off_in.length ? `off in ${names(w.off_in, projects)}` : '',
    w.user_in.length ? `user-only in ${names(w.user_in, projects)}` : '',
  ]
    .filter(Boolean)
    .join(', ');
  if (w.state === 'some') return differ.charAt(0).toUpperCase() + differ.slice(1);
  const most = w.on_in.length
    ? `${word}, except in ${names(w.on_in, projects)}`
    : `${word} everywhere`;
  return differ ? `${most}, ${differ}` : most;
}

/** Off everywhere it would load: shown greyed. */
export function isOff(s: InventorySkill): boolean {
  if (s.plugin_on !== null) return !s.plugin_on && !s.plugin_differs.length;
  return s.switch?.state === 'off' && !s.switch.on_in.length && !s.switch.user_in.length;
}

/** User-only at least somewhere: Claude doesn't see it there, but typing its name runs it. */
export function userOnlySomewhere(s: InventorySkill): boolean {
  return s.switch?.state === 'user' || !!s.switch?.user_in.length;
}

/** Switched off at least somewhere. */
export function offSomewhere(s: InventorySkill): boolean {
  if (s.plugin_on !== null) return !s.plugin_on || s.plugin_differs.length > 0;
  return s.switch?.state === 'off' || !!s.switch?.off_in.length;
}

/** How many skills are switched off and how many are user-only, as the rest of a sentence about all of them. */
export function switchedText(skills: readonly InventorySkill[]): string {
  const part = (n: number, what: string) => (n ? [`${n} ${n === 1 ? 'is' : 'are'} ${what}`] : []);
  const parts = [
    ...part(skills.filter(offSomewhere).length, 'switched off somewhere'),
    ...part(skills.filter(userOnlySomewhere).length, 'user-only somewhere'),
  ];
  return `${parts.join(' and ') || 'none is switched off anywhere'}.`;
}

/** Runs Claude Code's logs show in the last 30 days, on the board or not. */
export function runsText(s: InventorySkill): string {
  return String(s.usage?.uses_30d ?? 0);
}

/** Loads in every session wherever you work: your skills, plugins' and Claude.ai's, while on. */
export function loadsEverywhere(s: InventorySkill): boolean {
  const elsewhere = s.switch?.state === 'off' || s.switch?.state === 'user';
  return placeOf(s) !== 'project' && !isOff(s) && !elsewhere;
}

/** A search over what a person would type: the name, what it does, its project and its plugin. */
export function matchesSearch(s: InventorySkill, text: string): boolean {
  const t = text.trim().toLowerCase();
  if (!t) return true;
  return [s.name, s.description, s.project_name, s.plugin].some((x) => x.toLowerCase().includes(t));
}

const byName = (a: InventorySkill, b: InventorySkill) =>
  a.name.localeCompare(b.name) || a.ref.localeCompare(b.ref);

/** The skills A to Z, the order the table keeps for ties in any sort. */
export function inNameOrder(skills: readonly InventorySkill[]): InventorySkill[] {
  return [...skills].sort(byName);
}

const CHECK_RANK: Readonly<Record<Verdict, number>> = {
  PASS: 0,
  REVIEW: 1,
  INCOMPLETE: 2,
  BLOCK: 3,
};

/** The table opens sorted by name, A to Z. */
export const SKILL_SORT: GridSort = { id: 'name', desc: false };

/** A skill's check in the badge's words: "Review", "Not checked" or "Not on the board". */
export function checkText(s: InventorySkill): string {
  return s.verdict ? verdictWord(s.verdict) : s.board_id ? 'Not checked' : 'Not on the board';
}

/** How many runs a skill has: over the last 30, 60 or 90 days, or since the logs begin. */
function runCount(window: 30 | 60 | 90 | 'All'): (s: InventorySkill) => number {
  return window === 'All' ? (s) => s.usage?.uses ?? 0 : (s) => s.usage?.[`uses_${window}d`] ?? 0;
}

/** One column of runs, most runs first. */
function runsColumn(window: 30 | 60 | 90 | 'All'): GridColumn<InventorySkill> {
  const count = runCount(window);
  return {
    id: `runs${window}`,
    header: window === 'All' ? 'All-time runs' : `${window}-day runs`,
    value: count,
    text: (s) => String(count(s)),
    filter: 'number',
    align: 'end',
    firstDir: 'desc',
    fold: 'wide',
    // The first carries the (i) that explains all four, so it is a little wider.
    size: window === 30 ? 116 : 98,
  };
}

/** The run columns, by id, for the bars beside their numbers. */
export const RUN_COUNTS: Readonly<Record<string, (s: InventorySkill) => number>> = {
  runs30: runCount(30),
  runs60: runCount(60),
  runs90: runCount(90),
  runsAll: runCount('All'),
};

/**
 * How long a run bar is, from 0 to 1 of the column's busiest skill. It grows with the log of the count, so
 * a skill run 290 times doesn't shrink one run 9 times to nothing.
 */
export function barShare(runs: number, most: number): number {
  return runs > 0 && most > 0 ? Math.min(1, Math.log1p(runs) / Math.log1p(most)) : 0;
}

/** When it last ran, as "3 days ago", or "Never" when the logs show no run. */
export function lastText(s: InventorySkill, now = Date.now()): string {
  return s.usage?.last_used ? relativeTime(s.usage.last_used, now) : 'Never';
}

/** How recently it ran: in the last week, the last 30 days, earlier, or not once in the logs. */
export function lastAge(s: InventorySkill, now = Date.now()): 'week' | 'month' | 'older' | 'never' {
  const at = s.usage?.last_used ? Date.parse(s.usage.last_used) : Number.NaN;
  if (Number.isNaN(at)) return 'never';
  const days = (now - at) / 86_400_000;
  return days <= 7 ? 'week' : days <= 30 ? 'month' : 'older';
}

/** Whether it loads: on, not on in some places, user-only, or off everywhere it would load. */
export function onState(s: InventorySkill): 'on' | 'some' | 'user' | 'off' {
  if (isOff(s)) return 'off';
  const w = s.switch;
  if (w?.state === 'user' && !w.on_in.length && !w.off_in.length) return 'user';
  return offSomewhere(s) || userOnlySomewhere(s) ? 'some' : 'on';
}

const ON_RANK = { on: 0, some: 1, user: 2, off: 3 } as const;
/** The On filter's choices: the cell also names projects, which would make nearly every row its own choice. */
const ON_WORDS = { on: 'On', some: 'On in some places', user: 'User-only', off: 'Off' } as const;

/**
 * The Skills table's columns. Each sorts either way; the first click goes names A to Z, most switched on
 * first, worst check first, and the most runs, the latest run and the most context first. A missing value
 * (not checked, never run) sorts last either way.
 */
export function skillColumns(projects: number, now = Date.now()): GridColumn<InventorySkill>[] {
  return [
    {
      id: 'name',
      header: 'Skill',
      value: (s) => s.name,
      filter: 'text',
      filterOn: (s) => `${s.name} ${s.description}`,
      size: 300,
      minSize: 140,
      hideable: false,
      groupable: false,
    },
    {
      id: 'on',
      header: 'On',
      value: (s) => ON_RANK[onState(s)],
      text: (s) => onLine(s, projects),
      filter: 'choice',
      filterOn: (s) => ON_WORDS[onState(s)],
      size: 140,
    },
    madeColumn(),
    {
      id: 'check',
      header: 'Check',
      value: (s) => (s.verdict ? CHECK_RANK[s.verdict] : null),
      text: checkText,
      firstDir: 'desc',
      filter: 'choice',
      fold: 'wide',
      size: 124,
    },
    runsColumn(30),
    runsColumn(60),
    runsColumn(90),
    runsColumn('All'),
    {
      id: 'last',
      header: 'Last used',
      value: (s) => (s.usage?.last_used ? Date.parse(s.usage.last_used) : null),
      text: (s) => lastText(s, now),
      filter: 'date',
      align: 'end',
      firstDir: 'desc',
      fold: 'wide',
      size: 120,
    },
    {
      id: 'tokens',
      header: 'Context',
      value: (s) => s.tokens,
      text: (s) => tokenText(s.tokens),
      filter: 'number',
      ranges: [
        { label: 'None', min: 0, max: 0 },
        { label: '50 or more', min: 50, max: null },
        { label: '100 or more', min: 100, max: null },
      ],
      align: 'end',
      firstDir: 'desc',
      fold: 'roomy',
      size: 116,
    },
    {
      id: 'listed',
      header: 'Claude sees',
      value: (s) => LISTED_RANK[s.listed] ?? null,
      text: listedText,
      filter: 'choice',
      fold: 'roomy',
      size: 136,
    },
  ];
}

const TONES: Readonly<Record<Place, string>> = {
  yours: 'blue',
  project: 'green',
  plugin: 'violet',
  claude_ai: 'orange',
};

const heading = (place: string) => PLACE_HEADINGS.find((h) => h.place === place);

/** A project's group is keyed "project:<name>" and a plugin's "plugin:<id>", so the two never mix. */
function insideTitle(key: string): string {
  const [kind, rest] = [key.slice(0, key.indexOf(':')), key.slice(key.indexOf(':') + 1)];
  return kind === 'plugin' ? rest.split('@')[0] : rest;
}

/**
 * The page's own grouping: a band per place a skill comes from; inside Project skills one group per project,
 * and inside From plugins one per plugin.
 */
export const SKILL_GROUPERS: readonly GridGrouper<InventorySkill>[] = [
  {
    id: 'place',
    label: 'Where it comes from',
    key: placeOf,
    order: PLACE_HEADINGS.map((h) => h.place),
    title: (k) => heading(k)?.title ?? k,
    text: (k) => heading(k)?.text ?? '',
    tone: (k) => TONES[k as Place] ?? '',
  },
  {
    id: 'inside',
    label: 'Project or plugin',
    key: (s) => {
      const place = placeOf(s);
      if (place === 'project') return `project:${s.project_name}`;
      return place === 'plugin' ? `plugin:${s.plugin}` : null;
    },
    title: insideTitle,
  },
];
