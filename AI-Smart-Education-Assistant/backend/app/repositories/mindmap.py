from app.models.mindmap import MindMapInDB
from app.repositories.base import BaseRepository

mindmap_repo = BaseRepository[MindMapInDB](model=MindMapInDB, collection_name="mindmaps")
