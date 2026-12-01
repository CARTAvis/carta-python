---
name: Bug report
about: Create a report to help us improve
title: ''
labels: ''
assignees: ''

---

**Describe the bug**
A clear and concise description of what the bug is.

**To Reproduce**
A short script that shows the problem. Remove the security token from any URL, for example `?token=...`.

```python
from carta import Session, Chrome

session = Session.start_and_create(Chrome())
...
```

**Error message**
The full traceback, if there is one.

```
```

**Expected behavior**
A clear and concise description of what you expected to happen.

**Screenshots or images**
If applicable, add screenshots or the images that the script saved.

**Platform info (please complete the following information):**
 - OS [e.g. macOS Sequoia, Ubuntu 24.04]:
 - Python version [e.g. 3.12]:
 - carta-python version [`python -c "import carta; print(carta.__version__)"`]:
 - CARTA version [`session.carta_version`, or the version in the CARTA GUI]:
 - CARTA installation [e.g. desktop app, backend and frontend build, CARTA controller]:
 - How the session is created [e.g. `Session.interact`, `Session.create`, `Session.start_and_create`]:
 - Browser and driver, for sessions in a headless browser [e.g. Chrome 140, chromedriver 140]:

**Additional context**
Add any other context about the problem here.
