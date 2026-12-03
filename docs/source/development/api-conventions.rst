Properties and methods
======================

The public API follows one rule for reading state:

* Reading one value, without arguments, is a property, even though it sends
  a request to the frontend. For example, ``image.width``,
  ``session.active_view`` and ``image.raster.colormap``.
* Anything else is a method: a call which takes arguments, changes state in
  the frontend or the backend, starts a computation, or combines many values.
  For example, ``session.images()``, ``session.ls(path)`` and
  ``job.state()``.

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

Exceptions
----------

* ``Session.pwd()`` is a method. The frontend only knows the directory after
  asking the backend for the directory's file list, which replaces the list
  shown in the file browser.
* ``ControllerToken.valid()`` is a method, because its result depends on the
  current time.
