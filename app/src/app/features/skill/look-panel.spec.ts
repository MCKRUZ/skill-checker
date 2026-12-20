import { TestBed } from '@angular/core/testing';
import { describe, expect, it, vi } from 'vitest';
import { Engine } from '../../core/engine';
import { CheckReport, Finding, Look, SkillResult } from '../../core/models';
import { Notifier } from '../../core/notifier';
import { LookPanel } from './look-panel';

const REPLY = { check: { id: 'c1' } } as CheckReport;

function finding(title: string, look: Look, checked = ''): Finding {
  return {
    tool: 'cisco',
    severity: 'high',
    title,
    file: 'a.js',
    line: 9,
    checked,
    look,
  } as Finding;
}

const LOOK: Look = { answer: 'false_alarm', why: 'It only reads.', quote: 'read(x)', line: 4 };
const CLEARED = finding('Cleared one', { ...LOOK, cleared: true });
const NOT_PROVEN = finding('Owner one', { ...LOOK, held_by: 'owner', held: 'No proof.' });
const GUARDED = finding('Guarded one', { ...LOOK, held_by: 'guard', held: 'Two scanners.' });
const EXPECTED = finding('Expected one', { ...LOOK, answer: 'expected', why: 'It starts agents.' });
const PROBLEM = finding('Bad one', { ...LOOK, answer: 'problem', why: 'It sends your keys.' });

async function setup(
  findings: Finding[],
  second_look: SkillResult['second_look'] = { status: 'done', note: '', cost_usd: 0.214 },
  call = vi.fn().mockResolvedValue(REPLY),
) {
  const error = vi.fn();
  TestBed.configureTestingModule({
    providers: [
      { provide: Engine, useValue: { call } },
      { provide: Notifier, useValue: { error } },
    ],
  });
  const f = TestBed.createComponent(LookPanel);
  f.componentRef.setInput('checkId', 'c1');
  f.componentRef.setInput('result', {
    runs: [{ tool: 'cisco', display: 'Cisco', findings }],
    second_look,
  });
  const changed = vi.fn();
  f.componentInstance.changed.subscribe(changed);
  await f.whenStable();
  const el = f.nativeElement as HTMLElement;
  const press = async (text: string) => {
    [...el.querySelectorAll('button')].find((b) => b.textContent?.includes(text))!.click();
    await f.whenStable();
  };
  return { el, call, changed, error, press };
}

describe('LookPanel', () => {
  it('should stay away when there was nothing to look at', async () => {
    const { el } = await setup([{ ...CLEARED, look: {} }], {});
    expect(el.textContent?.trim()).toBe('');
  });

  it('should list what needs the owner, the worst answer first, and only count what was cleared', async () => {
    const { el } = await setup([CLEARED, GUARDED, EXPECTED, PROBLEM]);
    const titles = [...el.querySelectorAll('li .title')].map((t) => t.textContent);
    expect(titles.map((t) => t?.trim().split(' one')[0])).toEqual(['Bad', 'Expected', 'Guarded']);
    expect(el.textContent).toContain('1 warning was a false alarm');
    expect(el.textContent).toContain('$0.21');
    expect(el.textContent).not.toContain('I made this skill');
  });

  it('should offer agreement on a false alarm or an expected power, never on a problem', async () => {
    const { el, call, press, changed } = await setup([PROBLEM, EXPECTED]);
    const [problem, expected] = [...el.querySelectorAll('li')];
    expect(problem.querySelector('button')).toBeNull();
    expect(expected.querySelector('button')).not.toBeNull();
    await press("I'm fine with this");
    expect(call).toHaveBeenCalledWith('marks.add', {
      check_id: 'c1',
      findings: [{ tool: 'cisco', index: 1 }],
      reason: 'It starts agents.',
    });
    expect(changed).toHaveBeenCalledWith(REPLY);
  });

  it('should ask who made the skill once, instead of listing each false alarm', async () => {
    const { el, call, press } = await setup([NOT_PROVEN, NOT_PROVEN]);
    expect(el.querySelectorAll('li').length).toBe(0);
    expect(el.textContent).toContain('2 warnings look like false alarms');
    await press('I made this skill');
    expect(call).toHaveBeenCalledWith('looks.mine', { check_id: 'c1' });
  });

  it('should leave out a finding the owner marked', async () => {
    const { el } = await setup([finding('Done', LOOK, 'Read it')]);
    expect(el.querySelectorAll('li').length).toBe(0);
  });

  it('should say when it was off or failed, so silence is never read as an all-clear', async () => {
    expect((await setup([], { status: 'off' })).el.textContent).toContain('off in Settings');
    TestBed.resetTestingModule();
    const failed = await setup([], { status: 'failed', note: 'No sign-in.' });
    expect(failed.el.querySelector('[role=alert]')?.textContent).toContain('No sign-in.');
  });

  it('should report a failed save', async () => {
    const { press, error, changed } = await setup(
      [NOT_PROVEN],
      { status: 'done' },
      vi.fn().mockRejectedValue(new Error('busy')),
    );
    await press('I made this skill');
    expect(error).toHaveBeenCalled();
    expect(changed).not.toHaveBeenCalled();
  });
});
