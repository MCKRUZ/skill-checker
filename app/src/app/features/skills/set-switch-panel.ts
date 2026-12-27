import { DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  input,
  signal,
} from '@angular/core';
import { Engine } from '../../core/engine';
import { Notifier } from '../../core/notifier';
import { InventorySkill, SetWhere, SkillSetInfo } from '../../core/skill-inventory-models';
import { undoable } from '../../shared/reorg';
import { WhereEditor } from '../skill/where-editor';
import { SET_USER_ONLY_HINT, setHistory, setIntro, setName, setState } from './set-words';

/**
 * Choose where a skill's whole set is on: its suite, its pack or its plugin. Skills set the same way as the set move
 * with it; one set another way keeps its own setting (a plugin's skills always move, Claude Code switches them only
 * with it). It reads the set again whenever the Skills page reads its skills, so it shows the outcome of a save.
 */
@Component({
  selector: 'sc-set-switch-panel',
  imports: [DatePipe, WhereEditor],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @let info = set();
    <div class="set" role="group" [attr.aria-label]="name()">
      <h4>{{ name() }}</h4>
      <p class="plain">{{ intro() }}</p>
      @if (where(); as w) {
        @if (moving().length > 1) {
          <p class="faint line">
            <strong>Moves together ({{ moving().length }}):</strong> {{ moving().join(', ') }}
          </p>
        }
        @if (keeping().length) {
          <p class="faint line">
            <strong>Keeps its own setting ({{ keeping().length }}):</strong>
            {{ keeping().join(', ') }}
          </p>
        }
        <div class="row">
          <span class="state">{{ state() }}</span>
          <button class="btn small" (click)="editing.set(true)" [disabled]="busy() || editing()">
            Choose where the {{ info.kind }} is on…
          </button>
        </div>
        @if (editing()) {
          <sc-where-editor
            [where]="w"
            [name]="info.title"
            [heading]="'Where is ' + name().charAt(0).toLowerCase() + name().slice(1) + ' on?'"
            [projectName]="ownProject()"
            [userOnly]="w.user_only"
            [userOnlyText]="userOnlyText"
            [startRest]="w.start_rest"
            previewMethod="switch.set.preview"
            applyMethod="switch.set.apply"
            [params]="{ ref: skill().ref }"
            (closed)="editing.set(false)"
          />
        }
        @if (groups().length) {
          <ul class="changes faint">
            @for (g of groups(); track g.id) {
              <li>
                {{ g.text }} · {{ g.at | date: 'd MMM y, HH:mm' }}
                @if (g.id === latest()?.id) {
                  <button class="btn small ghost" (click)="undo(g.id)" [disabled]="busy()">
                    Undo
                  </button>
                }
              </li>
            }
          </ul>
        }
      } @else {
        <p class="faint line">Reading where the {{ info.kind }} is on…</p>
      }
    </div>
  `,
  styleUrl: './set-switch-panel.scss',
})
export class SetSwitchPanel {
  /** A skill that belongs to a set. */
  readonly skill = input.required<InventorySkill>();
  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);

  protected readonly where = signal<SetWhere | null>(null);
  protected readonly editing = signal(false);
  protected readonly busy = signal(false);
  private asked = 0;

  protected readonly set = computed(() => this.skill().set as SkillSetInfo);
  protected readonly name = computed(() => setName(this.set()));
  protected readonly intro = computed(() => setIntro(this.set()));
  protected readonly state = computed(() => {
    const w = this.where();
    return w ? setState(w) : '';
  });
  protected readonly ownProject = computed(
    () =>
      this.where()
        ?.own_project.split(/[\\/]+/)
        .pop() ?? '',
  );
  /** The skills that move with the set, the lead first. */
  protected readonly moving = computed(() => {
    const w = this.where();
    if (!w) return [];
    const follow = w.members.filter((m) => m.follows).map((m) => m.name);
    return w.lead ? [w.lead, ...follow] : follow;
  });
  protected readonly keeping = computed(
    () =>
      this.where()
        ?.members.filter((m) => !m.follows)
        .map((m) => m.name) ?? [],
  );
  protected readonly groups = computed(() => setHistory(this.where()?.changes ?? []));
  protected readonly latest = computed(() => undoable(this.groups()));
  protected readonly userOnlyText = SET_USER_ONLY_HINT;
  private shown = '';

  constructor() {
    effect(() => {
      const ref = this.skill().ref;
      // Another skill shown: close the picker and forget the old set, so a choice is never saved for the wrong one.
      if (ref !== this.shown) {
        this.shown = ref;
        this.editing.set(false);
        this.where.set(null);
      }
      void this.load(ref);
    });
  }

  /** Read the set for the skill shown; an answer for a skill no longer shown is dropped. */
  private async load(ref: string): Promise<void> {
    const n = ++this.asked;
    try {
      const w = await this.engine.call<SetWhere>('switch.set.where', { ref });
      if (n === this.asked) this.where.set(w);
    } catch (e) {
      if (n === this.asked) this.where.set(null);
      this.notify.error('Could not read where the set is on', e);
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
