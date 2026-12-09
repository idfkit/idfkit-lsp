"""Derive what the source server knows about idfkit from idfkit itself.

Principle I: this repository owns protocol, not knowledge. Which callables produce a document,
and which type names are worth inferring, are facts the library already carries in its own
resolved annotations. Reading them at startup means a rename or an addition in the library
changes this server's behaviour with nobody editing this server, which is the failure the two
written tables here used to hide: at 1.0.0rc1 the document type became generic and a new
document-producing entry point appeared, and neither raised so much as a warning.

What remains is API shape, not schema: that subscripting a document yields a collection, and that
adding to one yields an object. No library publishes that as data. No object type and no field
name appears in this module, and none may.

When derivation yields nothing the surface is empty and says so. Principle IV applied to this
server's knowledge of itself: a server that cannot tell a document from a string offers nothing
rather than falling back on a table that was wrong the day it was written.
"""

from __future__ import annotations

import ast
import inspect
import logging
import sys
import types
import typing
from dataclasses import dataclass
from functools import cache, lru_cache
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

    from idfkit_lsp.analyzer import IdfKitType

log = logging.getLogger(__name__)

# The library's Python API shape, which is the residual recorded in the plan's Complexity
# Tracking. These are method names on idfkit's own containers, never schema: `__getitem__` on a
# document names the collection type, and `add` on a document names the object type.
_COLLECTION_ROUTE = "__getitem__"
_OBJECT_ROUTE = "add"


@dataclass(frozen=True)
class LibrarySurface:
    """What the analyzer needs to know about the installed library, derived from it."""

    #: Public callables whose resolved return annotation IS the document type.
    document_factories: frozenset[str]
    #: Public callables that hand the document back INSIDE a result object, mapped to the
    #: attributes of that object which hold one. A call to one of these is not a document, and
    #: saying it is would offer document members on an object that has none.
    document_carriers: Mapping[str, frozenset[str]]
    type_names: Mapping[str, IdfKitType]
    source: Literal["derived", "fallback"]


_EMPTY_SURFACE = LibrarySurface(
    document_factories=frozenset(),
    document_carriers=MappingProxyType({}),
    type_names=MappingProxyType({}),
    source="fallback",
)


# ---------------------------------------------------------------------------
# Annotation resolution
# ---------------------------------------------------------------------------


def _resolve_return(func: Any) -> Any | None:
    """Resolve *func*'s return annotation against the module that defines it.

    idfkit uses ``from __future__ import annotations``, so annotations arrive as strings and are
    meaningless until resolved. An annotation that cannot be resolved skips the name it belongs
    to; it never propagates out of here, because an unresolvable annotation in a library release
    must not stop the server from starting.
    """
    try:
        hints = typing.get_type_hints(func)
    except Exception:
        # Any resolution failure means "skip this name", never "stop the server".
        log.debug("library_surface: get_type_hints failed for %r", func, exc_info=True)
    else:
        if "return" in hints:
            return hints["return"]

    # get_type_hints resolves every parameter too, so one parameter typed with a name the library
    # imports only for type checkers hides a return annotation that resolves on its own.
    returned = _resolve_return_alone(func)
    if returned is not None:
        return returned

    try:
        annotation = inspect.signature(func, eval_str=True).return_annotation
    except Exception:
        log.debug("library_surface: signature failed for %r", func, exc_info=True)
        return None
    return None if annotation is inspect.Signature.empty else annotation


def _resolve_return_alone(func: Any) -> Any | None:
    """Resolve only *func*'s return annotation in its own namespace, or None."""
    try:
        annotation = func.__annotations__.get("return")
        namespace = func.__globals__
    except Exception:
        return None
    if not isinstance(annotation, str):
        return annotation
    try:
        return eval(annotation, dict(namespace))
    except Exception:
        log.debug("library_surface: return annotation of %r did not resolve", func, exc_info=True)
        return None


def _unwrap(annotation: Any) -> Any:
    """Reduce a generic subscript to its origin, so ``Doc[bool]`` reads as ``Doc``."""
    origin = typing.get_origin(annotation)
    return annotation if origin is None else origin


def _resolved_class(owner: type, method_name: str) -> type | None:
    """The class a method of *owner* returns, or None when that cannot be established."""
    method = getattr(owner, method_name, None)
    if method is None:
        return None
    returned = _resolve_return(method)
    if returned is None:
        return None
    candidate = _unwrap(returned)
    return candidate if inspect.isclass(candidate) else None


# ---------------------------------------------------------------------------
# Derivation
# ---------------------------------------------------------------------------


def _callables(members: Mapping[str, Any]) -> list[tuple[str, Any]]:
    """Public callables worth resolving, in a stable order.

    Classes and modules are excluded: a document factory is a function that hands a document
    back, and the document type is identified by what those functions return rather than by
    being named here.
    """
    return [
        (name, obj)
        for name, obj in sorted(members.items())
        if callable(obj) and not inspect.isclass(obj) and not inspect.ismodule(obj)
    ]


def _returns(members: Mapping[str, Any]) -> dict[str, Any]:
    """Each public callable's resolved return annotation, resolved once.

    ``typing.get_type_hints`` imports and evaluates a module's namespace, so resolving the same
    callable twice costs twice; both passes below read this instead.
    """
    resolved: dict[str, Any] = {}
    for name, obj in _callables(members):
        returned = _resolve_return(obj)
        if returned is None or returned is object:
            # A bare ``object`` says nothing: the library states the type in its overloads.
            returned = _overload_return(obj)
        if returned is not None:
            resolved[name] = returned
    return resolved


@cache
def _module_trees(module_name: str) -> tuple[ast.Module, ...]:
    """The parsed source of a loaded module, then of its ``.pyi`` stub beside it, parsed once."""
    module = sys.modules.get(module_name)
    if module is None:
        return ()
    sources: list[str] = []
    try:
        sources.append(inspect.getsource(module))
    except Exception:
        log.debug("library_surface: source unavailable for %r", module, exc_info=True)
    module_file = getattr(module, "__file__", None)
    if isinstance(module_file, str) and module_file.endswith(".py"):
        stub = Path(module_file + "i")
        try:
            if stub.is_file():
                sources.append(stub.read_text(encoding="utf-8"))
        except Exception:
            log.debug("library_surface: stub unreadable for %r", module, exc_info=True)
    trees: list[ast.Module] = []
    for source in sources:
        try:
            trees.append(ast.parse(source))
        except Exception:
            log.debug("library_surface: source of %r did not parse", module, exc_info=True)
    return tuple(trees)


def _module_level_functions(body: list[ast.stmt]) -> Iterator[ast.FunctionDef]:
    """Function definitions at module level, including those under ``if`` and ``try`` blocks."""
    for node in body:
        if isinstance(node, ast.FunctionDef):
            yield node
        elif isinstance(node, ast.If):
            yield from _module_level_functions(node.body)
            yield from _module_level_functions(node.orelse)
        elif isinstance(node, ast.Try):
            for block in (node.body, node.orelse, node.finalbody):
                yield from _module_level_functions(block)
            for handler in node.handlers:
                yield from _module_level_functions(handler.body)


def _is_overload(decorator: ast.expr) -> bool:
    """Whether a decorator is ``overload`` or ``typing.overload``."""
    if isinstance(decorator, ast.Name):
        return decorator.id == "overload"
    return isinstance(decorator, ast.Attribute) and decorator.attr == "overload"


def _parameter_names(node: ast.FunctionDef) -> set[str]:
    """Every name that appears in the parameter annotations of *node*."""
    arguments = node.args
    parameters = [
        *arguments.posonlyargs,
        *arguments.args,
        *arguments.kwonlyargs,
        *(argument for argument in (arguments.vararg, arguments.kwarg) if argument is not None),
    ]
    return {
        name.id
        for parameter in parameters
        if parameter.annotation is not None
        for name in ast.walk(parameter.annotation)
        if isinstance(name, ast.Name)
    }


#: An overload that returns its own type parameter: whatever type the caller passed in.
_TYPE_PARAMETER = object()


def _evaluate(expression: ast.expr, namespace: dict[str, Any]) -> Any | None:
    """Evaluate an annotation expression in a copy of *namespace*, or None when it fails."""
    try:
        return eval(ast.unparse(expression), dict(namespace))
    except Exception:
        return None


def _overload_annotation(node: ast.FunctionDef, namespace: dict[str, Any]) -> Any | None:
    """What one overload declares it returns: a class or alias, _TYPE_PARAMETER, or None.

    The full annotation is kept when it resolves, so a generic result keeps its arguments, and is
    otherwise reduced to the name it subscripts. A bare name that also appears in the parameters
    is a type parameter, which says nothing about the function, so it is reported as one rather
    than as unresolved.
    """
    expression = node.returns
    if expression is None:
        return None
    if isinstance(expression, ast.Constant) and isinstance(expression.value, str):
        try:
            expression = ast.parse(expression.value, mode="eval").body
        except Exception:
            # A malformed quoted annotation is unresolved, never a reason to stop the server.
            return None

    resolved = _evaluate(expression, namespace)
    if resolved is None and isinstance(expression, ast.Subscript):
        resolved = _evaluate(expression.value, namespace)

    is_name = isinstance(expression, ast.Name)
    if is_name and expression.id in _parameter_names(node):
        if resolved is None or isinstance(resolved, typing.TypeVar):
            return _TYPE_PARAMETER
    if isinstance(resolved, typing.TypeVar):
        resolved = resolved.__bound__
    if resolved is None or resolved is type(None):
        return None
    return resolved if inspect.isclass(_unwrap(resolved)) else None


def _overload_returns(func: Any) -> list[Any] | None:
    """What *func*'s ``@overload`` declarations return, or None when any of them is unknown.

    idfkit (from 1.3.0) annotates some implementations ``-> object`` and states the real return
    in overloads. ``typing.get_overloads`` exists only from Python 3.11, and the overloads'
    annotations name ``Literal``, which the library unbinds after assembly, so neither the
    registry nor ``get_type_hints`` serves here. The overloads are read from the defining
    module's source, then its stub, and resolved in the function's own namespace.

    An overload that returns ``None`` or a name that does not resolve makes the whole answer
    unknown: classing the function by its other overloads alone would call it a factory when
    some calls return no document. Only an overload returning its own type parameter is left
    out, since it returns what the caller passed in.
    """
    module_name = getattr(func, "__module__", None)
    name = getattr(func, "__name__", None)
    namespace = getattr(func, "__globals__", None)
    if not isinstance(module_name, str) or name is None or namespace is None:
        return None

    for tree in _module_trees(module_name):
        returns: list[Any] = []
        for node in _module_level_functions(tree.body):
            if node.name != name or not any(_is_overload(d) for d in node.decorator_list):
                continue
            returned = _overload_annotation(node, namespace)
            if returned is _TYPE_PARAMETER:
                continue
            if returned is None:
                return None
            returns.append(returned)
        if returns:
            return returns
    return None


def _overload_return(func: Any) -> Any | None:
    """The one return every overload of *func* shares, or None.

    Either the parameterised alias itself when every overload states the same one, or one of the
    overloads' own classes that every other return derives from, so that ``IDFDocument[...]``
    from every overload reads as ``IDFDocument``. A base that is no overload's own return, such
    as ``typing.Generic`` or a mixin, does not count.
    """
    returns = _overload_returns(func)
    if not returns:
        return None
    if all(returned == returns[0] for returned in returns):
        return returns[0]
    classes = [_unwrap(returned) for returned in returns]
    for candidate in classes:
        if all(issubclass(other, candidate) for other in classes):
            return candidate
    return None


def _document_type(returns: Mapping[str, Any]) -> type | None:
    """The document type: a class a public callable returns that behaves like a document.

    "Behaves like a document" is the API shape above, and it is the anchor the whole derivation
    hangs from: a returned class whose subscript yields some other class, and which can be added
    to. Nothing here names a type.
    """
    for _, returned in sorted(returns.items()):
        candidate = _unwrap(returned)
        if inspect.isclass(candidate) and _behaves_like_a_document(candidate):
            return _root_document_type(candidate)
    return None


def _behaves_like_a_document(candidate: type) -> bool:
    """Its subscript yields some other class, and it can be added to."""
    collection = _resolved_class(candidate, _COLLECTION_ROUTE)
    if collection is None or collection is candidate:
        return False
    return _resolved_class(candidate, _OBJECT_ROUTE) is not None


def _root_document_type(candidate: type) -> type:
    """The most general base of *candidate* that still behaves like a document.

    From idfkit 1.3.0 a loader returns a stand-in such as ``AnyIDFDocument``, a subclass of the
    class every document is at run time. Anchoring on the base is what lets every factory, and
    every version's stand-in, be recognised by subclassing rather than by name. The walk stops at
    the first base that does not behave like one, so a distant mixin that happens to share the
    shape never widens the anchor.
    """
    root = candidate
    for base in candidate.__mro__[1:]:
        if base is object or not _behaves_like_a_document(base):
            break
        root = base
    return root


def _is_document(returned: Any, document_type: type) -> bool:
    """Whether *returned*, reduced to its origin, is the document type or derives from it."""
    candidate = _unwrap(returned)
    return inspect.isclass(candidate) and issubclass(candidate, document_type)


def _document_attributes(returned: Any, document_type: type) -> frozenset[str]:
    """The attributes of a result type that hold a document, empty when it holds none.

    This is how a diagnostics-carrying entry point is found. Naming the attributes rather than
    reporting a boolean is what keeps the answer true: the call returns the result object, and
    only reading the named attribute off it yields a document. Reporting the call itself as a
    document would offer document members on an object that has none, which is precisely the
    plausible-but-wrong answer Principle IV forbids.
    """
    container = _unwrap(returned)
    if not inspect.isclass(container):
        return frozenset()
    try:
        fields = typing.get_type_hints(container)
    except Exception:
        # An unresolvable result type simply carries nothing.
        log.debug("library_surface: get_type_hints failed for %r", container, exc_info=True)
        return frozenset()
    # A generic result, ``ParseResult[AnyIDFDocument]``, holds its document in a type variable:
    # read each field through the arguments the return annotation supplied.
    parameters = getattr(container, "__parameters__", ())
    if not isinstance(parameters, tuple):
        # A builtin generic such as ``list`` holds no document in a field.
        parameters = ()
    arguments = dict(zip(parameters, typing.get_args(returned), strict=False))
    return frozenset(
        name
        for name, field in fields.items()
        if _is_document(arguments.get(field, field), document_type)
    )


def _document_factories(returns: Mapping[str, Any], document_type: type) -> frozenset[str]:
    """Callables that return the document itself, which is the only kind that binds directly."""
    return frozenset(
        name for name, returned in returns.items() if _is_document(returned, document_type)
    )


def _document_carriers(
    returns: Mapping[str, Any], document_type: type
) -> Mapping[str, frozenset[str]]:
    """Callables that return something holding a document, mapped to where it is held."""
    carriers = {
        name: attributes
        for name, returned in returns.items()
        if not _is_document(returned, document_type)
        and (attributes := _document_attributes(returned, document_type))
    }
    return MappingProxyType(carriers)


def _type_names(document_type: type) -> Mapping[str, IdfKitType]:
    """Map the three container type names onto the kinds the analyzer infers.

    Every name comes from the library's own classes. The document is the anchor, its subscript
    names the collection, and the collection's subscript names the object where it can, falling
    back to what adding to a document returns when the collection's is a type variable.
    """
    from idfkit_lsp.analyzer import IdfKitType

    collection_type = _resolved_class(document_type, _COLLECTION_ROUTE)
    if collection_type is None:
        return MappingProxyType({})

    object_type = _resolved_class(collection_type, _COLLECTION_ROUTE)
    if object_type is None or object_type is collection_type:
        object_type = _resolved_class(document_type, _OBJECT_ROUTE)
    if object_type is None:
        return MappingProxyType({})

    names = {name: IdfKitType.DOCUMENT for name in _document_type_names(document_type)}
    names[collection_type.__name__] = IdfKitType.COLLECTION
    names[object_type.__name__] = IdfKitType.OBJECT
    return MappingProxyType(names)


def _document_type_names(document_type: type) -> set[str]:
    """Every name the library gives a document type, any of which may appear in an annotation.

    From idfkit 1.3.0 that is ``AnyIDFDocument``, one stand-in per release such as
    ``IDFDocumentV24_1``, aliases of those such as ``IDFDocumentAllVersions``, and unions of them
    such as ``IDFDocumentSince24_1``. The classes are read from the class hierarchy and the other
    names from the library's loaded modules, so a release that adds one is recognised with
    nobody editing this server.
    """
    package = document_type.__module__.split(".")[0]
    classes = {document_type}
    pending = list(document_type.__subclasses__())
    while pending:
        subclass = pending.pop()
        if subclass.__module__.split(".")[0] == package and subclass not in classes:
            classes.add(subclass)
            pending.extend(subclass.__subclasses__())

    names = {document_class.__name__ for document_class in classes}
    for module_name, module in list(sys.modules.items()):
        if module is None or not (module_name == package or module_name.startswith(f"{package}.")):
            continue
        for name, value in list(vars(module).items()):
            if not name.startswith("_") and _names_a_document(value, classes):
                names.add(name)
    return names


def _names_a_document(value: Any, classes: set[type]) -> bool:
    """Whether *value* is one of the document classes, or a union made only of them."""
    if inspect.isclass(value):
        return value in classes
    if typing.get_origin(value) in (typing.Union, types.UnionType):
        members = typing.get_args(value)
        return bool(members) and all(
            inspect.isclass(member) and member in classes for member in members
        )
    return False


def derive_surface(members: Mapping[str, Any]) -> LibrarySurface:
    """Derive a surface from a library's public members, or report that it could not be."""
    returns = _returns(members)
    document_type = _document_type(returns)
    if document_type is None:
        log.warning("library_surface: no document type found; the surface is empty")
        return _EMPTY_SURFACE

    factories = _document_factories(returns, document_type)
    carriers = _document_carriers(returns, document_type)
    type_names = _type_names(document_type)
    if not factories or not type_names:
        log.warning("library_surface: derivation incomplete; the surface is empty")
        return _EMPTY_SURFACE

    log.debug(
        "library_surface: derived %d factories, %d carriers and %d type names",
        len(factories),
        len(carriers),
        len(type_names),
    )
    return LibrarySurface(
        document_factories=factories,
        document_carriers=carriers,
        type_names=type_names,
        source="derived",
    )


def public_members() -> Mapping[str, Any]:
    """The installed library's public surface, as name to object."""
    try:
        import idfkit
    except Exception:
        # A server whose library is missing still has to start, and then answer nothing.
        log.warning("library_surface: idfkit could not be imported", exc_info=True)
        return {}

    members: dict[str, Any] = {}
    for name in dir(idfkit):
        if name.startswith("_"):
            continue
        try:
            members[name] = getattr(idfkit, name)
        except Exception:
            # A lazy attribute that raises on access is simply not part of the surface.
            log.debug("library_surface: %s could not be read", name, exc_info=True)
    return members


@lru_cache(maxsize=1)
def load_library_surface() -> LibrarySurface:
    """The derived surface, resolved once and held for the life of the process."""
    return derive_surface(public_members())
