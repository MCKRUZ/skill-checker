import { TestBed } from '@angular/core/testing';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { claudeModels } from '../../shared/claude-models.testing';
import { Engine } from '../../core/engine';
import { EngineEvent, SkillDetail } from '../../core/models';
import { BoxStatus, TaskResult, TestTask, TrialRun, Trials } from '../../core/trial-models';
import { TrialsTab } from './trials-tab';

const TASK: TestTask = {
  id: 'task-1',
  prompt: 'Tighten this memo',
  expected: 'A short memo',
  checks: ['Starts with the decision'],
  should_use: true,
  group: 'learn',
};
const TASKS: Trials['tasks'] = {
  tasks: [TASK, { ...TASK, id: 'task-2', prompt: 'What is 2 + 2?', should_use: false, group: '' }],
  unfair: '',
  cost_usd: 0.04,
  written_at: '2026-12-18T10:00:00-05:00',
};
const RUN: TrialRun = {
  id: 't1',
  version_id: 'v1',
  version_number: 1,
  tool: 'waza',
  status: 'done',
  error: '',
  cost_usd: 1.1,
  started_at: '2026-12-18T11:00:00-05:00',
  finished_at: '2026-12-18T11:05:00-05:00',
  result: {
    per: 'check',
    with: 2,
    without: 0,
    of: 2,
    reading: 'better',
    cost_usd: 1.1,
    calls: 12,
    duration_s: 60,
    unfair: '',
    tasks: [
      {
        id: 'task-1',
        prompt: TASK.prompt,
        should_use: true,
        checks: TASK.checks,
        with: { answer: 'Decide today.', error: '', marks: [{ met: true, why: '' }] },
        without: {
          answer: 'A long memo',
          error: '',
          marks: [{ met: false, why: 'Buried the decision' }],
        },
      },
    ],
  },
};

function skill(verdict = 'PASS', makes: object[] = []): SkillDetail {
  const checks = [{ status: 'done', verdict }];
  return {
    id: 's1',
    name: 'executive-eye',
    makes,
    versions: [{ id: 'v1', number: 1, created_by: 'import', parent_id: null, checks }],
  } as unknown as SkillDetail;
}

class FakeEngine {
  calls: [string, Record<string, unknown>][] = [];
  trials: Trials = { tasks: TASKS, runs: [] };
  box: BoxStatus | Error = { ready: true, why: '', can_build: false };
  on(_handler: (e: EngineEvent) => void): () => void {
    return () => undefined;
  }
  call<T>(method: string, params: Record<string, unknown> = {}): Promise<T> {
    this.calls = [...this.calls, [method, params]];
    if (method === 'box.status' && this.box instanceof Error) return Promise.reject(this.box);
    const replies: Record<string, unknown> = {
      'trials.get': this.trials,
      'claude.models': claudeModels(),
      'box.status': this.box,
      'settings.get': { box_limit_usd: 1.5 },
      'skills.list': [],
      'jobs.list': [],
      'trials.answer': { text: 'A long memo, and all the rest of it.' },
    };
    return Promise.resolve((replies[method] ?? null) as T);
  }
  params(method: string) {
    return this.calls.filter(([m]) => m === method).map(([, p]) => p);
  }
}

async function setup(over: Partial<FakeEngine> = {}, shown = skill()) {
  const engine = Object.assign(new FakeEngine(), over);
  TestBed.configureTestingModule({ providers: [{ provide: Engine, useValue: engine }] });
  const fixture = TestBed.createComponent(TrialsTab);
  fixture.componentRef.setInput('skill', shown);
  fixture.componentRef.setInput('version', shown.versions[0]);
  const settle = async () => {
    for (let i = 0; i < 3; i++) {
      await new Promise((r) => setTimeout(r));
      await fixture.whenStable();
      fixture.detectChanges();
    }
  };
  await settle();
  const el = fixture.nativeElement as HTMLElement;
  const button = (text: string) =>
    [...el.querySelectorAll('button')].find((b) => b.textContent!.includes(text))!;
  return { el, engine, settle, button };
}

describe('TrialsTab', () => {
  afterEach(() => vi.restoreAllMocks());

  it('shows the tasks and their checklists before any run is paid for', async () => {
    const { el, engine } = await setup();
    expect(el.textContent).toContain('Tighten this memo');
    expect(el.textContent).toContain('Starts with the decision');
    expect(el.textContent).toContain('should stay out');
    expect(el.textContent).toContain('waza only');
    expect(engine.params('trials.score')).toEqual([]);
  });

  it('starts waza only after a yes to the dollar limit', async () => {
    const { engine, button, settle } = await setup();
    const ask = vi.spyOn(window, 'confirm').mockReturnValue(false);
    button('Test with waza').click();
    await settle();
    expect(ask.mock.calls[0][0]).toContain('$1.50');
    expect(engine.params('trials.score')).toEqual([]);
    ask.mockReturnValue(true);
    button('Test with waza').click();
    await settle();
    expect(engine.params('trials.score')).toEqual([{ version_id: 'v1', model: 'claude-opus-5-5' }]);
  });

  it('starts the Claude Code test only after a yes, and names Claude Code', async () => {
    const { engine, button, settle } = await setup();
    const ask = vi.spyOn(window, 'confirm').mockReturnValue(false);
    button('Test with Claude Code').click();
    await settle();
    expect(ask.mock.calls[0][0]).toContain('Claude Code');
    expect(ask.mock.calls[0][0]).toContain('$1.50');
    expect(engine.params('trials.score')).toEqual([]);
    ask.mockReturnValue(true);
    button('Test with Claude Code').click();
    await settle();
    expect(engine.params('trials.score')).toEqual([
      { version_id: 'v1', tool: 'claude', model: 'claude-opus-5-5' },
    ]);
  });

  it('labels each run with the tool that scored it, and how Claude chose to use the skill', async () => {
    const tasks = RUN.result!.tasks.map((t) => ({ ...t, used_skill: true }));
    const claude = { ...RUN, id: 't3', tool: 'claude' as const, result: { ...RUN.result!, tasks } };
    const { el } = await setup({ trials: { tasks: TASKS, runs: [claude] } });
    expect(el.querySelector('sc-trial-run .meta')!.textContent).toContain('Claude Code');
    expect(el.textContent).toContain('Claude used the skill on 1 of 1 tasks that need it');
  });

  it('starts SkillOpt only after a yes too', async () => {
    const { engine, button, settle } = await setup();
    const ask = vi.spyOn(window, 'confirm').mockReturnValue(false);
    button('Improve with SkillOpt').click();
    await settle();
    expect(engine.params('trials.improve')).toEqual([]);
    ask.mockReturnValue(true);
    button('Improve with SkillOpt').click();
    await settle();
    expect(engine.params('trials.improve')).toEqual([
      { version_id: 'v1', model: 'claude-opus-5-5' },
    ]);
  });

  it('warns before either paid run when the skill cannot be tested fairly', async () => {
    const tasks = { ...TASKS!, unfair: 'It needs the internet.' };
    const { button, settle } = await setup({ trials: { tasks, runs: [] } });
    const ask = vi.spyOn(window, 'confirm').mockReturnValue(false);
    button('Test with waza').click();
    button('Improve with SkillOpt').click();
    await settle();
    expect(ask.mock.calls.map(([text]) => text!.includes('It needs the internet.'))).toEqual([
      true,
      true,
    ]);
  });

  it('offers another look when the box could not be looked at', async () => {
    const { el, engine, button, settle } = await setup({ box: new Error('engine busy') });
    expect(el.textContent).not.toContain('Looking at the sealed box');
    engine.box = { ready: true, why: '', can_build: false };
    button('Look again').click();
    await settle();
    expect(button('Test with waza').disabled).toBe(false);
  });

  it('asks before replacing tasks, because older scores stop being comparable', async () => {
    const { engine, button, settle } = await setup();
    const ask = vi.spyOn(window, 'confirm').mockReturnValue(false);
    button('Write new tasks').click();
    await settle();
    expect(ask.mock.calls[0][0]).toContain('compare');
    expect(engine.params('trials.write_tasks')).toEqual([]);
  });

  it('locks every paid button for a version that did not pass, and says why', async () => {
    const { el, button } = await setup({}, skill('REVIEW'));
    expect(button('Test with waza').disabled).toBe(true);
    expect(button('Test with Claude Code').disabled).toBe(true);
    expect(button('Improve with SkillOpt').disabled).toBe(true);
    expect(button('Write new tasks').disabled).toBe(true);
    expect(el.textContent).toContain('Only a version that passed its check can be tested');
  });

  it('offers to build the box when that is all that is missing', async () => {
    const box = { ready: false, why: "The sealed box isn't built yet", can_build: true };
    const { engine, button, settle } = await setup({ box });
    expect(button('Test with waza').disabled).toBe(true);
    button('Build the box').click();
    await settle();
    expect(engine.params('box.build')).toHaveLength(1);
  });

  it('shows both scores and what the answer without the skill missed', async () => {
    const { el } = await setup({ trials: { tasks: TASKS, runs: [RUN] } });
    expect(el.textContent).toContain('2 of 2 checks met with the skill, 0 of 2 without');
    const misses = el.querySelector('.misses')!;
    expect(misses.closest('details')).toBeNull();
    expect(misses.textContent).toContain('Missed with the skill: nothing');
    expect(misses.textContent).toContain('Task 1: Starts with the decision');
    expect(misses.textContent).toContain('Buried the decision');
  });

  it('shows the whole of an answer the list cut short, read only when asked', async () => {
    const task = RUN.result!.tasks[0];
    const cut = {
      ...RUN,
      result: { ...RUN.result!, tasks: [{ ...task, without: { ...task.without, cut: true } }] },
    };
    const { el, engine, settle, button } = await setup({ trials: { tasks: TASKS, runs: [cut] } });
    expect(engine.params('trials.answer')).toEqual([]);
    expect(
      [...el.querySelectorAll('button')].filter((b) => b.textContent!.includes('whole')),
    ).toHaveLength(1);
    button('Show the whole answer').click();
    await settle();
    expect(engine.params('trials.answer')).toEqual([
      { run_id: RUN.id, task_id: 'task-1', half: 'without' },
    ]);
    expect(el.textContent).toContain('and all the rest of it');
    expect(button('Show the whole answer')).toBeUndefined();
  });

  it('says an answer too long to keep whole lost its end, before and after it is opened', async () => {
    for (const tool of ['waza', 'claude'] as const) {
      TestBed.resetTestingModule();
      const task = RUN.result!.tasks[0];
      const clipped = {
        ...RUN,
        tool,
        result: {
          ...RUN.result!,
          tasks: [{ ...task, without: { ...task.without, cut: true, clipped: true, whole: true } }],
        },
      };
      const { el, settle, button } = await setup({ trials: { tasks: TASKS, runs: [clipped] } });
      const note = 'too long to keep whole';
      expect(el.textContent!.split(note), tool).toHaveLength(2);
      expect(button('Show the whole answer'), 'it is not the whole answer').toBeUndefined();
      button('Show more of the answer').click();
      await settle();
      expect(el.textContent).toContain('and all the rest of it');
      expect(el.textContent, tool).toContain(note);
    }
  });

  it('says a Claude Code run keeps only what its judge was shown', async () => {
    const claude = { ...RUN, id: 't9', tool: 'claude' as const };
    const { el } = await setup({ trials: { tasks: TASKS, runs: [claude, RUN] } });
    expect(el.textContent!.split('only what its judge was shown')).toHaveLength(2);
  });

  const wholeRun = (keep: (i: number) => boolean) => ({
    ...RUN,
    id: 't9',
    tool: 'claude' as const,
    result: {
      ...RUN.result!,
      tasks: RUN.result!.tasks.map((t: TaskResult, i) => ({
        ...t,
        with: { ...t.with, whole: true },
        without: { ...t.without, whole: keep(i) },
      })),
    },
  });

  it('drops that note from a Claude Code run that kept every answer whole', async () => {
    const { el } = await setup({ trials: { tasks: TASKS, runs: [wholeRun(() => true)] } });
    expect(el.textContent).not.toContain('only what its judge was shown');
  });

  it('keeps that note when even one Claude Code answer is not whole', async () => {
    const { el } = await setup({ trials: { tasks: TASKS, runs: [wholeRun((i) => i > 0)] } });
    expect(el.textContent).toContain('only what its judge was shown');
  });

  it('keeps an earlier score in view when a later run fails', async () => {
    const failed = {
      ...RUN,
      id: 't2',
      status: 'error' as const,
      result: null,
      error: 'Hit the limit',
    };
    const { el } = await setup({ trials: { tasks: TASKS, runs: [failed, RUN] } });
    expect(el.textContent).toContain('Hit the limit');
    expect(el.textContent).toContain('2 of 2 checks met with the skill');
  });

  it('says what SkillOpt did, even when it changed nothing', async () => {
    const make = {
      id: 'm1',
      maker: 'skillopt',
      status: 'no_change',
      summary: 'SkillOpt found no rule that made the answers better',
      error: '',
      cost_usd: 0.2,
      from_version_id: 'v1',
      to_version_id: null,
      started_at: '2026-12-18T11:00:00-05:00',
    };
    const other = { ...make, id: 'm2', maker: 'claude', summary: 'Fixed the header' };
    const { el } = await setup({}, skill('PASS', [make, other]));
    expect(el.textContent).toContain('found no rule');
    expect(el.textContent).not.toContain('Fixed the header');
  });
});
