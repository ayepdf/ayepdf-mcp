"""The one exception type this package raises on purpose."""

from mcp.server.mcpserver.exceptions import ToolError


class AyePdfError(ToolError):
    """A failure the agent should read.

    It derives from the SDK's `ToolError` because the SDK hides the text of every other exception from the client:
    the agent would only see "Error executing tool pdf" and could not tell a refusal from a crash.
    """
