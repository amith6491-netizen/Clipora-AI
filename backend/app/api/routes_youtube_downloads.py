import asyncio
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse

from app.core.config import Settings
from app.core.database import DatabaseManager, utc_now
from app.models.schemas import YouTubeDirectDownloadIn, YouTubeDirectDownloadOut
from app.services.auth_service import get_optional_user
from app.services.youtube_service import download_youtube_direct_high_quality

router = APIRouter(prefix="/api/youtube-downloads", tags=["youtube-downloads"])


def _serialize_youtube_download(doc: dict) -> YouTubeDirectDownloadOut:
    item_id = str(doc["_id"])
    return YouTubeDirectDownloadOut(
        id=item_id,
        url=doc["url"],
        video_key=doc["video_key"],
        title=doc["title"],
        channel=doc["channel"],
        duration=float(doc["duration"]),
        width=int(doc["width"]),
        height=int(doc["height"]),
        file_name=doc["file_name"],
        file_size_bytes=int(doc["file_size_bytes"]),
        preview_url=f"/api/youtube-downloads/{item_id}/file",
        download_url=f"/api/youtube-downloads/{item_id}/file?download=true",
        thumbnail_url=f"/api/youtube-downloads/{item_id}/thumbnail",
        created_at=doc["created_at"],
    )


@router.get("", response_model=list[YouTubeDirectDownloadOut])
async def list_youtube_downloads(
    request: Request,
    current_user: dict | None = Depends(get_optional_user),
) -> list[YouTubeDirectDownloadOut]:
    db: DatabaseManager = request.app.state.db
    user_id = str(current_user["_id"]) if current_user else None
    docs = await db.list_youtube_downloads(user_id=user_id)
    return [_serialize_youtube_download(d) for d in docs]


@router.post("/download", response_model=YouTubeDirectDownloadOut, status_code=status.HTTP_201_CREATED)
async def fetch_youtube_direct_video(
    payload: YouTubeDirectDownloadIn,
    request: Request,
    current_user: dict | None = Depends(get_optional_user),
) -> YouTubeDirectDownloadOut:
    settings: Settings = request.app.state.settings
    db: DatabaseManager = request.app.state.db

    res = await asyncio.to_thread(download_youtube_direct_high_quality, payload.url, settings)
    user_id = str(current_user["_id"]) if current_user else None
    now = utc_now()
    duration = round(max(0.5, float(res.metadata.duration)), 3)

    doc = {
        "_id": res.item_id,
        "user_id": user_id,
        "url": res.normalized_url,
        "video_key": res.video_key,
        "title": res.title,
        "channel": res.channel,
        "duration": duration,
        "width": res.metadata.width,
        "height": res.metadata.height,
        "file_name": res.file_name,
        "file_path": str(res.file_path),
        "thumbnail_path": str(res.thumbnail_path),
        "file_size_bytes": res.metadata.size_bytes,
        "created_at": now,
    }
    await db.insert_youtube_download(doc)
    return _serialize_youtube_download(doc)


@router.get("/{item_id}/file")
async def serve_youtube_download_file(
    item_id: str,
    request: Request,
    download: bool = Query(default=False),
) -> FileResponse:
    db: DatabaseManager = request.app.state.db
    doc = await db.get_youtube_download(item_id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="YouTube download not found.")

    file_path = Path(doc["file_path"])
    if not file_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video file no longer exists on disk.")

    if download:
        return FileResponse(file_path, media_type="video/mp4", filename=doc["file_name"])
    return FileResponse(file_path, media_type="video/mp4")


@router.get("/{item_id}/thumbnail")
async def serve_youtube_download_thumbnail(item_id: str, request: Request) -> FileResponse:
    db: DatabaseManager = request.app.state.db
    doc = await db.get_youtube_download(item_id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="YouTube download not found.")

    thumb_path = Path(doc["thumbnail_path"])
    if not thumb_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Thumbnail not found.")
    return FileResponse(thumb_path, media_type="image/jpeg")


@router.delete("/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_youtube_download(item_id: str, request: Request) -> None:
    db: DatabaseManager = request.app.state.db
    doc = await db.get_youtube_download(item_id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="YouTube download not found.")

    Path(doc["file_path"]).unlink(missing_ok=True)
    Path(doc["thumbnail_path"]).unlink(missing_ok=True)
    await db.delete_youtube_download(item_id)
