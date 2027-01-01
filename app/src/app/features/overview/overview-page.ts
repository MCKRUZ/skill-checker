import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  signal,
  WritableSignal,
} from '@angular/core';
import { RouterLink } from '@angular/router';
import { Engine } from '../../core/engine';
import { HookList } from '../../core/hook-models';
import { MemoryList } from '../../core/memory-models';
import { oneAtATime } from '../../core/one-at-a-time';
import { PermissionList } from '../../core/permission-models';
import { PartList } from '../../core/part-models';
import { PluginInfo } from '../../core/plugin-models';
import { ProjectList } from '../../core/project-models';
import { ServersList } from '../../core/server-models';
import { SetupView } from '../../core/setup-models';
import { SkillInventory } from '../../core/skill-inventory-models';
import { SkillsStore } from '../../core/skills.store';
import { KIND_WORDS } from '../parts/part-words';
import {
  Card,
  boardCard,
  hooksCard,
  memoryCard,
  permissionsCard,
  partsCard,
  pluginsCard,
  projectsCard,
  serversCard,
  setupCard,
  skillsCard,
} from './overview-words';

/** A card's state: still reading, read, or couldn't be read (with why). */
type Slot = { readonly card: Card | null; readonly error: string };

interface Tile {
  readonly id: string;
  readonly title: string;
  readonly path: string;
  readonly slot: Slot;
}

const READING: Slot = { card: null, error: '' };

function why(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

/** The home page: one card per area, each with its count and what wants a look. Nothing is changed here. */
@Component({
  selector: 'sc-overview-page',
  imports: [RouterLink],
  templateUrl: './overview-page.html',
  styleUrl: './overview-page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class OverviewPage {
  private readonly engine = inject(Engine);
  private readonly store = inject(SkillsStore);

  private readonly skills = signal<Slot>(READING);
  private readonly agents = signal<Slot>(READING);
  private readonly commands = signal<Slot>(READING);
  private readonly hooks = signal<Slot>(READING);
  private readonly memory = signal<Slot>(READING);
  private readonly permissions = signal<Slot>(READING);
  private readonly plugins = signal<Slot>(READING);
  private readonly servers = signal<Slot>(READING);
  private readonly projects = signal<Slot>(READING);
  private readonly setup = signal<Slot>(READING);

  protected readonly tiles = computed<Tile[]>(() => [
    { id: 'setup', title: 'Your setup', path: '/setup', slot: this.setup() },
    { id: 'skills', title: 'Skills', path: '/skills', slot: this.skills() },
    {
      id: 'board',
      title: 'Workflow',
      path: '/workflow',
      slot: { card: boardCard(this.store.skills()), error: '' },
    },
    { id: 'agents', title: 'Agents', path: '/agents', slot: this.agents() },
    { id: 'commands', title: 'Commands', path: '/commands', slot: this.commands() },
    { id: 'hooks', title: 'Hooks', path: '/hooks', slot: this.hooks() },
    { id: 'memory', title: 'Memory & rules', path: '/memory', slot: this.memory() },
    {
      id: 'permissions',
      title: 'Permissions',
      path: '/permissions',
      slot: this.permissions(),
    },
    { id: 'plugins', title: 'Plugins', path: '/plugins', slot: this.plugins() },
    { id: 'servers', title: 'MCP servers', path: '/servers', slot: this.servers() },
    { id: 'projects', title: 'Projects', path: '/projects', slot: this.projects() },
  ]);
  protected readonly looks = computed(() =>
    this.tiles().reduce((n, t) => n + (t.slot.card?.lines.filter((l) => l.look).length ?? 0), 0),
  );

  private readonly load = oneAtATime(() => this.read());

  constructor() {
    effect(() => {
      this.store.changed();
      void this.load();
    });
  }

  private async read(): Promise<void> {
    await Promise.all([
      this.fill(this.skills, () =>
        this.engine.call<SkillInventory>('skills.inventory').then(skillsCard),
      ),
      this.fill(this.agents, () => this.parts('agents')),
      this.fill(this.commands, () => this.parts('commands')),
      this.fill(this.hooks, () => this.engine.call<HookList>('hooks.list').then(hooksCard)),
      this.fill(this.memory, () => this.engine.call<MemoryList>('memory.list').then(memoryCard)),
      this.fill(this.permissions, () =>
        this.engine.call<PermissionList>('permissions.list').then(permissionsCard),
      ),
      this.fill(this.plugins, () =>
        this.engine.call<PluginInfo[]>('plugins.list').then(pluginsCard),
      ),
      this.fill(this.servers, () =>
        this.engine.call<ServersList>('servers.list').then(serversCard),
      ),
      this.fill(this.setup, () => this.engine.call<SetupView>('setup.view').then(setupCard)),
      this.fill(this.projects, () =>
        this.engine.call<ProjectList>('projects.list').then((l) => projectsCard(l)),
      ),
    ]);
  }

  private parts(kind: 'agents' | 'commands'): Promise<Card> {
    return this.engine
      .call<PartList>('parts.list', { kind })
      .then((l) => partsCard(l, KIND_WORDS[kind]));
  }

  private async fill(slot: WritableSignal<Slot>, read: () => Promise<Card>): Promise<void> {
    try {
      slot.set({ card: await read(), error: '' });
    } catch (e) {
      slot.set({ card: null, error: why(e) });
    }
  }
}
