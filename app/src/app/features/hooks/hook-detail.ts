import {
  ChangeDetectionStrategy,
  Component,
  effect,
  inject,
  input,
  output,
  signal,
  untracked,
} from '@angular/core';
import { Engine } from '../../core/engine';
import { ClaudeButton } from '../../shared/claude-button';
import { HookDetail, HookExplanation, HookFixDone, HookInfo } from '../../core/hook-models';
import { jobResult } from '../../core/job-result';
import { Notifier } from '../../core/notifier';
import {
  explainNote,
  explainedText,
  foundHere,
  handOffText,
  happenedText,
  historyLines,
  historyNote,
  foundCodes,
  noTraitsText,
  scanText,
  traitText,
  waitNote,
  waitText,
} from './hook-detail-words';
import { HookFixPanel } from './hook-fix';
import { RunState, noPurposeText, purposeSource } from './hook-words';

/**
 * The part of a hook's side panel the engine reads when the hook is chosen: its whole opening note, what its code
 * suggests, how often its moment came and how long hooks there made Claude wait, its history, and Claude's
 * explanation, with what skillcheck found on this PC above it (Claude is sent the same). Explaining is paid for: it
 * runs on its own once per hook (see hook_explainer.py), or when the user presses the button. Everything shown is
 * plain text; Claude's answer and the script's note are never read as markup.
 */
@Component({
  selector: 'sc-hook-detail',
  templateUrl: './hook-detail.html',
  styleUrl: './hook-detail.scss',
  imports: [ClaudeButton, HookFixPanel],
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class HookDetailPanel {
  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);

  readonly hook = input.required<HookInfo>();
  /** Whether it runs at its moment, which the page knows from the whole list. */
  readonly runs = input<RunState>('runs');
  /** Open at the Fix section: the board's Fix button chose this hook. */
  readonly focusFix = input(false);
  /** A fix was applied, so the page can offer Undo and read the list again. */
  readonly changed = output<HookFixDone>();

  protected readonly detail = signal<HookDetail | null>(null);
  protected readonly failed = signal('');
  protected readonly explaining = signal(false);

  protected readonly purposeSource = purposeSource;
  protected readonly foundHere = foundHere;
  protected readonly foundCodes = foundCodes;
  protected readonly noPurposeText = noPurposeText;
  protected readonly traitText = traitText;
  protected readonly scanText = scanText;
  protected readonly noTraitsText = noTraitsText;
  protected readonly handOffText = handOffText;
  protected readonly happenedText = happenedText;
  protected readonly waitText = waitText;
  protected readonly waitNote = waitNote;
  protected readonly historyLines = historyLines;
  protected readonly historyNote = historyNote;
  protected readonly explainNote = explainNote;
  protected readonly explainedText = explainedText;

  constructor() {
    effect(() => {
      const id = this.hook().id;
      untracked(() => void this.load(id));
    });
  }

  private async load(id: string): Promise<void> {
    this.detail.set(null);
    this.failed.set('');
    try {
      const got = await this.engine.call<HookDetail>('hooks.detail', { id });
      if (this.hook().id === id) this.detail.set(got);
    } catch (e) {
      if (this.hook().id === id) this.failed.set(e instanceof Error ? e.message : String(e));
    }
  }

  protected async explain(model: string): Promise<void> {
    const id = this.hook().id;
    this.explaining.set(true);
    try {
      const got = await jobResult<HookExplanation>(this.engine, 'hooks.explain', { id, model });
      if (got.status !== 'done') {
        if (got.status !== 'cancelled')
          this.notify.error('Claude couldn’t explain this hook', got.error);
        return;
      }
      this.detail.update((d) => (d && d.id === id ? { ...d, explanation: got.result } : d));
    } catch (e) {
      this.notify.error('Claude couldn’t explain this hook', e);
    } finally {
      this.explaining.set(false);
    }
  }
}
