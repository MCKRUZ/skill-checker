import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  ElementRef,
  Injector,
  afterNextRender,
  computed,
  inject,
  signal,
  viewChild,
} from '@angular/core';
import { NgTemplateOutlet } from '@angular/common';
import { DataGrid } from '../../shared/data-grid/data-grid';
import { GridCell, GridTip } from '../../shared/data-grid/grid-templates';
import { Engine } from '../../core/engine';
import { EngineEvent, JobView } from '../../core/models';
import { Notifier } from '../../core/notifier';
import { ServerChange, ServerTest, ServerTestConfirm, ServersList } from '../../core/server-models';
import { ProjectDetail } from './project-detail';
import { ProjectRow, costText, projectColumns, projectEntries, projectRows } from './project-view';
import { RunConfirmDialog } from './run-confirm-dialog';
import { ServerAsk, ServerDetail, TestAsk } from './server-detail';
import {
  STATUS_GROUPERS,
  ServerGroup,
  ServerRow,
  groupServers,
  serverColumns,
  serverRow,
} from './server-groups';
import {
  AttentionItem,
  batchSummary,
  problems,
  reviewCount,
  sortServers,
  testWords,
  tokenText,
} from './server-words';
import { SwitchDialog } from './switch-dialog';
import { LeaveAsk } from './waiting-choices';

/** What a finished switch or undo job carries. */
type FinishedJob = Pick<JobView, 'id' | 'title' | 'status' | 'error'> & {
  readonly subject?: string;
  readonly result?: unknown;
};

type JobKind = 'switch' | 'undo' | 'probe';

/** One row per server, the same rows under status headings, or one row per project. */
type View = 'server' | 'status' | 'project';

/**
 * Every MCP server Claude Code can start: what needs attention, one row per server (all its copies together),
 * and everything about the chosen copy on the right, with switches per project or everywhere (preview first,
 * then Undo).
 */
@Component({
  selector: 'sc-servers-page',
  imports: [
    NgTemplateOutlet,
    DataGrid,
    GridCell,
    GridTip,
    ProjectDetail,
    ServerDetail,
    SwitchDialog,
    RunConfirmDialog,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './servers-page.html',
  styleUrl: './servers-page.scss',
})
export class ServersPage {
  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);
  private readonly injector = inject(Injector);
  private readonly host = inject<ElementRef<HTMLElement>>(ElementRef);
  private readonly dialog = viewChild.required(SwitchDialog);
  private readonly runConfirm = viewChild.required(RunConfirmDialog);

  protected readonly list = signal<ServersList | null>(null);
  protected readonly text = signal('');
  /** The chosen row: a server name. */
  protected readonly chosen = signal('');
  /** The chosen copy of that server, by key. */
  protected readonly chosenCopy = signal('');
  /** The last switch that went through, for the Undo bar. */
  protected readonly lastSwitch = signal<{ text: string; changeId: string } | null>(null);
  /** Switches and undos started here and not finished yet, by job id. */
  private readonly running = signal<ReadonlyMap<string, { kind: JobKind; key: string }>>(new Map());
  /** A switch or undo is running; connection tests don't hold switching back. */
  protected readonly busy = computed(() =>
    [...this.running().values()].some((j) => j.kind !== 'probe'),
  );
  /** Keys of servers whose test was asked for and the engine hasn't answered yet. */
  private readonly asking = signal<ReadonlySet<string>>(new Set());
  /** Keys of servers whose connection test is running, or about to. */
  protected readonly testing = computed(
    () =>
      new Set([
        ...this.asking(),
        ...[...this.running().values()].filter((j) => j.kind === 'probe').map((j) => j.key),
      ]),
  );
  protected readonly view = signal<View>('server');
  /** The chosen row in the project view: a project path. */
  protected readonly chosenProject = signal('');
  /** Jobs that finished before their start call replied, so the reply can still be settled. */
  private recent = new Map<string, FinishedJob>();

  /** The rows' keys in the order each table shows them, so the first can be opened. */
  protected readonly serverOrder = signal<readonly string[]>([]);
  protected readonly projectOrder = signal<readonly string[]>([]);

  protected readonly costText = costText;
  protected readonly serverColumns = serverColumns();
  protected readonly projectColumns = projectColumns();
  protected readonly nameOf = (r: ServerRow) => r.group.name;
  protected readonly pathOf = (p: ProjectRow) => p.path;
  /** By status heads the rows Needs you, Running and Not running; By server lists them as they come. */
  protected readonly serverGroupers = computed(() =>
    this.view() === 'status' ? STATUS_GROUPERS : [],
  );

  protected readonly names = computed(
    () => new Map((this.list()?.projects ?? []).map((p) => [p.path, p.name])),
  );
  protected readonly everywhere = computed(() => this.list()?.everywhere ?? 'everywhere');
  private readonly groups = computed(() => groupServers(this.list()?.servers ?? []));
  /** Servers whose name matches the search, most urgent first: the table keeps this order until a column is sorted. */
  protected readonly shown = computed(() => {
    const q = this.text().trim().toLowerCase();
    return q ? this.groups().filter((g) => g.name.toLowerCase().includes(q)) : this.groups();
  });
  protected readonly rows = computed(() => this.shown().map((g) => serverRow(g, this.names())));
  /** The chosen server while the table shows it; otherwise the first one shown. */
  protected readonly selected = computed(() => {
    const order = this.serverOrder();
    const name = order.includes(this.chosen()) ? this.chosen() : (order[0] ?? null);
    return this.shown().find((g) => g.name === name) ?? null;
  });
  /** The copy shown on the right; the row's first copy when the chosen one is gone (switched away, say). */
  protected readonly selectedCopy = computed(() => {
    const g = this.selected();
    return g ? (g.copies.find((c) => c.key === this.chosenCopy()) ?? g.copies[0]) : null;
  });
  protected readonly attention = computed(() => problems(sortServers(this.list()?.servers ?? [])));
  protected readonly reviews = computed(() => reviewCount(this.list()?.servers ?? []));
  protected readonly totals = computed(() => {
    const all = this.groups();
    const on = all.filter((g) => g.copies.some((c) => Object.values(c.states).includes('on')));
    return { all: all.length, projects: this.list()?.projects.length ?? 0, on: on.length };
  });

  private readonly projects = computed(() =>
    projectRows(
      this.groups(),
      this.list()?.servers ?? [],
      this.list()?.projects ?? [],
      this.names(),
    ),
  );
  protected readonly shownProjects = computed(() => {
    const q = this.text().trim().toLowerCase();
    return q ? this.projects().filter((p) => p.name.toLowerCase().includes(q)) : this.projects();
  });
  /** The chosen project while the table shows it; otherwise the first one shown. */
  protected readonly selectedProject = computed(() => {
    const order = this.projectOrder();
    const path = order.includes(this.chosenProject()) ? this.chosenProject() : (order[0] ?? null);
    return this.shownProjects().find((p) => p.path === path) ?? null;
  });
  protected readonly projectServers = computed(() => {
    const p = this.selectedProject();
    return p ? projectEntries(this.groups(), p.path) : [];
  });

  constructor() {
    const off = this.engine.on((e) => this.onEvent(e));
    inject(DestroyRef).onDestroy(off);
    void this.load();
  }

  private async load(): Promise<void> {
    try {
      this.list.set(await this.engine.call<ServersList>('servers.list'));
    } catch (e) {
      this.notify.error('Could not list your MCP servers', e);
    }
  }

  private onEvent(e: EngineEvent): void {
    if (e.event === 'servers.changed') {
      void this.load();
    } else if (e.event === 'job.finished') {
      const job = e.data as unknown as FinishedJob;
      const id = String(e.data['job'] ?? job.id ?? '');
      if (this.running().has(id)) this.settle(id, job);
      else this.recent = new Map([...this.recent, [id, job] as const].slice(-20));
    }
  }

  /** A connection test of any copy on this row is running. */
  protected rowTesting(g: ServerGroup): boolean {
    const t = this.testing();
    return g.copies.some((c) => t.has(c.key));
  }

  protected choose(name: string): void {
    this.chosen.set(name);
  }

  protected chooseProject(path: string): void {
    this.chosenProject.set(path);
  }

  /** Switch views; a search for servers is kept, but project names are another kind of name, so it starts empty. */
  protected setView(view: View): void {
    if (view === this.view()) return;
    if ((view === 'project') !== (this.view() === 'project')) this.text.set('');
    this.view.set(view);
  }

  /** An attention item: show its server's row, clearing a search that hides it. */
  protected goTo(item: AttentionItem): void {
    if (this.view() === 'project') this.view.set('server');
    if (!this.shown().some((g) => g.name === item.name)) this.text.set('');
    this.chosen.set(item.name);
    this.chosenCopy.set(item.key);
    afterNextRender(() => this.focusRow(), { injector: this.injector });
  }

  /** Focus the selected row's button, e.g. when the button that opened the dialog is gone. */
  protected focusRow(): void {
    const at = this.view() !== 'project' ? this.selected()?.name : this.selectedProject()?.path;
    if (at === undefined) return;
    const row = this.host.nativeElement.querySelector<HTMLElement>(
      `sc-data-grid [data-ref="${CSS.escape(at)}"]`,
    );
    row?.focus();
    row?.scrollIntoView({ block: 'nearest' });
  }

  /** The Needs you column's Choose button: the row's decisions, ready for the keyboard. */
  protected goToChoices(name: string): void {
    this.chosen.set(name);
    afterNextRender(
      () => {
        const title = this.host.nativeElement.querySelector<HTMLElement>('#choices-title');
        title?.focus();
        title?.scrollIntoView({ block: 'nearest' });
      },
      { injector: this.injector },
    );
  }

  /** Stop asking about a project's copy, or ask again; nothing Claude Code reads changes. */
  protected async leave(a: LeaveAsk): Promise<void> {
    try {
      await this.engine.call('servers.leave', { key: a.server.key, left: a.left });
      await this.load();
    } catch (e) {
      this.notify.error(`Could not save your choice for ${a.server.name}`, e);
    }
  }

  protected ask(a: ServerAsk): void {
    if (this.busy()) return;
    // Pin the selection, so a re-sort after the switch keeps this copy in the detail pane.
    this.chosen.set(a.server.name);
    this.chosenCopy.set(a.server.key);
    this.dialog().open(a);
  }

  /** A switch the dialog started, an undo or a test: settle it now if it already ended, else wait for its event. */
  protected track(job: JobView, kind: JobKind = 'switch'): void {
    if (kind !== 'probe') this.lastSwitch.set(null);
    const early = this.recent.get(job.id);
    this.running.update((r) => new Map([...r, [job.id, { kind, key: job.subject }]]));
    if (job.status !== 'running') this.settle(job.id, job as FinishedJob);
    else if (early) this.settle(job.id, early);
  }

  protected async undo(changeId: string): Promise<void> {
    if (this.busy()) return;
    this.lastSwitch.set(null);
    try {
      const job = await this.engine.call<JobView>('switch.undo', { change_id: changeId });
      this.track(job, 'undo');
    } catch (e) {
      this.notify.error('Undo did not start', e);
    }
  }

  /** Test a server's connection; a project's unapproved server asks first. */
  protected async test(a: TestAsk, confirmed = false): Promise<void> {
    const key = a.server.key;
    if (this.testing().has(key)) return;
    this.asking.update((k) => new Set([...k, key]));
    try {
      // Before the model list has loaded the menu has no choice yet, and the engine then uses the setting.
      const model = a.model ? { model: a.model } : {};
      const params = confirmed ? { key, ...model, confirmed } : { key, ...model };
      const reply = await this.engine.call<JobView | ServerTestConfirm>('servers.test', params);
      if ('needs_confirm' in reply) this.runConfirm().open(a, reply);
      else this.track(reply, 'probe');
    } catch (e) {
      this.notify.error(`Could not test ${a.server.name}`, e);
    } finally {
      this.asking.update((k) => new Set([...k].filter((x) => x !== key)));
    }
  }

  private settle(id: string, job: FinishedJob): void {
    const run = this.running().get(id);
    this.running.update((r) => new Map([...r].filter(([x]) => x !== id)));
    this.recent.delete(id);
    if (job.status !== 'done') {
      this.notify.error(`${job.title} did not finish`, job.error || job.status);
    } else if (run?.kind === 'probe') {
      this.tested(run.key, job.result as ServerTest | null);
    } else {
      this.switched(job.title, run?.kind === 'switch' ? job.result : null);
    }
  }

  private tested(key: string, result: ServerTest | null): void {
    const name = this.list()?.servers.find((s) => s.key === key)?.name ?? key;
    if (!result) this.notify.good(`Tested ${name}`);
    else if (result.status === 'ok') {
      this.notify.good(
        `${name} works`,
        `${result.tools.length} ${result.tools.length === 1 ? 'tool' : 'tools'}, ${tokenText(result.loaded)} at start`,
      );
    } else this.notify.error(`${name}: ${testWords[result.status]}`, result.error);
  }

  private switched(title: string, result: unknown): void {
    const changes = (result as { changes?: readonly ServerChange[] } | null)?.changes ?? [];
    const [batch] = batchSummary(changes, this.names());
    this.notify.good(title, batch?.text ?? '');
    if (batch) {
      this.lastSwitch.set({ text: `${changes[0].name}: ${batch.text}`, changeId: batch.changeId });
    }
  }
}
