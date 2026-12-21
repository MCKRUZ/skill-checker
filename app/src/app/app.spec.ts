import { Component, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { App } from './app';
import { Engine } from './core/engine';
import { EngineEvent } from './core/models';
import { loadNav, saveNav, toggled } from './layout/nav';

/** Stands in for the engine: up, and every call answers with nothing. */
class FakeEngine {
  readonly state = signal<'up'>('up');
  readonly calls: string[] = [];
  constructor(private readonly replies: Record<string, unknown> = {}) {}
  on(_handler: (e: EngineEvent) => void): () => void {
    return () => undefined;
  }
  call<T>(method: string): Promise<T> {
    this.calls.push(method);
    if (method in this.replies) return Promise.resolve(this.replies[method] as T);
    return Promise.resolve((method.endsWith('.list') ? [] : null) as T);
  }
  restart(): Promise<void> {
    return Promise.resolve();
  }
}

@Component({ template: '' })
class Blank {}

async function setup(at = '/skills', engine = new FakeEngine()) {
  TestBed.configureTestingModule({
    providers: [
      provideRouter([
        { path: 'skills', component: Blank },
        { path: 'tools', component: Blank },
        { path: 'workflow', component: Blank },
      ]),
      { provide: Engine, useValue: engine },
    ],
  });
  const fixture = TestBed.createComponent(App);
  await TestBed.inject(Router).navigateByUrl(at);
  await fixture.whenStable();
  fixture.detectChanges();
  const el = () => fixture.nativeElement as HTMLElement;
  const links = () =>
    [...el().querySelectorAll('.groups a.nav')].map((a) =>
      a.textContent!.trim().replace(/\s+\d+$/, ''),
    );
  const head = (label: string) =>
    [...el().querySelectorAll<HTMLButtonElement>('.group-head')].find(
      (b) => b.textContent!.trim() === label,
    )!;
  const click = async (b: HTMLElement) => {
    b.click();
    await fixture.whenStable();
    fixture.detectChanges();
  };
  return { el, links, head, click };
}

describe('the sidebar', () => {
  beforeEach(() => localStorage.clear());
  afterEach(() => localStorage.clear());

  it('should list the pages in named groups', async () => {
    const { el, links } = await setup();
    const heads = [...el().querySelectorAll('.group-head')].map((h) => h.textContent!.trim());
    expect(heads).toEqual(['Core', 'Claude Code', 'Checking', 'Insights']);
    expect(links()).toEqual([
      'Overview',
      'Your setup',
      'Projects',
      'Workflow',
      'Find & import',
      'Skills',
      'Agents',
      'Commands',
      'Hooks',
      'Memory & rules',
      'Permissions',
      'Plugins',
      'MCP servers',
      'Profiles',
      'Tools',
      'Tool recipes',
      'Usage',
      'Insights report',
    ]);
  });

  it('should close a group, but keep showing the page you are on', async () => {
    const { links, head, click } = await setup('/skills');
    await click(head('Claude Code'));
    expect(head('Claude Code').getAttribute('aria-expanded')).toBe('false');
    expect(links()).toEqual([
      'Overview',
      'Your setup',
      'Projects',
      'Workflow',
      'Find & import',
      'Skills',
      'Tools',
      'Tool recipes',
      'Usage',
      'Insights report',
    ]);
    await click(head('Checking'));
    expect(links()).toEqual([
      'Overview',
      'Your setup',
      'Projects',
      'Workflow',
      'Find & import',
      'Skills',
      'Usage',
      'Insights report',
    ]);
  });

  it('should fold to icons with their names kept for screen readers, and remember it', async () => {
    const first = await setup();
    await first.click(
      first.el().querySelector<HTMLButtonElement>('button[aria-label="Fold the menu to icons"]')!,
    );
    expect(first.el().querySelector('.group-head')).toBeNull();
    const skills = first.el().querySelector('a.nav[href="/skills"]')!;
    expect(skills.getAttribute('aria-label')).toBe('Skills');
    expect(skills.textContent!.trim()).toBe('');
    expect(loadNav(localStorage).folded).toBe(true);
  });

  it('should open with the same groups closed as last time', async () => {
    saveNav(localStorage, { folded: false, closed: ['checking'] });
    const { links } = await setup('/skills');
    expect(links()).toEqual([
      'Overview',
      'Your setup',
      'Projects',
      'Workflow',
      'Find & import',
      'Skills',
      'Agents',
      'Commands',
      'Hooks',
      'Memory & rules',
      'Permissions',
      'Plugins',
      'MCP servers',
      'Profiles',
      'Usage',
      'Insights report',
    ]);
  });
});

describe('nav memory', () => {
  it('should treat a missing or damaged record as everything open', () => {
    expect(loadNav(null)).toEqual({ folded: false, closed: [] });
    expect(loadNav({ getItem: () => '{oops' })).toEqual({ folded: false, closed: [] });
    expect(loadNav({ getItem: () => '{"folded":"yes","closed":[1,"core"]}' })).toEqual({
      folded: false,
      closed: ['core'],
    });
  });

  it('should open a closed group and close an open one', () => {
    expect(toggled(['core'], 'core')).toEqual([]);
    expect(toggled([], 'core')).toEqual(['core']);
  });

  it('should show the last 30 days at API prices beside Usage, and read what is new once the logs were read', async () => {
    const engine = new FakeEngine({
      'tokens.badge': { read: true, cost: 1769.65, tokens: 4_600_000_000, unpriced: 0 },
      'tokens.scan': { id: 'job_1', kind: 'token-scan', status: 'running' },
    });
    const { el } = await setup('/skills', engine);
    const total = el().querySelector('a.nav[href="/usage"] .count')!;
    expect(total.textContent!.trim()).toBe('$1.8K');
    expect(total.getAttribute('title')).toBe("$1,770 in the last 30 days at Claude's API prices");
    expect(engine.calls).toContain('tokens.scan');
  });

  it('should not start the first read of the logs by itself', async () => {
    const engine = new FakeEngine({
      'tokens.badge': { read: false, cost: 0, tokens: 0, unpriced: 0 },
    });
    const { el } = await setup('/skills', engine);
    expect(el().querySelector('a.nav[href="/usage"] .count')).toBeNull();
    expect(engine.calls).not.toContain('tokens.scan');
  });
});
