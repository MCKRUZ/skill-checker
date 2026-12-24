import { ChangeDetectionStrategy, Component, computed, inject, input, signal } from '@angular/core';
import { costWords, modelLabel } from '../core/claude-model-models';
import { ClaudeModelsStore } from '../core/claude-models.store';

/**
 * The model menu for one Claude action, and what a press would cost with the chosen model. It sits next to the
 * button that runs the action, which reads `chosen()` when pressed: `sc-claude-button` uses it, and so does a
 * button whose main work isn't Claude's (Test connection), so that button keeps its own behaviour.
 * The menu starts at the action's setting; a choice here is for this screen's presses only.
 */
@Component({
  selector: 'sc-claude-model-menu',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (choices().length > 1) {
      <select
        class="model"
        [attr.aria-label]="'Model for ' + label()"
        [title]="hint()"
        [disabled]="disabled()"
        (change)="choose($any($event.target).value)"
      >
        @for (c of choices(); track c.id) {
          <option [value]="c.id" [selected]="c.id === chosen()">{{ c.label }}</option>
        }
      </select>
    }
    @if (cost()) {
      <span class="cost faint small">{{ cost() }}</span>
    }
  `,
  styles: `
    :host {
      display: contents;
    }
    select.model {
      font: inherit;
      font-size: 12px;
      padding: 3px 4px;
      max-width: 13em;
    }
    .cost {
      white-space: nowrap;
    }
  `,
})
export class ClaudeModelMenu {
  private readonly store = inject(ClaudeModelsStore);

  /** The action's key, as the engine names it (claude_models.FEATURES). */
  readonly feature = input.required<string>();
  /** The name of the button it belongs to, for the menu's accessible name. */
  readonly label = input.required<string>();
  readonly disabled = input(false);
  readonly hint = input('');
  /** What a press would cost with a given model, in dollars; null or absent when it can't be told. */
  readonly estimate = input<((model: string) => number | null) | null>(null);

  private readonly pick = signal<string | null>(null);
  /** The model picked here; null until one is picked, so the setting is used. */
  readonly picked = this.pick.asReadonly();

  constructor() {
    void this.store.load();
  }

  readonly info = computed(() => this.store.feature(this.feature()));

  /** The model a press runs with now; '' while the choices are still being read. */
  readonly chosen = computed(() => this.pick() ?? this.info()?.current ?? '');

  protected readonly choices = computed(() => {
    const models = this.store.view()?.models ?? [];
    return (this.info()?.allowed ?? []).map((id) => ({ id, label: modelLabel(models, id) }));
  });

  protected readonly cost = computed(() => {
    const est = this.estimate();
    return est && this.info() ? costWords(est(this.chosen())) : '';
  });

  protected choose(id: string): void {
    this.pick.set(id);
  }
}
