import { SameNameCopy, SwitchChange, SwitchInfo } from '../core/models';
import { folderName } from './origin-tags';

function where(project: string): string {
  return project ? `in ${folderName(project)}` : 'everywhere';
}

/** A switch change in a few words: "Switched off everywhere", "Plugin switched on in proj-a (undone)". */
export function switchSummary(c: SwitchChange): string {
  const plugin = c.section === 'enabledPlugins';
  const on = plugin ? c.after === true : c.after !== 'off';
  const what = `${plugin ? 'Plugin switched' : 'Switched'} ${on ? 'on' : 'off'} ${where(c.project)}`;
  const by = c.source === 'seen' ? ' (outside skillcheck)' : '';
  return `${what}${by}${c.undone_at ? ' (undone)' : ''}`;
}

/** One line of a skill's switch history: every entry one choice wrote, undone together. */
export interface SwitchGroup {
  /** The newest entry's id; undoing it undoes the whole group. */
  readonly id: string;
  readonly at: string;
  readonly undone_at: string | null;
  readonly text: string;
}

/**
 * A skill's switch changes, newest first, one line per choice: "Switched off everywhere, on in proj-a, proj-b".
 * A project entry removed alongside an everywhere change just follows it, so it isn't named. Removed on its own,
 * it flips the project from what the entry said.
 */
export function switchGroups(changes: readonly SwitchChange[]): SwitchGroup[] {
  const groups = new Map<string, SwitchChange[]>();
  for (const c of changes) {
    const key = c.batch || c.id;
    groups.set(key, [...(groups.get(key) ?? []), c]);
  }
  return [...groups.values()].map((rows) => ({
    id: rows[0].id,
    at: rows[0].at,
    undone_at: rows[0].undone_at,
    text: groupText(rows),
  }));
}

function groupText(rows: readonly SwitchChange[]): string {
  const everywhere = rows.find((c) => !c.project);
  const local = rows.filter((c) => c.project && (c.after !== null || !everywhere));
  const on = (c: SwitchChange) => (c.after === null ? c.before === 'off' : c.after !== 'off');
  const names = (want: boolean) =>
    local.filter((c) => on(c) === want).map((c) => folderName(c.project));
  const parts = [
    ...(everywhere ? [`${on(everywhere) ? 'on' : 'off'} everywhere`] : []),
    ...[true, false]
      .map((want) => [want ? 'on' : 'off', names(want)] as const)
      .filter(([, n]) => n.length)
      .map(([word, n]) => `${word} in ${n.join(', ')}`),
  ];
  const by = rows[0].source === 'seen' ? ' (outside skillcheck)' : '';
  return `Switched ${parts.join(', ')}${by}${rows[0].undone_at ? ' (undone)' : ''}`;
}

/** Where a skill is switched off, in words, or '' when it is on wherever it applies. */
export function switchLine(info: SwitchInfo | null | undefined, project = ''): string {
  if (!info || info.state === 'on') return '';
  if (project) return `Off in ${folderName(project)}`;
  if (info.state === 'off') {
    return info.on_in.length ? `Off everywhere except ${info.on_in.join(', ')}` : 'Off everywhere';
  }
  return `Off in ${info.off_in.join(', ')}`;
}

/** A short tag for the board: "Off", "Off in 2 projects", or '' when it is on. */
export function switchTag(info: SwitchInfo | null | undefined): string {
  if (!info || info.state === 'on') return '';
  if (info.state === 'off') return 'Off';
  const n = info.off_in.length;
  return n === 1 ? `Off in ${info.off_in[0]}` : `Off in ${n} projects`;
}

/** What Claude Code does with another copy of the same name, in one sentence. */
export function roleLine(c: SameNameCopy): string {
  const project = folderName(String(c.origin['project'] ?? ''));
  switch (c.role) {
    case 'plugin':
      return `Runs as /${String(c.origin['plugin'] ?? '').split('@')[0]}:${c.name}, beside the others.`;
    case 'claude_ai':
      return 'Synced from your Claude.ai account.';
    case 'global':
      return "The global copy: wherever it is on, it runs instead of a project's own copy.";
    case 'aside':
      return "The global copy, set aside: Claude Code doesn't load it, so the projects' own copies run.";
    case 'project':
      return `Runs in ${project}.`;
    case 'project_shadowed':
      return `Doesn't run in ${project}: the global copy runs there instead.`;
    case 'off':
      return `Off in ${project}: the switch goes by name, so it covers this copy too.`;
  }
}
