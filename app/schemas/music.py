from pydantic import BaseModel, ConfigDict, Field


class ArtistSummary(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str = Field(min_length=1, max_length=200)
    role: str | None = None


class AlbumSummary(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str | None = None


class SearchResultItem(BaseModel):
    id: int
    title: str
    name: str
    performer: ArtistSummary
    artist: str
    artists: list[ArtistSummary]
    album: AlbumSummary
    duration: int | None = None
    image: str | None = None


class SearchResultsEnvelope(BaseModel):
    data: dict
    query: str
    offset: int
    limit: int
    total: int


class ResolvedRecording(BaseModel):
    canonical_id: str
    identity_status: str
    title: str
    artists: list[ArtistSummary]
    album: str | None = None
    duration_ms: int | None = None
    isrc: str | None = None
    video_id: str
    ytmusic_url: str
    youtube_url: str | None = None
