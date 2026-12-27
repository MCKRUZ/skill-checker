import { ChangeDetectionStrategy, Component, computed, inject, input, signal } from '@angular/core';
import { DatePipe } from '@angular/common';
import { RouterLink } from '@angular/router';
import { Engine } from '../../core/engine';
import { SkillDetail, SkillWhere } from '../../core/models';
import { Notifier } from '../../core/notifier';
import { undoable } from '../../shared/reorg';
import { switchGroups, switchLine } from '../../shared/switches';
import { WhereEditor } from './where-editor';
import { Rest } from './where-words';

/**
 * Choose where a global or project skill is on, with Claude Code's own setting (skillOverrides): on, user-only or
 * off everywhere, or on in some projects and user-only or off in the rest. Nothing changes until the preview has been read and
 * saved, and one choice is undone as one.
 */
@Component({
  selector: 'sc-switch-panel',
  imports: [DatePipe, RouterLink, WhereEditor],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @let s = skill();
    @if (via() === 'plugin') {
      <p class="faint line">
        Claude Code switches this skill with its plugin:
        <a routerLink="/plugins">switch the plugin on the Plugins page</a>.
      </p>
    } @else if (s.switch) {
      <div class="row">
        @if (state()) {
          <span class="state">{{ state() }}</span>
        }
        <button class="btn small" (click)="open()" [disabled]="busy() || !!where()">
          Choose where it's on…
        </button>
      </div>
    }

    @if (where(); as w) {
      <sc-where-editor
        [where]="w"
        [name]="s.name"
        [projectName]="projectName()"
        [startRest]="startRest()"
        previewMethod="switch.skill.set.preview"
        applyMethod="switch.skill.set.apply"
        [params]="{ skill_id: s.id }"
        (closed)="where.set(null)"
      />
    }

    @if (groups().length) {
      <ul class="changes faint">
        @for (g of groups(); track g.id) {
          <li>
            {{ g.text }} · {{ g.at | date: 'd MMM y, HH:mm' }}
            @if (g.id === latest()?.id) {
              <button class="btn small ghost" (click)="undo(g.id)" [disabled]="busy()">Undo</button>
            }
          </li>
        }
      </ul>
    }
  `,
  styleUrl: './switch-panel.scss',
})
export class SwitchPanel {
  readonly skill = input.required<SkillDetail>();
  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);

  /** Where the skill is on now, once the panel is open; null while it is closed. */
  protected readonly where = signal<SkillWhere | null>(null);
  protected readonly busy = signal(false);

  protected readonly via = computed(() => String(this.skill().origin['via'] ?? ''));
  /** The project a project skill belongs to; '' for a global skill. */
  protected readonly project = computed(() =>
    this.skill().origin['applies'] === 'project'
      ? String(this.skill().origin['project'] ?? '')
      : '',
  );
  protected readonly projectName = computed(
    () =>
      this.project()
        .split(/[\\/]+/)
        .pop() ?? '',
  );
  protected readonly state = computed(() => switchLine(this.skill().switch, this.project()));
  protected readonly startRest = computed<Rest>(() =>
    this.skill().switch?.state === 'user' ? 'user' : 'off',
  );
  protected readonly groups = computed(() => switchGroups(this.skill().switch_changes));
  protected readonly latest = computed(() => undoable(this.groups()));

  protected async open(): Promise<void> {
    try {
      this.where.set(
        await this.engine.call<SkillWhere>('switch.skill.where', { skill_id: this.skill().id }),
      );
    } catch (e) {
      this.notify.error('Could not read where the skill is on', e);
    }
  }

  protected async undo(changeId: string): Promise<void> {
    this.busy.set(true);
    try {
      await this.engine.call('switch.undo', { change_id: changeId });
    } catch (e) {
      this.notify.error('Undo did not start', e);
    } finally {
      this.busy.set(false);
    }
  }
}
