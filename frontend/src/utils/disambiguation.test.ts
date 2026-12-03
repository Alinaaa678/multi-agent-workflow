import { describe, expect, it } from 'vitest';
import { formatDecisionValue, readDisambiguation } from './disambiguation';

describe('readDisambiguation', () => {
  it('reads decisions and unresolved items from a design spec', () => {
    const result = readDisambiguation({
      design_decisions: [{
        decision_id: 'DD-01',
        category: 'permission_scope',
        applies_to: ['R1', 'R2'],
        question: '权限主体如何统一？',
        resolution: 'permission_matrix',
        value: { manage: '管理员' },
        source: 'rule:permission_scope.default',
        confidence: 'default',
        overridable: true,
      }],
      disambiguation: {
        unresolved: [{
          category: 'permission_conflict',
          applies_to: ['R2'],
          rule: 'R1',
          detail: '任意成员与仅自己相关冲突。',
        }],
        summary: { decisions: 1, unresolved: 1 },
      },
    });

    expect(result.decisions).toHaveLength(1);
    expect(result.decisions[0].decision_id).toBe('DD-01');
    expect(result.decisions[0].applies_to).toEqual(['R1', 'R2']);
    expect(result.unresolved[0].category).toBe('permission_conflict');
    expect(result.summary).toEqual({
      decisions: 1,
      unresolved: 1,
      categories: ['permission_scope'],
    });
  });

  it('ignores malformed decisions and missing fields', () => {
    const result = readDisambiguation({
      design_decisions: [null, {}, { decision_id: 'DD-02', category: 'state_scope' }],
      disambiguation: { unresolved: 'not-a-list' },
    });

    expect(result.decisions).toHaveLength(1);
    expect(result.decisions[0].decision_id).toBe('DD-02');
    expect(result.decisions[0].applies_to).toEqual([]);
    expect(result.unresolved).toEqual([]);
  });

  it('handles a missing design spec', () => {
    expect(readDisambiguation(null)).toEqual({
      decisions: [],
      unresolved: [],
      summary: { decisions: 0, unresolved: 0, categories: [] },
    });
  });
});

describe('formatDecisionValue', () => {
  it('formats primitives and objects', () => {
    expect(formatDecisionValue(null)).toBe('未记录');
    expect(formatDecisionValue('管理员')).toBe('管理员');
    expect(formatDecisionValue(404)).toBe('404');
    expect(formatDecisionValue({ manage: '管理员' })).toContain('"manage": "管理员"');
  });
});
