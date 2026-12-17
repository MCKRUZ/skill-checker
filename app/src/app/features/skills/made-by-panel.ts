import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  input,
  output,
  signal,
} from '@angular/core';
import { Engine } from '../../core/engine';
import { Notifier } from '../../core/notifier';
import { InventorySkill } from '../../core/skill-inventory-models';
import { madeWord } from './made-words';

type HandKind = 'made' | 'downloaded';

/**
 * In a skill's detail pane: who made it (you, or where it was downloaded from), how skillcheck knows, and a way
 * to set it by hand when the automatic answer is wrong.
 */
@Component({
  selector: 'sc-made-by-panel',
  templateUrl: './made-by-panel.html',
  styleUrl: './made-by-panel.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class MadeByPanel {
  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);
  readonly skill = input.required<InventorySkill>();
  /** A label was set or cleared, so the page should read the skills again. */
  readonly changed = output<void>();

  protected readonly editing = signal(false);
  protected readonly kind = signal<HandKind>('made');
  protected readonly source = signal('');
  protected readonly saving = signal(false);

  protected readonly word = computed(() => madeWord(this.skill()));
  protected readonly made = computed(() => this.skill().made);
  /** A plugin's or skill pack's source is on record, so there is nothing to correct. */
  protected readonly canChange = computed(() => !['plugin', 'pack'].includes(this.skill().via));

  constructor() {
    effect(() => {
      const made = this.skill().made;
      this.editing.set(false);
      this.kind.set(made.kind === 'made' ? 'made' : 'downloaded');
      this.source.set(made.kind === 'made' ? '' : made.source);
    });
  }

  protected async save(): Promise<void> {
    const params =
      this.kind() === 'made'
        ? { ref: this.skill().ref, kind: 'made' }
        : { ref: this.skill().ref, kind: 'downloaded', source: this.source().trim() };
    await this.send(params);
  }

  protected async clear(): Promise<void> {
    await this.send({ ref: this.skill().ref, clear: true });
  }

  private async send(params: Record<string, unknown>): Promise<void> {
    if (this.saving()) return;
    this.saving.set(true);
    try {
      await this.engine.call('skills.set_source', params);
      this.editing.set(false);
      this.changed.emit();
    } catch (e) {
      this.notify.error('Could not save who made this skill', e);
    } finally {
      this.saving.set(false);
    }
  }
}
