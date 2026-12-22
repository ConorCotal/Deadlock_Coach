"""
Canvas declarations, provider callbacks, and host-side canvas RPC types.

The Copilot CLI runtime sends inbound canvas JSON-RPC requests to any session
that declares canvases. The SDK forwards every such request to a single
user-supplied :class:`CanvasHandler`; multiplexing across multiple declared
canvases is the implementor's responsibility (for example by switching on
``ctx.canvas_id``).

.. note::

    **Experimental.** Canvas types are part of an experimental wire-protocol
    surface and may change or be removed in future SDK or CLI releases.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from ._generated.rpc import (
    CanvasAction,
    CanvasHostContext,
    CanvasHostContextCapabilities,
    CanvasJsonSchema,
    CanvasProviderCloseRequest,
    CanvasProviderInvokeActionRequest,
    CanvasProviderOpenRequest,
    CanvasProviderOpenResult,
    CanvasSessionContext,
    OpenCanvasInstance,
)

if TYPE_CHECKING:
    from .session import CopilotSession

__all__ = [
    "CanvasAction",
    "CanvasActionContext",
    "CanvasCloseContext",
    "CanvasDeclaration",
    "CanvasError",
    "CanvasHandler",
    "CanvasHostContext",
    "CanvasHostContextCapabilities",
    "CanvasJsonSchema",
    "CanvasOpenContext",
    "CanvasProviderIdentity",
    "CanvasSessionContext",
    "ExtensionInfo",
    "OpenCanvasInstance",
]


@dataclass
class ExtensionInfo:
    """Stable extension identity for session participants that provide canvases.

    Serializes to ``{"source": ..., "name": ...}`` on the wire.

    .. note::

        **Experimental.** This type is part of an experimental wire-protocol
        surface and may change or be removed in future SDK or CLI releases.
    """

    source: str
    """Extension namespace/source, e.g. ``"github-app"``."""

    name: str
    """Stable provider name within the source namespace."""

    def to_dict(self) -> dict[str, Any]:
        return {"source": self.source, "name": self.name}


@dataclass
class CanvasProviderIdentity:
    """Stable identity for a host/SDK connection that supplies built-in canvases.

    Lets a host advertise a stable canvas-provider extension id so host-provided
    canvases restore across a cold session resume. Serializes to
    ``{"id": ...}`` (with an optional ``"name"``) on the wire.

    .. note::

        **Experimental.** This type is part of an experimental wire-protocol
        surface and may change or be removed in future SDK or CLI releases.
    """

    id: str
    """Stable provider identifier, e.g. ``"app:builtin:window-1"``."""

    name: str | None = None
    """Optional human-readable provider name."""

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {"id": self.id}
        if self.name is not None:
            result["name"] = self.name
        return result


@dataclass
class CanvasDeclaration:
    """Declarative metadata for a single canvas, sent on create/resume.

    .. note::

        **Experimental.** This type is part of an experimental wire-protocol
        surface and may change or be removed in future SDK or CLI releases.
    """

    id: str
    """Canvas identifier, unique within the declaring connection."""

    display_name: str
    """Human-readable name shown in host UI and canvas pickers."""

    description: str
    """Short description shown to the agent in canvas catalogs."""

    input_schema: CanvasJsonSchema | None = None
    """JSON Schema for the ``input`` payload accepted by ``canvas.open``."""

    actions: list[CanvasAction] | None = None
    """Agent-callable actions this canvas exposes."""

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "id": self.id,
            "displayName": self.display_name,
            "description": self.description,
        }
        if self.input_schema is not None:
            result["inputSchema"] = self.input_schema
        if self.actions is not None:
            result["actions"] = [action.to_dict() for action in self.actions]
        return result


class CanvasError(Exception):
    """Structured error returned from canvas handlers.

    .. note::

        **Experimental.** This type is part of an experimental wire-protocol
        surface and may change or be removed in future SDK or CLI releases.
    """

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}")

    def to_envelope(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message}

    @classmethod
    def no_handler(cls) -> CanvasError:
        """Default error returned when a custom action has no handler."""
        return cls(
            "canvas_action_no_handler",
            "No handler implemented for this canvas action",
        )

    @classmethod
    def handler_unset(cls) -> CanvasError:
        """Error returned when a canvas RPC arrives but no handler is installed."""
        return cls(
            "canvas_handler_unset",
            "No CanvasHandler installed on this session; "
            "install one via canvases.handler before creating the session.",
        )


@dataclass
class CanvasOpenContext:
    """Context passed to :meth:`CanvasHandler.on_open`.

    Exposes ``session`` as the guaranteed live :class:`~copilot.session.CopilotSession`
    handle during rehydration and live calls, and hoists ``working_directory`` to the
    top level.

    .. note::

        **Experimental.** This type is part of an experimental wire-protocol
        surface and may change or be removed in future SDK or CLI releases.
    """

    canvas_id: str
    extension_id: str
    instance_id: str
    session_id: str
    session: CopilotSession = field(repr=False, compare=False)
    host: CanvasHostContext | None = None
    input: Any = None
    working_directory: str | None = None

    @classmethod
    def from_request(
        cls,
        request: CanvasProviderOpenRequest,
        session: CopilotSession,
    ) -> CanvasOpenContext:
        return cls(
            canvas_id=request.canvas_id,
            extension_id=request.extension_id,
            instance_id=request.instance_id,
            session_id=request.session_id,
            session=session,
            host=request.host,
            input=request.input,
            working_directory=(
                request.session.working_directory if request.session is not None else None
            ),
        )


@dataclass
class CanvasCloseContext:
    """Context passed to :meth:`CanvasHandler.on_close`.

    Exposes ``session`` as the live :class:`~copilot.session.CopilotSession` handle
    and hoists ``working_directory`` to the top level.

    .. note::

        **Experimental.** This type is part of an experimental wire-protocol
        surface and may change or be removed in future SDK or CLI releases.
    """

    canvas_id: str
    extension_id: str
    instance_id: str
    session_id: str
    session: CopilotSession = field(repr=False, compare=False)
    host: CanvasHostContext | None = None
    working_directory: str | None = None

    @classmethod
    def from_request(
        cls,
        request: CanvasProviderCloseRequest,
        session: CopilotSession,
    ) -> CanvasCloseContext:
        return cls(
            canvas_id=request.canvas_id,
            extension_id=request.extension_id,
            instance_id=request.instance_id,
            session_id=request.session_id,
            session=session,
            host=request.host,
            working_directory=(
                request.session.working_directory if request.session is not None else None
            ),
        )


@dataclass
class CanvasActionContext:
    """Context passed to :meth:`CanvasHandler.on_action`.

    Exposes ``session`` as the live :class:`~copilot.session.CopilotSession` handle
    and hoists ``working_directory`` to the top level.

    .. note::

        **Experimental.** This type is part of an experimental wire-protocol
        surface and may change or be removed in future SDK or CLI releases.
    """

    action_name: str
    canvas_id: str
    extension_id: str
    instance_id: str
    session_id: str
    session: CopilotSession = field(repr=False, compare=False)
    host: CanvasHostContext | None = None
    input: Any = None
    working_directory: str | None = None

    @classmethod
    def from_request(
        cls,
        request: CanvasProviderInvokeActionRequest,
        session: CopilotSession,
    ) -> CanvasActionContext:
        return cls(
            action_name=request.action_name,
            canvas_id=request.canvas_id,
            extension_id=request.extension_id,
            instance_id=request.instance_id,
            session_id=request.session_id,
            session=session,
            host=request.host,
            input=request.input,
            working_directory=(
                request.session.working_directory if request.session is not None else None
            ),
        )


class CanvasHandler(ABC):
    """Provider-side canvas lifecycle handler.

    Prefer ``ctx.session`` inside callbacks over capturing an outer session
    variable, because rehydration can invoke ``on_open`` before
    ``resume_session`` returns.

    .. note::

        **Experimental.** This type is part of an experimental wire-protocol
        surface and may change or be removed in future SDK or CLI releases.
    """

    @abstractmethod
    async def on_open(self, ctx: CanvasOpenContext) -> CanvasProviderOpenResult:
        """Open a new canvas instance.

        May raise :class:`CanvasError` to surface a structured failure to
        the host.
        """

    async def on_close(self, ctx: CanvasCloseContext) -> None:
        """Canvas was closed by the user or agent. Default: no-op."""

    async def on_action(self, ctx: CanvasActionContext) -> Any:
        """Handle a non-lifecycle action declared by the canvas.

        The returned value is sent to the model as the ``invoke_canvas_action``
        tool result. To return text and images, as tool handlers do, return a
        :class:`~copilot.tools.ToolResult` with ``binary_results_for_llm``, or a
        tool-result dict in wire form (``textResultForLlm``, ``resultType`` and
        ``binaryResultsForLlm``); any other value is rendered to the model as
        JSON text.
        """
        raise CanvasError.no_handler()
