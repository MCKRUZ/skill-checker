import { describe, expect, it } from 'vitest';
import { Check, Version } from '../../core/models';
import { BoxStatus, TestTasks, TrialResult, TrialRun } from '../../core/trial-models';
import { cannotTest, cannotWrite, headline, notes, passedCheck } from './trial-words';

const READY: BoxStatus = { ready: true, why: '', can_build: false };
const TASKS: TestTasks = {
  tasks: [],
  unfair: '',
  cost_usd: 0.05,
  written_at: '2026-12-18T10:00:00-05:00',
};

function version(checks: Partial<Check>[] = [{ status: 'done', verdict: 'PASS' }], by = 'import') {
  return { id: 'v1', number: 1, created_by: by, checks } as unknown as Version;
}

function result(over: Partial<TrialResult> = {}): TrialResult {
  return {
    with: 8,
    without: 5,
    of: 10,
    reading: 'better',
    tasks: [],
    cost_usd: 1,
    calls: 60,
    duration_s: 90,
    unfair: '',
    ...over,
  };
}

function run(over: Partial<TrialRun> = {}): TrialRun {
  return {
    id: 't1',
    version_id: 'v1',
    version_number: 1,
    status: 'done',
    result: result(),
    error: '',
    cost_usd: 1,
    started_at: '2026-12-18T11:00:00-05:00',
    finished_at: '2026-12-18T11:02:00-05:00',
    ...over,
  };
}

describe('passedCheck', () => {
  it('goes by the newest finished full check, as the engine does', () => {
    expect(passedCheck(version())).toBe(true);
    expect(passedCheck(version([{ status: 'done', verdict: 'REVIEW' }]))).toBe(false);
    expect(passedCheck(version([]))).toBe(false);
    const oneToolOnly = {
      status: 'done',
      verdict: 'PASS',
      options: { only: ['gitleaks'] },
    } as const;
    expect(passedCheck(version([oneToolOnly, { status: 'done', verdict: 'BLOCK' }]))).toBe(false);
  });
});

describe('cannotTest', () => {
  it('names the first thing in the way, and nothing when the test can start', () => {
    expect(cannotTest(version([]), TASKS, READY, false)).toContain('passed its check');
    expect(cannotTest(version(), null, READY, false)).toContain('Write the test tasks');
    expect(cannotTest(version(), TASKS, null, false)).toContain('sealed box');
    const off = { ready: false, why: "Docker isn't running", can_build: false };
    expect(cannotTest(version(), TASKS, off, false)).toBe("Docker isn't running");
    expect(cannotTest(version(), TASKS, READY, true)).toContain('Another job');
    expect(cannotTest(version(), TASKS, READY, false)).toBe('');
  });

  it('lets tasks be written without the box, since Claude writes them outside it', () => {
    expect(cannotWrite(version(), false)).toBe('');
    expect(cannotWrite(version([]), false)).toContain('passed its check');
  });
});

describe('headline', () => {
  it('says both scores, and calls a small gap no clear difference instead of a win', () => {
    expect(headline(result()).title).toBe('The skill helped');
    expect(headline(result()).score).toBe('8 of 10 with the skill, 5 of 10 without');
    expect(headline(result({ with: 6, reading: 'unclear' })).title).toBe('No clear difference');
    expect(headline(result({ with: 3, reading: 'worse' })).title).toBe(
      'The skill made things worse',
    );
  });
});

describe('a skill the box cannot test fairly', () => {
  it('gets the reason instead of a score that would blame the skill', () => {
    const h = headline(result({ with: 3, reading: 'worse', unfair: 'It needs the internet.' }));
    expect(h.title).toBe("Can't be tested fairly");
    expect(h.score).toBe('It needs the internet.');
    expect(h.tone).toBe('plain');
  });
});

describe('notes', () => {
  it('warns when a score flatters the skill or used other tasks', () => {
    expect(notes(run(), [version()], TASKS)).toEqual([]);
    expect(notes(run(), [version(undefined, 'skillopt')], TASKS)[0]).toContain('practised');
    const rewritten = { ...TASKS, written_at: '2026-12-18T12:00:00-05:00' };
    expect(notes(run(), [version()], rewritten)[0]).toContain('older test tasks');
  });

  it('remembers the practice when another maker built on SkillOpt’s version', () => {
    const learned = { ...version(undefined, 'skillopt'), id: 'v1' };
    const later = { ...version(undefined, 'claude'), id: 'v2', parent_id: 'v1' };
    expect(notes(run({ version_id: 'v2' }), [later, learned], TASKS)[0]).toContain('practised');
  });

  it('compares times, not text, when the clock offset changed between them', () => {
    const tasks = { ...TASKS, written_at: '2026-12-18T10:30:00-05:00' };
    const earlier = run({ started_at: '2026-12-18T11:00:00-04:00' });
    expect(notes(earlier, [version()], tasks)[0]).toContain('older test tasks');
  });
});
