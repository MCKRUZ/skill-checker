import { describe, expect, it } from 'vitest';
import { HookDetail, HookMoment } from '../../core/hook-models';
import {
  foundHere,
  needsLook,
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
import { runState } from './hook-words';
import { hook, hookList } from './hook-words.spec';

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
    found: [],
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
    expect(happenedText(moment(), hook(), 'runs', true)).toBe(
      'Its moment came 1,204 times in the last 30 days (matching tool calls).',
    );
    expect(happenedText(moment({ happened: 1 }), hook({ event: 'Stop' }), 'runs', true)).toBe(
      'Its moment came 1 time in the last 30 days (answer).',
    );
    expect(
      happenedText(moment({ happened: null }), hook({ event: 'SessionStart' }), 'runs', true),
    ).toContain('don’t count');
    expect(
      happenedText(moment(), hook(), 'runs', false),
      'never a 0 before the logs are read',
    ).toContain('Still reading');
  });

  it('should never credit a hook with runs it did not make', () => {
    expect(happenedText(moment(), hook(), 'off', true)).toContain(
      'It’s off, so it ran at none of them.',
    );
    expect(happenedText(moment(), hook(), 'some', true)).toContain('so it ran at fewer');
    expect(happenedText(moment(), hook({ condition: 'Bash(git *)' }), 'runs', true)).toContain(
      'at most that often',
    );
  });

  it('should know a hook is off when all hooks are, or its plugin is off everywhere', () => {
    const allOff = hookList({ disabled_by: [{ file: 'f', scope: 'user', project_name: '' }] });
    expect(runState(hook(), allOff)).toBe('off');
    expect(runState(hook({ scope: 'plugin', plugin_on: false }), hookList())).toBe('off');
    expect(
      runState(hook({ scope: 'plugin', plugin_on: false, plugin_differs: ['a'] }), hookList()),
    ).toBe('some');
    expect(runState(hook(), hookList())).toBe('runs');
  });

  it('should say an off or background hook adds nothing to the wait', () => {
    const w = moment({ wait: { moments: 1, typical_ms: 300, worst_ms: 300, exact: true } });
    expect(waitNote(w, hook(), 'off')).toContain('none of that wait is its');
    expect(waitNote(w, hook({ async: true }), 'runs')).toContain('Claude doesn’t wait for it');
    expect(waitNote(w, hook(), 'runs')).not.toContain('This hook');
  });

  it('should give an exact wait after an answer and a floor elsewhere, and call it the moment’s wait', () => {
    const exact = moment({ wait: { moments: 2, typical_ms: 525, worst_ms: 1800, exact: true } });
    expect(waitText(exact)).toBe(
      'Hooks here made Claude wait 525 ms typically and 1.8 s at worst, across 2 times.',
    );
    const floor = moment({ wait: { moments: 1, typical_ms: 300, worst_ms: 300, exact: false } });
    expect(waitText(floor)).toMatch(/^At least 300 ms/);
    expect(waitNote(floor, hook(), 'runs')).toContain('the real wait can be longer');
    expect(waitNote(exact, hook(), 'runs')).toContain('every hook at this moment together');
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

describe('what skillcheck found on this PC', () => {
  it('should list each finding once, leaving out what the panel shows as a note', () => {
    const d = detailOf({
      found: [
        { code: 'missing_script', text: 'Its script is missing.' },
        { code: 'missing_path', text: 'It names the folder ~/.claude/x, which isn’t on this PC.' },
      ],
    });
    const h = hook({
      notes: [{ level: 'problem', code: 'missing_script', text: 'Its script is missing.' }],
    });
    expect(foundHere(d, h)).toEqual(['It names the folder ~/.claude/x, which isn’t on this PC.']);
    expect(foundHere(detailOf(), h)).toEqual([]);
  });
});

describe('whether a hook needs a look', () => {
  const explained = (verdict: 'keep' | 'review' | 'not_needed') =>
    detailOf({
      explanation: { text: 'x', cost_usd: null, at: '2026-12-21', model: 'm', verdict },
    });

  it('should say yes when something was found beyond the notes the panel already shows', () => {
    const slip = { code: 'ms_timeout', text: 'Its timeout is 60000.' };
    expect(needsLook(detailOf({ found: [slip] }), hook())).toBe(true);
    const noted = hook({ notes: [{ level: 'review', code: 'ms_timeout', text: 'x' }] });
    expect(needsLook(detailOf({ found: [slip] }), noted)).toBe(false);
  });

  it('should follow Claude’s verdict when nothing was found', () => {
    expect(needsLook(explained('review'), hook())).toBe(true);
    expect(needsLook(explained('not_needed'), hook())).toBe(true);
    expect(needsLook(explained('keep'), hook())).toBe(false);
    expect(needsLook(detailOf(), hook())).toBe(false);
  });
});
