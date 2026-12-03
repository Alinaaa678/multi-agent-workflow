# 工作台界面规范

页面布局由 `frontend/src/App.css` 和 `frontend/src/constants/stages.ts` 定义。新增页面时先在 `stages.ts` 登记分组、标题和顺序，再接入 `StageNav` 与页面内容。

## 色彩

色值集中定义在 `App.css` 的 `:root`。正文使用 `--text`，辅助正文使用 `--text-2`，辅助标签使用 `--muted`。页面、卡片和内容分隔分别使用 `--bg`、`--surface` 和 `--line-soft`。

| 语义 | 前景 | 背景 | 边框 | 使用场景 |
|---|---|---|---|---|
| 主操作 | `--primary` / `--primary-ink` | `--primary-soft` | `--primary-border` | 提交按钮、当前页面、键盘焦点 |
| 成功 | `--success` | `--success-bg` | `--success-border` | 已应用、已通过、可用 |
| 警告 | `--warning` | `--warning-bg` | `--warning-border` | 待应用、待检查、模拟来源 |
| 危险 | `--danger` | `--danger-bg` | `--danger-border` | 失败、阻塞、不可逆删除 |
| 审查 | `--purple` | `--purple-bg` | `--purple-border` | 验收、条件同意、讨论阶段 |
| 信息 | `--info` | `--info-bg` | `--info-border` | 运行信息、普通提示 |

`--task-*` 表示任务九态，由 `constants/status.ts` 映射给节点、图例和时间线。`--seat-*` 表示四个圆桌席位，由 `constants/discussion.ts` 映射。观测跨度使用 `--obs-*`。数据驱动的颜色可把 `var(--…)` 赋给样式属性。

## 间距与圆角

`--space-1` 到 `--space-5` 依次是 4、8、12、16、20 px。标签与输入框之间用 4 px，同组控件用 8 px，区块间用 12–16 px。卡片内边距用 16 px，弹窗可用 20 px。控件使用 `--radius-sm`（6 px），卡片使用 `--radius`（10 px），对话框使用 `--radius-lg`（14 px）。

## 组件

| 类名 | 使用场景 |
|---|---|
| `.card` | 将相关字段、控件或结果归入同一内容区。卡片标题和操作使用 `.card-head`。单个短字段可直接放在所属卡片中。 |
| `.badge` | 表示短状态。默认或 `.neutral` 为中性，`.info` 为信息，`.real` 表示真实来源，`.sim` 表示模拟来源，`.ready` 表示就绪，`.local` 表示待同步或待应用。`.offline` 可追加到来源徽标。 |
| `.btn` | 可点击的操作或链接。`.primary` 用于当前区域的主操作，`.ghost` 用于低强调的次操作，`.danger` 用于高风险操作，`.sm` 用于紧凑工具栏。纯状态使用徽标。 |
| `.placeholder` 和 `.todo` | 占位区必须带 `.todo` 并说明待接入的内容。已接入但暂时没有记录时，显示对应的空状态。 |
| `.table-wrap` | 包裹多行表格以限制横向滚动，列标题使用 `th`。零散的名称和值使用 `.kv`。 |
| `.kv` | 并排展示字段名称和值，例如版本和证据编号。多条同类记录使用表格。 |
| `.metric` | 展示简短指标和主要数值，数值放在 `em`。详细说明放在相邻行。 |
| `.stance` | 表示角色立场。`.agree` 同意、`.conditional` 有条件同意、`.disagree` 反对、`.pending` 待表态。状态文字与颜色同时呈现。 |

以下反例可通过现有样式表达同一语义。

| 反例 | 使用方式 |
|---|---|
| `style={{ color: '#b42318' }}` | 复用 `.tone-danger` 或语义状态类 |
| 在组件内自定义警告色 | 使用 `--warning`、`--warning-bg` 和 `--warning-border` |
| 单独的占位文本 | 将文本放入 `.placeholder`，并加上 `.todo` 徽标 |

依赖颜色表达状态的元素要带文字或可访问名。键盘焦点应随 Tab 可见，普通文本对比度至少为 4.5∶1。布局、内联色值和可达性分别由 `frontend/tests/ui_layout.mjs` 与 `frontend/tests/ui_perf.mjs` 检查。
