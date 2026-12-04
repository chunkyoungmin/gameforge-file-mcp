
import os
from pathlib import Path
from mcp.server.mcpserver import MCPServer

# GameForge AI MCP 서버
mcp = MCPServer("GameForge File MCP")

# 서버 내부 파일 저장 공간
ROOT = Path("/app/workspace").resolve()
ALLOWED_EXTENSIONS = {".cs", ".md", ".txt", ".json"}
MAX_FILE_SIZE = 200_000


def safe_path(filename: str) -> Path:
    path = (ROOT / filename).resolve()

    if path == ROOT or not path.is_relative_to(ROOT):
        raise ValueError("허용되지 않은 파일 경로입니다.")

    if path.suffix.lower() not in ALLOWED_EXTENSIONS:
        raise ValueError("지원하지 않는 파일 형식입니다.")

    return path


@mcp.tool()
def save_game_file(filename: str, content: str) -> str:
    """게임 기획서 또는 Unity 코드 파일을 저장합니다."""
    if len(content.encode("utf-8")) > MAX_FILE_SIZE:
        return "파일 크기가 제한을 초과했습니다."

    path = safe_path(filename)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")

    return f"파일 저장 완료: {path.relative_to(ROOT)}"


@mcp.tool()
def read_game_file(filename: str) -> str:
    """기존 게임 개발 파일의 내용을 읽습니다."""
    path = safe_path(filename)

    if not path.is_file():
        return "파일을 찾을 수 없습니다."

    return path.read_text(encoding="utf-8")[:MAX_FILE_SIZE]


@mcp.tool()
def list_game_files() -> list[str]:
    """저장된 게임 개발 파일 목록을 조회합니다."""
    if not ROOT.exists():
        return []

    return sorted(
        str(p.relative_to(ROOT))
        for p in ROOT.rglob("*")
        if p.is_file()
    )[:200]


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8000"))

    mcp.run(
        transport="streamable-http",
        host="0.0.0.0",
        port=port,
        stateless_http=True,
        json_response=True,
    )
