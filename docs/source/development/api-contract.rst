Frontend API contract
=====================

The frontend API contract used by ``carta-python`` is extracted from the
wrapper source by ``scripts/extract_api.py``. Run the extractor check after
changing calls to ``call_action`` or ``get_value``:

.. code-block:: shell

   uv run python scripts/extract_api.py --check

The manifest can be regenerated explicitly with:

.. code-block:: shell

   uv run python scripts/extract_api.py --check --write-manifest

Most API paths should be statically discoverable from the source. Special
cases are marked at the call site with a ``carta-api`` comment. The comment
may be a trailing comment on the first line of the call, or a comment on its
own on the line immediately before it. A trailing comment on the previous line
belongs to that line's code and does not apply to the next call.

Resolution is all-or-nothing. A path, response projection or macro argument is
recorded only if every value it may take is a string constant (or, for a path,
an f-string, which becomes a glob). Function parameters, values computed by a
call, and loops over computed iterables are unresolved, even when another
branch assigns a constant, and ``--check`` fails until the call site is
rewritten with explicit values or annotated. ``get_value`` reads its response
projection from either the ``return_path`` keyword or its second positional
argument. For ``call_action(*args)``, the path is the first element of the
list assigned to ``args``; values appended to it later are action arguments,
and macros among them are recorded. A call which unpacks keyword arguments
with ``**`` is unresolved, because they may hide a projection. A macro argument
must be reached from ``self`` or from a parameter listed in ``MACRO_OWNERS`` in
``scripts/extract_api.py``, such as ``image._frame``, which the function does
not reassign; a macro on any other object is unresolved.

Wrappers must be called directly as ``obj.call_action(...)`` or
``obj.get_value(...)``. Referencing either method without calling it, for
example ``f = self.get_value`` or ``functools.partial(self.call_action, ...)``,
or naming it in a string, for example ``getattr(obj, "get_value")`` or
``operator.methodcaller("call_action", ...)``, hides the call site, so
``--check`` reports it as unresolved. ``carta-api`` annotations do not apply to
these uses; rewrite them as direct calls. This also applies inside the plumbing
methods which implement the wrappers.

Compatibility policy
--------------------

The ``carta-frontend compatibility`` workflow checks the generated manifests
against the current ``dev`` branch of carta-frontend: carta-python ``dev``
tracks carta-frontend ``dev``, not a released version. The workflow runs on
every pull request, whatever its base branch, on pushes to ``dev``, and daily,
so a frontend change which breaks the contract is reported even when no
carta-python pull request is open. It can also be started manually against
another frontend branch, tag or commit.

The enum check is bidirectional. A frontend or protobuf enum member which is
missing from carta-python fails the check as well as a carta-python member
which the frontend no longer defines, so a new frontend enum member turns
carta-python pull requests red until carta-python adds it. Members added only
for contract parity, which the wrapper cannot use yet, are kept in
:obj:`carta.constants` but excluded by the validators of the functions which
would accept them.

Palette colours and fonts
-------------------------

Some frontend values are copied into carta-python and are not enums of the
frontend, so the enum check does not cover them.
``scripts/check_frontend_values.py`` checks them, and the
``carta-frontend compatibility`` workflow runs it after its other checks. To
run it locally against a carta-frontend checkout in which ``npm ci`` has been
run, run it from the carta-python repository, so that ``uv run`` uses the
project's environment:

.. code-block:: shell

   uv run scripts/check_frontend_values.py ../carta-frontend

* :obj:`carta.constants.PaletteColor`: its members must be the frontend's
  ``SUPPORTED_COLORS`` (``src/utilities/color/constants.ts``) with an
  ``auto-`` prefix, and its ``rgb_light`` and ``rgb_dark`` values, from
  ``LIGHT_THEME`` and ``DARK_THEME`` in :obj:`carta.constants`, the Blueprint
  colours ``Colors.<NAME>2`` and ``Colors.<NAME>4`` which
  ``getColorForTheme`` uses. When the frontend upgrades Blueprint, replace
  ``LIGHT_THEME`` and ``DARK_THEME`` with the output of:

  .. code-block:: shell

     uv run scripts/update_palette_colours.py ../carta-frontend

* :obj:`carta.constants.FontFamily` and :obj:`carta.constants.FontStyle`: the
  frontend's font list, ``FONTS`` in ``src/ast_wrapper/canvasGrf.ts``,
  must have the font of family ``f`` and style ``s`` at index ``4 * f + s``.

* Ranges which the frontend checks, and which carta-python has only for the
  documentation: ``MAX_GRID_SIZE`` in :obj:`carta.channel_map`,
  ``ALPHA_RANGES`` and ``GAMMA_RANGE`` in :obj:`carta.raster`, ``RANGES`` in
  :obj:`carta.wcs_overlay` and ``STYLE_RANGES`` in :obj:`carta.region`. A validator
  such as ``Number(1, 10, enforced=False)`` describes such a range, but leaves
  the check to the frontend.

Response projections
--------------------

Each manifest entry has a single ``return_path`` field. If call sites use
different projections for the same API, the manifest contains one entry per
distinct projection, each listing the wrapper methods which use that
projection, so the frontend checker validates every projection without special
handling. Each projection can be a string, a list, or a dictionary; an empty
string means the complete response is used. Entries for the same API are
sorted by the canonical JSON representation of their projections, and JSON
object keys are sorted when serialising the manifest, so scan order does not
affect the generated contract.

Legacy APIs
-----------

Use ``legacy`` when an API is retained only for compatibility with older
frontend versions. The optional ``until`` value records the last frontend
version which needs the API:

.. code-block:: python

   # carta-api:legacy until=6.1
   self.call_action("oldStore.setValue", value)

An API marked only as ``legacy`` is included in the manifest as a compatibility
entry. If another call site uses the same API without the annotation, the API
is treated as required.

Dynamic APIs
------------

Use ``dynamic`` when the path is intentionally supplied by the user and cannot
be enumerated statically. The path is relative to the wrapper object's base
path. ``*`` is the default wildcard:

.. code-block:: python

   # carta-api:dynamic path=*
   return self.get_value(name)

The shorter form is equivalent:

.. code-block:: python

   # carta-api:dynamic
   return self.get_value(name)

Dynamic annotations should only be used for genuinely open-ended paths. If a
path has a finite set of values, prefer writing those values explicitly so the
extractor can check each API individually. ``plumbing`` methods and frontend
runtime types are not declared with comments: forwarding methods are handled
by the extractor's plumbing rules, while runtime types are declared on their
Python wrapper classes with ``FRONTEND_RUNTIME_TYPE``.
