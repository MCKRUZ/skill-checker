import { DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  DestroyRef,
  inject,
  signal,
} from '@angular/core';
import { Engine } from '../../core/engine';
import { jobResult } from '../../core/job-result';
import { Pack, PackList, PackPutBack, PackRemoval } from '../../core/pack-models';
import { PackRemovePanel } from './pack-remove-panel';
import { joined, skillsCount } from './pack-words';

const PACK_JOBS = ['pack-remove', 'pack-put-back'];

/**
 * Above the Skills table: skill packs installed on this computer that Claude Code loads none of (so the table
 * never shows them), each with a way to remove it; and removals that can still be put back.
 */
@Component({
  selector: 'sc-pack-card',
  imports: [DatePipe, PackRemovePanel],
  templateUrl: './pack-card.html',
  styleUrl: './pack-card.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class PackCard {
  private readonly engine = inject(Engine);
  private readonly list = signal<PackList | null>(null);
  protected readonly removing = signal('');
  protected readonly busy = signal('');
  protected readonly said = signal('');
  protected readonly joined = joined;

  /** Packs with no skill Claude Code loads: installed for other AI tools, or left behind. */
  protected readonly unloaded = computed<readonly Pack[]>(
    () => this.list()?.packs.filter((p) => p.skills.every((s) => !s.in_claude)) ?? [],
  );
  protected readonly unloadedLine = computed(() => {
    const packs = this.unloaded();
    const n = packs.length;
    const skills = packs.reduce((sum, p) => sum + p.skills.length, 0);
    return `${n} skill ${n === 1 ? 'pack' : 'packs'} Claude Code doesn’t load (${skillsCount(skills)})`;
  });
  protected readonly removed = computed<readonly PackRemoval[]>(() => this.list()?.removed ?? []);
  protected readonly sizeLine = (p: Pack) =>
    `${p.repo}: ${skillsCount(p.skills.length)}, none loaded by Claude Code`;

  constructor() {
    const stop = this.engine.on((e) => {
      if (e.event === 'job.finished' && PACK_JOBS.includes(String(e.data['kind'])))
        void this.load();
    });
    inject(DestroyRef).onDestroy(stop);
    void this.load();
  }

  private async load(): Promise<void> {
    try {
      this.list.set(await this.engine.call<PackList>('packs.list'));
    } catch (e) {
      this.said.set(`Could not read the skill packs: ${String(e)}`);
    }
  }

  protected async putBack(r: PackRemoval): Promise<void> {
    if (this.busy()) return;
    this.busy.set(r.id);
    this.said.set('');
    try {
      const job = await jobResult<PackPutBack>(this.engine, 'packs.put_back', { change_id: r.id });
      this.said.set(
        job.status === 'done' ? backLine(job.result) : job.error || 'Put back did not finish.',
      );
    } catch (e) {
      this.said.set(e instanceof Error ? e.message : String(e));
    } finally {
      this.busy.set('');
      await this.load();
    }
  }
}

function backLine(r: PackPutBack): string {
  const missing = r.missing.length
    ? ` ${joined(r.missing)} did not come back${r.error ? `: ${r.error}` : '.'}`
    : '';
  return `Put back ${joined(r.back)}.${missing}`;
}
