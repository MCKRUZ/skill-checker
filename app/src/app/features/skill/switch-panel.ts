import { ChangeDetectionStrategy, Component, computed, inject, input, signal } from '@angular/core';
import { DatePipe } from '@angular/common';
import { RouterLink } from '@angular/router';
import { Engine } from '../../core/engine';
import { ProjectChoice, ReorgPreview, SkillDetail } from '../../core/models';
import { Notifier } from '../../core/notifier';
import { undoable } from '../../shared/reorg';
import { switchLine, switchSummary } from '../../shared/switches';

type Turn = 'off' | 'on';
const EVERYWHERE = 'everywhere';

/**
 * Switch a global or project skill off, or back on, with Claude Code's own setting (skillOverrides). Nothing
 * changes until the preview has been read and confirmed, and every change can be undone.
 */
@Component({
  selector: 'sc-switch-panel',
  imports: [DatePipe, RouterLink],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @let s = skill();
    @if (via() === 'plugin') {
      <p class="faint line">
        Claude Code switches this skill with its plugin:
        <a routerLink="/plugins">switch the plugin on the Plugins page</a>.
      </p>
    } @else if (s.switch; as info) {
      <div class="row">
        @if (state()) {
          <span class="state">{{ state() }}</span>
        }
        <button class="btn small" (click)="open('off')" [disabled]="busy()">Turn off…</button>
        @if (info.state !== 'on') {
          <button class="btn small" (click)="open('on')" [disabled]="busy()">Turn on…</button>
        }
      </div>
    }

    @if (turn(); as t) {
      <div class="card panel" role="region" [attr.aria-label]="'Turn ' + t">
        <h3>Turn {{ s.name }} {{ t }}</h3>
        <div class="pick">
          @if (project()) {
            <span>In {{ projectName() }}, this project's own setting on this computer</span>
          } @else {
            <select
              [value]="scope()"
              (change)="choose($any($event.target).value)"
              aria-label="Where"
            >
              <option [value]="everywhere">Everywhere (your own settings)</option>
              @for (p of projects(); track p.path) {
                <option [value]="p.path">In {{ p.name }} only</option>
              }
            </select>
          }
        </div>
        @if (preview(); as p) {
          @if (p.allowed) {
            <ol class="steps">
              @for (step of p.steps; track $index) {
                <li>{{ step }}</li>
              }
            </ol>
            @for (note of p.notes; track $index) {
              <p class="note faint">{{ note }}</p>
            }
          } @else {
            <p class="bad">{{ p.reason }}</p>
          }
        }
        <div class="row">
          <button
            class="btn primary"
            [disabled]="!preview()?.allowed || busy()"
            (click)="confirm()"
          >
            Turn {{ t }}
          </button>
          <button class="btn ghost" (click)="close()">Cancel</button>
        </div>
      </div>
    }

    @if (s.switch_changes.length) {
      <ul class="changes faint">
        @for (c of s.switch_changes; track c.id) {
          <li>
            {{ summary(c) }} · {{ c.at | date: 'd MMM y, HH:mm' }}
            @if (c.id === latest()?.id) {
              <button class="btn small ghost" (click)="undo(c.id)" [disabled]="busy()">Undo</button>
            }
          </li>
        }
      </ul>
    }
  `,
  styles: `
    :host {
      display: block;
    }
    .row {
      display: flex;
      gap: 8px;
      align-items: center;
      margin-top: 8px;
    }
    .state {
      font-size: 13px;
      font-weight: 600;
      color: var(--warning-ink);
    }
    .line {
      margin: 8px 0 0;
      font-size: 12.5px;
    }
    .panel {
      margin-top: 10px;
      border-left: 3px solid var(--accent);
    }
    h3 {
      margin: 0 0 8px;
      font-size: 15px;
    }
    .pick {
      font-size: 13px;
    }
    .steps {
      margin: 10px 0 6px;
      padding-left: 20px;
      font-size: 13px;
      font-family: var(--mono);
      overflow-wrap: anywhere;
    }
    .note {
      margin: 4px 0;
      font-size: 12.5px;
    }
    .bad {
      color: var(--critical-ink);
      font-weight: 500;
      font-size: 13px;
    }
    .changes {
      list-style: none;
      padding: 0;
      margin: 8px 0 0;
      font-size: 12.5px;
    }
  `,
})
export class SwitchPanel {
  readonly skill = input.required<SkillDetail>();
  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);

  protected readonly everywhere = EVERYWHERE;
  protected readonly turn = signal<Turn | null>(null);
  protected readonly scope = signal(EVERYWHERE);
  protected readonly preview = signal<ReorgPreview | null>(null);
  protected readonly projects = signal<readonly ProjectChoice[]>([]);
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
  protected readonly latest = computed(() => undoable(this.skill().switch_changes));
  protected readonly summary = switchSummary;

  protected async open(turn: Turn): Promise<void> {
    this.turn.set(turn);
    this.preview.set(null);
    if (this.project()) {
      this.scope.set(this.project());
    } else {
      this.scope.set(this.firstScope(turn));
      await this.loadProjects();
    }
    await this.load();
  }

  /** Turning on starts where the skill is off: everywhere, or its first project. */
  private firstScope(turn: Turn): string {
    const info = this.skill().switch;
    if (turn === 'on' && info?.state === 'some') {
      const name = info.off_in[0];
      return this.projects().find((p) => p.name === name)?.path ?? EVERYWHERE;
    }
    return EVERYWHERE;
  }

  private async loadProjects(): Promise<void> {
    if (this.projects().length) return;
    try {
      this.projects.set(await this.engine.call<ProjectChoice[]>('reorg.projects'));
      this.scope.set(this.firstScope(this.turn() ?? 'off'));
    } catch (e) {
      this.notify.error('Could not list your projects', e);
    }
  }

  protected async choose(scope: string): Promise<void> {
    this.scope.set(scope);
    this.preview.set(null);
    await this.load();
  }

  private params(): Record<string, unknown> {
    return { skill_id: this.skill().id, turn: this.turn(), scope: this.scope() };
  }

  private async load(): Promise<void> {
    try {
      this.preview.set(await this.engine.call<ReorgPreview>('switch.skill.preview', this.params()));
    } catch (e) {
      this.notify.error('Could not prepare the preview', e);
    }
  }

  protected async confirm(): Promise<void> {
    await this.run('switch.skill.apply', this.params(), 'That did not start');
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
