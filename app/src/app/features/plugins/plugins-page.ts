import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  signal,
} from '@angular/core';
import { DatePipe } from '@angular/common';
import { RouterLink } from '@angular/router';
import { Engine } from '../../core/engine';
import { PluginInfo, ProjectChoice, ReorgPreview } from '../../core/models';
import { Notifier } from '../../core/notifier';
import { SkillsStore } from '../../core/skills.store';
import { folderName } from '../../shared/origin-tags';
import { undoable } from '../../shared/reorg';
import { switchSummary } from '../../shared/switches';

type Turn = 'off' | 'on';
const EVERYWHERE = 'everywhere';

interface Opened {
  readonly id: string;
  readonly turn: Turn;
}

/**
 * Every plugin Claude Code has installed, switched on or off with Claude Code's own command, everywhere or in one
 * project. Nothing changes until the preview has been read and confirmed; every change can be undone.
 */
@Component({
  selector: 'sc-plugins-page',
  imports: [DatePipe, RouterLink],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './plugins-page.html',
  styleUrl: './plugins-page.scss',
})
export class PluginsPage {
  private readonly engine = inject(Engine);
  private readonly store = inject(SkillsStore);
  private readonly notify = inject(Notifier);

  protected readonly everywhere = EVERYWHERE;
  protected readonly plugins = signal<readonly PluginInfo[] | null>(null);
  protected readonly projects = signal<readonly ProjectChoice[]>([]);
  protected readonly text = signal('');
  protected readonly opened = signal<Opened | null>(null);
  protected readonly scope = signal(EVERYWHERE);
  protected readonly preview = signal<ReorgPreview | null>(null);
  protected readonly busy = signal(false);
  protected readonly folder = folderName;
  protected readonly summary = switchSummary;

  protected readonly shown = computed(() => {
    const q = this.text().trim().toLowerCase();
    const all = this.plugins() ?? [];
    return q
      ? all.filter((p) => [p.id, ...p.skill_names].join(' ').toLowerCase().includes(q))
      : all;
  });
  protected readonly counts = computed(() => {
    const all = this.plugins() ?? [];
    return { on: all.filter((p) => p.on).length, off: all.filter((p) => !p.on).length };
  });

  constructor() {
    // A switch or an undo finishes as a job, which the skills store counts as a change.
    effect(() => {
      this.store.changed();
      void this.load();
    });
  }

  private async load(): Promise<void> {
    try {
      this.plugins.set(await this.engine.call<PluginInfo[]>('plugins.list'));
    } catch (e) {
      this.notify.error('Could not list your plugins', e);
    }
  }

  /** The board row of one of the plugin's skills, or '' when it isn't on the board. */
  protected rowFor(p: PluginInfo, name: string): string {
    return p.skills.find((s) => s.name === name)?.id ?? '';
  }

  protected latest(p: PluginInfo): string {
    return undoable(p.changes)?.id ?? '';
  }

  protected async open(p: PluginInfo, turn: Turn): Promise<void> {
    this.opened.set({ id: p.id, turn });
    this.preview.set(null);
    this.scope.set(p.project || EVERYWHERE);
    if (!p.project && !this.projects().length) {
      try {
        this.projects.set(await this.engine.call<ProjectChoice[]>('reorg.projects'));
      } catch (e) {
        this.notify.error('Could not list your projects', e);
      }
    }
    await this.loadPreview();
  }

  protected async choose(scope: string): Promise<void> {
    this.scope.set(scope);
    this.preview.set(null);
    await this.loadPreview();
  }

  private params(): Record<string, unknown> {
    const o = this.opened();
    return { plugin_id: o?.id, turn: o?.turn, scope: this.scope() };
  }

  private async loadPreview(): Promise<void> {
    try {
      this.preview.set(
        await this.engine.call<ReorgPreview>('switch.plugin.preview', this.params()),
      );
    } catch (e) {
      this.notify.error('Could not prepare the preview', e);
    }
  }

  protected async confirm(): Promise<void> {
    await this.run('switch.plugin.apply', this.params(), 'That did not start');
    this.close();
  }

  protected async undo(changeId: string): Promise<void> {
    await this.run('switch.undo', { change_id: changeId }, 'Undo did not start');
  }

  private async run(method: string, params: object, failed: string): Promise<void> {
    this.busy.set(true);
    try {
      await this.engine.call(method, params);
    } catch (e) {
      this.notify.error(failed, e);
    } finally {
      this.busy.set(false);
    }
  }

  protected close(): void {
    this.opened.set(null);
    this.preview.set(null);
  }
}
