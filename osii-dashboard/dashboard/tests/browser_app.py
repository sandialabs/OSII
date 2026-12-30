"""Use the real API and Vite proxy without opening windows on the test host."""

import json
import os

from osii.api import desktop_picker
from osii.main import app as app

_folders = iter(json.loads(os.environ["OSII_TEST_FOLDER_CHOICES"]))
_files = iter(json.loads(os.environ["OSII_TEST_FILE_CHOICES"]))


def _next_selection(choices):
    try:
        return next(choices)
    except StopIteration:
        raise FileNotFoundError("No desktop chooser in this test") from None


desktop_picker._choose_folder = lambda initial=None: _next_selection(_folders)
desktop_picker._choose_files = lambda initial=None: _next_selection(_files)
