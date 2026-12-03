# D-5 校园失物招领最终验收

**PASS**。`TASK-RUN-D5-CAMPUS-009` 的任务 `D5-CAMPUS-03` 完成新增 Fix、复测及最终 Review，最终提交为 `fa57a946b6a1fa79fa7d5900ff2b2b906ffffcb5`。

| 阶段 | 结果 |
|---|---|
| Fix 2 | PASS。保存昵称会使先前的资料重载失效，保存期间暂停发起新的重载。旧成功或错误响应无法更新当前界面 |
| Retest 2 | PASS。原 Linux Docker 镜像内真实 HTTP + SQLite 合约测试 7/7，通过后两个容器已清理 |
| Final re-review 2 | PASS。审查同一提交，问题列表为空 |
| B06 质量门 | ACCEPT。组装任务结果为 `SUCCEEDED`，流水线为 `READY_FOR_ACCEPTANCE`。B02 全局验收状态由团队集成流程确认 |

真实 Chrome、Flask HTTP 和 SQLite 的对照在 `a497751` 重现了旧 GET 覆盖已保存昵称。相同时序下 `fa57a94` 保留新值，后续加入更新的 GET 也通过。测试控制真实响应体的返回顺序。所有验证均无 Mock。[执行结果](evidence/SUMMARY.json) · [冻结测试日志](evidence/TC-CAMPUS-HTTP-CONTRACT.log) · [最终 Review](evidence/final-review.json)

此前 execution-007 因模型配额阻塞，execution-008 的 Fix 和复测通过、最终 Review 发现资料重载竞态。`a497751` 仍是 `fa57a94` 的祖先。冻结契约 LR-01～LR-05 覆盖注册登录、发布失物、搜索、认领和本人资料与记录。发布拾物、管理员审核以及正式会议输入到团队 DAG 的验收归入周任务待补范围。

## 启动与测试

进入 [固定源码目录](source/)后，在隔离 Python 环境安装依赖并启动服务。

```sh
python -m pip install -r requirements.txt
python -m src.app --host 127.0.0.1 --port 5000 --db campus.sqlite3
```

打开 `http://127.0.0.1:5000/`，从页面自行注册演示账号。Ctrl+C 停止前台服务。再次使用同一数据库可保留记录。在 Linux 环境运行合约测试，测试会自行启动本地服务并创建临时 SQLite 库。

```sh
python -m unittest discover -s tests -p test_contract.py -v
```
