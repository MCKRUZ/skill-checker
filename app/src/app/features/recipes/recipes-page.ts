import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { Router } from '@angular/router';
import { Engine } from '../../core/engine';
import { Notifier } from '../../core/notifier';
import { SkillsStore } from '../../core/skills.store';

interface RecipeRow {
  readonly id: string;
  readonly name: string;
  readonly role: 'checker' | 'maker';
  readonly kind: string;
  readonly description: string;
  readonly path: string;
  readonly text: string;
}

interface RecipesList {
  readonly folder: string;
  readonly recipes: readonly RecipeRow[];
  readonly errors: ReadonlyArray<{ readonly file: string; readonly error: string }>;
}

interface Template {
  readonly title: string;
  readonly text: string;
}

/** Add a checker or a maker from another source without writing code: a JSON recipe with its command line
 * and how to read its output. */
@Component({
  selector: 'sc-recipes-page',
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './recipes-page.html',
  styleUrl: './recipes-page.scss',
})
export class RecipesPage {
  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);
  private readonly router = inject(Router);
  protected readonly skills = inject(SkillsStore);
  protected readonly list = signal<RecipesList | null>(null);
  protected readonly templates = signal<readonly Template[]>([]);
  protected readonly selected = signal<string>('');
  protected readonly text = signal('');
  protected readonly saving = signal(false);
  protected readonly trySkill = signal('');

  protected readonly current = computed(() =>
    this.list()?.recipes.find((r) => r.id === this.selected()),
  );
  protected readonly dirty = computed(() => this.text() !== (this.current()?.text ?? ''));

  constructor() {
    void this.load();
    void this.engine.call<Template[]>('recipes.templates').then((t) => this.templates.set(t));
  }

  private async load(): Promise<void> {
    try {
      this.list.set(await this.engine.call<RecipesList>('recipes.list'));
    } catch (e) {
      this.notify.error('Could not read recipes', e);
    }
  }

  protected open(row: RecipeRow): void {
    this.selected.set(row.id);
    this.text.set(row.text);
  }

  protected startFrom(template: Template | undefined): void {
    if (!template) return;
    this.selected.set('');
    this.text.set(template.text);
  }

  protected async save(): Promise<void> {
    this.saving.set(true);
    try {
      const saved = await this.engine.call<{ id: string; name: string }>('recipes.save', {
        text: this.text(),
      });
      await this.load();
      const row = this.list()?.recipes.find((r) => r.id === saved.id);
      if (row) this.open(row);
      this.notify.info(`Saved ${saved.name}`, 'It is used from the next check or improvement.');
    } catch (e) {
      this.notify.error('Recipe not saved', e);
    } finally {
      this.saving.set(false);
    }
  }

  protected async remove(): Promise<void> {
    const row = this.current();
    if (
      !row ||
      !confirm(`Delete the recipe ${row.name}? Its file is removed from the recipes folder.`)
    )
      return;
    try {
      await this.engine.call('recipes.delete', { id: row.id });
      this.selected.set('');
      this.text.set('');
      await this.load();
    } catch (e) {
      this.notify.error('Recipe not deleted', e);
    }
  }

  /** Run only this checker on one skill, to see what it reports. */
  protected async tryOn(): Promise<void> {
    const row = this.current();
    const skillId = this.trySkill();
    if (!row || !skillId) return;
    await this.skills.check(skillId, undefined, { only: [row.id] });
    void this.router.navigate(['/skills', skillId]);
  }
}
