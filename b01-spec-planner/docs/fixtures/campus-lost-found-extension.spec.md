# 校园失物招领扩展

- spec_version: S1-v1.1
- contract_version: C1-v1.1
- project_id: campus-lost-found-extension

## 需求

### LR-06 发布拾物
- 描述：登录用户填写拾物名称、说明、拾取地点和带时区的拾取时间，提交后进入待审核。
- 优先级：must
- 验收：有效提交生成一条 pending 记录，发布者能在本人记录查看状态。
- 验收：未登录请求返回 401，缺字段或无效时间返回 400。
- 验收：公开列表只返回审核通过的记录，公开视图省略发布人和审核信息。
- 约束：同一服务使用已有的注册、登录和会话身份。

### LR-07 管理员审核拾物发布
- 描述：服务端登记的管理员可以查看待审核队列，并以原因批准或驳回拾物。
- 优先级：must
- 验收：普通用户不能查看或修改审核队列。
- 验收：批准后公开列表可见；驳回后仅发布者可以查看记录和原因。
- 验收：审核动作原子记录操作者、时间与原因。重复相同决定保持同一审核记录，相反决定返回 409。
- 约束：管理员通过运行环境登记的不可变用户 ID 标识。

## 设计条目

### DS-LR-FOUND-01 拾物提交和查询
- 模块：拾物
- 需求：LR-06
- 契约：publish_found, list_found, list_my_found
- 测试：TC-FOUND-01
- 规则：新记录只能为 pending，公开列表只查询 approved。

### DS-LR-REVIEW-01 审核队列
- 模块：拾物审核
- 需求：LR-07
- 契约：pending_found, review_found
- 测试：TC-FOUND-REVIEW-01
- 规则：管理员核验与待审核状态更新在受控事务中完成。

## 契约

### publish_found
- method: POST
- path: /api/v1/found-items
- authenticated: true
- required: name, description, location, found_at
- status: 201
- data: OwnedFoundView
- error: INVALID_FIELD=400

### list_found
- method: GET
- path: /api/v1/found-items
- authenticated: false
- status: 200
- data: FoundPage

### list_my_found
- method: GET
- path: /api/v1/me/found-items
- authenticated: true
- status: 200
- data: OwnedFoundPage
- error: UNAUTHENTICATED=401

### pending_found
- method: GET
- path: /api/v1/admin/found-items
- authenticated: true
- status: 200
- data: AdminFoundPage
- error: FORBIDDEN=403

### review_found
- method: PATCH
- path: /api/v1/admin/found-items/{id}/review
- authenticated: true
- required: decision, reason
- status: 200
- data: AdminFoundView
- error: INVALID_STATE=409
