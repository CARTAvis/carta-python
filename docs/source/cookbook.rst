Cookbook
========

Complete scripts for standard figures. Each script has a ``figure`` function, which takes a session and the paths, and can also be run from the command line with the URL and the session ID of an open CARTA window. The tests run every script against a real CARTA, so they stay correct.

Change the paths, the regions and the noise boxes for your data. The paths of images are on the computer where the backend runs; the output files are written where Python runs.

Moment 0 map with contours and the beam
---------------------------------------

A moment 0 map, with contours at 3, 5, 10 and 20 times the noise, which is measured in a corner without emission, and the publication style for a journal.

.. literalinclude:: cookbook/moment0_contours.py
   :language: python

Channel map
-----------

A grid of channels in velocity, with a label in each panel. The channel map is turned off again afterwards.

.. literalinclude:: cookbook/channel_map.py
   :language: python

PV diagram with contours
------------------------

A position-velocity diagram along a cut, with contours at multiples of the noise of the PV image.

.. literalinclude:: cookbook/pv_diagram.py
   :language: python

RGB color blending
------------------

Three images, such as three lines, blended in red, green and blue. The images must be aligned on the sky.

.. literalinclude:: cookbook/rgb_blending.py
   :language: python

Spectrum of a region
--------------------

The integrated spectrum of a source in velocity, written to a CSV file. Use ``spectrum.to_astropy()`` for an astropy table instead.

.. literalinclude:: cookbook/spectrum.py
   :language: python

Two images matched side by side
-------------------------------

Two images in two panels, matched on the sky, such as the continuum and a moment map.

.. literalinclude:: cookbook/matched_images.py
   :language: python
