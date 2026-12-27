import { SwitchChange } from '../../core/models';
import { SetWhere, SkillSetInfo } from '../../core/skill-inventory-models';
import { SwitchGroup, switchSummary } from '../../shared/switches';

/** The prefix of the batch a set's own choice is written in (the engine's SET_BATCH). */
const SET_BATCH = 'sws_';

/**
 * The set's history, newest first, one line per choice. A choice made for the whole set is told in the words its
 * preview used; a plugin switched on its own page is told as that one switch.
 */
export function setHistory(changes: readonly SwitchChange[]): SwitchGroup[] {
  const groups = new Map<string, SwitchChange[]>();
  for (const c of changes) {
    const key = c.batch || c.id;
    groups.set(key, [...(groups.get(key) ?? []), c]);
  }
  return [...groups.values()].map((rows) => {
    const first = rows[0];
    const said = first.batch?.startsWith(SET_BATCH) ? first.texts?.[0] : undefined;
    const text = said
      ? `${said.replace(' will be ', ' set to be ').replace(/\.$/, '')}${first.undone_at ? ' (undone)' : ''}`
      : switchSummary(first);
    return { id: first.id, at: first.at, undone_at: first.undone_at, text };
  });
}

/** "The pluralsight-skill suite", "The owner/repo pack", "The mattpocock-skills plugin". */
export function setName(s: SkillSetInfo): string {
  return `The ${s.title} ${s.kind}`;
}

/** What choosing where the set is on does to its skills, before the panel is opened. */
export function setIntro(s: SkillSetInfo): string {
  if (s.kind === 'plugin')
    return s.count === 1
      ? 'It is the plugin’s only skill, and Claude Code switches it only with the plugin.'
      : `Claude Code switches a plugin’s skills only with the plugin, so all ${s.count} move with it.`;
  const lead =
    s.kind === 'suite'
      ? `${s.lead} holds ${s.count - 1} other skills in its folder.`
      : `${s.count} skills came from the ${s.title} pack.`;
  const where = s.kind === 'suite' ? `as ${s.lead}` : 'as most of the pack';
  return `${lead} Choosing where the ${s.kind} is on moves every skill set the same way ${where}; one you set another way keeps its own setting.`;
}

function places(paths: readonly string[], where: SetWhere): string {
  const names = paths.map((p) => where.projects.find((q) => q.path === p)?.name ?? p);
  if (names.length <= 2) return names.join(' and ');
  return `${names.length} projects`;
}

/** Where the set is on now, in a few words. */
export function setState(where: SetWhere): string {
  const own = where.own_project.split(/[\\/]+/).pop() ?? '';
  if (own) return `${where.base === 'on' ? 'On' : 'Off'} in ${own}`;
  if (where.base === 'on')
    return where.except_in.length
      ? `On everywhere except ${places(where.except_in, where)}`
      : 'On everywhere';
  if (where.except_in.length) return `On only in ${places(where.except_in, where)}`;
  if (where.rest === 'mixed') return 'Off in some places and user-only in others';
  return where.rest === 'user' ? 'User-only everywhere' : 'Off everywhere';
}

/** What user-only and off mean for a suite's or pack's skills. */
export const SET_USER_ONLY_HINT =
  'User-only: Claude won’t see these skills or pick them, but typing a skill’s name still runs it. Off: they don’t run at all.';
