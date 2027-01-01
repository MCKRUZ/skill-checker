import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  signal,
} from '@angular/core';
import { RouterLink } from '@angular/router';
import { Engine } from '../../core/engine';
import { Notifier } from '../../core/notifier';
import { oneAtATime } from '../../core/one-at-a-time';
import { ProjectInfo, ProjectList } from '../../core/project-models';
import { SkillsStore } from '../../core/skills.store';
import { DataGrid } from '../../shared/data-grid/data-grid';
import { GridCell } from '../../shared/data-grid/grid-templates';
import {
  PROJECT_GROUPERS,
  differsLine,
  fileName,
  loadsLine,
  matchesSearch,
  projectColumns,
  whenText,
} from './project-words';

/** Every project Claude Code has opened, and what loads in each: read live, nothing changed here. */
@Component({
  selector: 'sc-projects-page',
  imports: [DataGrid, GridCell, RouterLink],
  templateUrl: './projects-page.html',
  styleUrl: './projects-page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class ProjectsPage {
  private readonly engine = inject(Engine);
  private readonly store = inject(SkillsStore);
  private readonly notify = inject(Notifier);

  protected readonly list = signal<ProjectList | null>(null);
  protected readonly text = signal('');
  private readonly chosen = signal<string | null>(null);
  /** The rows' folders in the order the table shows them, so the first can be opened. */
  protected readonly order = signal<readonly string[]>([]);

  protected readonly loadsLine = loadsLine;
  protected readonly differsLine = differsLine;
  protected readonly whenText = whenText;
  protected readonly fileName = fileName;
  protected readonly pathOf = (p: ProjectInfo) => p.path;
  protected readonly columns = projectColumns();
  protected readonly groupers = PROJECT_GROUPERS;

  /** The engine's order (newest first); the table keeps it until the person sorts by a column. */
  protected readonly shown = computed(() =>
    (this.list()?.projects ?? []).filter((p) => matchesSearch(p, this.text())),
  );
  /** The chosen project while the table shows it; otherwise the first one shown. */
  protected readonly selected = computed<ProjectInfo | null>(() => {
    const order = this.order();
    const path = order.includes(this.chosen() ?? '') ? this.chosen() : (order[0] ?? null);
    return this.shown().find((p) => p.path === path) ?? null;
  });
  protected readonly emptyText = computed(() =>
    this.text().trim() ? `No project matches “${this.text().trim()}”.` : 'No project matches.',
  );
  protected readonly totals = computed(() => {
    const all = this.list()?.projects ?? [];
    return { all: all.length, differ: all.filter((p) => differsLine(p)).length };
  });

  private readonly load = oneAtATime(() => this.read());

  constructor() {
    effect(() => {
      this.store.changed();
      void this.load();
    });
  }

  private async read(): Promise<void> {
    try {
      this.list.set(await this.engine.call<ProjectList>('projects.list'));
    } catch (e) {
      this.notify.error('Could not read the projects Claude Code has opened', e);
    }
  }

  protected choose(path: string): void {
    this.chosen.set(path);
  }
}
