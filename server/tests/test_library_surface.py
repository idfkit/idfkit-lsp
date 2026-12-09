"""Tests for deriving the source server's library knowledge from the installed library.

Nothing here asserts against a list of names written in this file. Every expectation is either
read back out of the installed library or is about the shape of the derivation, because a test
holding the table the code deleted would put the table straight back.
"""

from __future__ import annotations

import importlib
import inspect
import sys
import textwrap
import types
import typing
import uuid
from typing import TYPE_CHECKING, Any

import idfkit
import pytest

from idfkit_lsp import library_surface
from idfkit_lsp.analyzer import IdfKitType
from idfkit_lsp.library_surface import (
    LibrarySurface,
    derive_surface,
    load_library_surface,
    public_members,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path


@pytest.fixture
def uncached() -> Iterator[None]:
    """Run with the process-wide cache cleared before and after."""
    load_library_surface.cache_clear()
    yield
    load_library_surface.cache_clear()


@pytest.fixture
def surface() -> LibrarySurface:
    return derive_surface(public_members())


def _returned_type(name: str) -> Any:
    """What the installed library says the public callable *name* returns."""
    return library_surface._resolve_return(getattr(idfkit, name))


class TestPublicMembers:
    def test_reads_the_installed_library(self) -> None:
        members = public_members()
        assert members
        assert all(not name.startswith("_") for name in members)
        assert all(getattr(idfkit, name) is obj for name, obj in members.items())


class TestDerivation:
    def test_source_is_derived(self, surface: LibrarySurface) -> None:
        assert surface.source == "derived"

    def test_every_factory_is_a_public_callable(self, surface: LibrarySurface) -> None:
        assert surface.document_factories
        for name in surface.document_factories:
            assert callable(getattr(idfkit, name))

    def test_finds_the_plainly_document_returning_factories(self, surface: LibrarySurface) -> None:
        # Read the expectation out of the library: every public callable whose return annotation
        # resolves to the document type must be found, however many there happen to be.
        document_type = library_surface._document_type(public_members())
        assert document_type is not None
        expected = {
            name
            for name, obj in public_members().items()
            if callable(obj) and not inspect.isclass(obj) and not inspect.ismodule(obj)
            for returned in [library_surface._resolve_return(obj)]
            if returned is not None and library_surface._is_document(returned, document_type)
        }
        assert expected
        assert expected <= surface.document_factories

    def test_finds_a_factory_typed_only_in_its_overloads(self, surface: LibrarySurface) -> None:
        # From idfkit 1.3.0 an implementation may be annotated ``-> object`` and state its real
        # return only in ``@overload`` declarations. Read from the library which ones those are.
        document_type = library_surface._document_type(public_members())
        assert document_type is not None
        overloaded = {
            name
            for name, obj in public_members().items()
            if callable(obj) and not inspect.isclass(obj) and not inspect.ismodule(obj)
            if library_surface._resolve_return(obj) is object
            for returned in [library_surface._overload_return(obj)]
            if returned is not None and issubclass(returned, document_type)
        }
        assert overloaded, "no factory is typed only in overloads; this route is untested"
        assert overloaded <= surface.document_factories

    def test_finds_an_entry_point_that_carries_a_document_in_a_result(
        self, surface: LibrarySurface
    ) -> None:
        # The diagnostics-carrying entry point hands the document back inside a result object.
        # A factory table written by hand had no way to notice it arriving.
        document_type = library_surface._document_type(public_members())
        assert document_type is not None
        assert surface.document_carriers, (
            "nothing carries a document; the carrier route is untested"
        )
        for name, attributes in surface.document_carriers.items():
            returned = _returned_type(name)
            assert not library_surface._is_document(returned, document_type)
            assert attributes == library_surface._document_attributes(returned, document_type)

    def test_a_carrier_is_never_also_a_factory(self, surface: LibrarySurface) -> None:
        # The two sets answer different questions. A name in both would let the analyzer bind a
        # result object as a document, which is the wrong answer this split exists to prevent.
        assert not (surface.document_factories & set(surface.document_carriers))

    def test_the_two_named_regressions_are_covered(self, surface: LibrarySurface) -> None:
        # These two are named because they are the regressions this work exists to close, not
        # because the set is written down: the direct entry point the old table had, and the
        # carrier entry point it did not. They land in different sets because they return
        # different things, and the analyzer has to tell them apart to stay truthful.
        assert "load_idf" in surface.document_factories
        assert "load_idf_with_diagnostics" in surface.document_carriers

    def test_type_names_cover_the_three_kinds(self, surface: LibrarySurface) -> None:
        # The three container kinds, and only those. DOCUMENT_CARRIER names what an entry point
        # returns rather than a type an annotation can mention, so no name maps to it.
        containers = set(IdfKitType) - {IdfKitType.DOCUMENT_CARRIER}
        assert set(surface.type_names.values()) == containers

    def test_type_names_are_the_library_s_own_classes(self, surface: LibrarySurface) -> None:
        # A name is public on the package or, for a document type, on one of the library's own
        # modules: from 1.3.0, idfkit.versioned publishes a stand-in per release and unions of
        # them, and idfkit.document an alias of the any-version stand-in.
        document_type = library_surface._document_type(public_members())
        assert document_type is not None
        modules = [
            module
            for module_name, module in sorted(sys.modules.items())
            if module is not None and module_name.startswith("idfkit.")
        ]
        for name in surface.type_names:
            if hasattr(idfkit, name):
                assert inspect.isclass(getattr(idfkit, name))
                assert getattr(idfkit, name).__name__ == name
            else:
                # A release's stand-in (the latest release's is an alias of the document type
                # itself), an alias of one, or a union of stand-ins.
                owner = next((module for module in modules if hasattr(module, name)), None)
                assert owner is not None, name
                published = getattr(owner, name)
                members = typing.get_args(published) or (published,)
                assert all(
                    inspect.isclass(member) and issubclass(member, document_type)
                    for member in members
                ), name

    def test_every_document_stand_in_is_a_document(self, surface: LibrarySurface) -> None:
        # Each class the library derives from the document type may appear in an annotation.
        document_type = library_surface._document_type(public_members())
        assert document_type is not None
        derived = {
            name
            for name, kind in surface.type_names.items()
            if kind is IdfKitType.DOCUMENT and name != document_type.__name__
        }
        assert derived, "the library derives no document type; this route is untested"

    def test_document_kind_is_what_the_factories_return(self, surface: LibrarySurface) -> None:
        document_type = library_surface._document_type(public_members())
        assert document_type is not None
        assert surface.type_names[document_type.__name__] is IdfKitType.DOCUMENT

    def test_unions_of_document_types_are_documents(self, surface: LibrarySurface) -> None:
        # idfkit 1.3.0 publishes unions of release stand-ins, IDFDocumentSince24_1 among them.
        import idfkit.versioned

        document_type = library_surface._document_type(public_members())
        assert document_type is not None
        unions = [
            name
            for name in dir(idfkit.versioned)
            if not name.startswith("_")
            for value in [getattr(idfkit.versioned, name)]
            if typing.get_origin(value) in (typing.Union, types.UnionType)
            and all(
                inspect.isclass(member) and issubclass(member, document_type)
                for member in typing.get_args(value)
            )
        ]
        assert unions, "the library publishes no union of document types; this route is untested"
        for name in unions:
            assert surface.type_names.get(name) is IdfKitType.DOCUMENT, name


class TestFallback:
    def test_nothing_to_derive_from_yields_an_empty_surface(self) -> None:
        empty = derive_surface({})
        assert empty.source == "fallback"
        assert empty.document_factories == frozenset()
        assert dict(empty.document_carriers) == {}
        assert dict(empty.type_names) == {}

    def test_a_surface_without_a_document_type_yields_nothing(self) -> None:
        def plain() -> str:
            return ""

        assert derive_surface({"plain": plain}).source == "fallback"

    def test_loader_reports_fallback_rather_than_substituting_a_table(
        self, monkeypatch: pytest.MonkeyPatch, uncached: None
    ) -> None:
        monkeypatch.setattr(library_surface, "public_members", dict)
        loaded = load_library_surface()
        assert loaded.source == "fallback"
        assert loaded.document_factories == frozenset()
        assert dict(loaded.document_carriers) == {}
        assert dict(loaded.type_names) == {}


class TestCaching:
    def test_derived_once_per_process(self, uncached: None) -> None:
        assert load_library_surface() is load_library_surface()

    def test_the_loader_derives_from_the_installed_library(self, uncached: None) -> None:
        assert load_library_surface() == derive_surface(public_members())


class TestUnwrapping:
    def test_a_generic_subscript_reduces_to_its_origin(self) -> None:
        # The document type is generic, so an annotation written against it arrives subscripted
        # and must still read as a document.
        document_type = library_surface._document_type(public_members())
        assert document_type is not None
        parameters = getattr(document_type, "__parameters__", ())
        assert parameters, "the document type is no longer generic; this route is untested"
        assert library_surface._is_document(document_type[parameters], document_type)

    def test_a_generic_result_is_read_through_its_arguments(self, surface: LibrarySurface) -> None:
        # From idfkit 1.3.0 a result type holds its document in a type variable, so only reading
        # its fields through the arguments of the return annotation finds the document.
        document_type = library_surface._document_type(public_members())
        assert document_type is not None
        generic = {
            name: returned
            for name in surface.document_carriers
            for returned in [_returned_type(name)]
            if typing.get_args(returned)
        }
        assert generic, "no carrier returns a generic result; this route is untested"
        for name, returned in generic.items():
            found = library_surface._document_attributes(returned, document_type)
            assert found == surface.document_carriers[name]
            bare = library_surface._document_attributes(
                library_surface._unwrap(returned), document_type
            )
            assert not bare, f"{name}'s result names its document directly; substitution untested"


_PROBE_PREAMBLE = """
from __future__ import annotations

from typing import TYPE_CHECKING, Generic, Literal, TypeVar, overload

if TYPE_CHECKING:
    _T = TypeVar("_T")

S = TypeVar("S")


class Base:
    pass


class Doc(Base, Generic[S]):
    pass


class Other(Base):
    pass
"""


@pytest.fixture
def probe(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[[str], Any]]:
    """Import a throwaway module written from source, as the library's overloads are read."""
    monkeypatch.syspath_prepend(str(tmp_path))
    names: list[str] = []

    def load(body: str) -> Any:
        name = f"overload_probe_{uuid.uuid4().hex}"
        source = _PROBE_PREAMBLE + textwrap.dedent(body)
        (tmp_path / f"{name}.py").write_text(source, encoding="utf-8")
        names.append(name)
        return importlib.import_module(name)

    yield load
    for name in names:
        sys.modules.pop(name, None)


class TestOverloads:
    def test_the_shared_class_is_the_return(self, probe: Callable[[str], Any]) -> None:
        # As in idfkit: subscripts that no longer resolve because Literal is unbound, and an
        # overload returning its own type parameter, which is left out.
        module = probe(
            """
            @overload
            def make(*, strict: Literal[True] = ...) -> Doc[Literal[True]]: ...
            @overload
            def make(*, strict: Literal[False]) -> Doc[Literal[False]]: ...
            @overload
            def make(version: type[_T]) -> _T: ...
            def make(version=None, *, strict=True) -> object:
                return Doc()

            del Literal
            """
        )
        assert library_surface._overload_return(module.make) is module.Doc

    def test_an_overload_returning_none_makes_the_return_unknown(
        self, probe: Callable[[str], Any]
    ) -> None:
        module = probe(
            """
            @overload
            def find(name: str) -> Doc[int]: ...
            @overload
            def find(name: None) -> None: ...
            def find(name) -> object:
                return None
            """
        )
        assert library_surface._overload_return(module.find) is None

    def test_an_unresolvable_overload_makes_the_return_unknown(
        self, probe: Callable[[str], Any]
    ) -> None:
        module = probe(
            """
            @overload
            def find(name: str) -> Doc[int]: ...
            @overload
            def find(name: int) -> Missing: ...
            def find(name) -> object:
                return None
            """
        )
        assert library_surface._overload_return(module.find) is None

    def test_a_malformed_quoted_annotation_does_not_raise(
        self, probe: Callable[[str], Any]
    ) -> None:
        module = probe(
            """
            @overload
            def broken(name: str) -> "Doc[": ...
            @overload
            def broken(name: int) -> Doc[int]: ...
            def broken(name) -> object:
                return None
            """
        )
        assert library_surface._overload_return(module.broken) is None

    def test_a_shared_base_that_no_overload_returns_does_not_count(
        self, probe: Callable[[str], Any]
    ) -> None:
        module = probe(
            """
            @overload
            def either(name: str) -> Doc[int]: ...
            @overload
            def either(name: int) -> Other: ...
            def either(name) -> object:
                return None
            """
        )
        assert library_surface._overload_return(module.either) is None

    def test_overloads_under_a_module_level_block_are_read(
        self, probe: Callable[[str], Any]
    ) -> None:
        module = probe(
            """
            if True:
                @overload
                def make(name: str) -> Other: ...
                @overload
                def make(name: int) -> Other: ...
            def make(name) -> object:
                return Other()
            """
        )
        assert library_surface._overload_return(module.make) is module.Other

    def test_a_return_resolved_alone_survives_a_parameter_that_does_not(
        self, probe: Callable[[str], Any]
    ) -> None:
        module = probe(
            """
            def load(schema: Missing) -> Other:
                return Other()
            """
        )
        assert library_surface._resolve_return(module.load) is module.Other
