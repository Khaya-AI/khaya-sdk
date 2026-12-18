import inspect
from collections.abc import Callable
from functools import wraps
from typing import TYPE_CHECKING, Any, Concatenate, ParamSpec, Protocol, TypeVar, cast

from khaya.exceptions import AuthenticationError

if TYPE_CHECKING:
    from khaya.services.base_api import BaseApi


class _Service(Protocol):
    http_client: "BaseApi"


_S = TypeVar("_S", bound=_Service)
_P = ParamSpec("_P")
_R = TypeVar("_R")


def check_authentication(
    func: Callable[Concatenate[_S, _P], _R],
) -> Callable[Concatenate[_S, _P], _R]:
    """Decorator that raises AuthenticationError if no API key is configured.

    Works with both synchronous and asynchronous service methods.
    """
    if inspect.iscoroutinefunction(func):

        @wraps(func)
        async def async_wrapper(self: _S, *args: _P.args, **kwargs: _P.kwargs) -> Any:
            if not self.http_client.config.api_key:
                raise AuthenticationError("API key is required", 401)
            return await func(self, *args, **kwargs)

        return cast(Callable[Concatenate[_S, _P], _R], async_wrapper)

    @wraps(func)
    def sync_wrapper(self: _S, *args: _P.args, **kwargs: _P.kwargs) -> _R:
        if not self.http_client.config.api_key:
            raise AuthenticationError("API key is required", 401)
        return func(self, *args, **kwargs)

    return cast(Callable[Concatenate[_S, _P], _R], sync_wrapper)
