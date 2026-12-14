import { SkillUsage } from '../core/models';
import { relativeTime } from './format';

/** One line on a skill card: how often and how recently it ran. Empty until the logs have been read. */
export function usageLine(u: SkillUsage | null | undefined, read: boolean, now = Date.now()): string {
  if (!u) return read ? 'No runs found' : '';
  const recent = u.uses_30d ? ` · ${u.uses_30d} in 30 days` : '';
  const runs = u.uses === 1 ? '1 run' : `${u.uses} runs`;
  return `${runs} · last run ${relativeTime(u.last_used, now)}${recent}`;
}
