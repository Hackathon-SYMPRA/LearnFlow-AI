from app.models.note import NoteInDB
from app.repositories.base import BaseRepository

note_repo = BaseRepository[NoteInDB](model=NoteInDB, collection_name="notes")
