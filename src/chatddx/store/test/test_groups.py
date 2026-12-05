import pytest
from psycopg import errors

from chatddx.store import People
from chatddx.store.store import Connection


def test_a_group_gathers_its_members(conn: Connection) -> None:
    people = People(conn)
    alice, bob, carol = (people.add(n, n.title()) for n in ("alice", "bob", "carol"))
    ward = people.add_group("ward")
    night = people.add_group("night shift")
    people.join(ward.id, alice.id)
    people.join(ward.id, bob.id)
    people.join(night.id, bob.id)
    people.join(night.id, carol.id)
    people.join(ward.id, alice.id)

    assert people.find_group("ward") == ward and people.find_group("day") is None
    assert people.groups_of(alice.id) == [ward]
    assert people.groups_of(bob.id) == [night, ward]
    assert people.members(ward.id) == {alice.id, bob.id}
    assert people.fellows(alice.id) == {alice.id, bob.id}
    assert people.fellows(bob.id) == {alice.id, bob.id, carol.id}

    people.leave(night.id, bob.id)
    assert people.groups_of(bob.id) == [ward]
    assert people.fellows(carol.id) == {carol.id}
    assert people.members(night.id) == {carol.id}


def test_a_person_in_no_group_is_their_own_only_fellow(conn: Connection) -> None:
    people = People(conn)
    alice = people.add("alice", "Alice")
    assert people.groups_of(alice.id) == [] and people.fellows(alice.id) == {alice.id}


def test_database_guards_groups(conn: Connection) -> None:
    people = People(conn)
    _ = people.add_group("ward")
    with pytest.raises(errors.UniqueViolation), conn.transaction():
        _ = people.add_group("ward")
    with pytest.raises(errors.CheckViolation), conn.transaction():
        _ = people.add_group("")
    with pytest.raises(errors.InsufficientPrivilege), conn.transaction():
        _ = conn.execute("DELETE FROM identity.groups")
    privileges = conn.execute(
        """
        SELECT
            has_table_privilege('chatddx_reader', 'identity.groups', 'SELECT'),
            has_table_privilege('chatddx_reader', 'identity.member', 'SELECT'),
            has_table_privilege('chatddx_reader', 'identity.member', 'INSERT')
        """
    ).fetchone()
    assert privileges == (True, True, False)
