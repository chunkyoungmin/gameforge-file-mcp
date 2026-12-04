
import os
import secrets
from pathlib import Path

import uvicorn
from mcp.server.mcpserver import MCPServer
from starlette.responses import PlainTextResponse

TOKEN = os.environ.get("GAMEFORGE_MCP_TOKEN", "")

if len(TOKEN) < 32:
    raise RuntimeError(
        "GAMEFORGE_MCP_TOKEN must contain at least 32 characters"
    )

ROOT = Path("/app/workspace").resolve()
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
        return "파일 크기 제한을 초과했습니다."

    path = safe_path(filename)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")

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


class BearerTokenAuth:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            headers = {
                key.decode("latin-1").lower():
                value.decode("latin-1")
                for key, value in scope.get("headers", [])
            }

            authorization = headers.get(
                "authorization", ""
            )

            expected = f"Bearer {TOKEN}"

            if not secrets.compare_digest(
                authorization, expected
            ):
                response = PlainTextResponse(
                    "Unauthorized",
                    status_code=401,
                    headers={
                        "WWW-Authenticate": "Bearer"
                    },
                )
                await response(scope, receive, send)
                return

        await self.app(scope, receive, send)


mcp_app = mcp.streamable_http_app(
    stateless_http=True,
    json_response=True,
    host="0.0.0.0",
)

app = BearerTokenAuth(mcp_app)


if __name__ == "__main__":
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=int(os.getenv("PORT", "8000")),
    )
