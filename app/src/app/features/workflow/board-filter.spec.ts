import { SkillSummary } from '../../core/models';
import { fromOptions, matches, whereOptions } from './board-filter';

function skill(name: string, origin: Record<string, unknown>): SkillSummary {
  return {
    id: name,
    name,
    description: '',
    origin_type: 'claude-code',
    origin_ref: name,
    origin,
    stage: 'imported',
    created_at: '',
    updated_at: '',
    latest_version: null,
    latest_check: null,
    latest_pipeline: null,
  };
}

const own = skill('tidy', { applies: 'global', via: 'own' });
const plug = skill('deep-plan', { applies: 'global', via: 'plugin', plugin: 'deep-plan@pl' });
const proj = skill('rota', { applies: 'project', project: 'C:\\Repos\\RotasAI', via: 'project' });
const gh = skill('pdf', { type: 'github', owner: 'anthropics', repo: 'skills' });
const all = [own, plug, proj, gh];
const none = { text: '', where: '', from: '' };

describe('board filter', () => {
  it('should keep every skill when nothing is chosen', () => {
    expect(all.filter((s) => matches(s, none))).toEqual(all);
  });

  it('should keep only the skills that apply where chosen', () => {
    expect(all.filter((s) => matches(s, { ...none, where: 'global' }))).toEqual([own, plug]);
    expect(all.filter((s) => matches(s, { ...none, where: 'project:C:\\Repos\\RotasAI' }))).toEqual(
      [proj],
    );
    expect(all.filter((s) => matches(s, { ...none, where: 'none' }))).toEqual([gh]);
  });

  it('should keep only the skills that came from the chosen place, combined with the other filters', () => {
    expect(all.filter((s) => matches(s, { ...none, from: 'plugin' }))).toEqual([plug]);
    expect(all.filter((s) => matches(s, { ...none, where: 'global', from: 'own' }))).toEqual([own]);
  });

  it('should match typed text against the labels too', () => {
    expect(all.filter((s) => matches(s, { ...none, text: 'rotasai' }))).toEqual([proj]);
    expect(all.filter((s) => matches(s, { ...none, text: 'plugin: deep' }))).toEqual([plug]);
  });

  it('should offer only the choices some skill has, Global first and the rest last', () => {
    expect(whereOptions(all).map((o) => [o.value, o.label, o.count])).toEqual([
      ['global', 'Global', 2],
      ['project:C:\\Repos\\RotasAI', 'RotasAI', 1],
      ['none', 'Not loaded by Claude Code', 1],
    ]);
    expect(fromOptions(all).map((o) => o.value)).toEqual(['own', 'plugin', 'project', 'github']);
  });
});
