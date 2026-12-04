"""
Groundwork — Version Information
Single source of truth for the application version.
"""

# Version scheme (Rob 2026-11-13): RELEASE.FEATURES.WEEK
#   RELEASE   the release number (2 for Groundwork 2)
#   FEATURES  how many times features have been added in this release (1 = the first feature batch after 2.0)
#   WEEK      the ISO week number of the year the build is released in (2026-11-13 is week 46)
# e.g. 2.1.47. The fourth part is Windows' build number, kept at 0. server.py / app.js GW_VERSION carry the release
# date before it (YYYYMMDD-2.1.47), which is what the update check compares.
VERSION       = "2.1.47.3"
VERSION_TUPLE = (2, 1, 47, 0)
APP_NAME      = "Groundwork"
RELEASE_YEAR  = "2026"

# The live update check reads a static manifest from the website
# (see server.py UPDATE_MANIFEST_URL). Groundwork does not depend on the
# GitHub releases API.
