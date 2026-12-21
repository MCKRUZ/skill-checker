import { HookDetail, HookHistory, HookMoment, HookTraitCode } from '../../core/hook-models';
import { dollars } from '../../shared/format';

const TRAITS: Record<HookTraitCode, string> = {
  blocks: 'Can stop Claude: it exits with code 2, or answers “block” or “deny”.',
  adds_context: 'Adds text to what Claude reads.',
  network: 'Reaches out over the network.',
  writes_files: 'Writes, moves or deletes files.',
  runs_programs: 'Starts other programs.',
  reads_transcript: 'Reads the session’s transcript.',
};

/** What a moment's count is a count of. */
const COUNTED: Record<string, readonly [string, string]> = {
  PreToolUse: ['tool call it runs for', 'tool calls it runs for'],
  PostToolUse: ['tool call it runs after', 'tool calls it runs after'],
  Stop: ['answer', 'answers'],
  PreCompact: ['compaction', 'compactions'],
};

export function traitText(code: HookTraitCode): string {
  return TRAITS[code] ?? code;
}

/** Where the traits were read from, and what wasn't. */
export function scanText(d: HookDetail): string {
  const name = d.scan.script.split(/[\\/]/).pop() ?? '';
  if (!d.scan.read) return 'Read from its command: it runs no script file skillcheck could find.';
  const cut = d.scan.cut ? ' Only the first 256 KB was read.' : '';
  return `Read from ${name}, without running it.${cut}`;
}

export function noTraitsText(d: HookDetail): string {
  return d.scan.read || d.traits.length
    ? 'Nothing in its code matched what skillcheck looks for. That doesn’t mean it does nothing.'
    : 'Nothing in its command matched what skillcheck looks for.';
}

export function handOffText(names: readonly string[]): string {
  if (!names.length) return '';
  return `It hands off to ${names.join(', ')}, which ${names.length === 1 ? 'wasn’t' : 'weren’t'} read.`;
}

export function msText(ms: number): string {
  return ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(ms < 10_000 ? 1 : 0)} s`;
}

/** How often its moment came lately. */
export function happenedText(m: HookMoment, event: string, logsRead: boolean): string {
  if (!logsRead) return 'Still reading Claude Code’s logs. Look again once that’s done.';
  if (m.happened === null) return 'Claude Code’s logs don’t count this moment.';
  const [one, many] = COUNTED[event] ?? ['time', 'times'];
  return `${m.happened.toLocaleString('en-US')} ${m.happened === 1 ? one : many} in the last ${m.days} days.`;
}

/** How long the hooks at its moment made Claude wait. */
export function waitText(m: HookMoment): string {
  const w = m.wait;
  if (!w) return 'No hook run at this moment was logged, so how long it takes isn’t known.';
  const counted = `${w.moments.toLocaleString('en-US')} ${w.moments === 1 ? 'time' : 'times'}`;
  if (w.exact)
    return `Hooks here made Claude wait ${msText(w.typical_ms)} typically and ${msText(w.worst_ms)} at worst, across ${counted}.`;
  return `At least ${msText(w.typical_ms)} typically and ${msText(w.worst_ms)} at worst, from the ${counted} a run was logged.`;
}

export function waitNote(m: HookMoment): string {
  const shared =
    'That is the wait for every hook at this moment together, since they run side by side.';
  if (!m.wait || m.wait.exact) return shared;
  return `${shared} The logs record only some hooks’ runs here, so the real wait can be longer.`;
}

export function dayText(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? iso
    : d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
}

export interface HistoryLine {
  readonly label: string;
  readonly value: string;
}

export function historyLines(h: HookHistory): HistoryLine[] {
  const lines: HistoryLine[] = [];
  if (h.added) lines.push({ label: 'Added to its settings', value: dayText(h.added) });
  if (h.git) {
    lines.push({ label: 'First committed', value: dayText(h.git.first) });
    const n = h.git.commits;
    lines.push({
      label: 'Last changed',
      value: `${dayText(h.git.last)} (${n} ${n === 1 ? 'commit' : 'commits'})`,
    });
  }
  if (h.file?.created) lines.push({ label: 'File created', value: dayText(h.file.created) });
  if (h.file?.changed) lines.push({ label: 'File saved', value: dayText(h.file.changed) });
  return lines;
}

export function historyNote(h: HookHistory): string {
  if (!h.file) return 'It runs no script file, so there are no file dates.';
  if (h.git) return '';
  return 'Its folder isn’t in git, so only the file’s own dates are known. A copy or OneDrive can reset them.';
}

export function explainNote(d: HookDetail): string {
  return `Sends this hook’s settings and its script, with keys masked, to Claude. Costs at most ${dollars(d.budget_usd)}.`;
}

export function explainedText(d: HookDetail): string {
  const e = d.explanation;
  if (!e) return '';
  const cost = e.cost_usd == null ? '' : ` · cost ${dollars(e.cost_usd)}`;
  return `Claude’s answer, ${dayText(e.at)}${cost}. Its words may be wrong: check them against the script.`;
}
