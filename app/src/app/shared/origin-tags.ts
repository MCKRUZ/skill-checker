/**
 * Two labels for a skill: where Claude Code applies it (everywhere, or one project) and where it came from.
 * The engine records both in the skill's origin when it imports from Claude Code; a skill imported from GitHub
 * or a folder is not one Claude Code loads, so it has no "where" label.
 */
export type FromKind =
  | 'own'
  | 'pack'
  | 'claude_ai'
  | 'plugin'
  | 'project'
  | 'project_link'
  | 'link'
  | 'github'
  | 'folder'
  | 'made';

export interface OriginTags {
  /** "Global", "Project: <folder>", "Set aside", or null when Claude Code never loaded the skill. */
  readonly where: string | null;
  /** A stable value for the "where" filter: 'global', 'project:<path>', 'aside' or 'none'. */
  readonly whereKey: string;
  readonly from: string;
  readonly fromKind: FromKind;
}

export const FROM_KIND_LABEL: Record<FromKind, string> = {
  own: 'Your skills folder',
  pack: 'Skill packs',
  claude_ai: 'Claude.ai account',
  plugin: 'Plugins',
  project: 'Project folders',
  project_link: 'Linked from projects',
  link: 'Other linked folders',
  github: 'GitHub imports',
  folder: 'Folder imports',
  made: 'Made in skillcheck',
};

type Origin = Readonly<Record<string, unknown>>;

function text(v: unknown): string {
  return typeof v === 'string' ? v : '';
}

export function folderName(path: string): string {
  const parts = path.split(/[\\/]+/).filter(Boolean);
  return parts[parts.length - 1] ?? path;
}

function from(o: Origin): { from: string; fromKind: FromKind } {
  switch (o['via']) {
    case 'own':
      return { from: 'Your skills folder', fromKind: 'own' };
    case 'pack':
      return {
        from: o['repo'] ? `Skill pack: ${text(o['repo'])}` : 'Skill pack',
        fromKind: 'pack',
      };
    case 'claude_ai':
      return { from: 'Claude.ai account', fromKind: 'claude_ai' };
    case 'plugin':
      return { from: `Plugin: ${text(o['plugin']).split('@')[0]}`, fromKind: 'plugin' };
    case 'project':
      return { from: "The project's skills folder", fromKind: 'project' };
    case 'project_link':
      return {
        from: `Linked from ${folderName(text(o['linked_from']))}`,
        fromKind: 'project_link',
      };
    case 'link':
      return { from: 'Linked folder', fromKind: 'link' };
  }
  if (o['type'] === 'github')
    return { from: `GitHub: ${text(o['owner'])}/${text(o['repo'])}`, fromKind: 'github' };
  if (o['type'] === 'made') return { from: 'Made in skillcheck', fromKind: 'made' };
  return { from: 'Folder', fromKind: 'folder' };
}

export function originTags(origin: Origin): OriginTags {
  const project = text(origin['project']);
  const where =
    origin['applies'] === 'global'
      ? { where: 'Global', whereKey: 'global' }
      : origin['applies'] === 'project'
        ? { where: `Project: ${folderName(project)}`, whereKey: `project:${project}` }
        : origin['applies'] === 'aside'
          ? { where: 'Set aside', whereKey: 'aside' }
          : { where: null, whereKey: 'none' };
  return { ...where, ...from(origin) };
}
