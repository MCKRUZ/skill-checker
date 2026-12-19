import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';
import { Version } from '../../core/models';
import { TestTasks, TrialRun } from '../../core/trial-models';
import { AgoPipe } from '../../shared/format';
import { dollars } from '../usage/usage-words';
import { headline, notes } from './trial-words';

/** One waza run: the two scores, why they may mislead, and both answers to every task. */
@Component({
  selector: 'sc-trial-run',
  imports: [AgoPipe],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @let r = run();
    <p class="meta faint">
      Version {{ r.version_number }} · {{ r.started_at | ago }}
      @if (r.cost_usd !== null) {
        · cost {{ cost(r.cost_usd) }}
      }
    </p>
    @if (head(); as h) {
      <h3 [attr.data-tone]="h.tone">{{ h.title }}</h3>
      <p class="score">{{ h.score }}</p>
      @if (ungraded(); as n) {
        <p class="note">
          {{ n === 1 ? '1 task' : n + ' tasks' }} could not be graded, so the score leaves that out.
        </p>
      }
      @for (n of notes(); track n) {
        <p class="note">{{ n }}</p>
      }
      <details>
        <summary>Both answers to every task</summary>
        <ol>
          @for (t of r.result!.tasks; track t.id) {
            <li>
              <p class="prompt">{{ t.prompt }}</p>
              @if (!t.should_use) {
                <p class="faint">The skill should stay out of this one.</p>
              }
              <div class="pair">
                @for (half of halves(t); track half.label) {
                  <div>
                    <p class="half">
                      {{ half.label }}:
                      <span [attr.data-tone]="half.tone">{{ half.word }}</span>
                    </p>
                    @if (half.missed) {
                      <p class="missed">{{ half.missed }}</p>
                    }
                    <pre tabindex="0">{{ half.answer || 'No answer' }}</pre>
                  </div>
                }
              </div>
            </li>
          }
        </ol>
      </details>
    } @else if (r.status === 'running') {
      <p>Running…</p>
    } @else {
      <h3>{{ r.status === 'cancelled' ? 'Cancelled' : 'No score' }}</h3>
      <p class="score">{{ r.error }}</p>
    }
  `,
  styleUrl: './trial-run.scss',
})
export class TrialRunView {
  readonly run = input.required<TrialRun>();
  readonly versions = input.required<readonly Version[]>();
  readonly tasks = input.required<TestTasks | null>();

  protected readonly head = computed(() => {
    const result = this.run().result;
    return this.run().status === 'done' && result ? headline(result) : null;
  });
  protected readonly notes = computed(() => notes(this.run(), this.versions(), this.tasks()));
  protected readonly ungraded = computed(() => {
    const result = this.run().result;
    return result && !result.unfair ? result.tasks.filter((t) => t.ungraded).length : 0;
  });
  protected readonly cost = dollars;

  protected halves(t: NonNullable<TrialRun['result']>['tasks'][number]) {
    return [
      { label: 'With the skill', ...t.with },
      { label: 'Without it', ...t.without },
    ].map((h) => ({
      ...h,
      word: h.passed === null ? 'not graded' : h.passed ? 'passed' : 'failed',
      tone: h.passed === null ? 'plain' : h.passed ? 'good' : 'bad',
    }));
  }
}
