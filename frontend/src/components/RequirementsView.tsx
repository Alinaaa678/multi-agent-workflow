import { useEffect, useMemo, useState } from 'react';
import {
  exportPrdDocument,
  getDesignSpec,
  getDiscussionRun,
  getPrdDocument,
  getVisualization,
  listDiscussionRuns,
  refineDesignContract,
  reviewDesignSemantics,
  updatePrdDocument,
  type DiscussionRun,
  type DiscussionSignoff,
  type PrdDocument,
  type RequirementItem,
  type VisualizationData,
} from '../api/workbenchApi';
import {
  narrativeForDiscussionStage,
  narrativeForDiscussionStatus,
} from '../constants/naturalLanguage';
import type { DataSource } from '../types/task';

interface Props {
  apiBase: string;
  source: DataSource;
  selectedRunId: string;
  onSelectRun: (runId: string) => void;
  onCreateTaskRun: (runId: string) => void;
}

interface DesignReview {
  structural_status?: string;
  semantic_status?: string;
  checks?: { check_id: string; status: string; detail: string }[];
  failed_checks?: string[];
  assumptions?: { field: string; source: string; detail: string }[];
  summary?: string;
  semantic_review?: {
    summary?: string;
    review_source?: string;
    reviewed_at?: string;
    reviewed_sha256?: string;
    signoffs?: DiscussionSignoff[];
    risks?: string[];
  };
}

interface PrdEditorState {
  title: string;
  constraints: string;
  problem: string;
  assumptions: string;
  proposal: string;
  openQuestions: string;
  requirements: RequirementItem[];
}

type WorkspaceTab = 'document' | 'discussion' | 'design';

const PROPOSAL_LABELS: Record<string, string> = {
  title: '方案名称', background: '背景', summary: '方案说明', objectives: '产品目标',
  mvp: 'MVP 范围', scope_in: '首期包含', scope_out: '首期不做', key_flows: '核心流程',
  privacy_and_security: '隐私与安全', architecture: '技术方案', risks: '风险与应对',
  risk: '风险', level: '等级', mitigation: '应对措施', validation_plan: '验证计划',
  hypotheses: '待验证假设', experiments: '验证方式', success_metrics: '成功指标',
  exit_criteria: '调整条件', open_questions: '开放问题',
};

function asText(value: string | string[] | undefined): string {
  return Array.isArray(value) ? value.join('\n') : value ?? '';
}

function asList(value: string | string[] | undefined): string[] {
  return Array.isArray(value) ? value : asText(value).split('\n').map((item) => item.trim()).filter(Boolean);
}

function sourceLabel(source: string): string {
  const labels: Record<string, string> = {
    llm: '真实模型讨论',
    'user-edit': '用户修订',
    'local-heuristic': '离线规则讨论',
    'local-offline-fallback': '离线规则讨论',
  };
  return labels[source] || source || '未记录';
}

function statusLabel(status: string): string {
  return { CONFIRMED: '已确认', IN_REVIEW: '讨论中', DRAFT: '草稿' }[status] || status;
}

function proposalText(proposal: Record<string, unknown>): string {
  const entries = Object.entries(proposal);
  if (entries.length === 1 && entries[0][0] === 'summary') return String(entries[0][1] ?? '');
  return JSON.stringify(proposal, null, 2);
}

function editorFromPrd(prd: PrdDocument): PrdEditorState {
  return {
    title: prd.title,
    constraints: prd.overview.constraints,
    problem: prd.overview.problem,
    assumptions: prd.overview.assumptions.join('\n'),
    proposal: proposalText(prd.proposal),
    openQuestions: prd.open_questions.join('\n'),
    requirements: prd.requirements.map((item) => ({
      ...item,
      acceptance: asList(item.acceptance),
      constraints: asList(item.constraints),
    })),
  };
}

function scalarText(value: unknown): string {
  if (value === null || value === undefined || value === '') return '未填写';
  if (typeof value === 'boolean') return value ? '是' : '否';
  return String(value);
}

function ProposalValue({ value }: { value: unknown }) {
  if (Array.isArray(value)) {
    if (!value.length) return <p className="prd-empty-inline">暂无</p>;
    return (
      <ul className="prd-proposal-list">
        {value.map((item, index) => (
          <li key={index}>
            {item && typeof item === 'object' && !Array.isArray(item) ? (
              <div className="prd-proposal-object">
                {Object.entries(item).map(([key, nested]) => (
                  <div key={key}>
                    <strong>{PROPOSAL_LABELS[key] || key}</strong>
                    {nested && typeof nested === 'object'
                      ? <ProposalValue value={nested} />
                      : <p>{scalarText(nested)}</p>}
                  </div>
                ))}
              </div>
            ) : scalarText(item)}
          </li>
        ))}
      </ul>
    );
  }
  if (value && typeof value === 'object') {
    return (
      <div className="prd-proposal-fields">
        {Object.entries(value).map(([key, nested]) => (
          <section key={key}>
            <h4>{PROPOSAL_LABELS[key] || key}</h4>
            <ProposalValue value={nested} />
          </section>
        ))}
      </div>
    );
  }
  return <p className="prd-proposal-text">{scalarText(value)}</p>;
}

function ProposalView({ proposal }: { proposal: Record<string, unknown> }) {
  if (!Object.keys(proposal).length) return <p className="empty-state">尚未形成产品方案。</p>;
  return <div className="prd-proposal"><ProposalValue value={proposal} /></div>;
}

function downloadFile(filename: string, mime: string, content: string) {
  const url = URL.createObjectURL(new Blob([content], { type: mime }));
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 0);
}

export function RequirementsView({
  apiBase,
  source,
  selectedRunId,
  onSelectRun,
  onCreateTaskRun,
}: Props) {
  const isReal = source === 'real';
  const [runs, setRuns] = useState<DiscussionRun[]>([]);
  const [detail, setDetail] = useState<DiscussionRun | null>(null);
  const [prd, setPrd] = useState<PrdDocument | null>(null);
  const [designSpec, setDesignSpec] = useState<Record<string, unknown> | null>(null);
  const [visualization, setVisualization] = useState<VisualizationData | null>(null);
  const [activeTab, setActiveTab] = useState<WorkspaceTab>('document');
  const [reviewing, setReviewing] = useState<'refine' | 'review' | null>(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [query, setQuery] = useState('');
  const [priority, setPriority] = useState('all');
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [editor, setEditor] = useState<PrdEditorState | null>(null);
  const [saving, setSaving] = useState(false);
  const [exporting, setExporting] = useState<'markdown' | 'json' | null>(null);
  const loading = isReal && Boolean(selectedRunId) && detail?.run_id !== selectedRunId && !error;

  useEffect(() => {
    if (!isReal) return undefined;
    const controller = new AbortController();
    void listDiscussionRuns(apiBase, controller.signal)
      .then((data) => {
        setRuns(data.runs ?? []);
        if (!selectedRunId && data.runs?.length) onSelectRun(data.runs[0].run_id);
      })
      .catch((caught: unknown) => {
        if (!controller.signal.aborted) setError(caught instanceof Error ? caught.message : String(caught));
      });
    return () => controller.abort();
  }, [apiBase, isReal, onSelectRun, selectedRunId]);

  useEffect(() => {
    if (!isReal || !selectedRunId) return undefined;
    const controller = new AbortController();
    void Promise.all([
      getDiscussionRun(apiBase, selectedRunId, controller.signal),
      getPrdDocument(apiBase, selectedRunId, controller.signal),
      getDesignSpec(apiBase, selectedRunId, controller.signal).catch(() => null),
      getVisualization(apiBase, selectedRunId, controller.signal),
    ])
      .then(([detailData, prdData, specData, visualData]) => {
        if (controller.signal.aborted) return;
        setDetail(detailData.run);
        setPrd(prdData.prd);
        setDesignSpec(specData?.design_spec ?? null);
        setVisualization(visualData);
        setExpanded(new Set(prdData.prd.requirements.map((item) => item.req_id)));
        setEditor(null);
        setActiveTab('document');
        setError('');
        setNotice('');
      })
      .catch((caught: unknown) => {
        if (!controller.signal.aborted) {
          setError(caught instanceof Error ? caught.message : String(caught));
          setDetail(null);
          setPrd(null);
        }
      });
    return () => controller.abort();
  }, [apiBase, isReal, selectedRunId]);

  const board = detail?.blackboard;
  const r1 = board?.r1 ?? null;
  const contract = (designSpec?.contract ?? {}) as Record<string, unknown>;
  const designReview = (designSpec?.design_review ?? null) as DesignReview | null;
  const designDecisions = Array.isArray(designSpec?.design_decisions) ? designSpec.design_decisions.length : 0;
  const unresolvedDisambiguation = (
    (designSpec?.disambiguation as { unresolved?: unknown[] } | undefined)?.unresolved ?? []
  ).length;
  const contractCount = (key: string) => {
    const value = contract[key];
    if (Array.isArray(value)) return `${value.length} 项`;
    if (value && typeof value === 'object') return `${Object.keys(value).length} 项`;
    return '待补全';
  };
  const priorities = useMemo(
    () => Array.from(new Set(prd?.requirements.map((item) => item.priority).filter(Boolean) ?? [])),
    [prd],
  );
  const filteredRequirements = useMemo(() => {
    if (!prd) return [];
    const keyword = query.trim().toLowerCase();
    return prd.requirements.filter((item) => {
      if (priority !== 'all' && item.priority !== priority) return false;
      if (!keyword) return true;
      return `${item.req_id} ${item.description} ${asText(item.acceptance)}`.toLowerCase().includes(keyword);
    });
  }, [prd, priority, query]);
  const editorDirty = useMemo(
    () => Boolean(prd && editor && JSON.stringify(editor) !== JSON.stringify(editorFromPrd(prd))),
    [editor, prd],
  );

  const handleSemanticReview = async () => {
    if (!selectedRunId || !r1) return;
    setReviewing('review');
    setError('');
    try {
      const result = await reviewDesignSemantics(apiBase, selectedRunId);
      setDesignSpec(result.design_spec);
      setNotice('语义评审结果已更新，请查看评审证据与剩余风险。');
    } catch (caught: unknown) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setReviewing(null);
    }
  };

  const handleRefineDesign = async () => {
    if (!selectedRunId || !r1) return;
    setReviewing('refine');
    setError('');
    try {
      await refineDesignContract(apiBase, selectedRunId);
      const reviewed = await reviewDesignSemantics(apiBase, selectedRunId);
      setDesignSpec(reviewed.design_spec);
      setNotice('设计规格已细化并完成新一轮语义评审。');
    } catch (caught: unknown) {
      setError(caught instanceof Error ? caught.message : String(caught));
      try {
        const latest = await getDesignSpec(apiBase, selectedRunId);
        setDesignSpec(latest.design_spec);
      } catch {
        // 保留原始错误，避免二次读取错误覆盖细化失败原因。
      }
    } finally {
      setReviewing(null);
    }
  };

  const handleExport = async (format: 'markdown' | 'json') => {
    if (!selectedRunId || !prd) return;
    setExporting(format);
    setError('');
    try {
      const artifact = await exportPrdDocument(apiBase, selectedRunId, format);
      downloadFile(artifact.filename, artifact.mime, artifact.content);
      setNotice(`已下载 ${artifact.filename}`);
    } catch (caught: unknown) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setExporting(null);
    }
  };

  const updateRequirement = (index: number, changes: Partial<RequirementItem>) => {
    setEditor((current) => current ? {
      ...current,
      requirements: current.requirements.map((item, itemIndex) => itemIndex === index ? { ...item, ...changes } : item),
    } : current);
  };

  const addRequirement = () => {
    setEditor((current) => {
      if (!current) return current;
      const largest = current.requirements.reduce((value, item) => {
        const match = item.req_id.match(/(\d+)$/);
        return Math.max(value, match ? Number(match[1]) : 0);
      }, 0);
      return {
        ...current,
        requirements: [...current.requirements, {
          req_id: `R${largest + 1}`,
          description: '',
          priority: 'P1',
          acceptance: [],
          constraints: [],
          status: r1 ? 'CONFIRMED' : 'IN_REVIEW',
        }],
      };
    });
  };

  const handleSave = async () => {
    if (!prd || !editor || !selectedRunId) return;
    setSaving(true);
    setError('');
    try {
      const result = await updatePrdDocument(apiBase, selectedRunId, {
        expected_revision: prd.revision,
        title: editor.title,
        overview: {
          constraints: editor.constraints,
          problem: editor.problem,
          assumptions: asList(editor.assumptions),
        },
        proposal: editor.proposal,
        requirements: editor.requirements,
        open_questions: asList(editor.openQuestions),
        note: '你在需求工作区保存修订',
      });
      setDetail(result.run);
      setPrd(result.prd);
      setEditor(null);
      setNotice(`修改已保存为 r${result.prd.revision}，旧设计评审已失效。`);
      const latestSpec = await getDesignSpec(apiBase, selectedRunId).catch(() => null);
      setDesignSpec(latestSpec?.design_spec ?? null);
    } catch (caught: unknown) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setSaving(false);
    }
  };

  if (!isReal) {
    return (
      <div className="requirements-workspace">
        <div className="stage-panel-head">
          <h2>需求与方案</h2>
          <p>把讨论结果整理成可阅读、可修改、可下载的产品需求文档。</p>
        </div>
        <div className="source-note sim">当前是演示快照，不包含真实讨论。切换到「真实接口」即可查看项目需求文档。</div>
        <div className="prd-empty-guide">
          <h3>三步得到你的需求文档</h3>
          <ol>
            <li>在「项目主理人」中描述想做的产品和约束。</li>
            <li>让四位评审完成讨论、质疑与方案整合。</li>
            <li>回到这里检查、修改并下载需求文档。</li>
          </ol>
        </div>
      </div>
    );
  }

  return (
    <div className="requirements-workspace">
      <div className="requirements-title-row">
        <div className="stage-panel-head">
          <h2>需求与方案 · 产品需求文档</h2>
          <p>先看懂产品要做什么，再决定是否进入开发。所有修改都会保留为新版本。</p>
        </div>
        {prd && <span className={`badge ${prd.status === 'CONFIRMED' ? 'ready' : 'local'}`}>{statusLabel(prd.status)} · r{prd.revision}</span>}
      </div>

      <div className="requirement-select-bar">
        <label htmlFor="discussion-select">选择项目</label>
        <select id="discussion-select" value={selectedRunId} onChange={(event) => onSelectRun(event.target.value)}>
          <option value="">请选择讨论运行</option>
          {runs.map((run) => <option key={run.run_id} value={run.run_id}>{run.idea} · {run.run_id}</option>)}
        </select>
        {selectedRunId && detail && (
          <button type="button" className="btn" onClick={() => onCreateTaskRun(selectedRunId)} disabled={!r1} title={r1 ? '使用当前已确认需求进入开发阶段' : '生成需求定稿后才能进入开发'}>
            进入开发阶段
          </button>
        )}
      </div>

      {error && <div className="alert error" role="alert"><strong>操作未完成：</strong>{error}</div>}
      {notice && (
        <div className="alert success-alert prd-notice" role="status">
          <span>{notice}</span>
          <button type="button" className="text-link" onClick={() => setNotice('')}>知道了</button>
        </div>
      )}
      {loading && <div className="prd-loading" role="status">正在整理项目文档…</div>}

      {detail && prd && !loading && (
        <>
          <nav className="prd-tabs" aria-label="需求与方案内容导航">
            <button type="button" className={activeTab === 'document' ? 'active' : ''} aria-current={activeTab === 'document' ? 'page' : undefined} onClick={() => setActiveTab('document')}>需求文档 <span>{prd.requirements.length}</span></button>
            <button type="button" className={activeTab === 'discussion' ? 'active' : ''} aria-current={activeTab === 'discussion' ? 'page' : undefined} onClick={() => setActiveTab('discussion')}>讨论证据 <span>{board?.claims?.length ?? 0}</span></button>
            <button type="button" className={activeTab === 'design' ? 'active' : ''} aria-current={activeTab === 'design' ? 'page' : undefined} onClick={() => setActiveTab('design')}>技术说明 <span>{designSpec ? '已生成' : '待生成'}</span></button>
          </nav>

          {activeTab === 'document' && (
            <div className="prd-document-layout">
              <main className="prd-document" aria-label="产品需求文档正文">
                <header className="prd-document-header">
                  <div>
                    <span className="prd-document-kicker">PRODUCT REQUIREMENTS DOCUMENT</span>
                    <h3>{prd.title}</h3>
                    <p>{prd.overview.problem || '尚未形成问题定义，可在编辑模式中补充。'}</p>
                  </div>
                  {!editor && (
                    <div className="prd-document-actions">
                      <button type="button" className="btn" onClick={() => { setEditor(editorFromPrd(prd)); setNotice(''); }}>编辑文档</button>
                      <button type="button" className="btn primary" onClick={() => void handleExport('markdown')} disabled={Boolean(exporting)}>{exporting === 'markdown' ? '正在生成…' : '下载文档'}</button>
                      <button type="button" className="btn ghost" onClick={() => void handleExport('json')} disabled={Boolean(exporting)} title="下载结构化 JSON 数据">{exporting === 'json' ? '生成中…' : 'JSON'}</button>
                    </div>
                  )}
                </header>

                <div className="prd-meta-strip">
                  <span>版本 <strong>r{prd.revision}</strong></span>
                  <span>来源 <strong>{sourceLabel(prd.generation_source)}</strong></span>
                  <span>需求 <strong>{prd.requirements.length} 项</strong></span>
                  {prd.r1_id && <span>需求定稿 <strong>已生成</strong></span>}
                </div>

                {editor ? (
                  <div className="prd-editor">
                    <div className="prd-editor-toolbar">
                      <div><strong>编辑模式</strong><span>{editorDirty ? '有未保存修改' : '内容与当前版本一致'}</span></div>
                      <div className="btn-row">
                        <button type="button" className="btn" onClick={() => setEditor(null)} disabled={saving}>取消</button>
                        <button type="button" className="btn primary" onClick={() => void handleSave()} disabled={saving || !editorDirty}>{saving ? '正在保存…' : '保存为新版本'}</button>
                      </div>
                    </div>
                    <div className="field">
                      <label htmlFor="prd-title">项目名称或想法</label>
                      <input id="prd-title" value={editor.title} onChange={(event) => setEditor({ ...editor, title: event.target.value })} />
                    </div>
                    <div className="grid-2">
                      <div className="field"><label htmlFor="prd-problem">要解决的问题</label><textarea id="prd-problem" value={editor.problem} onChange={(event) => setEditor({ ...editor, problem: event.target.value })} /></div>
                      <div className="field"><label htmlFor="prd-constraints">约束与目标</label><textarea id="prd-constraints" value={editor.constraints} onChange={(event) => setEditor({ ...editor, constraints: event.target.value })} /></div>
                    </div>
                    <div className="field"><label htmlFor="prd-assumptions">关键假设（每行一条）</label><textarea id="prd-assumptions" value={editor.assumptions} onChange={(event) => setEditor({ ...editor, assumptions: event.target.value })} /></div>
                    <div className="field"><label htmlFor="prd-proposal">产品方案（保留结构化 JSON，或填写普通文本）</label><textarea id="prd-proposal" className="prd-proposal-editor" value={editor.proposal} onChange={(event) => setEditor({ ...editor, proposal: event.target.value })} /></div>

                    <section className="prd-edit-requirements">
                      <div className="prd-section-heading"><div><h4>功能需求</h4><p>每条需求都要有可检查的验收条件。</p></div><button type="button" className="btn" onClick={addRequirement}>添加需求</button></div>
                      {editor.requirements.map((item, index) => (
                        <div className="prd-requirement-editor" key={`${item.req_id}-${index}`}>
                          <div className="prd-requirement-editor-head">
                            <div className="field"><label htmlFor={`req-id-${index}`}>编号</label><input id={`req-id-${index}`} value={item.req_id} onChange={(event) => updateRequirement(index, { req_id: event.target.value })} /></div>
                            <div className="field"><label htmlFor={`req-priority-${index}`}>优先级</label><select id={`req-priority-${index}`} value={item.priority || 'P1'} onChange={(event) => updateRequirement(index, { priority: event.target.value })}>{!['P0', 'P1', 'P2'].includes(item.priority || '') && <option value={item.priority}>{item.priority}</option>}<option value="P0">P0 · 必须</option><option value="P1">P1 · 重要</option><option value="P2">P2 · 可选</option></select></div>
                            <button type="button" className="btn danger" onClick={() => { if (window.confirm(`确认移除需求 ${item.req_id}？保存后会生成新版本。`)) setEditor({ ...editor, requirements: editor.requirements.filter((_, itemIndex) => itemIndex !== index) }); }}>移除</button>
                          </div>
                          <div className="field"><label htmlFor={`req-description-${index}`}>需求描述</label><textarea id={`req-description-${index}`} value={item.description} onChange={(event) => updateRequirement(index, { description: event.target.value })} /></div>
                          <div className="grid-2">
                            <div className="field"><label htmlFor={`req-acceptance-${index}`}>验收条件（每行一条）</label><textarea id={`req-acceptance-${index}`} value={asText(item.acceptance)} onChange={(event) => updateRequirement(index, { acceptance: event.target.value.split('\n') })} /></div>
                            <div className="field"><label htmlFor={`req-constraints-${index}`}>需求约束（每行一条）</label><textarea id={`req-constraints-${index}`} value={asText(item.constraints)} onChange={(event) => updateRequirement(index, { constraints: event.target.value.split('\n') })} /></div>
                          </div>
                        </div>
                      ))}
                    </section>
                    <div className="field"><label htmlFor="prd-open-questions">开放问题（每行一条）</label><textarea id="prd-open-questions" value={editor.openQuestions} onChange={(event) => setEditor({ ...editor, openQuestions: event.target.value })} /></div>
                    <p className="hint">保存会生成 r{prd.revision + 1} 并记录当前版本；如果其他人已先保存，系统会提示冲突而不会覆盖。</p>
                  </div>
                ) : (
                  <>
                    <section className="prd-doc-section">
                      <h4>项目概述</h4>
                      <dl className="prd-overview-list">
                        <div><dt>项目想法</dt><dd>{prd.overview.idea}</dd></div>
                        <div><dt>约束与目标</dt><dd>{prd.overview.constraints || '未填写'}</dd></div>
                        <div><dt>问题定义</dt><dd>{prd.overview.problem || '尚未形成'}</dd></div>
                      </dl>
                      <h5>关键假设</h5>
                      {prd.overview.assumptions.length ? <ul>{prd.overview.assumptions.map((item, index) => <li key={index}>{item}</li>)}</ul> : <p>暂无关键假设。</p>}
                    </section>

                    <section className="prd-doc-section">
                      <div className="prd-section-heading"><div><h4>产品方案</h4><p>范围、流程、风险与验证方式。</p></div></div>
                      <ProposalView proposal={prd.proposal} />
                    </section>

                    <section className="prd-doc-section prd-requirements-section">
                      <div className="prd-section-heading"><div><h4>功能需求</h4><p>搜索关键词，或按优先级查看；点击需求可展开或收起。</p></div><span className="badge neutral">{filteredRequirements.length} / {prd.requirements.length} 项</span></div>
                      <div className="prd-requirement-tools">
                        <div className="field prd-search"><label htmlFor="requirement-search">搜索需求</label><input id="requirement-search" type="search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="输入编号、功能或验收关键词" /></div>
                        <div className="field"><label htmlFor="priority-filter">优先级</label><select id="priority-filter" value={priority} onChange={(event) => setPriority(event.target.value)}><option value="all">全部优先级</option>{priorities.map((item) => <option key={item} value={item}>{item}</option>)}</select></div>
                        <button type="button" className="btn prd-expand-button" onClick={() => setExpanded(expanded.size === prd.requirements.length ? new Set() : new Set(prd.requirements.map((item) => item.req_id)))}>{expanded.size === prd.requirements.length ? '全部收起' : '全部展开'}</button>
                      </div>
                      <div className="prd-requirement-list">
                        {filteredRequirements.map((item) => {
                          const isOpen = expanded.has(item.req_id);
                          return (
                            <details className="prd-requirement" key={item.req_id} open={isOpen} onToggle={(event) => { const open = event.currentTarget.open; setExpanded((current) => { const next = new Set(current); if (open) next.add(item.req_id); else next.delete(item.req_id); return next; }); }}>
                              <summary><span className="prd-req-id">{item.req_id}</span><span className="prd-req-description">{item.description}</span><span className={`badge ${item.priority === 'P0' ? 'real offline' : item.priority === 'P1' ? 'info' : 'neutral'}`}>{item.priority || '未分级'}</span></summary>
                              <div className="prd-requirement-body">
                                <h5>验收条件</h5>
                                <ol className="prd-acceptance-list">{asList(item.acceptance).map((acceptance, index) => <li key={index}>{acceptance}</li>)}</ol>
                                {asList(item.constraints).length > 0 && <><h5>需求约束</h5><ul>{asList(item.constraints).map((constraint, index) => <li key={index}>{constraint}</li>)}</ul></>}
                                <p className="hint">状态：{statusLabel(item.status || 'IN_REVIEW')}</p>
                              </div>
                            </details>
                          );
                        })}
                      </div>
                      {!filteredRequirements.length && <div className="empty-state"><p>没有符合当前条件的需求。</p><button type="button" className="text-link" onClick={() => { setQuery(''); setPriority('all'); }}>清除筛选</button></div>}
                    </section>

                    <section className="prd-doc-section">
                      <h4>开放问题</h4>
                      {prd.open_questions.length ? <ul className="prd-open-questions">{prd.open_questions.map((item, index) => <li key={index}>{item}</li>)}</ul> : <p>暂无开放问题。</p>}
                    </section>
                  </>
                )}
              </main>

              <aside className="prd-side-panel" aria-label="文档信息与版本记录">
                <section>
                  <h3>阅读指南</h3>
                  <p>优先检查 P0 需求和验收条件。开放问题没有答案时，不应急着进入开发。</p>
                </section>
                <section>
                  <h3>当前状态</h3>
                  <dl className="kv"><dt>文档状态</dt><dd>{statusLabel(prd.status)}</dd><dt>当前版本</dt><dd>r{prd.revision}</dd><dt>确认方式</dt><dd>{prd.generation_source === 'user-edit' ? '你保存修订' : `${prd.confirmed_by.length} 位评审达成一致`}</dd><dt>最后更新</dt><dd>{prd.edited_at || prd.updated_at || '未记录'}</dd></dl>
                </section>
                <details className="prd-versions" open={prd.versions.length > 1}>
                  <summary>版本记录 <span>{prd.versions.length}</span></summary>
                  <ol>{prd.versions.map((version, index) => <li key={`${version.revision}-${version.r1_id || index}`}><div><strong>r{version.revision}</strong><span className={index === 0 ? 'current-version' : ''}>{index === 0 ? '当前' : '历史'}</span></div><p>{version.note || '版本快照'}</p><small>{sourceLabel(version.generation_source)} · {version.edited_at || '时间未记录'}</small>{version.r1_id && <code>{version.r1_id}</code>}</li>)}</ol>
                </details>
              </aside>
            </div>
          )}

          {activeTab === 'discussion' && (
            <div className="prd-secondary-view">
              <div className="requirement-summary">
                <div className="metric"><strong>{narrativeForDiscussionStage(detail.stage)}</strong><span>当前阶段</span></div>
                <div className="metric"><strong>{narrativeForDiscussionStatus(detail.status)}</strong><span>运行状态</span></div>
                <div className="metric"><strong>{detail.round ?? 0} / {detail.max_rounds ?? '—'}</strong><span>讨论轮次</span></div>
                <div className="metric"><strong>{board?.claims?.length ?? 0}</strong><span>独立观点</span></div>
              </div>

              <section className="requirement-section">
                <div className="prd-section-heading"><div><h3>四个角色的独立观点</h3><p>这些观点是方案的证据来源，不是 PRD 正文。</p></div></div>
                {board?.claims?.length ? <div className="discussion-card-grid">{board.claims.map((claim) => <article className="discussion-card" key={claim.claim_id}><span>{claim.role}</span><h4>{claim.claim}</h4><p>{claim.reason || '未记录理由'}</p>{claim.evidence && <small>依据：{claim.evidence}</small>}</article>)}</div> : <p className="empty-state">尚未进行独立发散。</p>}
              </section>

              <section className="requirement-section">
                <h3>异议与决定</h3>
                <div className="requirement-grid">
                  <div><b>异议处理</b>{board?.objections?.length ? <ul>{board.objections.map((item) => <li key={item.objection_id}><strong>{item.objection_id} · {item.content}</strong><br />{item.status || '未记录状态'}{item.response ? ` · ${item.response}` : ''}</li>)}</ul> : <p>暂无异议记录。</p>}</div>
                  <div><b>讨论决定</b>{board?.decisions?.length ? <ul>{board.decisions.map((item, index) => <li key={item.decision_id ?? index}>{item.decided_by ? `${item.decided_by}：` : ''}{item.content}{item.response && <><br />回应：{item.response}</>}</li>)}</ul> : <p>暂无决定记录。</p>}</div>
                </div>
              </section>

              <section className="requirement-section">
                <h3>评审达成一致</h3>
                {board?.signoffs?.length ? <div className="stances">{board.signoffs.map((item, index) => { const cls = item.stance === 'Agree' ? 'agree' : item.stance === 'Disagree' ? 'disagree' : item.stance === 'Conditional' ? 'conditional' : 'pending'; return <div className={`stance ${cls}`} key={index}><div className="stance-head"><b>{item.role}</b><span className={`badge ${cls === 'agree' ? 'ready' : cls === 'disagree' ? 'real offline' : cls === 'conditional' ? 'local' : 'neutral'}`}>{item.stance === 'Agree' ? '赞同' : item.stance === 'Disagree' ? '反对' : item.stance === 'Conditional' ? '有条件赞同' : item.stance}</span></div><small>{item.reason || '未给出理由'}</small></div>; })}</div> : <p className="empty-state">尚无角色表态。</p>}
                <p className="hint">需求定稿由四位评审达成一致后生成；你之后编辑的内容会明确标为「你的修订」，不会伪装成评审的新确认。</p>
              </section>

              <section className="requirement-section">
                <h3>讨论演化与质量评分</h3>
                <div className="requirement-grid">
                  <div><b>观点与异议变化</b>{visualization?.visual_history.length ? <ul className="plain-list">{visualization.visual_history.map((item) => <li key={item.change_id}><strong>{item.change_id} · {item.action}</strong>：{item.reason || '未记录原因'}<br /><span className="muted">观点 +{item.added_claims?.length ?? 0} / -{item.removed_claims?.length ?? 0}；异议 +{item.added_objections?.length ?? 0} / -{item.removed_objections?.length ?? 0}</span></li>)}</ul> : <p>尚未记录变化。</p>}</div>
                  <div><b>质量评分（每项 5 分）</b>{visualization?.scorecard.length ? <ul className="plain-list">{visualization.scorecard.map((item, index) => <li key={`${item.stage}-${item.dimension}-${index}`}><strong>{item.stage} · {item.dimension}：{item.score}/5</strong><br /><span className="muted">{item.reason}</span></li>)}</ul> : <p>尚未执行共识评分。</p>}</div>
                  <div><b>动态澄清历史</b>{visualization?.clarification_history.length ? <ul className="plain-list">{visualization.clarification_history.map((item) => <li key={item.round}><strong>第 {item.round} 轮 · {item.generation_source || '来源未记录'}</strong><br />回答：{item.answer || '本轮仅生成问题'}<br />问题：{item.questions.join('；') || '无'}</li>)}</ul> : <p>尚未发起动态澄清。</p>}</div>
                </div>
              </section>
              {detail.failure && <div className="alert error">讨论失败：{detail.failure.message || '未知原因'}（{detail.failure.stage || detail.stage}）</div>}
            </div>
          )}

          {activeTab === 'design' && (
            <div className="prd-secondary-view">
              <section className="requirement-section">
                <div className="prd-section-heading"><div><h3>技术说明</h3><p>这是给开发人员看的接口与数据约束，不影响阅读上方需求文档。</p></div><span className={`badge ${designReview?.structural_status === 'PASSED' ? 'ready' : 'local'}`}>{designReview?.structural_status === 'PASSED' ? '结构通过' : '待检查'}</span></div>
                {designSpec ? (
                  <>
                    <div className="spec-outline" aria-label="设计规格摘要">
                      {[['operations', '接口操作'], ['errors', '错误码'], ['field_bounds', '字段边界'], ['response_envelope', '响应结构'], ['data_model', '数据模型'], ['nonfunctional', '非功能约束']].map(([key, label]) => <div className="spec-outline-item" key={key}><span className="count">{contractCount(key).replace(' 项', '')}</span><b>{label}</b><small>{contractCount(key)}</small></div>)}
                      <div className="spec-outline-item" key="design_decisions"><span className="count">{designDecisions}</span><b>消歧裁决</b><small>{unresolvedDisambiguation ? `${unresolvedDisambiguation} 项待人确认` : '确定性裁决已生成'}</small></div>
                    </div>
                    {designReview && <div className="design-review-panel"><div className="card-head"><div><h3>结构检查与语义评审</h3><p>{designReview.summary}</p></div></div><p className={`source-note ${designReview.semantic_status === 'PASSED' ? 'real' : 'sim'}`}>{designReview.semantic_status === 'PASSED' ? '四角色语义评审通过' : '语义评审尚未通过；结构正确不代表业务设计已经合理。'}</p><div className="btn-row"><button type="button" className="btn" onClick={() => void handleRefineDesign()} disabled={Boolean(reviewing) || !r1}>{reviewing === 'refine' ? '正在细化与复审…' : '细化契约并复审'}</button><button type="button" className="btn" onClick={() => void handleSemanticReview()} disabled={Boolean(reviewing) || !r1}>{reviewing === 'review' ? '正在评审…' : '重新执行语义评审'}</button></div><p className="hint">这两个操作会调用已配置的真实模型，可能产生模型费用；未启用模型时会明确保持待审。</p><ul className="plain-list">{designReview.checks?.map((item) => <li key={item.check_id}><strong>{item.status === 'PASS' ? '通过' : '未通过'} · {item.check_id}</strong><br />{item.detail}</li>)}</ul>{!!designReview.assumptions?.length && <details><summary>查看 {designReview.assumptions.length} 项默认边界假设</summary><ul className="plain-list">{designReview.assumptions.map((item) => <li key={item.field}><strong>{item.field}</strong>：{item.detail}</li>)}</ul></details>}{designReview.semantic_review && <details open={designReview.semantic_status === 'PASSED'}><summary>语义评审证据 · {designReview.semantic_review.review_source || '来源未记录'}</summary><p>{designReview.semantic_review.summary || '未提供评审摘要'}</p><ul className="plain-list">{designReview.semantic_review.signoffs?.map((item) => <li key={item.role}><strong>{item.role} · {item.stance}</strong>：{item.reason || '未给出理由'}</li>)}{designReview.semantic_review.risks?.map((item, index) => <li key={index}>风险：{item}</li>)}</ul>{designReview.semantic_review.reviewed_sha256 && <p className="muted">被评审内容哈希：{designReview.semantic_review.reviewed_sha256}</p>}</details>}</div>}
                    <details className="raw-spec"><summary>查看原始技术数据（{Object.keys(designSpec).length} 个顶层字段）</summary><pre className="spec-pre">{JSON.stringify(designSpec, null, 2)}</pre></details>
                  </>
                ) : <p className="empty-state">当前版本尚未生成技术说明。已确认的需求定稿可进入开发阶段，或由技术角色继续细化。</p>}
              </section>
            </div>
          )}
        </>
      )}
      {!loading && !detail && !error && <div className="empty-state">请选择一个真实讨论项目，或先到「项目主理人」创建项目。</div>}
    </div>
  );
}
