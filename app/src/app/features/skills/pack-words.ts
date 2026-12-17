import { PackSkill } from '../../core/pack-models';

/** "a", "a and b", "a, b and c". */
export function joined(items: readonly string[]): string {
  if (items.length < 2) return items[0] ?? '';
  return `${items.slice(0, -1).join(', ')} and ${items[items.length - 1]}`;
}

export function runsLabel(runs: number): string {
  if (runs === 0) return 'never ran';
  return runs === 1 ? 'ran once' : `ran ${runs} times`;
}

export function skillsCount(n: number): string {
  return `${n} ${n === 1 ? 'skill' : 'skills'}`;
}

/** Why a pack skill might matter beyond its run count: Claude Code may not load it at all. */
export function loadNote(s: PackSkill): string {
  return s.in_claude ? '' : 'Claude Code doesn’t load it';
}

/** One name the installer didn't fully remove, and what of it is left. */
export function leftLine(name: string, parts: readonly string[]): string {
  return `${name} is not fully removed: ${joined(parts)} ${parts.length === 1 ? 'is' : 'are'} still there.`;
}
