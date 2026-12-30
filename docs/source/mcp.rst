Using CARTA with an AI program (MCP)
====================================

An AI program which supports the Model Context Protocol (MCP), such as Claude Desktop, can use the CARTA window which is open on your computer. You ask in your own words, for example "open these two images, match them and draw contours at 3, 5 and 10 times the noise", and you see each step in CARTA. You do not need to know Python.

An agent which can write and run Python can use carta-python directly instead; see :doc:`agents`.

Set it up
---------

Install carta-python with the part for MCP. This needs Python 3.11 or later:

.. code-block:: shell

    pip install --pre "carta-python[mcp]"

Then find the full path of the command. On Windows, use ``where`` in place of ``which``:

.. code-block:: shell

    which carta-python

Add the command to the settings of the AI program. For Claude Desktop, open *Settings > Developer > Edit Config*, and give the path which you have found:

.. code-block:: json

    {
      "mcpServers": {
        "carta": {
          "command": "/full/path/of/carta-python",
          "args": ["mcp"]
        }
      }
    }

Start the AI program again, open CARTA, and ask, for example, "What is open in CARTA?". The AI program can also open CARTA itself; see :ref:`mcp-start`.

CARTA must allow scripts. The desktop app does; a server which is started from the command line needs ``--enable-scripting``. If CARTA uses another settings folder, add ``"--settings-folder"`` and the folder to ``args``.

.. _mcp-start:

Let it open CARTA
-----------------

If CARTA is not open, you can ask, for example, "Open CARTA in the folder /data/m51". You see the window and can work in it. It stays open when the AI program ends. On Windows, some AI programs end everything that they have started, also CARTA; the program is told to say so then. The program can close only a CARTA which it has opened itself, and asks you first if you have worked in it.

For many figures you can ask for CARTA in the background. Then there is no window, and CARTA ends together with the AI program. This needs Chrome or Chromium and another part of carta-python: ``pip install --pre "carta-python[mcp,browser]"``.

It looks for CARTA in these places:

* macOS: the apps ``CARTA*.app`` in ``/Applications`` and in the folder ``Applications`` of your home folder.
* Windows: the list of installed programs.
* Linux: the applications menu. An AppImage puts itself there with *Show in Applications Menu*.
* On every system, the servers ``carta_backend`` and ``carta`` on ``PATH``. Such a server opens the page in your browser, and ends one minute after you have closed the page.

If it is somewhere else, or you have several, add ``"--carta"`` and the full path of the app, the AppImage or the server to ``args``. CARTA 5 and 6 have another server, which cannot be used here, so they are never started. An AppImage cannot run in the background; give the path of a server for that.

Use a CARTA on another computer
-------------------------------

If your institute has a CARTA controller, the AI program can use the window which you have open there in your browser.

1. Log in once in a terminal, with the address of the controller. Only you do this; the AI program never needs your password:

   .. code-block:: shell

       carta-python auth login https://carta.example.org/

2. Open CARTA in your browser, choose *File > Server > Copy Python connection*, and paste the text into the conversation. It has the address and the number of your window, and no token.

After the page is loaded again, the window has another number, so copy the text again. When the login has ended, the AI program gives you the command of the first step.

Images are on the computer of the controller, and so is what ``save_image`` and ``save_workspace`` write. ``export_figure`` writes on your computer. The results say which computer it is.

Saving a workspace needs a controller which accepts it. An older controller can refuse it as too large or malformed. The other tools work without this.

The login is used only for the address for which you made it. An address with ``token=`` in it, which a CARTA server on your own computer gives, is refused: everybody who has it can control that CARTA. The AI program finds a CARTA on the same computer without it.

What it can do
--------------

.. list-table::
   :header-rows: 1
   :widths: 30 55 15

   * - Tool
     - What it does
     - Effect
   * - ``connect``
     - Connects to the open CARTA window, or lists the windows if there are several. Also connects to one of a controller
     - changes
   * - ``start_carta``
     - Opens CARTA and connects to it
     - changes
   * - ``close_carta``
     - Closes a CARTA which it has opened
     - can delete
   * - ``get_state``
     - Reads what is open and selected
     - reads
   * - ``take_screenshot``
     - Shows the window to the AI program
     - reads
   * - ``get_changes``
     - Tells what you have changed, and can wait for you
     - reads
   * - ``list_files``
     - Lists the files which CARTA can open
     - reads
   * - ``open_images``
     - Opens images beside the others
     - changes
   * - ``set_view``
     - Sets the channel, colors, contours, zoom and matching
     - changes
   * - ``add_regions``
     - Draws regions, annotations and texts
     - changes
   * - ``open_catalog``
     - Opens a catalog and draws its sources
     - changes
   * - ``get_statistics``, ``get_spectrum``, ``fit_gaussians``, ``measure_light_curve``
     - Measure an image or a region
     - reads
   * - ``make_moments``, ``make_pv``
     - Make new images from a cube
     - changes
   * - ``export_figure``, ``save_image``, ``save_workspace``
     - Write a figure (PNG, PDF or SVG), a FITS or CASA file, or a workspace
     - writes
   * - ``open_workspace``
     - Lists the workspaces, or opens one, which replaces everything in the window
     - can delete
   * - ``change_preferences``
     - Changes preferences for the open images, or stores them if you ask for that
     - can store
   * - ``search_capabilities``
     - Finds other features of carta-python, and preferences
     - reads
   * - ``call_method``
     - Uses one of them
     - can delete

The AI program knows the effect of each tool, and can ask you before it uses one which writes or deletes. How it asks is a setting of that program.

What it cannot do
-----------------

* It uses only a CARTA on the same computer, or one of a CARTA controller to which you have logged in yourself.
* No tool runs code.
* It does not replace a file unless the AI program says so with ``overwrite``.
* It cannot delete your saved layouts and workspaces.
* It cannot change the preferences which are a permission or a consent, for code snippets and for telemetry.
* It never gives the access token of CARTA or your login to the AI program.

Good to know
------------

* What the tools return, such as the names of files, pictures of the window and measurements, goes to the AI program, and so to the company which runs it. Do not use it with data which must not leave your computer.
* Searches in SIMBAD, VizieR and Splatalogue and images of sky surveys send names, positions or frequencies to these services.
* A change of a preference is for the open images only: it ends when the last image is closed or a workspace is opened. To have it stored, say so, for example "always use viridis from now on". The program is told to store a preference only when you ask for it, and the result says how to go back.
* CARTA shows a sign while a program is connected. Click it to see the last actions, or to stop them.
* Names and texts in files can contain anything. The tools mark them as data, but check what the AI program does with files which you do not know.
