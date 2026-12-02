import { useState, type FormEvent } from 'react';
import type { ConversationMessage, DiscussionMessageReceipt, DiscussionMessageRequest, DiscussionRun, RoundtableAction } from '../api/workbenchApi';
import { narrativeForDiscussionStage, narrativeForDiscussionStatus } from '../constants/naturalLanguage';
import { DISCUSSION_PHASES, SEATS, phaseIndexForStage } from '../constants/discussion';

interface Props {
  discussion: DiscussionRun | null;
  designSpec: Record<string, unknown> | null;
  chatDraft: string;
  onChatDraftChange: (value: string) => void;
  messages: ConversationMessage[];
  onSend: (runId: string, request: DiscussionMessageRequest) => Promise<DiscussionMessageReceipt>;
  onStep: () => void;
  onContinue: () => void;
  onRecover: () => void;
  stepping: boolean;
  stepError: string;
  onOpenRequirements: () => void;
}

const ACTION_LABELS: Record<RoundtableAction, string> = {
  call_on: '点名发言',
  follow_up: '追问观点',
  demand_evidence: '要求举证',
  debate: '让两位 Agent 辩论',
};
const ACTIONS = Object.keys(ACTION_LABELS) as RoundtableAction[];
const FINISHED = new Set(['COMPLETED', 'STOPPED', 'BLOCKED']);

const EXECUTION_STAGES = new Set([
  'INTAKE', 'DIVERGE', 'CLUSTER', 'CRITIQUE', 'EVALUATE', 'PROPOSAL_REVIEW',
  'HUMAN_CONFIRMATION', 'DESIGN_SPEC', 'COMPLETED',
]);

export function RoundTableView({
  discussion, designSpec, chatDraft, onChatDraftChange, messages, onSend, onStep, onContinue, onRecover, stepping, stepError, onOpenRequirements,
}: Props) {
  const [action, setAction] = useState<RoundtableAction | null>(null);
  const [target, setTarget] = useState('');
  const [opponent, setOpponent] = useState('');
  const [refId, setRefId] = useState('');
  const [sending, setSending] = useState(false);
  const [receipt, setReceipt] = useState('');
  const [sendError, setSendError] = useState('');
  const isExecutionStage = Boolean(discussion && EXECUTION_STAGES.has(discussion.stage));
  // 空讨论与 WAITING_* / STOPPED 等控制态保持“非阶段”状态，不能回退成阶段 A。
  const phase = isExecutionStage ? phaseIndexForStage(discussion?.stage) : { current: -1, done: 0 };
  const signoffs = discussion?.blackboard?.signoffs ?? [];
  const claims = discussion?.blackboard?.claims ?? [];
  const objections = discussion?.blackboard?.objections ?? [];
  const hasOpenObjections = objections.some((item) => item.status === 'open');
  const reviewItems = objections.filter((item) => item.status === 'open' || item.guidance).sort((left, right) => (
    Number(right.status === 'open') - Number(left.status === 'open') || Number(right.severity === 'high') - Number(left.severity === 'high')
  ));
  const canReconsider = discussion?.scenario === 'normal' && discussion.status === 'STOPPED'
    && discussion.stage === 'EVALUATE' && (discussion.round ?? 5) < 5;
  const canRetry = discussion?.scenario === 'normal' && discussion.status === 'BLOCKED';
  const canContinueWithGuidance = discussion?.scenario === 'normal' && discussion.status === 'READY'
    && discussion.stage === 'EVALUATE' && hasOpenObjections;
  const active = Boolean(discussion && !FINISHED.has(discussion.status));
  const allowsReference = action === 'follow_up' || action === 'demand_evidence';
  const reference = allowsReference ? claims.find((claim) => claim.claim_id === refId) : undefined;
  const canSend = active && Boolean(chatDraft.trim()) && (
    !action || (Boolean(target) && (action !== 'debate' || (Boolean(opponent) && opponent !== target)))
  );
  const replies = new Map((discussion?.events ?? []).flatMap((event) => {
    const id = event.payload?.message_id;
    return id && event.payload?.responses?.length ? [[id, event.payload.responses] as const] : [];
  }));
  const contract = (designSpec?.contract ?? {}) as Record<string, unknown>;
  const count = (key: string) => {
    const value = contract[key];
    if (Array.isArray(value)) return value.length;
    return value && typeof value === 'object' ? Object.keys(value).length : 0;
  };

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!discussion || !canSend || sending) return;
    const content = chatDraft.trim();
    const request: DiscussionMessageRequest = action ? {
      action, text: content, target_role: target,
      ...(action === 'debate' ? { opponent_role: opponent } : {}),
      ...(reference ? { ref_id: reference.claim_id } : {}),
    } : { text: content };
    setSending(true);
    setSendError('');
    setReceipt('');
    try {
      const queued = await onSend(discussion.run_id, request);
      setReceipt(`已收到，将在下一阶段边界应用。待应用 ${queued.pending_count} 条（${queued.message_id}）。`);
    } catch (caught) {
      setSendError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setSending(false);
    }
  }

  return (
    <>
      <div className="page-head">
        <div className="page-head-text">
          <h2>需求讨论 · 八阶段看板</h2>
          <p>
            多角色按 A—H 推进：独立发散、结构化批判、共识评价、agent 互相确认。全程不设审批门；
            你随时可以在右侧圆桌插话、点名或要求举证，流程不会因等待你而暂停。
          </p>
        </div>
        <div className="page-head-actions">
          <span className={`badge ${discussion ? 'info' : 'neutral'}`}>
            <i />
            {discussion ? `${discussion.run_id} · ${narrativeForDiscussionStatus(discussion.status)}` : '尚未创建讨论运行'}
          </span>
          <button
            type="button"
            className="btn"
            onClick={onStep}
            disabled={discussion?.status !== 'READY' || discussion.stage === 'HUMAN_CONFIRMATION' || stepping}
          >
            {stepping ? '正在推进…' : '推进一阶段'}
          </button>
          {canContinueWithGuidance && (
            <button type="button" className="btn primary" disabled={stepping || sending} onClick={onContinue}>让 Agent 拟方案并继续</button>
          )}
          {(canReconsider || canRetry) && (
            <button type="button" className="btn primary" disabled={stepping} onClick={onRecover}>
              {stepping ? '处理中…' : canRetry ? '重试当前阶段' : '让 Agent 拟方案并复议'}
            </button>
          )}
          <button type="button" className="btn" onClick={onOpenRequirements}>查看需求与方案 →</button>
        </div>
      </div>

      <div className="phase-rail" aria-label="讨论八阶段进度">
        {DISCUSSION_PHASES.map((item, index) => {
          const state = index < phase.done ? 'done' : index === phase.current && phase.current < DISCUSSION_PHASES.length ? 'active' : '';
          return (
            <div className="phase-rail-wrap" key={item.code} style={{ display: 'contents' }}>
              <div className={`phase-rail-step ${state}`}>
                <i>{item.code}</i>
                <b>{item.name}</b>
              </div>
              {index < DISCUSSION_PHASES.length - 1 && <span className="phase-rail-line" aria-hidden="true" />}
            </div>
          );
        })}
      </div>

      <div className="metrics">
        <div className="metric"><span>当前阶段</span><strong>{discussion ? narrativeForDiscussionStage(discussion.stage) : '—'}</strong></div>
        <div className="metric"><span>批判轮次</span><em>{discussion ? `${discussion.round ?? 0} / ${discussion.max_rounds ?? '—'}` : '—'}</em></div>
        <div className="metric"><span>独立观点</span><em>{claims.length}</em></div>
        <div className="metric"><span>异议 / 已回应</span><em>{objections.length} / {objections.filter((item) => item.response).length}</em></div>
        <div className="metric"><span>角色表态</span><em>{signoffs.length} / {SEATS.length}</em></div>
      </div>

      {stepError && <p className="alert error" role="alert">{stepError}</p>}
      {discussion?.status === 'BLOCKED' && discussion.failure?.message && (
        <p className="alert blocked">当前阶段出错。{discussion.failure.message}</p>
      )}
      {discussion?.status === 'STOPPED' && hasOpenObjections && (
        <p className="alert blocked">本轮讨论已用完，仍有异议待处理。{canReconsider ? '你可以请 Agent 提出方案并加审一轮。' : ''}</p>
      )}
      <div className="roundtable">
        <section className="card">
          <div className="card-head">
            <div>
              <h3>圆桌 · 多 agent 与用户同场</h3>
              <p>指令和插话将在下一阶段边界应用。</p>
            </div>
          </div>

          <div className="roundtable-seats" aria-label="圆桌席位">
            {SEATS.map((seat, index) => {
              const stance = signoffs.find((item) => item.role === seat.name);
              const stanceClass = !stance ? 'pending' : stance.stance === 'Agree' ? 'agree' : stance.stance === 'Disagree' ? 'disagree' : 'conditional';
              return (
                <div className={`seat${index === 0 && discussion ? ' speaking' : ''}`} key={seat.id}>
                  <span className="seat-avatar" style={{ background: seat.color }}>{seat.name.slice(0, 1)}</span>
                  <b>{seat.name}</b>
                  <small>{seat.hint}</small>
                  {stance && <span className={`badge ${stanceClass === 'agree' ? 'ready' : stanceClass === 'disagree' ? 'real offline' : 'local'}`}>{stance.stance}</span>}
                </div>
              );
            })}
          </div>

          <div className="chat-log" aria-label="讨论记录">
            {claims.length === 0 && messages.length === 0 && (
              <div className="chat-msg system">
                <span className="chat-msg-avatar">系</span>
                <div className="chat-msg-body">讨论尚未开始。到「项目主理人」提交想法后，这里会按阶段显示各角色的观点、异议与表态。</div>
              </div>
            )}
            {claims.slice(-6).map((claim) => {
              const seat = SEATS.find((item) => item.name === claim.role);
              return (
                <div className="chat-msg" key={claim.claim_id}>
                  <span className="chat-msg-avatar" style={{ background: seat?.color }}>{claim.role.slice(0, 1)}</span>
                  <div className="chat-msg-body">
                    <b>{claim.role}</b>
                    {claim.claim}
                    {claim.reason ? <div className="muted">理由：{claim.reason}</div> : null}
                    {claim.round ? <time>第 {claim.round} 轮</time> : null}
                  </div>
                </div>
              );
            })}
            {objections.slice(-3).map((item) => (
              <div className="chat-msg" key={item.objection_id}>
                <span className="chat-msg-avatar chat-critic-avatar">质</span>
                <div className="chat-msg-body">
                  <b>异议 · {item.raised_by}</b>
                  {item.content}
                  {item.response ? <div className="muted">回应：{item.response}</div> : null}
                </div>
              </div>
            ))}
            {[...messages].reverse().map((message) => (
              <div key={message.message_id}>
                <div className="chat-msg">
                  <span className="chat-msg-avatar chat-user-avatar" aria-hidden="true">用</span>
                  <div className="chat-msg-body">
                    <b>用户 · {message.action && (message.action !== 'follow_up' || message.target_role) ? ACTION_LABELS[message.action] : '插话'}</b>
                    {message.target_role && <div className="muted">{message.target_role}{message.opponent_role ? ` ↔ ${message.opponent_role}` : ''}{message.ref_id ? ` · ${message.ref_id}` : ''}</div>}
                    <div>{message.content}</div>
                    <span className={`badge ${message.consumed_at ? 'ready' : 'local'}`}>
                      {message.consumed_at ? (discussion?.blackboard?.r1 && message.applied_to ? `已应用 · ${message.applied_to}` : '已应用于讨论') : '待应用'}
                    </span>
                  </div>
                </div>
                {replies.get(message.message_id)?.map((reply) => (
                  <div className="chat-msg" key={reply.role}>
                    <span className="chat-msg-avatar" style={{ background: SEATS.find((seat) => seat.name === reply.role)?.color }} aria-hidden="true">
                      {reply.role.slice(0, 1)}
                    </span>
                    <div className="chat-msg-body">
                      <b>{reply.role}{reply.generation_source === 'local-offline-fallback' ? ' · 本地规则' : ''}</b>
                      <div>{reply.error ? `回复失败：${reply.error}` : reply.reply}</div>
                    </div>
                  </div>
                ))}
              </div>
            ))}
          </div>

          <form className="roundtable-composer" onSubmit={(event) => void submit(event)}>
            <div className="chat-tools" role="group" aria-label="圆桌操作">
              <button type="button" className={`btn sm${!action ? ' primary' : ''}`} aria-pressed={!action}
                disabled={!active || sending} onClick={() => setAction(null)}>插话</button>
              {ACTIONS.map((item) => (
                <button key={item} type="button" className={`btn sm${action === item ? ' primary' : ''}`}
                  disabled={!active || sending} aria-pressed={action === item} onClick={() => setAction(item)}>
                  {ACTION_LABELS[item]}
                </button>
              ))}
            </div>
            {action && (
              <div className="roundtable-targets">
                <label>目标角色
                  <select value={target} disabled={!active || sending} onChange={(event) => setTarget(event.target.value)}>
                    <option value="">选择角色</option>
                    {SEATS.map((seat) => <option key={seat.id}>{seat.name}</option>)}
                  </select>
                </label>
                {action === 'debate' && (
                  <label>另一位角色
                    <select value={opponent} disabled={!active || sending} onChange={(event) => setOpponent(event.target.value)}>
                      <option value="">选择另一位角色</option>
                      {SEATS.map((seat) => <option key={seat.id} disabled={seat.name === target}>{seat.name}</option>)}
                    </select>
                  </label>
                )}
                {allowsReference && claims.length > 0 && (
                  <label>引用观点
                    <select value={reference?.claim_id ?? ''} disabled={!active || sending} onChange={(event) => {
                      const id = event.target.value;
                      setRefId(id);
                      const claim = claims.find((item) => item.claim_id === id);
                      if (claim) setTarget(claim.role);
                    }}>
                      <option value="">不指定观点</option>
                      {claims.map((claim) => (
                        <option key={claim.claim_id} value={claim.claim_id}>{claim.claim_id} · {claim.role}</option>
                      ))}
                    </select>
                  </label>
                )}
              </div>
            )}
            <div className="chat-input">
              <textarea aria-label="圆桌插话" placeholder="输入问题或补充" value={chatDraft}
                onChange={(event) => onChatDraftChange(event.target.value)} disabled={!active || sending} rows={2} />
              <button type="submit" className="btn primary" disabled={!canSend || sending}>{sending ? '发送中…' : '发送'}</button>
            </div>
            {receipt && <p className="roundtable-receipt" role="status">{receipt}</p>}
            {sendError && <p className="alert error" role="alert">{sendError}</p>}
            {discussion && !active && <p className="composer-hint">讨论已结束，可查看历史消息。</p>}
          </form>
        </section>

        <aside style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          {reviewItems.length > 0 && (
            <section className="card card-pad" aria-label="异议处理">
              <div className="card-head">
                <div>
                  <h3>异议处理</h3>
                  <p>架构师拟方案，提出异议的角色负责复核。你可以补充想要的功能和使用范围。</p>
                </div>
              </div>
              <div className="objection-guidance-list">
                {reviewItems.map((item) => (
                  <article className="objection-guidance" key={item.objection_id}>
                    <div className="objection-guidance-heading">
                      <strong>{item.raised_by}</strong>
                      <span className={`badge ${item.status === 'open' ? 'local' : 'ready'}`}>
                        {item.status === 'open' ? (item.severity === 'high' ? '高影响 · 待复核' : '待复核') : '已复核'}
                      </span>
                    </div>
                    {item.guidance ? (
                      <>
                        <p>{item.guidance.plain_summary}</p>
                        <dl>
                          <dt>{item.guidance.generation_source === 'llm' ? '架构师建议' : '本地参考建议'}</dt><dd>{item.guidance.proposal}</dd>
                          <dt>上线前要核实</dt><dd>{item.guidance.check}</dd>
                        </dl>
                        <details><summary>查看原异议</summary><p>{item.content}</p></details>
                      </>
                    ) : <p>{item.content}</p>}
                    {item.response && <p className="muted">{item.response}</p>}
                  </article>
                ))}
              </div>
            </section>
          )}
          <section className="card card-pad">
            <div className="card-head" style={{ marginBottom: 8 }}>
              <h3>本轮议题</h3>
              <span className="badge neutral">黑板</span>
            </div>
            {(discussion?.blackboard?.open_questions?.length ?? 0) === 0
              ? <p className="muted" style={{ margin: 0 }}>暂无未决问题</p>
              : (
                <ul className="plain-list" style={{ fontSize: 12.5, lineHeight: 1.8 }}>
                  {discussion?.blackboard?.open_questions?.map((item, index) => <li key={index}>{item}</li>)}
                </ul>
              )}
          </section>

          <section className="card card-pad">
            <div className="card-head" style={{ marginBottom: 8 }}>
              <h3>设计规格细化进度</h3>
              <span className="badge neutral">阶段一终点</span>
            </div>
            <dl className="kv">
              <dt>需求条目</dt><dd>{discussion?.blackboard?.requirements_draft?.requirements?.length ?? discussion?.blackboard?.r1?.requirements.length ?? 0} 条</dd>
              <dt>接口 / 错误码</dt><dd>{designSpec ? `${count('operations')} 项 / ${count('errors')} 项` : '待补全'}</dd>
              <dt>字段边界 / 数据模型</dt><dd>{designSpec ? `${count('field_bounds')} 项 / ${count('data_model')} 项` : '待补全'}</dd>
              <dt>响应结构 / 非功能</dt><dd>{designSpec ? `${count('response_envelope')} 块 / ${count('nonfunctional')} 项` : '待补全'}</dd>
            </dl>
          </section>
        </aside>
      </div>
    </>
  );
}
