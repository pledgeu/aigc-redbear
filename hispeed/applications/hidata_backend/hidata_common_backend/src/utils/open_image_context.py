from contextlib import contextmanager
from contextvars import ContextVar


_published_model = ContextVar('open_image_published_model', default=None)
_registered_route = ContextVar('open_registered_media_route', default=None)
_publication_pricing = ContextVar('open_publication_pricing', default=None)
_publication_parameters = ContextVar('open_publication_parameters', default=None)
_publication_runtime = ContextVar('open_publication_runtime', default=None)


@contextmanager
def published_runtime_request(model_code, connection):
    token = _publication_runtime.set((model_code, connection))
    try:
        yield
    finally:
        _publication_runtime.reset(token)


def publication_runtime(model_code=None):
    configured = _publication_runtime.get()
    return configured[1] if configured and (model_code is None or configured[0] == model_code) else None


@contextmanager
def published_parameter_request(model_code, fields):
    token = _publication_parameters.set((model_code, frozenset(fields)))
    try:
        yield
    finally:
        _publication_parameters.reset(token)


def published_parameter_fields(model_code):
    configured = _publication_parameters.get()
    return configured[1] if configured and configured[0] == model_code else frozenset()


@contextmanager
def published_pricing_request(model_code, pricing_config):
    token = _publication_pricing.set((model_code, pricing_config))
    try:
        yield
    finally:
        _publication_pricing.reset(token)


def publication_pricing(model_code):
    configured = _publication_pricing.get()
    return configured[1] if configured and configured[0] == model_code else None


@contextmanager
def published_media_request(model_code, provider_code):
    token = _registered_route.set((model_code, provider_code))
    try:
        yield
    finally:
        _registered_route.reset(token)


def uses_published_route(model):
    route = _registered_route.get()
    return route is not None and (model.code, model.provider.code) == route


def uses_published_media_inputs():
    return _registered_route.get() is not None


@contextmanager
def published_image_request(model_code: str):
    """Entered only after the public API resolved an administrator-published model."""
    token = _published_model.set(model_code)
    try:
        yield
    finally:
        _published_model.reset(token)


def published_image_allowed(model_code: str) -> bool:
    return bool(model_code) and _published_model.get() == model_code


@contextmanager
def published_connected_media(model_code, provider_code):
    with published_media_request(model_code, provider_code), published_image_request(model_code):
        yield


_publication_sale = ContextVar("open_publication_sale", default=None)

@contextmanager
def published_sale_request(multiplier):
    token = _publication_sale.set(multiplier)
    try:
        yield
    finally:
        _publication_sale.reset(token)

def publication_sale():
    return _publication_sale.get()
