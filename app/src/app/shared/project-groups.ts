import { ProjectChoice } from '../core/models';

export interface ProjectGroup {
  readonly label: string;
  readonly items: readonly ProjectChoice[];
}

export const OTHER_FOLDERS = 'Other folders you opened Claude Code in';

/** The projects, then the other folders Claude Code was opened in; a group with nothing in it is left out. */
export function projectGroups(list: readonly ProjectChoice[]): ProjectGroup[] {
  return [
    { label: 'Projects', items: list.filter((p) => p.group !== 'other') },
    { label: OTHER_FOLDERS, items: list.filter((p) => p.group === 'other') },
  ].filter((g) => g.items.length);
}
