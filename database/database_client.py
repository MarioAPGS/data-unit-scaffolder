import os
from urllib.parse import urlparse

from dotenv import find_dotenv, load_dotenv
from sqlalchemy import create_engine

from ..models.database.config import DatabaseConfig
from .database_manager import DatabaseManager


class DatabaseClient:
    """
    Base class for database operations using SQLAlchemy.
    Manages database engines and configurations.
    Session management should be handled by a separate SessionManager.
    """

    def __init__(self, database_path: str):
        """
        Initialize the database connection(s).

        Loads all DATABASE_* variables from .env or uses default
        SQLite database.
        """
        self._database_path = database_path
        self.databases = self._load_databases_from_env()
        self.managers: list[DatabaseManager] = []
        self._setup_engines()

    def migrate(
            self, old_db_config: DatabaseConfig, new_db_config: DatabaseConfig
        ) -> None:
        """
        Migrate data from the old database to the new database.

        Args:
            old_db_config: Database configuration for the old database
            new_db_config: Database configuration for the new database
        """
        for manager in self.managers:
            manager.migrate(old_db_config, new_db_config)

    def add_manager(self, manager: DatabaseManager):
        """
        Add a manager to the database client and configure it.

        This method:
        1. Adds the manager to the internal list of managers
        2. Checks if the manager's model exists in all databases
        3. Creates the table if it doesn't exist
        4. Sets the manager as a dynamic property accessible by name

        Args:
            name: Name to access the manager (
                e.g., 'account' -> database.account.add()
            )
            manager: DatabaseManager instance to add
        """
        manager.database_configs = self.databases
        self.managers.append(manager)
        self._ensure_model_tables_exist(manager)

        # Call setup method after tables are created
        manager.setup()

        return manager

    def _ensure_model_tables_exist(self, manager: DatabaseManager):
        """
        Ensure that the manager's model table exists in all configured databases.

        Args:
            manager: DatabaseManager instance whose model table should be created
        """
        try:
            model_class = manager.model_class

            # Create tables in all databases
            for db_config in self.databases:
                if db_config.engine:
                    # Create the specific table for this model
                    model_class.__table__.create(db_config.engine, checkfirst=True)

        except Exception as e:
            # If we can't determine the model class, we'll skip table creation
            # This allows for managers that don't have a model_class yet
            print(f"Warning: Could not create tables for manager: {e}")

    def _load_databases_from_env(self) -> list[DatabaseConfig]:
        """
        Load all DATABASE_* connection strings from environment variables.

        Returns:
            List of database configurations with connection_string, type,
            and session
        """
        load_dotenv(find_dotenv())
        default_db = self._get_default_database()
        default_db = self._create_database_config(default_db)
        databases = [default_db]

        # Look for all DATABASE_* environment variables
        database_vars = {
            k: v for k, v in os.environ.items() if k.startswith("DATABASE_")
        }

        for var_name, connection_string in database_vars.items():
            databases.append(
                self._create_database_config(connection_string, var_name)
            )

        return databases

    def _get_default_database(self) -> str:
        """
        Get the default SQLite database connection string.
        Creates the necessary directories if they don't exist.

        Returns:
            SQLite connection string for the database path specified
            in self._database_path
        """
        # Extract the directory from the database path
        data_dir = os.path.dirname(self._database_path)

        # Create the directory if it doesn't exist
        os.makedirs(data_dir, exist_ok=True)

        # Create the SQLite database file if it doesn't exist
        if not os.path.exists(self._database_path):
            open(self._database_path, "a", encoding="utf-8").close()

        # Return SQLite connection string
        return f"sqlite:///{self._database_path}"

    def _create_database_config(
        self, connection_string: str, name: str = "default"
    ) -> DatabaseConfig:
        """
        Create a database configuration object.

        Args:
            connection_string: Database connection URL
            name: Database identifier name

        Returns:
            DatabaseConfig object with
            connection_string, type, name, engine, and session
        """
        return DatabaseConfig(
            name=name,
            connection_string=connection_string,
            type=self._detect_database_type(connection_string),
            engine=None,
            session=None,
        )

    def _detect_database_type(self, database_url: str) -> str:
        """
        Detect database type from connection string.

        Args:
            database_url: Database connection URL

        Returns:
            Database type (postgresql, mysql, sqlite, mssql, oracle, etc.)
        """
        parsed = urlparse(database_url)
        scheme = parsed.scheme.lower()

        # Handle compound schemes (e.g., postgresql+psycopg2)
        if "+" in scheme:
            return scheme.split("+")[0]

        return scheme

    def _setup_engines(self):
        """Setup SQLAlchemy engines for all configured databases."""
        for db_config in self.databases:
            db_config.engine = create_engine(
                db_config.connection_string,
                echo=False,  # Set to True for SQL query logging
                pool_pre_ping=True,  # Verify connections before use
            )

    def get_database_by_name(self, name: str) -> DatabaseConfig | None:
        """
        Get database configuration by name.

        Args:
            name: Database name to search for

        Returns:
            Database configuration object or None if not found
        """
        return next((db for db in self.databases if db.name == name), None)

    def get_database_by_type(self, db_type: str) -> list[DatabaseConfig]:
        """
        Get all databases of a specific type.

        Args:
            db_type: Database type to filter by

        Returns:
            List of database configurations matching the type
        """
        return [db for db in self.databases if db.type == db_type]
