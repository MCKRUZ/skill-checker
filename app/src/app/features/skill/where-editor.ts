import {
  ChangeDetectionStrategy,
  Component,
  OnInit,
  computed,
  inject,
  input,
  output,
  signal,
} from '@angular/core';
import { Engine } from '../../core/engine';
import { ProjectChoice, ReorgPreview, SkillWhere } from '../../core/models';
import { Notifier } from '../../core/notifier';
import { projectGroups } from '../../shared/project-groups';
import {
  MODES,
  RESTS,
  Rest,
  WhereMode,
  choiceOf,
  matching,
  modeOf,
  picks,
  sameChoice,
  userOnlyHint,
} from './where-words';

/**
 * The choice of where something is on: on or off everywhere, the other way round in the projects ticked, and off
 * or user-only where it isn't on. It reads back how things are now, previews each change with the engine and saves
 * the choice; a skill and a set of skills share it, each with its own preview and save requests.
 */
@Component({
  selector: 'sc-where-editor',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="card panel" role="region" aria-label="Where it's on">
      <h3>{{ heading() || 'Where is ' + name() + ' on?' }}</h3>
      @if (where().rest === 'mixed') {
        <p class="note">
          Right now it is off in some places and user-only in others. Saving makes those places the
          same.
        </p>
      }
      <ng-content />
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
      <p class="note faint">{{ hint() }}</p>
      @if (picking()) {
        @if (userOnly()) {
          <div class="rest" role="radiogroup" aria-label="Where it isn't on">
            <span>Where it isn't on:</span>
            @for (r of rests; track r.rest) {
              <label>
                <input
                  type="radio"
                  name="rest"
                  [checked]="rest() === r.rest"
                  (change)="pickRest(r.rest)"
                />
                {{ r.label }}
              </label>
            }
          </div>
        }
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
        <button class="btn ghost" (click)="cancel()">Cancel</button>
      </div>
    </div>
  `,
  styleUrl: './where-editor.scss',
})
export class WhereEditor implements OnInit {
  /** Where it is on now, as the engine read it when the editor opened. */
  readonly where = input.required<SkillWhere>();
  /** The skill's or set's name, for the heading and the user-only hint. */
  readonly name = input.required<string>();
  readonly heading = input('');
  /** The one project it can be on in (a project's own skill or plugin); '' when it can be on anywhere. */
  readonly projectName = input('');
  /** Whether user-only is a choice; a plugin is only on or off. */
  readonly userOnly = input(true);
  /** What user-only and off mean here; '' says it for the one skill named. */
  readonly userOnlyText = input('');
  /** What it is everywhere, for a start when it is off in some places and user-only in others. */
  readonly startRest = input<Rest>('off');
  readonly previewMethod = input.required<string>();
  readonly applyMethod = input.required<string>();
  /** Says which skill or set the choice is for; the choice itself is added to it. */
  readonly params = input.required<Readonly<Record<string, unknown>>>();
  /** The choice was saved, or cancelled. */
  readonly closed = output<void>();

  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);

  protected readonly mode = signal<WhereMode>('everywhere');
  protected readonly rests = RESTS;
  /** What it is where it isn't on, in the modes with a project list. */
  protected readonly rest = signal<Rest>('off');
  /** The ticks of each mode that uses them: "except" ticks mean not on there, "only" ticks mean on there. */
  private readonly ticks = signal<Readonly<Record<'except' | 'only', ReadonlySet<string>>>>({
    except: new Set(),
    only: new Set(),
  });
  protected readonly find = signal('');
  protected readonly preview = signal<ReorgPreview | null>(null);
  protected readonly busy = signal(false);
  private asked = 0;

  protected readonly modes = computed(() => {
    const own = this.projectName();
    const all = own
      ? [
          { mode: 'everywhere' as const, label: `On in ${own}` },
          { mode: 'user' as const, label: `User-only in ${own}` },
          { mode: 'nowhere' as const, label: `Off in ${own}` },
        ]
      : MODES;
    return this.userOnly() ? all : all.filter((m) => m.mode !== 'user');
  });
  protected readonly hint = computed(() =>
    this.userOnly()
      ? this.userOnlyText() || userOnlyHint(this.name())
      : 'Claude Code has no user-only for a plugin: its skills are on or off with it.',
  );
  /** The choice as it stands, as the engine takes it. */
  private readonly choice = computed(() => choiceOf(this.mode(), this.ticked(), this.rest()));
  protected readonly picking = computed(() => !this.projectName() && picks(this.mode()));
  protected readonly ticked = computed<ReadonlySet<string>>(() => {
    const m = this.mode();
    return m === 'except' || m === 'only' ? this.ticks()[m] : new Set();
  });
  protected readonly shown = computed<readonly ProjectChoice[]>(() =>
    matching(this.where().projects, this.find()),
  );
  /** The choice is where it is on already: nothing to preview or save. */
  protected readonly unchanged = computed(() => sameChoice(this.where(), this.choice()));
  protected readonly shownGroups = computed(() => projectGroups(this.shown()));

  ngOnInit(): void {
    const where = this.where();
    // Off in some places and user-only in others: start from what it is everywhere, so Save alone keeps that.
    const rest = where.rest === 'mixed' ? this.startRest() : where.rest;
    const mode = modeOf({ ...where, rest });
    const now = new Set(where.except_in);
    this.ticks.set({
      except: mode === 'except' ? now : new Set(),
      only: mode === 'only' ? now : new Set(),
    });
    this.mode.set(mode);
    this.rest.set(rest);
    void this.load();
  }

  protected async pick(mode: WhereMode): Promise<void> {
    this.mode.set(mode);
    await this.load();
  }

  protected async pickRest(rest: Rest): Promise<void> {
    this.rest.set(rest);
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

  private request(): Record<string, unknown> {
    return { ...this.params(), ...this.choice() };
  }

  /** The preview of the choice as it stands; an answer to an older choice is dropped. */
  private async load(): Promise<void> {
    const n = ++this.asked;
    this.preview.set(null);
    if (this.unchanged()) return;
    try {
      const p = await this.engine.call<ReorgPreview>(this.previewMethod(), this.request());
      if (n === this.asked) this.preview.set(p);
    } catch (e) {
      this.notify.error('Could not prepare the preview', e);
    }
  }

  protected async save(): Promise<void> {
    this.busy.set(true);
    try {
      await this.engine.call(this.applyMethod(), this.request());
      this.cancel();
    } catch (e) {
      this.notify.error('That did not start', e);
    } finally {
      this.busy.set(false);
    }
  }

  protected cancel(): void {
    this.asked++;
    this.closed.emit();
  }
}
