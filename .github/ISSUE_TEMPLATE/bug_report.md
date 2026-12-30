---
name: Bug report
about: Create a report to help us improve
title: ''
labels: bug
assignees: ''

---

**Describe the bug**
<!-- A clear and concise description of what the bug is. -->

**To Reproduce**
<!--
A short script that shows the problem, for example:

    from carta import Session, Chrome

    session = Session.start_and_create(Chrome())
    ...

Remove security tokens before you post: the ?token=... part of any URL, token strings passed to BackendToken or ControllerToken, and the contents of controller token files. Check the error message and any CARTA output below as well.
-->

```python

```

**Error message**
<!-- The full traceback, if there is one, and the output of the CARTA backend if you have it. -->

```

```

**Expected behavior**
<!-- A clear and concise description of what you expected to happen. -->

**Screenshots or images**
<!-- If applicable, add screenshots or the images that the script saved. -->

**Platform info (please complete the following information):**
 - OS: <!-- e.g. macOS Sequoia, Ubuntu 24.04 -->
 - Python version: <!-- e.g. 3.12 -->
 - carta-python version: <!-- python -c "import carta; print(carta.__version__)". If that fails, pip show carta-python or pip show carta. For a source checkout, the branch or commit. -->
 - CARTA version: <!-- session.carta_version, or the version in the CARTA GUI -->
 - CARTA installation: <!-- e.g. desktop app, backend and frontend build, CARTA controller; local or on a remote host -->
 - How the session is created: <!-- e.g. Session.attach, Session.interact, Session.start_and_interact, Session.create, Session.start_and_create -->
 - Browser and driver: <!-- for sessions that carta-python opens in a browser, e.g. Chrome 140, chromedriver 140, headless or not -->

**Additional context**
<!-- Add any other context about the problem here. -->
