import { describe, expect, it } from 'vitest';
import { Check, Version } from '../../core/models';
import { BoxStatus, TestTasks, TrialResult, TrialRun } from '../../core/trial-models';
import {
  bothMissed,
  cannotTest,
  cannotWrite,
  descriptionAdvice,
  headline,
  leftOut,
  misses,
  notes,
  passedCheck,
  pickedLine,
  tally,
  toolName,
  worthLine,
} from './trial-words';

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
    per: 'check',
    with: 38,
    without: 25,
    of: 40,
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
    tool: 'waza',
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
    expect(headline(result()).score).toBe('38 of 40 checks met with the skill, 25 of 40 without');
    expect(headline(result({ with: 26, reading: 'unclear' })).title).toBe('No clear difference');
    expect(headline(result({ with: 3, reading: 'worse' })).title).toBe(
      'The skill made things worse',
    );
  });

  it('draws no conclusion from a run scored by whole tasks, and says why', () => {
    const old = result({ per: undefined, with: 6, without: 8, of: 10, reading: 'worse' });
    expect(headline(old)).toEqual({
      title: 'Scored the older way',
      tone: 'plain',
      score: '6 of 10 tasks passed with the skill, 8 of 10 without',
    });
    expect(notes(run({ result: old }), [version()], TASKS)[0]).toContain('failed a whole task');
  });
});

describe('the marks behind a score', () => {
  const met = { met: true, why: '' };
  const missed = { met: false, why: 'It made up a date' };
  const none = { met: null, why: '' };
  const task = {
    id: 't01',
    prompt: 'Fix this memo',
    should_use: true,
    checks: ['The answer leads with the ask', 'The answer makes nothing up'],
    with: { answer: 'a', error: '', marks: [met, missed] },
    without: { answer: 'b', error: '', marks: [met, none] },
  };

  it('lists every miss with its task, its check and the reason', () => {
    const r = result({ tasks: [task], with: 1, without: 1, of: 1 });
    expect(misses(r, 'with')).toEqual([
      { task: 1, check: 'The answer makes nothing up', why: 'It made up a date' },
    ]);
    expect(misses(r, 'without')).toEqual([]);
    expect(leftOut(r)).toBe(1);
  });

  it('never calls an unmarked check a miss', () => {
    expect(tally(task.with)).toBe('1 of 2 checks met');
    expect(tally(task.without)).toBe('1 of 1 checks met');
    expect(tally({ answer: '', error: 'x', marks: [none, none] })).toBe('not graded');
  });

  it('still opens a run scored the older way, whose answers have no marks', () => {
    const before = { answer: 'a', passed: false, missed: 'x' };
    const r = result({ per: undefined, tasks: [{ ...task, with: before, without: before }] });
    expect(misses(r, 'with')).toEqual([]);
    expect(tally(before)).toBe('failed');
    expect(leftOut(r)).toBe(0);
  });
});

describe('checks neither answer met', () => {
  const met = { met: true, why: '' };
  const over = { met: false, why: 'The answer is roughly 215 words, over the 200-word limit.' };
  // From the real run on Dec 19: the request asked for under 200 words, and both answers ran past it.
  const ceo = {
    id: 't02',
    prompt: 'Our CEO needs a summary of the postmortem below. Keep it under 200 words.',
    should_use: true,
    checks: ['The answer is under 200 words.', 'The answer names the decisions awaiting her.'],
    with: { answer: 'a', error: '', marks: [over, met] },
    without: { answer: 'b', error: '', marks: [{ ...over, why: 'About 215 words.' }, met] },
  };
  const oneSide = { ...ceo, id: 't03', without: { answer: 'b', error: '', marks: [met, met] } };

  it('lists a check only when both halves missed it, with the reason the skill half got', () => {
    const r = result({ tasks: [oneSide, ceo] });
    expect(bothMissed(r)).toEqual([
      { task: 2, check: 'The answer is under 200 words.', why: over.why },
    ]);
  });

  it('leaves out a check another finished run met, since then the task is not beyond every answer', () => {
    const r = result({ tasks: [ceo] });
    const metLater = result({ tasks: [{ ...ceo, with: { ...ceo.with, marks: [met, met] } }] });
    expect(bothMissed(r, [r, metLater])).toEqual([]);
  });

  it('still lists it when the other runs missed it too, or asked something else', () => {
    const r = result({ tasks: [ceo] });
    const rewritten = result({
      tasks: [{ ...ceo, prompt: 'A different request', with: { ...ceo.with, marks: [met, met] } }],
    });
    const unfair = result({
      unfair: 'x',
      tasks: [{ ...ceo, with: { ...ceo.with, marks: [met, met] } }],
    });
    expect(bothMissed(r, [r, r, rewritten, unfair]).map((m) => m.check)).toEqual([
      'The answer is under 200 words.',
    ]);
  });

  it('lists nothing for a run scored the older way, or one the box could not test fairly', () => {
    expect(bothMissed(result({ per: undefined, tasks: [ceo] }))).toEqual([]);
    expect(bothMissed(result({ unfair: 'x', tasks: [ceo] }))).toEqual([]);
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

  it('warns too when the Claude improver made the version from practice-task results', () => {
    const fromResults = { ...version(undefined, 'claude-improver'), practised: 1 };
    expect(notes(run(), [fromResults], TASKS)[0]).toContain('practised');
    const plain = { ...version(undefined, 'claude-improver'), practised: 0 };
    expect(notes(run(), [plain], TASKS)).toEqual([]);
  });

  it('compares times, not text, when the clock offset changed between them', () => {
    const tasks = { ...TASKS, written_at: '2026-12-18T10:30:00-05:00' };
    const earlier = run({ started_at: '2026-12-18T11:00:00-04:00' });
    expect(notes(earlier, [version()], tasks)[0]).toContain('older test tasks');
  });
});

describe('worthLine', () => {
  const worth = (label: NonNullable<TrialResult['worth']>['label'], cost_change: number) =>
    result({
      worth: { label, quality_change: 0.3, cost_change },
      cost_with_usd: 0.6,
      cost_without_usd: 0.8,
    });

  it('says whether the skill is worth what it costs, and what each half cost', () => {
    const line = worthLine(worth('better_on_both', -0.25))!;
    expect(line.title).toBe('Worth it: as good or better, for less');
    expect(line.tone).toBe('good');
    expect(line.detail).toBe(
      "The AI's work cost $0.60 with the skill and $0.80 without it, 25% less. The judge's calls count in neither.",
    );
  });

  it('gives every label its own words and says more or less', () => {
    expect(worthLine(worth('worth_the_cost', 0.5))!.detail).toContain('50% more');
    expect(worthLine(worth('rejected', -0.5))!.tone).toBe('bad');
    expect(worthLine(worth('worse_on_both', 0.1))!.title).toBe('Costs more, with no clear gain');
    expect(worthLine(worth('cheaper_but_weaker', -0.2))!.title).toBe(
      'Cheaper, but a little weaker',
    );
  });

  it('says nothing for an older run that did not split the cost, or one that cannot be tested fairly', () => {
    expect(worthLine(result())).toBeNull();
    expect(worthLine({ ...worth('better_on_both', -0.25), unfair: 'no tools' })).toBeNull();
  });
});

describe('which tool scored a run', () => {
  it('names Claude Code, and waza for runs kept before there was a choice', () => {
    expect(toolName(run({ tool: 'claude' }))).toBe('Claude Code');
    expect(toolName(run({ tool: 'waza' }))).toBe('waza');
  });
});

describe('pickedLine', () => {
  const task = (should_use: boolean, used_skill?: boolean | null) =>
    ({ should_use, used_skill }) as unknown as TrialResult['tasks'][number];

  it('says how often Claude used the skill where it should, and stayed out where it should', () => {
    const r = result({
      tasks: [task(true, true), task(true, false), task(true, true), task(false, false)],
    });
    expect(pickedLine(r)).toBe(
      'Claude used the skill on 2 of 3 tasks that need it, and stayed out of 1 of 1 it should leave alone.',
    );
  });

  it('says nothing for a waza run, which cannot tell', () => {
    expect(pickedLine(result({ tasks: [task(true, null)] }))).toBeNull();
    expect(pickedLine(result({ tasks: [task(true)] }))).toBeNull();
  });
});

describe('descriptionAdvice', () => {
  const task = (should_use: boolean, used_skill?: boolean | null) =>
    ({ should_use, used_skill }) as unknown as TrialResult['tasks'][number];

  it('points at the description when Claude skipped the skill on a task that needs it', () => {
    const advice = descriptionAdvice(
      result({ tasks: [task(true, true), task(true, false), task(false, false)] }),
    );
    expect(advice).toContain('1 task that needs it');
    expect(advice).toContain('description');
    expect(advice).toContain('SkillOpt');
  });

  it('points at a description that is too broad when Claude used the skill where it should not', () => {
    const advice = descriptionAdvice(result({ tasks: [task(true, true), task(false, true)] }));
    expect(advice).toContain('too broad');
  });

  it('says nothing when Claude chose right every time, or when the run cannot tell', () => {
    expect(descriptionAdvice(result({ tasks: [task(true, true), task(false, false)] }))).toBeNull();
    expect(descriptionAdvice(result({ tasks: [task(true, null)] }))).toBeNull();
  });
});
