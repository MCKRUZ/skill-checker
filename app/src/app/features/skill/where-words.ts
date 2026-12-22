import { ProjectChoice, SkillWhere } from '../../core/models';

/** The four ways a personal skill can be on; a project's own skill uses only 'everywhere' (on) and 'nowhere' (off). */
export type WhereMode = 'everywhere' | 'except' | 'only' | 'nowhere';

export const MODES: readonly { readonly mode: WhereMode; readonly label: string }[] = [
  { mode: 'everywhere', label: 'On everywhere' },
  { mode: 'except', label: 'On everywhere, except in the projects I tick' },
  { mode: 'only', label: 'On only in the projects I tick' },
  { mode: 'nowhere', label: 'Off everywhere' },
];

/** Whether the mode uses the project list. */
export function picks(mode: WhereMode): boolean {
  return mode === 'except' || mode === 'only';
}

/** The mode that reads back where the skill is on now. */
export function modeOf(where: SkillWhere): WhereMode {
  if (where.base === 'on') return where.except_in.length ? 'except' : 'everywhere';
  return where.except_in.length ? 'only' : 'nowhere';
}

/** What the engine is asked for: on or off everywhere, the other way round in the projects ticked. */
export function choiceOf(
  mode: WhereMode,
  ticked: ReadonlySet<string>,
): { base: 'on' | 'off'; except_in: string[] } {
  const base = mode === 'everywhere' || mode === 'except' ? 'on' : 'off';
  return { base, except_in: picks(mode) ? [...ticked] : [] };
}

/** Whether the choice is where the skill is on already (ticking nothing in a picking mode counts as no exceptions). */
export function sameChoice(
  where: SkillWhere,
  choice: { base: 'on' | 'off'; except_in: readonly string[] },
): boolean {
  const now = new Set(where.except_in);
  return (
    where.base === choice.base &&
    now.size === choice.except_in.length &&
    choice.except_in.every((p) => now.has(p))
  );
}

/** The projects whose name or folder holds the text, case ignored; all of them for no text. */
export function matching(
  projects: readonly ProjectChoice[],
  text: string,
): readonly ProjectChoice[] {
  const t = text.trim().toLowerCase();
  if (!t) return projects;
  return projects.filter(
    (p) => p.name.toLowerCase().includes(t) || (p.parent ?? '').toLowerCase().includes(t),
  );
}
