"""Database maintenance compacts the library database on a connection set up the way every connection is."""


async def test_the_library_database_can_be_vacuumed(database):
    assert await database.vacuum_database() is True
