import { TestBed } from '@angular/core/testing';
import { describe, expect, it, vi } from 'vitest';
import { Engine } from '../../core/engine';
import { CheckReport, Finding, ToolRun } from '../../core/models';
import { Notifier } from '../../core/notifier';
import { FindingsTable } from './findings-table';

function finding(over: Partial<Finding> = {}): Finding {
  return {
    tool: 'cisco',
    severity: 'critical',
    title: 'Starts a program',
    category: 'code_execution',
    rule: 'CHILD_PROCESS',
    message: '',
    file: 'a.js',
    line: 9,
    evidence: '',
    remediation: '',
    checked: '',
    ...over,
  };
}

function run(tool: string, findings: Finding[]): ToolRun {
  return {
    tool,
    display: tool,
    findings: findings.map((f) => ({ ...f, tool })),
  } as unknown as ToolRun;
}

const RUNS = [
  run('cisco', [
    finding(),
    finding({ severity: 'info', title: 'A note' }),
    finding({ file: 'b.js', line: 6 }),
    finding({ file: 'c.js', severity: 'low' }),
    finding({ file: 'd.js', checked: 'Read it' }),
  ]),
  run('other', [finding({ file: 'e.js' })]),
];
const REPLY = { check: { id: 'c1' } } as CheckReport;

async function setup(call = vi.fn().mockResolvedValue(REPLY)) {
  const error = vi.fn();
  TestBed.configureTestingModule({
    providers: [
      { provide: Engine, useValue: { call } },
      { provide: Notifier, useValue: { error } },
    ],
  });
  const fixture = TestBed.createComponent(FindingsTable);
  fixture.componentRef.setInput('runs', RUNS);
  fixture.componentRef.setInput('checkId', 'c1');
  const changed = vi.fn();
  fixture.componentInstance.changed.subscribe(changed);
  await fixture.whenStable();
  const el: HTMLElement = fixture.nativeElement;
  const settle = async () => {
    await Promise.resolve();
    await fixture.whenStable();
  };
  const click = async (text: string) => {
    // a button sits inside an opened row, so the row would match first
    const all = [
      ...el.querySelectorAll<HTMLElement>('button'),
      ...el.querySelectorAll<HTMLElement>('tbody tr'),
    ];
    all.find((x) => x.textContent?.includes(text))!.click();
    await settle();
  };
  const type = async (text: string) => {
    const box = el.querySelector('textarea') as HTMLTextAreaElement;
    box.value = text;
    box.dispatchEvent(new Event('input'));
    await settle();
  };
  return { el, call, changed, error, click, type, settle };
}

describe('marking a finding as checked', () => {
  it('needs a reason, sends which finding it is, and hands back the new report', async () => {
    const t = await setup();
    await t.click('a.js:9');
    await t.click('Checked, not a problem');
    const save = t.el.querySelector<HTMLButtonElement>('button[type=submit]')!;
    expect(save.disabled).toBe(true);
    await t.type('  Only starts git  ');
    expect(save.disabled).toBe(false);
    await t.click('Save');
    expect(t.call).toHaveBeenCalledExactlyOnceWith('marks.add', {
      check_id: 'c1',
      findings: [{ tool: 'cisco', index: 0 }],
      reason: 'Only starts git',
    });
    expect(t.changed).toHaveBeenCalledExactlyOnceWith(REPLY);
  });

  it('covers the same warning elsewhere only when asked, and names those places', async () => {
    const t = await setup();
    await t.click('a.js:9');
    await t.click('Checked, not a problem');
    // not the low one, the one already checked, or the other checker's
    expect(t.el.querySelector('.also')?.textContent).toContain('1 other one like this: b.js:6');
    t.el.querySelector<HTMLInputElement>('.also input')!.click();
    await t.type('Read both');
    await t.click('Save');
    expect(t.call.mock.calls[0][1].findings).toEqual([
      { tool: 'cisco', index: 0 },
      { tool: 'cisco', index: 2 },
    ]);
  });

  it('shows a checked finding last with its reason, and can count it again', async () => {
    const t = await setup();
    const rows = [...t.el.querySelectorAll('tbody tr')];
    expect(rows.at(-1)?.textContent).toContain('d.js');
    expect(rows.at(-1)?.textContent).toContain('checked');
    await t.click('d.js');
    expect(t.el.textContent).toContain('You checked this: Read it');
    await t.click('Count it again');
    expect(t.call).toHaveBeenCalledExactlyOnceWith('marks.remove', {
      check_id: 'c1',
      findings: [{ tool: 'cisco', index: 4 }],
    });
  });

  it('keeps what was typed when saving fails', async () => {
    const t = await setup(vi.fn().mockRejectedValue(new Error('busy')));
    await t.click('a.js:9');
    await t.click('Checked, not a problem');
    await t.type('Fine');
    await t.click('Save');
    expect(t.error).toHaveBeenCalledOnce();
    expect(t.changed).not.toHaveBeenCalled();
    expect(t.el.querySelector('textarea')?.value).toBe('Fine');
  });
});
