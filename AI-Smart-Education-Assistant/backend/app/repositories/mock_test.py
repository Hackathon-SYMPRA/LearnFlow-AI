from app.models.mock_test import MockTestInDB
from app.repositories.base import BaseRepository

mock_test_repo = BaseRepository[MockTestInDB](model=MockTestInDB, collection_name="mock_tests")
