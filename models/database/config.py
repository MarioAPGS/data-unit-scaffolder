from dataclasses import dataclass

from sqlalchemy import Engine
from sqlalchemy.orm import Session


@dataclass
class DatabaseConfig:
    """Configuration for a database connection."""
    name: str
    connection_string: str
    type: str
    engine: Engine | None = None
    session: Session | None = None
