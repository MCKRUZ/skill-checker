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

/** Where a skill is switched off, in words, or '' when it is on wherever it applies. */
export function switchLine(info: SwitchInfo | null | undefined, project = ''): string {
  if (!info || info.state === 'on') return '';
  if (project) return `Off in ${folderName(project)}`;
  if (info.state === 'off') {
    return info.on_in.length
      ? `Off everywhere except ${info.on_in.join(', ')}`
      : 'Off everywhere';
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
