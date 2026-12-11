"""Tashqi dasturni (yt-dlp, gallery-dl, ffmpeg) alohida jarayonda vaqt chegarasi bilan ishga tushirish."""

from __future__ import annotations

import asyncio
import os
import signal


class ProcessTimeout(Exception):
    """Dastur belgilangan vaqtda tugamadi va to'xtatildi."""


def _kill(proc: asyncio.subprocess.Process) -> None:
    try:
        if os.name == "posix":
            os.killpg(proc.pid, signal.SIGKILL)  # dastur va uning ffmpeg'i birga to'xtaydi
        else:
            proc.kill()
    except ProcessLookupError:
        pass


async def run_process(cmd: list[str], timeout: float) -> tuple[int, str, str]:
    """Qaytaradi: (chiqish kodi, stdout, stderr). Vaqt tugasa — jarayon o'ldiriladi, ProcessTimeout."""
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=env,
        **({"start_new_session": True} if os.name == "posix" else {}),
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except BaseException as exc:  # vaqt tugadi yoki ish bekor qilindi: dastur ortda qolmasin
        _kill(proc)
        await proc.wait()
        if isinstance(exc, asyncio.TimeoutError):
            raise ProcessTimeout from None
        raise
    return proc.returncode or 0, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")
