import { TestBed } from '@angular/core/testing';
import { describe, expect, it, vi } from 'vitest';
import { Engine } from '../../core/engine';
import { CheckReport, Finding, ToolRun } from '../../core/models';
import { Notifier } from '../../core/notifier';
import { openFilter, pickFilter } from '../../shared/filters/filters.testing';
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

describe('filtering the findings', () => {
  const files = (el: HTMLElement) =>
    [...el.querySelectorAll('tbody tr td:last-child')].map((td) => td.textContent!.trim());

  it('starts without the notes that are only information, and says some are hidden', async () => {
    const t = await setup();
    expect(files(t.el)).toEqual(['a.js:9', 'b.js:6', 'e.js:9', 'c.js:9', 'd.js:9']);
    expect(t.el.querySelector('.tally')!.textContent).toContain('5 of 6 shown');
    await t.click('Clear filters');
    expect(t.el.textContent).toContain('A note');
    expect(t.el.querySelector('.tally')).toBeNull();
  });

  it('keeps the severity chips and the column filter saying the same thing', async () => {
    const t = await setup();
    await t.click('critical 4');
    expect(files(t.el)).toEqual(['c.js:9']);
    const editor = await openFilter(t.el, 'severity', t.settle);
    const ticked = [...editor.querySelectorAll<HTMLInputElement>('input:checked')].length;
    expect(ticked, 'high, medium and low').toBe(3);
    await t.click('critical 4');
    await t.click('info 1');
    expect(t.el.querySelector('.tally'), 'every severity on is no filter').toBeNull();
  });

  it('leaves the last severity on, since none picked would bring every one back', async () => {
    const t = await setup();
    for (const s of ['critical 4', 'high 0', 'medium 0']) await t.click(s);
    expect(files(t.el)).toEqual(['c.js:9']);
    await t.click('low 1');
    expect(files(t.el)).toEqual(['c.js:9']);
  });

  it('keeps one tool’s findings', async () => {
    const t = await setup();
    await pickFilter(t.el, 'tool', 'other', t.settle);
    expect(files(t.el)).toEqual(['e.js:9']);
  });
});
