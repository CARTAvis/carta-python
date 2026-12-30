Properties and methods
======================

The public API follows one rule for reading state:

* Reading one value, without arguments, is a property, even though it sends
  a request to the frontend. For example, ``image.width``,
  ``session.active_view`` and ``image.raster.colormap``.
* Anything else is a method: a call which takes arguments, changes state in
  the frontend or the backend, starts a computation, or combines many values.
  For example, ``session.images()``, ``session.ls(path)``, ``job.state()``
  and ``image.describe()``.

Every setter has a matching property, so that a script can check what it
set. A property returns the value in effect, which can differ from the value
that was set: for example, the clip range computed from a percentile rank.
A setter which sets several values, such as ``set_bias_and_contrast``, has
one property for each value instead: ``bias`` and ``contrast``.

Names
-----

* A property has the name of its setter without ``set_``: ``set_visible``
  and ``visible``, ``set_zoom_level`` and ``zoom_level``.
* A boolean property describes the state, without ``is_``: ``visible``,
  ``applied``, ``spatial_matching``, ``colormap_inverted``. ``is_`` is used
  only when the name without it would read as another kind of value:
  ``image.is_spatial_reference`` is a boolean, but
  ``session.spatial_reference`` is an image.

Descriptions
------------

``Image.describe()``, ``ColorBlending.describe()`` and ``Session.describe()``
return many properties at once, read in a few requests with list and dict
return paths. A key of a description is the name of a property, and nested
objects such as ``image.raster`` are nested dictionaries under the attribute
name. A value is the value of the property converted to plain JSON: an enum
member becomes its name, a named tuple becomes a dictionary, and other tuples
become lists. A new property must be added to the description of its
object: the tests in ``tests/test_describe.py`` find every public property,
check that it is in the description with the same value, and fail for a
property which is neither described nor in their list of exclusions.

Type annotations
----------------

The package has a ``py.typed`` marker, so type checkers read its annotations.
The classes and methods which scripts use are annotated. Some helper
functions and classes, for example in ``carta.units`` and ``carta.util``, and
internal modules, such as ``carta.validation``, ``carta.protocol`` and
``carta.version``, are only partly annotated, and the package as a whole does
not pass a type check yet. When you add or change a
public method:

* Start its module with ``from __future__ import annotations``, and import types
  which only the annotations need in an ``if TYPE_CHECKING:`` block, so that
  the import does not change which modules are loaded. ``carta.session``
  must not import ``carta.browser`` at run time.
* Annotate a parameter with the type which its docstring describes. A
  parameter which takes an enum is annotated with the enum class, even though
  its values are accepted too.
* A parameter validated with ``IterableOf`` is a ``Collection``, because
  iterators are refused, or a ``Sequence`` if the method indexes it. At run
  time ``IterableOf`` accepts ordered collections, such as lists, tuples,
  ranges and numpy arrays, and refuses strings, bytes, sets and
  dictionaries. Give it ``unordered=True`` where the order of the values does
  not matter, such as a list of IDs, to accept sets too.
* A parameter which takes several kinds of values, such as a world
  coordinate, uses a type alias from ``carta/_typing.py``. Describe a new
  alias in the "Type aliases" section of ``docs/source/carta.rst``.
* A decorator must keep the signature of the function which it decorates, as
  ``validate``, ``cached`` and ``deprecated`` do, so that editors still show
  the parameters.
* Define enums with a ``class`` statement, not with the functional API,
  because type checkers cannot see the members of a functional enum.
* Add typical calls to ``tests/typing/usage.py``, with ``assert_type`` for
  the types which they return, and a call which must be reported, marked
  with ``# pyright: ignore[...]``. The CI checks this file with
  ``uv run pyright``.

The docstrings still describe the types, in more detail than the
annotations. The documentation shows the annotations in the signatures.

The annotations are only read by type checkers and editors. Many of them name
types which are imported only for type checkers, so ``typing.get_type_hints``
raises ``NameError`` for them at run time.

Exceptions
----------

* ``Session.pwd()`` is a method. The frontend only knows the directory after
  asking the backend for the directory's file list, which replaces the list
  shown in the file browser.

The MCP server
--------------

The tool ``call_method`` of the MCP server (:doc:`../mcp`) calls only methods which are allowed by hand. Add each new public method or property to ``_ALLOWED_TEXT`` or ``_REFUSED_TEXT`` in ``carta/_mcp_methods.py``; a unit test fails until you do. Refuse what runs code, gives access to the login or to other sessions, or changes something which stays after the session. A method which sends something to a service on the internet also belongs in ``SENDS_ONLINE``.
