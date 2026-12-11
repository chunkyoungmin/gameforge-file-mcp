import json
import os
import secrets
from pathlib import Path

import uvicorn
from mcp.server.mcpserver import MCPServer
from starlette.responses import PlainTextResponse

TOKEN = os.environ.get("GAMEFORGE_MCP_TOKEN", "")
TOKEN_CONFIGURED = len(TOKEN) >= 32

ROOT = Path("/home/mcp/workspace").resolve()
MAX_FILE_SIZE = 200_000
ALLOWED_EXTENSIONS = {".cs", ".md", ".txt", ".json"}

mcp = MCPServer("GameForge File MCP")


def safe_path(filename: str) -> Path:
    path = (ROOT / filename).resolve()

    if path == ROOT or not path.is_relative_to(ROOT):
        raise ValueError("허용되지 않은 파일 경로입니다.")

    if path.suffix.lower() not in ALLOWED_EXTENSIONS:
        raise ValueError("지원하지 않는 파일 형식입니다.")

    return path


@mcp.tool()
def save_game_file(filename: str, content: str) -> str:
    """Unity 코드 또는 게임 기획서를 저장합니다."""
    if len(content.encode("utf-8")) > MAX_FILE_SIZE:
        return "저장 실패: 파일 크기 제한을 초과했습니다."

    try:
        path = safe_path(filename)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    except ValueError as exc:
        return f"저장 실패: {exc}"
    except PermissionError:
        return "저장 실패: 서버의 저장 폴더 또는 파일에 쓰기 권한이 없습니다."
    except OSError as exc:
        return f"저장 실패: {type(exc).__name__} (errno={exc.errno})"

    return f"저장 완료: {path.relative_to(ROOT)}"



@mcp.tool()
def read_game_file(filename: str) -> str:
    """저장된 게임 개발 파일을 읽습니다."""
    path = safe_path(filename)

    if not path.is_file():
        return "파일을 찾을 수 없습니다."

    if path.stat().st_size > MAX_FILE_SIZE:
        return "파일 크기 제한을 초과했습니다."

    return path.read_text(encoding="utf-8")


@mcp.tool()
def list_game_files() -> list[str]:
    """저장된 게임 개발 파일 목록을 조회합니다."""
    if not ROOT.exists():
        return []

    return sorted(
        str(p.relative_to(ROOT))
        for p in ROOT.rglob("*")
        if p.is_file() and not p.is_symlink()
    )[:200]

@mcp.tool()
def update_game_file(filename: str, content: str) -> str:
    """기존 게임 개발 파일의 본문 전체를 교체합니다. 없는 파일은 만들지 않습니다."""
    try:
        data = content.encode("utf-8")
        if len(data) > MAX_FILE_SIZE:
            return "수정 실패: 파일 크기 제한을 초과했습니다."

        path = safe_path(filename)
        if not path.is_file():
            return "수정 실패: 기존 파일을 찾을 수 없습니다."

        # r+b는 기존 파일만 열고, 없는 파일을 새로 만들지 않습니다.
        with path.open("r+b") as file:
            file.write(data)
            file.truncate()

        return f"수정 완료: {path.relative_to(ROOT)}"
    except FileNotFoundError:
        return "수정 실패: 기존 파일을 찾을 수 없습니다."
    except PermissionError:
        return "수정 실패: 파일에 쓰기 권한이 없습니다."
    except ValueError as exc:
        return f"수정 실패: {exc}"
    except OSError as exc:
        return f"수정 실패: {type(exc).__name__} (errno={exc.errno})"


@mcp.tool()
def delete_game_file(filename: str) -> str:
    """지정한 게임 개발 파일 하나를 삭제합니다. 폴더는 삭제하지 않습니다."""
    try:
        path = safe_path(filename)
        if not path.is_file():
            return "삭제 실패: 파일을 찾을 수 없습니다."

        path.unlink()
        return f"삭제 완료: {path.relative_to(ROOT)}"
    except FileNotFoundError:
        return "삭제 실패: 파일을 찾을 수 없습니다."
    except PermissionError:
        return "삭제 실패: 파일을 삭제할 권한이 없습니다."
    except ValueError as exc:
        return f"삭제 실패: {exc}"
    except OSError as exc:
        return f"삭제 실패: {type(exc).__name__} (errno={exc.errno})"



class GameForgeTokenAuth:
    PUBLIC_METHODS = frozenset({
        "initialize",
        "notifications/initialized",
        "tools/list",
    })
    MAX_PUBLIC_BODY = 16_384

    def __init__(self, app):
        self.app = app

    @staticmethod
    async def unauthorized(scope, receive, send):
        response = PlainTextResponse("Unauthorized", status_code=401)
        await response(scope, receive, send)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        auth_headers = [
            value
            for key, value in scope["headers"]
            if key.lower() == b"x-gameforge-token"
        ]

        # 토큰 헤더가 있으면 유효한 값 하나만 허용합니다.
        if auth_headers:
            if (
                TOKEN_CONFIGURED
                and len(auth_headers) == 1
                and secrets.compare_digest(
                    auth_headers[0], TOKEN.encode("utf-8")
                )
            ):
                await self.app(scope, receive, send)
            else:
                await self.unauthorized(scope, receive, send)
            return

        # 토큰이 없는 요청은 /mcp POST의 공개 메서드만 허용합니다.
        if scope["method"] != "POST" or scope["path"] != "/mcp":
            await self.unauthorized(scope, receive, send)
            return

        body = bytearray()
        while True:
            event = await receive()
            if event["type"] == "http.disconnect":
                return

            chunk = event.get("body", b"")
            if len(body) + len(chunk) > self.MAX_PUBLIC_BODY:
                response = PlainTextResponse("Payload Too Large", status_code=413)
                await response(scope, receive, send)
                return

            body.extend(chunk)
            if not event.get("more_body", False):
                break

        try:
            request = json.loads(body.decode("utf-8"))
            method = request.get("method") if isinstance(request, dict) else None
            allowed = (
                isinstance(request, dict)
                and request.get("jsonrpc") == "2.0"
                and isinstance(method, str)
                and method in self.PUBLIC_METHODS
            )
            forwarded_body = (
                json.dumps(request, allow_nan=False).encode("ascii")
                if allowed else None
            )
        except (ValueError, RecursionError):
            forwarded_body = None

        if forwarded_body is None:
            await self.unauthorized(scope, receive, send)
            return

        # 이미 읽은 요청 본문을 MCP 앱에 다시 전달합니다.
        delivered = False

        async def replay_receive():
            nonlocal delivered
            if delivered:
                return await receive()
            delivered = True
            return {
                "type": "http.request",
                "body": forwarded_body,
                "more_body": False,
            }

        forwarded_scope = dict(scope)
        forwarded_scope["headers"] = [
            (key, value)
            for key, value in scope["headers"]
            if key.lower() != b"content-length"
        ] + [(b"content-length", str(len(forwarded_body)).encode("ascii"))]

        await self.app(forwarded_scope, replay_receive, send)


if __name__ == "__main__":
    app = GameForgeTokenAuth(mcp.streamable_http_app())

    uvicorn.run(
        app,
        host="0.0.0.0",
        port=int(os.environ.get("PORT", "8000")),
    )
