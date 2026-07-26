class ToolError(Exception):
    """Base class for agent tool errors -- always caught by the Tool
    Execution node and turned into a structured, non-crashing result
    (mirrors ai_assistant_service.py's never-raises-past-the-caller
    discipline).
    """


class ToolNotFoundError(ToolError):
    """The requested entity does not exist (e.g. unknown employee_id)."""


class ToolValidationError(ToolError):
    """The tool was called with invalid/missing arguments."""
