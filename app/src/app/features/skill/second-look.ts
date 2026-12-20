import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  input,
  output,
  signal,
} from '@angular/core';
import { Engine } from '../../core/engine';
import { CheckReport, Finding, FindingRef, LookAnswer } from '../../core/models';
import { Notifier } from '../../core/notifier';

const ANSWERS: Readonly<Record<LookAnswer, string>> = {
  false_alarm: 'False alarm',
  expected: 'Real, but expected',
  problem: 'Real problem',
  unsure: "Couldn't tell",
};

/** What the second look said about one finding, with the line it gave as proof, and what the owner can do about it.
 * The text is Claude's and the skill's, so it is shown through interpolation only (escaped). */
@Component({
  selector: 'sc-second-look',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (look(); as l) {
      <p>
        <strong>{{ l.title }}.</strong> {{ l.why }}
      </p>
      @if (l.quote) {
        <pre>{{ l.line }}: {{ l.quote }}</pre>
      }
      @if (!finding().checked) {
        @if (l.cleared) {
          <p class="faint">Cleared by the second look, so it doesn't count.</p>
          <button class="btn small" [disabled]="busy()" (click)="overrule(true)">
            Count it anyway
          </button>
        } @else {
          @if (l.held) {
            <p class="faint">Still counts: {{ l.held }}</p>
          }
          @if (l.held_by === 'you') {
            <button class="btn small" [disabled]="busy()" (click)="overrule(false)">
              Let the second look decide
            </button>
          } @else if (l.answer === 'false_alarm' || l.answer === 'expected') {
            <button class="btn small" [disabled]="busy()" (click)="agree()">
              {{ l.answer === 'expected' ? "I'm fine with this" : 'I agree' }}, don't count it
            </button>
          }
        }
      }
    }
  `,
  styles: `
    :host {
      display: block;
    }
    p {
      margin: 4px 0;
    }
    pre {
      margin: 6px 0;
      padding: 8px;
      border-radius: 4px;
      background: var(--hover);
      font-family: var(--mono);
      font-size: 12px;
      white-space: pre-wrap;
      word-break: break-word;
    }
  `,
})
export class SecondLook {
  readonly checkId = input.required<string>();
  readonly finding = input.required<Finding>();
  readonly ref = input.required<FindingRef>();
  readonly changed = output<CheckReport>();

  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);
  protected readonly busy = signal(false);
  protected readonly look = computed(() => {
    const look = this.finding().look;
    return look?.answer ? { ...look, title: ANSWERS[look.answer] } : null;
  });

  protected overrule(count: boolean): Promise<void> {
    return this.send('looks.overrule', { count });
  }

  /** The owner's own mark, with Claude's reason as theirs. */
  protected agree(): Promise<void> {
    return this.send('marks.add', { reason: this.look()?.why ?? '' });
  }

  private async send(method: string, more: Readonly<Record<string, unknown>>): Promise<void> {
    this.busy.set(true);
    try {
      this.changed.emit(
        await this.engine.call<CheckReport>(method, {
          check_id: this.checkId(),
          findings: [this.ref()],
          ...more,
        }),
      );
    } catch (e) {
      this.notify.error('Could not save your answer', e);
    } finally {
      this.busy.set(false);
    }
  }
}
