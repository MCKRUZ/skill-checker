import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { Engine } from '../../core/engine';
import { EngineEvent } from '../../core/models';
import { DiscoverPage } from './discover-page';
import { SearchHit } from './discover-words';
import { hit } from './discover-words.spec';

/** skills.sh's own ranking: not A to Z, and not by installs either. */
const HITS: SearchHit[] = [
  hit('zeta', { installs: 40 }),
  hit('alpha', { installs: 12345, source: 'acme/tools' }),
  hit('mid', { installs: 700 }),
];

/** Stands in for the engine: replies come back at once and every call is recorded. */
class FakeEngine {
  calls: [string, Record<string, unknown>][] = [];
  hits: SearchHit[] | Error = HITS;
  on(_handler: (e: EngineEvent) => void): () => void {
    return () => undefined;
  }
  call<T>(method: string, params: Record<string, unknown> = {}): Promise<T> {
    this.calls = [...this.calls, [method, params]];
    if (method === 'discover.search')
      return this.hits instanceof Error
        ? Promise.reject(this.hits)
        : Promise.resolve(this.hits as T);
    if (method === 'skills.list')
      return Promise.resolve([
        { id: 's1', name: 'alpha', origin: { url: 'https://github.com/acme/tools' } },
      ] as T);
    if (method === 'makers.list' || method === 'jobs.list') return Promise.resolve([] as T);
    if (method === 'box.status')
      return Promise.resolve({ ready: true, why: '', can_build: false } as T);
    return Promise.resolve(null as T);
  }
  params(method: string): Record<string, unknown>[] {
    return this.calls.filter(([m]) => m === method).map(([, p]) => p);
  }
}

async function setup(hits: SearchHit[] | Error = HITS) {
  const engine = new FakeEngine();
  engine.hits = hits;
  TestBed.configureTestingModule({
    providers: [provideRouter([]), { provide: Engine, useValue: engine }],
  });
  const fixture = TestBed.createComponent(DiscoverPage);
  const el = () => fixture.nativeElement as HTMLElement;
  const settle = async () => {
    for (let i = 0; i < 3; i++) {
      await new Promise((r) => setTimeout(r));
      await fixture.whenStable();
      fixture.detectChanges();
    }
  };
  const names = () => [...el().querySelectorAll('button.row')].map((b) => b.textContent!.trim());
  const rowOf = (name: string) =>
    [...el().querySelectorAll('tr.click')].find(
      (r) => r.querySelector('button.row')!.textContent!.trim() === name,
    )!;
  const search = async (text = 'pdf') => {
    const box = el().querySelector<HTMLInputElement>('input[aria-label="Search skills.sh"]')!;
    box.value = text;
    box.dispatchEvent(new Event('input'));
    fixture.detectChanges();
    box.form!.dispatchEvent(new Event('submit'));
    await settle();
  };
  await settle();
  return { el, engine, settle, names, rowOf, search };
}

describe('DiscoverPage', () => {
  afterEach(() => localStorage.clear());

  it('should list the results in the order skills.sh ranks them', async () => {
    const { el, names, search } = await setup();
    await search();
    expect(names()).toEqual(['zeta', 'alpha', 'mid']);
    const heads = [...el().querySelectorAll('thead button.sort')].map((b) => b.textContent!.trim());
    expect(heads).toEqual(['Skill', 'Repository', 'Installs', 'Status']);
    expect(el().querySelector('table')!.getAttribute('aria-label')).toBe('skills.sh results');
  });

  it('should show installs with thousands marks and the repository in mono', async () => {
    const { rowOf, search } = await setup();
    await search();
    const alpha = rowOf('alpha');
    expect(alpha.textContent).toContain('12,345');
    expect(alpha.querySelector('.mono')!.textContent!.trim()).toBe('acme/tools');
  });

  it('should say a skill is imported instead of offering to import it again', async () => {
    const { rowOf, search } = await setup();
    await search();
    expect(rowOf('alpha').textContent).toContain('Imported');
    expect(rowOf('alpha').querySelector('button.btn')).toBeNull();
    expect(rowOf('zeta').querySelector('button.btn')!.textContent!.trim()).toBe('Import');
  });

  it('should import just that skill from its repository and stay on the page', async () => {
    const { engine, rowOf, settle, search } = await setup();
    const go = vi.spyOn(TestBed.inject(Router), 'navigate');
    await search();
    rowOf('zeta').querySelector<HTMLButtonElement>('button.btn')!.click();
    await settle();
    expect(engine.params('skills.import')).toEqual([
      { source: 'owner/repo', refresh: false, names: ['zeta'] },
    ]);
    expect(go).not.toHaveBeenCalled();
  });

  it('should sort by every column, either way', async () => {
    const { el, settle, names, search } = await setup();
    await search();
    const heads = [...el().querySelectorAll<HTMLButtonElement>('thead button.sort')];
    expect(el().querySelectorAll('thead th[aria-sort]').length).toBe(4);
    const sorted = async (i: number) => {
      heads[i].click();
      await settle();
      return names();
    };
    expect(await sorted(0)).toEqual(['alpha', 'mid', 'zeta']);
    expect(await sorted(0)).toEqual(['zeta', 'mid', 'alpha']);
    expect(await sorted(1)).toEqual(['alpha', 'zeta', 'mid']);
    expect(await sorted(1)).toEqual(['zeta', 'mid', 'alpha']);
    expect(await sorted(2)).toEqual(['alpha', 'mid', 'zeta']);
    expect(await sorted(2)).toEqual(['zeta', 'mid', 'alpha']);
    expect(await sorted(3)).toEqual(['alpha', 'zeta', 'mid']);
    expect(await sorted(3)).toEqual(['zeta', 'mid', 'alpha']);
  });

  it('should keep only the rows a column filter picks, and say when none are left', async () => {
    const { el, settle, names, search } = await setup();
    await search();
    [...el().querySelectorAll<HTMLButtonElement>('.bar button')]
      .find((b) => b.textContent!.trim() === 'Filters')!
      .click();
    await settle();
    const status = el().querySelector<HTMLSelectElement>(
      'select[aria-label="Show only rows whose Status is"]',
    )!;
    status.value = 'Imported';
    status.dispatchEvent(new Event('change'));
    await settle();
    expect(names()).toEqual(['alpha']);
    const skill = el().querySelector<HTMLInputElement>(
      'input[aria-label="Show only rows whose Skill contains"]',
    )!;
    skill.value = 'zzz';
    skill.dispatchEvent(new Event('input'));
    await settle();
    expect(el().querySelector('.none')!.textContent).toContain('No skills match.');
  });

  it('should move the selection and the focus with the arrow keys', async () => {
    const { el, settle, search } = await setup();
    await search();
    const first = el().querySelector<HTMLButtonElement>('button.row[aria-current="true"]')!;
    expect(first.textContent!.trim()).toBe('zeta');
    expect(first.getAttribute('tabindex')).toBe('0');
    first.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }));
    await settle();
    expect(el().querySelector('button.row[aria-current="true"]')!.textContent!.trim()).toBe(
      'alpha',
    );
    expect(document.activeElement?.textContent?.trim()).toBe('alpha');
  });

  it('should say when skills.sh finds nothing', async () => {
    const { el, search } = await setup([]);
    await search();
    expect(el().querySelector('table')).toBeNull();
    expect(el().querySelector('.empty')!.textContent).toContain('No skills match.');
  });

  it('should show why a search failed', async () => {
    const { el, search } = await setup(new Error('skills.sh search returned HTTP 500'));
    await search();
    expect(el().querySelector('table')).toBeNull();
    expect(el().querySelector('.error')!.textContent).toContain('HTTP 500');
    expect(el().querySelector('.empty')).toBeNull();
  });
});
