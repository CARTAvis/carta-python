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

Exceptions
----------

* ``Session.pwd()`` is a method. The frontend only knows the directory after
  asking the backend for the directory's file list, which replaces the list
  shown in the file browser.
* ``ControllerToken.valid()`` is a method, because its result depends on the
  current time.
