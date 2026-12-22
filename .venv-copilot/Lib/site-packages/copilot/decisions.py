"""Decision model convenience APIs.

**Experimental.** Decision models and the ``decisions.ask`` method are part of an
experimental API and may change or be removed.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from ._generated.rpc import (
    DecisionErrorData,
    DecisionErrorKind,
    DecisionsAskRequest,
    DecisionsAskResult,
    ServerDecisionsApi,
)
from ._jsonrpc import JsonRpcClient, JsonRpcError

__all__ = ["CopilotDecisions", "DecisionError"]


class DecisionError(JsonRpcError):
    """A ``decisions.ask`` request failed; :attr:`kind` says why.

    **Experimental.** This type is part of an experimental API and may change or
    be removed.

    Attributes:
        kind: Error category to branch on.
        data: Full error data from the runtime, including violations, status code
            and retry delay.
    """

    kind: DecisionErrorKind
    data: DecisionErrorData

    def __init__(self, code: int, message: str, data: DecisionErrorData):
        super().__init__(code, message, data)
        self.kind = data.kind


def _to_decision_error(error: JsonRpcError) -> DecisionError | None:
    data = error.data
    if not isinstance(data, dict) or not isinstance(data.get("kind"), str):
        return None
    try:
        parsed = DecisionErrorData.from_dict(data)
    except Exception:
        return None
    return DecisionError(error.code, error.message, parsed)


class CopilotDecisions:
    """Asks decision models questions about shared context.

    Access through :attr:`CopilotClient.decisions`.

    **Experimental.** This API is experimental and may change or be removed.
    """

    def __init__(self, started_client: Callable[[], Awaitable[JsonRpcClient]]):
        self._started_client = started_client

    async def ask(
        self, params: DecisionsAskRequest, *, timeout: float | None = None
    ) -> DecisionsAskResult:
        """Ask a decision model yes/no, pick-one, or rating questions about shared context.

        Sessionless, so a host can classify or route a request before any session
        exists. Use :meth:`CopilotClient.list_decision_models` to discover the
        ``model`` ids. Starts the client if needed.

        Args:
            params: Shared context plus the questions to answer about it.
            timeout: Optional client-side request timeout in seconds.

        Returns:
            The decision model's answers, one per question in request order.

        Raises:
            DecisionError: The runtime rejected the request; branch on
                :attr:`DecisionError.kind`.
            RuntimeError: If startup fails, shutdown is in progress, or the
                connection is lost.
        """
        client = await self._started_client()
        try:
            return await ServerDecisionsApi(client).ask(params, timeout=timeout)
        except JsonRpcError as error:
            decision_error = _to_decision_error(error)
            if decision_error is None:
                raise
            raise decision_error from error
