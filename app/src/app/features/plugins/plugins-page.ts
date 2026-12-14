import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  signal,
} from '@angular/core';
import { DecimalPipe } from '@angular/common';
import { Engine } from '../../core/engine';
import { SkillSummary } from '../../core/models';
import { Notifier } from '../../core/notifier';
import { PluginInfo } from '../../core/plugin-models';
import { SkillsStore } from '../../core/skills.store';
import { PluginDetail } from './plugin-detail';
import {
  PluginShow,
  PluginSort,
  PluginUsage,
  SHOW_LABEL,
  SORT_LABEL,
  matchesText,
  partsLine,
  pluginUsage,
  scopeLine,
  scopeTag,
  shows,
  sortPlugins,
} from './plugin-words';

/**
 * Every plugin Claude Code has installed: a list to pick from on the left, everything about the chosen one on the
 * right (what it is, what it adds, how much its skills run, and its on/off switch with Undo).
 */
@Component({
  selector: 'sc-plugins-page',
  imports: [DecimalPipe, PluginDetail],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './plugins-page.html',
  styleUrl: './plugins-page.scss',
})
export class PluginsPage {
  private readonly engine = inject(Engine);
  private readonly store = inject(SkillsStore);
  private readonly notify = inject(Notifier);

  protected readonly plugins = signal<readonly PluginInfo[] | null>(null);
  protected readonly text = signal('');
  protected readonly show = signal<PluginShow>('');
  protected readonly sort = signal<PluginSort>('name');
  protected readonly chosen = signal('');
  protected readonly showLabels = Object.entries(SHOW_LABEL) as [PluginShow, string][];
  protected readonly sortLabels = Object.entries(SORT_LABEL) as [PluginSort, string][];
  protected readonly parts = partsLine;
  protected readonly scopeTag = scopeTag;
  protected readonly scopeLine = scopeLine;

  /** The board's skills by id, for runs and check results. */
  protected readonly byId = computed(
    () => new Map<string, SkillSummary>(this.store.skills().map((s) => [s.id, s])),
  );
  private readonly usages = computed(() => {
    const byId = this.byId();
    return new Map((this.plugins() ?? []).map((p) => [p.id, pluginUsage(p, byId)]));
  });
  protected readonly shown = computed(() => {
    const u = this.usageOf;
    const list = (this.plugins() ?? []).filter(
      (p) => matchesText(p, this.text()) && shows(p, this.show(), u(p)),
    );
    return sortPlugins(list, this.sort(), u);
  });
  protected readonly selected = computed(
    () => this.shown().find((p) => p.id === this.chosen()) ?? this.shown()[0] ?? null,
  );
  protected readonly totals = computed(() => {
    const all = this.plugins() ?? [];
    const on = all.filter((p) => p.on);
    return {
      all: all.length,
      on: on.length,
      off: all.length - on.length,
      tokens: on.reduce((n, p) => n + p.details.context_tokens, 0),
    };
  });

  constructor() {
    // A switch or an undo finishes as a job, which the skills store counts as a change.
    effect(() => {
      this.store.changed();
      void this.load();
    });
  }

  protected readonly usageOf = (p: PluginInfo): PluginUsage =>
    this.usages().get(p.id) ?? { uses: 0, uses30: 0, last: '', flagged: 0 };

  private async load(): Promise<void> {
    try {
      this.plugins.set(await this.engine.call<PluginInfo[]>('plugins.list'));
    } catch (e) {
      this.notify.error('Could not list your plugins', e);
    }
  }

  protected choose(id: string): void {
    this.chosen.set(id);
  }

  /** Up and down move through the list, as in a mail client. */
  protected step(event: KeyboardEvent): void {
    const by = event.key === 'ArrowDown' ? 1 : event.key === 'ArrowUp' ? -1 : 0;
    if (!by) return;
    event.preventDefault();
    const list = this.shown();
    const at = list.findIndex((p) => p.id === this.selected()?.id);
    const next = list[Math.min(list.length - 1, Math.max(0, at + by))];
    if (!next) return;
    this.chosen.set(next.id);
    const row = (event.currentTarget as HTMLElement).querySelector<HTMLElement>(
      `[data-id="${CSS.escape(next.id)}"]`,
    );
    row?.focus();
    row?.scrollIntoView({ block: 'nearest' });
  }
}
