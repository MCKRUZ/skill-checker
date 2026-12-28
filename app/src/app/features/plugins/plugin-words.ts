import { SkillSummary, Verdict } from '../../core/models';
import { PluginInfo } from '../../core/plugin-models';
import { GridColumn } from '../../shared/data-grid/grid-model';
import { timeOf } from '../../shared/format';

const DAY = 86_400_000;

/** Claude Code's hook events, said as when they happen. */
const EVENTS: Readonly<Record<string, string>> = {
  SessionStart: 'When a session starts',
  SessionEnd: 'When a session ends',
  UserPromptSubmit: 'When you send a message',
  PreToolUse: 'Before a tool runs',
  PostToolUse: 'After a tool runs',
  PostToolUseFailure: 'After a tool fails',
  PermissionRequest: 'When Claude asks for permission',
  Stop: 'When Claude finishes a reply',
  StopFailure: 'When a reply fails',
  SubagentStart: 'When a subagent starts',
  SubagentStop: 'When a subagent finishes',
  PreCompact: 'Before the conversation is compacted',
  Notification: 'When Claude sends a notification',
};

/** "Before a tool runs" */
export function hookLine(h: { readonly event: string }): string {
  return EVENTS[h.event] ?? h.event;
}

const TOOL_NAME = /^[A-Za-z]\w*$/;

/**
 * The tools a hook watches, from its matchers (tool names or patterns such as "^(Bash|Read|mcp__.*)$"):
 * "Bash, Read and 1 more pattern". '' when the hook has no matcher.
 */
export function hookTools(matchers: readonly string[]): string {
  if (!matchers.length) return '';
  if (matchers.some((m) => m === '' || m === '*' || m === '.*')) return 'Every tool';
  const parts = matchers.flatMap((m) => m.replace(/^\^?\(?|\)?\$?$/g, '').split('|'));
  const names = [...new Set(parts.filter((x) => TOOL_NAME.test(x)))];
  const patterns = new Set(parts.filter((x) => x && !TOOL_NAME.test(x))).size;
  const more = patterns
    ? `${patterns} ${names.length ? 'more ' : ''}pattern${patterns === 1 ? '' : 's'}`
    : '';
  return [names.join(', '), more].filter(Boolean).join(' and ');
}

/** Where the plugin is on, in words. */
export function stateLine(p: PluginInfo): string {
  if (p.project)
    return `${p.on ? 'On' : 'Off'} in ${p.project_name}, the only project it is installed for`;
  const base = p.on ? 'On everywhere' : 'Off everywhere';
  return p.differs_in.length ? `${base} except ${p.differs_in.join(', ')}` : base;
}

/** Where it is installed, short: "Every project", "proj-b · shared". */
export function scopeTag(p: PluginInfo): string {
  switch (p.scope) {
    case 'project':
      return `${p.project_name} · shared`;
    case 'local':
      return `${p.project_name} · this computer`;
    case 'account':
      return 'Claude account';
    case 'user':
      return 'Every project';
  }
}

/** Where it is installed, in full, with Claude Code's own name for the scope. */
export function scopeLine(p: PluginInfo): string {
  switch (p.scope) {
    case 'project':
      return `Only ${p.project_name}, through its shared settings, so everyone who uses that repo gets it (project scope)`;
    case 'local':
      return `Only ${p.project_name}, and only on this computer (local scope)`;
    case 'account':
      return 'Every project, synced from your Claude.ai account';
    case 'user':
      return 'Every project on this computer (user scope)';
  }
}

export interface PluginUsage {
  readonly uses: number;
  readonly uses30: number;
  /** The newest run of any of its skills; '' when none was found. */
  readonly last: string;
  /** Its skills on the board whose latest check needs a look (REVIEW) or blocked them (BLOCK). */
  readonly flagged: number;
}

const FLAGGED: readonly Verdict[] = ['REVIEW', 'BLOCK'];

/** Runs and check results across the plugin's skills, from the board. */
export function pluginUsage(p: PluginInfo, byId: ReadonlyMap<string, SkillSummary>): PluginUsage {
  let uses = 0;
  let uses30 = 0;
  let last = '';
  let flagged = 0;
  for (const ref of p.skills) {
    const s = byId.get(ref.id);
    if (!s) continue;
    uses += s.usage?.uses ?? 0;
    uses30 += s.usage?.uses_30d ?? 0;
    const at = s.usage?.last_used ?? '';
    if (at && (!last || Date.parse(at) > Date.parse(last))) last = at;
    const verdict = s.latest_check?.verdict;
    if (verdict && FLAGGED.includes(verdict)) flagged++;
  }
  return { uses, uses30, last, flagged };
}

/** "Not used in 90 days" when it has skills and none of them ran in 90 days. */
export function idle(p: PluginInfo, u: PluginUsage, now = Date.now()): boolean {
  if (!p.details.skills.length) return false;
  return !u.last || now - Date.parse(u.last) > 90 * DAY;
}

export type PluginSort = 'name' | 'used' | 'unused' | 'updated' | 'tokens';

export const SORT_LABEL: Readonly<Record<PluginSort, string>> = {
  name: 'Name',
  used: 'Most used',
  unused: 'Least used',
  updated: 'Recently updated',
  tokens: 'Most context',
};

const RAN_TEXT = ['Last 30 days', '30 to 90 days ago', 'Not in 90 days', 'Has no skills'] as const;

/** When any of its skills last ran, as a place in RAN_TEXT. One with no skills can't run, so it isn't "unused". */
function ranIndex(p: PluginInfo, u: PluginUsage, now: number): number {
  if (!p.details.skills.length) return 3;
  if (idle(p, u, now)) return 2;
  return now - Date.parse(u.last) > 30 * DAY ? 1 : 0;
}

/** "On", "Off", or either "except in some projects". */
function onText(p: PluginInfo): string {
  return `${p.on ? 'On' : 'Off'}${p.differs_in.length ? ', except in some projects' : ''}`;
}

/** What the plugins list filters by. */
export function pluginColumns(
  usage: (p: PluginInfo) => PluginUsage,
  now = Date.now(),
): readonly GridColumn<PluginInfo>[] {
  return [
    {
      id: 'on',
      header: 'On or off',
      value: (p) => (p.on ? 0 : 2) + (p.differs_in.length ? 1 : 0),
      text: onText,
      filter: 'choice',
    },
    { id: 'scope', header: 'Installed for', value: scopeTag, filter: 'choice' },
    { id: 'market', header: 'Marketplace', value: (p) => p.marketplace, filter: 'choice' },
    {
      id: 'hooks',
      header: 'Runs hooks',
      value: (p) => (p.details.hooks.length || p.details.mod ? 'Yes' : 'No'),
      filter: 'choice',
    },
    { id: 'skills', header: 'Skills', value: (p) => p.details.skills.length, filter: 'number' },
    { id: 'runs', header: 'Runs, 30 d', value: (p) => usage(p).uses30, filter: 'number' },
    {
      id: 'ran',
      header: 'Skills last ran',
      value: (p) => ranIndex(p, usage(p), now),
      text: (p) => RAN_TEXT[ranIndex(p, usage(p), now)],
      filter: 'choice',
    },
    {
      id: 'tokens',
      header: 'Context',
      value: (p) => p.details.context_tokens,
      filter: 'number',
      unit: 'tokens',
      ranges: [
        { label: 'None', min: 0, max: 0 },
        { label: '500 or more', min: 500, max: null },
        { label: '2,000 or more', min: 2000, max: null },
      ],
    },
    {
      id: 'updated',
      header: 'Updated',
      value: (p) => timeOf(p.details.updated_at),
      filter: 'date',
    },
  ];
}

/** Free text over its name, description, keywords and the names of everything it adds. */
export function matchesText(p: PluginInfo, text: string): boolean {
  const q = text.trim().toLowerCase();
  if (!q) return true;
  const d = p.details;
  const parts = [...d.skills, ...d.commands, ...d.agents].map((x) => x.name);
  return [p.id, d.display_name, d.description, d.category, ...d.keywords, ...parts]
    .join(' ')
    .toLowerCase()
    .includes(q);
}

export function sortPlugins(
  list: readonly PluginInfo[],
  sort: PluginSort,
  usage: (p: PluginInfo) => PluginUsage,
): PluginInfo[] {
  const name = (p: PluginInfo) => p.details.display_name.toLowerCase();
  const byName = (a: PluginInfo, b: PluginInfo) => name(a).localeCompare(name(b));
  const time = (s: string) => (s ? Date.parse(s) : 0);
  const key: Record<PluginSort, (a: PluginInfo, b: PluginInfo) => number> = {
    name: () => 0,
    used: (a, b) => usage(b).uses30 - usage(a).uses30 || usage(b).uses - usage(a).uses,
    unused: (a, b) => usage(a).uses - usage(b).uses,
    updated: (a, b) => time(b.details.updated_at) - time(a.details.updated_at),
    tokens: (a, b) => b.details.context_tokens - a.details.context_tokens,
  };
  return [...list].sort((a, b) => key[sort](a, b) || byName(a, b));
}

/** "12 skills · 3 hooks · 1 MCP server", leaving out what it doesn't add. */
export function partsLine(p: PluginInfo): string {
  const d = p.details;
  const n = (count: number, one: string, many = `${one}s`) =>
    count ? `${count} ${count === 1 ? one : many}` : '';
  return [
    n(d.skills.length, 'skill'),
    n(d.commands.length, 'command'),
    n(d.agents.length, 'agent'),
    n(d.hooks.length, 'hook'),
    d.mod ? 'interface mod' : '',
    n(d.servers.length, 'MCP server'),
  ]
    .filter(Boolean)
    .join(' · ');
}

/** A URL worth linking: http or https only. */
export function webLink(url: string): string {
  return /^https?:\/\//i.test(url) ? url : '';
}
