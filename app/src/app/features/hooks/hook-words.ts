import { HookInfo, HookList, HookScope } from '../../core/hook-models';
import { GridColumn, GridGrouper, GridSort } from '../../shared/data-grid/grid-model';

/** When each event fires, in plain words, in the order they happen in a session. Others show their own name. */
const EVENTS: readonly (readonly [string, string])[] = [
  ['SessionStart', 'When a session starts'],
  ['UserPromptSubmit', 'When you send a message'],
  ['PreToolUse', 'Before Claude uses a tool'],
  ['PermissionRequest', 'When Claude asks for permission'],
  ['PostToolUse', 'After a tool finishes'],
  ['PostToolUseFailure', 'After a tool fails'],
  ['Notification', 'When Claude sends a notification'],
  ['SubagentStart', 'When a helper agent starts'],
  ['SubagentStop', 'When a helper agent finishes'],
  ['Stop', 'When Claude finishes answering'],
  ['StopFailure', 'When an answer stops on an error'],
  ['PreCompact', 'Before the conversation is compacted'],
  ['TeammateIdle', 'When a teammate agent goes idle'],
  ['TaskCompleted', 'When a task is marked done'],
  ['SessionEnd', 'When a session ends'],
];
const EVENT_WORDS = new Map(EVENTS);
const EVENT_ORDER = new Map(EVENTS.map(([e], i) => [e, i]));
const TOOL_EVENTS = new Set([
  'PreToolUse',
  'PostToolUse',
  'PostToolUseFailure',
  'PermissionRequest',
]);
const MATCH_ALL = new Set(['', '*', '.*']);

export type GroupScope = 'user' | 'project' | 'plugin' | 'managed';

export const GROUPS: Readonly<Record<GroupScope, { title: string; text: string }>> = {
  user: { title: 'Yours', text: 'In your own settings, so they run in every project.' },
  project: { title: 'In projects', text: 'In one project’s settings; they run only there.' },
  plugin: {
    title: 'From plugins',
    text: 'They run while their plugin is on and are only shown here.',
  },
  managed: { title: 'From your organization', text: 'Set by your organization; only shown here.' },
};
const GROUP_ORDER: readonly GroupScope[] = ['user', 'project', 'plugin', 'managed'];

const TYPE_WORDS: Readonly<Record<string, string>> = {
  command: 'Runs a command',
  prompt: 'Asks Claude to judge',
  agent: 'Hands it to an agent',
  http: 'Sends it to a web address',
  mcp_tool: 'Calls an MCP tool',
};

export type Tone = 'good' | 'quiet' | 'warn';

export function eventWords(event: string): string {
  return EVENT_WORDS.get(event) ?? event;
}

function groupOf(scope: HookScope): GroupScope {
  return scope === 'local' ? 'project' : scope;
}

export function typeWords(type: string): string {
  return TYPE_WORDS[type] ?? type;
}

/** What it is limited to: 'Every tool', a tool pattern, or '' when it fires every time its event does. */
export function forText(h: HookInfo): string {
  if (MATCH_ALL.has(h.matcher)) return TOOL_EVENTS.has(h.event) ? 'Every tool' : '';
  return h.matcher;
}

/** The command, or the prompt, address or tool of the other kinds. */
export function whatText(h: HookInfo): string {
  return h.command || h.detail;
}

const WHY_MAX = 110;

function fileName(path: string): string {
  return path.split(/[\\/]/).pop() ?? '';
}

function pluginName(h: HookInfo): string {
  return h.plugin.split('@')[0];
}

/** Its first sentence, cut at a word when longer than a row holds. */
function firstSentence(text: string): string {
  const s = /^.*?[.!?](?=\s|$)/.exec(text)?.[0] ?? text;
  if (s.length <= WHY_MAX) return s;
  const cut = s.slice(0, WHY_MAX);
  return `${cut.slice(0, cut.lastIndexOf(' ')).replace(/[,;:]$/, '')}…`;
}

/** The row's lead: the first sentence of why it is there; with nothing to say, the script's name or the command. */
export function whyText(h: HookInfo): string {
  if (h.purpose) return firstSentence(h.purpose);
  return fileName(h.script) || whatText(h);
}

/** The small line under the lead: the script it runs, or what kind of hook it is. */
export function runsText(h: HookInfo): string {
  if (h.script) return fileName(h.script);
  return h.type === 'command' ? h.command : typeWords(h.type);
}

/** Where the words about the hook come from, so they read as its author's claim; '' with no words. */
export function purposeSource(h: HookInfo): string {
  if (!h.purpose) return '';
  switch (h.purpose_from) {
    case 'script':
      return `From the note at the top of ${fileName(h.script)}`;
    case 'prompt':
      return 'The prompt it gives Claude';
    case 'hooks_file':
      return `From the ${pluginName(h)} plugin’s hook file`;
    case 'plugin':
      return `From the ${pluginName(h)} plugin’s description`;
    case 'status':
      return 'What it shows while it runs';
    default:
      return '';
  }
}

/** What the side panel says when nothing says why the hook is there. */
export function noPurposeText(h: HookInfo): string {
  if (h.script)
    return `${fileName(h.script)} has no note at its top saying why. Add one and it shows here.`;
  if (h.type === 'command') return 'It runs a command directly, and nothing says why.';
  return 'Nothing says why it’s here.';
}

/** What the narrow table folds away, under what it's for: its tool limit, folder or plugin, and where it is set. */
export function foldedText(h: HookInfo): string {
  return [forText(h), familyText(h), whereText(h)].filter(Boolean).join(' · ');
}

/** The folder its script sits in, or the plugin it comes with. */
export function familyText(h: HookInfo): string {
  if (h.scope === 'plugin') return pluginName(h);
  return h.family;
}

export function whereText(h: HookInfo): string {
  if (h.scope === 'user') return 'Yours, in every project';
  if (h.scope === 'project') return h.project_name;
  if (h.scope === 'local') return `${h.project_name}, this computer only`;
  if (h.scope === 'managed') return 'Your organization';
  return h.project_name ? `${h.plugin}, for ${h.project_name}` : h.plugin;
}

function count(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`;
}

/** Why it doesn't run at all: every hook is switched off where it would run. '' when nothing stops it. */
export function offBecause(h: HookInfo, list: HookList): string {
  if (h.scope === 'managed') return '';
  if (list.managed_only) return 'Your organization lets only its own hooks run.';
  if (list.disabled_by.some((d) => d.scope === 'user')) {
    return 'Your settings switch every hook off (disableAllHooks).';
  }
  if (h.project && list.disabled_by.some((d) => d.project_name === h.project_name)) {
    return `${h.project_name}’s settings switch every hook off there (disableAllHooks).`;
  }
  return '';
}

/** Whether it runs at its moment: everywhere it applies, nowhere, or only in some projects (its plugin is on there). */
export type RunState = 'runs' | 'off' | 'some';

export function runState(h: HookInfo, list: HookList): RunState {
  if (offBecause(h, list)) return 'off';
  if (h.plugin_on === false) return h.plugin_differs.length ? 'some' : 'off';
  return 'runs';
}

/** Whether it runs, in a few words. */
export function stateOf(h: HookInfo, list: HookList): { text: string; tone: Tone } {
  if (offBecause(h, list)) return { text: 'Off: all hooks are off', tone: 'quiet' };
  if (h.notes.some((n) => n.level === 'problem')) return { text: 'Has a problem', tone: 'warn' };
  if (h.plugin_on === false) {
    return h.plugin_differs.length
      ? {
          text: `Plugin on in ${count(h.plugin_differs.length, 'project', 'projects')}`,
          tone: 'quiet',
        }
      : { text: 'Plugin off', tone: 'quiet' };
  }
  if (h.notes.length) return { text: 'Runs, worth a look', tone: 'quiet' };
  return { text: 'Runs', tone: 'good' };
}

export function timeoutText(h: HookInfo): string {
  if (h.timeout === null) return 'Claude Code’s default';
  return count(h.timeout, 'second', 'seconds');
}

export function matchesSearch(h: HookInfo, text: string): boolean {
  const q = text.trim().toLowerCase();
  if (!q) return true;
  return [
    h.event,
    eventWords(h.event),
    h.matcher,
    h.command,
    h.detail,
    h.plugin,
    h.project_name,
    h.status_message,
    h.purpose,
    h.script,
    h.family,
  ].some((s) => s.toLowerCase().includes(q));
}

function momentRank(event: string): number {
  return EVENT_ORDER.get(event) ?? EVENTS.length;
}

function byMoment(a: HookInfo, b: HookInfo): number {
  return (
    momentRank(a.event) - momentRank(b.event) ||
    a.event.localeCompare(b.event) ||
    a.project_name.localeCompare(b.project_name) ||
    a.plugin.localeCompare(b.plugin) ||
    a.group - b.group ||
    a.index - b.index
  );
}

/** The hooks in the order their moments come in a session, the order the table keeps for ties in any sort. */
export function inMomentOrder(hooks: readonly HookInfo[]): HookInfo[] {
  return [...hooks].sort(byMoment);
}

/** The table opens in session order: the moments as they come. */
export const HOOK_SORT: GridSort = { id: 'moment', desc: false };

const TONE_RANK: Readonly<Record<Tone, number>> = { good: 0, quiet: 1, warn: 2 };

/**
 * The Hooks table's columns. Each sorts either way; the first click goes moments in session order, tool limits
 * and places A to Z, and problems first. A hook with no tool limit sorts last either way.
 */
export function hookColumns(list: HookList): GridColumn<HookInfo>[] {
  return [
    {
      id: 'why',
      header: 'What it’s for',
      value: whyText,
      filter: 'text',
      size: 360,
      minSize: 200,
      hideable: false,
    },
    {
      id: 'moment',
      header: 'When it runs',
      value: (h) => momentRank(h.event),
      text: (h) => eventWords(h.event),
      filter: 'choice',
      size: 190,
      minSize: 120,
    },
    {
      id: 'for',
      header: 'Runs for',
      value: (h) => forText(h) || null,
      text: (h) => forText(h) || 'Every time',
      filter: 'choice',
      fold: 'wide',
      size: 120,
    },
    {
      id: 'family',
      header: 'Belongs to',
      value: (h) => familyText(h) || null,
      text: (h) => familyText(h) || 'No script',
      filter: 'choice',
      fold: 'wide',
      size: 150,
    },
    { id: 'where', header: 'Where', value: whereText, filter: 'choice', fold: 'wide', size: 180 },
    {
      id: 'state',
      header: 'Runs',
      value: (h) => TONE_RANK[stateOf(h, list).tone],
      text: (h) => stateOf(h, list).text,
      firstDir: 'desc',
      filter: 'choice',
      size: 150,
    },
  ];
}

const TONES: Readonly<Record<GroupScope, string>> = {
  user: 'blue',
  project: 'green',
  plugin: 'violet',
  managed: 'orange',
};

/** The page's own grouping: a band per whose hook it is, a project's local ones with its shared ones. */
export const HOOK_GROUPERS: readonly GridGrouper<HookInfo>[] = [
  {
    id: 'whose',
    label: 'Whose it is',
    key: (h) => groupOf(h.scope),
    order: GROUP_ORDER,
    title: (k) => GROUPS[k as GroupScope]?.title ?? k,
    text: (k) => GROUPS[k as GroupScope]?.text ?? '',
    tone: (k) => TONES[k as GroupScope] ?? '',
  },
];

export function headline(hooks: readonly HookInfo[]): string {
  const n = (scope: GroupScope) => hooks.filter((h) => groupOf(h.scope) === scope).length;
  const parts = [
    `You have ${count(n('user'), 'hook', 'hooks')} of your own`,
    n('project') ? `${n('project')} in projects` : '',
    n('plugin') ? `plugins bring ${n('plugin')}` : '',
    n('managed') ? `your organization sets ${n('managed')}` : '',
  ].filter(Boolean);
  const last = parts.length > 1 ? `, and ${parts.pop()}` : '';
  return `${parts.join(', ')}${last}.`;
}

/** Timeout as typed: whole seconds 1–3600, or empty for the default. undefined when it isn't valid. */
export function parseTimeout(text: string): number | null | undefined {
  const t = text.trim();
  if (!t) return null;
  if (!/^\d+$/.test(t)) return undefined;
  const n = Number(t);
  return n >= 1 && n <= 3600 ? n : undefined;
}
