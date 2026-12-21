"""
Fail-closed checks of the PostgreSQL test clean-up (tests/pg_cleanup.py).

No database is used: a recording fake connection answers the read-only
catalogue queries with synthetic inventories and records every
statement. Each refusal must happen before any destructive statement
(AC-35, AC-39 to AC-42). No schema, privilege, publication or other
object is created anywhere.
"""

import pytest

import pg_cleanup
from pg_cleanup import QUERIES


DATABASE = "careeros_rebuild_test"

# A clean inventory, shaped like the real test database (Phase 3.8 §1).
CLEAN = {
    "database": [(DATABASE,)],
    "extensions": [("plpgsql", "1.0", "pg_catalog"), ("vector", "1.0.0", "extensions")],
    "public_schema": [("careeros_rebuild", None)],
    "public_acl": [],
    "settings": [],
    "default_privileges": [],
    "schemas": [("extensions",), ("information_schema",), ("pg_catalog",), ("pg_toast",), ("public",)],
    "external_dependencies": [],
    "vector": [("1.0.0", None)],
}

DESTRUCTIVE_WORDS = ("DROP", "CREATE", "ALTER", "GRANT", "REVOKE", "TRUNCATE", "DELETE", "LOCK", "SET", "DO")


class _Result:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return list(self._rows)

    def scalar(self):
        return self._rows[0][0] if self._rows else None


class RecordingConnection:
    """Answers the catalogue queries from a synthetic inventory; records everything."""

    def __init__(self, inventory):
        self.inventory = inventory
        self.statements = []
        self._by_text = {" ".join(sql.split()): name for name, sql in QUERIES.items()}

    def execute(self, clause):
        statement = " ".join(str(clause).split())
        self.statements.append(statement)
        name = self._by_text.get(statement)
        if name is not None:
            return _Result(self.inventory[name])
        if statement == "SELECT version_num FROM alembic_version":
            return _Result([("head",)])
        if statement == " ".join(pg_cleanup.VERIFY_QUERIES["guard_functions"].split()):
            return _Result([(name,) for name in sorted(pg_cleanup.GUARD_FUNCTIONS)])
        if statement == " ".join(pg_cleanup.VERIFY_QUERIES["guard_triggers"].split()):
            return _Result(sorted(pg_cleanup.GUARD_TRIGGERS))
        return _Result([])

    def destructive(self):
        return [s for s in self.statements if s.split()[0].upper() in DESTRUCTIVE_WORDS]


def inventory(**changes):
    data = {key: list(value) for key, value in CLEAN.items()}
    data.update(changes)
    return data


def baseline():
    return pg_cleanup.read_inventory(RecordingConnection(CLEAN))


def run(data):
    upgrades = []
    connection = RecordingConnection(data)
    error = None
    try:
        pg_cleanup.rebuild_public(
            connection,
            expected_database=DATABASE,
            baseline=baseline(),
            upgrade=upgrades.append,
            head="head",
        )
    except (pg_cleanup.CleanupRefused, pg_cleanup.CleanupVerificationFailed) as caught:
        error = caught
    return connection, upgrades, error


def assert_refused_before_anything_destructive(data, *expected):
    connection, upgrades, error = run(data)

    assert isinstance(error, pg_cleanup.CleanupRefused)
    for fragment in expected:
        assert fragment in str(error)
    # Only the read-only catalogue queries were issued (AC-42).
    assert connection.destructive() == []
    assert set(connection.statements) <= {" ".join(sql.split()) for sql in QUERIES.values()}
    assert all(s.startswith(("SELECT", "WITH")) for s in connection.statements)
    assert upgrades == []
    return str(error)


# --- control: a clean inventory is accepted ---------------------------------


def test_clean_inventory_is_accepted_and_rebuilt_in_order():
    connection, upgrades, error = run(inventory())

    assert error is None
    assert len(upgrades) == 1
    destructive = connection.destructive()
    assert destructive[:4] == [
        "SET LOCAL lock_timeout = '10s'",
        "DROP SCHEMA public CASCADE",
        "CREATE SCHEMA public",
        'ALTER SCHEMA public OWNER TO "careeros_rebuild"',
    ]
    # Every catalogue check ran before the first destructive statement.
    first = connection.statements.index(destructive[0])
    checked = {" ".join(QUERIES[name].split()) for name in QUERIES}
    assert checked <= set(connection.statements[:first])
    assert not any("TRUNCATE" in s or "EXTENSION" in s for s in connection.statements)


def test_temporary_schemas_and_global_default_privileges_are_allowed():
    data = inventory(
        schemas=CLEAN["schemas"] + [("pg_temp_3",), ("pg_toast_temp_3",)],
        default_privileges=[("careeros_rebuild", None, "r", "{=r/careeros_rebuild}")],
    )
    connection, upgrades, error = run(data)

    # Accepted; the global entry differs from the clean baseline, so the
    # post-rebuild comparison (AC-33) is what reports it.
    assert isinstance(error, pg_cleanup.CleanupVerificationFailed)
    assert "default privileges changed" in str(error)
    assert upgrades


# --- AC-35: extensions -------------------------------------------------------


def test_refuses_an_extension_installed_in_public():
    data = inventory(extensions=[("plpgsql", "1.0", "pg_catalog"), ("vector", "1.0.0", "public")])
    assert_refused_before_anything_destructive(data, "extension 'vector' is installed in schema public")


def test_refuses_when_vector_is_missing():
    data = inventory(extensions=[("plpgsql", "1.0", "pg_catalog")])
    assert_refused_before_anything_destructive(data, "required extension 'vector' is not installed")


def test_refuses_when_plpgsql_is_missing():
    data = inventory(extensions=[])
    assert_refused_before_anything_destructive(data, "required extension 'plpgsql' is not installed")


# --- AC-39: default privileges tied to public --------------------------------


def test_refuses_default_privileges_tied_to_public():
    data = inventory(default_privileges=[("careeros_rebuild", "public", "r", "{app=r/careeros_rebuild}")])
    message = assert_refused_before_anything_destructive(
        data, "default privileges of role 'careeros_rebuild'", "tied to schema public"
    )
    assert "app=r" not in message  # names metadata, not the privilege contents


# --- AC-40: unexpected schemas -----------------------------------------------


@pytest.mark.parametrize("schema", ["reporting", "original_shape", "pg_temp", "temp_3"])
def test_refuses_an_unexpected_schema(schema):
    data = inventory(schemas=CLEAN["schemas"] + [(schema,)])
    assert_refused_before_anything_destructive(data, f"unexpected schema {schema!r}")


# --- AC-41: external dependencies --------------------------------------------


@pytest.mark.parametrize(
    "dependency",
    [
        ("view", "pg_temp_3.saved_users", "n"),  # temporary view
        ("table constraint", "users_fk on reporting.audit_copy", "n"),  # foreign key from elsewhere
        ("publication relation", "public.users in publication audit_feed", "a"),  # publication
        ("cast", "(public.some_type AS text)", "n"),  # unrecognised kind
    ],
)
def test_refuses_an_object_outside_public_that_depends_on_it(dependency):
    data = inventory(external_dependencies=[dependency])
    object_type, identity, _ = dependency
    assert_refused_before_anything_destructive(data, object_type, repr(identity))


def test_every_reason_is_reported_together():
    data = inventory(
        extensions=[("vector", "1.0.0", "public")],
        default_privileges=[("careeros_rebuild", "public", "S", "{}")],
        schemas=CLEAN["schemas"] + [("reporting",)],
        external_dependencies=[("view", "reporting.v", "n")],
    )
    message = assert_refused_before_anything_destructive(data)
    for fragment in (
        "installed in schema public",
        "plpgsql",
        "tied to schema public",
        "unexpected schema 'reporting'",
        "view 'reporting.v'",
    ):
        assert fragment in message


def test_refuses_the_wrong_database_before_anything_destructive():
    data = inventory(database=[("careeros_rebuild_dev",)])
    assert_refused_before_anything_destructive(data, "connected to 'careeros_rebuild_dev'")


# --- AC-33: verification after the rebuild ------------------------------------


def test_a_rebuild_that_loses_an_extension_fails_verification():
    class LosesPlpgsql(RecordingConnection):
        def execute(self, clause):
            if " ".join(str(clause).split()) == "DROP SCHEMA public CASCADE":
                self.inventory = inventory(extensions=[])
            return super().execute(clause)

    connection = LosesPlpgsql(inventory())
    with pytest.raises(pg_cleanup.CleanupVerificationFailed, match="installed extensions changed"):
        pg_cleanup.rebuild_public(
            connection,
            expected_database=DATABASE,
            baseline=baseline(),
            upgrade=lambda c: None,
            head="head",
        )


def test_a_rebuild_without_the_guard_objects_fails_verification():
    class NoGuards(RecordingConnection):
        def execute(self, clause):
            statement = " ".join(str(clause).split())
            if statement.startswith("SELECT p.proname") or statement.startswith("SELECT t.tgname"):
                self.statements.append(statement)
                return _Result([])
            return super().execute(clause)

    with pytest.raises(pg_cleanup.CleanupVerificationFailed, match="guard functions missing"):
        pg_cleanup.rebuild_public(
            NoGuards(inventory()),
            expected_database=DATABASE,
            baseline=baseline(),
            upgrade=lambda c: None,
            head="head",
        )


# --- restoring the owner and privileges of public ------------------------------


def test_restore_statements_for_default_privileges():
    assert pg_cleanup.restore_statements(baseline()) == ['ALTER SCHEMA public OWNER TO "careeros_rebuild"']


def test_restore_statements_for_explicit_privileges_quote_role_names():
    explicit = pg_cleanup.read_inventory(
        RecordingConnection(
            inventory(
                public_schema=[('owner"x', '{owner"x=UC/owner"x,=U/owner"x}')],
                public_acl=[("PUBLIC", "USAGE", False), ('owner"x', "CREATE", False), ('owner"x', "USAGE", True)],
            )
        )
    )
    assert pg_cleanup.restore_statements(explicit) == [
        'ALTER SCHEMA public OWNER TO "owner""x"',
        "REVOKE ALL ON SCHEMA public FROM PUBLIC",
        "GRANT USAGE ON SCHEMA public TO PUBLIC",
        'GRANT CREATE ON SCHEMA public TO "owner""x"',
        'GRANT USAGE ON SCHEMA public TO "owner""x" WITH GRANT OPTION',
    ]
