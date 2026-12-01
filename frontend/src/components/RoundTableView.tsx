/**
 * 需求讨论页（阶段一 A—H 看板 + 可真实参与的圆桌）
 *
 * 圆桌不再是占位：用户可以随时补充想法，也可以点名发言、追问、要求举证、
 * 发起辩论。这些指令非阻塞，统一在阶段边界被后端应用。
 */

import { useEffect, useMemo, useRef, useState } from 'react';
import type { ConversationMessage, DiscussionRun, RoundtableAction } from '../api/workbenchApi';
import { narrativeForDiscussionStage, narrativeForDiscussionStatus } from '../constants/naturalLanguage';
import { DISCUSSION_PHASES, SEATS, phaseIndexForStage } from '../constants/discussion';

interface Props {
  discussion: DiscussionRun | null;
  designSpec: Record<string, unknown> | null;
  messages: ConversationMessage[];
  chatDraft: string;
  chatSending: boolean;
  chatNotice: string;
  onChatDraftChange: (value: string) => void;
  onSendMessage: (content: string) => void;
  onRoundtableAction: (action: RoundtableAction, content: string, targetRole?: string) => void;
  onOpenRequirements: () => void;
  onOpenDiscussion: () => void;
}

const EXECUTION_STAGES = new Set([
  'INTAKE', 'DIVERGE', 'CLUSTER', 'CRITIQUE', 'EVALUATE', 'PROPOSAL_REVIEW',
  'HUMAN_CONFIRMATION', 'DESIGN_SPEC', 'COMPLETED',
]);

const TOOL_ACTIONS: { action: RoundtableAction; label: string; hint: string; content: string }[] = [
  { action: 'call_on', label: '点名发言', hint: '指定一个角色补充观点', content: '请补充你的观点。' },
  { action: 'follow_up', label: '追问观点', hint: '让某个角色补充证据和例子', content: '请补充可检验的证据和具体例子。' },
  { action: 'demand_evidence', label: '要求举证', hint: '对当前观点提出质疑并要求证据', content: '请给出可验证的证据，不能只下结论。' },
  { action: 'debate', label: '发起辩论', hint: '让两个角色就分歧正面交锋', content: '请针对当前范围判断展开辩论。' },
];

const ACTION_LABEL: Record<string, string> = {
  call_on: '点名发言',
  follow_up: '追问观点',
  demand_evidence: '要求举证',
  debate: '发起辩论',
};

const STANCE_LABEL: Record<string, string> = {
  Agree: '赞同',
  Disagree: '反对',
  Conditional: '有条件',
};

function roundtableLabel(message: ConversationMessage): string {
  if (message.kind === 'roundtable') return ACTION_LABEL[message.action ?? ''] ?? '圆桌指令';
  return '补充';
}

export function RoundTableView({
  discussion,
  designSpec,
  messages,
  chatDraft,
  chatSending,
  chatNotice,
  onChatDraftChange,
  onSendMessage,
  onRoundtableAction,
  onOpenRequirements,
  onOpenDiscussion,
}: Props) {
  const [targetRole, setTargetRole] = useState('产品经理');
  const logRef = useRef<HTMLDivElement>(null);
  const isExecutionStage = Boolean(discussion && EXECUTION_STAGES.has(discussion.stage));
  const phase = isExecutionStage ? phaseIndexForStage(discussion?.stage) : { current: -1, done: 0 };
  const signoffs = discussion?.blackboard?.signoffs ?? [];
  const claims = discussion?.blackboard?.claims ?? [];
  const objections = discussion?.blackboard?.objections ?? [];
  const openQuestions = discussion?.blackboard?.open_questions ?? [];
  const requirementCount = discussion?.blackboard?.requirements_draft?.requirements?.length
    ?? discussion?.blackboard?.r1?.requirements.length ?? 0;
  const contract = (designSpec?.contract ?? {}) as Record<string, unknown>;
  const count = (key: string) => {
    const value = contract[key];
    if (Array.isArray(value)) return value.length;
    return value && typeof value === 'object' ? Object.keys(value).length : 0;
  };
  const orderedMessages = useMemo(
    () => [...messages].sort((a, b) => a.created_at.localeCompare(b.created_at)),
    [messages],
  );
  const userMessages = orderedMessages;

  useEffect(() => {
    const node = logRef.current;
    if (node) node.scrollTop = node.scrollHeight;
  }, [claims.length, objections.length, orderedMessages.length]);

  const nextStep = !discussion
    ? {
        title: '还没有讨论项目',
        body: '先到「项目主理人」提交一个想法，四位评审会在这里展开讨论。',
        cta: '去提交想法',
        action: onOpenDiscussion,
      }
    : discussion.blackboard?.r1
      ? {
          title: '需求已经定稿',
          body: '四位评审已达成一致，可以去「需求与方案」查看需求文档，或进入开发阶段。',
          cta: '查看需求与方案',
          action: onOpenRequirements,
        }
      : discussion.stage === 'HUMAN_CONFIRMATION'
        ? {
            title: '评审准备就绪',
            body: '四位评审已经就位，去「项目主理人」点击「评审达成一致」，即可生成需求定稿。',
            cta: '去项目主理人',
            action: onOpenDiscussion,
          }
        : {
            title: '讨论进行中',
            body: '你可以在下方随时补充想法、点名追问；要继续推进讨论，请到「项目主理人」。',
            cta: '去推进讨论',
            action: onOpenDiscussion,
          };

  const send = () => {
    const content = chatDraft.trim();
    if (!content || chatSending || !discussion) return;
    onSendMessage(content);
  };

  const runTool = (action: RoundtableAction, content: string) => {
    if (!discussion || chatSending) return;
    onRoundtableAction(action, content, targetRole);
  };

  return (
    <>
      <div className="page-head">
        <div className="page-head-text">
          <h2>需求讨论 · 见证想法变成需求</h2>
          <p>
            四位评审按 A—H 依次推进：先各自提出观点，再互相质疑、收敛成方案，最后由他们互相确认。
            你可以随时补充想法或点名追问——讨论不会因为等你而停下。
          </p>
        </div>
        <div className="page-head-actions">
          <span className={`badge ${discussion ? 'info' : 'neutral'}`} title={discussion?.run_id}>
            <i />
            {discussion ? narrativeForDiscussionStatus(discussion.status) : '尚未创建讨论运行'}
          </span>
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

      <div className="metrics three">
        <div className="metric"><span>当前阶段</span><strong>{discussion ? narrativeForDiscussionStage(discussion.stage) : '—'}</strong></div>
        <div className="metric"><span>讨论轮次</span><em>{discussion ? `${discussion.round ?? 0} / ${discussion.max_rounds ?? '—'}` : '—'}</em></div>
        <div className="metric"><span>评审进度</span><em>{signoffs.length} / {SEATS.length}</em></div>
      </div>

      <div className="roundtable-guide">
        <div>
          <strong>{nextStep.title}</strong>
          <p>{nextStep.body}</p>
        </div>
        <button type="button" className="btn" onClick={nextStep.action}>{nextStep.cta}</button>
      </div>

      <div className="roundtable">
        <section className="card">
          <div className="card-head">
            <div>
              <h3>讨论圆桌 · 你和四位评审同场</h3>
              <p>下方可以直接补充想法，也可以点名、追问、要求举证或发起辩论。</p>
            </div>
            <span className="badge purple"><i />你可以参与</span>
          </div>

          <div className="roundtable-seats" aria-label="圆桌席位">
            {SEATS.map((seat) => {
              const stance = signoffs.find((item) => item.role === seat.name);
              const stanceKey = stance?.stance ?? '未表态';
              const stanceClass = !stance ? 'pending' : stance.stance === 'Agree' ? 'agree' : stance.stance === 'Disagree' ? 'disagree' : 'conditional';
              return (
                <div className="seat" key={seat.id} title={seat.hint}>
                  <span className="seat-avatar" style={{ background: seat.color }}>{seat.name.slice(0, 1)}</span>
                  <b>{seat.name}</b>
                  <span className={`badge ${stanceClass === 'agree' ? 'ready' : stanceClass === 'disagree' ? 'real offline' : stanceClass === 'conditional' ? 'local' : 'neutral'}`}>
                    {STANCE_LABEL[stanceKey] ?? stanceKey}
                  </span>
                </div>
              );
            })}
          </div>

          <div className="chat-log" ref={logRef} aria-label="讨论记录">
            <div className="chat-log-label">评审们的讨论</div>
            {claims.length === 0 && objections.length === 0 && (
              <div className="chat-msg system">
                <span className="chat-msg-avatar" style={{ background: '#9aa7b8' }}>系</span>
                <div className="chat-msg-body">讨论尚未开始。到「项目主理人」提交想法后，这里会按阶段显示各角色的观点与异议。</div>
              </div>
            )}
            {claims.slice(-6).map((claim) => {
              const seat = SEATS.find((item) => item.name === claim.role);
              return (
                <div className="chat-msg" key={claim.claim_id}>
                  <span className="chat-msg-avatar" style={{ background: seat?.color ?? '#6b7a90' }}>{claim.role.slice(0, 1)}</span>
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
                <span className="chat-msg-avatar" style={{ background: '#b42318' }}>质</span>
                <div className="chat-msg-body">
                  <b>异议 · {item.raised_by}</b>
                  {item.content}
                  {item.response ? <div className="muted">回应：{item.response}</div> : null}
                </div>
              </div>
            ))}

            {userMessages.length > 0 && <div className="chat-log-label">你的参与</div>}
            {userMessages.map((message) => (
              <div className="chat-msg user" key={message.message_id}>
                <span className="chat-msg-avatar" style={{ background: '#047857' }}>你</span>
                <div className="chat-msg-body">
                  <b>{message.kind === 'roundtable' ? `${roundtableLabel(message)}${message.target_role ? ` · ${message.target_role}` : ''}` : '你的补充'}</b>
                  {message.content}
                  <div className="muted">
                    {message.consumed_at ? `已应用到 ${message.applied_to || '讨论'}` : '已收到，将在下一阶段边界应用'}
                  </div>
                </div>
              </div>
            ))}
          </div>

          <div className="chat-input">
            <textarea
              aria-label="圆桌插话"
              placeholder="随时补充：追问观点、质疑并要求举证、补充需求……"
              value={chatDraft}
              onChange={(event) => onChatDraftChange(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'Enter' && !event.shiftKey) {
                  event.preventDefault();
                  send();
                }
              }}
              rows={2}
            />
            <button type="button" className="btn primary" onClick={send} disabled={chatSending || !discussion || !chatDraft.trim()}>
              {chatSending ? '发送中…' : '发送'}
            </button>
          </div>
          <div className="chat-input-hint">Enter 发送 · Shift+Enter 换行</div>

          <div className="chat-tools">
            <span className="chat-tools-title">快捷操作</span>
            <label className="chat-tools-role">
              目标角色
              <select value={targetRole} onChange={(event) => setTargetRole(event.target.value)} disabled={chatSending || !discussion}>
                {SEATS.map((seat) => <option key={seat.id} value={seat.name}>{seat.name}</option>)}
              </select>
            </label>
            {TOOL_ACTIONS.map((tool) => (
              <button
                key={tool.action}
                type="button"
                className="btn sm"
                title={tool.hint}
                disabled={chatSending || !discussion}
                onClick={() => runTool(tool.action, tool.content)}
              >
                {tool.label}
              </button>
            ))}
            <span className="composer-hint">你不响应时，评审们按既定方案继续推进，流程不会卡住。</span>
          </div>
          {chatNotice && <div className="chat-notice" role="status">{chatNotice}</div>}
        </section>

        <aside style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          <section className="card card-pad">
            <div className="card-head" style={{ marginBottom: 8 }}>
              <h3>讨论概况</h3>
            </div>
            <dl className="kv">
              <dt>独立观点</dt><dd>{claims.length} 条</dd>
              <dt>不同意见 / 已回应</dt><dd>{objections.length} / {objections.filter((item) => item.response).length}</dd>
              <dt>待定问题</dt><dd>{openQuestions.length} 个</dd>
            </dl>
            {openQuestions.length > 0 && (
              <ul className="plain-list" style={{ fontSize: 12.5, lineHeight: 1.8, marginTop: 8 }}>
                {openQuestions.map((item, index) => <li key={index}>{item}</li>)}
              </ul>
            )}
          </section>

          <section className="card card-pad">
            <div className="card-head" style={{ marginBottom: 8 }}>
              <h3>规格完成度</h3>
              <span className="badge neutral">阶段一终点</span>
            </div>
            <dl className="kv">
              <dt>需求条目</dt><dd>{requirementCount} 条</dd>
              <dt>功能 / 出错提示</dt><dd>{designSpec ? `${count('operations')} 项 / ${count('errors')} 项` : '待补全'}</dd>
              <dt>输入规则 / 数据结构</dt><dd>{designSpec ? `${count('field_bounds')} 项 / ${count('data_model')} 项` : '待补全'}</dd>
              <dt>返回内容 / 其他要求</dt><dd>{designSpec ? `${count('response_envelope')} 块 / ${count('nonfunctional')} 项` : '待补全'}</dd>
            </dl>
          </section>
        </aside>
      </div>
    </>
  );
}
