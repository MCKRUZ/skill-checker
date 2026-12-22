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
import { DatePipe } from '@angular/common';
import { projectGroups } from '../../shared/project-groups';
import { Engine } from '../../core/engine';
import { ProjectChoice, ReorgCheck, ReorgPreview, SkillDetail } from '../../core/models';
import { Notifier } from '../../core/notifier';
import { changeSummary, undoable } from '../../shared/reorg';

type Action = 'move' | 'aside';

/**
 * Move a global skill into a project, or set its global copy aside so the projects' own copies with its name run
 * (Claude Code's off switch goes by name, so it can't do that). Nothing changes until the preview, made from the
 * folders as they are now, has been read and confirmed; every change can be undone.
 */
@Component({
  selector: 'sc-reorg-panel',
  imports: [DatePipe],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @let s = skill();
    @if (s.returned) {
      <p class="warn">
        This skill's global copy is set aside, but it is back in your skills folder, so Claude Code
        loads it again. Its installer may have put it back on an update. Set it aside again, or undo
        the set-aside to keep it.
      </p>
    }
    @if (can(); as c) {
      @if (!c.move || !c.aside) {
        <div class="row">
          @if (!c.move) {
            <button class="btn small" (click)="open('move')" [disabled]="busy()">
              Move to a project…
            </button>
          }
          @if (!c.aside) {
            <button class="btn small" (click)="open('aside')" [disabled]="busy()">
              Set the global copy aside…
            </button>
          }
        </div>
      } @else if (global()) {
        <p class="faint why">{{ c.move }}</p>
      }
    }

    @if (action(); as a) {
      <div class="card panel" role="region" [attr.aria-label]="a === 'aside' ? 'Set aside' : 'Move'">
        <h3>{{ a === 'aside' ? 'Set the global ' + s.name + ' aside' : 'Move ' + s.name + ' into a project' }}</h3>
        @if (a === 'move') {
          <div class="pick">
            <select
              [value]="project()"
              (change)="choose($any($event.target).value, mode())"
              aria-label="Project"
            >
              <option value="">Choose a project…</option>
              @for (g of groupedProjects(); track g.label) {
                <optgroup [label]="g.label">
                  @for (p of g.items; track p.path) {
                    <option [value]="p.path">{{ p.name }}</option>
                  }
                </optgroup>
              }
            </select>
            <label
              ><input
                type="radio"
                name="mode"
                [checked]="mode() === 'copy'"
                (change)="choose(project(), 'copy')"
              />
              Copy (the project gets its own copy)</label
            >
            <label
              ><input
                type="radio"
                name="mode"
                [checked]="mode() === 'link'"
                (change)="choose(project(), 'link')"
              />
              Link (one shared copy, this computer only)</label
            >
          </div>
        }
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
            {{ a === 'aside' ? 'Set it aside' : 'Move skill' }}
          </button>
          <button class="btn ghost" (click)="close()">Cancel</button>
        </div>
      </div>
    }

    @if (s.changes.length) {
      <ul class="changes faint">
        @for (c of s.changes; track c.id) {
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
      margin-top: 8px;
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
      display: flex;
      flex-wrap: wrap;
      gap: 12px;
      align-items: center;
      font-size: 13px;
    }
    .steps {
      margin: 10px 0 6px;
      padding-left: 20px;
      font-size: 13px;
      font-family: var(--mono);
      overflow-wrap: anywhere;
    }
    .note,
    .why {
      margin: 4px 0;
      font-size: 12.5px;
    }
    .bad,
    .warn {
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
export class ReorgPanel {
  readonly skill = input.required<SkillDetail>();
  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);

  protected readonly action = signal<Action | null>(null);
  protected readonly project = signal('');
  protected readonly mode = signal<'copy' | 'link'>('copy');
  protected readonly preview = signal<ReorgPreview | null>(null);
  protected readonly projects = signal<readonly ProjectChoice[]>([]);
  protected readonly groupedProjects = computed(() => projectGroups(this.projects()));
  protected readonly busy = signal(false);
  /** Why each change can't be made for this skill now ('' when it can); null until the engine answers. */
  protected readonly can = signal<ReorgCheck | null>(null);
  /** A skill from the personal skills folder, whose reasons are worth showing. */
  protected readonly global = computed(() => {
    const o = this.skill().origin;
    return ['global', 'aside'].includes(String(o['applies'])) && !['plugin', 'claude_ai'].includes(String(o['via']));
  });
  protected readonly latest = computed(() => undoable(this.skill().changes));
  protected readonly summary = changeSummary;
  private asked = 0;

  constructor() {
    // Ask the engine what can be changed each time the skill changes (after a move, a set-aside or an undo).
    effect(() => {
      const s = this.skill();
      untracked(() => void this.check(s.id));
    });
  }

  private async check(skillId: string): Promise<void> {
    const ask = ++this.asked;
    try {
      const can = await this.engine.call<ReorgCheck>('reorg.check', { skill_id: skillId });
      if (ask === this.asked) this.can.set(can);
    } catch (e) {
      this.notify.error('Could not check this skill', e);
    }
  }

  protected async open(action: Action): Promise<void> {
    this.action.set(action);
    this.preview.set(null);
    if (action === 'aside') {
      await this.load();
      return;
    }
    if (!this.projects().length) {
      try {
        this.projects.set(await this.engine.call<ProjectChoice[]>('reorg.projects'));
      } catch (e) {
        this.notify.error('Could not list your projects', e);
      }
    }
    if (this.project()) await this.load();
  }

  protected async choose(project: string, mode: 'copy' | 'link'): Promise<void> {
    this.project.set(project);
    this.mode.set(mode);
    this.preview.set(null);
    if (project) await this.load();
  }

  private async load(): Promise<void> {
    try {
      this.preview.set(await this.engine.call<ReorgPreview>('reorg.preview', this.params()));
    } catch (e) {
      this.notify.error('Could not prepare the preview', e);
    }
  }

  private params(): Record<string, unknown> {
    const move = this.action() === 'move';
    return {
      skill_id: this.skill().id,
      action: this.action(),
      ...(move ? { project: this.project(), mode: this.mode() } : {}),
    };
  }

  protected async confirm(): Promise<void> {
    await this.run('reorg.apply', this.params(), 'That did not start');
    this.close();
  }

  protected async undo(changeId: string): Promise<void> {
    await this.run('reorg.undo', { change_id: changeId }, 'Undo did not start');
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
    this.action.set(null);
    this.preview.set(null);
  }
}
