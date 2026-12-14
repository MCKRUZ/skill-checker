import { ChangeDetectionStrategy, Component, input } from '@angular/core';
import { RouterLink } from '@angular/router';
import { SameNameCopy } from '../../core/models';
import { originTags } from '../../shared/origin-tags';
import { roleLine } from '../../shared/switches';

/** The other skills with this name, and which of them Claude Code runs where. */
@Component({
  selector: 'sc-same-name',
  imports: [RouterLink],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (copies().length) {
      <section class="card">
        <h2>Same name</h2>
        <p class="faint intro">
          Claude Code runs a global skill instead of a project's skill with the same name, and its
          on/off switch goes by name, so it covers every copy below.
        </p>
        <ul>
          @for (c of copies(); track c.id) {
            <li>
              <a [routerLink]="['/skills', c.id]">{{ place(c) }}</a>
              <span
                class="role"
                [class.dim]="
                  c.role === 'project_shadowed' || c.role === 'off' || c.role === 'aside'
                "
              >
                {{ role(c) }}
              </span>
            </li>
          }
        </ul>
      </section>
    }
  `,
  styles: `
    :host {
      display: block;
    }
    section {
      margin-top: 12px;
    }
    h2 {
      margin: 0 0 4px;
      font-size: 15px;
    }
    .intro {
      margin: 0 0 8px;
      font-size: 12.5px;
    }
    ul {
      list-style: none;
      margin: 0;
      padding: 0;
      display: grid;
      gap: 6px;
      font-size: 13px;
    }
    li {
      display: flex;
      flex-wrap: wrap;
      gap: 4px 12px;
    }
    .dim {
      color: var(--warning-ink);
    }
  `,
})
export class SameName {
  readonly copies = input.required<readonly SameNameCopy[]>();
  protected readonly role = roleLine;

  protected place(c: SameNameCopy): string {
    const t = originTags(c.origin);
    return [t.where, t.from].filter(Boolean).join(' · ');
  }
}
