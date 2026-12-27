import { ChangeDetectionStrategy, Component, computed, inject, input, signal } from '@angular/core';
import { Engine } from '../../core/engine';
import { Version } from '../../core/models';
import { TestTasks, TrialRun } from '../../core/trial-models';
import { Notifier } from '../../core/notifier';
import { AgoPipe } from '../../shared/format';
import { dollars } from '../usage/usage-words';
import {
  bothMissed,
  descriptionAdvice,
  headline,
  leftOut,
  misses,
  notes,
  pickedLine,
  tally,
  toolName,
  worthLine,
} from './trial-words';

/** One run, by waza or Claude Code: the two scores, why they may mislead, what each half missed, and both answers to every task. */
@Component({
  selector: 'sc-trial-run',
  imports: [AgoPipe],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @let r = run();
    <p class="meta faint">
      {{ tool() }} · Version {{ r.version_number }} · {{ r.started_at | ago }}
      @if (r.cost_usd !== null) {
        · cost {{ cost(r.cost_usd) }}
      }
    </p>
    @if (head(); as h) {
      <h3 [attr.data-tone]="h.tone">{{ h.title }}</h3>
      <p class="score">{{ h.score }}</p>
      @if (worth(); as w) {
        <p class="worth">
          <strong [attr.data-tone]="w.tone">{{ w.title }}.</strong> {{ w.detail }}
        </p>
      }
      @if (picked(); as p) {
        <p class="note">{{ p }}</p>
      }
      @if (advice(); as a) {
        <p class="note advice">{{ a }}</p>
      }
      @if (ungraded(); as n) {
        <p class="note">
          {{ n === 1 ? '1 check' : n + ' checks' }} could not be graded, so the score leaves that
          out.
        </p>
      }
      @for (n of notes(); track n) {
        <p class="note">{{ n }}</p>
      }
      @if (neither().length) {
        <div class="note neither">
          <p>
            Neither answer met {{ neither().length === 1 ? 'this check' : 'these checks' }}, so
            {{ neither().length === 1 ? 'it shows' : 'they show' }} no difference between the
            halves. Read {{ neither().length === 1 ? 'it' : 'each' }} against its task: if the task
            doesn't ask for it, the check is wrong; if it does, the task may be harder than any
            answer manages.
          </p>
          <ul>
            @for (m of neither(); track $index) {
              <li>Task {{ m.task }}: {{ m.check }}</li>
            }
          </ul>
        </div>
      }
      @if (missed(); as both) {
        <div class="pair misses">
          @for (half of both; track half.label) {
            <div>
              <p class="half">{{ half.label }}: {{ half.items.length || 'nothing' }}</p>
              <ul>
                @for (m of half.items; track $index) {
                  <li>
                    Task {{ m.task }}: {{ m.check }}
                    @if (m.why) {
                      <p class="missed">{{ m.why }}</p>
                    }
                  </li>
                }
              </ul>
            </div>
          }
        </div>
      }
      <details>
        <summary>Both answers to every task</summary>
        @if (r.tool === 'claude' && !allWhole()) {
          <p class="faint small">
            Claude Code keeps only what its judge was shown of each answer, which may not be all of
            it.
          </p>
        }
        <ol>
          @for (t of r.result!.tasks; track t.id) {
            <li>
              <p class="prompt" tabindex="0">{{ t.prompt }}</p>
              @if (!t.should_use) {
                <p class="faint">The skill should stay out of this one.</p>
              }
              <div class="pair">
                @for (half of halves(t); track half.label) {
                  <div>
                    <p class="half">{{ half.label }}: {{ half.tally }}</p>
                    @if (half.error || half.missed; as why) {
                      <p class="missed">{{ why }}</p>
                    }
                    @let whole = full()[t.id + ':' + half.key];
                    <pre tabindex="0">{{ whole ?? (half.answer || 'No answer') }}</pre>
                    @if (half.cut && whole === undefined) {
                      <button
                        type="button"
                        class="btn small"
                        [disabled]="loading() === t.id + ':' + half.key"
                        (click)="showWhole(t.id, half.key)"
                      >
                        {{ half.clipped ? 'Show more of the answer' : 'Show the whole answer' }}
                      </button>
                    }
                    @if (half.clipped) {
                      <p class="faint small">
                        This answer was too long to keep whole, so its end is missing.
                      </p>
                    }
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
  /** Every run of this skill, so a check is called beyond every answer only when no finished run met it. */
  readonly runs = input<readonly TrialRun[]>([]);

  protected readonly head = computed(() => {
    const result = this.run().result;
    return this.run().status === 'done' && result ? headline(result) : null;
  });
  protected readonly worth = computed(() => {
    const result = this.run().result;
    return this.run().status === 'done' && result ? worthLine(result) : null;
  });
  protected readonly notes = computed(() => notes(this.run(), this.versions(), this.tasks()));
  protected readonly tool = computed(() => toolName(this.run()));
  /** Every answer shown is whole. Older Claude Code runs carry no flag, so they keep the note. */
  protected readonly allWhole = computed(() => {
    const tasks = this.run().result?.tasks ?? [];
    return (
      tasks.length > 0 && tasks.every((t) => t.with.whole === true && t.without.whole === true)
    );
  });
  protected readonly picked = computed(() => {
    const result = this.run().result;
    return result && !result.unfair ? pickedLine(result) : null;
  });
  protected readonly advice = computed(() => {
    const result = this.run().result;
    return result && !result.unfair ? descriptionAdvice(result) : null;
  });
  protected readonly ungraded = computed(() => {
    const result = this.run().result;
    return result ? leftOut(result) : 0;
  });
  protected readonly missed = computed(() => {
    const result = this.run().result;
    if (!result?.per || result.unfair) return null;
    return [
      { label: 'Missed with the skill', items: misses(result, 'with') },
      { label: 'Missed without it', items: misses(result, 'without') },
    ];
  });
  protected readonly neither = computed(() => {
    const result = this.run().result;
    const finished = this.runs().flatMap((r) =>
      r.status === 'done' && r.result ? [r.result] : [],
    );
    return result ? bothMissed(result, [result, ...finished]) : [];
  });
  protected readonly cost = dollars;
  /** Whole answers read so far, by task and half. */
  protected readonly full = signal<Readonly<Record<string, string>>>({});
  protected readonly loading = signal('');
  private readonly engine = inject(Engine);
  private readonly notifier = inject(Notifier);

  protected async showWhole(taskId: string, half: 'with' | 'without'): Promise<void> {
    const key = `${taskId}:${half}`;
    this.loading.set(key);
    try {
      const { text } = await this.engine.call<{ text: string }>('trials.answer', {
        run_id: this.run().id,
        task_id: taskId,
        half,
      });
      this.full.update((all) => ({ ...all, [key]: text }));
    } catch (err) {
      this.notifier.error("Couldn't read the whole answer", err);
    } finally {
      this.loading.set('');
    }
  }

  protected halves(t: NonNullable<TrialRun['result']>['tasks'][number]) {
    return [
      { label: 'With the skill', key: 'with' as const, ...t.with },
      { label: 'Without it', key: 'without' as const, ...t.without },
    ].map((h) => ({ ...h, tally: tally(h) }));
  }
}
