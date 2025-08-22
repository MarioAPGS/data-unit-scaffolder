from typing import Any, Generic, TypeVar

from sqlalchemy.orm import sessionmaker

from ..models.database.config import DatabaseConfig

T = TypeVar("T")


class DatabaseManager(Generic[T]):
    """
    Base class for database managers handling CRUD operations.
    Each model should have its own manager that inherits from this class.
    """

    def __init__(
            self,
            database_configs: list[DatabaseConfig] | None = None,
            model_class: type[T] | None = None
        ):
        """
        Initialize the database manager with database configurations.

        Args:
            database_configs: List of database configurations
                              from DatabaseClient
            model_class: SQLAlchemy model class (optional, can be set by subclasses)
        """
        self.database_configs = database_configs or []
        self._model_class = model_class
        # Sessions are created on demand (lazy loading)
        self._auto_commit = True  # Auto-commit by default

    def setup(self):
        """
        Setup method called after the manager is added and tables are created.
        Override in subclasses to perform initialization tasks like loading data from files.
        """

    @property
    def model_class(self) -> type[T]:
        """
        Get the SQLAlchemy model class this manager handles.
        Can be overridden by subclasses or set in constructor.

        Returns:
            The SQLAlchemy model class
        """
        if self._model_class is None:
            raise NotImplementedError("model_class must be set in subclass or constructor")
        return self._model_class

    def _get_or_create_session(self, db_config: DatabaseConfig):
        """
        Get existing session or create a new one for the database config.

        Args:
            db_config: Database configuration

        Returns:
            SQLAlchemy session or None if engine is not available
        """
        if not db_config.session and db_config.engine:
            session_factory = sessionmaker(bind=db_config.engine)
            db_config.session = session_factory()
        return db_config.session

    @property
    def default_session(self):
        """
        Get the default database session (first in list - SQLite).

        Returns:
            SQLAlchemy session for the default database
        """
        if not self.database_configs:
            raise RuntimeError("No database configurations available")

        default_config = self.database_configs[0]
        session = self._get_or_create_session(default_config)

        if not session:
            raise RuntimeError("Could not create default database session")

        return session

    def migrate(
            self,
            old_db_config: DatabaseConfig,
            new_db_config: DatabaseConfig,
            chunk_size: int = 100
        ) -> None:
        """
        Migrate data from the old database to the new database in chunks.
        Recreates the destination table to ensure it's clean before migration.

        Args:
            old_db_config: Database configuration for the old database
            new_db_config: Database configuration for the new database
            chunk_size: Number of records to process at a time
        """
        old_session = self._get_or_create_session(old_db_config)
        new_session = self._get_or_create_session(new_db_config)

        if not old_session or not new_session:
            raise RuntimeError("Could not create database sessions")

        # Recreate the table in the destination database to ensure it's clean
        print(
            f"🗂️  Recreating table {self.model_class.__tablename__} "
            "in destination database..."
        )

        # Drop the table if it exists
        self.model_class.__table__.drop(new_db_config.engine, checkfirst=True)

        # Create the table fresh
        self.model_class.__table__.create(
            new_db_config.engine, checkfirst=True
        )

        print(
            f"✅ Table `{self.model_class.__tablename__}` "
            "recreated successfully."
        )

        # Get total count for progress tracking
        total_count = old_session.query(self.model_class).count()
        processed_count = 0

        print(
            f"📤 Starting migration of {total_count} "
            f"records in chunks of {chunk_size}..."
        )

        # Process data in chunks
        offset = 0
        while True:
            # Read chunk from old database
            chunk_objects = (
                old_session.query(self.model_class)
                .offset(offset)
                .limit(chunk_size)
                .all()
            )

            # If no more objects, break the loop
            if not chunk_objects:
                break

            # Create new objects for the new database
            new_objects = []
            for obj in chunk_objects:
                # Create a new instance with the same attributes
                obj_dict = {
                    c.name: getattr(obj, c.name)
                    for c in obj.__table__.columns
                    if hasattr(obj, c.name) and
                        getattr(obj, c.name) is not None
                }
                # Remove id if it exists to let the database generate it
                if 'id' in obj_dict:
                    obj_dict.pop('id')

                new_obj = type(obj)(**obj_dict)
                new_objects.append(new_obj)

            # Add chunk to new database
            new_session.add_all(new_objects)
            new_session.commit()

            processed_count += len(chunk_objects)
            remaining = total_count - processed_count
            print(f"  🔸 Batch of {len(chunk_objects)} inserted. {remaining} remaining.")

            # Move to next chunk
            offset += chunk_size

        print(f"✅ Migration completed! {processed_count} total rows migrated for {self.model_class.__tablename__}.")

    def add(self, objects: list[T]) -> None:
        """
        Add one or more model instances to all databases.

        Args:
            objects: List of model instances to add
        """
        for db_config in self.database_configs:
            session = self._get_or_create_session(db_config)
            if session:
                # Create copies of objects for each session to avoid session conflicts
                copied_objects = []
                for obj in objects:
                    # Create a new instance with the same attributes
                    obj_dict = {c.name: getattr(obj, c.name) for c in obj.__table__.columns if hasattr(obj, c.name) and getattr(obj, c.name) is not None}
                    # Remove id if it exists to let the database generate it
                    if 'id' in obj_dict:
                        obj_dict.pop('id')
                    new_obj = type(obj)(**obj_dict)
                    copied_objects.append(new_obj)

                session.add_all(copied_objects)

        if self._auto_commit:
            self.commit()

    def delete(self, obj: T) -> None:
        """
        Delete a model instance from all databases.

        Args:
            obj: Model instance to delete
        """
        for db_config in self.database_configs:
            session = self._get_or_create_session(db_config)
            if session:
                session.delete(obj)

        if self._auto_commit:
            self.commit()

    def set_auto_commit(self, auto_commit: bool) -> None:
        """
        Enable or disable auto-commit for operations.

        Args:
            auto_commit: True to enable auto-commit, False to disable
        """
        self._auto_commit = auto_commit

    def begin_transaction(self):
        """
        Begin a transaction by disabling auto-commit.
        Use with commit() or rollback() to end the transaction.
        """
        self._auto_commit = False

    def end_transaction(self, commit: bool = True):
        """
        End a transaction by committing or rolling back and re-enabling auto-commit.

        Args:
            commit: True to commit, False to rollback
        """
        try:
            if commit:
                self.commit()
            else:
                self.rollback()
        finally:
            self._auto_commit = True

    def commit(self) -> None:
        """Commit transactions in all databases."""
        for db_config in self.database_configs:
            session = self._get_or_create_session(db_config)
            if session:
                try:
                    session.commit()
                except Exception as e:
                    # Rollback on error
                    session.rollback()
                    raise e

    def rollback(self) -> None:
        """Rollback transactions in all databases."""
        for db_config in self.database_configs:
            session = self._get_or_create_session(db_config)
            if session:
                session.rollback()

    def close(self) -> None:
        """Close all database sessions."""
        for db_config in self.database_configs:
            if db_config.session:
                db_config.session.close()
                db_config.session = None

    def query(self):
        """
        Query the model class from the default database (SQLite).

        Returns:
            SQLAlchemy Query object for the model class
        """
        return self.default_session.query(self.model_class)

    def get_by_id(self, obj_id: Any) -> T | None:
        """
        Get a model instance by ID from the default database.

        Args:
            obj_id: Primary key value

        Returns:
            Model instance or None if not found
        """
        return self.default_session.get(self.model_class, obj_id)

    def get_all(self) -> list[T]:
        """
        Get all instances of the model from the default database.

        Returns:
            List of all model instances
        """
        return self.query().all()

    def filter_by(self, **kwargs) -> list[T]:
        """
        Filter model instances by given criteria from the default database.

        Args:
            **kwargs: Filter criteria

        Returns:
            List of filtered model instances
        """
        return self.query().filter_by(**kwargs).all()

    def execute_on_database(self, database_name: str, operation):
        """
        Execute an operation on a specific database.

        Args:
            database_name: Name of the database to operate on
            operation: Function that takes a session and performs operations

        Returns:
            Result of the operation or None if database not found
        """
        db_config = next(
            (db for db in self.database_configs if db.name == database_name),
            None,
        )

        if not db_config:
            raise ValueError(f"Database '{database_name}' not found")

        session = self._get_or_create_session(db_config)
        if not session:
            raise ValueError(
                f"Could not create session for database '{database_name}'"
            )

        return operation(session)

    def __enter__(self):
        """Context manager entry."""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit - handle cleanup."""
        if exc_type:
            self.rollback()
        else:
            self.commit()
        self.close()
