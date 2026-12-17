"""Copying blt's database to Snowflake: every table, and the assets with
their verdicts as they stand each day. See docs/snowflake.md.

- settings: where the Snowflake account is and how blt signs in (key pair).
- load:     Snowflake tables from blt's, and the SQL that fills them.
- mirror:   one run - read what changed through the API, load it.
- cli:      blt-snowflake check | mirror | setup.
"""
