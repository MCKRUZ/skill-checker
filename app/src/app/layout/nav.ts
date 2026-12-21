/** The sidebar's pages, in groups, and how its folded state is remembered between runs. */

export interface NavItem {
  readonly path: string;
  readonly label: string;
  readonly icon: string;
}

export interface NavGroup {
  readonly id: string;
  readonly label: string;
  readonly items: readonly NavItem[];
}

/** Icon paths (24x24, stroke). */
export const ICONS = {
  flow: 'M4 6h5v5H4zM15 13h5v5h-5zM9 8.5h3.5a2 2 0 0 1 2 2V13',
  find: 'M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM20 20l-4-4',
  tools: 'M14.7 6.3a4 4 0 0 0-5.4 5.4L4 17v3h3l5.3-5.3a4 4 0 0 0 5.4-5.4l-2.5 2.5-2.4-.6-.6-2.4z',
  skills: 'M12 4v11M7 10l5 5 5-5M5 20h14',
  settings:
    'M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM4 12h2M18 12h2M12 4v2M12 18v2M6.3 6.3l1.4 1.4M16.3 16.3l1.4 1.4M6.3 17.7l1.4-1.4M16.3 7.7l1.4-1.4',
  recipes: 'M6 4h9l3 3v13H6zM9 10h6M9 14h6M9 18h3',
  plugins: 'M9 3v5M15 3v5M6 8h12v4a6 6 0 0 1-12 0zM12 18v3',
  servers: 'M4 4h16v7H4zM4 13h16v7H4zM8 7.5h1M8 16.5h1',
  fold: 'M15 6l-6 6 6 6M5 4v16',
  unfold: 'M9 6l6 6-6 6M19 4v16',
  chevron: 'M8 10l4 4 4-4',
  projects: 'M3 7h6l2 2h10v10H3zM3 7V5h6l2 2',
  overview: 'M4 4h7v7H4zM13 4h7v4h-7zM13 10h7v10h-7zM4 13h7v7H4z',
  agents: 'M12 4a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7zM5 20a7 7 0 0 1 14 0',
  commands: 'M4 5h16v14H4zM8 10l2.5 2L8 14M13 14h3',
  hooks: 'M13 3L5 14h6l-1 7 8-11h-6z',
  memory: 'M6 4h10a2 2 0 0 1 2 2v14H8a2 2 0 0 1-2-2zM6 18a2 2 0 0 1 2-2h10M10 8h5',
  permissions: 'M12 3l7 3v5c0 4.5-3 8.5-7 10-4-1.5-7-5.5-7-10V6zM9 12l2 2 4-4',
  profiles: 'M12 3l9 5-9 5-9-5zM3 13l9 5 9-5M3 17.5l9 5 9-5',
  usage: 'M4 20h16M7 16v-5M12 16V6M17 16v-8',
  setup: 'M4 12h3l3-7 4 14 3-7h3',
  insights:
    'M9 18h6M10 21h4M12 3a6 6 0 0 0-4 10.5c.7.7 1 1.5 1 2.5h6c0-1 .3-1.8 1-2.5A6 6 0 0 0 12 3z',
} as const;

export const NAV_GROUPS: readonly NavGroup[] = [
  {
    id: 'core',
    label: 'Core',
    items: [
      { path: '/overview', label: 'Overview', icon: ICONS.overview },
      { path: '/setup', label: 'Your setup', icon: ICONS.setup },
      { path: '/projects', label: 'Projects', icon: ICONS.projects },
      { path: '/workflow', label: 'Workflow', icon: ICONS.flow },
      { path: '/discover', label: 'Find & import', icon: ICONS.find },
    ],
  },
  {
    id: 'claude',
    label: 'Claude Code',
    items: [
      { path: '/skills', label: 'Skills', icon: ICONS.skills },
      { path: '/agents', label: 'Agents', icon: ICONS.agents },
      { path: '/commands', label: 'Commands', icon: ICONS.commands },
      { path: '/hooks', label: 'Hooks', icon: ICONS.hooks },
      { path: '/memory', label: 'Memory & rules', icon: ICONS.memory },
      { path: '/permissions', label: 'Permissions', icon: ICONS.permissions },
      { path: '/plugins', label: 'Plugins', icon: ICONS.plugins },
      { path: '/servers', label: 'MCP servers', icon: ICONS.servers },
      { path: '/profiles', label: 'Profiles', icon: ICONS.profiles },
    ],
  },
  {
    id: 'checking',
    label: 'Checking',
    items: [
      { path: '/tools', label: 'Tools', icon: ICONS.tools },
      { path: '/recipes', label: 'Tool recipes', icon: ICONS.recipes },
    ],
  },
  {
    id: 'insights',
    label: 'Insights',
    items: [
      { path: '/usage', label: 'Usage', icon: ICONS.usage },
      { path: '/insights', label: 'Insights report', icon: ICONS.insights },
    ],
  },
];

export const SETTINGS_ITEM: NavItem = {
  path: '/settings',
  label: 'Settings',
  icon: ICONS.settings,
};

/** What the sidebar remembers: whether it is folded to icons, and which groups are closed. */
export interface NavMemory {
  readonly folded: boolean;
  readonly closed: readonly string[];
}

const KEY = 'skillcheck.nav';

/** The remembered state; a missing or unreadable record means everything open. */
export function loadNav(storage: Pick<Storage, 'getItem'> | null): NavMemory {
  const none: NavMemory = { folded: false, closed: [] };
  try {
    const raw = storage?.getItem(KEY);
    if (!raw) return none;
    const data = JSON.parse(raw) as Partial<NavMemory>;
    return {
      folded: data.folded === true,
      closed: Array.isArray(data.closed) ? data.closed.filter((c) => typeof c === 'string') : [],
    };
  } catch {
    return none;
  }
}

export function saveNav(storage: Pick<Storage, 'setItem'> | null, memory: NavMemory): void {
  try {
    storage?.setItem(KEY, JSON.stringify(memory));
  } catch {
    // Storage full or blocked: the sidebar still works, it just won't remember.
  }
}

/** The closed groups after opening or closing one. */
export function toggled(closed: readonly string[], id: string): readonly string[] {
  return closed.includes(id) ? closed.filter((c) => c !== id) : [...closed, id];
}
