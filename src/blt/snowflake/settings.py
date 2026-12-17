"""Where the Snowflake account is and how blt signs in to it.

Key-pair sign-in only (Snowflake's SNOWFLAKE_JWT): the user's public key
is registered on their Snowflake user, and blt holds the private key, as
PEM text, with its passphrase if it has one. Never a password.

From the environment (config/blt.env) for `blt-snowflake`, or from the
"blt Snowflake target" Prefect block (blt.flows.snowflake) for the flow:

    SNOWFLAKE_ACCOUNT            the account identifier, e.g. myorg-myaccount
    SNOWFLAKE_USER               the user the key is registered on
    SNOWFLAKE_ROLE               optional: the role to use
    SNOWFLAKE_WAREHOUSE          the warehouse that runs the loads
    SNOWFLAKE_DATABASE           where the tables go ...
    SNOWFLAKE_SCHEMA             ... and in which schema
    SNOWFLAKE_PRIVATE_KEY_PATH   the private key's PEM file, or:
    SNOWFLAKE_PRIVATE_KEY        the PEM text itself
    SNOWFLAKE_PRIVATE_KEY_PASSPHRASE   if the key is encrypted
    SNOWFLAKE_TABLE_PREFIX       optional: put before every table's name
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class SnowflakeTarget(BaseModel):
    """Everything needed to sign in and to know where the tables go."""

    account: str = Field(description="Account identifier, e.g. myorg-myaccount.")
    user: str = Field(description="The Snowflake user the public key is registered on.")
    role: str | None = Field(
        default=None, description="The role to use; the user's default if unset."
    )
    warehouse: str = Field(description="The warehouse the loads run on.")
    database: str = Field(description="The database the tables go in.")
    schema_: str = Field(alias="schema", description="The schema the tables go in.")
    private_key: SecretStr = Field(description="The private key, PEM text.")
    private_key_passphrase: SecretStr | None = Field(
        default=None, description="The private key's passphrase, if it is encrypted."
    )
    table_prefix: str = Field(default="", description="Put before every table's name.")

    model_config = {"populate_by_name": True}

    def connect_args(self) -> dict[str, Any]:
        """snowflake.connector.connect's arguments. Holds the key: never log it."""
        args: dict[str, Any] = {
            "account": self.account,
            "user": self.user,
            "authenticator": "SNOWFLAKE_JWT",
            "private_key": self.private_key.get_secret_value(),
            "warehouse": self.warehouse,
            "database": self.database,
            "schema": self.schema_,
            "application": "blt",
            "session_parameters": {"TIMEZONE": "UTC", "QUERY_TAG": "blt-mirror"},
        }
        if self.private_key_passphrase is not None:
            args["private_key_password"] = self.private_key_passphrase.get_secret_value()
        if self.role:
            args["role"] = self.role
        return args

    def where(self) -> str:
        """Where the tables go, for logs: no secrets in it."""
        role = f" as {self.role}" if self.role else ""
        return f"{self.account} {self.database}.{self.schema_} ({self.user}{role})"


class SnowflakeEnv(BaseSettings):
    """The SNOWFLAKE_* settings, as config/blt.env gives them."""

    model_config = SettingsConfigDict(
        env_prefix="SNOWFLAKE_", env_file="config/blt.env", extra="ignore"
    )

    account: str
    user: str
    role: str | None = None
    warehouse: str
    database: str
    schema_: str = Field(validation_alias="SNOWFLAKE_SCHEMA")
    private_key_path: Path | None = None
    private_key: SecretStr | None = None
    private_key_passphrase: SecretStr | None = None
    table_prefix: str = ""

    @model_validator(mode="after")
    def _one_key(self) -> SnowflakeEnv:
        if (self.private_key_path is None) == (self.private_key is None):
            raise ValueError(
                "Set one of SNOWFLAKE_PRIVATE_KEY_PATH (the PEM file) or SNOWFLAKE_PRIVATE_KEY."
            )
        return self

    def target(self) -> SnowflakeTarget:
        if self.private_key_path is not None:
            key = SecretStr(self.private_key_path.expanduser().read_text())
        else:
            assert self.private_key is not None
            key = self.private_key
        if "PRIVATE KEY" not in key.get_secret_value():
            raise ValueError("The private key is not PEM text (no PRIVATE KEY header).")
        return SnowflakeTarget(
            account=self.account,
            user=self.user,
            role=self.role or None,
            warehouse=self.warehouse,
            database=self.database,
            schema_=self.schema_,
            private_key=key,
            private_key_passphrase=self.private_key_passphrase or None,
            table_prefix=self.table_prefix,
        )


def connect(target: SnowflakeTarget) -> Any:
    """A Snowflake connection, signed in with the key pair."""
    import snowflake.connector

    return snowflake.connector.connect(**target.connect_args())
