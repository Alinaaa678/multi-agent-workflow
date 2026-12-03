from __future__ import annotations


class WorkflowError(ValueError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class InvalidTransition(WorkflowError):
    pass


class AgentExecutionError(WorkflowError):
    pass


class RevisionConflict(WorkflowError):
    """计划级 CAS 冲突：响应体形状由 docs/contracts/api-error.schema.json 约定。"""

    def __init__(self, message: str, current_revision: int):
        super().__init__(message, 409)
        self.current_revision = current_revision
        self.error_body = {
            "code": "REVISION_CONFLICT",
            "message": message,
            "current_revision": current_revision,
        }


class PlanValidationError(WorkflowError):
    """PATCH 的计划内容未通过 B01/B06 校验。"""

    def __init__(self, message: str, findings: list[str] | None = None):
        super().__init__(message, 422)
        self.error_body = {
            "code": "VALIDATION_FAILED",
            "message": message,
            "details": {"findings": findings or []},
        }
