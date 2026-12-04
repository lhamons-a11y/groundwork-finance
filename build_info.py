"""The build as installed (item 119 quiet updates, gw 2.0/UPDATES_AND_WATCH.md). A patch names the builds it applies to
by this; it is read by launch.py before any patch is loaded, so it is always the installed build's own. Bumped with
GW_VERSION for every full release (smoke s149 holds them together); a patch never changes it."""
BASE_VERSION = '20261119-2.1.47'
