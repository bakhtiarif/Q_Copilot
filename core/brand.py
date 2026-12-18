# SPDX-License-Identifier: GPL-2.0-or-later
"""What makes this plugin itself. The code shared with Q-Copilot MCP (listed in shared_code.json) reads its name, logger
and folder names from here, so the shared files stay identical in both plugins."""

PRODUCT = "Q-Copilot"
LOG_NAME = "q_copilot"
FILE_SLUG = "qcopilot"  # temporary and cache folder names
UA_NAME = "QCopilot-QGIS-Plugin"
AI_USER = "the assistant"  # who works with the connections and folders
FOLDERS_STEP = "click 'Folders' on the Q-Copilot start screen (or in the '+' menu)"
DATA_STEP = "click 'Data' on the Q-Copilot start screen (or in the '+' menu)"
