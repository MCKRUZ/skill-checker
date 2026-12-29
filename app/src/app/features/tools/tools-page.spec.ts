import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { describe, expect, it } from 'vitest';
import { Engine } from '../../core/engine';
import { ToolInfo } from '../../core/models';
import { filterText, pickFilter } from '../../shared/filters/filters.testing';
import { ToolsPage } from './tools-page';

function tool(id: string, over: Partial<ToolInfo> = {}): ToolInfo {
  return {
    id,
    display: id,
    kind: 'security',
    homepage: '',
    install: '',
    opt_in: '',
    scope: '',
    installed: true,
    path: '',
    description: '',
    ready: true,
    why_not: '',
    state: 'ready',
    skipped_by_user: false,
    source: 'adapter',
    ...over,
  };
}

const TOOLS = [
  tool('Scanner', { description: 'Finds secrets' }),
  tool('Paused', { skipped_by_user: true }),
  tool('Linter', { kind: 'quality', state: 'missing', ready: false }),
  tool('Mine', { kind: 'quality', source: 'recipe' }),
];

async function setup() {
  const call = (method: string) => Promise.resolve(method === 'tools.list' ? TOOLS : {});
  TestBed.configureTestingModule({
    providers: [
      provideRouter([]),
      { provide: Engine, useValue: { call, on: () => () => undefined } },
    ],
  });
  const fixture = TestBed.createComponent(ToolsPage);
  const settle = async () => {
    for (let i = 0; i < 3; i++) {
      await fixture.whenStable();
      fixture.detectChanges();
    }
  };
  await settle();
  const el = fixture.nativeElement as HTMLElement;
  const names = () => [...el.querySelectorAll('td.what strong')].map((n) => n.textContent!.trim());
  return { el, names, settle };
}

describe('the Tools page', () => {
  it('should filter by status, treating a tool you turned off as not used, not ready', async () => {
    const { el, names, settle } = await setup();
    expect(names()).toEqual(['Scanner', 'Paused', 'Linter', 'Mine']);
    await pickFilter(el, 'status', 'Ready', settle);
    expect(names()).toEqual(['Scanner', 'Mine']);
    expect(el.querySelector('.page-head')!.textContent, 'the count is of every tool').toContain(
      '2 of 4',
    );
  });

  it('should hide a group with nothing left, and say when no tool matches', async () => {
    const { el, names, settle } = await setup();
    await filterText(el, 'tool', 'secrets', settle);
    expect(names()).toEqual(['Scanner']);
    expect(el.querySelectorAll('section.group').length).toBe(1);
    await pickFilter(el, 'source', 'A recipe', settle);
    expect(el.textContent).toContain('No tool matches.');
  });
});
