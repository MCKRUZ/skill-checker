import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  input,
  output,
  signal,
} from '@angular/core';
import { ImproveState } from '../../core/models';
import { ClaudeButton } from '../../shared/claude-button';
import {
  againText,
  cannotImprove,
  cannotSwitch,
  isMarked,
  plainSummary,
  stripText,
  stripTitle,
} from '../../shared/decision-words';
import { DiffView } from './diff-view';

/** The one thing to decide about a skill: keep yours or switch, leave it alone, or have Claude improve it. */
@Component({
  selector: 'sc-decision-strip',
  imports: [ClaudeButton, DiffView],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @let i = state();
    <section class="strip" [class]="i.state" aria-label="Improving this skill">
      <div class="grow">
        <strong>{{ title() }}</strong>
        <p>{{ text() }}</p>
      </div>
      <div class="actions">
        @if (i.state === 'waiting') {
          <button
            class="btn"
            [attr.aria-expanded]="comparing()"
            (click)="comparing.set(!comparing())"
          >
            {{ comparing() ? 'Hide changes' : 'What changed' }}
          </button>
          <button
            class="btn"
            [class.primary]="!!noSwitch()"
            [disabled]="busy()"
            (click)="keep.emit()"
          >
            Keep v{{ i.yours?.number }}
          </button>
          <button
            class="btn"
            [class.primary]="!noSwitch()"
            [disabled]="busy() || !!noSwitch()"
            [title]="noSwitch()"
            (click)="comparing.set(false); install.emit()"
          >
            Install v{{ i.offered?.number }}…
          </button>
        } @else if (marked()) {
          @if (i.state === 'kept') {
            <button class="btn" [disabled]="busy()" (click)="reconsider.emit()">Reconsider</button>
          }
          <button
            class="btn"
            [disabled]="busy()"
            [attr.aria-expanded]="asking()"
            (click)="asking.set(!asking())"
          >
            Improve again…
          </button>
        } @else {
          <sc-claude-button
            feature="make"
            label="Improve"
            buttonClass="btn"
            [disabled]="busy() || !!noImprove()"
            [hint]="
              noImprove() ||
              'Hand your version and its findings to a maker; the result is re-checked'
            "
            (run)="improve.emit({ model: $event, again: false })"
          />
        }
      </div>
      @if (asking()) {
        <div class="ask" role="group" aria-label="Improve again?">
          <strong>Improve it again?</strong>
          <p>{{ again() }}</p>
          <div class="actions">
            <button class="btn primary" (click)="asking.set(false)">Don't run it</button>
            <sc-claude-button
              feature="make"
              label="Run it anyway"
              buttonClass="btn"
              [disabled]="busy()"
              (run)="asking.set(false); improve.emit({ model: $event, again: true })"
            />
          </div>
        </div>
      }
    </section>
    @if (comparing() && i.offered; as offered) {
      @if (i.summary) {
        <section class="card said">
          <h3>What Claude says it changed</h3>
          <p>{{ said() }}</p>
        </section>
      }
      <sc-diff-view [versionId]="offered.id" [baseId]="i.yours?.id ?? ''" />
    }
  `,
  styleUrl: './decision-strip.scss',
})
export class DecisionStrip {
  readonly state = input.required<ImproveState>();
  /** A job holds the skill, so nothing can be decided yet. */
  readonly busy = input(false);
  readonly improve = output<{ readonly model: string; readonly again: boolean }>();
  readonly keep = output<void>();
  readonly reconsider = output<void>();
  readonly install = output<void>();

  protected readonly asking = signal(false);
  protected readonly comparing = signal(false);
  protected readonly marked = computed(() => isMarked(this.state()));
  protected readonly title = computed(() => stripTitle(this.state()));
  protected readonly text = computed(() => stripText(this.state()));
  protected readonly said = computed(() => plainSummary(this.state().summary));
  protected readonly again = computed(() => againText(this.state()));
  protected readonly noImprove = computed(() => cannotImprove(this.state()));
  protected readonly noSwitch = computed(() => cannotSwitch(this.state()));

  /** Which question is on screen. What was open for one question doesn't stay open for the next. */
  private readonly question = computed(() => {
    const s = this.state();
    return [s.state, s.yours?.id, s.offered?.id].join('|');
  });

  constructor() {
    effect(() => {
      this.question();
      this.asking.set(false);
      this.comparing.set(false);
    });
  }
}
