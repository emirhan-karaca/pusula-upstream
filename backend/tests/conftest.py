import pytest
from app.industrial.local import (
    database_url,
    ensure_role,
    local_config,
    migrate,
    passwords,
)
from app.industrial.seed import seed
from foundation_database import temporary_database


@pytest.fixture(scope="module")
def pg():
    config = local_config()
    ensure_role(database_url(config, owner=True), config["PUSULA_PG_APP_PASSWORD"])
    with temporary_database(config) as identifier:
        admin = database_url(config, owner=True, db=identifier)
        migrate(admin)
        yield config, identifier, seed(admin, passwords(config))
