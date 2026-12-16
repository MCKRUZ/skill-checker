import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { Router } from '@angular/router';
import { Engine } from '../../core/engine';
import { isDesktop } from '../../core/engine-transport';
import { Notifier } from '../../core/notifier';
import { SkillsStore } from '../../core/skills.store';
import { DataGrid } from '../../shared/data-grid/data-grid';
import { GridCell } from '../../shared/data-grid/grid-templates';
import { SearchHit, hitColumns, hitKey, withImported } from './discover-words';
import { MakeForm } from './make-form';

interface QuickSource {
  readonly label: string;
  readonly source: string;
  readonly hint: string;
}

const QUICK: readonly QuickSource[] = [
  {
    label: 'My Claude Code skills',
    source: 'claude-code',
    hint: 'Your skills folder, enabled plugins and your projects (read only)',
  },
  {
    label: 'Anthropic skills',
    source: 'anthropics/skills',
    hint: "Anthropic's public skills repository",
  },
  {
    label: 'skillcheck examples',
    source: '__examples__',
    hint: 'Three sample skills, one deliberately shady',
  },
];

@Component({
  selector: 'sc-discover-page',
  imports: [DataGrid, GridCell, MakeForm],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './discover-page.html',
  styleUrl: './discover-page.scss',
})
export class DiscoverPage {
  private readonly engine = inject(Engine);
  private readonly store = inject(SkillsStore);
  private readonly notify = inject(Notifier);
  private readonly router = inject(Router);
  protected readonly quick = QUICK;
  protected readonly desktop = isDesktop();

  protected readonly source = signal('');
  protected readonly refresh = signal(false);
  protected readonly query = signal('');
  protected readonly hits = signal<readonly SearchHit[]>([]);
  protected readonly searching = signal(false);
  protected readonly searched = signal(false);
  protected readonly searchError = signal('');
  protected readonly importing = signal<ReadonlySet<string>>(new Set());
  protected readonly imported = computed(
    () => new Set(this.store.skills().map((s) => String(s.origin['url'] ?? '') + '#' + s.name)),
  );
  /** skills.sh's own ranking; the table keeps it until the person sorts by a column. */
  protected readonly rows = computed(() => withImported(this.hits(), this.imported()));
  protected readonly columns = hitColumns();
  protected readonly keyOf = hitKey;
  private readonly chosen = signal<string | null>(null);
  /** The rows' keys in the order the table shows them. */
  protected readonly order = signal<readonly string[]>([]);
  /** The row last clicked or reached with the arrow keys while the table shows it; otherwise the first shown. */
  protected readonly selected = computed(() =>
    this.order().includes(this.chosen() ?? '') ? this.chosen() : (this.order()[0] ?? null),
  );

  protected async importSource(source = this.source().trim(), names?: string[]): Promise<void> {
    if (!source) return;
    const key = source + (names?.join(',') ?? '');
    this.importing.update((s) => new Set([...s, key]));
    try {
      await this.engine.call('skills.import', {
        source: await this.resolveExamples(source),
        refresh: this.refresh(),
        names,
      });
      const label = names?.join(', ') || QUICK.find((q) => q.source === source)?.label || source;
      this.notify.info('Import started', `${label} → the Imported column.`);
      if (!names) void this.router.navigate(['/workflow']);
    } catch (e) {
      this.notify.error('Import did not start', e);
    } finally {
      this.importing.update((s) => new Set([...s].filter((k) => k !== key)));
    }
  }

  protected isImporting(source: string, name?: string): boolean {
    return this.importing().has(source + (name ?? ''));
  }

  protected choose(key: string): void {
    this.chosen.set(key);
  }

  protected async search(): Promise<void> {
    const q = this.query().trim();
    if (q.length < 2) return;
    this.searching.set(true);
    this.searchError.set('');
    try {
      this.hits.set(await this.engine.call<SearchHit[]>('discover.search', { query: q }));
    } catch (e) {
      this.hits.set([]);
      this.searchError.set(e instanceof Error ? e.message : String(e));
    } finally {
      this.searching.set(false);
      this.searched.set(true);
    }
  }

  protected async browse(): Promise<void> {
    const { open } = await import('@tauri-apps/plugin-dialog');
    const folder = await open({
      directory: true,
      title: 'Choose a skill folder or a folder of skills',
    });
    if (typeof folder === 'string') this.source.set(folder);
  }

  /** The examples folder ships next to the engine; ask it where. */
  private async resolveExamples(source: string): Promise<string> {
    if (source !== '__examples__') return source;
    const info = await this.engine.call<{ examples: string }>('app.info');
    if (!info.examples) throw new Error('The example skills are not included in this build');
    return info.examples;
  }
}
