import { InventorySkill } from '../../core/skill-inventory-models';

/** One skill as skills.inventory returns it, for tests; `over` replaces any field. */
export function skill(name: string, over: Partial<InventorySkill> = {}): InventorySkill {
  return {
    ref: `C:\\Users\\u\\.claude\\skills#${name}`,
    name,
    description: `What ${name} does`,
    tokens: 20,
    hidden: false,
    listed: '',
    path: `C:\\Users\\u\\.claude\\skills\\${name}`,
    applies: 'global',
    via: 'own',
    plugin: '',
    repo: '',
    linked_from: '',
    project: '',
    project_name: '',
    switch: { state: 'on', off_in: [], on_in: [], user_in: [] },
    set: null,
    plugin_on: null,
    plugin_differs: [],
    board_id: `id-${name}`,
    verdict: null,
    checked_at: null,
    usage: null,
    made: { kind: 'made', source: '', url: '', reason: 'No copy found.', by_hand: false },
    install: null,
    ...over,
  };
}
