import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection


async def test_liveness_and_readiness(client: httpx.AsyncClient) -> None:
    assert (await client.get("/healthz")).json() == {"status": "ok"}
    ready = await client.get("/readyz")
    assert (ready.status_code, ready.json()) == (200, {"status": "ready"})


async def test_readiness_fails_on_an_unexpected_schema(
    client: httpx.AsyncClient, owner: AsyncConnection
) -> None:
    revision = await owner.scalar(text("SELECT version_num FROM alembic_version"))
    await owner.execute(text("UPDATE alembic_version SET version_num = 'other'"))
    try:
        response = await client.get("/readyz")
    finally:
        await owner.execute(
            text("UPDATE alembic_version SET version_num = :revision"), {"revision": revision}
        )

    assert response.status_code == 503
    assert response.json()["reason"] == "schema_out_of_date"


async def test_errors_are_problem_details_with_a_request_id(client: httpx.AsyncClient) -> None:
    response = await client.get("/missing", headers={"X-Request-ID": "trace-1"})

    assert response.status_code == 404
    assert response.headers["content-type"] == "application/problem+json"
    assert response.headers["x-request-id"] == "trace-1"
    assert response.json() == {
        "title": "Not Found",
        "status": 404,
        "code": "not_found",
        "detail": "Not Found",
        "request_id": "trace-1",
    }


async def test_an_unsafe_request_id_is_replaced(client: httpx.AsyncClient) -> None:
    response = await client.get("/healthz", headers={"X-Request-ID": 'x" injected="1'})

    assert len(response.headers["x-request-id"]) == 32


async def test_unexpected_errors_do_not_leak_details(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("secret internals")

    response = await client.get("/boom")

    assert response.status_code == 500
    assert response.json()["code"] == "internal_error"
    assert "secret internals" not in response.text


@pytest.mark.parametrize(
    ("content", "headers", "status"),
    [(b"x" * 70_000, {}, 413), (b"x", {"Transfer-Encoding": "chunked"}, 411)],
)
async def test_bodies_are_capped(
    client: httpx.AsyncClient, content: bytes, headers: dict[str, str], status: int
) -> None:
    response = await client.post("/healthz", content=content, headers=headers)

    assert response.status_code == status


async def test_security_headers_and_no_public_api_docs(client: httpx.AsyncClient) -> None:
    response = await client.get("/openapi.json")

    assert response.status_code == 404
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "no-store"
    assert "default-src 'none'" in response.headers["content-security-policy"]


async def test_cors_only_allows_listed_origins(client: httpx.AsyncClient) -> None:
    allowed = await client.get("/healthz", headers={"Origin": "https://console.example"})
    other = await client.get("/healthz", headers={"Origin": "https://evil.example"})

    assert allowed.headers["access-control-allow-origin"] == "https://console.example"
    assert "access-control-allow-origin" not in other.headers
