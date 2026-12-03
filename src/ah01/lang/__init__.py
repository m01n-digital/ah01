"""Message catalogs. One module per language and source module: de_core.py holds the German texts
of core.py, de_gallery.py those of the viewer, de_memory.py those of the shared memory, and so on. Each exports MESSAGES = {english: translation}.

tests/test_i18n.py checks that every t("...") literal in the source has a German entry and that both
sides use the same placeholders.
"""
