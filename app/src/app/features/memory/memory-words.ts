import { MemoryItem, MemoryScope } from '../../core/memory-models';
import { GridColumn, GridGrouper } from '../../shared/data-grid/grid-model';

export type GroupScope = 'user' | 'project' | 'auto' | 'managed';

export const GROUPS: Readonly<Record<GroupScope, { title: string; text: string }>> = {
  user: { title: 'Yours', text: 'Your own instructions and rules; they load in every project.' },
  project: {
    title: 'In projects',
    text: 'A project’s instructions and rules; they load only there.',
  },
  auto: {
    title: 'Claude’s own notes',
    text: 'What Claude wrote down for itself in each project (auto memory).',
  },
  managed: { title: 'From your organization', text: 'Set by your organization; only shown here.' },
};
const GROUP_ORDER: readonly GroupScope[] = ['user', 'project', 'auto', 'managed'];
const KIND_ORDER: Readonly<Record<string, number>> = { memory: 0, rule: 1, auto: 2 };
/** The size the docs suggest keeping a CLAUDE.md under. */
export const SUGGESTED_LINES = 200;

export type Tone = 'good' | 'quiet' | 'warn';

function groupOf(m: MemoryItem): GroupScope {
  if (m.kind === 'auto') return 'auto';
  return m.scope === 'local' ? 'project' : (m.scope as Exclude<MemoryScope, 'local'>);
}

function count(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`;
}

export function kindWords(m: MemoryItem): string {
  if (m.kind === 'rule') return 'A rule';
  if (m.kind === 'auto') return 'Claude’s own notes';
  return m.scope === 'local' ? 'Instructions for this computer only' : 'Instructions';
}

export function whereText(m: MemoryItem): string {
  if (m.scope === 'user') return 'Yours, in every project';
  if (m.scope === 'managed') return 'Your organization';
  if (m.scope === 'local') return `${m.project_name}, this computer only`;
  return m.project_name;
}

/** When it loads, in one line for the list. */
export function stateOf(m: MemoryItem): { text: string; tone: Tone } {
  if (m.off === 'excluded') return { text: 'Off: excluded in settings', tone: 'quiet' };
  if (m.off === 'auto_memory_off') return { text: 'Off: auto memory is off', tone: 'quiet' };
  if (m.problems.length) return { text: 'Loads, with a problem', tone: 'warn' };
  if (m.paths.length) return { text: 'With matching files', tone: 'good' };
  if (m.kind === 'auto' && m.lines > SUGGESTED_LINES) {
    return { text: `First ${SUGGESTED_LINES} lines load`, tone: 'quiet' };
  }
  return { text: 'Every session', tone: 'good' };
}

/** When it loads, in full, for the detail pane. */
export function loadsText(m: MemoryItem): string {
  if (m.off === 'excluded') {
    return 'It doesn’t load: a claudeMdExcludes pattern in your settings leaves it out.';
  }
  if (m.off === 'auto_memory_off') {
    return 'It doesn’t load: auto memory is switched off (autoMemoryEnabled) for this project.';
  }
  if (m.kind === 'auto') {
    const more = m.topics
      ? ` Its ${count(m.topics, 'other note', 'other notes')} are read when needed.`
      : '';
    return `The first ${SUGGESTED_LINES} lines (at most 25 KB) load at the start of each session.${more}`;
  }
  if (m.paths.length) return 'Only when Claude reads or edits files that match:';
  return 'At the start of every session.';
}

/** A note on size, or '' when it is within what the docs suggest. */
export function sizeNote(m: MemoryItem): string {
  if (m.kind !== 'memory' || m.lines <= SUGGESTED_LINES) return '';
  return `It has ${m.lines} lines; the docs suggest keeping a CLAUDE.md under ${SUGGESTED_LINES}.`;
}

export function fileName(path: string): string {
  return path.split(/[\\/]/).pop() ?? path;
}

export function matchesSearch(m: MemoryItem, text: string): boolean {
  const q = text.trim().toLowerCase();
  if (!q) return true;
  return [m.name, m.project_name, m.file, ...m.paths].some((s) => s.toLowerCase().includes(q));
}

function byPlace(a: MemoryItem, b: MemoryItem): number {
  return (
    GROUP_ORDER.indexOf(groupOf(a)) - GROUP_ORDER.indexOf(groupOf(b)) ||
    a.project_name.localeCompare(b.project_name) ||
    KIND_ORDER[a.kind] - KIND_ORDER[b.kind] ||
    a.name.localeCompare(b.name) ||
    a.file.localeCompare(b.file)
  );
}

/**
 * The rows in the page's own order: whose file it is, then project, then each project's instructions before
 * its rules, then name. The table keeps this order until the person sorts by a column.
 */
export function inPlaceOrder(items: readonly MemoryItem[]): MemoryItem[] {
  return [...items].sort(byPlace);
}

const TONE_RANK: Readonly<Record<Tone, number>> = { warn: 0, quiet: 1, good: 2 };

/** The table's columns. "Loads" puts the ones with a problem first, then the ones that don't load. */
export function memoryColumns(): GridColumn<MemoryItem>[] {
  return [
    {
      id: 'name',
      header: 'File',
      value: (m) => m.name,
      filter: 'text',
      size: 300,
      minSize: 140,
      hideable: false,
      groupable: false,
    },
    { id: 'where', header: 'Where', value: whereText, filter: 'choice', fold: 'wide', size: 220 },
    {
      id: 'state',
      header: 'Loads',
      value: (m) => TONE_RANK[stateOf(m).tone],
      text: (m) => stateOf(m).text,
      filter: 'choice',
      size: 180,
    },
  ];
}

const TONES: Readonly<Record<GroupScope, string>> = {
  user: 'blue',
  project: 'green',
  auto: 'violet',
  managed: 'orange',
};

/** The page's own grouping: whose file it is, then one group per project inside projects' files and notes. */
export const MEMORY_GROUPERS: readonly GridGrouper<MemoryItem>[] = [
  {
    id: 'scope',
    label: 'Whose it is',
    key: groupOf,
    order: GROUP_ORDER,
    title: (k) => GROUPS[k as GroupScope]?.title ?? k,
    text: (k) => GROUPS[k as GroupScope]?.text ?? '',
    tone: (k) => TONES[k as GroupScope] ?? '',
  },
  {
    id: 'inside',
    label: 'Project',
    key: (m) => {
      const band = groupOf(m);
      return band === 'project' || band === 'auto' ? m.project_name || null : null;
    },
  },
];

export function headline(items: readonly MemoryItem[]): string {
  const n = (scope: GroupScope) => items.filter((m) => groupOf(m) === scope).length;
  const parts = [
    `You have ${count(n('user'), 'file', 'files')} of your own`,
    n('project') ? `projects have ${n('project')}` : '',
    n('auto') ? `Claude keeps notes in ${count(n('auto'), 'project', 'projects')}` : '',
  ].filter(Boolean);
  const last = parts.length > 1 ? `, and ${parts.pop()}` : '';
  return `${parts.join(', ')}${last}.`;
}
