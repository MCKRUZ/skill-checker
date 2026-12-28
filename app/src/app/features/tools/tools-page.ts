import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { Engine } from '../../core/engine';
import { Settings, ToolInfo } from '../../core/models';
import { Notifier } from '../../core/notifier';
import { GridColumn } from '../../shared/data-grid/grid-model';
import { ExternalLink } from '../../shared/external-link';
import { FilterChips } from '../../shared/filters/filter-chips';
import { FilterState } from '../../shared/filters/filter-state';
import { capital } from '../../shared/format';

const KINDS: ReadonlyArray<{ readonly id: string; readonly title: string; readonly hint: string }> =
  [
    {
      id: 'security',
      title: 'Security scanners',
      hint: 'Look for malicious or dangerous behaviour.',
    },
    {
      id: 'quality',
      title: 'Quality & structure',
      hint: 'Spec compliance, triggers, token budget, content.',
    },
    {
      id: 'efficiency',
      title: 'Efficiency',
      hint: 'What a skill costs in tokens, and where to save. Never changes the verdict.',
    },
    { id: 'dedup', title: 'Duplication', hint: 'Overlap with skills you already have.' },
    {
      id: 'reputation',
      title: 'Reputation',
      hint: 'Where it comes from and what registries say about it.',
    },
    {
      id: 'live',
      title: 'Live evaluation',
      hint: 'Tries the skill out with a model.',
    },
    { id: 'maker', title: 'Makers', hint: 'Create or improve skills.' },
  ];

const OPT_IN: Record<string, string> = {
  llm: 'Needs "Use LLM analysis" in Settings',
  live: 'Needs "Run live evaluations" in Settings',
  upload: 'Needs "Allow uploads to vendors" in Settings',
};

type Tool = ToolInfo & { readonly installable?: boolean };

const stateOf = (t: Tool) => (t.skipped_by_user ? 'not used' : t.state);

const COLUMNS: readonly GridColumn<Tool>[] = [
  {
    id: 'tool',
    header: 'Tool',
    value: (t) => t.display,
    filterOn: (t) => `${t.display} ${t.description}`,
    filter: 'text',
  },
  { id: 'status', header: 'Status', value: (t) => capital(stateOf(t)), filter: 'choice' },
  {
    id: 'kind',
    header: 'What it does',
    value: (t) => KINDS.find((k) => k.id === t.kind)?.title ?? t.kind,
    filter: 'choice',
  },
  {
    id: 'source',
    header: 'Added by',
    value: (t) => (t.source === 'recipe' ? 'A recipe' : 'Built in'),
    filter: 'choice',
  },
];

@Component({
  selector: 'sc-tools-page',
  imports: [RouterLink, ExternalLink, FilterChips],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './tools-page.html',
  styleUrl: './tools-page.scss',
})
export class ToolsPage {
  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);
  protected readonly tools = signal<readonly Tool[]>([]);
  protected readonly installing = signal<ReadonlySet<string>>(new Set());
  protected readonly optIn = OPT_IN;
  protected readonly stateOf = stateOf;
  protected readonly filters = new FilterState(
    () => COLUMNS,
    () => this.tools(),
  );

  protected readonly groups = computed(() =>
    KINDS.map((k) => ({ ...k, tools: this.filters.kept().filter((t) => t.kind === k.id) })).filter(
      (g) => g.tools.length,
    ),
  );
  protected readonly readyCount = computed(
    () => this.tools().filter((t) => t.ready && !t.skipped_by_user).length,
  );

  constructor() {
    void this.load();
    this.engine.on((e) => {
      if (e.event === 'job.finished' && String(e.data['title'] ?? '').startsWith('Install ')) {
        const id = String(e.data['subject']);
        this.installing.update((s) => new Set([...s].filter((x) => x !== id)));
        if (e.data['status'] === 'done') this.notify.good(`Installed ${id}`);
        else this.notify.error(`Could not install ${id}`, e.data['error']);
        void this.load();
      }
    });
  }

  protected async load(): Promise<void> {
    this.tools.set(await this.engine.call<Tool[]>('tools.list'));
  }

  protected async install(t: Tool): Promise<void> {
    this.installing.update((s) => new Set([...s, t.id]));
    try {
      await this.engine.call('tools.install', { tool_id: t.id });
    } catch (e) {
      this.installing.update((s) => new Set([...s].filter((x) => x !== t.id)));
      this.notify.error(`Could not install ${t.display}`, e);
    }
  }

  protected async toggle(t: Tool): Promise<void> {
    const settings = await this.engine.call<Settings>('settings.get');
    const skip = t.skipped_by_user
      ? settings.skip.filter((x) => x !== t.id)
      : [...settings.skip, t.id];
    await this.engine.call('settings.update', { changes: { skip } });
    await this.load();
  }
}
