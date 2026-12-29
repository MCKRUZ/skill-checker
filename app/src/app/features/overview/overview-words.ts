import { HookList } from '../../core/hook-models';
import { MemoryList } from '../../core/memory-models';
import { PermissionList } from '../../core/permission-models';
import { SkillSummary } from '../../core/models';
import { PartList } from '../../core/part-models';
import { PluginInfo } from '../../core/plugin-models';
import { ProjectList } from '../../core/project-models';
import { ServersList } from '../../core/server-models';
import { SetupView } from '../../core/setup-models';
import { SkillInventory } from '../../core/skill-inventory-models';
import { KindWords } from '../parts/part-words';
import { differsLine, recency } from '../projects/project-words';
import { problems, reviewCount, tokenText } from '../servers/server-words';
import { alerts } from '../setup/setup-words';
import { loadsEverywhere, offSomewhere, userOnlySomewhere } from '../skills/skill-words';

/** One line on a card; 'look' lines are the ones that ask for attention. */
export interface CardLine {
  readonly text: string;
  readonly look: boolean;
}

export interface Card {
  readonly count: number;
  readonly unit: string;
  readonly lines: readonly CardLine[];
}

function plural(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`;
}

function line(text: string, look = false): CardLine {
  return { text, look };
}

/** Lines whose count is zero are left out. */
function some(n: number, text: string, look = false): CardLine[] {
  return n ? [line(text, look)] : [];
}

/** When the newest chat's skill list ran out of room: Claude Code first shortens descriptions, then drops them. */
function listingLines(inv: SkillInventory): CardLine[] {
  const l = inv.listing;
  if (!l || !(l.name_only || l.cut)) return [];
  const full = l.name_only
    ? `Claude’s skill list is full: ${l.name_only} of ${l.skills} skills reached it by name only`
    : `Claude’s skill list is nearly full: ${l.cut} of ${l.skills} skills reached it with a shortened description`;
  return [
    line(full, true),
    ...some(l.connector, `${l.connector} of the ${l.skills} come from claude.ai connectors`),
  ];
}

/** The Your setup checks that want a look, with the two worst named. */
export function setupCard(view: SetupView): Card {
  const looks = view.items.filter((i) => i.state === 'bad' || i.state === 'warn').length;
  return {
    count: looks,
    unit: looks === 1 ? 'check wants a look' : 'checks want a look',
    lines: looks
      ? alerts(view).map((i) => line(`${i.title}: ${i.value}`, true))
      : [line(`All ${plural(view.items.length, 'check looks', 'checks look')} fine`)],
  };
}

export function skillsCard(inv: SkillInventory): Card {
  const all = inv.skills;
  const missing = all.filter((s) => !s.board_id).length;
  const off = all.filter(offSomewhere).length;
  const user = all.filter(userOnlySomewhere).length;
  const tokens = all.filter(loadsEverywhere).reduce((n, s) => n + s.tokens, 0);
  return {
    count: all.length,
    unit: all.length === 1 ? 'skill Claude Code loads' : 'skills Claude Code loads',
    lines: [
      ...some(missing, `${plural(missing, 'isn’t', 'aren’t')} on the Workflow board yet`, true),
      ...some(off, `${plural(off, 'is', 'are')} switched off somewhere`),
      ...some(user, `${plural(user, 'is', 'are')} user-only somewhere`),
      ...listingLines(inv),
      line(`Names and descriptions add up to ${tokenText(tokens)}`),
    ],
  };
}

export function boardCard(rows: readonly SkillSummary[]): Card {
  const at = (stage: string) => rows.filter((r) => r.stage === stage).length;
  const review = at('needs_review');
  const blocked = at('blocked');
  const busy = at('checking') + at('improving');
  const unchecked = at('imported');
  return {
    count: rows.length,
    unit: rows.length === 1 ? 'skill on the Workflow board' : 'skills on the Workflow board',
    lines: [
      ...some(review, `${plural(review, 'needs', 'need')} your review`, true),
      ...some(blocked, `${plural(blocked, 'is', 'are')} blocked`, true),
      ...some(busy, `${plural(busy, 'is', 'are')} being checked or improved`),
      ...some(unchecked, `${plural(unchecked, 'hasn’t', 'haven’t')} been checked`),
    ],
  };
}

export function pluginsCard(plugins: readonly PluginInfo[]): Card {
  const on = plugins.filter((p) => p.on).length;
  const differ = plugins.filter((p) => p.differs_in.length).length;
  return {
    count: plugins.length,
    unit: plugins.length === 1 ? 'plugin installed' : 'plugins installed',
    lines: [
      line(`${on} on, ${plugins.length - on} off`),
      ...some(differ, `${plural(differ, 'is', 'are')} switched the other way in some projects`),
    ],
  };
}

export function serversCard(list: ServersList): Card {
  const broken = new Set(problems(list.servers).map((p) => p.key)).size;
  const review = reviewCount(list.servers);
  return {
    count: list.servers.length,
    unit: list.servers.length === 1 ? 'MCP server' : 'MCP servers',
    lines: [
      ...some(broken, `${plural(broken, 'has', 'have')} a problem`, true),
      ...some(review, `${plural(review, 'setup note', 'setup notes')} to read`, true),
    ],
  };
}

export function projectsCard(list: ProjectList, now = Date.now()): Card {
  const recent = list.projects.filter((p) => recency(p, now) === 'recent').length;
  const differ = list.projects.filter((p) => differsLine(p)).length;
  return {
    count: list.projects.length,
    unit:
      list.projects.length === 1
        ? 'project Claude Code has opened'
        : 'projects Claude Code has opened',
    lines: [
      line(`${recent} used in the last 30 days`),
      ...some(differ, `${plural(differ, 'is', 'are')} set up differently from everywhere else`),
    ],
  };
}

/** Agents or commands: how many load, which have a problem (looks), and which something else replaces. */
export function partsCard(list: PartList, words: KindWords): Card {
  const named = list.items.filter((p) => p.name);
  const broken = list.items.filter((p) => p.problems.length).length;
  const replaced = named.filter((p) => p.replaced_by).length;
  return {
    count: named.length,
    unit: named.length === 1 ? words.one : words.many,
    lines: [
      ...some(broken, `${plural(broken, 'has', 'have')} a problem`, true),
      ...some(replaced, `${plural(replaced, 'is', 'are')} replaced by another with its name`),
      ...some(list.aside.length, `${list.aside.length} set aside`),
    ],
  };
}

/** Hooks: how many there are, which have a problem (looks), which are worth a look, and whether all are off. */
export function hooksCard(list: HookList): Card {
  const broken = list.hooks.filter((h) => h.notes.some((n) => n.level === 'problem')).length;
  const review = list.hooks.filter(
    (h) => h.notes.length && !h.notes.some((n) => n.level === 'problem'),
  ).length;
  const allOff = list.managed_only || list.disabled_by.some((d) => d.scope === 'user');
  return {
    count: list.hooks.length,
    unit: list.hooks.length === 1 ? 'hook' : 'hooks',
    lines: [
      ...(allOff ? [line('None run: a setting switches every hook off', true)] : []),
      ...some(broken, `${plural(broken, 'has', 'have')} a problem`, true),
      ...some(review, `${plural(review, 'is', 'are')} worth a look`),
      ...some(list.aside.length, `${list.aside.length} turned off by skillcheck`),
    ],
  };
}

/** Permission rules: how many, which do nothing (looks), which are worth a look. */
export function permissionsCard(list: PermissionList): Card {
  const notes = list.files.flatMap((f) => [...f.flagged.flatMap((r) => r.notes), ...f.mode_notes]);
  const broken = list.files.reduce(
    (n, f) => n + f.flagged.filter((r) => r.notes.some((x) => x.level === 'problem')).length,
    0,
  );
  const review = notes.filter((x) => x.level === 'review').length;
  const rules = list.files.reduce((n, f) => n + f.counts.allow + f.counts.ask + f.counts.deny, 0);
  return {
    count: rules,
    unit: rules === 1 ? 'permission rule' : 'permission rules',
    lines: [
      ...some(broken, `${plural(broken, 'rule does', 'rules do')} nothing`, true),
      ...some(review, `${review} worth a look`),
      line(`In ${list.files.length} settings ${list.files.length === 1 ? 'file' : 'files'}`),
    ],
  };
}

/** Memory files: how many Claude Code reads, which have a problem (looks), which a setting leaves out. */
export function memoryCard(list: MemoryList): Card {
  const broken = list.items.filter((m) => m.problems.length).length;
  const off = list.items.filter((m) => m.off).length;
  return {
    count: list.items.length,
    unit: list.items.length === 1 ? 'memory file' : 'memory files',
    lines: [
      ...some(broken, `${plural(broken, 'has', 'have')} a problem`, true),
      ...some(off, `${plural(off, 'is', 'are')} left out by a setting`),
      ...some(list.aside.length, `${list.aside.length} set aside`),
    ],
  };
}
