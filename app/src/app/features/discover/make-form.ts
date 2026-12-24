import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { Engine } from '../../core/engine';
import { MakerInfo } from '../../core/models';
import { Notifier } from '../../core/notifier';
import { SkillsStore } from '../../core/skills.store';
import { ClaudeButton } from '../../shared/claude-button';

const NAME = /^[a-z0-9][a-z0-9-]{0,63}$/;

/** Describe a skill; a maker writes it into the workspace, where it is checked like any imported skill. */
@Component({
  selector: 'sc-make-form',
  imports: [ClaudeButton],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <section class="card">
      <h2>Write a new skill</h2>
      <p class="muted">
        Describe what the skill should do. A maker writes it in the workspace, then every checker
        reviews it before you can install it.
      </p>
      <form (submit)="$event.preventDefault(); make(write.chosen())">
        <label>
          <span>Name</span>
          <input
            [value]="name()"
            (input)="name.set($any($event.target).value)"
            placeholder="csv-to-table"
            spellcheck="false"
            aria-describedby="name-help"
          />
          <small id="name-help" class="faint" [class.bad]="name() && !validName()">
            Lowercase letters, digits and hyphens.
          </small>
        </label>
        <label>
          <span>What it should do</span>
          <textarea
            rows="4"
            [value]="description()"
            (input)="description.set($any($event.target).value)"
            placeholder="Turn CSV files into Markdown tables. Use when someone pastes CSV or names a .csv file."
          ></textarea>
        </label>
        <div class="row">
          <label class="maker">
            <span>Maker</span>
            <select [value]="maker()" (change)="maker.set($any($event.target).value)">
              @for (m of makers(); track m.id) {
                <option [value]="m.id" [disabled]="!m.ready">
                  {{ m.display }}{{ m.ready ? '' : ' (' + m.why_not + ')' }}
                </option>
              }
            </select>
          </label>
          <sc-claude-button
            #write
            feature="make"
            label="Write it"
            busyLabel="Starting…"
            type="submit"
            buttonClass="btn primary"
            [busy]="busy()"
            [disabled]="!canMake()"
          />
        </div>
      </form>
    </section>
  `,
  styles: `
    h2 {
      margin: 0 0 4px;
      font-size: 16px;
    }
    form {
      display: grid;
      gap: 12px;
      margin-top: 12px;
    }
    label {
      display: grid;
      gap: 4px;
    }
    label > span {
      font-weight: 500;
      font-size: 13px;
    }
    textarea {
      font: inherit;
      resize: vertical;
    }
    .row {
      display: flex;
      gap: 12px;
      align-items: end;
    }
    .maker {
      flex: 1;
      max-width: 360px;
    }
    .bad {
      color: var(--critical-ink);
    }
  `,
})
export class MakeForm {
  private readonly engine = inject(Engine);
  private readonly store = inject(SkillsStore);
  private readonly notify = inject(Notifier);
  protected readonly name = signal('');
  protected readonly description = signal('');
  protected readonly maker = signal('');
  protected readonly makers = signal<readonly MakerInfo[]>([]);
  protected readonly busy = signal(false);
  protected readonly validName = computed(() => NAME.test(this.name().trim()));
  protected readonly canMake = computed(
    () =>
      !this.busy() && this.validName() && this.description().trim().length > 10 && !!this.maker(),
  );

  constructor() {
    void this.engine.call<MakerInfo[]>('makers.list').then(
      (list) => {
        this.makers.set(list);
        this.maker.set(list.find((m) => m.ready)?.id ?? '');
      },
      (e) => this.notify.error('Could not list makers', e),
    );
  }

  protected async make(model: string): Promise<void> {
    if (!this.canMake()) return;
    this.busy.set(true);
    try {
      await this.store.create(this.name().trim(), this.description().trim(), model, this.maker());
      this.notify.info(
        `Writing ${this.name().trim()}`,
        'It appears on the Workflow board when the maker is done.',
      );
      this.name.set('');
      this.description.set('');
    } finally {
      this.busy.set(false);
    }
  }
}
