import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  input,
  signal,
  untracked,
} from '@angular/core';
import { DatePipe, DecimalPipe } from '@angular/common';
import { RouterLink } from '@angular/router';
import { Engine } from '../../core/engine';
import { ProjectChoice, ReorgPreview, SkillSummary } from '../../core/models';
import { Notifier } from '../../core/notifier';
import { PluginInfo } from '../../core/plugin-models';
import { ExternalLink } from '../../shared/external-link';
import { AgoPipe } from '../../shared/format';
import { undoable } from '../../shared/reorg';
import { switchSummary } from '../../shared/switches';
import { projectGroups } from '../../shared/project-groups';
import { VerdictBadge } from '../../shared/verdict-badge';
import {
  PluginUsage,
  hookLine,
  hookTools,
  idle,
  scopeLine,
  scopeTag,
  stateLine,
  webLink,
} from './plugin-words';

type Turn = 'off' | 'on';
const EVERYWHERE = 'everywhere';

/** Everything about one plugin, and its on/off switch: preview first, confirm, then Undo. */
@Component({
  selector: 'sc-plugin-detail',
  imports: [DatePipe, DecimalPipe, RouterLink, AgoPipe, VerdictBadge, ExternalLink],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './plugin-detail.html',
  styleUrl: './plugin-detail.scss',
})
export class PluginDetail {
  readonly plugin = input.required<PluginInfo>();
  readonly usage = input.required<PluginUsage>();
  readonly skillsById = input.required<ReadonlyMap<string, SkillSummary>>();
  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);

  protected readonly everywhere = EVERYWHERE;
  protected readonly turn = signal<Turn | null>(null);
  protected readonly scope = signal(EVERYWHERE);
  protected readonly preview = signal<ReorgPreview | null>(null);
  protected readonly projects = signal<readonly ProjectChoice[]>([]);
  protected readonly groupedProjects = computed(() => projectGroups(this.projects()));
  protected readonly busy = signal(false);
  protected readonly hook = hookLine;
  protected readonly tools = hookTools;
  protected readonly summary = switchSummary;
  protected readonly link = webLink;

  private readonly pluginId = computed(() => this.plugin().id);
  protected readonly d = computed(() => this.plugin().details);
  protected readonly state = computed(() => stateLine(this.plugin()));
  protected readonly scopeTag = computed(() => scopeTag(this.plugin()));
  protected readonly scopeLine = computed(() => scopeLine(this.plugin()));
  protected readonly idle = computed(() => idle(this.plugin(), this.usage()));
  protected readonly latest = computed(() => undoable(this.plugin().changes)?.id ?? '');
  /** The plugin's skills, each with its board row when it has one. */
  protected readonly skills = computed(() => {
    const ids = new Map(this.plugin().skills.map((s) => [s.name, s.id]));
    return this.d().skills.map((s) => {
      const id = ids.get(s.name) ?? '';
      return { ...s, id, row: id ? (this.skillsById().get(id) ?? null) : null };
    });
  });
  protected readonly prefix = computed(() => this.plugin().name);
  /** Whether anything besides skills is listed, for the "Also adds" section. */
  protected readonly extras = computed(() => {
    const d = this.d();
    return !!(d.commands.length || d.agents.length || d.hooks.length || d.mod || d.servers.length);
  });

  constructor() {
    // Another plugin chosen: close the switch panel opened for the last one.
    effect(() => {
      if (this.pluginId()) untracked(() => this.close());
    });
  }

  protected async open(turn: Turn): Promise<void> {
    const p = this.plugin();
    this.turn.set(turn);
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
    return { plugin_id: this.plugin().id, turn: this.turn(), scope: this.scope() };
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
    this.turn.set(null);
    this.preview.set(null);
  }
}
