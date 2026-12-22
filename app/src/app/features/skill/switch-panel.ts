import { ChangeDetectionStrategy, Component, computed, inject, input, signal } from '@angular/core';
import { DatePipe } from '@angular/common';
import { RouterLink } from '@angular/router';
import { Engine } from '../../core/engine';
import { ProjectChoice, ReorgPreview, SkillDetail, SkillWhere } from '../../core/models';
import { Notifier } from '../../core/notifier';
import { undoable } from '../../shared/reorg';
import { projectGroups } from '../../shared/project-groups';
import { switchGroups, switchLine } from '../../shared/switches';
import { MODES, WhereMode, choiceOf, matching, modeOf, picks, sameChoice } from './where-words';

/**
 * Choose where a global or project skill is on, with Claude Code's own setting (skillOverrides): on or off
 * everywhere, the other way round in the projects ticked. Nothing changes until the preview has been read and
 * saved, and one choice is undone as one.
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

    @if (where()) {
      <div class="card panel" role="region" aria-label="Where it's on">
        <h3>Where is {{ s.name }} on?</h3>
        <div class="modes" role="radiogroup" aria-label="Where">
          @for (m of modes(); track m.mode) {
            <label>
              <input
                type="radio"
                name="where"
                [checked]="mode() === m.mode"
                (change)="pick(m.mode)"
              />
              {{ m.label }}
            </label>
          }
        </div>
        @if (picking()) {
          <input
            type="search"
            class="find"
            placeholder="Find a project by name or folder"
            aria-label="Find a project"
            [value]="find()"
            (input)="find.set($any($event.target).value)"
          />
          <ul class="projects" aria-label="Projects">
            @for (g of shownGroups(); track g.label) {
              @if (shownGroups().length > 1) {
                <li class="group">{{ g.label }}</li>
              }
              @for (p of g.items; track p.path) {
              <li>
                <label [title]="p.path">
                  <input
                    type="checkbox"
                    [checked]="ticked().has(p.path)"
                    (change)="tick(p.path, $any($event.target).checked)"
                  />
                  <span class="name">{{ p.name }}</span>
                  <span class="parent">{{ p.parent }}</span>
                </label>
              </li>
              }
            } @empty {
              <li class="faint none">No project matches.</li>
            }
          </ul>
          <p class="faint count">
            {{ ticked().size }} ticked
            @if (ticked().size && find()) {
              · some may be hidden by the search
            }
          </p>
        }
        @if (unchanged()) {
          <p class="note faint">This is how it is now. Pick where it should be on instead.</p>
        } @else if (preview(); as p) {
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
          <button class="btn primary" [disabled]="!preview()?.allowed || busy()" (click)="save()">
            Save
          </button>
          <button class="btn ghost" (click)="close()">Cancel</button>
        </div>
      </div>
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
    .modes {
      display: grid;
      gap: 4px;
      font-size: 13px;
    }
    .modes label,
    .projects label {
      display: flex;
      gap: 8px;
      align-items: center;
      cursor: pointer;
    }
    .find {
      margin-top: 10px;
      width: 100%;
      max-width: 420px;
    }
    .projects {
      list-style: none;
      margin: 6px 0 0;
      padding: 4px 0;
      max-height: 260px;
      overflow-y: auto;
      border: 1px solid var(--grid);
      border-radius: var(--radius-sm);
      font-size: 13px;
    }
    .projects li {
      padding: 2px 10px;
    }
    .projects li:hover {
      background: var(--hover);
    }
    .projects .parent {
      margin-left: auto;
      color: var(--ink-3);
      font-size: 12px;
      overflow-wrap: anywhere;
      text-align: right;
    }
    .projects .group {
      padding: 8px 10px 2px;
      font-size: 11.5px;
      font-weight: 600;
      color: var(--ink-3);
      text-transform: uppercase;
      letter-spacing: 0.04em;
    }
    .projects .group:hover {
      background: none;
    }
    .none {
      padding: 6px 10px;
    }
    .count {
      margin: 4px 0 0;
      font-size: 12.5px;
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

  /** Where the skill is on now, once the panel is open; null while it is closed. */
  protected readonly where = signal<SkillWhere | null>(null);
  protected readonly mode = signal<WhereMode>('everywhere');
  /** The ticks of each mode that uses them: "except" ticks mean off there, "only" ticks mean on there. */
  private readonly ticks = signal<Readonly<Record<'except' | 'only', ReadonlySet<string>>>>({
    except: new Set(),
    only: new Set(),
  });
  protected readonly find = signal('');
  protected readonly preview = signal<ReorgPreview | null>(null);
  protected readonly busy = signal(false);
  private asked = 0;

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
  protected readonly modes = computed(() =>
    this.project()
      ? [
          { mode: 'everywhere' as const, label: `On in ${this.projectName()}` },
          { mode: 'nowhere' as const, label: `Off in ${this.projectName()}` },
        ]
      : MODES,
  );
  protected readonly picking = computed(() => !this.project() && picks(this.mode()));
  protected readonly ticked = computed<ReadonlySet<string>>(() => {
    const m = this.mode();
    return m === 'except' || m === 'only' ? this.ticks()[m] : new Set();
  });
  protected readonly shown = computed<readonly ProjectChoice[]>(() =>
    matching(this.where()?.projects ?? [], this.find()),
  );
  /** The choice is where the skill is on already: nothing to preview or save. */
  protected readonly unchanged = computed(() => {
    const where = this.where();
    return !!where && sameChoice(where, choiceOf(this.mode(), this.ticked()));
  });
  protected readonly shownGroups = computed(() => projectGroups(this.shown()));
  protected readonly groups = computed(() => switchGroups(this.skill().switch_changes));
  protected readonly latest = computed(() => undoable(this.groups()));

  protected async open(): Promise<void> {
    let where: SkillWhere;
    try {
      where = await this.engine.call<SkillWhere>('switch.skill.where', {
        skill_id: this.skill().id,
      });
    } catch (e) {
      this.notify.error('Could not read where the skill is on', e);
      return;
    }
    const mode = modeOf(where);
    const now = new Set(where.except_in);
    this.ticks.set({
      except: mode === 'except' ? now : new Set(),
      only: mode === 'only' ? now : new Set(),
    });
    this.mode.set(mode);
    this.find.set('');
    this.preview.set(null);
    this.where.set(where);
    await this.load();
  }

  protected async pick(mode: WhereMode): Promise<void> {
    this.mode.set(mode);
    await this.load();
  }

  protected async tick(path: string, on: boolean): Promise<void> {
    const m = this.mode();
    if (m !== 'except' && m !== 'only') return;
    const next = new Set(this.ticks()[m]);
    if (on) next.add(path);
    else next.delete(path);
    this.ticks.update((t) => ({ ...t, [m]: next }));
    await this.load();
  }

  private params(): Record<string, unknown> {
    return { skill_id: this.skill().id, ...choiceOf(this.mode(), this.ticked()) };
  }

  /** The preview of the choice as it stands; an answer to an older choice is dropped. */
  private async load(): Promise<void> {
    const n = ++this.asked;
    this.preview.set(null);
    if (this.unchanged()) return;
    try {
      const p = await this.engine.call<ReorgPreview>('switch.skill.set.preview', this.params());
      if (n === this.asked) this.preview.set(p);
    } catch (e) {
      this.notify.error('Could not prepare the preview', e);
    }
  }

  protected async save(): Promise<void> {
    if (await this.run('switch.skill.set.apply', this.params(), 'That did not start')) this.close();
  }

  protected async undo(changeId: string): Promise<void> {
    await this.run('switch.undo', { change_id: changeId }, 'Undo did not start');
  }

  private async run(method: string, params: object, failed: string): Promise<boolean> {
    this.busy.set(true);
    try {
      await this.engine.call(method, params);
      return true;
    } catch (e) {
      this.notify.error(failed, e);
      return false;
    } finally {
      this.busy.set(false);
    }
  }

  protected close(): void {
    this.asked++;
    this.where.set(null);
    this.preview.set(null);
  }
}
