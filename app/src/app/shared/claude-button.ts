import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  input,
  output,
  viewChild,
} from '@angular/core';
import { modelLabel } from '../core/claude-model-models';
import { ClaudeModelsStore } from '../core/claude-models.store';
import { ClaudeModelMenu } from './claude-model-menu';

/**
 * A button that runs Claude, with the model to run it with next to it and what that would cost:
 * `<sc-claude-button feature="explain_hook" label="Explain" (run)="explain($event)" />`.
 * The menu starts at the action's setting; a choice here is for this screen's presses only and never changes the
 * setting. `run` gives the model to send with the request.
 */
@Component({
  selector: 'sc-claude-button',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [ClaudeModelMenu],
  template: `
    <span class="claude-button">
      <button
        [type]="type()"
        [class]="buttonClass()"
        [disabled]="busy() || disabled() || !info()"
        [title]="title()"
        (click)="press()"
      >
        {{ busy() ? busyLabel() : label() }}
      </button>
      <sc-claude-model-menu
        [feature]="feature()"
        [label]="label()"
        [disabled]="busy()"
        [estimate]="estimate()"
      />
    </span>
  `,
  styles: `
    .claude-button {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      flex-wrap: wrap;
    }
  `,
})
export class ClaudeButton {
  private readonly store = inject(ClaudeModelsStore);
  private readonly menu = viewChild.required(ClaudeModelMenu);

  /** The action's key, as the engine names it (claude_models.FEATURES). */
  readonly feature = input.required<string>();
  readonly label = input.required<string>();
  readonly busyLabel = input('Working…');
  readonly busy = input(false);
  readonly disabled = input(false);
  readonly buttonClass = input('');
  /** The button's tooltip: what it does, or why it can't be pressed. Without one it names the model. */
  readonly hint = input('');
  /** "submit" makes it its form's submit button: the form's submit handler reads `chosen()` and `run` is unused. */
  readonly type = input<'button' | 'submit'>('button');
  /** What a press would cost with a given model, in dollars; null or absent when it can't be told. */
  readonly estimate = input<((model: string) => number | null) | null>(null);
  readonly run = output<string>();

  protected readonly info = computed(() => this.store.feature(this.feature()));

  /** The model a press runs with now. From this button's own feature, not the menu's: the menu's inputs are set
   * after this button's tooltip is first worked out. */
  readonly chosen = computed(() => this.menu().picked() ?? this.info()?.current ?? '');

  protected readonly title = computed(() => {
    const models = this.store.view()?.models ?? [];
    if (this.hint()) return this.hint();
    return this.info()
      ? `Runs with ${modelLabel(models, this.chosen())}`
      : 'Reading the model choices…';
  });

  protected press(): void {
    if (this.type() === 'button') this.run.emit(this.chosen());
  }
}
