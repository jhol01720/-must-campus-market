"""A private, portable copy of the participant's order and its evidence."""

import asyncio
import json
import logging
from tempfile import SpooledTemporaryFile
from typing import Annotated
from zipfile import ZipFile

from fastapi import Depends, HTTPException, Path
from starlette.background import BackgroundTask
from starlette.responses import StreamingResponse

from .incidents import detail

logger = logging.getLogger(__name__)


def bundle(report, files, missing):
    storage = SpooledTemporaryFile(max_size=2 * 1024 * 1024)
    try:
        with ZipFile(storage, "w") as archive:
            for ref, path in files.items():
                try:
                    archive.write(path, "media/" + ref + path.suffix)
                except (FileNotFoundError, ValueError):
                    missing.append(ref)
                    logger.warning("导出案件 %s 时缺少媒体 %s", report["case_id"], ref)
            report["missing_media"] = missing
            archive.writestr(
                "case.json", json.dumps(report, ensure_ascii=False, indent=2)
            )
        storage.seek(0)
        return storage
    except BaseException:
        storage.close()
        raise


def install_export_route(app, session_dependency, session_type, desk):
    S = Annotated[session_type, Depends(session_dependency)]

    @app.get("/api/incidents/{cid}/export.zip")
    async def download(cid: Annotated[int, Path(ge=1, le=0xFFFFFFFF)], s: S):
        await s.peer.call(0x91)
        report = await asyncio.to_thread(detail, desk, s.peer.user_id, cid, True)
        refs = {ref: 0 for ref in report["terms"]["item"]["images"]}
        refs.update({msg["media"]: 0 for msg in report["conversation"] if msg["media"]})
        for event in report["events"]:
            refs.update({ref: cid for ref in event["media"]})
        files, missing = {}, []
        for ref, case_id in refs.items():
            try:
                path, _ = await app.state.authorized_media(s, ref, "play", case_id)
                files[ref] = path
            except HTTPException as error:
                if error.status_code != 404:
                    raise
                missing.append(ref)
        stream = await asyncio.to_thread(bundle, report, files, missing)

        def chunks():
            try:
                while chunk := stream.read(256 * 1024):
                    yield chunk
            finally:
                stream.close()

        return StreamingResponse(
            chunks(),
            media_type="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="order-{report["trade_id"]}-case-{cid}.zip"'
            },
            background=BackgroundTask(stream.close),
        )
