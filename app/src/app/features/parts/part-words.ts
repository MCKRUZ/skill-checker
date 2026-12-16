import { FieldValue, PartInfo, PartKind, PartScope } from '../../core/part-models';

export interface KindWords {
  readonly title: string;
  readonly one: string;
  readonly many: string;
  readonly about: string;
}

export const KIND_WORDS: Readonly<Record<PartKind, KindWords>> = {
  agents: {
    title: 'Agents',
    one: 'agent',
    many: 'agents',
    about: 'Helpers Claude can hand a task to, each with its own instructions and tools.',
  },
  commands: {
    title: 'Commands',
    one: 'command',
    many: 'commands',
    about: 'Prompts you start by typing / and their name.',
  },
};

export const SCOPE_HEADINGS: Readonly<Record<PartScope, { title: string; text: string }>> = {
  user: { title: 'Yours', text: 'In your own folder, so they load in every project.' },
  project: { title: 'In projects', text: 'Kept in one project’s folder; they load only there.' },
  plugin: {
    title: 'From plugins',
    text: 'They come and go with their plugin and are only shown here.',
  },
};

const SCOPES: readonly PartScope[] = ['user', 'project', 'plugin'];

export type Tone = 'good' | 'quiet' | 'warn';

/** How it is shown in a list: a command with its slash; an agent file with no name by its file name. */
export function title(p: PartInfo): string {
  if (!p.name) return fileName(p.file);
  return p.kind === 'commands' ? `/${p.name}` : p.name;
}

export function fileName(path: string): string {
  return path.split(/[\\/]/).pop() ?? path;
}

export function whereText(p: PartInfo): string {
  if (p.scope === 'user') return 'Yours, in every project';
  if (p.scope === 'project') return p.project_name;
  return p.project_name ? `${p.plugin}, for ${p.project_name}` : p.plugin;
}

function count(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`;
}

/** Whether Claude Code loads it, and if not, why, in a few words. */
export function stateOf(p: PartInfo): { text: string; tone: Tone } {
  if (!p.name) return { text: 'Not loaded: no name', tone: 'warn' };
  if (p.problems.length) return { text: 'Loads, with a problem', tone: 'warn' };
  if (p.plugin_on === false) {
    return p.plugin_differs.length
      ? {
          text: `Plugin on in ${count(p.plugin_differs.length, 'project', 'projects')}`,
          tone: 'quiet',
        }
      : { text: 'Plugin off', tone: 'quiet' };
  }
  if (p.replaced_by === 'skill' && !p.replaced_in.length) {
    return { text: 'A skill runs instead', tone: 'quiet' };
  }
  if (p.replaced_in.length) {
    return {
      text: `Replaced in ${count(p.replaced_in.length, 'project', 'projects')}`,
      tone: 'quiet',
    };
  }
  return { text: 'Loads', tone: 'good' };
}

/** The longer sentence for the detail pane; '' when nothing replaces it. */
export function replacedText(p: PartInfo): string {
  const what =
    p.replaced_by === 'skill' ? `A skill named ${p.name}` : `The project’s own agent ${p.name}`;
  if (p.replaced_by === 'skill' && !p.replaced_in.length) {
    return `A skill named ${p.name} loads everywhere this does, and Claude Code runs the skill instead.`;
  }
  if (!p.replaced_in.length) return '';
  return `${what} runs instead in ${p.replaced_in.join(', ')}.`;
}

const FIELD_LABELS: Readonly<Record<string, string>> = {
  model: 'Model',
  tools: 'Tools it may use',
  disallowedTools: 'Tools it may not use',
  'allowed-tools': 'Tools it may use',
  'disallowed-tools': 'Tools it may not use',
  color: 'Colour',
  'argument-hint': 'Arguments',
  'disable-model-invocation': 'Only you can start it',
  'user-invocable': 'You can start it with /',
  permissionMode: 'Permission mode',
  maxTurns: 'Most turns',
  effort: 'Effort',
  skills: 'Skills it loads',
  mcpServers: 'MCP servers',
  memory: 'Memory',
  isolation: 'Isolation',
  background: 'Runs in the background',
};

export function fieldRows(
  fields: Readonly<Record<string, FieldValue>>,
): { label: string; value: string }[] {
  return Object.entries(fields).map(([key, v]) => ({
    label: FIELD_LABELS[key] ?? key,
    value: Array.isArray(v)
      ? v.join(', ')
      : typeof v === 'boolean'
        ? v
          ? 'Yes'
          : 'No'
        : String(v),
  }));
}

export function matchesSearch(p: PartInfo, text: string): boolean {
  const t = text.trim().toLowerCase();
  if (!t) return true;
  return [p.name, p.description, p.project_name, p.plugin, fileName(p.file)].some((x) =>
    x.toLowerCase().includes(t),
  );
}

export interface Section {
  readonly scope: PartScope;
  readonly title: string;
  readonly text: string;
  readonly items: readonly PartInfo[];
}

/** Yours first, then projects' (by project), then plugins' (by plugin); empty groups left out. */
export function sections(items: readonly PartInfo[]): Section[] {
  return SCOPES.map((scope) => ({
    scope,
    ...SCOPE_HEADINGS[scope],
    items: items
      .filter((p) => p.scope === scope)
      .sort(
        (a, b) =>
          (a.project_name || a.plugin).localeCompare(b.project_name || b.plugin) ||
          title(a).localeCompare(title(b)),
      ),
  })).filter((s) => s.items.length);
}

/** How many are yours, how many projects have their own, and how many plugins bring. */
export function headline(items: readonly PartInfo[], words: KindWords): string {
  const yours = items.filter((p) => p.scope === 'user' && p.name).length;
  const projects = new Set(items.filter((p) => p.scope === 'project').map((p) => p.project)).size;
  const plugins = items.filter((p) => p.scope === 'plugin' && p.name).length;
  const own = count(yours, words.one, words.many);
  const withOwn = count(projects, 'project has its own', 'projects have their own');
  return `You have ${own} of your own, ${withOwn}, and plugins bring ${plugins}.`;
}
