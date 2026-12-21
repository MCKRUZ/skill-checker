import { describe, expect, it } from 'vitest';
import { HookDetail, HookMoment } from '../../core/hook-models';
import {
  handOffText,
  happenedText,
  historyLines,
  historyNote,
  msText,
  noTraitsText,
  scanText,
  waitNote,
  waitText,
} from './hook-detail-words';

export function detailOf(over: Partial<HookDetail> = {}): HookDetail {
  return {
    id: 'f#PreToolUse#0#0',
    note: '',
    traits: [],
    scan: { read: true, cut: false, script: 'C:/h/.claude/hooks/guard.py', hand_offs: [] },
    history: { file: null, git: null, added: null },
    moment: { happened: 0, wait: null, days: 30 },
    logs_read: true,
    explanation: null,
    can_explain: true,
    why_not: '',
    budget_usd: 0.25,
    ...over,
  };
}

const moment = (over: Partial<HookMoment> = {}): HookMoment => ({
  happened: 1204,
  wait: null,
  days: 30,
  ...over,
});

describe('hook detail words', () => {
  it('should count what the moment is a count of, and say when the logs do not count it', () => {
    expect(happenedText(moment(), 'PreToolUse', true)).toBe(
      '1,204 tool calls it runs for in the last 30 days.',
    );
    expect(happenedText(moment({ happened: 1 }), 'Stop', true)).toBe(
      '1 answer in the last 30 days.',
    );
    expect(happenedText(moment({ happened: null }), 'SessionStart', true)).toContain('don’t count');
    expect(
      happenedText(moment(), 'PreToolUse', false),
      'never a 0 before the logs are read',
    ).toContain('Still reading');
  });

  it('should give an exact wait after an answer and a floor elsewhere, and call it the moment’s wait', () => {
    const exact = moment({ wait: { moments: 2, typical_ms: 525, worst_ms: 1800, exact: true } });
    expect(waitText(exact)).toBe(
      'Hooks here made Claude wait 525 ms typically and 1.8 s at worst, across 2 times.',
    );
    const floor = moment({ wait: { moments: 1, typical_ms: 300, worst_ms: 300, exact: false } });
    expect(waitText(floor)).toMatch(/^At least 300 ms/);
    expect(waitNote(floor)).toContain('the real wait can be longer');
    expect(waitNote(exact)).toContain('every hook at this moment together');
    expect(waitText(moment())).toContain('isn’t known');
  });

  it('should show short waits in ms and long ones in seconds', () => {
    expect([msText(40), msText(1500), msText(12_400)]).toEqual(['40 ms', '1.5 s', '12 s']);
  });

  it('should say what was read and what was not', () => {
    expect(scanText(detailOf())).toBe('Read from guard.py, without running it.');
    expect(scanText(detailOf({ scan: { ...detailOf().scan, cut: true } }))).toContain(
      'first 256 KB',
    );
    expect(scanText(detailOf({ scan: { ...detailOf().scan, read: false } }))).toContain(
      'its command',
    );
    expect(handOffText(['notify.mjs'])).toBe('It hands off to notify.mjs, which wasn’t read.');
    expect(handOffText([])).toBe('');
    expect(noTraitsText(detailOf()), 'a scan never claims absence').toContain('doesn’t mean');
  });

  it('should list git dates before file dates and explain when only file dates are known', () => {
    const inGit = {
      file: { created: '2026-01-02T00:00:00+00:00', changed: '2026-09-01T00:00:00+00:00' },
      git: { first: '2026-03-01T10:00:00+00:00', last: '2026-10-15T10:00:00+00:00', commits: 2 },
      added: '2026-03-01T10:00:00+00:00',
    };
    expect(historyLines(inGit).map((l) => l.label)).toEqual([
      'Added to its settings',
      'First committed',
      'Last changed',
      'File created',
      'File saved',
    ]);
    expect(historyLines(inGit)[2].value).toBe('15 Oct 2026 (2 commits)');
    expect(historyNote(inGit)).toBe('');
    expect(historyNote({ ...inGit, git: null, added: null })).toContain('isn’t in git');
    expect(historyNote({ file: null, git: null, added: null })).toContain('no script file');
  });
});
