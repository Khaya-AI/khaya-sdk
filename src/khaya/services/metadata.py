"""Reads which model answered a request."""

import logging
from collections.abc import Mapping

logger = logging.getLogger(__name__)


def _name(model: str) -> str:
    """The model name without its version: ``birim-asr@2`` -> ``birim-asr``."""
    return model.split("@", 1)[0]


def answering_model(
    headers: Mapping[str, str], requested: str | None, reported: object = None
) -> str | None:
    """Return the model that answered, or None if the response does not say.

    Reads ``X-Model``, then ``reported`` (a model named in the body). The
    gateway sends ``X-Model`` only when the request names a model. An
    environment without model selection drops the option and answers with
    its default, so a requested model that is not confirmed is logged.

    Args:
        headers: The response headers.
        requested: The model the caller asked for, if any.
        reported: The ``model`` field of the response body, if it has one.
    """
    model = headers.get("X-Model") or (reported if isinstance(reported, str) else None)
    if requested is None:
        return model
    if model is None:
        logger.warning(
            "Could not confirm model %r: the response names no model. This API "
            "environment may not support choosing a model, in which case it used its default.",
            requested,
        )
    elif _name(model) != _name(requested):
        logger.warning("Requested model %r but the API answered with %r", requested, model)
    return model
