import {
  ChangeDetectionStrategy,
  Component,
  ElementRef,
  computed,
  effect,
  inject,
  signal,
} from '@angular/core';
import { RouterLink } from '@angular/router';
import { Engine } from '../../core/engine';
import { Notifier } from '../../core/notifier';
import { ProjectInfo, ProjectList } from '../../core/project-models';
import { SkillsStore } from '../../core/skills.store';
import {
  differsLine,
  fileName,
  loadsLine,
  matchesSearch,
  sections,
  whenText,
} from './project-words';

const MOVES: Readonly<Record<string, number>> = { ArrowUp: -1, ArrowDown: 1 };

/** Every project Claude Code has opened, and what loads in each: read live, nothing changed here. */
@Component({
  selector: 'sc-projects-page',
  imports: [RouterLink],
  templateUrl: './projects-page.html',
  styleUrl: './projects-page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class ProjectsPage {
  private readonly engine = inject(Engine);
  private readonly store = inject(SkillsStore);
  private readonly notify = inject(Notifier);
  private readonly host = inject<ElementRef<HTMLElement>>(ElementRef);

  protected readonly list = signal<ProjectList | null>(null);
  protected readonly text = signal('');
  private readonly chosen = signal<string | null>(null);

  protected readonly loadsLine = loadsLine;
  protected readonly differsLine = differsLine;
  protected readonly whenText = whenText;
  protected readonly fileName = fileName;

  protected readonly sections = computed(() =>
    sections((this.list()?.projects ?? []).filter((p) => matchesSearch(p, this.text()))),
  );
  private readonly order = computed(() => this.sections().flatMap((s) => s.projects));
  protected readonly selected = computed<ProjectInfo | null>(() => {
    const rows = this.order();
    return rows.find((p) => p.path === this.chosen()) ?? rows[0] ?? null;
  });
  protected readonly totals = computed(() => {
    const all = this.list()?.projects ?? [];
    return { all: all.length, differ: all.filter((p) => differsLine(p)).length };
  });

  constructor() {
    effect(() => {
      this.store.changed();
      void this.load();
    });
  }

  private async load(): Promise<void> {
    try {
      this.list.set(await this.engine.call<ProjectList>('projects.list'));
    } catch (e) {
      this.notify.error('Could not read the projects Claude Code has opened', e);
    }
  }

  protected choose(path: string): void {
    this.chosen.set(path);
  }

  /** Up, down, Home and End move the selection and the focus together. */
  protected step(event: KeyboardEvent): void {
    const paths = this.order().map((p) => p.path);
    const at = paths.indexOf(this.selected()?.path ?? '');
    const target =
      event.key === 'Home'
        ? 0
        : event.key === 'End'
          ? paths.length - 1
          : MOVES[event.key] !== undefined
            ? Math.min(paths.length - 1, Math.max(0, at + MOVES[event.key]))
            : -1;
    if (target < 0 || !paths[target]) return;
    event.preventDefault();
    this.chosen.set(paths[target]);
    const row = this.host.nativeElement.querySelector<HTMLElement>(
      `[data-ref="${CSS.escape(paths[target])}"]`,
    );
    row?.focus();
    row?.scrollIntoView({ block: 'nearest' });
  }
}
