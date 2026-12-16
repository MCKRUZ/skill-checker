import { HookInfo, HookList, HookScope } from '../../core/hook-models';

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
  ].some((s) => s.toLowerCase().includes(q));
}

export interface Section {
  readonly scope: GroupScope;
  readonly title: string;
  readonly text: string;
  readonly items: readonly HookInfo[];
}

function byMoment(a: HookInfo, b: HookInfo): number {
  const order = (e: string) => EVENT_ORDER.get(e) ?? EVENTS.length;
  return (
    order(a.event) - order(b.event) ||
    a.event.localeCompare(b.event) ||
    a.project_name.localeCompare(b.project_name) ||
    a.plugin.localeCompare(b.plugin) ||
    a.group - b.group ||
    a.index - b.index
  );
}

/** Groups by whose hook it is, each in the order its moments come in a session; empty groups are left out. */
export function sections(hooks: readonly HookInfo[]): Section[] {
  return GROUP_ORDER.map((scope) => ({
    scope,
    ...GROUPS[scope],
    items: hooks.filter((h) => groupOf(h.scope) === scope).sort(byMoment),
  })).filter((s) => s.items.length);
}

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
