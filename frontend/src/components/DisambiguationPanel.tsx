import { formatDecisionValue, readDisambiguation } from '../utils/disambiguation';

export function DisambiguationPanel({ designSpec }: {
  designSpec: Record<string, unknown> | null | undefined;
}) {
  const { decisions, unresolved } = readDisambiguation(designSpec);
  if (!decisions.length && !unresolved.length) return null;

  return (
    <section className="card disambiguation-panel" aria-label="确定性消歧裁决">
      <div className="card-head">
        <div>
          <h3>确定性消歧裁决</h3>
          <p>R1 进入设计规格时由规则生成；默认裁决可人工覆盖，未决项需要先确认。</p>
        </div>
        <span className={`badge ${unresolved.length ? 'local' : 'ready'}`}>
          {decisions.length} 条裁决 / {unresolved.length} 条待确认
        </span>
      </div>

      {unresolved.length > 0 && (
        <div className="alert error">
          <strong>以下歧义尚未唯一确定，进入细化前需要人工确认：</strong>
          <ul className="plain-list">
            {unresolved.map((item, index) => (
              <li key={`${item.category}-${index}`}>
                <strong>{item.category || '未分类歧义'} · {item.applies_to.join('、') || '未标注需求'}</strong>
                <br />
                {item.detail || item.rule || '未提供说明'}
              </li>
            ))}
          </ul>
        </div>
      )}

      {decisions.length > 0 && (
        <div className="decision-grid">
          {decisions.map((decision) => (
            <article className="decision-card" key={decision.decision_id}>
              <div className="decision-head">
                <strong>{decision.decision_id} · {decision.category || '未分类'}</strong>
                <span className={`badge ${decision.confidence === 'default' ? 'local' : 'ready'}`}>
                  {decision.confidence || 'default'}
                </span>
              </div>
              <p>{decision.question || '未记录问题'}</p>
              <p className="muted">
                适用需求：{decision.applies_to.join('、') || '未标注'}；裁决：{decision.resolution || '未记录'}
              </p>
              <pre className="decision-value">{formatDecisionValue(decision.value)}</pre>
              <p className="muted">
                来源：{decision.source || '未记录'}{decision.overridable ? '；可覆盖' : ''}
              </p>
            </article>
          ))}
        </div>
      )}
    </section>
  );
}
