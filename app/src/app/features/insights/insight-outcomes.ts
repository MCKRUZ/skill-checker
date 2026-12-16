import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  input,
  signal,
} from '@angular/core';
import { RouterLink } from '@angular/router';
import { Engine } from '../../core/engine';
import { InsightOutcomes } from '../../core/insight-models';
import { Notifier } from '../../core/notifier';
import { dollars } from '../usage/usage-words';
import { outcomeText, outcomeTone, outcomesLine, plainLabel, reportDate } from './insight-words';

const TOP_FRICTION = 6;

/**
 * How the sessions /insights judged went, and what the ones that missed cost at API prices. Shown on Usage's
 * Activity view only once /insights has judged something; it covers the sessions /insights read, not the day range.
 */
@Component({
  selector: 'sc-insight-outcomes',
  imports: [RouterLink],
  templateUrl: './insight-outcomes.html',
  styleUrls: ['../usage/usage-common.scss', './insight-outcomes.scss'],
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class InsightOutcomesPanel {
  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);
  readonly revision = input(0);

  protected readonly data = signal<InsightOutcomes | null>(null);
  protected readonly line = computed(() => {
    const d = this.data();
    return d ? outcomesLine(d) : '';
  });
  protected readonly friction = computed(() =>
    (this.data()?.friction ?? []).slice(0, TOP_FRICTION),
  );
  protected readonly outcomeText = outcomeText;
  protected readonly outcomeTone = outcomeTone;
  protected readonly plainLabel = plainLabel;
  protected readonly reportDate = reportDate;
  protected readonly dollars = dollars;

  constructor() {
    effect(() => {
      this.revision();
      void this.load();
    });
  }

  private async load(): Promise<void> {
    try {
      this.data.set(await this.engine.call<InsightOutcomes>('insights.outcomes'));
    } catch (e) {
      this.notify.error('Could not read what /insights judged', e);
    }
  }

  protected width(value: number, top: number): number {
    return top > 0 ? Math.max(0.5, (value / top) * 100) : 0;
  }
}
