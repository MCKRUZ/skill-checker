import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  ElementRef,
  computed,
  effect,
  inject,
  signal,
  untracked,
  viewChild,
} from '@angular/core';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { ActivityStore } from '../../../core/activity.store';
import { costWords, modelLabel } from '../../../core/claude-model-models';
import { ClaudeModelsStore } from '../../../core/claude-models.store';
import { Engine } from '../../../core/engine';
import { Notifier } from '../../../core/notifier';
import {
  Choice,
  Decision,
  ReviewEstimate,
  ReviewItem,
  ReviewPreview,
  ReviewResult,
  ReviewScope,
  ReviewView,
} from '../../../core/review-models';
import { ClaudeButton } from '../../../shared/claude-button';
import { AgoPipe } from '../../../shared/format';
import {
  CHOICE_WORDS,
  FILTERS,
  Filter,
  REC_WORDS,
  STEP_WORDS,
  checkWords,
  choicesFor,
  diffHunks,
  fileOf,
  groupByFile,
  lineDiff,
  matchesFilter,
  progressText,
  proposalWords,
} from './review-words';

const USER = 'user';

/**
 * Review with Claude for instruction files: one paid run reads every file together with evidence from this
 * machine and current guidance, a second model checks it, and you decide piece by piece what changes. Nothing is
 * written until you apply, and applying can be undone.
 */
@Component({
  selector: 'sc-review-page',
  imports: [AgoPipe, ClaudeButton, RouterLink],
  templateUrl: './review-page.html',
  styleUrl: './review-page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class ReviewPage {
  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);
  private readonly activity = inject(ActivityStore);
  private readonly models = inject(ClaudeModelsStore);
  private readonly router = inject(Router);
  private readonly host = inject(ElementRef<HTMLElement>);

  protected readonly scopes = signal<readonly ReviewScope[]>([]);
  protected readonly scope = signal(
    inject(ActivatedRoute).snapshot.queryParamMap.get('scope') || USER,
  );
  protected readonly view = signal<ReviewView | null>(null);
  protected readonly estimate = signal<ReviewEstimate | null>(null);
  protected readonly estimateError = signal('');
  /** The checker picked here; null uses the setting. */
  protected readonly checkPick = signal<string | null>(null);
  /** True while the start panel shows over a finished review. */
  protected readonly again = signal(false);
  protected readonly filter = signal<Filter>('open');
  protected readonly chosenId = signal<string | null>(null);
  protected readonly note = signal('');
  protected readonly preview = signal<ReviewPreview | null>(null);
  protected readonly busy = signal(false);

  private readonly startButton = viewChild<ClaudeButton>('reviewButton');

  protected readonly REC_WORDS = REC_WORDS;
  protected readonly CHOICE_WORDS = CHOICE_WORDS;
  protected readonly STEP_WORDS = STEP_WORDS;
  protected readonly FILTERS = FILTERS;
  protected readonly choicesFor = choicesFor;
  protected readonly proposalWords = proposalWords;
  protected readonly costWords = costWords;

  protected readonly review = computed(() => this.view()?.review ?? null);
  protected readonly result = computed<ReviewResult | null>(() => {
    const r = this.view()?.result;
    return r && 'items' in r ? (r as ReviewResult) : null;
  });
  protected readonly decisions = computed<Readonly<Record<string, Decision>>>(
    () => this.view()?.decisions ?? {},
  );
  protected readonly job = computed(() => {
    const id = this.review()?.id;
    return (
      this.activity.running().find((j) => j.subject === id && j.kind.startsWith('review')) ?? null
    );
  });
  protected readonly showStart = computed(
    () => !this.job() && (this.again() || !this.result() || this.review()?.status !== 'done'),
  );
  protected readonly groups = computed(() => {
    const r = this.result();
    if (!r) return [];
    return groupByFile(r)
      .map((g) => ({
        ...g,
        items: g.items.filter((i) => matchesFilter(i, this.filter(), this.decisions())),
      }))
      .filter((g) => g.items.length);
  });
  protected readonly progress = computed(() =>
    progressText(this.result()?.items ?? [], this.decisions()),
  );
  protected readonly chosen = computed<ReviewItem | null>(() => {
    const items = this.result()?.items ?? [];
    const shown = this.groups().flatMap((g) => g.items);
    return items.find((i) => i.id === this.chosenId()) ?? shown[0] ?? null;
  });
  /** The pieces of the chosen item's file, with a new piece shown where it would go. */
  protected readonly filePieces = computed(() => {
    const r = this.result();
    const item = this.chosen();
    if (!r || !item) return [];
    const file = fileOf(item, r.free.pieces);
    const pieces = r.free.pieces
      .filter((p) => p.file === file)
      .map((p) => ({ id: p.id, text: p.text, on: p.id === item.piece, added: false }));
    if (item.piece) return pieces;
    const added = { id: item.id, text: item.proposed, on: true, added: true };
    const at = pieces.findIndex((p) => p.id === item.after);
    return at < 0
      ? [...pieces, added]
      : [...pieces.slice(0, at + 1), added, ...pieces.slice(at + 1)];
  });
  protected readonly toApply = computed(
    () =>
      Object.values(this.decisions()).filter(
        (d) => d.choice === 'proposal' || d.choice === 'remove',
      ).length,
  );
  protected readonly applied = computed(() => {
    const a = this.view()?.applied;
    return a && !a.undone_at ? a : null;
  });
  protected readonly checkChoices = computed(
    () => this.models.feature('review_check')?.allowed ?? [],
  );
  protected readonly checkModel = computed(
    () => this.checkPick() ?? this.models.feature('review_check')?.current ?? '',
  );
  protected readonly diffs = computed(() =>
    (this.preview()?.files ?? []).map((f) => ({
      name: f.name,
      lines: diffHunks(lineDiff(f.before, f.after)),
    })),
  );

  constructor() {
    void this.models.load();
    void this.engine.call<{ scopes: ReviewScope[] }>('review.scopes').then(
      (s) => this.scopes.set(s.scopes),
      (e) => this.notify.error('Could not list what can be reviewed', e),
    );
    effect(() => void this.load(this.scope()));
    effect(() => {
      const show = this.showStart();
      const model = this.startButton()?.chosen();
      const check = this.checkModel();
      if (show && model !== undefined && check)
        untracked(() => void this.estimateFor(model, check));
    });
    effect(() => {
      const d = this.chosen() ? this.decisions()[this.chosen()!.id] : undefined;
      this.note.set(d?.note ?? '');
    });
    effect(() => {
      this.chosen();
      queueMicrotask(() =>
        this.host.nativeElement.querySelector('.piece.on')?.scrollIntoView({ block: 'nearest' }),
      );
    });
    const stop = this.engine.on((e) => {
      if (e.event === 'job.finished' && String(e.data['subject'] ?? '') === this.review()?.id) {
        const error = String(e.data['error'] ?? '');
        if (e.data['status'] === 'error' && error) this.notify.error('Claude didn’t finish', error);
        void this.load(this.scope());
      }
    });
    inject(DestroyRef).onDestroy(stop);
  }

  protected modelName(id: string): string {
    return modelLabel(this.models.view()?.models ?? [], id);
  }

  protected checkText(item: ReviewItem): string {
    return checkWords(item.check, this.result()?.checked ?? false);
  }

  protected chooseScope(scope: string): void {
    this.scope.set(scope);
    this.again.set(false);
    this.chosenId.set(null);
    void this.router.navigate([], { queryParams: { scope }, replaceUrl: true });
  }

  private async load(scope: string): Promise<void> {
    this.preview.set(null);
    try {
      const got = await this.engine.call<ReviewView>('review.latest', { scope });
      if (this.scope() === scope) this.view.set(got);
    } catch (e) {
      this.notify.error('Could not read the review', e);
    }
  }

  private async estimateFor(model: string, check: string): Promise<void> {
    this.estimateError.set('');
    try {
      this.estimate.set(
        await this.engine.call<ReviewEstimate>('review.estimate', {
          scope: this.scope(),
          model,
          check_model: check,
        }),
      );
    } catch (e) {
      this.estimate.set(null);
      this.estimateError.set(e instanceof Error ? e.message : String(e));
    }
  }

  protected async start(model: string): Promise<void> {
    const est = this.estimate();
    if (!est) return;
    const ok = window.confirm(
      `Review ${est.files} files with Claude? It is expected to cost ${costWords(est.total_usd) || 'a little'}, ` +
        `and stops at $${est.limit_usd.toFixed(2)} whatever happens. Nothing changes in your files until you ` +
        'apply what you decide.',
    );
    if (!ok) return;
    await this.act(async () => {
      await this.engine.call('review.start', {
        scope: this.scope(),
        model,
        check_model: this.checkModel(),
      });
      this.again.set(false);
      await this.load(this.scope());
    }, 'The review didn’t start');
  }

  protected cancel(): void {
    const j = this.job();
    if (j) void this.activity.cancel(j.id);
  }

  protected async decide(item: ReviewItem, choice: Choice): Promise<void> {
    const id = this.review()!.id;
    await this.act(async () => {
      this.view.set(
        await this.engine.call<ReviewView>('review.decide', {
          id,
          item: item.id,
          choice,
          note: this.note(),
        }),
      );
      this.preview.set(null);
    }, 'Your choice wasn’t saved');
  }

  protected async talk(item: ReviewItem, model: string): Promise<void> {
    const note = this.note().trim();
    if (!note) return;
    await this.act(async () => {
      await this.engine.call('review.talk', { id: this.review()!.id, item: item.id, note, model });
    }, 'Claude wasn’t asked');
  }

  protected async showPreview(): Promise<void> {
    await this.act(async () => {
      this.preview.set(
        await this.engine.call<ReviewPreview>('review.preview', { id: this.review()!.id }),
      );
    }, 'No preview');
  }

  protected async apply(): Promise<void> {
    const files = this.preview()?.files.length ?? 0;
    if (!window.confirm(`Change ${files} ${files === 1 ? 'file' : 'files'}? Undo puts them back.`))
      return;
    await this.act(async () => {
      this.view.set(await this.engine.call<ReviewView>('review.apply', { id: this.review()!.id }));
      this.preview.set(null);
      this.notify.good('Your files are changed', 'Undo on this page puts them back.');
    }, 'Nothing was changed');
  }

  protected async undo(): Promise<void> {
    await this.act(async () => {
      this.view.set(await this.engine.call<ReviewView>('review.undo', { id: this.review()!.id }));
      this.notify.good('Your files are back as they were');
    }, 'Undo didn’t work');
  }

  private async act(work: () => Promise<void>, failed: string): Promise<void> {
    if (this.busy()) return;
    this.busy.set(true);
    try {
      await work();
    } catch (e) {
      this.notify.error(failed, e);
    } finally {
      this.busy.set(false);
    }
  }
}
