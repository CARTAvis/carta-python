# Configuration file for the Sphinx documentation builder.
#
# This file only contains a selection of the most common options. For a full
# list see the documentation:
# https://www.sphinx-doc.org/en/master/usage/configuration.html

# -- Path setup --------------------------------------------------------------

# If extensions (or modules to document with autodoc) are in another directory,
# add these directories to sys.path here. If the directory is relative to the
# documentation root, use os.path.abspath to make it absolute, like shown here.
#
import os
import sys
from importlib.metadata import version as _package_version

# The full version, including alpha/beta/rc tags, from the installed package.
# The version is set in pyproject.toml. Read it before the repository root is
# added to sys.path, so that a stale carta_python.egg-info there is not used.
_release = _package_version("carta-python")

#sys.path.insert(0, os.path.abspath('.'))
# We need this to build the docs from the local repository files rather than an installed copy
sys.path.insert(0, os.path.abspath('../..'))

# -- Project information -----------------------------------------------------

project = 'carta-python'
copyright = '2020, Adrianna Pińska'
author = 'Adrianna Pińska'

version = _release

release = version


# -- General configuration ---------------------------------------------------

# Add any Sphinx extension module names here, as strings. They can be
# extensions coming with Sphinx (named 'sphinx.ext.*') or your custom
# ones.
extensions = [
    'sphinx.ext.autodoc',
    'sphinx.ext.napoleon',
    'sphinx_tabs.tabs',
]

napoleon_google_docstring = False
napoleon_use_param = False
napoleon_use_ivar = True

# This mocks out the external dependencies
autodoc_mock_imports = ["selenium", "requests"]

# Add any paths that contain templates here, relative to this directory.
templates_path = ['_templates']

# List of patterns, relative to source directory, that match files and
# directories to ignore when looking for source files.
# This pattern also affects html_static_path and html_extra_path.
exclude_patterns = []


# -- Options for HTML output -------------------------------------------------

# The theme to use for HTML and HTML Help pages.  See the documentation for
# a list of builtin themes.
#
html_theme = 'sphinx_rtd_theme'

# Add any paths that contain custom static files (such as style sheets) here,
# relative to this directory. They are copied after the builtin static files,
# so a file named "default.css" will overwrite the builtin "default.css".
html_static_path = []


# -- Capability manifest -----------------------------------------------------


def write_capabilities(app, exception):
    """Publish the manifest of carta.capabilities() as capabilities.json next to the HTML pages."""
    if exception is not None or app.builder.format != "html":
        return
    import json

    import carta

    with open(os.path.join(app.outdir, "capabilities.json"), "w", encoding="utf-8") as f:
        json.dump(carta.capabilities(), f, indent=1)


def setup(app):
    app.connect("build-finished", write_capabilities)
