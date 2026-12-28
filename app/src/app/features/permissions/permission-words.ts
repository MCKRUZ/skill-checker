import {
  PermissionFileSummary,
  PermissionScope,
  RuleInfo,
  RuleList,
} from '../../core/permission-models';
import { GridColumn, GridGrouper, GridSort } from '../../shared/data-grid/grid-model';

export const LISTS: readonly RuleList[] = ['allow', 'ask', 'deny'];

/** What each list does, in plain words. */
export const LIST_WORDS: Readonly<Record<RuleList, { title: string; text: string }>> = {
  allow: { title: 'Allowed', text: 'Claude does these without asking.' },
  ask: { title: 'Asks first', text: 'Claude always asks before these.' },
  deny: {
    title: 'Never allowed',
    text: 'Claude can’t do these. A rule here beats the other lists.',
  },
};

export const GROUPS: Readonly<Record<PermissionScope, { title: string; text: string }>> = {
  managed: { title: 'From your organization', text: 'Set by your organization; only shown here.' },
  user: { title: 'Yours', text: 'In your own settings, so they apply in every project.' },
  project: {
    title: 'Projects, shared',
    text: 'In a project’s settings.json, which travels with the project.',
  },
  local: {
    title: 'Projects, this computer',
    text: 'In a project’s settings.local.json, kept on this computer only.',
  },
};
const GROUP_ORDER: readonly PermissionScope[] = ['managed', 'user', 'project', 'local'];

/** The modes Claude Code can start in, in plain words. */
const MODES: Readonly<Record<string, string>> = {
  default: 'Asks the first time it uses each tool',
  manual: 'Asks the first time it uses each tool',
  acceptEdits: 'Changes files without asking',
  plan: 'Plans only: reads, but changes nothing',
  auto: 'Decides by itself when to ask',
  dontAsk: 'Never asks: does only what the rules allow',
  bypassPermissions: 'Never asks before anything',
};

/** How many rules the detail pane shows in one list before “Show all”. */
export const SHOWN = 100;

export function count(n: number, one: string, many: string): string {
  return `${n.toLocaleString('en-US')} ${n === 1 ? one : many}`;
}

/** The file's name in the list: whose settings these are. */
export function fileName(
  f: PermissionFileSummary | { scope: PermissionScope; project_name: string },
): string {
  if (f.scope === 'managed') return 'Your organization’s settings';
  if (f.scope === 'user') return 'Your settings';
  return f.project_name;
}

export function modeText(mode: string): string {
  return mode ? (MODES[mode] ?? mode) : '';
}

export function total(f: PermissionFileSummary): number {
  return f.counts.allow + f.counts.ask + f.counts.deny;
}

/** How the file's row reads at a glance: the worst of its notes, or nothing to say. */
export function stateOf(f: PermissionFileSummary): { tone: string; text: string } {
  const notes = [...f.flagged.flatMap((r) => r.notes), ...f.mode_notes];
  const problems = notes.filter((n) => n.level === 'problem').length;
  if (problems)
    return { tone: 'warn', text: count(problems, 'rule does nothing', 'rules do nothing') };
  if (notes.length) return { tone: 'warn', text: count(notes.length, 'to look at', 'to look at') };
  return { tone: 'quiet', text: '' };
}

export function matchesSearch(f: PermissionFileSummary, text: string): boolean {
  const t = text.trim().toLowerCase();
  if (!t) return true;
  return [fileName(f), f.file, f.default_mode, ...f.flagged.map((r) => r.rule)].some((s) =>
    s.toLowerCase().includes(t),
  );
}

/** The rows A to Z by the name they show, the order the table keeps for ties in any sort. */
export function inNameOrder(files: readonly PermissionFileSummary[]): PermissionFileSummary[] {
  return [...files].sort(
    (a, b) => fileName(a).localeCompare(fileName(b)) || a.file.localeCompare(b.file),
  );
}

/** The table opens sorted by name, A to Z. */
export const PERMISSION_SORT: GridSort = { id: 'name', desc: false };

function countColumn(list: RuleList, header: string): GridColumn<PermissionFileSummary> {
  return {
    id: list,
    header,
    value: (f) => f.counts[list],
    text: (f) => f.counts[list].toLocaleString('en-US'),
    filter: 'number',
    align: 'end',
    firstDir: 'desc',
    fold: 'wide',
    size: 90,
  };
}

/** The table's columns: whose file it is, then how many rules each list holds. */
export function permissionColumns(): GridColumn<PermissionFileSummary>[] {
  return [
    {
      id: 'name',
      header: 'Settings file',
      value: fileName,
      filter: 'text',
      size: 260,
      minSize: 140,
      hideable: false,
      groupable: false,
    },
    {
      id: 'whose',
      header: 'Whose',
      value: (f) => GROUP_ORDER.indexOf(f.scope),
      text: (f) => GROUPS[f.scope].title,
      filter: 'choice',
      fold: 'wide',
      size: 180,
    },
    countColumn('allow', 'Allowed'),
    countColumn('ask', 'Asks'),
    countColumn('deny', 'Never'),
  ];
}

const TONES: Readonly<Record<PermissionScope, string>> = {
  managed: 'orange',
  user: 'blue',
  project: 'green',
  local: 'violet',
};

/**
 * The page's own grouping: a band per whose file it is, organization first. A project has at most one file in each
 * band, so there is no group per project inside them.
 */
export const PERMISSION_GROUPERS: readonly GridGrouper<PermissionFileSummary>[] = [
  {
    id: 'scope',
    label: 'Whose it is',
    key: (f) => f.scope,
    order: GROUP_ORDER,
    title: (k) => GROUPS[k as PermissionScope]?.title ?? k,
    text: (k) => GROUPS[k as PermissionScope]?.text ?? '',
    tone: (k) => TONES[k as PermissionScope] ?? '',
  },
];

export function headline(files: readonly PermissionFileSummary[]): string {
  const sum = (list: RuleList) => files.reduce((n, f) => n + f.counts[list], 0);
  const looks = files.reduce((n, f) => n + f.flagged.length + f.mode_notes.length, 0);
  const rules =
    `${count(files.length, 'settings file has', 'settings files have')} rules: ` +
    `${sum('allow').toLocaleString('en-US')} allowed, ${sum('ask').toLocaleString('en-US')} ask first, ` +
    `${sum('deny').toLocaleString('en-US')} never allowed.`;
  return looks ? `${rules} ${count(looks, 'thing is', 'things are')} worth a look.` : rules;
}

/** The rules of one list that match the filter, in the file's order. */
export function filterRules(rules: readonly RuleInfo[], text: string): readonly RuleInfo[] {
  const t = text.trim().toLowerCase();
  return t ? rules.filter((r) => r.rule.toLowerCase().includes(t)) : rules;
}

/**
 * Whether a typed rule is written as Tool or Tool(…). The engine checks it again, with Claude Code's own rules on
 * top; this only catches a typo before the round trip. '' when it looks right.
 */
export function ruleProblem(text: string): string {
  const t = text.trim();
  if (!t) return 'Type a rule first.';
  return /^[A-Za-z_*][\w.\-*]*\s*(\(.*\))?$/s.test(t)
    ? ''
    : 'Write a rule as Tool or Tool(…), for example Bash(npm test) or Read(src/**).';
}
