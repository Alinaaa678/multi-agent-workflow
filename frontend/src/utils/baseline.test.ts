import { describe, expect, it } from 'vitest';
import { factsFromDesignSpec } from './baseline';

describe('factsFromDesignSpec', () => {
  it('没有规格时不伪造基线', () => {
    expect(factsFromDesignSpec(null)).toBeNull();
  });

  it('读取设计基线及其绑定的 R1 内容哈希', () => {
    const r1Sha256 = 'a'.repeat(64);
    const designSha256 = 'b'.repeat(64);
    const facts = factsFromDesignSpec({
      project_id: 'project-fallback',
      baseline: {
        baseline_id: 'BL-RUN-1-r2',
        project_id: 'project-1',
        revision: 2,
        parent_baseline_id: 'BL-RUN-1',
        r1_version: 'R1',
        r1_id: 'R1-aaaaaaaaaaaa',
        r1_revision: 1,
        parent_r1_id: null,
        r1_sha256: r1Sha256,
        sha256: designSha256,
        confirmed_by: ['产品经理', '质疑者'],
        generation_source: 'llm',
      },
    });

    expect(facts).toMatchObject({
      baselineId: 'BL-RUN-1-r2',
      projectId: 'project-1',
      revision: 2,
      parentId: 'BL-RUN-1',
      r1Version: 'R1',
      r1Id: 'R1-aaaaaaaaaaaa',
      r1Revision: 1,
      r1Sha256,
      sha256: designSha256,
      confirmedBy: ['产品经理', '质疑者'],
      generationSource: 'llm',
    });
    expect(facts?.parentR1Id).toBeUndefined();
  });

  it('兼容只有 phase1_source 的旧规格', () => {
    const facts = factsFromDesignSpec({
      phase1_source: {
        run_id: 'RUN-LEGACY',
        r1_version: 'R1',
        confirmed_by: ['成员 A'],
        generation_source: 'llm',
      },
    });
    expect(facts?.baselineId).toBe('RUN-LEGACY');
    expect(facts?.r1Version).toBe('R1');
    expect(facts?.r1Sha256).toBeUndefined();
    expect(facts?.generationSource).toBe('llm');
  });
});
