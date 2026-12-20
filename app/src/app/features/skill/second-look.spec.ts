import { TestBed } from '@angular/core/testing';
import { describe, expect, it, vi } from 'vitest';
import { Engine } from '../../core/engine';
import { CheckReport, Finding, Look } from '../../core/models';
import { Notifier } from '../../core/notifier';
import { SecondLook } from './second-look';

const LOOK: Look = {
  answer: 'false_alarm',
  why: 'It <b>only</b> reads.',
  quote: 'read(x)',
  line: 4,
};

async function setup(look: Look | undefined, checked = '') {
  const call = vi.fn().mockResolvedValue({} as CheckReport);
  TestBed.configureTestingModule({
    providers: [
      { provide: Engine, useValue: { call } },
      { provide: Notifier, useValue: { error: vi.fn() } },
    ],
  });
  const f = TestBed.createComponent(SecondLook);
  f.componentRef.setInput('checkId', 'c1');
  f.componentRef.setInput('ref', { tool: 'cisco', index: 2 });
  f.componentRef.setInput('finding', { look, checked } as Finding);
  await f.whenStable();
  const el = f.nativeElement as HTMLElement;
  return { el, call, button: () => el.querySelector('button') };
}

describe('SecondLook', () => {
  it('should show the answer, the reason as plain text, and the line it rests on', async () => {
    const { el } = await setup({ ...LOOK, cleared: true });
    expect(el.textContent).toContain('False alarm. It <b>only</b> reads.');
    expect(el.querySelector('b')).toBeNull();
    expect(el.querySelector('pre')?.textContent).toBe('4: read(x)');
  });

  it('should let the owner count a cleared warning, and take that back', async () => {
    const cleared = await setup({ ...LOOK, cleared: true });
    cleared.button()!.click();
    const where = { check_id: 'c1', findings: [{ tool: 'cisco', index: 2 }] };
    expect(cleared.call).toHaveBeenCalledWith('looks.overrule', { ...where, count: true });
    TestBed.resetTestingModule();
    const counted = await setup({ ...LOOK, held_by: 'you', held: 'You said so.' });
    counted.button()!.click();
    expect(counted.call).toHaveBeenCalledWith('looks.overrule', { ...where, count: false });
  });

  it('should offer nothing to press once the owner has marked it', async () => {
    expect((await setup(LOOK, 'Read it')).button()).toBeNull();
  });

  it('should be empty for a report made before the second look existed', async () => {
    expect((await setup(undefined)).el.textContent?.trim()).toBe('');
    TestBed.resetTestingModule();
    expect((await setup({})).el.textContent?.trim()).toBe('');
  });
});
